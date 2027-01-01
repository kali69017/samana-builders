"""HR and Payroll ERP views."""
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum, Count, Q
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_POST
from django.utils import timezone

from core.models import AuditLog
from core.permissions import hr_required, payroll_access
from .models import (
    Department, Designation, SalaryComponent, Employee, EmployeeDocument,
    EmployeeSalary, PayrollRun, SalarySlip, SalarySlipItem,
    Attendance, Leave, LEAVE_POLICY_ALLOWANCES,
)
from .forms import (
    DepartmentForm, DesignationForm, SalaryComponentForm, EmployeeForm,
    EmployeeDocumentForm, EmployeeSalaryForm, PayrollRunForm, AttendanceForm,
    LeaveForm, EmployeeProfileForm,
    EmployeePhotoForm,
)
from .payroll import PayrollError, approve_run, pay_run, refuse_overdrawn


def _clean_slip_item_amount(raw):
    """Coerce a posted slip-item amount, or ``None`` if it is not usable.

    Mirrors `EmployeeSalaryForm.clean_amount` (negatives refused, matching the
    `employee_salary_amount_non_negative` constraint) and the field's own
    `max_digits=15, decimal_places=2`, so an absurd value is a message rather
    than a database error.
    """
    try:
        amount = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not amount.is_finite() or amount < 0:
        return None
    amount = amount.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    if amount >= Decimal('10') ** 13:
        return None
    return amount


def _log(request, action, model, object_id, description):
    AuditLog.objects.create(
        user=request.user, action=action, model_name=model,
        object_id=str(object_id), description=description,
        ip_address=request.META.get('REMOTE_ADDR'),
    )


# ─── HR HOME ─────────────────────────────────────────────────────────────────
@login_required
@payroll_access
def hr_home_view(request):
    today = timezone.localdate()
    context = {
        'total_employees': Employee.objects.count(),
        'active_employees': Employee.objects.filter(status='active').count(),
        'departments': Department.objects.count(),
        'pending_leaves': Leave.objects.filter(status='pending').count(),
        'current_month': today.month,
        'current_year': today.year,
        'recent_runs': PayrollRun.objects.order_by('-year', '-month')[:5],
        'pending_leave_list': Leave.objects.filter(status='pending').select_related('employee')[:10],
    }
    return render(request, 'hr/hr_home.html', context)


# ─── DEPARTMENTS ─────────────────────────────────────────────────────────────
@login_required
@hr_required
def departments_view(request):
    departments = Department.objects.annotate(employee_count=Count('employees')).all()
    return render(request, 'hr/departments.html', {'departments': departments})


@login_required
@hr_required
def department_create_view(request):
    if request.method == 'POST':
        form = DepartmentForm(request.POST)
        if form.is_valid():
            dept = form.save()
            _log(request, 'create', 'Department', dept.pk, f'Created department {dept.name}')
            messages.success(request, 'Department created successfully!')
            return redirect('hr_departments')
    else:
        form = DepartmentForm()
    return render(request, 'hr/department_form.html', {'form': form, 'title': 'Add Department'})


@login_required
@hr_required
def department_edit_view(request, pk):
    dept = get_object_or_404(Department, pk=pk)
    if request.method == 'POST':
        form = DepartmentForm(request.POST, instance=dept)
        if form.is_valid():
            form.save()
            _log(request, 'update', 'Department', pk, f'Updated department {dept.name}')
            messages.success(request, 'Department updated successfully!')
            return redirect('hr_departments')
    else:
        form = DepartmentForm(instance=dept)
    return render(request, 'hr/department_form.html', {'form': form, 'title': 'Edit Department', 'department': dept})


@login_required
@hr_required
def department_delete_view(request, pk):
    dept = get_object_or_404(Department, pk=pk)
    if request.method == 'POST':
        dept.delete()
        _log(request, 'delete', 'Department', pk, f'Deleted department {dept.name}')
        messages.success(request, 'Department deleted successfully!')
        return redirect('hr_departments')
    return render(request, 'confirm_delete.html', {'object': dept, 'title': 'Delete Department', 'cancel_url': 'hr_departments'})


# ─── DESIGNATIONS ────────────────────────────────────────────────────────────
@login_required
@hr_required
def designations_view(request):
    designations = Designation.objects.annotate(employee_count=Count('employees')).all()
    return render(request, 'hr/designations.html', {'designations': designations})


@login_required
@hr_required
def designation_create_view(request):
    if request.method == 'POST':
        form = DesignationForm(request.POST)
        if form.is_valid():
            des = form.save()
            _log(request, 'create', 'Designation', des.pk, f'Created designation {des.title}')
            messages.success(request, 'Designation created successfully!')
            return redirect('hr_designations')
    else:
        form = DesignationForm()
    return render(request, 'hr/designation_form.html', {'form': form, 'title': 'Add Designation'})


@login_required
@hr_required
def designation_edit_view(request, pk):
    des = get_object_or_404(Designation, pk=pk)
    if request.method == 'POST':
        form = DesignationForm(request.POST, instance=des)
        if form.is_valid():
            form.save()
            _log(request, 'update', 'Designation', pk, f'Updated designation {des.title}')
            messages.success(request, 'Designation updated successfully!')
            return redirect('hr_designations')
    else:
        form = DesignationForm(instance=des)
    return render(request, 'hr/designation_form.html', {'form': form, 'title': 'Edit Designation', 'designation': des})


