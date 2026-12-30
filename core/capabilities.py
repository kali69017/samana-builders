"""The capability registry: what a user can do, independent of their role.

Access is still *described* by the nine roles — a role is the template that
supplies a user's defaults — but it is now *decided* per capability, so a
super-admin can grant or revoke an individual capability for an individual
user without inventing a new role.

Two design choices are load-bearing:

**Every capability carries the role tuple that guards it today**, and
``ROLE_DEFAULTS`` is *derived* from those tuples rather than written out by
hand. "A user with no overrides behaves exactly as before" is therefore true
by construction, and there is **no data migration** — a user with no
``UserPermission`` rows resolves to their role's defaults at request time.

**The web layer resolves the capability from the URL name**, not from the
decorator, so making ~165 decorator call sites capability-aware required
changing none of them. ``request.resolver_match`` is populated before the view
(and so before the decorator's wrapper) runs.

The registry lives in Python, not the database: a capability only exists when
the code enforcing it exists, so the two must ship together, and
``ROLE_DEFAULTS`` must derive from the role tuples, which are already code.
"""
from collections import namedtuple

from .permissions import (
    ADMIN_ROLES, AGENT_VIEW_ROLES, AI_VIEW_ROLES, BASE_VIEW_ROLES,
    BOOKING_CREATE_ROLES,
    FINANCE_ROLES, HR_MANAGEMENT_ROLES, LEAD_VIEW_ROLES, MANAGEMENT_ROLES,
    MILESTONE_VIEW_ROLES, PAYMENT_CREATE_ROLES, PAYMENT_VERIFIER_ROLES,
    PAYMENTS_ACCESS_ROLES, PAYROLL_ROLES, PROPERTY_VIEW_ROLES,
)

#: Every role that has ordinary ERP access, plus the two view-only roles.
ALL_ERP_ROLES = MILESTONE_VIEW_ROLES

Cap = namedtuple('Cap', 'code label group roles')

#: ``roles`` is the tuple that guards this capability in the current code, and
#: is what ROLE_DEFAULTS is derived from. Changing one changes who gets the
#: capability by default — the parity test will tell you if it stops matching
#: the decorator actually protecting the view.
CAPABILITIES = (
    # ── Module access (roughly one per sidebar entry) ────────────────────────
    Cap('dashboard.view',       'Dashboard',              'General',  ALL_ERP_ROLES),
    Cap('profile.view',         'Own profile',            'General',  ALL_ERP_ROLES),

    Cap('customers.view',       'Customers',              'CRM',      MANAGEMENT_ROLES),
    Cap('leads.view',           'Leads',                  'CRM',      LEAD_VIEW_ROLES),
    Cap('agents.view',          'Agents',                 'CRM',      AGENT_VIEW_ROLES),

    Cap('properties.view',      'Properties',             'Projects', PROPERTY_VIEW_ROLES),
    Cap('milestones.view',      'Milestones',             'Projects', MILESTONE_VIEW_ROLES),

    Cap('bookings.view',        'Bookings',               'Sales',    MANAGEMENT_ROLES),
    # Creation is wider than view: sales open bookings, but the list and detail
    # pages stay management-tier. Matches BookingViewSet's write tuple.
    Cap('bookings.create',      'Open a booking',         'Sales',    BOOKING_CREATE_ROLES),
    Cap('installments.view',    'Installment plans',      'Sales',    FINANCE_ROLES),

    Cap('payments.view',        'Payments',               'Finance',  PAYMENTS_ACCESS_ROLES),
    Cap('payments.create',      'Record a payment',       'Finance',  PAYMENT_CREATE_ROLES),
    Cap('receipts.view',        'Receipts & invoices',    'Finance',  PAYMENTS_ACCESS_ROLES),
    Cap('refunds.view',         'Refunds',                'Finance',  FINANCE_ROLES),
    Cap('expenses.view',        'Expenses',               'Finance',  FINANCE_ROLES),
    Cap('office_expenses.view', 'Company expenses',       'Finance',  FINANCE_ROLES),
    Cap('project_costs.view',   'Project costs',          'Finance',  FINANCE_ROLES),
    Cap('offices.view',         'Offices',                'Finance',  FINANCE_ROLES),
    Cap('expense_categories.view', 'Expense categories',  'Finance',  FINANCE_ROLES),
    Cap('ledger.view',          'Ledger & trial balance', 'Finance',  FINANCE_ROLES),
    Cap('vouchers.view',        'Vouchers',               'Finance',  FINANCE_ROLES),
    Cap('account_heads.view',   'Chart of accounts',      'Finance',  FINANCE_ROLES),
    Cap('project_finance.view', 'Project finance',        'Finance',  FINANCE_ROLES),
    Cap('reports.view',         'Financial reports',      'Finance',  FINANCE_ROLES),

    Cap('hr.view',              'HR overview & payroll',  'HR',       PAYROLL_ROLES),
    Cap('employees.view',       'Employees',              'HR',       PAYROLL_ROLES),
    Cap('hr.manage',            'Manage HR records',      'HR',       HR_MANAGEMENT_ROLES),

    Cap('ai.view',              'AI assistant',           'AI',       AI_VIEW_ROLES),
    Cap('ai.insights',          'AI insights',            'AI',       FINANCE_ROLES),
    Cap('ai.hr',                'AI HR tools',            'AI',       HR_MANAGEMENT_ROLES),

    Cap('users.view',           'View users',             'Admin',    MANAGEMENT_ROLES),
    Cap('audit.view',           'Audit log',              'Admin',    MANAGEMENT_ROLES),
    Cap('notifications.view',   'Notifications',          'Admin',    MANAGEMENT_ROLES),

    # ── Sensitive actions ────────────────────────────────────────────────────
    Cap('payments.verify',      'Verify payments',        'Finance',  PAYMENT_VERIFIER_ROLES),
    Cap('payments.reject',      'Reject / bounce / reverse payments',
                                                          'Finance',  ADMIN_ROLES),
    Cap('refunds.approve',      'Approve refunds',        'Finance',  ADMIN_ROLES),
    Cap('refunds.process',      'Process refunds',        'Finance',  MANAGEMENT_ROLES),
    Cap('office_expenses.approve', 'Approve / pay company expenses',
                                                          'Finance',  MANAGEMENT_ROLES),
    Cap('project_costs.approve', 'Approve / pay project costs',
                                                          'Finance',  MANAGEMENT_ROLES),
    Cap('vouchers.post',        'Post / unlock vouchers', 'Finance',  MANAGEMENT_ROLES),
    Cap('vouchers.delete',      'Delete vouchers',        'Finance',  ADMIN_ROLES),
    Cap('records.delete',       'Delete records',         'General',  MANAGEMENT_ROLES),
    Cap('bookings.manage',      'Confirm / cancel / deliver / transfer bookings',
                                                          'Sales',    MANAGEMENT_ROLES),
    Cap('properties.manage',    'Create / edit / delete projects & plots',
                                                          'Projects', MANAGEMENT_ROLES),
    Cap('users.manage',         'Create / edit / deactivate users',
                                                          'Admin',    ADMIN_ROLES),
    Cap('backup.run',           'Database backup & restore',
                                                          'Admin',    ADMIN_ROLES),
    Cap('settings.manage',      'Company settings',       'Admin',    ADMIN_ROLES),
    Cap('notifications.view_all', 'See every notification row',
                                                          'Admin',    ADMIN_ROLES),

    # ── Write levels split out of `.view` ────────────────────────────────────
    # Eleven capabilities named `.view` were also gating create/edit/delete and
    # — worst — approval of spending: `expenses.view` carried `expense_approve`,
    # `expense_reject` and `expense_mark_paid`, so granting someone "view
    # expenses" granted them authorisation of company money.
    #
    # Each capability below declares the role tuple its views ALREADY carry, so
    # `ROLE_DEFAULTS` is unchanged and no user's access moves by default. What
    # changes is that a super-admin can now revoke the write half while leaving
    # the read half in place, which was impossible before.
    Cap('customers.manage',     'Create / edit customers',
                                                          'CRM',      MANAGEMENT_ROLES),
    Cap('leads.manage',         'Create / edit / convert leads',
                                                          'CRM',      LEAD_VIEW_ROLES),
    Cap('installments.manage',  'Create / edit installment plans & rows',
                                                          'Sales',    FINANCE_ROLES),
    Cap('expenses.manage',      'Create / edit / delete expenses',
                                                          'Finance',  FINANCE_ROLES),
    Cap('expenses.approve',     'Approve / reject / pay expenses',
                                                          'Finance',  FINANCE_ROLES),
    Cap('office_expenses.manage', 'Create / edit company expenses',
                                                          'Finance',  FINANCE_ROLES),
    Cap('project_costs.manage', 'Create / edit project costs',
                                                          'Finance',  FINANCE_ROLES),
    Cap('offices.manage',       'Create / edit offices',  'Finance',  FINANCE_ROLES),
    Cap('expense_categories.manage', 'Create / edit / delete expense categories',
                                                          'Finance',  FINANCE_ROLES),
    Cap('account_heads.manage', 'Create / edit account heads',
                                                          'Finance',  FINANCE_ROLES),
    Cap('vouchers.manage',      'Create vouchers',        'Finance',  FINANCE_ROLES),
    Cap('refunds.manage',       'Raise a refund',         'Finance',  FINANCE_ROLES),
    Cap('hr.payroll_pay',       'Pay a payroll run',      'HR',       PAYROLL_ROLES),
)

