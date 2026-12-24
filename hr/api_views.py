from datetime import date

from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from django.db import transaction
from django.db import models as db_models
from django.db.models import Count
from django.utils import timezone

from core.models import AuditLog
from .models import (
    Department, Designation, SalaryComponent, Employee, EmployeeSalary,
    PayrollRun, SalarySlip, SalarySlipItem, SalaryPayment, Attendance, Leave,
)
from .serializers import (
    DepartmentSerializer, DesignationSerializer, SalaryComponentSerializer,
    EmployeeSerializer, EmployeeDocumentSerializer, EmployeeSalarySerializer, PayrollRunSerializer,
    SalarySlipSerializer, SalarySlipItemSerializer, SalaryPaymentSerializer,
    AttendanceSerializer, LeaveSerializer,
)


def _truthy(value):
    """Is this request value an explicit yes?

    The web form sends a checkbox (``'on'``); a JSON client sends ``true``; a
    form-encoded API client may send ``'true'`` or ``'1'``. All four mean the
    same thing and none of them should be confused with the string ``'false'``,
    which is truthy to Python.
    """
    if isinstance(value, str):
        return value.strip().lower() in ('true', 'on', '1', 'yes')
    return bool(value)


class IsHRManagement(permissions.BasePermission):
    """Read + write for HR management roles (super_admin/admin/management/hr)."""
    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        if request.method in permissions.SAFE_METHODS:
            from core.permissions import user_role_allows
            return user_role_allows(request, ('super_admin', 'admin', 'management', 'hr'))
        from core.permissions import api_write_allows
        return api_write_allows(
            request, view, ('super_admin', 'admin', 'management', 'hr'))


class DepartmentViewSet(viewsets.ModelViewSet):
    queryset = Department.objects.annotate(employee_count=Count('employees')).all()
    serializer_class = DepartmentSerializer
    permission_classes = [IsHRManagement]


class DesignationViewSet(viewsets.ModelViewSet):
    queryset = Designation.objects.annotate(employee_count=Count('employees')).all()
    serializer_class = DesignationSerializer
    permission_classes = [IsHRManagement]


class SalaryComponentViewSet(viewsets.ModelViewSet):
    queryset = SalaryComponent.objects.all()
    serializer_class = SalaryComponentSerializer
    permission_classes = [IsHRManagement]


