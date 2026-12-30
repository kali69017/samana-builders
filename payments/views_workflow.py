"""Payment verification workflow and refund management views.

Separates the finance-team workflow (verify / reject / bounce payments, and
manage refunds) from the monolithic ``core/views.py``.
"""
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db import IntegrityError, transaction
from django.views.decorators.cache import never_cache
from django.db.models import Sum
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
import logging
from datetime import timedelta

logger = logging.getLogger(__name__)

from core.models import AuditLog
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError

from core.permissions import (
    finance_or_above, management_or_above, admin_or_above, role_required,
    super_admin_required, PAYMENT_VERIFIER_ROLES,
)
from .amendments import amend_payment
from .models import Payment, PaymentAmendment, Refund
from .forms import (
    PaymentAmendmentForm, PaymentBouncedEditForm, PaymentForm, RefundForm,
)


def _is_super_admin(request):
    from core.permissions import SUPER_ADMIN, get_user_role
    return request.user.is_superuser or get_user_role(request) == SUPER_ADMIN


def _log(request, action, model, object_id, description):
    AuditLog.objects.create(
        user=request.user, action=action, model_name=model,
        object_id=str(object_id), description=description,
        ip_address=request.META.get('REMOTE_ADDR'),
    )


@login_required
@role_required(*PAYMENT_VERIFIER_ROLES)
def payment_verify_view(request, pk):
    payment = get_object_or_404(Payment.objects.select_related('booking', 'installment'), pk=pk)
    # Only *pending* payments may be verified — drafts/ bounced/ finalised states
    # would double-count the booking advance and installment amounts (F6).
    if payment.status != 'pending':
        messages.error(
            request,
            f'Only pending payments can be verified (current status: {payment.get_status_display()}).',
        )
        return redirect('payment_detail', pk=pk)
    # Maker-checker. The self-verification escape hatch is deliberately
    # narrower than ``_is_super_admin()``: it needs ``is_superuser`` on the
    # Django user, NOT merely ``profile.role == 'super_admin'``. Widening it to
    # the role would let anyone holding that role sign off their own money, and
    # that is a decision for the business, not a consistency tidy-up. The
    # message below therefore says exactly what the gate tests — the previous
    # wording implied any super_admin could self-verify, which is false.
    if payment.created_by_id == request.user.id and not request.user.is_superuser:
        messages.error(
            request,
            'You cannot verify a payment you created. '
            'Another accounts, admin or super_admin user must verify it. '
            'Self-verification is reserved for a Django superuser account.',
        )
        return redirect('payment_detail', pk=pk)

    if request.method == 'POST':
        with transaction.atomic():
            # Re-fetch under row locks so two concurrent verifications cannot both
            # apply the balance effects (check-then-act race, finding F6).
            payment = Payment.objects.select_for_update().get(pk=pk)
            if payment.status != 'pending':
                messages.error(request, 'This payment is no longer pending.')
                return redirect('payment_detail', pk=pk)
            from bookings.models import Booking
            Booking.objects.select_for_update().get(pk=payment.booking_id)
            self_verified = (
                payment.created_by_id == request.user.id
                and request.user.is_superuser
            )

            payment.status = 'verified'
            payment.verified_by = request.user
            payment.verified_at = timezone.now()
            payment.save()

        description = f'Verified payment {payment.payment_id}'
        if self_verified:
            description += ' (self-verified by super_admin)'
        _log(request, 'verify', 'Payment', payment.payment_id, description)
        messages.success(request, f'Payment {payment.payment_id} verified successfully!')
    return redirect('payment_detail', pk=pk)


@login_required
@admin_or_above
def payment_reject_view(request, pk):
    payment = get_object_or_404(Payment, pk=pk)
    if payment.status in ['verified', 'rejected', 'reversed']:
        messages.error(request, f'This payment is already {payment.get_status_display()}.')
        return redirect('payment_detail', pk=pk)

    if request.method == 'POST':
        payment.status = 'rejected'
        payment.verified_by = request.user
        payment.verified_at = timezone.now()
        payment.notes = request.POST.get('notes', payment.notes)
        payment.save()
        _log(request, 'reject', 'Payment', payment.payment_id, f'Rejected payment {payment.payment_id}')
        messages.success(request, f'Payment {payment.payment_id} rejected.')
    return redirect('payment_detail', pk=pk)


