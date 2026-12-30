"""HR and Payroll models.

Salary is component-based (industry standard): a ``SalaryComponent`` is a named
earning or deduction; an ``EmployeeSalary`` assigns a monthly value per
component; a ``PayrollRun`` generates a ``SalarySlip`` per employee whose
``SalarySlipItem`` rows carry the actual amounts for that month.
"""
from django.core.validators import FileExtensionValidator
from django.db import models
from core.storage import protected_storage
from django.contrib.auth.models import User

# Employee documents are scans of identity papers, contracts and certificates.
# Matching the one existing precedent in this codebase (``Expense.receipt_attachment``),
# uploads are restricted by extension; the size cap is enforced in the form so
# the limit can be reported to the user as a validation error.
EMPLOYEE_DOCUMENT_EXTENSIONS = ['pdf', 'png', 'jpg', 'jpeg', 'gif', 'webp', 'doc', 'docx']
EMPLOYEE_DOCUMENT_MAX_BYTES = 10 * 1024 * 1024  # 10 MB

#: A profile photo is an image and nothing else — no PDFs, no documents.
EMPLOYEE_PHOTO_EXTENSIONS = ['png', 'jpg', 'jpeg', 'webp']
EMPLOYEE_PHOTO_MAX_BYTES = 5 * 1024 * 1024  # 5 MB


# Annual per-type leave entitlements in days. HR can adjust these numbers;
# an employee's balance = allowance - approved leave days taken.
LEAVE_POLICY_ALLOWANCES = {
    'annual': 18,
    'sick': 10,
    'casual': 6,
}


def leave_balance(employee, year=None):
    """Leave allowance, days used and days remaining per type, for one year.

    Extracted from `my_leave_view`, which was the only place this existed —
    HR had no way to see an employee's balance anywhere.

    **The year filter is the fix, not a refinement.** The original counted every
    approved leave in the employee's entire history against an *annual*
    allowance, so after two years everyone permanently read 0 days remaining.
    Leave is counted against the year its `start_date` falls in; a request
    spanning New Year is attributed to the year it began, which is how the
    approval was framed when it was granted.
    """
    from django.db.models import Sum
    from django.utils import timezone

    # localdate(): on 1 January, a UTC container would still report the old
    # year for the first five hours of Karachi time, so an employee's fresh
    # annual entitlement would appear not to have reset yet.
    year = year or timezone.localdate().year
    used_by_type = {
        row['leave_type']: row['total'] or 0
        for row in employee.leaves.filter(
            status='approved', start_date__year=year,
        ).values('leave_type').annotate(total=Sum('days'))
    }
    rows = []
    for value, label in Leave.LEAVE_TYPE_CHOICES:
        allowance = LEAVE_POLICY_ALLOWANCES.get(value, 0)
        used = used_by_type.get(value, 0)
        rows.append({
            'value': value,
            'label': label,
            'allowance': allowance,
            'used': used,
            # `unpaid` has no allowance, so "remaining" is meaningless for it;
            # None renders as a dash rather than a misleading 0.
            'remaining': max(allowance - used, 0) if allowance else None,
            'over': allowance and used > allowance,
        })
    return rows


def annual_leave_remaining(employee, year=None):
    """Convenience: days of annual leave left this year."""
    for row in leave_balance(employee, year):
        if row['value'] == 'annual':
            return row['remaining'] or 0
    return 0


class Department(models.Model):
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.name

    class Meta:
        ordering = ['name']


class Designation(models.Model):
    title = models.CharField(max_length=100, unique=True)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.title

    class Meta:
        ordering = ['title']


class SalaryComponent(models.Model):
    COMPONENT_TYPE_CHOICES = [
        ('earning', 'Earning'),
        ('deduction', 'Deduction'),
    ]

    name = models.CharField(max_length=100, unique=True)
    component_type = models.CharField(max_length=20, choices=COMPONENT_TYPE_CHOICES, default='earning')
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.name} ({self.get_component_type_display()})"

    class Meta:
        ordering = ['component_type', 'name']