@login_required
@hr_required
def designation_delete_view(request, pk):
    des = get_object_or_404(Designation, pk=pk)
    if request.method == 'POST':
        des.delete()
        _log(request, 'delete', 'Designation', pk, f'Deleted designation {des.title}')
        messages.success(request, 'Designation deleted successfully!')
        return redirect('hr_designations')
    return render(request, 'confirm_delete.html', {'object': des, 'title': 'Delete Designation', 'cancel_url': 'hr_designations'})


# ─── SALARY COMPONENTS ───────────────────────────────────────────────────────
@login_required
@hr_required
def salary_components_view(request):
    components = SalaryComponent.objects.annotate(
        _assigned=Count('employee_salaries', distinct=True),
        _on_slips=Count('slip_items', distinct=True),
    )
    for component in components:
        # Deleting a component CASCADEs away employee rows and historical
        # payslip items, so the list shows whether it is safe to delete.
        component.usage_count = component._assigned + component._on_slips
    return render(request, 'hr/salary_components.html', {'components': components})


def _salary_component_usage(component):
    """How many employee rows and payslip items reference this component."""
    return (component.employee_salaries.count()
            + component.slip_items.count())


@login_required
@hr_required
def salary_component_create_view(request):
    if request.method == 'POST':
        form = SalaryComponentForm(request.POST)
        if form.is_valid():
            comp = form.save()
            _log(request, 'create', 'SalaryComponent', comp.pk, f'Created salary component {comp.name}')
            messages.success(request, 'Salary component created successfully!')
            return redirect('hr_salary_components')
    else:
        form = SalaryComponentForm()
    return render(request, 'hr/salary_component_form.html', {'form': form, 'title': 'Add Salary Component'})


@login_required
@hr_required
def salary_component_edit_view(request, pk):
    comp = get_object_or_404(SalaryComponent, pk=pk)
    if request.method == 'POST':
        form = SalaryComponentForm(request.POST, instance=comp)
        if form.is_valid():
            form.save()
            _log(request, 'update', 'SalaryComponent', pk, f'Updated salary component {comp.name}')
            messages.success(request, 'Salary component updated successfully!')
            return redirect('hr_salary_components')
    else:
        form = SalaryComponentForm(instance=comp)
    return render(request, 'hr/salary_component_form.html', {'form': form, 'title': 'Edit Salary Component', 'component': comp})


@login_required
@hr_required
def salary_component_delete_view(request, pk):
    comp = get_object_or_404(SalaryComponent, pk=pk)
    # Dependency guard. Both inbound FKs are CASCADE, so without this a delete
    # silently destroys the employee's salary row *and* every historical payslip
    # item for it, leaving those slips' stored totals wrong. Matches the guards
    # on project/office/expense-category deletion.
    usage = _salary_component_usage(comp)
    if usage:
        messages.error(
            request,
            f"Cannot delete '{comp.name}' — it is used by {usage} salary row(s) "
            "or payslip item(s). Deactivate it instead, which keeps the history "
            "and stops it being assigned again.")
        return redirect('hr_salary_components')
    if request.method == 'POST':
        comp.delete()
        _log(request, 'delete', 'SalaryComponent', pk, f'Deleted salary component {comp.name}')
        messages.success(request, 'Salary component deleted successfully!')
        return redirect('hr_salary_components')
    return render(request, 'confirm_delete.html', {'object': comp, 'title': 'Delete Salary Component', 'cancel_url': 'hr_salary_components'})


# ─── EMPLOYEES ───────────────────────────────────────────────────────────────
@login_required
@payroll_access
def employees_view(request):
    search = request.GET.get('search', '').strip()
    status_filter = request.GET.get('status', '')
    employees = Employee.objects.select_related('department', 'designation').all()
    if search:
        employees = employees.filter(
            Q(employee_id__icontains=search) |
            Q(first_name__icontains=search) |
            Q(last_name__icontains=search) |
            Q(cnic__icontains=search) |
            Q(phone__icontains=search)
        )
    if status_filter:
        employees = employees.filter(status=status_filter)
    context = {
        'employees': employees,
        'search': search,
        'status_filter': status_filter,
        'total_count': Employee.objects.count(),
        'active_count': Employee.objects.filter(status='active').count(),
    }
    return render(request, 'hr/employees.html', context)


def _save_employee_documents(employee, uploads, user):
    """Attach a list of uploaded files to an employee. Returns the count.

    Mirrors the PaymentAttachment multi-upload idiom in core.views.payment_create_view.
    The filename doubles as the title; staff can rename from the detail page.
    """
    created = 0
    for upload in uploads or []:
        EmployeeDocument.objects.create(
            employee=employee,
            title=(getattr(upload, 'name', '') or 'Document')[:100],
            file=upload,
            uploaded_by=user,
        )
        created += 1
    return created


@login_required
@hr_required
def employee_create_view(request):
    if request.method == 'POST':
        # request.FILES is required or the documents field silently drops uploads.
        form = EmployeeForm(request.POST, request.FILES)
        if form.is_valid():
            emp = form.save(commit=False)
            emp.created_by = request.user
            emp.save()
            docs = _save_employee_documents(
                emp, form.cleaned_data.get('documents'), request.user)
            _log(request, 'create', 'Employee', emp.employee_id, f'Created employee {emp.full_name}')
            note = f' {docs} document(s) attached.' if docs else ''
            messages.success(request, f'Employee {emp.employee_id} created successfully!{note}')
            return redirect('hr_employee_detail', pk=emp.pk)
    else:
        form = EmployeeForm()
    return render(request, 'hr/employee_form.html', {'form': form, 'title': 'Add Employee'})