@login_required
@admin_or_above
def payment_bounce_view(request, pk):
    payment = get_object_or_404(Payment, pk=pk)
    if payment.status in ['verified', 'rejected', 'reversed']:
        messages.error(request, f'This payment is already {payment.get_status_display()}.')
        return redirect('payment_detail', pk=pk)

    if request.method == 'POST':
        payment.status = 'bounced'
        payment.bounce_reason = request.POST.get('bounce_reason', '')
        # Coerce: the raw POST value is a string, and an empty input would
        # otherwise be assigned straight onto a DecimalField.
        raw_fee = (request.POST.get('bounce_fee') or '').strip()
        try:
            payment.bounce_fee = Decimal(raw_fee) if raw_fee else Decimal('0')
        except (InvalidOperation, ValueError):
            messages.error(request, f'"{raw_fee}" is not a valid bounce fee.')
            return redirect('payment_detail', pk=pk)
        if payment.bounce_fee < 0:
            messages.error(request, 'Bounce fee cannot be negative.')
            return redirect('payment_detail', pk=pk)
        payment.save()
        _log(request, 'reject', 'Payment', payment.payment_id, f'Marked payment {payment.payment_id} as bounced')
        messages.success(request, f'Payment {payment.payment_id} marked as bounced.')
    return redirect('payment_detail', pk=pk)


@login_required
@admin_or_above
def payment_reverse_view(request, pk):
    payment = get_object_or_404(Payment.objects.select_related('booking', 'installment'), pk=pk)
    if request.method == 'POST':
        try:
            with transaction.atomic():
                # Row locks: a concurrent verify/reverse must not interleave with the
                # balance effects below.
                payment = Payment.objects.select_for_update().get(pk=pk)
                if payment.status != 'verified':
                    messages.error(request, f'Only verified payments can be reversed.')
                    return redirect('payment_detail', pk=pk)

                payment.status = 'reversed'
                payment.save()

            _log(request, 'cancel', 'Payment', payment.payment_id, f'Reversed payment {payment.payment_id}')
            messages.success(request, f'Payment {payment.payment_id} reversed.')
        except Exception as exc:
            # Never 500 a payment reversal on odd data — surface the reason and
            # log the full traceback for diagnosis.
            logger.exception('payment_reverse_view failed for payment %s', pk)
            messages.error(request, f'Could not reverse payment: {exc}')
    return redirect('payment_detail', pk=pk)


# ─── REFUNDS ───────────────────────────────────────────────────────────────────

@login_required
@finance_or_above
def refunds_view(request):
    refunds = Refund.objects.select_related('booking', 'booking__customer', 'approved_by').all()
    status_filter = request.GET.get('status', '')
    if status_filter:
        refunds = refunds.filter(status=status_filter)
    search = request.GET.get('search', '')
    if search:
        from django.db.models import Q
        refunds = refunds.filter(
            Q(booking__booking_id__icontains=search)
            | Q(booking__customer__first_name__icontains=search)
            | Q(booking__customer__last_name__icontains=search)
            | Q(reason__icontains=search)
            | Q(notes__icontains=search)
        )

    context = {
        'refunds': refunds,
        'status_filter': status_filter,
        'search': search,
        'status_choices': Refund.STATUS_CHOICES,
        'total_count': Refund.objects.count(),
        'pending_count': Refund.objects.filter(status='pending').count(),
        # A rejected refund is money that was never paid back, so it does not
        # belong in "Total Amount". Same rule as the payments list: if the
        # user has filtered to rejected, a total of those is what they asked
        # for.
        'total_amount': (
            Refund.objects.filter(status='rejected') if status_filter == 'rejected'
            else Refund.objects.exclude(status='rejected')
        ).aggregate(t=Sum('amount'))['t'] or 0,
    }
    return render(request, 'refunds.html', context)


def _find_existing_refund(idempotency_key):
    if not idempotency_key:
        return None
    return Refund.objects.filter(idempotency_key=idempotency_key).first()