#: Human-readable access level per capability suffix, and the order they are
#: shown in. This is what lets the permissions screen present a module as a few
#: labelled rows ("Read", "Create / edit", "Authorise") instead of a flat list
#: of codes — which is what "module-wise permissions" means in practice.
#:
#: Note there is deliberately no "Read-only" level. Read-only is the *absence*
#: of the write levels, so it is derived and displayed, never granted: offering
#: it as a checkbox alongside "Create / edit" would let an administrator tick a
#: contradiction, and whichever way the code resolved it, one of the two boxes
#: would be lying about what it did.
LEVEL_BY_SUFFIX = {
    'view': 'Read',
    'create': 'Create',
    'manage': 'Create / edit',
    'approve': 'Authorise',
    'verify': 'Authorise',
    'reject': 'Authorise',
    'process': 'Authorise',
    'post': 'Authorise',
    'payroll_pay': 'Authorise',
    'delete': 'Delete',
    'run': 'Run',
    'view_all': 'Read (all)',
    'insights': 'Read',
    'hr': 'Read',
}
LEVEL_ORDER = ('Read', 'Read (all)', 'Create', 'Create / edit', 'Authorise',
               'Delete', 'Run')


def level_of(code):
    """The access level a capability represents, e.g. `expenses.approve` -> Authorise."""
    return LEVEL_BY_SUFFIX.get(code.rsplit('.', 1)[-1], 'Other')


def module_of(code):
    """The module a capability belongs to, e.g. `expenses.approve` -> expenses."""
    return code.split('.', 1)[0]


BY_CODE = {cap.code: cap for cap in CAPABILITIES}
ALL_CODES = frozenset(BY_CODE)

#: Display order for the super-admin grid.
GROUP_ORDER = ('General', 'CRM', 'Projects', 'Sales', 'Finance', 'HR', 'AI', 'Admin')


def _build_role_defaults():
    from .models import UserProfile
    return {
        role: frozenset(cap.code for cap in CAPABILITIES if role in cap.roles)
        for role, _label in UserProfile.ROLE_CHOICES
    }


class _RoleDefaults(dict):
    """Lazy ``{role: frozenset(codes)}`` — avoids importing models at import time."""

    _built = False

    def _ensure(self):
        if not self._built:
            self.update(_build_role_defaults())
            self._built = True

    def __getitem__(self, key):
        self._ensure()
        return super().__getitem__(key)

    def get(self, key, default=None):
        self._ensure()
        return super().get(key, default)

    def items(self):
        self._ensure()
        return super().items()

    def keys(self):
        self._ensure()
        return super().keys()

    def __iter__(self):
        self._ensure()
        return super().__iter__()

    def __contains__(self, key):
        self._ensure()
        return super().__contains__(key)


