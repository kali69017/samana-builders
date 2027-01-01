"""Approving and paying a payroll run — one implementation for web and API.

An employee with no salary structure gets a slip with a net of 0. Process used
to approve it unseen, Pay skipped it, and the run was marked Paid regardless,
leaving a slip that could never be paid. Skipping is still right (one unfunded
employee must not block everyone else's salary), but it has to be chosen.
"""
from django.db import transaction
from django.utils import timezone

from .models import PayrollRun, SalaryPayment


class PayrollError(Exception):
    """A refusal to show the user. `conflict` means wrong run status."""

    def __init__(self, message, conflict=False):
        super().__init__(message)
        self.conflict = conflict


def _names(slips):
    return ', '.join(s.employee.full_name for s in slips)


def approve_run(run, leave_unpaid=False):
    """Approve every payable slip; return the slips deliberately left unpaid.

    Those stay `draft`, so they neither hold the run open nor look approved.
    Paid slips are never touched. On a run already Paid this only picks up
    someone left out earlier whose slip has since been given pay.
    """
    with transaction.atomic():
        run = PayrollRun.objects.select_for_update().get(pk=run.pk)
        slips = list(run.slips.exclude(status='paid').select_related('employee'))
        for slip in slips:
            slip.recalculate()
        if run.status == 'paid':
            slips = [s for s in slips if s.status == 'draft' and s.net > 0]
            if not slips:
                raise PayrollError('This payroll run has already been paid.', conflict=True)
        negative = [s for s in slips if s.net < 0]
        if negative:
            raise PayrollError(
                f'Deductions are larger than earnings for: {_names(negative)}. '
                f'Correct their slips before processing.')
        zero = [s for s in slips if s.net == 0]
        if zero and not leave_unpaid:
            raise PayrollError(
                f'No pay is due to: {_names(zero)}. Add their salary to the slip, or '
                f'choose to leave zero-pay employees unpaid in this run.')
        for slip in slips:
            slip.status = 'approved' if slip.net > 0 else 'draft'
            slip.save(update_fields=['status'])
        run.status = 'processed'
        run.save(update_fields=['status'])
    return zero


def pay_run(run, user):
    """Pay every approved slip; return `(paid count, slips still unpaid)`.

    The run becomes Paid only when no approved slip is left. A run already
    marked Paid with an approved slip stranded in it may be paid again, which
    settles only that slip.
    """
    with transaction.atomic():
        run = PayrollRun.objects.select_for_update().get(pk=run.pk)
        approved = list(run.slips.filter(status='approved').select_related('employee'))
        owed = [] if run.status == 'draft' else list(
            run.slips.filter(status='draft', net__gt=0).select_related('employee'))
        if owed:
            raise PayrollError(
                f'Pay is due but not approved for: {_names(owed)}. '
                f'Click Process & Approve first.', conflict=True)
        # A slip with nothing due is no reason to reopen a run that is Paid.
        if run.status == 'draft' or (
                run.status == 'paid' and not any(s.net > 0 for s in approved)):
            raise PayrollError(
                'This payroll run has already been paid.' if run.status == 'paid'
                else 'Payroll run must be processed before it can be paid.',
                conflict=True)
        paid, unpaid = 0, []
        for slip in approved:
            if slip.net <= 0:  # the ledger only accepts amounts above zero
                unpaid.append(slip)
                continue
            payment, created = SalaryPayment.objects.get_or_create(
                slip=slip,
                defaults={'amount': slip.net, 'payment_date': timezone.localdate(),
                          'method': 'bank_transfer', 'created_by': user})
            if created:
                payment.post_to_ledger()
            slip.status = 'paid'
            slip.save(update_fields=['status'])
            paid += 1
        if run.status != 'paid':
            run.status = 'processed' if unpaid else 'paid'
        run.save(update_fields=['status'])
    return paid, unpaid


def available_actions(run, slips):
    """Which buttons the run page offers; mirrors the rules above."""
    open_slips = [s for s in slips if s.status != 'paid']
    owed = any(s.status == 'draft' and s.net > 0 for s in open_slips)
    payable = any(s.status == 'approved' and s.net > 0 for s in open_slips)
    return {
        'can_process': {
            'draft': bool(slips),
            # Also an approved slip with nothing due, so it can be left out.
            'processed': any(s.status == 'draft' or s.net <= 0 for s in open_slips),
            'paid': owed,
        }[run.status],
        'can_pay': not owed and (run.status == 'processed' or (
            run.status == 'paid' and payable)),
        'has_zero_slips': run.status != 'paid' and any(s.net == 0 for s in open_slips),
    }


def refuse_overdrawn(slip, previous_net):
    """Raise if an edit pushed net pay below zero.

    Edits that improve an already negative slip are allowed, or it could never
    be repaired one line at a time. Call inside the edit's transaction.
    """
    if slip.net < 0 and slip.net < previous_net:
        raise PayrollError(
            f'Deductions (Rs. {slip.total_deductions:,.2f}) cannot be larger than '
            f'earnings (Rs. {slip.total_earnings:,.2f}).')