class Employee(models.Model):
    STATUS_CHOICES = [
        ('active', 'Active'),
        ('on_leave', 'On Leave'),
        ('resigned', 'Resigned'),
        ('terminated', 'Terminated'),
    ]

    employee_id = models.CharField(max_length=20, unique=True, editable=False)
    user = models.OneToOneField(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='employee')
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    department = models.ForeignKey(Department, on_delete=models.SET_NULL, null=True, blank=True, related_name='employees')
    designation = models.ForeignKey(Designation, on_delete=models.SET_NULL, null=True, blank=True, related_name='employees')
    # Reporting manager. SET_NULL (not PROTECT) so a manager leaving the company
    # never blocks the deletion of their own record — the reports simply lose
    # their manager and can be reassigned.
    manager = models.ForeignKey(
        'self', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='direct_reports',
        help_text='The employee this person reports to.',
    )
    joining_date = models.DateField()
    photo = models.ImageField(
        # Protected storage, like `EmployeeDocument.file`, for the same reason:
        # Caddy serves everything under MEDIA_ROOT with no login, so a photo
        # kept there would be fetchable by anyone holding the URL. It is
        # reachable only through `employee_photo_view`, which checks who is
        # asking. A staff member's face is not public data.
        upload_to='employee_photos/%Y/%m/',
        storage=protected_storage,
        blank=True, null=True,
        validators=[FileExtensionValidator(EMPLOYEE_PHOTO_EXTENSIONS)],
        help_text='Optional. A square image looks best.',
    )
    cnic = models.CharField(max_length=15, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active')
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='employees_created')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        """Reject a reporting line that points at itself or forms a cycle.

        Mirrors the parent-cycle guard on ``finance.AccountHead.clean`` — the
        other self-referential tree in this codebase. There is no depth cap
        here (an org chart may legitimately be deep); only cycles are refused,
        because one would make ``management_chain`` loop forever.
        """
        from django.core.exceptions import ValidationError
        super().clean()
        if not self.manager_id:
            return
        if self.pk and self.manager_id == self.pk:
            raise ValidationError({'manager': 'An employee cannot report to themselves.'})
        if self.pk:
            node = self.manager
            while node is not None:
                if node.pk == self.pk:
                    raise ValidationError({
                        'manager': 'That employee already reports to this one, '
                                   'directly or indirectly.',
                    })
                node = node.manager

    @property
    def management_chain(self):
        """This employee's managers, nearest first. Cycle-safe."""
        chain, seen, node = [], {self.pk}, self.manager
        while node is not None and node.pk not in seen:
            chain.append(node)
            seen.add(node.pk)
            node = node.manager
        return chain

    def save(self, *args, **kwargs):
        if not self.employee_id:
            from django.db import transaction
            from core.models import IdSequence
            with transaction.atomic():
                self.employee_id = IdSequence.allocate('EMP', Employee, 'employee_id')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        from django.core.exceptions import ValidationError
        if self.pk and self.salary_slips.exists():
            raise ValidationError(
                'Cannot delete an employee with payroll history. '
                'Set the status to Resigned or Terminated instead.'
            )
        return super().delete(*args, **kwargs)

    def __str__(self):
        return f"{self.employee_id} - {self.full_name}"

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"

    @property
    def monthly_gross(self):
        return sum((es.amount for es in self.salaries.filter(component__component_type='earning')), 0)

    class Meta:
        ordering = ['employee_id']
        indexes = [
            models.Index(fields=['status']),
            models.Index(fields=['department']),
        ]