ROLE_DEFAULTS = _RoleDefaults()


# ── URL name → capability ────────────────────────────────────────────────────
# Authored from an introspection pass over the real URLconf, not from prose.
# An unmapped URL name keeps exactly its current behaviour, which is also the
# incremental rollout lever. `core.tests_capability_parity` fails the build if a
# guarded URL is missing here, or if a mapping's roles disagree with the
# decorator actually protecting the view.
CAPABILITY_BY_URL_NAME = {
    # Dashboard & profile
    'dashboard': 'dashboard.view',
    'profile': 'profile.view',
    'revenue_trend_data': 'reports.view',

    # Customers
    'customers': 'customers.view',
    'customer_detail': 'customers.view',
    'customer_create': 'customers.manage',
    'customer_document_upload': 'customers.manage',
    'customer_document_delete': 'customers.manage',
    'customer_edit': 'customers.manage',
    'customer_nominee_manage': 'customers.view',
    'customer_do_not_contact': 'customers.view',
    'customer_profile_pdf': 'customers.view',
    'customer_delete': 'records.delete',
    'customer_profile_create': 'users.manage',

    # Properties
    'properties': 'properties.view',
    'plot_detail': 'properties.view',
    'project_create': 'properties.manage',
    'project_edit': 'properties.manage',
    'project_delete': 'properties.manage',
    'plot_create': 'properties.manage',
    'plot_edit': 'properties.manage',
    'plot_delete': 'properties.manage',
    'plot_price_json': 'properties.manage',
    'reservation_create': 'properties.manage',
    'plot_import_upload': 'properties.manage',
    'plot_import_template': 'properties.manage',
    'plot_import_preview': 'properties.manage',
    'plot_import_confirm': 'properties.manage',

    # Milestones
    'milestones': 'milestones.view',
    'milestone_create': 'properties.manage',
    'milestone_edit': 'properties.manage',
    'milestone_delete': 'properties.manage',
    'milestone_detail': 'properties.manage',

    # Bookings
    'bookings': 'bookings.view',
    'booking_create': 'bookings.create',
    'booking_detail': 'bookings.view',
    'booking_edit': 'bookings.manage',
    'booking_confirm': 'bookings.manage',
    'booking_cancel': 'bookings.manage',
    'booking_reopen': 'bookings.manage',
    'booking_deliver': 'bookings.manage',
    'booking_transfer': 'bookings.manage',
    'booking_delete': 'bookings.manage',

    # Payments
    'payments': 'payments.view',
    'payment_detail': 'payments.view',
    'payment_create': 'payments.create',
    'payment_verify': 'payments.verify',
    'payment_reject': 'payments.reject',
    'payment_bounce': 'payments.reject',
    'payment_reverse': 'payments.reject',

    # Receipts & invoices
    'receipt_detail': 'receipts.view',
    'receipt_pdf': 'receipts.view',
    'invoice_pdf': 'receipts.view',

    # Refunds
    'refunds': 'refunds.view',
    'refund_create': 'refunds.manage',
    'refund_suggestion_json': 'refunds.manage',
    'refund_approve': 'refunds.approve',
    'refund_process': 'refunds.process',

    # Installments
    'installment_plans': 'installments.view',
    'installment_plan_detail': 'installments.view',
    'installment_mark_paid': 'installments.manage',
    'installment_reschedule': 'installments.view',
    'installment_plan_create': 'installments.manage',
    'installment_plan_edit': 'installments.manage',
    'installment_plan_regenerate': 'installments.manage',
    'installment_add': 'installments.manage',
    'installment_edit': 'installments.manage',
    'installment_plan_apply_template': 'installments.view',
    # Destructive, so management-tier like every other delete in the ERP.
    'installment_plan_delete': 'records.delete',
    'installment_delete': 'records.delete',
    # Restructure removes installment rows, so it sits at the delete tier.
    'installment_plan_restructure': 'records.delete',
    'plan_templates': 'installments.view',
    'plan_template_create': 'installments.manage',
    'plan_template_edit': 'installments.manage',
    'plan_template_toggle_active': 'installments.view',
    'plan_template_delete': 'records.delete',

    # Expenses
    'expenses': 'expenses.view',
    'expense_create': 'expenses.manage',
    'expense_edit': 'expenses.manage',
    'expense_detail': 'expenses.view',
    'expense_delete': 'expenses.manage',
    'expense_approve': 'expenses.approve',
    'expense_reject': 'expenses.approve',
    'expense_mark_paid': 'expenses.approve',

    # Finance — ledger & trial balance
    'finance_home': 'ledger.view',
    'finance_ledger': 'ledger.view',
    'finance_ledger_export_excel': 'ledger.view',
    'finance_ledger_export_pdf': 'ledger.view',
    'finance_trial_balance': 'ledger.view',
    'finance_trial_balance_export_excel': 'ledger.view',
    'finance_trial_balance_export_pdf': 'ledger.view',

    # Finance — vouchers
    'finance_vouchers': 'vouchers.view',
    'finance_voucher_detail': 'vouchers.view',
    'finance_voucher_create': 'vouchers.manage',
    'finance_voucher_post': 'vouchers.post',
    'finance_voucher_unlock': 'vouchers.post',
    'finance_voucher_delete': 'vouchers.delete',
    'finance_deleted_vouchers': 'vouchers.delete',

    # Finance — chart of accounts
    'finance_account_heads': 'account_heads.view',
    'finance_account_head_create': 'account_heads.manage',
    'finance_account_head_edit': 'account_heads.manage',
    'finance_account_head_delete': 'records.delete',

    # Finance — offices, categories, company expenses, project costs
    'finance_offices': 'offices.view',
    'finance_office_create': 'offices.manage',
    'finance_office_edit': 'offices.manage',
    'finance_office_delete': 'records.delete',
    'finance_expense_categories': 'expense_categories.view',
    'finance_expense_category_create': 'expense_categories.manage',
    'finance_expense_category_edit': 'expense_categories.manage',
    'finance_expense_category_delete': 'expense_categories.manage',
    'finance_expense_category_toggle_active': 'expense_categories.view',
    'finance_office_expenses': 'office_expenses.view',
    'finance_office_expense_create': 'office_expenses.manage',
    'finance_office_expense_edit': 'office_expenses.manage',
    'finance_office_expense_report': 'office_expenses.view',
    'finance_office_expense_approve': 'office_expenses.approve',
    'finance_office_expense_pay': 'office_expenses.approve',
    'finance_project_costs': 'project_costs.view',
    'finance_project_cost_create': 'project_costs.manage',
    'finance_project_cost_edit': 'project_costs.manage',
    'finance_project_cost_approve': 'project_costs.approve',
    'finance_project_cost_pay': 'project_costs.approve',
    'finance_project_cost_delete': 'project_costs.approve',
    'finance_project_finance': 'project_finance.view',
    'finance_project_budget': 'project_finance.view',
    'finance_project_investment': 'project_finance.view',

    # Reports
    'financial_reports': 'reports.view',
    'financial_reports_pdf': 'reports.view',
    'receivables_aging': 'reports.view',
    'sales_report': 'reports.view',

    # HR
    'hr_home': 'hr.view',
    'hr_employees': 'employees.view',
    'hr_employee_detail': 'employees.view',
    'hr_payroll_runs': 'hr.view',
    'hr_payroll_run_detail': 'hr.view',
    'hr_payroll_run_pay': 'hr.payroll_pay',
    'hr_payroll_report': 'hr.view',
    'hr_salary_slip_detail': 'hr.view',
    # The HR-side payslip PDF renders the same data as the detail page.
    # (The employee-facing `hr_my_payslip_pdf` is `@login_required` only and is
    # deliberately unregistered — see the note in hr/urls.py.)
    'hr_salary_slip_pdf': 'hr.view',
    'hr_attendance': 'hr.view',
    'hr_leaves': 'hr.view',
    'hr_employee_create': 'hr.manage',
    'hr_employee_edit': 'hr.manage',
    'hr_employee_delete': 'hr.manage',
    'hr_employee_salary_add': 'hr.manage',
    'hr_employee_salary_edit': 'hr.manage',
    'hr_employee_salary_delete': 'hr.manage',
    'hr_employee_document_upload': 'hr.manage',
    'hr_employee_document_delete': 'hr.manage',
    'hr_employee_profile_create': 'hr.manage',
    'hr_departments': 'hr.manage',
    'hr_department_create': 'hr.manage',
    'hr_department_edit': 'hr.manage',
    'hr_department_delete': 'hr.manage',
    'hr_designations': 'hr.manage',
    'hr_designation_create': 'hr.manage',
    'hr_designation_edit': 'hr.manage',
    'hr_designation_delete': 'hr.manage',
    'hr_salary_components': 'hr.manage',
    'hr_salary_component_create': 'hr.manage',
    'hr_salary_component_edit': 'hr.manage',
    'hr_salary_component_delete': 'hr.manage',
    'hr_payroll_run_create': 'hr.manage',
    'hr_payroll_run_generate': 'hr.manage',
    'hr_payroll_run_process': 'hr.manage',
    'hr_salary_slip_add_item': 'hr.manage',
    'hr_salary_slip_remove_item': 'hr.manage',
    'hr_attendance_create': 'hr.manage',
    # Bulk import writes attendance records, so it sits with `hr.manage`
    # alongside manual marking — not with `hr.view`. All four steps are gated,
    # including the template download, because the template reveals the
    # employee-code scheme.
    'hr_attendance_import_upload': 'hr.manage',
    'hr_attendance_import_template': 'hr.manage',
    'hr_attendance_import_preview': 'hr.manage',
    'hr_attendance_import_confirm': 'hr.manage',
    'hr_leave_create': 'hr.manage',
    'hr_leave_approve': 'hr.manage',

    # Leads & agents
    'leads': 'leads.view',
    'lead_create': 'leads.manage',
    'lead_detail': 'leads.view',
    'lead_edit': 'leads.manage',
    'lead_status_update': 'leads.manage',
    'lead_note_add': 'leads.manage',
    'lead_convert': 'leads.manage',
    'lead_delete': 'records.delete',
    'agents': 'agents.view',
    'agent_create': 'bookings.manage',
    'agent_edit': 'bookings.manage',
    'agent_delete': 'bookings.manage',
    'agent_commission_payment': 'bookings.manage',

    # AI
    'ai_assistant_page': 'ai.view',
    'ai_insights_page': 'ai.insights',

    # Admin
    'users': 'users.view',
    'user_create': 'users.manage',
    'user_edit': 'users.manage',
    'user_role_update': 'users.manage',
    'user_deactivate': 'users.manage',
    'audit_logs': 'audit.view',
    'notifications': 'notifications.view',
    'company_settings': 'settings.manage',
    'backup': 'backup.run',
    'backup_download': 'backup.run',
    'backup_restore_latest': 'backup.run',
    'backup_restore_upload': 'backup.run',
}

