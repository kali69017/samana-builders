from decimal import Decimal

from django.db import models, transaction
from django.contrib.auth.models import User
from django.utils import timezone
from bookings.models import Booking, Installment


def recompute_booking_balances(booking):
    """Re-derive a booking's advance, status and installment plan from its rows.

    Extracted from ``Payment._apply_balance_effects`` so an amendment that
    moves a payment between bookings can recompute the *old* booking with
    exactly the same logic as the new one.
    """
    booking.recalculate_advance_paid()
    if booking.remaining_balance <= 0:
        new_status = 'completed'
    elif booking.delivery_date is None and booking.status == 'completed':
        new_status = 'active'
    else:
        new_status = booking.status
    if new_status != booking.status:
        booking.status = new_status
        booking.save(update_fields=['status', 'updated_at'])
    if hasattr(booking, 'installment_plan'):
        booking.installment_plan.recalculate()


class PaymentQuerySet(models.QuerySet):
    def update(self, **kwargs):
        # Deliberately NOT relaxed for amendments: the bulk path stays hard
        # blocked for everyone. The amendment service always goes through
        # instance.save(amendment=...), which is the audited route.
        protected = {
            'amount', 'booking', 'booking_id', 'received_into', 'received_into_id',
            'payment_date', 'payment_method',
        } & set(kwargs)
        if protected:
            from django.core.exceptions import ValidationError
            from finance.models import Voucher
            payment_ids = list(self.values_list('pk', flat=True))
            posted = set(Voucher.objects.filter(
                reference_type='Payment', reference_id__in=payment_ids,
                status='posted').values_list('reference_id', flat=True))
            reversed_out = set(Voucher.objects.filter(
                reference_type='PaymentReversal', reference_id__in=payment_ids,
                status='posted').values_list('reference_id', flat=True))
            # Only a *live* posting is protected — see
            # Payment._has_live_ledger_exposure.
            if posted - reversed_out:
                raise ValidationError(
                    'A posted payment cannot be changed. '
                    'Reverse the payment and create a new one.'
                )
        return super().update(**kwargs)