class EmployeeViewSet(viewsets.ModelViewSet):
    queryset = (Employee.objects
                .select_related('department', 'designation', 'manager')
                .prefetch_related('salaries', 'documents')
                .all())
    serializer_class = EmployeeSerializer
    permission_classes = [IsHRManagement]

    def get_queryset(self):
        qs = super().get_queryset()
        status_filter = self.request.query_params.get('status')
        search = self.request.query_params.get('search')
        if status_filter:
            qs = qs.filter(status=status_filter)
        if search:
            qs = qs.filter(
                db_models.Q(employee_id__icontains=search) |
                db_models.Q(first_name__icontains=search) |
                db_models.Q(last_name__icontains=search)
            )
        return qs

    def perform_create(self, serializer):
        emp = serializer.save(created_by=self.request.user)
        AuditLog.objects.create(
            user=self.request.user, action='create', model_name='Employee',
            object_id=emp.employee_id, description=f'Created employee {emp.full_name} via API')

    @action(detail=True, methods=['post'])
    def add_salary(self, request, pk=None):
        employee = self.get_object()
        serializer = EmployeeSalarySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        es = serializer.save(employee=employee)
        return Response(EmployeeSalarySerializer(es).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], parser_classes=[MultiPartParser, FormParser])
    def add_document(self, request, pk=None):
        """Attach one document. Mirrors PaymentViewSet.upload_attachment."""
        employee = self.get_object()
        serializer = EmployeeDocumentSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        doc = serializer.save(employee=employee, uploaded_by=request.user)
        AuditLog.objects.create(
            user=request.user, action='create', model_name='EmployeeDocument',
            object_id=employee.employee_id,
            description=f'Uploaded document "{doc.title}" for {employee.full_name} via API')
        return Response(
            EmployeeDocumentSerializer(doc, context={'request': request}).data,
            status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'])
    def direct_reports(self, request, pk=None):
        """Employees reporting to this one."""
        employee = self.get_object()
        reports = employee.direct_reports.select_related('department', 'designation').all()
        return Response(EmployeeSerializer(reports, many=True, context={'request': request}).data)


class EmployeeSalaryViewSet(viewsets.ModelViewSet):
    queryset = EmployeeSalary.objects.select_related('employee', 'component').all()
    serializer_class = EmployeeSalarySerializer
    permission_classes = [IsHRManagement]


class PayrollRunViewSet(viewsets.ModelViewSet):
    queryset = PayrollRun.objects.all()
    serializer_class = PayrollRunSerializer
    permission_classes = [IsHRManagement]

    def perform_create(self, serializer):
        run = serializer.save(created_by=self.request.user)
        AuditLog.objects.create(
            user=self.request.user, action='create', model_name='PayrollRun',
            object_id=str(run.pk), description=f'Created payroll run {run.period_label} via API')

    @action(detail=True, methods=['post'])
    def generate(self, request, pk=None):
        run = self.get_object()
        count = run.generate_slips()
        return Response({'generated': count})

    @action(detail=True, methods=['post'])
    def process(self, request, pk=None):
        run = self.get_object()
        with transaction.atomic():
            for slip in run.slips.all():
                slip.recalculate()
                slip.status = 'approved'
                slip.save(update_fields=['status'])
            run.status = 'processed'
            run.save(update_fields=['status'])
        return Response(PayrollRunSerializer(run).data)

    @action(detail=True, methods=['post'])
    def pay(self, request, pk=None):
        run = self.get_object()
        paid = 0
        with transaction.atomic():
            for slip in run.slips.filter(status='approved'):
                # HR-EC-01: `generate_slips()` creates a slip for every active
                # employee, so an employee with no salary structure gets one with
                # a net of 0. Posting that trips `voucher_line_single_side_nonzero`
                # and — inside this single atomic block — rolled back every other
                # salary payment in the run. `payroll_run_pay_view` already skipped
                # these; the web view is the source of truth here because it is the
                # surface payroll is actually run from, and skipping is the only
                # behaviour that lets the month complete.
                if not slip.net or slip.net <= 0:
                    continue
                payment, created = SalaryPayment.objects.get_or_create(
                    slip=slip,
                    defaults={'amount': slip.net, 'payment_date': timezone.localdate(),
                              'method': 'bank_transfer', 'created_by': request.user})
                if created:
                    payment.post_to_ledger()
                slip.status = 'paid'
                slip.save(update_fields=['status'])
                paid += 1
            run.status = 'paid'
            run.save(update_fields=['status'])
        return Response({'paid': paid})


class SalarySlipViewSet(viewsets.ModelViewSet):
    queryset = SalarySlip.objects.select_related('employee', 'run').prefetch_related('items').all()
    serializer_class = SalarySlipSerializer
    permission_classes = [IsHRManagement]


class SalaryPaymentViewSet(viewsets.ModelViewSet):
    queryset = SalaryPayment.objects.select_related('slip__employee').all()
    serializer_class = SalaryPaymentSerializer
    permission_classes = [IsHRManagement]

    def perform_create(self, serializer):
        payment = serializer.save(created_by=self.request.user)
        payment.post_to_ledger()


class AttendanceViewSet(viewsets.ModelViewSet):
    queryset = Attendance.objects.select_related('employee').all()
    serializer_class = AttendanceSerializer
    permission_classes = [IsHRManagement]

    def get_queryset(self):
        qs = super().get_queryset()
        date_filter = self.request.query_params.get('date')
        employee_id = self.request.query_params.get('employee')
        if date_filter:
            qs = qs.filter(date=date_filter)
        if employee_id:
            qs = qs.filter(employee_id=employee_id)
        return qs


class LeaveViewSet(viewsets.ModelViewSet):
    queryset = Leave.objects.select_related('employee', 'approved_by').all()
    serializer_class = LeaveSerializer
    permission_classes = [IsHRManagement]

    def get_queryset(self):
        qs = super().get_queryset()
        status_filter = self.request.query_params.get('status')
        if status_filter:
            qs = qs.filter(status=status_filter)
        return qs

    # HR-SEC-04: both decisions used to assign `status` unconditionally, so an
    # approved leave could be flipped to rejected (and back) by POSTing to its
    # pk. Neither surface guarded it — `templates/hr/leaves.html` only renders
    # the buttons while `status == 'pending'`, so the UI expressed the rule and
    # both URLs sat open behind it. The template is the source of truth; the
    # same guard is now on `leave_approve_view`. Same shape as the
    # office-expense reopen fix: a decided record silently re-decided through a
    # URL the UI had hidden.
    def _decided_response(self, leave):
        return Response(
            {'detail': f'This leave has already been {leave.get_status_display().lower()}.'},
            status=status.HTTP_409_CONFLICT)

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        leave = self.get_object()
        if leave.status != 'pending':
            return self._decided_response(leave)
        # HR-EC-03: the entitlement check lived only on `leave_approve_view`,
        # which refuses an over-allowance approval unless HR ticks "Approve
        # beyond balance". The web view is the source of truth — it is the only
        # surface that ever stated the rule — and the API now mirrors it,
        # override and all. Over-approval stays possible (carried-over and
        # compassionate leave are real); it just has to be deliberate.
        if not _truthy(request.data.get('confirm_over_balance')):
            from .models import leave_balance
            row = next(
                (r for r in leave_balance(leave.employee, leave.start_date.year)
                 if r['value'] == leave.leave_type), None)
            if (row and row['remaining'] is not None
                    and leave.days > row['remaining']):
                return Response(
                    {'days': [
                        f"{leave.employee.full_name} has {row['remaining']} day(s) of "
                        f"{row['label'].lower()} leave left in {leave.start_date.year} "
                        f"but this request is for {leave.days}. Resend with "
                        f"confirm_over_balance=true to approve it anyway."]},
                    status=status.HTTP_400_BAD_REQUEST)
        leave.status = 'approved'
        leave.approved_by = request.user
        leave.save()
        return Response(LeaveSerializer(leave).data)

    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        leave = self.get_object()
        if leave.status != 'pending':
            return self._decided_response(leave)
        # Rejection is never blocked by the balance — refusing leave can never
        # overdraw an allowance.
        leave.status = 'rejected'
        leave.approved_by = request.user
        leave.save()
        return Response(LeaveSerializer(leave).data)