@login_required
@payroll_access
def employee_detail_view(request, pk):
    employee = get_object_or_404(
        Employee.objects.select_related('department', 'designation', 'manager'), pk=pk)
    salaries = employee.salaries.select_related('component').all()
    documents = employee.documents.select_related('uploaded_by').all()
    slips = employee.salary_slips.select_related('run').all()
    leaves = employee.leaves.all()[:10]
    from .models import leave_balance
    return render(request, 'hr/employee_detail.html', {
        'employee': employee,
        'salaries': salaries,
        'documents': documents,
        'document_form': EmployeeDocumentForm(),
        'slips': slips,
        'leaves': leaves,
        'leave_balance_rows': leave_balance(employee),
        'monthly_gross': employee.monthly_gross,
        'direct_reports': employee.direct_reports.all(),
    })


@login_required
@hr_required
@require_POST
def employee_document_upload_view(request, pk):
    """Attach one or more documents to an existing employee."""
    employee = get_object_or_404(Employee, pk=pk)
    form = EmployeeDocumentForm(request.POST, request.FILES)
    if form.is_valid():
        uploads = form.cleaned_data['documents']
        title = (form.cleaned_data.get('title') or '').strip()
        created = 0
        for upload in uploads:
            EmployeeDocument.objects.create(
                employee=employee,
                # A supplied title wins for a single upload; for several files
                # the filename is clearer than "Contract (2)".
                title=(title if title and len(uploads) == 1
                       else (getattr(upload, 'name', '') or 'Document'))[:100],
                file=upload,
                uploaded_by=request.user,
            )
            created += 1
        _log(request, 'create', 'EmployeeDocument', employee.employee_id,
             f'Uploaded {created} document(s) for {employee.full_name}')
        messages.success(request, f'{created} document(s) uploaded.')
    else:
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
    return redirect('hr_employee_detail', pk=pk)


@login_required
@hr_required
@require_POST
def employee_document_delete_view(request, pk):
    """Remove a document from an employee."""
    document = get_object_or_404(EmployeeDocument.objects.select_related('employee'), pk=pk)
    employee_pk = document.employee_id
    title, employee_label = document.title, document.employee.full_name
    document.file.delete(save=False)
    document.delete()
    _log(request, 'delete', 'EmployeeDocument', document.employee.employee_id,
         f'Deleted document "{title}" from {employee_label}')
    messages.success(request, f'Document "{title}" deleted.')
    return redirect('hr_employee_detail', pk=employee_pk)