#: Routes deliberately left OUTSIDE the capability system: they stay gated on
#: the super_admin role alone and can never be granted to anyone else.
#:
#: * ``user_permissions`` — if managing permissions were itself grantable, a
#:   granted admin could escalate themselves to super-admin powers.
#: * ``payment_edit`` — amending a payment rewrites posted ledger entries. It
#:   is the narrowest privilege in the system and is not delegated.
UNGOVERNED_URL_NAMES = frozenset({
    'user_permissions',
    'payment_edit',
})


#: DRF router basename → capability for SAFE_METHODS reads.
#:
#: Only listed here where the permission class (a) funnels through
#: ``user_role_allows`` and (b) passes a role tuple **identical** to the
#: capability's. ``request_allows`` degrades to the plain role test on any
#: mismatch, so a wrong entry would be silently inert rather than dangerous —
#: but an inert entry is misleading, so the deliberately-omitted cases are
#: named below.
#:
#: Not capability-governed, and why:
#:
#: * ``customer``, ``customerledgerentry`` — their permission class reads on
#:   ``ADMIN_ROLES`` while the web ``customers.view`` is ``MANAGEMENT_ROLES``,
#:   so no capability matches the read tuple. Writes are still governed, via
#:   ``API_WRITE_CAPABILITY_BY_BASENAME``.
#: * ``lead``, ``leadnote`` — ``IsCRMViewer`` reads on
#:   ``MANAGEMENT_ROLES + ('sales',)``, which no capability matches; the web
#:   ``leads.view`` is the wider ``LEAD_VIEW_ROLES``.
#: * ``agent`` — ``IsAdminOrManagementRead`` reads on ``MANAGEMENT_ROLES``,
#:   while the web ``agents.view`` is the much wider ``AGENT_VIEW_ROLES``.
#: * properties endpoints — ``ReadOnlyForLowerRoles`` reads on "any
#:   authenticated non-portal-customer", which is not a role tuple at all.
#:
#: ``employee`` maps to ``hr.manage`` rather than ``employees.view`` because
#: ``IsHRManagement`` excludes ``accounts`` on the API while ``payroll_access``
#: admits it on the web — a pre-existing divergence this does not change.
CAPABILITY_BY_API_BASENAME = {
    'user': 'users.manage',
    'auditlog': 'audit.view',
    'companysettings': 'users.view',
    'payment': 'payments.view',
    'receipt': 'receipts.view',
    'refund': 'refunds.view',
    'paymentallocation': 'payments.view',
    'employee': 'hr.manage',
    'department': 'hr.manage',
    'designation': 'hr.manage',
    'salarycomponent': 'hr.manage',
    'employeesalary': 'hr.manage',
    'payrollrun': 'hr.manage',
    'salaryslip': 'hr.manage',
    'salarypayment': 'hr.manage',
    'attendance': 'hr.manage',
    'leave': 'hr.manage',
    'office': 'offices.view',
    'expensecategory': 'expense_categories.view',
    'officeexpense': 'office_expenses.view',
    'projectcost': 'project_costs.view',
    'projectbudget': 'project_finance.view',
    'projectinvestment': 'project_finance.view',
    'accounthead': 'account_heads.view',
    'voucher': 'vouchers.view',
}