class Payment(models.Model):
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('pending', 'Pending Verification'),
        ('under_clearing', 'Under Clearing'),
        ('verified', 'Verified'),
        ('rejected', 'Rejected'),
        ('bounced', 'Bounced'),
        ('reversed', 'Reversed'),
        ('partially_applied', 'Partially Applied'),
    ]
    
    METHOD_CHOICES = [
        ('cash', 'Cash'),
        ('bank_transfer', 'Bank Transfer'),
        ('cheque', 'Cheque'),
        ('online', 'Online Payment'),
        ('jazzcash', 'JazzCash'),
        ('easypaisa', 'Easypaisa'),
        ('raast', 'Raast Transfer'),
    ]
    
    PAYMENT_TYPE_CHOICES = [
        ('down_payment', 'Down Payment'),
        ('installment', 'Installment'),
        ('full_payment', 'Full Payment'),
        ('advance', 'Advance'),
        ('final_payment', 'Final Payment'),
        ('late_fee', 'Late Fee'),
        ('adjustment', 'Adjustment'),
        ('other', 'Other'),
    ]
    
    payment_id = models.CharField(max_length=20, unique=True, editable=False)
    idempotency_key = models.CharField(max_length=64, unique=True, null=True, blank=True)
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name='payments')
    installment = models.ForeignKey(Installment, on_delete=models.SET_NULL, null=True, blank=True, related_name='payments')
    received_into = models.ForeignKey(
        'finance.AccountHead', on_delete=models.PROTECT, null=True, blank=True,
        related_name='payments_received_into',
        help_text='Cash or bank account that received this payment.',
    )
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    payment_date = models.DateField()
    payment_method = models.CharField(max_length=20, choices=METHOD_CHOICES, default='cash')
    payment_type = models.CharField(max_length=20, choices=PAYMENT_TYPE_CHOICES, default='other')
    reference_number = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    
    # Cheque fields
    bank_name = models.CharField(max_length=100, blank=True)
    cheque_number = models.CharField(max_length=50, blank=True)
    cheque_date = models.DateField(null=True, blank=True)
    clearance_date = models.DateField(null=True, blank=True)
    bounce_reason = models.TextField(blank=True)
    bounce_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    
    method_data = models.JSONField(default=dict, blank=True, help_text="Method-specific payment details")
    unallocated_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    notes = models.TextField(blank=True)
    receipt_generated = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    verified_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='payments_verified')
    verified_at = models.DateTimeField(null=True, blank=True)

    objects = PaymentQuerySet.as_manager()

    def _posted_receipt_exists(self):
        """True if this payment has *ever* posted a receipt voucher.

        Note this stays true forever once verified, because the ledger is
        append-only — a reversal is a separate voucher, never an un-posting. Use
        :meth:`_has_live_ledger_exposure` to ask whether the payment still moves
        the books.
        """
        if not self.pk:
            return False
        from finance.models import Voucher
        return Voucher.objects.filter(
            reference_type='Payment', reference_id=self.pk, status='posted').exists()

    def _has_live_ledger_exposure(self):
        """True while this payment still moves the books.

        Posted **and not yet reversed**. A bounced, rejected or reversed payment
        has both a posted receipt voucher *and* a posted reversal, so its net
        effect on the ledger is nil — correcting such a payment cannot untie the
        trial balance, and so does not need the reverse-and-repost amendment
        machinery. Only a live posting does.

        This is the test the immutability guards use. ``_posted_receipt_exists``
        would lock a payment forever once it had been verified, even after the
        money had been reversed back out.
        """
        if not self.pk:
            return False
        from finance.models import Voucher
        if not Voucher.objects.filter(
                reference_type='Payment', reference_id=self.pk,
                status='posted').exists():
            return False
        reversed_out = Voucher.objects.filter(
            reference_type='PaymentReversal', reference_id=self.pk,
            status='posted').exists()
        return not reversed_out

    def _amendment_permits_change(self, amendment):
        """True only for a live amendment of *this* payment that has already
        reversed the old posting.

        Requiring the reversing voucher to be posted first is what makes the
        amendment path safe: a posted payment structurally cannot be mutated
        until its previous posting has left the ledger, so the trial balance
        cannot come untied through here. A truthy non-model value (``True``,
        a pk, an amendment belonging to another payment) fails every clause.
        """
        if amendment is None or not getattr(amendment, 'pk', None):
            return False
        if getattr(amendment, 'payment_id', None) != self.pk:
            return False
        if getattr(amendment, 'applied_at', 'missing') is not None:
            return False
        from finance.models import Voucher
        return Voucher.objects.filter(
            reference_type='PaymentAmendmentReversal',
            reference_id=amendment.pk, status='posted').exists()

    def _assert_posted_payment_immutable(self, previous, amendment=None):
        # Keyed on *live* exposure: a reversed payment contributes nothing to the
        # ledger, so correcting it is safe and needs no amendment.
        if not previous or not self._has_live_ledger_exposure():
            return
        if self._amendment_permits_change(amendment):
            return
        new_payment_date = self.payment_date
        if isinstance(new_payment_date, str):
            from django.utils.dateparse import parse_date
            new_payment_date = parse_date(new_payment_date)
        if (
            previous['amount'] != self.amount
            or previous['booking_id'] != self.booking_id
            or previous['received_into_id'] != self.received_into_id
            or previous['payment_date'] != new_payment_date
            or previous['payment_method'] != self.payment_method
        ):
            from django.core.exceptions import ValidationError
            raise ValidationError(
                'A posted payment cannot be changed. '
                'Reverse the payment and create a new one.'
            )

    def save(self, *args, amendment=None, **kwargs):
        """``amendment`` is the super-admin correction token — see
        ``payments.amendments.amend_payment``. It is keyword-only, is never
        forwarded to the database layer, and is the *only* way a posted
        payment's financial fields may change.
        """
        previous = None
        previous_status = None
        if self.pk:
            previous = Payment.objects.filter(pk=self.pk).values(
                'status', 'amount', 'booking_id', 'received_into_id',
                'payment_date', 'payment_method').first()
            if previous:
                previous_status = previous['status']
                self._assert_posted_payment_immutable(previous, amendment=amendment)
        update_fields = kwargs.get('update_fields')
        status_saved = update_fields is None or 'status' in update_fields
        if not self.payment_id:
            from core.models import IdSequence
            with transaction.atomic():
                self.payment_id = IdSequence.allocate('PAY', Payment, 'payment_id')
        with transaction.atomic():
            super().save(*args, **kwargs)
            if status_saved and previous_status != 'verified' and self.status == 'verified':
                self._handle_verified_transition()
            elif status_saved and previous_status == 'verified' and self.status in (
                    'rejected', 'bounced', 'reversed'):
                self.post_reversal()

    @property
    def current_receipt(self):
        """The receipt in force — the newest one that has not been superseded."""
        return self.receipts.filter(is_superseded=False).order_by('-id').first()

    def _ensure_receipt(self):
        # Must look at the *current* receipt, not the oldest: after an
        # amendment the original is superseded, and returning it here would
        # resurrect a withdrawn document.
        receipt = self.current_receipt
        if receipt is None:
            receipt = Receipt.objects.create(
                payment=self, receipt_date=self.payment_date,
                generated_by=self.verified_by or self.created_by,
            )
        if not self.receipt_generated:
            self.receipt_generated = True
            Payment.objects.filter(pk=self.pk).update(receipt_generated=True)
        return receipt

    def supersede_receipt(self, amendment):
        """Withdraw the current receipt and issue a replacement.

        The superseded number is kept and marked, never reused — that is what a
        fiscal document sequence requires. Returns ``(old, new)``.
        """
        old = self.current_receipt
        new = Receipt.objects.create(
            payment=self,
            receipt_date=self.payment_date,
            generated_by=amendment.amended_by,
            amendment=amendment,
            receipt_template=old.receipt_template if old else 'standard',
        )
        if old is not None:
            old.is_superseded = True
            old.superseded_by = new
            old.superseded_at = timezone.now()
            old.superseded_reason = amendment.reason
            old.save(update_fields=['is_superseded', 'superseded_by',
                                    'superseded_at', 'superseded_reason'])
        return old, new

    def _apply_balance_effects(self):
        """Recompute booking and installment balances from payment rows."""
        from django.db.models import Sum
        booking = Booking.objects.select_for_update().get(pk=self.booking_id)
        if self.installment_id:
            installment = Installment.objects.select_for_update().get(
                pk=self.installment_id)
            installment.recalculate_paid_amount()
            total = installment.amount + installment.late_fee
            verified = installment.payments.filter(status='verified').aggregate(
                total=Sum('amount'))['total'] or Decimal('0.00')
            unallocated = max(verified - total, Decimal('0.00'))
            if unallocated != self.unallocated_amount:
                self.unallocated_amount = unallocated
                Payment.objects.filter(pk=self.pk).update(
                    unallocated_amount=unallocated)
        recompute_booking_balances(booking)

    def _handle_verified_transition(self):
        if isinstance(self.payment_date, str):
            from django.utils.dateparse import parse_date
            self.payment_date = parse_date(self.payment_date)
        voucher = self.post_to_ledger()
        receipt = self._ensure_receipt()
        self._apply_balance_effects()
        from notifications.services import NotificationService
        NotificationService.send_payment_confirmation(self)
        NotificationService.send_receipt_notification(receipt)
        return voucher

    def post_to_ledger(self):
        """Post the receipt voucher only for a verified payment."""
        if self.status != 'verified':
            return None
        from finance.accounting import post_payment
        return post_payment(self)

    def post_reversal(self):
        """Post the inverse receipt voucher after verification is undone."""
        if self.status not in ('rejected', 'bounced', 'reversed'):
            return None
        from finance.accounting import post_payment_reversal
        voucher = post_payment_reversal(self)
        self._apply_balance_effects()
        return voucher
    
    def delete(self, *args, **kwargs):
        from finance.accounting import block_source_delete
        block_source_delete(self, 'Payment')
        return super().delete(*args, **kwargs)

    def __str__(self):
        return f"{self.payment_id} - {self.booking.booking_id}"
    
    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status']),
            models.Index(fields=['payment_date']),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name='payment_amount_positive',
            ),
        ]