class EmployeeDocument(models.Model):
    """A titled file attached to an employee (CNIC scan, contract, degree...).

    Several documents per employee are expected, which is why this is a child
    model rather than a ``FileField`` on ``Employee`` — the same shape as
    ``payments.PaymentAttachment``.
    """
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='documents')
    title = models.CharField(max_length=100)
    file = models.FileField(
        # Stored outside MEDIA_ROOT: Caddy serves /media/* directly with
        # file_server, so a document kept there is downloadable by URL with no
        # login (finding F31b). Reachable only through
        # `employee_document_download`, which checks permission.
        storage=protected_storage,
        upload_to='employee_documents/%Y/%m/',
        validators=[FileExtensionValidator(EMPLOYEE_DOCUMENT_EXTENSIONS)],
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)
    uploaded_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='employee_documents_uploaded',
    )

    class Meta:
        ordering = ['-uploaded_at']

    def __str__(self):
        return f"{self.title} - {self.employee.full_name}"

    @property
    def filename(self):
        import os
        return os.path.basename(self.file.name) if self.file else ''


class EmployeeSalary(models.Model):
    """A recurring monthly salary component for an employee."""
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='salaries')
    component = models.ForeignKey(SalaryComponent, on_delete=models.CASCADE, related_name='employee_salaries')
    amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    effective_from = models.DateField(null=True, blank=True)

    def __str__(self):
        return f"{self.employee.full_name} - {self.component.name}: {self.amount}"

    class Meta:
        ordering = ['employee', 'component']
        unique_together = ['employee', 'component']
        verbose_name_plural = 'Employee Salaries'
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gte=0),
                name='employee_salary_amount_non_negative',
            ),
        ]


class PayrollRun(models.Model):
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('processed', 'Processed'),
        ('paid', 'Paid'),
    ]

    month = models.PositiveIntegerField(choices=[(i, f'{i:02d}') for i in range(1, 13)])
    year = models.PositiveIntegerField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Payroll {self.month:02d}/{self.year}"

    @property
    def period_label(self):
        return f"{self.month:02d}/{self.year}"

    @property
    def total_net(self):
        return sum((s.net for s in self.slips.all()), 0)

    @property
    def total_gross(self):
        return sum((s.gross for s in self.slips.all()), 0)

    @property
    def slip_count(self):
        return self.slips.count()

    def generate_slips(self):
        """Create a salary slip for every active employee from their structure."""
        from django.db import transaction
        active = Employee.objects.filter(status='active').select_related('department', 'designation')
        with transaction.atomic():
            for emp in active:
                slip, created = SalarySlip.objects.get_or_create(employee=emp, run=self)
                if created:
                    for es in emp.salaries.select_related('component'):
                        SalarySlipItem.objects.create(slip=slip, component=es.component, amount=es.amount)
                slip.recalculate()
        return self.slips.count()

    class Meta:
        ordering = ['-year', '-month']
        unique_together = ['month', 'year']


class SalarySlip(models.Model):
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('approved', 'Approved'),
        ('paid', 'Paid'),
    ]

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='salary_slips')
    run = models.ForeignKey(PayrollRun, on_delete=models.CASCADE, related_name='slips')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    gross = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    total_earnings = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    total_deductions = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    net = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.employee.full_name} - {self.run.period_label}"

    def recalculate(self):
        earnings = sum((i.amount for i in self.items.filter(component__component_type='earning')), 0)
        deductions = sum((i.amount for i in self.items.filter(component__component_type='deduction')), 0)
        self.gross = earnings
        self.total_earnings = earnings
        self.total_deductions = deductions
        self.net = earnings - deductions
        self.save(update_fields=['gross', 'total_earnings', 'total_deductions', 'net'])
        return self.net

    class Meta:
        ordering = ['employee__employee_id']
        unique_together = ['employee', 'run']


