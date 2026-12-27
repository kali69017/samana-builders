from decimal import Decimal

from django import forms
from django.db.models import Sum
from .models import Payment, Refund
from bookings.models import Booking, Installment
from core.forms_base import BlankNumericModelForm


class PaymentForm(BlankNumericModelForm):
    #: Opt-out used only by PaymentAmendmentForm. Keeps the posted-payment
    #: guard in force for every other caller.
    allow_posted_amendment = False

    idempotency_key = forms.CharField(widget=forms.HiddenInput, required=False)
    payment_type = forms.ChoiceField(
        choices=[('', 'Select type...'), ('down_payment', 'Down Payment'), ('installment', 'Installment'),
                 ('advance', 'Advance'), ('final_payment', 'Final Payment'), ('late_fee', 'Late Fee'),
                 ('adjustment', 'Adjustment')],
        required=True, widget=forms.Select(attrs={'class': 'form-control'})
    )

    class Meta:
        model = Payment
        fields = ['booking', 'installment', 'received_into', 'amount', 'payment_date', 'payment_method',
                  'payment_type', 'reference_number', 'bank_name', 'cheque_number', 'cheque_date',
                  'notes', 'method_data']
        widgets = {
            'booking': forms.Select(attrs={'class': 'form-control', 'id': 'id_booking'}),
            'installment': forms.Select(attrs={'class': 'form-control'}),
            'received_into': forms.Select(attrs={'class': 'form-control'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'placeholder': ' ', 'step': '0.01', 'id': 'id_amount'}),
            'payment_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date', 'id': 'id_payment_date'}),
            'payment_method': forms.Select(attrs={'class': 'form-control', 'id': 'id_payment_method'}),
            'reference_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'bank_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'cheque_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'cheque_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': ' '}),
            'method_data': forms.HiddenInput(attrs={'id': 'id_method_data'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from finance.models import AccountHead
        self.fields['booking'].queryset = Booking.objects.filter(status__in=['pending', 'confirmed', 'active'])
        self.fields['installment'].queryset = Installment.objects.filter(status__in=['pending', 'overdue', 'partial'])
        self.fields['received_into'].queryset = AccountHead.objects.filter(
            is_leaf=True, is_active=True, account_kind__in=['cash', 'bank'],
        )
        self.fields['received_into'].required = True
        self.fields['installment'].required = False
        self.fields['reference_number'].required = False
        self.fields['notes'].required = False
        self.fields['bank_name'].required = False
        self.fields['cheque_number'].required = False
        self.fields['cheque_date'].required = False
        self.fields['method_data'].required = False

    def clean_amount(self):
        amount = self.cleaned_data.get('amount')
        if amount and amount <= 0:
            raise forms.ValidationError('Amount must be greater than 0')
        return amount

    def clean(self):
        cleaned = super().clean()
        if (self.instance and self.instance.pk
                and not self.allow_posted_amendment
                and self.instance._has_live_ledger_exposure()):
            changed = False
            if 'amount' in cleaned and cleaned['amount'] != self.instance.amount:
                changed = True
            if 'booking' in cleaned and cleaned['booking'].pk != self.instance.booking_id:
                changed = True
            if 'received_into' in cleaned and cleaned['received_into'].pk != self.instance.received_into_id:
                changed = True
            if 'payment_date' in cleaned and cleaned['payment_date'] != self.instance.payment_date:
                changed = True
            if 'payment_method' in cleaned and cleaned['payment_method'] != self.instance.payment_method:
                changed = True
            if changed:
                raise forms.ValidationError(
                    'A posted payment cannot be changed. '
                    'Reverse the payment and create a new one.'
                )
        method = cleaned.get('payment_method')
        account = cleaned.get('received_into')
        if account:
            from finance.accounting import validate_cash_bank_account
            try:
                validate_cash_bank_account(account, method)
            except forms.ValidationError as exc:
                self.add_error('received_into', exc)
        if method == 'cheque':
            if not cleaned.get('cheque_number'):
                raise forms.ValidationError('Cheque number is required for cheque payments')
            if not cleaned.get('bank_name'):
                raise forms.ValidationError('Bank name is required for cheque payments')
        
        # Validate installment belongs to the selected booking
        installment = cleaned.get('installment')
        booking = cleaned.get('booking')
        if installment and booking:
            if installment.plan.booking_id != booking.pk:
                raise forms.ValidationError('Selected installment does not belong to this booking.')
        
        # Validate amount doesn't exceed remaining balance
        if booking and cleaned.get('amount'):
            if cleaned['amount'] > booking.remaining_balance:
                # Allow but warn - overpayment is valid for advance
                pass
        
        return cleaned


class PaymentBouncedEditForm(PaymentForm):
    """Correct a payment that is not currently posted to the ledger.

    Covers a payment never verified, and one verified then bounced, rejected or
    reversed — in the latter case the receipt voucher and its reversal cancel
    out, so editing cannot untie the books.

    Adds the two cheque-failure fields, which neither of the other edit paths
    can reach: they are absent from ``PaymentForm.Meta.fields`` *and* from
    ``PaymentAmendment.AMENDABLE_FIELDS``.
    """

    class Meta(PaymentForm.Meta):
        fields = PaymentForm.Meta.fields + ['bounce_reason', 'bounce_fee']
        widgets = {
            **PaymentForm.Meta.widgets,
            'bounce_reason': forms.Textarea(attrs={
                'class': 'form-control', 'rows': 2, 'placeholder': ' '}),
            'bounce_fee': forms.NumberInput(attrs={
                'class': 'form-control', 'step': '0.01', 'min': '0'}),
        }

    return_to_pending = forms.BooleanField(
        required=False, initial=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        label='Return this payment to Pending Verification',
        help_text='Lets the payment be verified again — for example when a '
                  'cheque was marked bounced in error.',
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['bounce_reason'].required = False
        self.fields['bounce_fee'].required = False

        instance = self.instance if self.instance and self.instance.pk else None

        # Keep this payment's own booking/installment selectable even if they
        # no longer match PaymentForm's open-only querysets.
        if instance and instance.booking_id:
            self.fields['booking'].queryset = (
                Booking.objects.filter(status__in=['pending', 'confirmed', 'active'])
                | Booking.objects.filter(pk=instance.booking_id)
            ).distinct()
        if instance and instance.installment_id:
            self.fields['installment'].queryset = (
                Installment.objects.filter(status__in=['pending', 'overdue', 'partial'])
                | Installment.objects.filter(pk=instance.installment_id)
            ).distinct()

        # "Return to pending" is only sound for a payment that never posted.
        #
        # For one that WAS verified, re-verifying would not re-post:
        # post_source_voucher early-returns the existing ('Payment', pk)
        # voucher, the posted PaymentReversal stays, and booking_net_advances
        # excludes any payment carrying one. The payment would read verified
        # while adding nothing to the booking, and finance_integrity_check
        # flags exactly that. Collect again by recording a new payment.
        if instance is None or instance._posted_receipt_exists():
            self.fields.pop('return_to_pending', None)

    def clean_bounce_fee(self):
        fee = self.cleaned_data.get('bounce_fee')
        if fee is not None and fee < 0:
            raise forms.ValidationError('Bounce fee cannot be negative.')
        # The field is optional (``required = False`` above), so clearing it
        # cleans to None — but ``Payment.bounce_fee`` is NOT NULL with a
        # ``default=0``, and a model default applies only when the attribute is
        # *absent*, never when it is explicitly None. Returning None here wrote
        # NULL and raised IntegrityError, losing every other edit in the submit.
        # Matches InstallmentForm.clean_late_fee.
        return fee if fee is not None else Decimal('0')

    def clean_return_to_pending(self):
        reopen = self.cleaned_data.get('return_to_pending')
        if not reopen:
            return False
        instance = self.instance
        if instance and instance.pk and instance._posted_receipt_exists():
            raise forms.ValidationError(
                'This payment was posted to the ledger and reversed, so it '
                'cannot be re-verified. Record a new payment instead.')
        return True


class PaymentAmendmentForm(PaymentForm):
    """Super-admin correction of a posted payment.

    Validation only — ``save()`` is deliberately unavailable, because saving
    through the form would skip the reverse-and-repost sequence and leave the
    ledger disagreeing with the payment. Use
    ``payments.amendments.amend_payment``.
    """
    allow_posted_amendment = True

    amendment_reason = forms.CharField(
        min_length=10,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3,
                                     'placeholder': ' '}),
        label='Reason for the amendment',
        help_text='Required, at least 10 characters. Recorded permanently '
                  'against this payment and shown in the audit trail.',
    )
    notify_customer = forms.BooleanField(
        required=False, initial=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        label='Send the corrected receipt to the customer',
        help_text='Off by default. The original payment confirmation is never resent.',
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # PaymentForm narrows `booking` to open bookings; an amended payment's
        # booking may be completed or delivered, which would make the form
        # unsubmittable. Keep the current booking selectable.
        if self.instance and self.instance.pk and self.instance.booking_id:
            self.fields['booking'].queryset = (
                Booking.objects.filter(status__in=['pending', 'confirmed', 'active'])
                | Booking.objects.filter(pk=self.instance.booking_id)
            ).distinct()
        # Likewise for the allocated installment.
        if self.instance and self.instance.pk and self.instance.installment_id:
            self.fields['installment'].queryset = (
                Installment.objects.filter(status__in=['pending', 'overdue', 'partial'])
                | Installment.objects.filter(pk=self.instance.installment_id)
            ).distinct()

    def amendment_changes(self):
        """The subset of cleaned data that may be passed to ``amend_payment``."""
        from .models import PaymentAmendment
        return {
            field: self.cleaned_data[field]
            for field in PaymentAmendment.AMENDABLE_FIELDS
            if field in self.cleaned_data
        }

    def save(self, commit=True):
        raise NotImplementedError(
            'Use payments.amendments.amend_payment() so the ledger is '
            'reversed and reposted.')


class RefundForm(BlankNumericModelForm):
    idempotency_key = forms.CharField(widget=forms.HiddenInput, required=False)

    class Meta:
        model = Refund
        fields = ['booking', 'paid_from', 'amount', 'reason', 'refund_method', 'refund_date',
                  'supporting_document', 'notes']
        widgets = {
            'booking': forms.Select(attrs={'class': 'form-control'}),
            'paid_from': forms.Select(attrs={'class': 'form-control'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'placeholder': ' '}),
            'reason': forms.Select(attrs={'class': 'form-control'}),
            'refund_method': forms.Select(attrs={'class': 'form-control'}),
            'refund_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'supporting_document': forms.ClearableFileInput(attrs={'class': 'form-control'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': ' '}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from finance.models import AccountHead
        self.fields['booking'].queryset = Booking.objects.select_related('customer').all()
        self.fields['paid_from'].queryset = AccountHead.objects.filter(
            is_leaf=True, is_active=True, account_kind__in=['cash', 'bank'],
        )
        self.fields['paid_from'].required = True
        self.fields['notes'].required = False
        self.fields['refund_date'].required = False
        self.fields['supporting_document'].required = False

    def clean_amount(self):
        amount = self.cleaned_data.get('amount')
        if amount is not None and amount <= 0:
            raise forms.ValidationError('Amount must be greater than 0')
        return amount

    def clean(self):
        cleaned = super().clean()
        account = cleaned.get('paid_from')
        if account:
            from finance.accounting import validate_cash_bank_account
            try:
                validate_cash_bank_account(account, cleaned.get('refund_method'))
            except forms.ValidationError as exc:
                self.add_error('paid_from', exc)
        amount = cleaned.get('amount')
        booking = cleaned.get('booking')
        if amount and booking:
            total_paid = booking.payments.filter(status='verified').aggregate(
                t=Sum('amount'))['t'] or 0
            refund_qs = Refund.objects.filter(booking_id=booking.pk).exclude(status='rejected')
            if self.instance and self.instance.pk:
                refund_qs = refund_qs.exclude(pk=self.instance.pk)
            total_refunded = refund_qs.aggregate(t=Sum('amount'))['t'] or 0
            refundable = max(total_paid - total_refunded, 0)
            if amount > refundable:
                raise forms.ValidationError(
                    f'Refund amount cannot exceed the refundable amount '
                    f'(Rs. {refundable}) for this booking.'
                )
        return cleaned


class PaymentFilterForm(forms.Form):
    STATUS_CHOICES = [
        ('', 'All Statuses'),
        ('pending', 'Pending'),
        ('verified', 'Verified'),
        ('rejected', 'Rejected'),
        ('draft', 'Draft'),
        ('bounced', 'Bounced'),
    ]
    
    status = forms.ChoiceField(choices=STATUS_CHOICES, required=False,
                               widget=forms.Select(attrs={'class': 'form-control'}))
    method = forms.ChoiceField(
        choices=[('', 'All Methods')] + list(Payment.METHOD_CHOICES),
        required=False,
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    date_from = forms.DateField(required=False,
                                widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}))
    date_to = forms.DateField(required=False,
                              widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}))