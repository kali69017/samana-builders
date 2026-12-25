"""Restructure the remaining installments of a plan that is already running.

The need: a customer renegotiates terms mid-plan. Until now the only whole-plan
rebuild was ``installment_plan_regenerate_view``, which calls
``assert_deletable()`` and so is **flatly refused** once any verified payment
exists — exactly the case this fills.

**No money moves.** Installments are never posted to the ledger (nothing in
``finance/accounting.py`` references them), and ``Booking.advance_paid`` /
``remaining_balance`` / ``payment_progress`` derive only from ``Payment`` and
``Refund`` rows. The schedule is a *plan* for money, not a record of it.

Settled history is preserved. The three row classes:

====================================  ==========================================
fully paid                            frozen, untouched
partly paid                           amount reduced to what was verified
nothing paid                          deleted and replaced
====================================  ==========================================

**Why a partly-paid row is reduced rather than frozen** — this is the one
non-obvious step. ``booking.remaining_balance`` is ``total_amount −
advance_paid``, and ``advance_paid`` is the sum of verified payments; it knows
nothing about how installments are arranged. The new tail sums to exactly
``remaining_balance``, so for the schedule to stay coherent the rows left
behind must sum to exactly what has been *paid*. If a partly-paid row kept its
full amount, the schedule would total ``paid + remaining + (that row's unpaid
part)`` — more than the booking. Reducing it to the amount actually paid
against it keeps the books straight, and the existing guard permits exactly
that: ``assert_amount_covers_payments`` allows ``amount ==
verified_paid_total``.

The resulting invariant is ``auto_generate``'s own: the schedule covers
``total_amount`` minus whatever verified money is **not** allocated to an
installment — the down payment. With every payment allocated it is simply
``Σ amounts == total_amount``.
"""
from decimal import Decimal

from dateutil.relativedelta import relativedelta
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import Booking, Installment, InstallmentPlan, InstallmentReschedule

MIN_REASON_LENGTH = 10
#: 40 years of monthly installments. A bound is needed, not merely tidy: the
#: per-row amount can stay above zero for an absurd count (Rs. 120,000 over two
#: million rows is still 0.06 each), and ``relativedelta`` then walks the due
#: dates past year 9999 and raises ``ValueError`` deep inside dateutil.
MAX_INSTALLMENTS = 480
ZERO = Decimal('0.00')
PENNY = Decimal('0.01')


def _row_snapshot(installment):
    """JSON-safe record of a row about to be removed."""
    return {
        'installment_number': installment.installment_number,
        'due_date': installment.due_date.isoformat() if installment.due_date else None,
        'amount': str(installment.amount),
        'late_fee': str(installment.late_fee),
        'paid_amount': str(installment.paid_amount),
        'status': installment.status,
    }


def _due_dates(start_date, count, frequency, due_day):
    """Due dates matching ``InstallmentPlan.auto_generate``'s rules exactly.

    Installment 1 falls one period *after* ``start_date``, and the day is
    clamped to 28 so every month is representable.
    """
    step = {
        'monthly': lambda i: relativedelta(months=i),
        'quarterly': lambda i: relativedelta(months=i * 3),
        'half_yearly': lambda i: relativedelta(months=i * 6),
    }.get(frequency, lambda i: relativedelta(years=i))

    dates = []
    for index in range(1, count + 1):
        due = start_date + step(index)
        try:
            due = due.replace(day=min(due_day, 28))
        except ValueError:
            due = due.replace(day=28)
        dates.append(due)
    return dates


def _spread(total, count):
    """Split ``total`` across ``count`` rows, last absorbing the remainder.

    Deliberately the same rule as ``InstallmentPlan.recalculate`` — a second
    rounding convention would make the existing contract tests meaningless.
    """
    base = (total / count).quantize(PENNY)
    amounts = [base] * (count - 1)
    amounts.append(total - base * (count - 1))
    return amounts


