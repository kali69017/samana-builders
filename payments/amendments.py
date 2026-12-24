"""Super-admin amendment of a posted payment: reverse, correct, repost.

The ledger is append-only — a posted voucher is never rewritten — so a
correction is expressed as two new vouchers keyed on the amendment row's own
pk: a reversal of the payment's live posting, then a fresh posting of the
corrected figures. Both are internally balanced and ``Voucher.post`` refuses an
unbalanced voucher, so the trial balance ties after **every individual step**,
not merely at the end.

Order of operations, and why:

1. **Reverse first**, while the payment row still holds the old values — the
   reversal reads its amount from the live voucher, and
   ``Payment._amendment_permits_change`` refuses to let step 2 happen until
   this voucher is posted.
2. **Mutate the payment.** ``status`` is untouched (``verified`` → ``verified``),
   so neither branch of ``Payment.save`` fires: no ``_handle_verified_transition``,
   therefore no duplicate ``('Payment', pk)`` voucher, no duplicate receipt and
   **no customer notification**. That last point is deliberate — re-sending
   "your payment has been received" would read as a second payment.
3. **Repost** from the now-corrected row.
4. **Supersede the receipt** (the old number is kept and marked, never reused).
5. **Balance effects last**, because they aggregate from ``Payment`` rows and
   must see the final values.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from bookings.models import Booking, Installment
from finance.accounting import (
    post_payment_amendment_repost, post_payment_amendment_reversal,
)

from .models import Payment, PaymentAmendment, recompute_booking_balances

MIN_REASON_LENGTH = 10


def _scalar(value):
    """JSON-safe representation of a field value for the before/after diff."""
    if value is None:
        return None
    if isinstance(value, Decimal):
        return str(value)
    if hasattr(value, 'pk'):
        return value.pk
    if hasattr(value, 'isoformat'):
        return value.isoformat()
    if isinstance(value, (str, int, float, bool, dict, list)):
        return value
    return str(value)


def _diff(payment, changes):
    """Return ``(before, after, changed_field_names)`` for the proposed changes.

    A ``None`` for a non-nullable column is read as "not supplied", not as
    "set this to null" — an unfilled hidden input (``method_data``) would
    otherwise try to null a NOT NULL column.
    """
    before, after, changed = {}, {}, []
    for field in PaymentAmendment.AMENDABLE_FIELDS:
        if field not in changes:
            continue
        current = getattr(payment, field)
        proposed = changes[field]
        if proposed is None:
            try:
                nullable = Payment._meta.get_field(field).null
            except Exception:
                nullable = True
            if not nullable:
                continue
        # Compare FKs by pk so a fresh instance of the same row is not a change.
        current_key = getattr(current, 'pk', current)
        proposed_key = getattr(proposed, 'pk', proposed)
        if current_key == proposed_key:
            continue
        changed.append(field)
        before[field] = _scalar(current)
        after[field] = _scalar(proposed)
    return before, after, changed


def amend_payment(*, payment_pk, changes, reason, user, notify_customer=False):
    """Apply an audited correction to a verified, posted payment.

    Args:
        payment_pk: the payment to correct.
        changes: ``{field: value}`` limited to ``PaymentAmendment.AMENDABLE_FIELDS``.
        reason: mandatory free text, recorded permanently.
        user: the acting super-admin.
        notify_customer: when true, send the corrected receipt (and only that).

    Returns the saved :class:`~payments.models.PaymentAmendment`.
    Raises ``ValidationError`` and rolls everything back on any problem.
    """
    reason = (reason or '').strip()
    if len(reason) < MIN_REASON_LENGTH:
        raise ValidationError({
            'amendment_reason': f'A reason of at least {MIN_REASON_LENGTH} '
                                'characters is required.',
        })

    rejected = set(changes) - set(PaymentAmendment.AMENDABLE_FIELDS)
    if rejected:
        raise ValidationError(
            f'These fields cannot be amended: {", ".join(sorted(rejected))}.')

    with transaction.atomic():
        payment = (Payment.objects
                   .select_for_update()
                   .select_related('booking')
                   .get(pk=payment_pk))
        if payment.status != 'verified':
            raise ValidationError(
                'Only a verified payment can be amended. Use the reject, bounce '
                'or reverse actions for a payment in any other state.')

        before, after, changed = _diff(payment, changes)
        if not changed:
            # Also makes a double-submit harmless.
            raise ValidationError('Nothing was changed.')
        ledger_effect = bool(set(changed) & set(PaymentAmendment.LEDGER_FIELDS))

        # Lock every booking involved, lowest pk first, matching the
        # payment-then-booking lock order used by the verify/reverse views.
        booking_ids = {payment.booking_id}
        new_booking = changes.get('booking')
        if new_booking is not None:
            booking_ids.add(new_booking.pk)
        bookings = {
            b.pk: b for b in
            Booking.objects.select_for_update().filter(pk__in=booking_ids).order_by('pk')
        }

        amendment = PaymentAmendment.objects.create(
            payment=payment,
            sequence=payment.amendments.count() + 1,
            reason=reason,
            before=before,
            after=after,
            changed_fields=changed,
            ledger_effect=ledger_effect,
            amended_by=user,
        )

        old_booking_id = payment.booking_id
        old_installment_id = payment.installment_id
        reversal = repost = old_receipt = new_receipt = None

        # 1. Reverse the live posting while the row still holds the old values.
        if ledger_effect:
            reversal = post_payment_amendment_reversal(amendment)
            if reversal is None:
                raise ValidationError(
                    'This payment has no live posted voucher to reverse.')
            amendment.reversal_voucher = reversal
            amendment.save(update_fields=['reversal_voucher'])

        # 2. Mutate the payment. The amendment token is what lets this through.
        for field in changed:
            setattr(payment, field, changes[field])
        payment.save(amendment=amendment)

        # 3. Repost from the corrected row.
        if ledger_effect:
            repost = post_payment_amendment_repost(amendment)
            old_receipt, new_receipt = payment.supersede_receipt(amendment)
        elif payment.current_receipt is not None:
            # Descriptive-only change: the printed receipt may show the altered
            # text, so drop the cached PDF and let it regenerate. The fiscal
            # number is kept — a typo does not justify burning one.
            receipt = payment.current_receipt
            if receipt.pdf_file:
                receipt.pdf_file.delete(save=False)
                receipt.pdf_file = ''
                receipt.save(update_fields=['pdf_file'])

        # 4. Balance effects — old side first, then the new side.
        if old_booking_id != payment.booking_id and old_booking_id in bookings:
            recompute_booking_balances(bookings[old_booking_id])
        if old_installment_id and old_installment_id != payment.installment_id:
            old_installment = (Installment.objects
                               .select_for_update()
                               .filter(pk=old_installment_id)
                               .first())
            if old_installment is not None:
                old_installment.recalculate_paid_amount()
        payment._apply_balance_effects()

        amendment.repost_voucher = repost
        amendment.superseded_receipt = old_receipt
        amendment.new_receipt = new_receipt
        amendment.applied_at = timezone.now()
        amendment.save(update_fields=['repost_voucher', 'superseded_receipt',
                                      'new_receipt', 'applied_at'])

        if notify_customer and new_receipt is not None:
            _queue_receipt_notification(new_receipt)

    return amendment


def _queue_receipt_notification(receipt):
    """Send only the corrected-receipt notice, after the transaction commits.

    Deliberately not ``send_payment_confirmation``: that message opens "your
    payment has been received", which a customer would read as a second
    payment having been taken.
    """
    def _send():
        from notifications.services import NotificationService
        try:
            NotificationService.send_receipt_notification(receipt)
        except Exception:  # a broken channel must never undo a correction
            import logging
            logging.getLogger(__name__).exception(
                'Failed to send amended receipt notification for %s', receipt.pk)

    transaction.on_commit(_send)
