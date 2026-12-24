from decimal import Decimal, InvalidOperation

from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser, FormParser
from django.utils import timezone
from django.db import IntegrityError, models as db_models
from django.db import transaction
from bookings.models import Booking, Installment
from finance.models import AccountHead
from .models import Payment, Receipt, Refund, PaymentAllocation
from .serializers import (
    PaymentSerializer, PaymentCreateSerializer, PaymentDetailSerializer,
    PaymentVerificationSerializer, ReceiptSerializer, RefundSerializer,
    PaymentAllocationSerializer,
)


class IsSuperAdminOnly(permissions.BasePermission):
    """Super-admin (or Django superuser) only.

    Used for the amendment action: correcting money that has already posted to
    the ledger is the narrowest privilege in the system.
    """

    def has_permission(self, request, view):
        from core.permissions import SUPER_ADMIN
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if user.is_superuser:
            return True
        return getattr(getattr(user, 'profile', None), 'role', None) == SUPER_ADMIN


class IsAdminOrAbove(permissions.BasePermission):
    """Admin or above — matches the `@admin_or_above` on the web twins.

    `payment_bounce_view` and `refund_approve_view` are both `@admin_or_above`,
    but their DRF actions inherited only `IsStaffReadAdminWrite`, which admits
    `accounts`. So the surface the web deliberately closed was open over the
    API: an `accounts` user could bounce a verified payment (reversing it and
    dropping `advance_paid` to 0) or approve a refund — money out, no checker.
    """

    message = 'This action requires an admin role.'

    def has_permission(self, request, view):
        from core.permissions import ADMIN_ROLES, user_role_allows
        return bool(user_role_allows(request, ADMIN_ROLES))


#: Actions whose web twin is `@admin_or_above`.
ADMIN_ONLY_ACTIONS = ('mark_bounced', 'approve')


class AdminGatedActionsMixin:
    """Apply `IsAdminOrAbove` to `ADMIN_ONLY_ACTIONS`, inherit otherwise."""

    def get_permissions(self):
        if getattr(self, 'action', None) in ADMIN_ONLY_ACTIONS:
            return [IsAdminOrAbove()]
        return super().get_permissions()


class IsStaffReadAdminWrite(permissions.BasePermission):
    """Finance roles can read and create, only management can verify/delete.

    The create allowance is **per-viewset**. It exists because `sales` may
    record a pending payment (`core.permissions.PAYMENT_CREATE_ROLES`), but this
    one class guards `PaymentViewSet`, `ReceiptViewSet`, `RefundViewSet` and
    `PaymentAllocationViewSet` — so that allowance leaked into refunds, letting
    `sales` raise a refund through the API when the web `refund_create_view` is
    `@finance_or_above` and excludes them (finding F27). A refund is money going
    *out*, and letting the sales role be its maker breaks the maker-checker
    boundary even though approve/process remain gated.

    A viewset overrides it by declaring `create_roles`.
    """

    #: Default: who may POST a new row. Payments include sales by design.
    default_create_roles = (
        'super_admin', 'admin', 'management', 'accounts', 'sales')

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        if request.method in permissions.SAFE_METHODS:
            from core.permissions import user_role_allows
            return user_role_allows(request, ('super_admin', 'admin', 'management', 'accounts'))
        from core.permissions import api_write_allows
        if request.method == 'POST' and getattr(view, 'action', None) == 'create':
            return api_write_allows(
                request, view,
                tuple(getattr(view, 'create_roles', self.default_create_roles)))
        return api_write_allows(
            request, view,
            ('super_admin', 'admin', 'management', 'accounts'))
    
    def has_object_permission(self, request, view, obj):
        if request.method == 'DELETE':
            if request.user.is_superuser:
                return True
            if hasattr(request.user, 'profile'):
                return request.user.profile.role in ['super_admin', 'admin', 'management']
            return False
        return True