@login_required
@finance_or_above
@never_cache
def refund_create_view(request):
    from uuid import uuid4
    if request.method == 'POST':
        form = RefundForm(request.POST, request.FILES)
        if form.is_valid():
            idem_key = form.cleaned_data.get('idempotency_key')
            existing = _find_existing_refund(idem_key)
            if existing:
                messages.info(request, 'This refund was already saved.')
                return redirect('refunds')
            refund = form.save(commit=False)
            recent_duplicate = Refund.objects.filter(
                booking=refund.booking,
                amount=refund.amount,
                reason=refund.reason,
                status='pending',
                created_at__gte=timezone.now() - timedelta(seconds=60),
            ).exists()
            if recent_duplicate:
                form.add_error(
                    None,
                    'A similar pending refund was created in the last 60 seconds. '
                    'Check the refund list before creating another one.',
                )
                return render(request, 'refund_form.html', {
                    'form': form, 'title': 'New Refund',
                })
            refund.idempotency_key = idem_key or None
            try:
                with transaction.atomic():
                    refund.save()
            except IntegrityError:
                existing = _find_existing_refund(idem_key)
                if existing:
                    messages.info(request, 'This refund was already saved.')
                    return redirect('refunds')
                raise
            _log(request, 'create', 'Refund', refund.pk,
                 f'Created refund of {refund.amount} for booking {refund.booking.booking_id}')
            messages.success(request, 'Refund request created successfully!')
            return redirect('refunds')
    else:
        form = RefundForm(initial={'idempotency_key': uuid4().hex})
    return render(request, 'refund_form.html', {'form': form, 'title': 'New Refund'})


@login_required
@admin_or_above
def refund_approve_view(request, pk):
    refund = get_object_or_404(Refund.objects.select_related('booking'), pk=pk)
    if request.method == 'POST':
        from bookings.models import Booking
        with transaction.atomic():
            # Lock the refund (and its booking) so a double-submit cannot approve
            # the refund twice and reduce advance_paid twice (finding F6).
            refund = Refund.objects.select_for_update().select_related('booking').get(pk=pk)
            Booking.objects.select_for_update().get(pk=refund.booking_id)
            if refund.status != 'pending':
                messages.error(request, f'Refund is already {refund.get_status_display()}; cannot approve/reject again.')
                return redirect('refunds')
            action = request.POST.get('action', 'approve')
            try:
                if action == 'reject':
                    refund.reject(notes=request.POST.get('notes', ''), user=request.user)
                else:
                    # Approval applies the financial effect: reduce the booking's
                    # advance_paid so the balance reflects the money returned.
                    refund.apply_approval(user=request.user)
            except Exception as exc:
                messages.error(request, f'Unable to {action} refund: {exc}')
                return redirect('refunds')
        _log(request, 'update', 'Refund', refund.pk,
             f'{refund.get_status_display()} refund of {refund.amount} for booking {refund.booking.booking_id}')
        messages.success(request, f'Refund {refund.get_status_display()}.')
    return redirect('refunds')


@login_required
@management_or_above
def refund_process_view(request, pk):
    """Mark an approved refund as processed and post it to the ledger exactly once."""
    refund = get_object_or_404(Refund.objects.select_related('booking'), pk=pk)
    if request.method == 'POST':
        try:
            refund.process(user=request.user)
        except Exception as exc:
            messages.error(request, f'Unable to process refund: {exc}')
            return redirect('refunds')
        _log(request, 'process', 'Refund', refund.pk,
             f'Processed refund of {refund.amount} for booking {refund.booking.booking_id}')
        messages.success(request, 'Refund processed and posted to the ledger.')
    return redirect('refunds')