#: DRF router basename → ``(create capability, modify capability)`` for writes.
#:
#: **These restrict; they never widen.** ``api_write_allows`` applies the
#: capability *on top of* the role tuple the permission class already passes, so
#: a revoke closes the endpoint and a grant cannot open one the role denies. The
#: asymmetry with the web — where a grant does widen — is deliberate, and it is
#: what makes this change provably default-preserving: adding a condition can
#: only ever subtract access, so ``api/tests_api_permission_matrix`` stays green
#: by construction.
#:
#: It is also not merely conservatism. Several API write tuples diverge from the
#: module capability that names the same action, so honouring a grant here would
#: silently move default access:
#:
#: * ``booking`` writes exclude ``accounts``, but ``bookings.create`` includes it
#:   (it is ``BOOKING_CREATE_ROLES``). A grant-widens rule would hand every
#:   ``accounts`` user the booking POST that the API deliberately closed.
#: * ``lead``/``leadnote`` and ``customer`` writes are admin-only, while
#:   ``leads.manage`` is ``LEAD_VIEW_ROLES`` and ``customers.manage`` is
#:   ``MANAGEMENT_ROLES``.
#:
#: Reconciling those tuples is worth doing, but it is a change of access policy
#: and belongs in its own review — not smuggled in under a wiring fix.
#:
#: Capabilities mirror the web twin's mapping in ``CAPABILITY_BY_URL_NAME``:
#: ``booking_create`` → ``bookings.create`` and ``booking_edit`` →
#: ``bookings.manage``, so the same revoke closes both surfaces.
#:
#: Deliberately absent:
#:
#: * ``agent`` — there is no agent write capability to apply; the web has only
#:   ``agents.view``.
#: * ``payment`` modify — the web twin ``payment_edit`` is in
#:   ``UNGOVERNED_URL_NAMES``; amending a posted payment is not delegated on
#:   either surface.
#: * ``auditlog``, ``profile``, ``pricehistory``, ``receipt`` — read-only
#:   viewsets, so there is no write to gate.
#: * ``companysettings`` — a ``GenericViewSet`` exposing custom actions only,
#:   with no CRUD write to attach a capability to.
_HR = ('hr.manage', 'hr.manage')
_PROPERTIES = ('properties.manage', 'properties.manage')
API_WRITE_CAPABILITY_BY_BASENAME = {
    'user': ('users.manage', 'users.manage'),
    'lead': ('leads.manage', 'leads.manage'),
    'leadnote': ('leads.manage', 'leads.manage'),
    'customer': ('customers.manage', 'customers.manage'),
    'customerledgerentry': ('customers.manage', 'customers.manage'),
    'project': _PROPERTIES,
    'projectphase': _PROPERTIES,
    'plot': _PROPERTIES,
    'plotfeature': _PROPERTIES,
    'projectmilestone': _PROPERTIES,
    'reservation': _PROPERTIES,
    'booking': ('bookings.create', 'bookings.manage'),
    'bookingtransfer': ('bookings.manage', 'bookings.manage'),
    'earlysettlement': ('bookings.manage', 'bookings.manage'),
    'installmentplan': ('installments.manage', 'installments.manage'),
    'installment': ('installments.manage', 'installments.manage'),
    'installmentplantemplate': ('installments.manage', 'installments.manage'),
    'payment': ('payments.create', None),
    'paymentallocation': ('payments.create', 'payments.create'),
    'refund': ('refunds.manage', 'refunds.manage'),
    'department': _HR,
    'designation': _HR,
    'salarycomponent': _HR,
    'employee': _HR,
    'employeesalary': _HR,
    'payrollrun': _HR,
    'salaryslip': _HR,
    'salarypayment': _HR,
    'attendance': _HR,
    'leave': _HR,
    'office': ('offices.manage', 'offices.manage'),
    'expensecategory': ('expense_categories.manage', 'expense_categories.manage'),
    'officeexpense': ('office_expenses.manage', 'office_expenses.manage'),
    'projectcost': ('project_costs.manage', 'project_costs.manage'),
    'projectbudget': ('project_finance.view', 'project_finance.view'),
    'projectinvestment': ('project_finance.view', 'project_finance.view'),
    'accounthead': ('account_heads.manage', 'account_heads.manage'),
    'voucher': ('vouchers.manage', 'vouchers.manage'),
}