class PaymentAllocation(models.Model):
    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name='allocations')
    installment = models.ForeignKey(Installment, on_delete=models.CASCADE, related_name='allocations')
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    allocated_at = models.DateTimeField(auto_now_add=True)
    allocated_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    
    class Meta:
        unique_together = ['payment', 'installment']


class Refund(models.Model):
    idempotency_key = models.CharField(max_length=64, unique=True, null=True, blank=True)
    REASON_CHOICES = [
        ('cancellation', 'Booking Cancellation'),
        ('overpayment', 'Overpayment'),
        ('booking_transfer', 'Booking Transfer'),
        ('other', 'Other'),
    ]

    METHOD_CHOICES = [
        ('cash', 'Cash'),
        ('bank_transfer', 'Bank Transfer'),
        ('cheque', 'Cheque'),
        ('online', 'Online Payment'),
        ('easypaisa', 'Easypaisa'),
        ('raast', 'Raast Transfer'),
    ]

    STATUS_CHOICES = [
        ('pending', 'Pending Approval'),
        ('approved', 'Approved'),
        ('processed', 'Processed'),
        ('rejected', 'Rejected'),
    ]

    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name='refunds')
    original_payment = models.ForeignKey(Payment, on_delete=models.SET_NULL, null=True, blank=True)
    paid_from = models.ForeignKey(
        'finance.AccountHead', on_delete=models.PROTECT, null=True, blank=True,
        related_name='refunds_paid_from',
        help_text='Cash or bank account used to pay this refund.',
    )
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    reason = models.CharField(max_length=30, choices=REASON_CHOICES)
    refund_method = models.CharField(max_length=20, choices=METHOD_CHOICES, default='bank_transfer')
    refund_date = models.DateField(null=True, blank=True)
    supporting_document = models.FileField(upload_to='refunds/%Y/%m/', blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    approved_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='refunds_approved')
    processed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='refunds_processed')
    processed_date = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # ─── Computed helpers ──────────────────────────────────────────────────────
    @property
    def project(self):
        return self.booking.plot.project if self.booking and self.booking.plot_id else None

    @property
    def plot(self):
        return self.booking.plot if self.booking and self.booking.plot_id else None

    @property
    def total_paid(self):
        """Sum of verified payments received on the booking."""
        if not self.booking_id:
            return 0
        from django.db.models import Sum
        total = self.booking.payments.filter(status='verified').aggregate(t=Sum('amount'))['t']
        return total or 0

    @property
    def total_refunded(self):
        """Sum of all refunds on this booking excluding rejected ones.

        When computing for a stored refund, excludes the current instance so a
        refund does not cap itself during validation (its own amount must not
        reduce the available-for-refund it is checked against).
        """
        if not self.booking_id:
            return 0
        from django.db.models import Sum
        qs = Refund.objects.filter(booking_id=self.booking_id).exclude(
            status='rejected')
        if self.pk:
            qs = qs.exclude(pk=self.pk)
        total = qs.aggregate(t=Sum('amount'))['t']
        return total or 0

    @property
    def refundable_amount(self):
        """Maximum amount still refundable for this booking (never negative)."""
        return max(self.total_paid - self.total_refunded, 0)

    @staticmethod
    def default_percentage():
        """The configured default, as a Decimal. 60 unless changed."""
        from core.models import CompanySettings
        from decimal import Decimal
        return Decimal(CompanySettings.load().refund_percentage or 0)

    @classmethod
    def suggest_amount(cls, booking):
        """What to refund by default on `booking`.

        The configured share of money COLLECTED and not already refunded —
        deliberately not a share of the booking total. On a 500,000 booking
        with 264,000 collected, 60% is 158,400, not 300,000.

        A suggestion, not a limit: the hard ceiling stays `refundable_amount`,
        and whoever raises the refund can type a different figure.
        """
        from decimal import Decimal, ROUND_HALF_UP
        probe = cls(booking=booking, amount=Decimal('0'))
        refundable = Decimal(probe.refundable_amount or 0)
        share = (refundable * cls.default_percentage()) / Decimal('100')
        return share.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

    @property
    def refund_percentage(self):
        """Share of the total verified paid amount that this refund represents."""
        if not self.total_paid:
            return 0
        return (self.amount / self.total_paid) * 100

    # ─── Validation ────────────────────────────────────────────────────────────
    def clean(self):
        from django.core.exceptions import ValidationError
        refundable = self.refundable_amount
        if self.amount is not None and self.amount > refundable:
            raise ValidationError({
                'amount': f'Refund amount Rs. {self.amount} cannot exceed the '
                          f'refundable amount Rs. {refundable} for this booking.'
            })

    # ─── Workflow ──────────────────────────────────────────────────────────────
    def validate_refund_limit(self):
        """Raise if this refund's amount exceeds the currently refundable amount."""
        from django.core.exceptions import ValidationError
        refundable = self.refundable_amount
        if self.amount is not None and self.amount > refundable:
            raise ValidationError(
                f'Refund amount Rs. {self.amount} cannot exceed the '
                f'refundable amount Rs. {refundable} for this booking.'
            )

    def apply_approval(self, user=None):
        """Apply the financial effect of an approved refund.

        Money returned to the customer reduces the booking's advance_paid
        (and thus restores the remaining balance). This keeps the booking
        balance, payment ledger, and receivables consistent with the money
        actually held. Safe to call on approval.
        """
        self.validate_refund_limit()
        from decimal import Decimal
        booking = self.booking
        amount = Decimal(self.amount or 0)
        if booking and amount > 0:
            # Reduce money held on the booking by the refunded amount.
            booking.advance_paid = max(booking.advance_paid - amount, Decimal('0'))
            booking.save(update_fields=['advance_paid', 'updated_at'])
        self.status = 'approved'
        self.approved_by = user
        if not self.processed_date:
            self.processed_date = timezone.now()
        self.save(update_fields=['status', 'approved_by', 'processed_date', 'notes', 'updated_at'])

    def reject(self, notes='', user=None):
        self.status = 'rejected'
        if notes:
            self.notes = notes
        self.save(update_fields=['status', 'notes', 'updated_at'])

    def post_to_ledger(self):
        """Post through the central finance posting service (idempotent)."""
        from finance.accounting import post_refund
        return post_refund(self)

    def process(self, user=None):
        """Mark the approved refund as processed and post it to the ledger exactly once."""
        from django.core.exceptions import ValidationError
        from finance.models import Voucher

        if self.status != 'approved':
            raise ValidationError('Only an approved refund can be processed.')

        # Guard: never double-post to the ledger.
        already_posted = Voucher.objects.filter(
            reference_type='Refund', reference_id=self.pk
        ).exists()

        self.status = 'processed'
        self.processed_by = user
        self.processed_date = timezone.now()
        self.save(update_fields=['status', 'processed_by', 'processed_date', 'notes', 'updated_at'])

        if not already_posted:
            self.post_to_ledger()
        return self

    def mark_processed(self, user=None):
        """Alias for :meth:`process`."""
        return self.process(user=user)

    def delete(self, *args, **kwargs):
        from finance.accounting import block_source_delete
        block_source_delete(self, 'Refund')
        return super().delete(*args, **kwargs)

    def __str__(self):
        return f"Refund for {self.booking.booking_id} - {self.get_status_display()}"

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name='refund_amount_positive',
            ),
        ]


