from rest_framework import serializers
from django.db.models import Sum
from .models import (
    Payment, PaymentAmendment, Receipt, Refund, PaymentAllocation, PaymentAttachment,
)


# ─── ATTACHMENTS ─────────────────────────────────────────────────────────────────

class PaymentAttachmentSerializer(serializers.ModelSerializer):
    uploaded_by_name = serializers.CharField(source='uploaded_by.username', read_only=True, allow_null=True)
    file_url = serializers.SerializerMethodField()

    class Meta:
        model = PaymentAttachment
        fields = ['id', 'payment', 'file', 'file_url', 'attachment_type', 'filename', 'uploaded_at', 'uploaded_by', 'uploaded_by_name']
        read_only_fields = ['id', 'uploaded_at', 'uploaded_by']

    def get_file_url(self, obj):
        request = self.context.get('request')
        if obj.file and request:
            return request.build_absolute_uri(obj.file.url)
        return None


# ─── RECEIPTS ────────────────────────────────────────────────────────────────────

class PaymentAmendmentSerializer(serializers.ModelSerializer):
    """Read-only view of an audited payment correction."""
    amended_by_name = serializers.CharField(
        source='amended_by.get_full_name', read_only=True, allow_null=True)
    payment_ref = serializers.CharField(source='payment.payment_id', read_only=True)
    reversal_voucher_number = serializers.CharField(
        source='reversal_voucher.voucher_number', read_only=True, allow_null=True)
    repost_voucher_number = serializers.CharField(
        source='repost_voucher.voucher_number', read_only=True, allow_null=True)
    new_receipt_number = serializers.CharField(
        source='new_receipt.receipt_number', read_only=True, allow_null=True)
    superseded_receipt_number = serializers.CharField(
        source='superseded_receipt.receipt_number', read_only=True, allow_null=True)

    class Meta:
        model = PaymentAmendment
        fields = ['id', 'payment', 'payment_ref', 'sequence', 'reason',
                  'before', 'after', 'changed_fields', 'ledger_effect',
                  'reversal_voucher', 'reversal_voucher_number',
                  'repost_voucher', 'repost_voucher_number',
                  'superseded_receipt', 'superseded_receipt_number',
                  'new_receipt', 'new_receipt_number',
                  'amended_by', 'amended_by_name', 'created_at', 'applied_at']
        # Everything is read-only: an amendment is only ever created by the
        # amend_payment service, never by deserialising user input.
        read_only_fields = fields


class ReceiptSerializer(serializers.ModelSerializer):
    generated_by_name = serializers.CharField(source='generated_by.username', read_only=True, allow_null=True)
    
    class Meta:
        model = Receipt
        fields = ['id', 'receipt_id', 'receipt_number', 'payment', 'receipt_date',
                  'generated_at', 'generated_by', 'generated_by_name',
                  'receipt_template', 'is_duplicate', 'cancellation_reason']
        read_only_fields = ['id', 'receipt_id', 'receipt_number', 'generated_at', 'generated_by']


# ─── PAYMENT ALLOCATIONS ─────────────────────────────────────────────────────────

class PaymentAllocationSerializer(serializers.ModelSerializer):
    allocated_by_name = serializers.CharField(source='allocated_by.username', read_only=True, allow_null=True)
    
    class Meta:
        model = PaymentAllocation
        fields = ['id', 'payment', 'installment', 'amount', 'allocated_at', 'allocated_by', 'allocated_by_name']
        read_only_fields = ['id', 'allocated_at', 'allocated_by']


# ─── REFUNDS ─────────────────────────────────────────────────────────────────────