#: Only the plain CRUD writes resolve a capability here. A custom ``@action``
#: (``verify``, ``approve``, ``mark_bounced``, …) carries its own gate — often a
#: dedicated permission class — and its ``url_name`` strips to the same basename,
#: so matching on the method alone would apply the *create* capability to an
#: approval. Keyed on ``view.action``, which DRF sets before ``check_permissions``.
API_CREATE_ACTIONS = frozenset({'create'})
API_MODIFY_ACTIONS = frozenset({'update', 'partial_update', 'destroy'})


def api_write_capability(request, view):
    """The capability restricting this CRUD write, or ``None``.

    ``None`` means "no extra condition" — the caller keeps exactly the role test
    it already applied. That covers custom actions, read-only viewsets, non-
    viewset APIViews, and the deliberately absent basenames listed above.
    """
    action = getattr(view, 'action', None)
    if action in API_CREATE_ACTIONS:
        index = 0
    elif action in API_MODIFY_ACTIONS:
        index = 1
    else:
        return None
    basename = getattr(view, 'basename', None)
    if basename is None:
        match = getattr(request, 'resolver_match', None)
        name = (getattr(match, 'url_name', '') or '') if match else ''
        basename = name.rsplit('-', 1)[0] if '-' in name else name
    pair = API_WRITE_CAPABILITY_BY_BASENAME.get(basename)
    return pair[index] if pair else None


def capability_for_request(request, default=None):
    """The capability guarding the current URL, or ``default``.

    ``resolver_match`` is ``None`` when a view is called directly (a bare
    ``RequestFactory`` in a unit test), in which case the caller falls back to
    the plain role test — which is exactly the pre-capability behaviour.
    """
    match = getattr(request, 'resolver_match', None)
    if match is None:
        return default
    name = match.url_name or ''
    if name in CAPABILITY_BY_URL_NAME:
        return CAPABILITY_BY_URL_NAME[name]
    basename = name.rsplit('-', 1)[0] if '-' in name else name
    return CAPABILITY_BY_API_BASENAME.get(basename, default)


def permission_overrides(user):
    """``{code: effect}`` for this user's explicit rows only — no role defaults.

    Separate from ``effective_capabilities`` because the API needs to tell
    "revoked by a super-admin" apart from "never a default of this role". Both
    are absent from the effective set, but only the first should close an API
    endpoint: see ``core.permissions.api_write_allows``.

    Shares the single per-request query with ``effective_capabilities``.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return {}
    cached = getattr(user, '_erp_overrides', None)
    if cached is not None:
        return cached

    from .models import UserPermission
    rows = {code: effect
            for code, effect in (UserPermission.objects
                                 .filter(user=user)
                                 .values_list('capability', 'effect'))
            if code in ALL_CODES}  # renamed or retired code: ignore, never raise
    try:
        user._erp_overrides = rows
    except AttributeError:
        pass
    return rows


def is_revoked(user, code):
    """True only when a super-admin explicitly revoked ``code`` for this user."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if user.is_superuser:
        return False
    from .models import UserPermission
    return permission_overrides(user).get(code) == UserPermission.REVOKE


def effective_capabilities(user):
    """Every capability this user effectively holds.

    ``ROLE_DEFAULTS[role] + explicit grants - explicit revokes``. Memoised on
    the user instance, so the context processor, every web decorator and all
    the DRF permission classes share **one** query per request (zero for a
    superuser or an anonymous user). There is no cross-request cache, so a role
    or grant change takes effect on the next request with no invalidation step.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return frozenset()
    if user.is_superuser:
        return ALL_CODES
    cached = getattr(user, '_erp_capabilities', None)
    if cached is not None:
        return cached

    role = getattr(getattr(user, 'profile', None), 'role', None)
    # No profile means no role, which means no access — preserved exactly.
    codes = set(ROLE_DEFAULTS.get(role, frozenset()))

    from .models import UserPermission
    for code, effect in permission_overrides(user).items():
        if effect == UserPermission.GRANT:
            codes.add(code)
        else:
            codes.discard(code)

    result = frozenset(codes)
    try:
        user._erp_capabilities = result
    except AttributeError:
        pass
    return result


def invalidate_capabilities(user):
    """Drop the per-request memos after mutating a user's overrides."""
    for attr in ('_erp_capabilities', '_erp_overrides'):
        try:
            delattr(user, attr)
        except (AttributeError, KeyError):
            pass


def has_capability(user_or_request, code):
    """``has_capability(request, 'payments.verify')`` or pass a User."""
    user = getattr(user_or_request, 'user', user_or_request)
    return code in effective_capabilities(user)


def capability_rows_for(user):
    """Grid rows for the super-admin screen: effective vs default vs override."""
    from .models import UserPermission
    role = getattr(getattr(user, 'profile', None), 'role', None)
    defaults = ROLE_DEFAULTS.get(role, frozenset())
    effective = effective_capabilities(user)
    overrides = dict(UserPermission.objects.filter(user=user)
                     .values_list('capability', 'effect'))
    rows = []
    for cap in CAPABILITIES:
        rows.append({
            'code': cap.code,
            'label': cap.label,
            'group': cap.group,
            'default': cap.code in defaults,
            'effective': cap.code in effective,
            'override': overrides.get(cap.code),
        })
    return rows


def module_label(module):
    """Display name for a module, taken from its read capability's label."""
    for suffix in ('view', 'manage', 'create', 'approve', 'run'):
        cap = BY_CODE.get(f'{module}.{suffix}')
        if cap:
            return cap.label
    return module.replace('_', ' ').title()