class PaymentAmendment(models.Model):
    """One audited super-admin correction of a posted payment.

    Why this model exists at all: ``finance.Voucher`` is unique on
    ``(reference_type, reference_id)`` and ``post_source_voucher`` returns an
    existing voucher untouched, so a payment's own ``('Payment', pk)`` voucher
    can never be re-posted, and ``('PaymentReversal', pk)`` is single-use (and
    semantically means "this payment is dead" — ``booking_net_advances``
    excludes such payments). Keying the two correcting vouchers on *this row's*
    pk instead gives every amendment a fresh, idempotent key, so a payment can
    be corrected any number of times while the original voucher survives
    verbatim as the record of what was first posted.
    """

    #: Changing one of these rewrites the ledger: reverse, repost, reissue receipt.
    LEDGER_FIELDS = ('amount', 'booking', 'received_into', 'payment_date',
                     'payment_method')
    #: No voucher (installments are not accounted for individually), but
    #: balances on the old and new installment must be re-derived.
    ALLOCATION_FIELDS = ('installment',)
    #: Audit-only. These never trip the immutability guards.
    DESCRIPTIVE_FIELDS = ('payment_type', 'reference_number', 'bank_name',
                          'cheque_number', 'cheque_date', 'notes', 'method_data')
    AMENDABLE_FIELDS = LEDGER_FIELDS + ALLOCATION_FIELDS + DESCRIPTIVE_FIELDS

    payment = models.ForeignKey(
        Payment, on_delete=models.PROTECT, related_name='amendments')
    sequence = models.PositiveIntegerField(
        help_text='1 for the first amendment of this payment, 2 for the next...')
    reason = models.TextField(help_text='Why the payment was corrected. Permanent.')
    before = models.JSONField(default=dict, blank=True)
    after = models.JSONField(default=dict, blank=True)
    changed_fields = models.JSONField(default=list, blank=True)
    ledger_effect = models.BooleanField(
        default=False,
        help_text='True when a financial field changed and vouchers were written.')
    reversal_voucher = models.ForeignKey(
        'finance.Voucher', on_delete=models.PROTECT, null=True, blank=True,
        related_name='payment_amendment_reversals')
    repost_voucher = models.ForeignKey(
        'finance.Voucher', on_delete=models.PROTECT, null=True, blank=True,
        related_name='payment_amendment_reposts')
    superseded_receipt = models.ForeignKey(
        'payments.Receipt', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='superseded_by_amendment')
    new_receipt = models.ForeignKey(
        'payments.Receipt', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='issued_by_amendment')
    amended_by = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name='payment_amendments')
    created_at = models.DateTimeField(auto_now_add=True)
    applied_at = models.DateTimeField(
        null=True, blank=True,
        help_text='Set once the correction has been fully applied.')

    class Meta:
        ordering = ['payment', 'sequence']
        constraints = [
            models.UniqueConstraint(
                fields=['payment', 'sequence'],
                name='payment_amendment_sequence_unique',
            ),
        ]

    def delete(self, *args, **kwargs):
        from django.core.exceptions import ValidationError
        raise ValidationError(
            'Payment amendments are an audit record and cannot be deleted.')

    @property
    def diff(self):
        """``[(field, before, after), ...]`` for display."""
        return [
            (field, self.before.get(field), self.after.get(field))
            for field in (self.changed_fields or [])
        ]

    def __str__(self):
        return f'Amendment #{self.sequence} of {self.payment.payment_id}'