class RefundSerializer(serializers.ModelSerializer):
    idempotency_key = serializers.CharField(
        required=False, allow_null=True, allow_blank=True, validators=[])
    booking_id_display = serializers.CharField(source='booking.booking_id', read_only=True)
    approved_by_name = serializers.CharField(source='approved_by.username', read_only=True, allow_null=True)
    processed_by_name = serializers.CharField(source='processed_by.username', read_only=True, allow_null=True)
    reason_display = serializers.CharField(source='get_reason_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    refund_method_display = serializers.CharField(source='get_refund_method_display', read_only=True, allow_null=True)
    supporting_document_url = serializers.SerializerMethodField()
    project = serializers.SerializerMethodField()
    plot = serializers.SerializerMethodField()
    total_paid = serializers.DecimalField(max_digits=15, decimal_places=2, read_only=True)
    total_refunded = serializers.DecimalField(max_digits=15, decimal_places=2, read_only=True)
    refundable_amount = serializers.DecimalField(max_digits=15, decimal_places=2, read_only=True)
    refund_percentage = serializers.SerializerMethodField()

    class Meta:
        model = Refund
        fields = ['id', 'booking', 'booking_id_display', 'original_payment', 'paid_from',
                  'amount', 'reason', 'reason_display', 'refund_method', 'refund_method_display',
                  'refund_date', 'supporting_document', 'supporting_document_url',
                  'status', 'status_display', 'approved_by', 'approved_by_name',
                  'processed_by', 'processed_by_name', 'processed_date',
                  'project', 'plot', 'total_paid', 'total_refunded',
                  'refundable_amount', 'refund_percentage', 'notes', 'created_at', 'idempotency_key']
        read_only_fields = ['id', 'processed_by', 'processed_by_name', 'processed_date', 'created_at']

    def validate_idempotency_key(self, value):
        if value:
            qs = Refund.objects.filter(idempotency_key=value)
            if self.instance:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError(
                    'This request was already processed. Refresh before creating another refund.')
        return value

    def get_supporting_document_url(self, obj):
        request = self.context.get('request')
        if obj.supporting_document and request:
            return request.build_absolute_uri(obj.supporting_document.url)
        return None

    def get_project(self, obj):
        p = getattr(obj, 'project', None)
        return {'id': p.pk, 'name': p.name} if p else None

    def get_plot(self, obj):
        p = getattr(obj, 'plot', None)
        return {'id': p.pk, 'plot_number': p.plot_number} if p else None

    def get_refund_percentage(self, obj):
        try:
            return obj.refund_percentage
        except Exception:
            return 0

    def validate_amount(self, value):
        if value is not None and value <= 0:
            raise serializers.ValidationError('Amount must be greater than 0')
        return value

    def validate(self, data):
        from finance.accounting import validate_cash_bank_account
        account = data.get('paid_from', getattr(self.instance, 'paid_from', None))
        if account is None:
            raise serializers.ValidationError(
                {'paid_from': 'Select the cash or bank account used for this refund.'})
        try:
            validate_cash_bank_account(account, data.get('refund_method') or 'bank_transfer')
        except Exception as exc:
            raise serializers.ValidationError({'paid_from': str(exc)})
        booking = data.get('booking')
        amount = data.get('amount')
        if booking and amount is not None:
            from django.db.models import Sum
            total_paid = booking.payments.filter(status='verified').aggregate(
                t=Sum('amount'))['t'] or 0
            total_refunded = Refund.objects.filter(booking_id=booking.pk).exclude(
                status='rejected').aggregate(t=Sum('amount'))['t'] or 0
            refundable = max(total_paid - total_refunded, 0)
            if amount > refundable:
                raise serializers.ValidationError(
                    {'amount': f'Refund amount cannot exceed the refundable amount '
                               f'(Rs. {refundable}) for this booking.'}
                )
        return data


# ─── PAYMENTS ────────────────────────────────────────────────────────────────────

class PaymentSerializer(serializers.ModelSerializer):
    booking_id_display = serializers.CharField(source='booking.booking_id', read_only=True)
    customer_name = serializers.CharField(source='booking.customer.full_name', read_only=True)
    payment_method_display = serializers.CharField(source='get_payment_method_display', read_only=True)
    payment_type_display = serializers.CharField(source='get_payment_type_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    created_by_name = serializers.CharField(source='created_by.username', read_only=True, allow_null=True)
    verified_by_name = serializers.CharField(source='verified_by.username', read_only=True, allow_null=True)
    
    class Meta:
        model = Payment
        fields = ['id', 'payment_id', 'booking', 'booking_id_display', 'customer_name',
                  'installment', 'received_into', 'amount', 'payment_date', 'payment_method',
                  'payment_method_display', 'payment_type', 'payment_type_display',
                  'reference_number', 'bank_name',
                  'cheque_number', 'cheque_date', 'status', 'status_display',
              'bounce_reason', 'bounce_fee', 'unallocated_amount',
              'receipt_generated', 'notes',
              'attachments', 'method_data',
              'created_at', 'updated_at', 'created_by', 'created_by_name',
              'verified_by', 'verified_by_name', 'verified_at']
        read_only_fields = ['id', 'payment_id', 'created_at', 'updated_at',
                            'created_by', 'verified_by', 'verified_at', 'receipt_generated']

    def validate(self, attrs):
        if self.instance and self.instance.pk and self.instance._has_live_ledger_exposure():
            protected = {
                'amount', 'booking', 'received_into', 'payment_date', 'payment_method',
            } & set(attrs)
            if protected:
                raise serializers.ValidationError(
                    'A posted payment cannot be changed. '
                    'Reverse the payment and create a new one.'
                )

        # PAY-EC-12: the cheque rule lived only in PaymentCreateSerializer and
        # PaymentForm.clean, so a PATCH could turn a cash payment into a cheque
        # with no cheque number and no bank name.  Tested on the *merged* state
        # so a partial PATCH that leaves payment_method alone keeps whatever
        # the instance already has, and a PATCH that only sets a cheque number
        # on an existing cheque payment is not spuriously refused.
        def merged(field):
            if field in attrs:
                return attrs[field]
            return getattr(self.instance, field, None) if self.instance else None

        if merged('payment_method') == 'cheque':
            if not merged('cheque_number'):
                raise serializers.ValidationError(
                    {'cheque_number': 'Cheque number is required for cheque payments'})
            if not merged('bank_name'):
                raise serializers.ValidationError(
                    {'bank_name': 'Bank name is required for cheque payments'})
        return attrs

    def validate_amount(self, value):
        if value is not None and value <= 0:
            raise serializers.ValidationError('Amount must be greater than 0')
        return value


class PaymentCreateSerializer(serializers.ModelSerializer):
    idempotency_key = serializers.CharField(
        required=False, allow_null=True, allow_blank=True, validators=[])

    class Meta:
        model = Payment
        fields = ['payment_id', 'booking', 'installment', 'received_into', 'amount', 'payment_date',
                  'payment_method', 'payment_type', 'reference_number', 'bank_name',
                  'cheque_number', 'cheque_date', 'notes', 'method_data', 'idempotency_key']
        read_only_fields = ['payment_id']

    def validate_idempotency_key(self, value):
        if value:
            qs = Payment.objects.filter(idempotency_key=value)
            if self.instance:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError(
                    'This request was already processed. Refresh before creating another payment.')
        return value

    def validate_amount(self, value):
        if value is not None and value <= 0:
            raise serializers.ValidationError('Amount must be greater than 0')
        return value
    
    def validate(self, data):
        from finance.accounting import validate_cash_bank_account
        account = data.get('received_into')
        if account is None:
            raise serializers.ValidationError(
                {'received_into': 'Select the cash or bank account that received this payment.'})
        try:
            validate_cash_bank_account(account, data.get('payment_method') or 'cash')
        except Exception as exc:
            raise serializers.ValidationError({'received_into': str(exc)})
        if data.get('payment_method') == 'cheque':
            if not data.get('cheque_number'):
                raise serializers.ValidationError({'cheque_number': 'Cheque number is required for cheque payments'})
            if not data.get('bank_name'):
                raise serializers.ValidationError({'bank_name': 'Bank name is required for cheque payments'})

        # The installment, when given, must belong to the payment's booking.
        installment = data.get('installment')
        booking = data.get('booking')
        if installment is not None and booking is not None:
            if installment.plan.booking_id != booking.id:
                raise serializers.ValidationError(
                    {'installment': 'Selected installment does not belong to this booking.'}
                )
        return data


class PaymentDetailSerializer(serializers.ModelSerializer):
    """Full payment detail with receipts, allocations, and attachments."""
    booking_id_display = serializers.CharField(source='booking.booking_id', read_only=True)
    customer_name = serializers.CharField(source='booking.customer.full_name', read_only=True)
    payment_method_display = serializers.CharField(source='get_payment_method_display', read_only=True)
    payment_type_display = serializers.CharField(source='get_payment_type_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    created_by_name = serializers.CharField(source='created_by.username', read_only=True, allow_null=True)
    verified_by_name = serializers.CharField(source='verified_by.username', read_only=True, allow_null=True)
    receipts = ReceiptSerializer(many=True, read_only=True)
    allocations = PaymentAllocationSerializer(many=True, read_only=True)
    attachments = PaymentAttachmentSerializer(many=True, read_only=True)
    
    class Meta:
        model = Payment
        fields = ['id', 'payment_id', 'booking', 'booking_id_display', 'customer_name',
                  'installment', 'received_into', 'amount', 'payment_date', 'payment_method',
                  'payment_method_display', 'payment_type', 'payment_type_display',
                  'reference_number', 'bank_name',
                  'cheque_number', 'cheque_date', 'clearance_date',
                  'status', 'status_display',
                  'bounce_reason', 'bounce_fee', 'unallocated_amount',
                  'receipt_generated', 'notes',
                  'receipts', 'allocations', 'attachments', 'method_data',
                  'created_at', 'updated_at', 'created_by', 'created_by_name',
                  'verified_by', 'verified_by_name', 'verified_at']
        read_only_fields = ['id', 'payment_id', 'created_at', 'updated_at',
                            'created_by', 'verified_by', 'verified_at', 'receipt_generated']


class PaymentVerificationSerializer(serializers.Serializer):
    ACTION_CHOICES = [
        ('verify', 'Verify Payment'),
        ('reject', 'Reject Payment'),
    ]
    
    action = serializers.ChoiceField(choices=ACTION_CHOICES)
    notes = serializers.CharField(required=False, allow_blank=True)