# ─────────────────────────────────────────────────────────────────────────────
# Presentation layer for the permissions screen.
#
# Everything below is for DISPLAY ONLY. It changes no code, no role tuple and
# no enforcement — `effective_capabilities`, `request_allows` and
# `api_write_allows` never read any of it. The screen's users are sales staff,
# accountants and HR staff, so the words they see are theirs; the codes stay
# the system's.
#
# Three deliberate choices:
#
# * **The ladder is per-code, not derived from the suffix.** `expenses.manage`
#   really does delete as well as edit, and `bookings.manage` approves rather
#   than edits, so deriving the level from `.manage` would understate both.
# * **Defaults are never hard-coded here.** They come from
#   `ROLE_DEFAULTS[role of the person being edited]`, so the screen says the
#   same thing for an accountant as for a sales agent.
# * **Codes are absent from the screen.** They remain in the audit-log
#   descriptions, which is the one other place they already surfaced.
# ─────────────────────────────────────────────────────────────────────────────

#: The single access ladder, weakest first. "Run" is only for backup/restore.
LADDER = ('None', 'View', 'Create', 'Edit', 'Approve', 'Delete', 'Run')

#: Groups in the order the screen shows them. The old single "Finance" block
#: was too long to scan, so it is split by what the reader is looking for.
#: "Administrator" is rendered apart, under its own warning.
DISPLAY_GROUP_ORDER = (
    'General',
    'CRM',
    'Projects',
    'Sales',
    'Finance: Accounts',
    'Finance: Payments and refunds',
    'Finance: Expenses and project costs',
    'Finance: Vouchers',
    'HR',
    'AI',
    'Administrator',
)

#: Shown at the top of the Administrator section.
ADMIN_SECTION_NOTE = 'Only the company owner or administrator should have these.'

#: ``code -> (plain label, group, ladder level)``.
DISPLAY = {
    # General
    'dashboard.view': ('See the home dashboard', 'General', 'View'),
    'profile.view': ('See their own profile', 'General', 'View'),
    'records.delete': ('Delete records', 'General', 'Delete'),

    # CRM
    'agents.view': ('See agents', 'CRM', 'View'),
    'customers.view': ('See customers', 'CRM', 'View'),
    'customers.manage': ('Add and edit customers', 'CRM', 'Edit'),
    'leads.view': ('See leads', 'CRM', 'View'),
    'leads.manage': ('Add, edit and convert leads', 'CRM', 'Edit'),

    # Projects
    'milestones.view': ('See milestones', 'Projects', 'View'),
    'properties.view': ('See projects and plots', 'Projects', 'View'),
    'properties.manage': ('Add, edit and delete projects and plots', 'Projects', 'Edit'),

    # Sales
    'bookings.view': ('See bookings', 'Sales', 'View'),
    'bookings.create': ('Open a new booking', 'Sales', 'Create'),
    'bookings.manage': ('Confirm, cancel, mark as delivered or transfer bookings', 'Sales', 'Approve'),
    'installments.view': ('See installment plans', 'Sales', 'View'),
    'installments.manage': ('Add and edit installment plans and their rows', 'Sales', 'Edit'),

    # Finance: Accounts
    'account_heads.view': ('See the chart of accounts', 'Finance: Accounts', 'View'),
    'account_heads.manage': ('Add and edit account heads', 'Finance: Accounts', 'Edit'),
    'ledger.view': ('See the ledger and trial balance', 'Finance: Accounts', 'View'),
    'reports.view': ('See financial reports', 'Finance: Accounts', 'View'),
    'project_finance.view': ('See project finance', 'Finance: Accounts', 'View'),
    'offices.view': ('See offices', 'Finance: Accounts', 'View'),
    'offices.manage': ('Add and edit offices', 'Finance: Accounts', 'Edit'),

    # Finance: Payments and refunds
    'payments.view': ('See payments', 'Finance: Payments and refunds', 'View'),
    'payments.create': ('Record a payment', 'Finance: Payments and refunds', 'Create'),
    'payments.reject': ('Reject, bounce or reverse a payment', 'Finance: Payments and refunds', 'Approve'),
    'payments.verify': ('Verify a payment', 'Finance: Payments and refunds', 'Approve'),
    'receipts.view': ('See receipts and invoices', 'Finance: Payments and refunds', 'View'),
    'refunds.view': ('See refunds', 'Finance: Payments and refunds', 'View'),
    'refunds.manage': ('Raise a refund request', 'Finance: Payments and refunds', 'Create'),
    'refunds.approve': ('Approve a refund', 'Finance: Payments and refunds', 'Approve'),
    'refunds.process': ('Process (pay out) a refund', 'Finance: Payments and refunds', 'Approve'),

    # Finance: Expenses and project costs
    'office_expenses.view': ('See company expenses', 'Finance: Expenses and project costs', 'View'),
    'office_expenses.manage': ('Add and edit company expenses', 'Finance: Expenses and project costs', 'Edit'),
    'office_expenses.approve': ('Approve and pay company expenses', 'Finance: Expenses and project costs', 'Approve'),
    'expense_categories.view': ('See expense categories', 'Finance: Expenses and project costs', 'View'),
    'expense_categories.manage': ('Add, edit and delete expense categories', 'Finance: Expenses and project costs', 'Delete'),
    'expenses.view': ('See expenses', 'Finance: Expenses and project costs', 'View'),
    'expenses.manage': ('Add, edit and delete expenses', 'Finance: Expenses and project costs', 'Delete'),
    'expenses.approve': ('Approve, reject or pay expenses', 'Finance: Expenses and project costs', 'Approve'),
    'project_costs.view': ('See project costs', 'Finance: Expenses and project costs', 'View'),
    'project_costs.manage': ('Add and edit project costs', 'Finance: Expenses and project costs', 'Edit'),
    'project_costs.approve': ('Approve and pay project costs', 'Finance: Expenses and project costs', 'Approve'),

    # Finance: Vouchers
    'vouchers.view': ('See vouchers', 'Finance: Vouchers', 'View'),
    'vouchers.manage': ('Create vouchers', 'Finance: Vouchers', 'Create'),
    'vouchers.post': ('Post or unlock vouchers', 'Finance: Vouchers', 'Approve'),
    'vouchers.delete': ('Delete vouchers', 'Finance: Vouchers', 'Delete'),

    # HR
    'employees.view': ('See employees', 'HR', 'View'),
    'hr.view': ('See HR overview and payroll', 'HR', 'View'),
    'hr.manage': ('Add and edit HR records', 'HR', 'Edit'),
    'hr.payroll_pay': ('Pay a payroll run', 'HR', 'Approve'),

    # AI
    'ai.view': ('Use the AI assistant', 'AI', 'View'),
    'ai.insights': ('See AI-generated insights', 'AI', 'View'),
    'ai.hr': ('Use AI tools that read HR data', 'AI', 'View'),

    # Administrator
    'audit.view': ('See the audit log', 'Administrator', 'View'),
    'settings.manage': ('Change company settings', 'Administrator', 'Edit'),
    'backup.run': ('Run a backup or restore', 'Administrator', 'Run'),
    'notifications.view': ('See their own notifications', 'Administrator', 'View'),
    'notifications.view_all': ("See everyone's notifications", 'Administrator', 'View'),
    'users.view': ('See the user list', 'Administrator', 'View'),
    'users.manage': ('Add, edit and deactivate users', 'Administrator', 'Edit'),
}