@login_required
@hr_required
def employee_edit_view(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    if request.method == 'POST':
        # request.FILES is required or the documents field silently drops uploads.
        form = EmployeeForm(request.POST, request.FILES, instance=employee)
        if form.is_valid():
            form.save()
            docs = _save_employee_documents(
                employee, form.cleaned_data.get('documents'), request.user)
            _log(request, 'update', 'Employee', employee.employee_id, f'Updated employee {employee.full_name}')
            note = f' {docs} document(s) attached.' if docs else ''
            messages.success(request, f'Employee updated successfully!{note}')
            return redirect('hr_employee_detail', pk=pk)
    else:
        form = EmployeeForm(instance=employee)
    return render(request, 'hr/employee_form.html', {'form': form, 'title': f'Edit Employee {employee.employee_id}', 'employee': employee})


@login_required
@hr_required
def employee_delete_view(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    if employee.salary_slips.exists():
        messages.error(
            request,
            'Cannot delete an employee with payroll history. '
            'Set the status to Resigned or Terminated instead.',
        )
        return redirect('hr_employee_detail', pk=pk)
    if request.method == 'POST':
        emp_id = employee.employee_id
        try:
            employee.delete()
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
            return redirect('hr_employee_detail', pk=pk)
        _log(request, 'delete', 'Employee', emp_id, f'Deleted employee {emp_id}')
        messages.success(request, 'Employee deleted successfully!')
        return redirect('hr_employees')
    return render(request, 'confirm_delete.html', {'object': employee, 'title': 'Delete Employee', 'cancel_url': 'hr_employees'})


# ─── EMPLOYEE SALARY ─────────────────────────────────────────────────────────
@login_required
@hr_required
def employee_salary_add_view(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    if request.method == 'POST':
        form = EmployeeSalaryForm(request.POST)
        if form.is_valid():
            es = form.save(commit=False)
            es.employee = employee
            es.save()
            _log(request, 'create', 'EmployeeSalary', es.pk, f'Added {es.component.name} to {employee.full_name}')
            messages.success(request, 'Salary component added.')
            return redirect('hr_employee_detail', pk=pk)
    else:
        form = EmployeeSalaryForm()
    return render(request, 'hr/salary_form.html', {'form': form, 'employee': employee, 'title': f'Add Salary Component - {employee.full_name}'})


@login_required
@hr_required
def employee_salary_edit_view(request, pk):
    """Change the amount of an earning or deduction on an employee's structure.

    Previously the only way to correct an amount was Remove then Add, because
    ``EmployeeSalary.Meta.unique_together`` forbids a second row for the same
    component.

    Editing here cannot disturb an already-generated payslip:
    ``PayrollRun.generate_slips`` copies these rows into ``SalarySlipItem`` only
    when the slip is first created, so a structure change applies to future
    slips only.
    """
    es = get_object_or_404(EmployeeSalary.objects.select_related('employee', 'component'), pk=pk)
    if request.method == 'POST':
        form = EmployeeSalaryForm(request.POST, instance=es)
        if form.is_valid():
            form.save()
            _log(request, 'update', 'EmployeeSalary', es.pk,
                 f'Updated {es.component.name} for {es.employee.full_name} '
                 f'to {es.amount}')
            messages.success(request, 'Salary component updated.')
            return redirect('hr_employee_detail', pk=es.employee_id)
    else:
        form = EmployeeSalaryForm(instance=es)
    return render(request, 'hr/salary_form.html', {
        'form': form,
        'employee': es.employee,
        'title': f'Edit Salary Component - {es.employee.full_name}',
    })


@login_required
@hr_required
def employee_salary_delete_view(request, pk):
    es = get_object_or_404(EmployeeSalary.objects.select_related('employee', 'component'), pk=pk)
    emp_pk = es.employee_id
    if request.method == 'POST':
        label = f'{es.component.name} for {es.employee.full_name}'
        es.delete()
        # The add and edit views audit-log; this one did not.
        _log(request, 'delete', 'EmployeeSalary', pk, f'Removed {label}')
        messages.success(request, 'Salary component removed.')
    return redirect('hr_employee_detail', pk=emp_pk)


# ─── PAYROLL RUNS ────────────────────────────────────────────────────────────
@login_required
@payroll_access
def payroll_runs_view(request):
    runs = PayrollRun.objects.annotate(count=Count('slips')).all()
    return render(request, 'hr/payroll_runs.html', {'runs': runs})


@login_required
@hr_required
def payroll_run_create_view(request):
    if request.method == 'POST':
        form = PayrollRunForm(request.POST)
        if form.is_valid():
            run = form.save(commit=False)
            run.created_by = request.user
            run.save()
            _log(request, 'create', 'PayrollRun', run.pk, f'Created payroll run {run.period_label}')
            messages.success(request, f'Payroll run {run.period_label} created. Now generate slips.')
            today = timezone.localdate()
            if (run.year, run.month) > (today.year, today.month):
                messages.warning(
                    request, f'{run.period_label} is a future month. Check the month and '
                             f'year before you generate slips.')
            return redirect('hr_payroll_run_detail', pk=run.pk)
    else:
        _today = timezone.localdate()
        form = PayrollRunForm(initial={'month': _today.month, 'year': _today.year})
    return render(request, 'hr/payroll_run_form.html', {'form': form, 'title': 'New Payroll Run'})


@login_required
@payroll_access
def payroll_run_detail_view(request, pk):
    run = get_object_or_404(PayrollRun.objects.prefetch_related('slips__employee'), pk=pk)
    slips = run.slips.select_related('employee', 'employee__department', 'employee__designation').all()
    context = {
        'run': run,
        'slips': slips,
        'total_net': run.total_net,
        'total_gross': sum((s.gross for s in slips), 0),
        'has_zero_slips': any(s.net == 0 and s.status != 'paid' for s in slips),
        'can_process': bool(slips) and (run.status == 'draft' or (
            run.status == 'processed' and any(s.status == 'draft' for s in slips))),
        # Includes a run marked Paid with an approved slip stranded in it.
        'can_pay': run.status == 'processed' or (
            run.status == 'paid' and any(s.status == 'approved' for s in slips)),
    }
    return render(request, 'hr/payroll_run_detail.html', context)


@login_required
@hr_required
def payroll_run_generate_view(request, pk):
    run = get_object_or_404(PayrollRun, pk=pk)
    if request.method == 'POST':
        count = run.generate_slips()
        _log(request, 'create', 'PayrollRun', run.pk, f'Generated {count} slips for {run.period_label}')
        messages.success(request, f'Generated {count} salary slips.')
    return redirect('hr_payroll_run_detail', pk=pk)


@login_required
@hr_required
def payroll_run_process_view(request, pk):
    run = get_object_or_404(PayrollRun, pk=pk)
    if request.method == 'POST':
        try:
            left = approve_run(run, leave_unpaid=request.POST.get('leave_unpaid') == 'on')
        except PayrollError as exc:
            messages.error(request, str(exc))
            return redirect('hr_payroll_run_detail', pk=pk)
        note = f' Left unpaid: {", ".join(s.employee.full_name for s in left)}.' if left else ''
        _log(request, 'update', 'PayrollRun', run.pk, f'Processed payroll run {run.period_label}.{note}')
        messages.success(request, f'Payroll processed. Slips approved.{note}')
    return redirect('hr_payroll_run_detail', pk=pk)


@login_required
@payroll_access
def payroll_run_pay_view(request, pk):
    run = get_object_or_404(PayrollRun, pk=pk)
    if request.method == 'POST':
        try:
            paid, unpaid = pay_run(run, request.user)
        except PayrollError as exc:
            messages.error(request, str(exc))
            return redirect('hr_payroll_run_detail', pk=pk)
        _log(request, 'update', 'PayrollRun', run.pk, f'Paid {paid} salaries for {run.period_label}')
        if paid:
            messages.success(request, f'Paid {paid} salaries and posted to ledger.')
        if unpaid:
            names = ', '.join(s.employee.full_name for s in unpaid)
            messages.warning(
                request, f'Not paid, because no pay is due: {names}. The run stays open '
                         f'until their slips are corrected.')
    return redirect('hr_payroll_run_detail', pk=pk)


# ─── SALARY SLIPS ────────────────────────────────────────────────────────────
@login_required
@payroll_access
def salary_slip_detail_view(request, pk):
    slip = get_object_or_404(SalarySlip.objects.select_related('employee', 'run'), pk=pk)
    items = slip.items.select_related('component').all()
    components = SalaryComponent.objects.filter(is_active=True)
    return render(request, 'hr/salary_slip_detail.html', {
        'slip': slip, 'items': items, 'components': components,
    })


@login_required
@hr_required
def salary_slip_add_item_view(request, pk):
    slip = get_object_or_404(SalarySlip, pk=pk)
    # A draft or approved (processed) slip is still correctable. A *paid* slip is
    # locked: its SalaryPayment has snapshotted slip.net and posted an immutable
    # voucher, so editing the items would leave the payslip disagreeing with the
    # ledger.
    if slip.status == 'paid':
        messages.error(request, 'Slip items cannot be edited once the slip is paid.')
        return redirect('hr_salary_slip_detail', pk=pk)
    if request.method == 'POST':
        component_id = request.POST.get('component')
        # HR-EC-05: the raw POST string used to go straight into
        # `get_or_create(defaults={'amount': amount})`. The exception that
        # escapes from `DecimalField.to_python` on "abc" is
        # `django.core.exceptions.ValidationError`, not `ValueError` or
        # `InvalidOperation`, so the handler below never caught it and the page
        # 500ed. Coerce and validate up front instead of catching afterwards.
        amount = _clean_slip_item_amount(request.POST.get('amount', '0'))
        if amount is None:
            messages.error(request, 'Enter a valid amount: a number of 0 or more.')
            return redirect('hr_salary_slip_detail', pk=pk)
        try:
            component = SalaryComponent.objects.get(pk=component_id)
        except (SalaryComponent.DoesNotExist, ValueError, TypeError):
            messages.error(request, 'Invalid component.')
            return redirect('hr_salary_slip_detail', pk=pk)
        # Why this amount, this month. Kept on the line rather than in the
        # slip's notes so it travels with the deduction it explains and
        # reaches the employee on their payslip.
        reason = (request.POST.get('reason') or '').strip()[:200]
        previous_net = slip.net
        try:
            with transaction.atomic():
                item, created = SalarySlipItem.objects.get_or_create(
                    slip=slip, component=component,
                    defaults={'amount': amount, 'reason': reason})
                if not created:
                    item.amount = amount
                    # Re-submitting the row without a reason must not silently wipe
                    # one already recorded; clearing it is a deliberate act elsewhere.
                    if reason:
                        item.reason = reason
                    item.save()
                slip.recalculate()
                refuse_overdrawn(slip, previous_net)
        except PayrollError as exc:
            messages.error(request, str(exc))
            return redirect('hr_salary_slip_detail', pk=pk)
        messages.success(request, f'Item {component.name} added/updated.')
    return redirect('hr_salary_slip_detail', pk=pk)


@login_required
@hr_required
def salary_slip_remove_item_view(request, pk):
    item = get_object_or_404(SalarySlipItem, pk=pk)
    slip_pk = item.slip.pk
    if item.slip.status == 'paid':
        messages.error(request, 'Slip items cannot be edited once the slip is paid.')
        return redirect('hr_salary_slip_detail', pk=slip_pk)
    if request.method == 'POST':
        slip = item.slip
        previous_net = slip.net
        try:
            with transaction.atomic():
                item.delete()
                slip.recalculate()
                refuse_overdrawn(slip, previous_net)
        except PayrollError as exc:
            messages.error(request, str(exc))
            return redirect('hr_salary_slip_detail', pk=slip_pk)
        messages.success(request, 'Item removed.')
    return redirect('hr_salary_slip_detail', pk=slip_pk)


# ─── ATTENDANCE ──────────────────────────────────────────────────────────────
@login_required
@payroll_access
def attendance_view(request):
    date_filter = request.GET.get('date', timezone.localdate().isoformat())
    records = Attendance.objects.filter(date=date_filter).select_related('employee').all()
    return render(request, 'hr/attendance.html', {
        'records': records,
        'date_filter': date_filter,
    })


@login_required
@hr_required
def attendance_create_view(request):
    """Bulk attendance marking: all employees on one screen.

    HR sees every employee with a status dropdown (Present / Absent / Leave,
    defaulting to Present). Changing only the exceptions and clicking
    'Mark Attendance' records attendance for the chosen date for everyone.
    Re-marking the same date updates existing records instead of duplicating.
    """
    STATUS_OPTIONS = ['present', 'absent', 'leave']
    employees = (
        Employee.objects
        .filter(status__in=['active', 'on_leave'])
        .select_related('department', 'designation')
        .order_by('first_name', 'last_name')
    )

    if request.method == 'POST':
        att_date_str = request.POST.get('date', '')
        try:
            att_date = date.fromisoformat(att_date_str)
        except (ValueError, TypeError):
            # HR-EC-09: this used to fall back to `timezone.localdate()`, so a
            # malformed or missing date silently filed a whole day's attendance
            # under *today*. Attendance is a payroll input — a sheet quietly
            # attributed to the wrong day is worse than a refusal. Same reasoning
            # as `hr/importers.py`, which rejects non-ISO dates rather than
            # guessing between day-first and month-first.
            messages.error(
                request,
                'Enter a valid date in YYYY-MM-DD format. No attendance was recorded.')
            return redirect('hr_attendance_create')

        # Re-marking the same date updates existing rows (no duplicates).
        created = updated = 0
        with transaction.atomic():
            for emp in employees:
                status_value = request.POST.get(f'status_{emp.pk}', 'present')
                if status_value not in STATUS_OPTIONS:
                    status_value = 'present'
                # Employees already on Leave default to 'leave' unless HR
                # explicitly picks something else.
                if status_value == 'present' and emp.status == 'on_leave':
                    status_value = 'leave'
                _, was_created = Attendance.objects.update_or_create(
                    employee=emp,
                    date=att_date,
                    defaults={'status': status_value},
                )
                if was_created:
                    created += 1
                else:
                    updated += 1

        _log(request, 'bulk_create', 'Attendance', att_date.isoformat(),
             f'Marked attendance for {att_date}: {created} created, {updated} updated '
             f'across {employees.count()} employees')
        messages.success(
            request,
            f'Attendance marked for {att_date.isoformat()}: '
            f'{created} created, {updated} updated, {employees.count()} employees total.'
        )
        return redirect('hr_attendance')

    # GET: pre-fill today's date and any existing attendance for that date.
    att_date = timezone.localdate()
    existing = {
        a.employee_id: a
        for a in Attendance.objects.filter(date=att_date)
    }
    employee_rows = []
    for emp in employees:
        att = existing.get(emp.pk)
        employee_rows.append({
            'employee': emp,
            'status': att.status if att else 'present',
        })

    status_labels = [
        (v, label)
        for v, label in Attendance.STATUS_CHOICES
        if v in STATUS_OPTIONS
    ]

    return render(request, 'hr/attendance_form.html', {
        'title': 'Mark Attendance',
        'employee_rows': employee_rows,
        'att_date': att_date,
        'status_labels': status_labels,
        'employee_count': employees.count(),
    })


# ─── LEAVE ───────────────────────────────────────────────────────────────────
@login_required
@payroll_access
def leaves_view(request):
    status_filter = request.GET.get('status', '')
    leaves = Leave.objects.select_related('employee', 'approved_by').all()
    if status_filter:
        leaves = leaves.filter(status=status_filter)
    search = request.GET.get('search', '')
    if search:
        leaves = leaves.filter(
            Q(employee__first_name__icontains=search)
            | Q(employee__last_name__icontains=search)
            | Q(employee__employee_id__icontains=search)
            | Q(reason__icontains=search)
        )

    # HR could see every request but never the entitlement behind it, so there
    # was no way to tell an ordinary request from one that blows the allowance.
    # Balances are computed per (employee, year) and cached across the page so a
    # long list does not re-query for the same person.
    from .models import leave_balance
    leaves = list(leaves)
    cache = {}
    for leave in leaves:
        key = (leave.employee_id, leave.start_date.year)
        if key not in cache:
            cache[key] = {
                row['value']: row
                for row in leave_balance(leave.employee, leave.start_date.year)
            }
        leave.balance = cache[key].get(leave.leave_type)

    context = {
        'leaves': leaves,
        'status_filter': status_filter,
        'search': search,
        'pending_count': Leave.objects.filter(status='pending').count(),
    }
    return render(request, 'hr/leaves.html', context)


@login_required
@hr_required
def leave_create_view(request):
    if request.method == 'POST':
        form = LeaveForm(request.POST)
        if form.is_valid():
            leave = form.save()
            _log(request, 'create', 'Leave', leave.pk, f'Leave applied for {leave.employee.full_name}')
            messages.success(request, 'Leave application recorded.')
            return redirect('hr_leaves')
    else:
        form = LeaveForm()
    return render(request, 'hr/leave_form.html', {'form': form, 'title': 'Apply Leave'})


@login_required
@hr_required
def leave_approve_view(request, pk):
    leave = get_object_or_404(Leave, pk=pk)
    if request.method == 'POST':
        # HR-SEC-04: `leaves.html` only renders the buttons while the leave is
        # pending, so the rule was expressed in the template and this URL sat
        # open behind it — a decided leave could be flipped by POSTing to its
        # pk. The template is the source of truth; `LeaveViewSet` now carries
        # the same guard, returning 409.
        if leave.status != 'pending':
            messages.error(
                request,
                f'This leave has already been {leave.get_status_display().lower()}.')
            return redirect('hr_leaves')
        action = request.POST.get('action', 'approve')
        if action == 'approve':
            # Nothing checked the entitlement before: neither this view nor
            # `LeaveForm`, so HR could approve the 25th annual leave against an
            # 18-day allowance without any warning. Over-approval is still
            # allowed — compassionate and carried-over leave are real — but it
            # now requires a deliberate second click rather than happening
            # silently.
            from .models import leave_balance
            row = next(
                (r for r in leave_balance(leave.employee, leave.start_date.year)
                 if r['value'] == leave.leave_type), None)
            if (row and row['remaining'] is not None
                    and leave.days > row['remaining']
                    and request.POST.get('confirm_over_balance') != 'on'):
                messages.error(
                    request,
                    f"{leave.employee.full_name} has {row['remaining']} day(s) of "
                    f"{row['label'].lower()} leave left in {leave.start_date.year} "
                    f"but this request is for {leave.days}. Tick "
                    f"“Approve beyond balance” to approve it anyway.")
                return redirect('hr_leaves')
        leave.status = 'approved' if action == 'approve' else 'rejected'
        leave.approved_by = request.user
        leave.save()
        _log(request, 'update', 'Leave', leave.pk, f'{leave.get_status_display()} leave for {leave.employee.full_name}')
        messages.success(request, f'Leave {leave.get_status_display()}.')
    return redirect('hr_leaves')


@hr_required
def employee_profile_create_view(request):
    """Create an ERP login (username/password) linked to an existing Employee."""
    if request.method == 'POST':
        form = EmployeeProfileForm(request.POST)
        if form.is_valid():
            user = form.save()
            employee = form.cleaned_data['employee']
            _log(request, 'create', 'EmployeeProfile', employee.employee_id,
                 f'Created employee login for {employee.full_name} ({user.username})')
            messages.success(request,
                             f'Employee login created for {employee.full_name} (username: {user.username}).')
            return redirect('hr_employees')
    else:
        form = EmployeeProfileForm()

    return render(request, 'hr/employee_profile_form.html', {
        'form': form,
        'title': 'Create Employee Profile',
    })


@login_required
def my_leave_view(request):
    """Employee-facing Leave portal: their balance and own requests only."""
    employee = getattr(request.user, 'employee', None)
    if employee is None:
        messages.error(request, 'You do not have an employee profile.')
        return redirect('dashboard')

    status_filter = request.GET.get('status', '')
    leaves_qs = Leave.objects.filter(employee=employee).select_related('approved_by')
    leaves = leaves_qs.all()
    if status_filter:
        leaves = leaves.filter(status=status_filter)

    # Balance per leave type for the current year. Extracted to
    # `hr.models.leave_balance` so HR can see the same figures — and because the
    # inline version here counted the employee's *entire history* against an
    # annual allowance, so everyone read 0 days remaining after two years.
    from .models import leave_balance
    balance_rows = leave_balance(employee)

    context = {
        'employee': employee,
        'balance_rows': balance_rows,
        'leaves': leaves,
        'status_filter': status_filter,
        'total_requests': leaves_qs.count(),
        'pending_count': leaves_qs.filter(status='pending').count(),
        'approved_count': leaves_qs.filter(status='approved').count(),
        'rejected_count': leaves_qs.filter(status='rejected').count(),
        'annual_remaining': next(
            (row['remaining'] for row in balance_rows if row['value'] == 'annual'), 0),
    }
    return render(request, 'hr/my_leave.html', context)


@login_required
def my_leave_apply_view(request):
    """Employee-facing leave application.

    Employees apply only for their own profile: the employee selector is never
    shown and any posted employee value is ignored — the leave is always bound
    to the logged-in employee. All other fields, validation, styling and
    submission logic are identical to the admin Apply Leave form, and requests
    flow into the same workflow for admin review/approval.
    """
    employee = getattr(request.user, 'employee', None)
    if employee is None:
        messages.error(request, 'You do not have an employee profile.')
        return redirect('hr_my_leave')

    form = LeaveForm(request.POST if request.method == 'POST' else None)
    # Employees apply for themselves; drop the employee picker entirely.
    form.fields.pop('employee')
    # Custom grid layout: Days | Leave Type on row 1, then End date | Start
    # date on row 2, then the Reason field.
    form.fields = {name: form.fields[name]
                   for name in ('days', 'leave_type', 'end_date', 'start_date', 'reason')}
    form.fields['leave_type'].widget.input_type = 'float-select'
    form.fields['leave_type'].label = 'Leave Type'

    if request.method == 'POST':
        if form.is_valid():
            leave = form.save(commit=False)
            leave.employee = employee
            leave.save()
            _log(request, 'create', 'Leave', leave.pk, f'Leave applied for {leave.employee.full_name}')
            messages.success(request, 'Leave application submitted for review.')
            return redirect('hr_my_leave')

    return render(request, 'hr/leave_form.html', {'form': form, 'title': 'Apply Leave'})


# ─── REPORTS ─────────────────────────────────────────────────────────────────
@login_required
@payroll_access
def payroll_report_view(request):
    runs = PayrollRun.objects.order_by('-year', '-month')
    return render(request, 'hr/payroll_report.html', {'runs': runs})


# ─── EMPLOYEE SELF-SERVICE: PAYSLIPS ─────────────────────────────────────────
#: What an employee may see of their own payroll.
#:
#: `draft` is excluded deliberately. A draft slip is still being edited
#: item-by-item by HR — `salary_slip_add_item_view` keeps items editable while
#: `status != 'paid'` — so its numbers are explicitly provisional, and showing
#: one would put a figure in front of the employee that is going to change.
EMPLOYEE_VISIBLE_SLIP_STATUSES = ('approved', 'paid')


def _require_employee(request):
    """The employee behind `request.user`, or `None` after messaging them.

    `getattr(..., None)` is correct here: Django's reverse one-to-one raises
    `RelatedObjectDoesNotExist`, which subclasses `AttributeError`, so the
    default is returned rather than the exception escaping.
    """
    employee = getattr(request.user, 'employee', None)
    if employee is None:
        messages.error(request, 'You do not have an employee profile.')
    return employee


def _own_slip_or_404(employee, pk):
    """One lookup that answers ownership and visibility together.

    The ownership predicate lives **inside the queryset** on purpose. It means
    "not yours", "not visible yet" and "does not exist" are a single code path
    that raises `Http404`, so a foreign slip id is indistinguishable from a
    missing one — a 403 would confirm the slip exists and belongs to someone.

    The alternative — fetch by pk, then `if slip.employee != employee: raise` —
    is two statements that can drift apart, and the second is exactly the line a
    later refactor drops.
    """
    return get_object_or_404(
        SalarySlip.objects.select_related(
            'run', 'employee__department', 'employee__designation'),
        pk=pk, employee=employee, status__in=EMPLOYEE_VISIBLE_SLIP_STATUSES)


@login_required
def my_payslips_view(request):
    """Employee-facing payslip list: their own approved/paid slips only."""
    employee = _require_employee(request)
    if employee is None:
        return redirect('dashboard')

    slips = (SalarySlip.objects
             .filter(employee=employee, status__in=EMPLOYEE_VISIBLE_SLIP_STATUSES)
             .select_related('run')
             .order_by('-run__year', '-run__month'))
    return render(request, 'hr/my_payslips.html', {
        'employee': employee,
        'slips': slips,
        'total_net': slips.aggregate(t=Sum('net'))['t'] or 0,
        'slip_count': slips.count(),
    })


def _split_slip_items(slip):
    """Earnings and deductions in one query.

    Partitioned here rather than with a template filter: `SalarySlipItem.Meta`
    already orders by component type, so one `select_related` pass is enough.
    """
    items = list(slip.items.select_related('component'))
    return (
        [i for i in items if i.component.component_type == 'earning'],
        [i for i in items if i.component.component_type == 'deduction'],
    )


@login_required
def my_payslip_detail_view(request, pk):
    employee = _require_employee(request)
    if employee is None:
        return redirect('dashboard')
    slip = _own_slip_or_404(employee, pk)
    earnings, deductions = _split_slip_items(slip)
    return render(request, 'hr/my_payslip_detail.html', {
        'slip': slip,
        'employee': slip.employee,
        'earnings': earnings,
        'deductions': deductions,
    })


def _render_payslip_pdf(slip):
    """Build the payslip PDF. Shared by the employee and HR routes."""
    from payments.pdf_utils import render_to_pdf
    from payments.utils import amount_in_words

    earnings, deductions = _split_slip_items(slip)
    return render_to_pdf('hr/payslip_pdf.html', {
        'slip': slip,
        'employee': slip.employee,
        'run': slip.run,
        'earnings': earnings,
        'deductions': deductions,
        'net_words': amount_in_words(slip.net),
        'payment': getattr(slip, 'payment', None),
    })


def _payslip_pdf_response(slip):
    from django.http import HttpResponse
    pdf = _render_payslip_pdf(slip)
    if not pdf:
        return None
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = (
        f'attachment; filename="payslip_{slip.employee.employee_id}_'
        f'{slip.run.year}-{slip.run.month:02d}.pdf"')
    return response


@login_required
def my_payslip_pdf_view(request, pk):
    employee = _require_employee(request)
    if employee is None:
        return redirect('dashboard')
    # Through the same guard as the detail view — the PDF must not have its own
    # route to the object.
    slip = _own_slip_or_404(employee, pk)
    response = _payslip_pdf_response(slip)
    if response is None:
        messages.error(request, 'Could not generate the payslip PDF.')
        return redirect('hr_my_payslip_detail', pk=slip.pk)
    return response


@login_required
@payroll_access
def salary_slip_pdf_view(request, pk):
    """The same PDF for HR/payroll staff.

    Without this the only party who cannot produce a payslip is the department
    that issues them, which would be the first bug report.
    """
    slip = get_object_or_404(
        SalarySlip.objects.select_related(
            'run', 'employee__department', 'employee__designation'),
        pk=pk)
    response = _payslip_pdf_response(slip)
    if response is None:
        messages.error(request, 'Could not generate the payslip PDF.')
        return redirect('hr_salary_slip_detail', pk=slip.pk)
    return response


@login_required
@require_POST
def my_photo_view(request):
    """An employee setting their own profile photo.

    Gated by the Employee link, not by a role: the point is that anyone on
    staff can do this for themselves without HR. There is no pk in the URL —
    the record comes from `request.user`, so there is nothing to tamper with.

    The counterpart of `my_payslips` and `my_leave`, and like them it is
    absent from the capability registry on purpose: `tests_capability_parity`
    only collects views stamped by `_web_gate`, and listing a self-service
    name in UNGOVERNED_URL_NAMES would fail its "every ungoverned name is
    role-gated" assertion. See the comment in `hr/urls.py`.
    """
    employee = getattr(request.user, 'employee', None)
    if employee is None:
        messages.error(request, 'Your account is not linked to an employee record.')
        return redirect('profile')

    form = EmployeePhotoForm(request.POST, request.FILES, instance=employee)
    if form.is_valid():
        form.save()
        messages.success(
            request,
            'Photo removed.' if not employee.photo else 'Profile photo updated.')
    else:
        for error in form.errors.get('photo', ['Could not update the photo.']):
            messages.error(request, error)
    return redirect('profile')