# ─── SUPER-ADMIN PAYMENT AMENDMENT ───────────────────────────────────────────
@login_required
@admin_or_above
@never_cache
def payment_edit_view(request, pk):
    """Correct a payment. Two different operations behind one route.

    **Live posting → amendment, super-admin only.** The ledger is reversed and
    reposted, the receipt superseded and reissued, and the change recorded on a
    ``PaymentAmendment`` row. Correcting money that is currently on the books is
    the narrowest privilege in the system.

    **Everything else → an ordinary edit, admin or above.** That covers a
    payment never verified, and one that was verified and then bounced,
    rejected or reversed: its receipt voucher and its reversal cancel out, so
    the ledger is unaffected by the correction. The gate matches the one that
    can bounce or reject a payment in the first place — whoever can bounce it
    can correct it.
    """
    payment = get_object_or_404(
        Payment.objects.select_related('booking', 'installment', 'received_into'), pk=pk)
    live = payment._has_live_ledger_exposure()

    if live and not _is_super_admin(request):
        messages.error(
            request,
            'Amending a payment that is currently posted to the ledger is '
            'restricted to Super Admin.')
        return redirect('payment_detail', pk=payment.pk)

    posted = live
    form_class = PaymentAmendmentForm if posted else PaymentBouncedEditForm

    if request.method == 'POST':
        form = form_class(request.POST, instance=payment)
        if form.is_valid():
            try:
                if posted:
                    amendment = amend_payment(
                        payment_pk=payment.pk,
                        changes=form.amendment_changes(),
                        reason=form.cleaned_data['amendment_reason'],
                        user=request.user,
                        notify_customer=form.cleaned_data.get('notify_customer', False),
                    )
                    _log(request, 'update', 'Payment', payment.payment_id,
                         f'Amended payment {payment.payment_id} '
                         f'(amendment #{amendment.sequence}, fields: '
                         f'{", ".join(amendment.changed_fields)}): {amendment.reason}')
                    if amendment.ledger_effect:
                        messages.success(
                            request,
                            f'Payment amended. Reversal '
                            f'{amendment.reversal_voucher.voucher_number} and corrected '
                            f'posting {amendment.repost_voucher.voucher_number} posted; '
                            f'receipt reissued as '
                            f'{amendment.new_receipt.receipt_number}.')
                    else:
                        messages.success(
                            request,
                            'Payment details updated. No financial field changed, '
                            'so the ledger was not touched.')
                else:
                    reopen = form.cleaned_data.get('return_to_pending')
                    form.save()
                    note = ''
                    if reopen:
                        # Only offered when the payment never posted — see
                        # PaymentBouncedEditForm for why.
                        payment.refresh_from_db()
                        payment.status = 'pending'
                        payment.verified_by = None
                        payment.verified_at = None
                        payment.save(update_fields=[
                            'status', 'verified_by', 'verified_at', 'updated_at'])
                        note = ' Returned to Pending Verification.'
                    _log(request, 'update', 'Payment', payment.payment_id,
                         f'Edited {payment.get_status_display().lower()} payment '
                         f'{payment.payment_id}.{note}')
                    messages.success(request, f'Payment updated.{note}')
                return redirect('payment_detail', pk=payment.pk)
            except ValidationError as exc:
                for message in getattr(exc, 'messages', [str(exc)]):
                    form.add_error(None, message)
    else:
        form = form_class(instance=payment)

    return render(request, 'payment_edit.html', {
        'form': form,
        'payment': payment,
        'is_amendment': posted,
        'can_return_to_pending': not payment._posted_receipt_exists(),
        'was_posted_and_reversed': (
            payment._posted_receipt_exists() and not live),
        'booking_delivered': bool(payment.booking.delivery_date),
        'amendments': payment.amendments.select_related(
            'reversal_voucher', 'repost_voucher', 'amended_by',
            'superseded_receipt', 'new_receipt').all(),
        'ledger_fields': PaymentAmendment.LEDGER_FIELDS,
    })


@login_required
@finance_or_above
def refund_suggestion_json_view(request, pk):
    """What a refund on this booking would default to, as JSON.

    The booking is chosen inside the refund form, so the suggestion has to be
    recalculated when that choice changes; it cannot be worked out when the
    page is first rendered.

    Returns the parts as well as the total so the form can show its working —
    a number appearing in the amount box with no explanation is worse than no
    number at all.
    """
    from django.http import JsonResponse

    from bookings.models import Booking

    booking = get_object_or_404(Booking.objects.select_related('customer'), pk=pk)
    probe = Refund(booking=booking, amount=0)
    collected = probe.total_paid
    already = probe.total_refunded
    refundable = probe.refundable_amount
    return JsonResponse({
        'booking': booking.booking_id,
        'collected': str(collected),
        'already_refunded': str(already),
        'refundable': str(refundable),
        'percentage': str(Refund.default_percentage()),
        'suggested': str(Refund.suggest_amount(booking)),
    })