#: ``code -> (the View capability it depends on, the area's plain name)``.
#: A higher level implies the lower ones for the same area, so ticking any of
#: these ticks its View partner too.
#:
#: `records.delete` is deliberately absent: it spans customers, bookings, plots
#: and projects, so there is no single area to pair it with.
VIEW_DEPENDENCY = {
    'customers.manage': ('customers.view', 'customers'),
    'leads.manage': ('leads.view', 'leads'),
    'properties.manage': ('properties.view', 'projects and plots'),
    'bookings.create': ('bookings.view', 'bookings'),
    'bookings.manage': ('bookings.view', 'bookings'),
    'installments.manage': ('installments.view', 'installment plans'),
    'account_heads.manage': ('account_heads.view', 'the chart of accounts'),
    'offices.manage': ('offices.view', 'offices'),
    'payments.create': ('payments.view', 'payments'),
    'payments.reject': ('payments.view', 'payments'),
    'payments.verify': ('payments.view', 'payments'),
    'refunds.manage': ('refunds.view', 'refunds'),
    'refunds.approve': ('refunds.view', 'refunds'),
    'refunds.process': ('refunds.view', 'refunds'),
    'office_expenses.manage': ('office_expenses.view', 'company expenses'),
    'office_expenses.approve': ('office_expenses.view', 'company expenses'),
    'expense_categories.manage': ('expense_categories.view', 'expense categories'),
    'expenses.manage': ('expenses.view', 'expenses'),
    'expenses.approve': ('expenses.view', 'expenses'),
    'project_costs.manage': ('project_costs.view', 'project costs'),
    'project_costs.approve': ('project_costs.view', 'project costs'),
    'vouchers.manage': ('vouchers.view', 'vouchers'),
    'vouchers.post': ('vouchers.view', 'vouchers'),
    'vouchers.delete': ('vouchers.view', 'vouchers'),
    'hr.manage': ('hr.view', 'HR records'),
    'hr.payroll_pay': ('hr.view', 'HR records'),
    'users.manage': ('users.view', 'the user list'),
    'notifications.view_all': ('notifications.view', 'notifications'),
}

#: Areas where ONE person holding both the maker and the checker switch is a
#: real separation-of-duties problem, because nothing in the code prevents it.
#: ``(area label, maker codes, checker codes)``.
#:
#: Payments are deliberately NOT here. `payment_verify_view` already refuses
#: when ``payment.created_by_id == request.user.id``, so for payments the same
#: person genuinely cannot do both to the same record — see
#: ``PAYMENT_MAKER_CHECKER_NOTE``.
MAKER_CHECKER_AREAS = (
    ('expenses', ('expenses.manage',), ('expenses.approve',)),
    ('company expenses', ('office_expenses.manage',), ('office_expenses.approve',)),
    ('project costs', ('project_costs.manage',), ('project_costs.approve',)),
    ('refunds', ('refunds.manage',), ('refunds.approve', 'refunds.process')),
    ('vouchers', ('vouchers.manage',), ('vouchers.post',)),
)

#: Shown when someone holds both payment switches: reassurance, not a warning.
PAYMENT_MAKER_CHECKER_NOTE = (
    'The system already stops someone verifying a payment they recorded '
    'themselves, so these two together are safe.'
)

#: Per-switch cautions, keyed by code, rendered beside the switch as
#: ``(kind, message)``.
CAUTIONS = {
    'records.delete': ('delete', 'Deleted items cannot be recovered.'),
    'expenses.manage': ('delete', 'Deleted items cannot be recovered.'),
    'expense_categories.manage': ('delete', 'Deleted items cannot be recovered.'),
    'vouchers.delete': ('delete', 'Deleted items cannot be recovered.'),
    'refunds.process': ('money', 'This allows moving company money. Only give this to people who handle payments.'),
    'hr.payroll_pay': ('money', 'This allows moving company money. Only give this to people who handle payments.'),
    'expenses.approve': ('money', 'This allows moving company money. Only give this to people who handle payments.'),
    'project_costs.approve': ('money', 'This allows moving company money. Only give this to people who handle payments.'),
    'office_expenses.approve': ('money', 'This allows moving company money. Only give this to people who handle payments.'),
    'payments.reject': ('reverse', 'This can undo recorded payments and change balances.'),
    'ai.hr': ('hr', 'This lets the AI read employee and salary information. Only turn this on for HR staff.'),
}

#: True only because it was checked: the delete views call
#: ``AuditLog.objects.create`` (or ``_log(..., 'delete', ...)``) right after
#: ``.delete()`` for customers, bookings, plots, projects, expenses, leads,
#: agents, milestones, offices, categories, project costs, vouchers and account
#: heads. If that ever stops being true, flip this and the delete caution drops
#: its second line rather than telling users something false.
DELETIONS_ARE_AUDIT_LOGGED = True


def display_for(code):
    """``(label, group, level)`` for the screen, or a safe fallback.

    A capability added to the registry without a display entry still renders —
    falling back to its registry label under General at View — rather than
    vanishing from the screen, which would silently hide a permission.
    ``core.tests_permission_display`` fails the build in that case, so this is
    a safety net, not a licence to skip the table.
    """
    if code in DISPLAY:
        return DISPLAY[code]
    spec = BY_CODE.get(code)
    return ((spec.label if spec else code), 'General', 'View')