class SalarySlipItem(models.Model):
    slip = models.ForeignKey(SalarySlip, on_delete=models.CASCADE, related_name='items')
    component = models.ForeignKey(SalaryComponent, on_delete=models.CASCADE, related_name='slip_items')
    amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    reason = models.CharField(
        max_length=200, blank=True,
        help_text='Why this amount, this month — e.g. "3 late arrivals in '
                  'December". Shown to the employee on their payslip.',
    )

    @property
    def is_deduction(self):
        return self.component.component_type == 'deduction'


    def __str__(self):
        return f"{self.slip.employee.full_name} - {self.component.name}: {self.amount}"

    class Meta:
        ordering = ['component__component_type', 'component__name']
        unique_together = ['slip', 'component']


class SalaryPayment(models.Model):
    METHOD_CHOICES = [
        ('cash', 'Cash'),
        ('bank_transfer', 'Bank Transfer'),
        ('cheque', 'Cheque'),
        ('online', 'Online'),
    ]

    slip = models.OneToOneField(SalarySlip, on_delete=models.CASCADE, related_name='payment')
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    payment_date = models.DateField()
    method = models.CharField(max_length=20, choices=METHOD_CHOICES, default='bank_transfer')
    reference_number = models.CharField(max_length=100, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Payment for {self.slip.employee.full_name} - {self.amount}"

    def post_to_ledger(self):
        """Post through the central finance posting service (idempotent)."""
        from finance.accounting import post_salary_payment
        return post_salary_payment(self)

    class Meta:
        ordering = ['-payment_date']


class Attendance(models.Model):
    STATUS_CHOICES = [
        ('present', 'Present'),
        ('absent', 'Absent'),
        ('half_day', 'Half Day'),
        ('leave', 'Leave'),
        ('holiday', 'Holiday'),
    ]

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='attendance')
    date = models.DateField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='present')
    notes = models.TextField(blank=True)

    def __str__(self):
        return f"{self.employee.full_name} - {self.date} ({self.get_status_display()})"

    class Meta:
        ordering = ['-date']
        unique_together = ['employee', 'date']
        indexes = [models.Index(fields=['date', 'status'])]


class AttendanceImport(models.Model):
    """One bulk attendance upload, mirroring `properties.models.PlotImport`.

    The uploaded file is kept on the row rather than in the session because the
    preview and the confirm step each parse it afresh and must agree; a session
    copy would diverge the moment the user opened a second tab.

    `records_created` and `records_updated` are tracked separately. Unlike
    plots, re-marking an attendance day is legitimate and expected — correcting
    a sheet and re-importing is the normal workflow — so "47 created, 212
    updated" is the number HR needs to see before confirming, not a single
    total.
    """

    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('processing', 'Processing'),
        ('completed', 'Completed'),
        ('failed', 'Failed'),
    ]

    file = models.FileField(upload_to='attendance_imports/%Y/%m/')
    #: Applied to rows whose `date` cell is blank — the common case of a sheet
    #: that is "one day's attendance" with the date only in its filename.
    default_date = models.DateField(null=True, blank=True)
    uploaded_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='attendance_imports')
    uploaded_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    error_log = models.TextField(blank=True)
    records_created = models.PositiveIntegerField(default=0)
    records_updated = models.PositiveIntegerField(default=0)
    rows_failed = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['-uploaded_at']

    def __str__(self):
        return f'Attendance import {self.pk} ({self.get_status_display()})'


class Leave(models.Model):
    LEAVE_TYPE_CHOICES = [
        ('annual', 'Annual'),
        ('sick', 'Sick'),
        ('casual', 'Casual'),
        ('unpaid', 'Unpaid'),
    ]

    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    ]

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='leaves')
    leave_type = models.CharField(max_length=20, choices=LEAVE_TYPE_CHOICES, default='annual')
    start_date = models.DateField()
    end_date = models.DateField()
    days = models.PositiveIntegerField(default=1)
    reason = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    approved_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='leaves_approved')
    applied_on = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.employee.full_name} - {self.get_leave_type_display()} ({self.start_date} → {self.end_date})"

    class Meta:
        ordering = ['-applied_on']
        indexes = [models.Index(fields=['status'])]