class Receipt(models.Model):
    receipt_id = models.CharField(max_length=20, unique=True, editable=False)
    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name='receipts')
    receipt_number = models.CharField(max_length=50, blank=True, unique=True)
    receipt_date = models.DateField(default=None, null=True, blank=True)
    generated_at = models.DateTimeField(auto_now_add=True)
    generated_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    receipt_template = models.CharField(max_length=50, default='standard')
    pdf_file = models.FileField(upload_to='receipts/%Y/%m/', blank=True)
    is_duplicate = models.BooleanField(default=False)
    cancellation_reason = models.TextField(blank=True)
    # ── Supersession (super-admin amendment) ─────────────────────────────────
    # A superseded receipt keeps its fiscal number forever — the number is
    # never reused — and is replaced by `superseded_by`. This is distinct from
    # `cancellation_reason` / `is_duplicate`, which belong to the bounce flow.
    is_superseded = models.BooleanField(default=False)
    superseded_by = models.OneToOneField(
        'self', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='supersedes')
    superseded_at = models.DateTimeField(null=True, blank=True)
    superseded_reason = models.TextField(blank=True)
    amendment = models.ForeignKey(
        'payments.PaymentAmendment', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='receipts_issued',
        help_text='The amendment that issued this replacement receipt.')
    
    def save(self, *args, **kwargs):
        if not self.receipt_id:
            from django.db import transaction
            from core.models import IdSequence
            with transaction.atomic():
                self.receipt_id = IdSequence.allocate('RCP', Receipt, 'receipt_id')

        if not self.receipt_date:
            if self.payment and self.payment.payment_date:
                self.receipt_date = self.payment.payment_date
            else:
                # `timezone.localdate()`, not `date.today()`. The containers run
                # UTC (no TZ is set in the Dockerfile or compose file) while the
                # business runs Asia/Karachi, so between 00:00 and 05:00 PKT
                # `date.today()` is still *yesterday* — and for the five hours
                # after midnight on 1 July that puts a receipt in the fiscal
                # year which closed that morning. `localdate()` honours
                # settings.TIME_ZONE regardless of the container clock.
                self.receipt_date = timezone.localdate()

        if not self.receipt_number:
            from django.db import transaction
            ref_date = self.receipt_date or timezone.localdate()
            if ref_date.month >= 7:
                fy_start = ref_date.year
                fy_end = ref_date.year + 1
            else:
                fy_start = ref_date.year - 1
                fy_end = ref_date.year
            fy_short = f'{str(fy_start)[2:]}-{str(fy_end)[2:]}'
            prefix = f'RCP-FY{fy_short}/'
            with transaction.atomic():
                last = Receipt.objects.select_for_update().filter(receipt_number__startswith=prefix).order_by('-receipt_number').first()
                if last:
                    try:
                        next_num = int(last.receipt_number.rsplit('/', 1)[1]) + 1
                    except (ValueError, IndexError):
                        next_num = 1
                else:
                    next_num = 1
            self.receipt_number = f'{prefix}{str(next_num).zfill(5)}'

        super().save(*args, **kwargs)
    
    def __str__(self):
        return f"{self.receipt_number} - {self.payment.payment_id}"
    
    class Meta:
        verbose_name_plural = 'Receipts'


class PaymentAttachment(models.Model):
    ATTACHMENT_TYPES = [
        ('cheque_image', 'Cheque Image'),
        ('payment_screenshot', 'Payment Screenshot'),
        ('receipt_image', 'Receipt Image'),
        ('other', 'Other'),
    ]
    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name='attachments')
    file = models.FileField(upload_to='payments/%Y/%m/')
    attachment_type = models.CharField(max_length=30, choices=ATTACHMENT_TYPES)
    filename = models.CharField(max_length=255)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    uploaded_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)

    def __str__(self):
        return f"{self.filename} - {self.payment.payment_id}"