@transaction.atomic
def restructure_plan(plan_pk, *, count, frequency, start_date, due_day,
                     reason, notes, user, template=None):
    """Replace a plan's unpaid tail with a fresh schedule.

    Returns the :class:`~bookings.models.InstallmentReschedule` audit row.
    Raises ``ValidationError`` and rolls everything back on any problem.
    """
    notes = (notes or '').strip()
    if len(notes) < MIN_REASON_LENGTH:
        raise ValidationError({
            'notes': f'Please describe the change in at least '
                     f'{MIN_REASON_LENGTH} characters. It is recorded permanently.',
        })
    if reason not in dict(InstallmentReschedule.REASONS):
        raise ValidationError({'reason': 'Choose a valid reason.'})
    try:
        count = int(count)
    except (TypeError, ValueError):
        raise ValidationError({'count': 'Enter a number of installments.'})
    if count < 1:
        raise ValidationError({'count': 'A schedule needs at least 1 installment.'})
    if count > MAX_INSTALLMENTS:
        raise ValidationError({
            'count': f'At most {MAX_INSTALLMENTS} installments '
                     f'({MAX_INSTALLMENTS // 12} years of monthly payments).',
        })
    if not start_date:
        raise ValidationError({'start_date': 'A start date is required.'})
    try:
        due_day = int(due_day or 1)
    except (TypeError, ValueError):
        due_day = 1
    if not 1 <= due_day <= 28:
        raise ValidationError({'due_day': 'Due day must be between 1 and 28.'})

    plan = (InstallmentPlan.objects
            .select_for_update()
            .select_related('booking')
            .get(pk=plan_pk))
    # The booking is locked too, not merely re-read: the whole new schedule is
    # sized from `remaining_balance`, and a payment verified in parallel would
    # move it. The plan is marked manually edited at the end, so `recalculate`
    # will never silently correct a schedule built from a stale balance.
    booking = Booking.objects.select_for_update().get(pk=plan.booking_id)

    remaining = booking.remaining_balance
    if remaining <= ZERO:
        raise ValidationError(
            'This booking is fully paid — there is nothing left to schedule.')

    amounts = _spread(remaining, count)
    if any(amount <= ZERO for amount in amounts):
        raise ValidationError({
            'count': f'Rs. {remaining} split {count} ways leaves an installment of '
                     f'zero. Use at most {int(remaining / PENNY)} installments.',
        })

    # ── classify the existing rows ───────────────────────────────────────────
    frozen, reduced, removed, snapshot = [], [], [], []
    for installment in plan.installments.select_for_update().order_by('installment_number'):
        paid = installment.verified_paid_total
        if paid <= ZERO:
            snapshot.append(_row_snapshot(installment))
            removed.append(installment)
        elif paid >= installment.amount + installment.late_fee:
            frozen.append(installment)
        else:
            snapshot.append(_row_snapshot(installment))
            reduced.append(installment)

    original_due_date = (
        removed[0].due_date if removed
        else (reduced[0].due_date if reduced
              else (frozen[0].due_date if frozen else start_date))
    )

    # ── settle the partly-paid rows at what was actually paid ────────────────
    for installment in reduced:
        paid = installment.verified_paid_total
        installment.amount = paid
        # The renegotiated fee goes with the old schedule.
        installment.late_fee = ZERO
        installment.save(update_fields=['amount', 'late_fee', 'updated_at'])
        installment.recalculate_paid_amount()

    # ── drop the untouched rows ──────────────────────────────────────────────
    for installment in removed:
        # Belt and braces: nothing verified points here, so this cannot orphan
        # a payment. Raises rather than cascading if that ever stops being true.
        installment.assert_deletable()
        installment.delete()

    # ── lay down the new tail ────────────────────────────────────────────────
    next_number = (max((row.installment_number for row in frozen + reduced),
                       default=0) + 1)
    due_dates = _due_dates(start_date, count, frequency, due_day)
    for offset, (due, amount) in enumerate(zip(due_dates, amounts)):
        Installment.objects.create(
            plan=plan, installment_number=next_number + offset,
            due_date=due, amount=amount, status='pending')

    plan.frequency = frequency
    plan.start_date = start_date
    plan.due_day = due_day
    # Left stale, the plan page would keep advertising the old per-installment
    # figure, and a later Regenerate would rebuild the schedule from it.
    plan.installment_amount = amounts[0]
    if template is not None:
        # Keep the balloon rule pointing at the template that was applied.
        plan.template = template
    plan.save(update_fields=['frequency', 'start_date', 'due_day',
                             'installment_amount', 'template'])

    plan.renumber()
    # Hand-set numbers, so recalculate() must stop respreading them.
    plan.mark_manually_edited()

    record = InstallmentReschedule.objects.create(
        plan=plan,
        installment=None,  # plan-level
        original_due_date=original_due_date,
        new_due_date=due_dates[0],
        reason=reason,
        notes=notes,
        approved_by=user,
        new_installment_count=count,
        new_installment_amount=amounts[0],
        replaced_snapshot=snapshot,
    )
    return record


def restructure_from_template(plan_pk, *, template, reason, notes, user,
                              start_date=None):
    """Rebuild a plan's unpaid tail from a template's terms.

    The same operation as :func:`restructure_plan`, with the count, frequency
    and start date taken from the template instead of a form.
    """
    plan = InstallmentPlan.objects.select_related('booking', 'booking__plot').get(pk=plan_pk)
    if template.project_id != plan.booking.plot.project_id:
        raise ValidationError({
            'template': f'"{template.name}" belongs to {template.project.name}, '
                        f'not {plan.booking.plot.project.name}.',
        })
    if not template.is_active:
        raise ValidationError({'template': f'"{template.name}" is not active.'})

    return restructure_plan(
        plan_pk,
        count=template.total_installments,
        frequency=template.frequency,
        start_date=start_date or timezone.localdate(),
        due_day=plan.due_day or 1,
        reason=reason,
        notes=notes,
        user=user,
        template=template,
    )