class PaymentViewSet(AdminGatedActionsMixin, viewsets.ModelViewSet):
    queryset = Payment.objects.select_related(
        'booking', 'booking__customer', 'installment', 'created_by', 'verified_by'
    ).all()
    serializer_class = PaymentSerializer
    permission_classes = [IsStaffReadAdminWrite]
    
    def get_serializer_class(self):
        if self.action == 'create':
            return PaymentCreateSerializer
        if self.action in ['retrieve', 'detail']:
            return PaymentDetailSerializer
        return PaymentSerializer

    def create(self, request, *args, **kwargs):
        idem_key = request.data.get('idempotency_key')
        try:
            return super().create(request, *args, **kwargs)
        except IntegrityError:
            existing = Payment.objects.filter(idempotency_key=idem_key).first() if idem_key else None
            if existing is None:
                raise
            return Response(self.get_serializer(existing).data, status=status.HTTP_200_OK)

    def perform_create(self, serializer):
        with transaction.atomic():
            payment = serializer.save(created_by=self.request.user)
            from core.models import AuditLog
            AuditLog.objects.create(
                user=self.request.user, action='create', model_name='Payment',
                object_id=payment.payment_id,
                description=f'Created payment {payment.payment_id} for booking {payment.booking.booking_id} via API'
            )

    def destroy(self, request, *args, **kwargs):
        payment = self.get_object()
        from finance.models import Voucher
        if Voucher.objects.filter(reference_type='Payment', reference_id=payment.pk).exists():
            return Response(
                {'error': 'A payment with a posted voucher cannot be deleted.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().destroy(request, *args, **kwargs)
    
    def get_queryset(self):
        qs = super().get_queryset()
        status_filter = self.request.query_params.get('status')
        method_filter = self.request.query_params.get('method')
        booking_id = self.request.query_params.get('booking')
        date_from = self.request.query_params.get('date_from')
        date_to = self.request.query_params.get('date_to')
        
        if status_filter:
            qs = qs.filter(status=status_filter)
        if method_filter:
            qs = qs.filter(payment_method=method_filter)
        if booking_id:
            qs = qs.filter(booking_id=booking_id)
        if date_from:
            qs = qs.filter(payment_date__gte=date_from)
        if date_to:
            qs = qs.filter(payment_date__lte=date_to)
        
        return qs
    
    @action(detail=True, methods=['post'])
    def verify(self, request, pk=None):
        """Verify or reject a pending payment. Admin-only in practice (checked below).

        Runs inside a transaction with row locks so two concurrent verifications of
        the same payment cannot both apply its balance effects (finding F6).
        """
        user_role = None
        if hasattr(request.user, 'profile'):
            user_role = request.user.profile.role

        from core.capabilities import has_capability
        if not has_capability(request, 'payments.verify'):
            return Response(
                {'error': 'Only accounts, admin or super_admin can verify payments.'},
                status=status.HTTP_403_FORBIDDEN
            )

        with transaction.atomic():
            payment = Payment.objects.select_for_update().get(pk=pk)

            # Only *pending* payments may be verified or rejected. Drafts have not
            # been submitted and a bounced payment is already finalised — mutating
            # either would let amounts flow twice (finding F6).
            if payment.status != 'pending':
                return Response(
                    {'error': f'Only pending payments can be verified or rejected '
                              f'(current status: {payment.get_status_display()}).'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            if payment.created_by_id == request.user.id and not request.user.is_superuser:
                # The old wording named `super_admin` as a way out, but the
                # check is on `is_superuser` — a Django flag, not the profile
                # role. The default `admin` account has `role='super_admin'`
                # with `is_superuser=False`, so the escape hatch the message
                # advertised has never once fired, and a super_admin reading it
                # would reasonably conclude the system was broken.
                #
                # The strict behaviour is deliberate and stays: self-verifying
                # a payment is the one control that makes the rest of the audit
                # trail mean anything, and `super_admin` is grantable from the
                # user-management form while `is_superuser` is not. Only the
                # message changes. Kept identical to the web twin in
                # `payments/views_workflow.py` so the two surfaces say the same
                # thing.
                return Response(
                    {'error': 'You cannot verify a payment you created. '
                              'Another accounts or admin user must verify it. '
                              'Self-verification is reserved for a Django superuser account.'},
                    status=status.HTTP_403_FORBIDDEN
                )
            self_verified = (
                payment.created_by_id == request.user.id
                and request.user.is_superuser
            )

            serializer = PaymentVerificationSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)

            action_type = serializer.validated_data['action']
            notes = serializer.validated_data.get('notes', '')

            if action_type == 'verify':
                payment.status = 'verified'
                payment.verified_by = request.user
                payment.verified_at = timezone.now()
                payment.notes = notes

            else:
                payment.status = 'rejected'
                payment.verified_by = request.user
                payment.verified_at = timezone.now()
                payment.notes = notes

            payment.save()

        from core.models import AuditLog
        description = f'{action_type.title()} payment {payment.payment_id} via API'
        if action_type == 'verify' and self_verified:
            description += ' (self-verified by super_admin)'
        AuditLog.objects.create(
            user=request.user, action='verify' if action_type == 'verify' else 'reject',
            model_name='Payment',
            object_id=payment.payment_id,
            description=description,
        )

        return Response(PaymentSerializer(payment).data)
    
    @action(detail=True, methods=['post'], parser_classes=[MultiPartParser, FormParser])
    def upload_attachment(self, request, pk=None):
        """Upload an attachment for a payment."""
        payment = self.get_object()
        file = request.FILES.get('file')
        attachment_type = request.data.get('attachment_type', 'other')
        
        if not file:
            return Response({'error': 'No file provided'}, status=status.HTTP_400_BAD_REQUEST)
        
        from .models import PaymentAttachment
        attachment = PaymentAttachment.objects.create(
            payment=payment,
            file=file,
            attachment_type=attachment_type,
            filename=file.name,
            uploaded_by=request.user
        )
        
        from .serializers import PaymentAttachmentSerializer
        return Response(
            PaymentAttachmentSerializer(attachment, context={'request': request}).data,
            status=status.HTTP_201_CREATED
        )
    
    @action(detail=True, methods=['post'], permission_classes=[IsSuperAdminOnly])
    def amend(self, request, pk=None):
        """Super-admin correction of a posted payment: reverse and repost.

        A plain PATCH still refuses to change a posted payment's financial
        fields (``PaymentSerializer.validate``) — deliberately. This action is
        the only route, and it requires a reason and writes an audit trail.
        """
        from django.core.exceptions import ValidationError as DjangoValidationError
        from core.models import AuditLog
        from .amendments import amend_payment
        from .models import PaymentAmendment
        from .serializers import PaymentAmendmentSerializer

        payment = self.get_object()
        reason = request.data.get('reason') or request.data.get('amendment_reason') or ''

        changes = {}
        errors = {}
        for field in PaymentAmendment.AMENDABLE_FIELDS:
            if field not in request.data:
                continue
            value = request.data[field]
            if field in ('booking', 'installment', 'received_into'):
                model = {'booking': Booking, 'installment': Installment,
                         'received_into': AccountHead}[field]
                if value in (None, '', 'null'):
                    changes[field] = None
                    continue
                obj = model.objects.filter(pk=value).first()
                if obj is None:
                    errors[field] = f'No {model.__name__} with id {value}.'
                else:
                    changes[field] = obj
            else:
                changes[field] = value
        if errors:
            return Response(errors, status=status.HTTP_400_BAD_REQUEST)
        if not changes:
            return Response(
                {'error': 'Supply at least one amendable field. Allowed: '
                          + ', '.join(PaymentAmendment.AMENDABLE_FIELDS)},
                status=status.HTTP_400_BAD_REQUEST)

        try:
            amendment = amend_payment(
                payment_pk=payment.pk, changes=changes, reason=reason,
                user=request.user,
                notify_customer=bool(request.data.get('notify_customer')),
            )
        except DjangoValidationError as exc:
            detail = getattr(exc, 'message_dict', None) or getattr(exc, 'messages', [str(exc)])
            return Response({'error': detail}, status=status.HTTP_400_BAD_REQUEST)

        AuditLog.objects.create(
            user=request.user, action='update', model_name='Payment',
            object_id=payment.payment_id,
            description=(f'Amended payment {payment.payment_id} via API '
                         f'(amendment #{amendment.sequence}, fields: '
                         f'{", ".join(amendment.changed_fields)}): {amendment.reason}'))
        return Response(PaymentAmendmentSerializer(amendment).data,
                        status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def mark_bounced(self, request, pk=None):
        """Mark a cheque payment as bounced.

        If the payment was already verified, its effects on the booking
        advance and the linked installment are reversed so money is not
        double-counted.
        """
        payment = self.get_object()

        # NO status guard here, deliberately. Bouncing an already-**verified**
        # payment is the point of this action, not a hole in it: a cheque can
        # clear verification and be returned by the bank days later, so the
        # reversal below (advance, installment, receipt) is the feature.
        # `api/tests_flaw_fixes.py::BouncedPaymentReversalTests` and seven
        # sibling tests pin exactly that.
        #
        # The web `payment_bounce_view` *does* refuse a verified payment, so
        # the two surfaces disagree — but the web one is the narrower of the
        # two and the API behaviour is the tested, intended one. Closing the
        # gap means giving the web a bounce-after-verify path, not taking it
        # away from the API.
        bounce_reason = request.data.get('bounce_reason', '')
        # Coerce rather than assigning the raw value to a DecimalField. A
        # non-numeric `bounce_fee` raised Django's ValidationError out of
        # `save()`, which DRF does not translate outside serializer context, so
        # the caller got a 500 instead of a 400.
        raw_fee = request.data.get('bounce_fee', 0)
        try:
            bounce_fee = Decimal(str(raw_fee).strip() or '0')
        except (InvalidOperation, ValueError, TypeError):
            return Response(
                {'bounce_fee': f'"{raw_fee}" is not a valid amount.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        was_verified = payment.status == 'verified'
        payment.status = 'bounced'
        payment.bounce_reason = bounce_reason
        payment.bounce_fee = bounce_fee
        payment.save()

        if was_verified:
            # Reverse the linked receipt (mark cancelled)
            for receipt in payment.receipts.filter(is_superseded=False):
                receipt.cancellation_reason = f'Bounced: {bounce_reason or "cheque bounced"}'
                receipt.is_duplicate = True
                receipt.save()

        from core.models import AuditLog
        AuditLog.objects.create(
            user=request.user, action='reject', model_name='Payment',
            object_id=payment.payment_id,
            description=f'Marked payment {payment.payment_id} as bounced'
            + (' and reversed its verified effects' if was_verified else '')
        )

        return Response(PaymentSerializer(payment).data)


class ReceiptViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Receipt.objects.select_related('payment', 'generated_by').all()
    serializer_class = ReceiptSerializer
    permission_classes = [IsStaffReadAdminWrite]
    
    def get_queryset(self):
        qs = super().get_queryset()
        payment_id = self.request.query_params.get('payment')
        if payment_id:
            qs = qs.filter(payment_id=payment_id)
        return qs


class RefundViewSet(AdminGatedActionsMixin, viewsets.ModelViewSet):
    queryset = Refund.objects.select_related(
        'booking', 'original_payment', 'approved_by', 'processed_by'
    ).all()
    serializer_class = RefundSerializer
    permission_classes = [IsStaffReadAdminWrite]
    #: Matches the web `refund_create_view`, which is `@finance_or_above`.
    #: Sales may record an incoming payment but must not raise a refund.
    create_roles = ('super_admin', 'admin', 'management', 'accounts')

    def create(self, request, *args, **kwargs):
        idem_key = request.data.get('idempotency_key')
        try:
            return super().create(request, *args, **kwargs)
        except IntegrityError:
            existing = Refund.objects.filter(idempotency_key=idem_key).first() if idem_key else None
            if existing is None:
                raise
            return Response(self.get_serializer(existing).data, status=status.HTTP_200_OK)

    def _audit(self, request, action, refund, note=None):
        from core.models import AuditLog
        AuditLog.objects.create(
            user=request.user, action=action, model_name='Refund',
            object_id=str(refund.pk),
            description=note or f'{action.title()} refund of {refund.amount} '
                                f'for booking {refund.booking.booking_id} via API'
        )

    def perform_create(self, serializer):
        with transaction.atomic():
            refund = serializer.save()
            self._audit(self.request, 'create', refund)

    def perform_update(self, serializer):
        refund = serializer.save()
        self._audit(self.request, 'update', refund)

    def destroy(self, request, *args, **kwargs):
        refund = self.get_object()
        from finance.models import Voucher
        if Voucher.objects.filter(reference_type='Refund', reference_id=refund.pk).exists():
            return Response(
                {'error': 'A refund with a posted voucher cannot be deleted.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().destroy(request, *args, **kwargs)

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        refund = self.get_object()
        if refund.status != 'pending':
            return Response(
                {'detail': f'Refund is already {refund.get_status_display()}.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            refund.apply_approval(user=request.user)
        except Exception as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        self._audit(request, 'approve', refund)
        return Response(RefundSerializer(
            refund, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        refund = self.get_object()
        if refund.status != 'pending':
            return Response(
                {'detail': f'Refund is already {refund.get_status_display()}.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        refund.reject(notes=request.data.get('notes', ''), user=request.user)
        self._audit(request, 'reject', refund)
        return Response(RefundSerializer(
            refund, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['post'])
    def process(self, request, pk=None):
        """Mark an approved refund as processed and post it to the ledger exactly once."""
        refund = self.get_object()
        if refund.status != 'approved':
            return Response(
                {'detail': f'Only an approved refund can be processed '
                           f'(current status: {refund.get_status_display()}).'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        refund.process(user=request.user)
        self._audit(request, 'process', refund)
        return Response(RefundSerializer(
            refund, context=self.get_serializer_context()).data)


class PaymentAllocationViewSet(viewsets.ModelViewSet):
    queryset = PaymentAllocation.objects.select_related('payment', 'installment', 'allocated_by').all()
    serializer_class = PaymentAllocationSerializer
    permission_classes = [IsStaffReadAdminWrite]
    
    def perform_create(self, serializer):
        serializer.save(allocated_by=self.request.user)