from django.urls import path
from core import views_protected_media

from . import views, views_attendance_import

urlpatterns = [
    # Home
    path('', views.hr_home_view, name='hr_home'),

    # Departments
    path('departments/', views.departments_view, name='hr_departments'),
    path('departments/create/', views.department_create_view, name='hr_department_create'),
    path('departments/<int:pk>/edit/', views.department_edit_view, name='hr_department_edit'),
    path('departments/<int:pk>/delete/', views.department_delete_view, name='hr_department_delete'),

    # Designations
    path('designations/', views.designations_view, name='hr_designations'),
    path('designations/create/', views.designation_create_view, name='hr_designation_create'),
    path('designations/<int:pk>/edit/', views.designation_edit_view, name='hr_designation_edit'),
    path('designations/<int:pk>/delete/', views.designation_delete_view, name='hr_designation_delete'),

    # Salary components
    path('salary-components/', views.salary_components_view, name='hr_salary_components'),
    path('salary-components/create/', views.salary_component_create_view, name='hr_salary_component_create'),
    path('salary-components/<int:pk>/edit/', views.salary_component_edit_view, name='hr_salary_component_edit'),
    path('salary-components/<int:pk>/delete/', views.salary_component_delete_view, name='hr_salary_component_delete'),

    # Employees
    path('employees/', views.employees_view, name='hr_employees'),
    path('employees/create/', views.employee_create_view, name='hr_employee_create'),
    path('employees/<int:pk>/', views.employee_detail_view, name='hr_employee_detail'),
    path('employees/<int:pk>/edit/', views.employee_edit_view, name='hr_employee_edit'),
    path('employees/<int:pk>/delete/', views.employee_delete_view, name='hr_employee_delete'),
    path('employees/<int:pk>/documents/upload/', views.employee_document_upload_view, name='hr_employee_document_upload'),
    path('employee-documents/<int:pk>/delete/', views.employee_document_delete_view, name='hr_employee_document_delete'),
    # Gated download. `@login_required` only, because access is decided per
    # object (HR, or the document's own employee) rather than by role — the
    # same shape as the my-payslips routes, and likewise deliberately absent
    # from the capability registry.
    path('employee-documents/<int:pk>/download/',
         views_protected_media.employee_document_download_view,
         name='employee_document_download'),
    # The photo is on protected storage too, so it needs a view to reach it.
    path('employees/<int:pk>/photo/',
         views_protected_media.employee_photo_view,
         name='hr_employee_photo'),
    path('employees/<int:pk>/salary/add/', views.employee_salary_add_view, name='hr_employee_salary_add'),
    path('salary/<int:pk>/edit/', views.employee_salary_edit_view, name='hr_employee_salary_edit'),
    path('salary/<int:pk>/delete/', views.employee_salary_delete_view, name='hr_employee_salary_delete'),
    path('employee-profile/', views.employee_profile_create_view, name='hr_employee_profile_create'),

    # Payroll runs
    path('payroll/', views.payroll_runs_view, name='hr_payroll_runs'),
    path('payroll/create/', views.payroll_run_create_view, name='hr_payroll_run_create'),
    path('payroll/<int:pk>/', views.payroll_run_detail_view, name='hr_payroll_run_detail'),
    path('payroll/<int:pk>/generate/', views.payroll_run_generate_view, name='hr_payroll_run_generate'),
    path('payroll/<int:pk>/process/', views.payroll_run_process_view, name='hr_payroll_run_process'),
    path('payroll/<int:pk>/pay/', views.payroll_run_pay_view, name='hr_payroll_run_pay'),
    path('payroll-report/', views.payroll_report_view, name='hr_payroll_report'),

    # Salary slips
    path('slips/<int:pk>/', views.salary_slip_detail_view, name='hr_salary_slip_detail'),
    path('slips/<int:pk>/add-item/', views.salary_slip_add_item_view, name='hr_salary_slip_add_item'),
    path('slip-items/<int:pk>/remove/', views.salary_slip_remove_item_view, name='hr_salary_slip_remove_item'),

    # Attendance
    path('attendance/', views.attendance_view, name='hr_attendance'),
    path('attendance/create/', views.attendance_create_view, name='hr_attendance_create'),
    path('attendance/import/', views_attendance_import.attendance_import_upload_view,
         name='hr_attendance_import_upload'),
    path('attendance/import/template/',
         views_attendance_import.attendance_import_template_view,
         name='hr_attendance_import_template'),
    path('attendance/import/<int:pk>/preview/',
         views_attendance_import.attendance_import_preview_view,
         name='hr_attendance_import_preview'),
    path('attendance/import/<int:pk>/confirm/',
         views_attendance_import.attendance_import_confirm_view,
         name='hr_attendance_import_confirm'),

    # Leave
    path('leaves/', views.leaves_view, name='hr_leaves'),
    path('leaves/create/', views.leave_create_view, name='hr_leave_create'),
    path('leaves/<int:pk>/approve/', views.leave_approve_view, name='hr_leave_approve'),

    # Employee self-service.
    #
    # These are `@login_required` only and scoped to `request.user.employee`,
    # and they are deliberately absent from both `CAPABILITY_BY_URL_NAME` and
    # `UNGOVERNED_URL_NAMES` in core/capabilities.py. That is not an oversight:
    # a capability answers "may this *role* do X", while these answer "is this
    # row *yours*", which is object-level and per-user by construction. Granting
    # such a capability to a non-employee would grant access to nothing, and
    # revoking it from an employee is not something payroll law allows.
    # `core/tests_capability_parity.py` only collects views carrying `_erp_roles`
    # (stamped by `_web_gate`), so these never appear there — and adding them to
    # `UNGOVERNED_URL_NAMES` would *break* the build, because that test asserts
    # every ungoverned name is itself role-gated. `hr_my_leave` below has worked
    # this way since it shipped.
    path('my-leave/', views.my_leave_view, name='hr_my_leave'),
    path('my-leave/apply/', views.my_leave_apply_view, name='hr_leave_apply'),
    path('my-photo/', views.my_photo_view, name='hr_my_photo'),
    path('my-payslips/', views.my_payslips_view, name='hr_my_payslips'),
    path('my-payslips/<int:pk>/', views.my_payslip_detail_view,
         name='hr_my_payslip_detail'),
    path('my-payslips/<int:pk>/pdf/', views.my_payslip_pdf_view,
         name='hr_my_payslip_pdf'),

    # HR-side payslip PDF (role-gated, so this one IS in the capability map).
    path('slips/<int:pk>/pdf/', views.salary_slip_pdf_view,
         name='hr_salary_slip_pdf'),
]
