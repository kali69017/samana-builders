"""Read access no longer carries write access (client meeting notes, 2026-12).

The ask was "module-wise permissions with Add / Modify / Delete / Report /
Read-Only". A full five-level grid over all 31 modules would have been **54%
empty** — 84 of 155 cells have no route behind them, because 23 modules have no
delete route and 27 have no report. A checkbox that gates nothing is worse than
no checkbox: it tells an administrator they have restricted something they have
not.

The real defect was narrower and much worse. Eleven capabilities named `.view`
were also gating writes, and the standout was `expenses.view`, which carried
`expense_approve`, `expense_reject` and `expense_mark_paid` — so granting
somebody "view expenses" granted them **authorisation of company spending**.

So the fix finishes the taxonomy the codebase already used
(`.view` / `.manage` / `.approve`) rather than inventing a five-level one, and
each new capability declares the role tuple its views already carried. The
consequence, pinned below, is that **no user's default access changes** — what
changes is that the write half can now be revoked independently of the read
half, which was previously impossible.
"""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.capabilities import (
    BY_CODE, CAPABILITY_BY_URL_NAME, ROLE_DEFAULTS, effective_capabilities,
)
from core.models import UserPermission, UserProfile


class SplitIsCleanTests(TestCase):
    """Structural properties of the new taxonomy."""

    WRITE_VERBS = ('create', 'edit', 'delete', 'approve', 'reject',
                   'mark_paid', 'pay', 'convert', 'regenerate', 'add')

    def test_no_view_capability_gates_a_write_route(self):
        """The defect itself: `.view` must mean read."""
        offenders = []
        for url, code in CAPABILITY_BY_URL_NAME.items():
            if not code.endswith('.view'):
                continue
            # `payment_detail` / `payments` contain no verb; `hr_payroll_report`
            # and the ledger exports are reads whose names contain 'pay'/'report'.
            if url in ('payments', 'payment_detail', 'hr_payroll_report',
                       'hr_payroll_runs', 'hr_payroll_run_detail'):
                continue
            if any(f'_{v}' in url or url.endswith(v) for v in self.WRITE_VERBS):
                offenders.append(f'{url} -> {code}')
        self.assertEqual(
            offenders, [],
            'these write routes are still gated by a read capability:\n'
            + '\n'.join(offenders))

    def test_expense_approval_is_not_reachable_through_expenses_view(self):
        """The specific case worth naming."""
        for url in ('expense_approve', 'expense_reject', 'expense_mark_paid'):
            with self.subTest(url=url):
                self.assertEqual(CAPABILITY_BY_URL_NAME[url], 'expenses.approve')

    def test_office_expense_approval_kept_its_own_capability(self):
        """`expenses.approve` used to guard the *office* routes — a misnomer."""
        for url in ('finance_office_expense_approve', 'finance_office_expense_pay'):
            with self.subTest(url=url):
                self.assertEqual(
                    CAPABILITY_BY_URL_NAME[url], 'office_expenses.approve')

    #: `settings.manage` is deliberately exempt: Company Settings is a single
    #: page you open *in order to* edit it, so a read-only tier would be a page
    #: with nothing on it. Every other write capability sits beneath a read one,
    #: which is what lets the UI present a module as "read / write" rows.
    NO_READ_SIBLING = {'settings.manage'}

    def test_every_write_capability_has_a_matching_read_sibling(self):
        """A `.manage` without a `.view` cannot be presented coherently."""
        orphans = []
        for code in BY_CODE:
            if not code.endswith(('.manage', '.approve')):
                continue
            if code in self.NO_READ_SIBLING:
                continue
            module = code.split('.')[0]
            if f'{module}.view' not in BY_CODE:
                orphans.append(f'{code} has no {module}.view to sit beneath')
        self.assertEqual(orphans, [], '\n'.join([''] + orphans))


class DefaultsAreUnchangedTests(TestCase):
    """The safety property: splitting moved nobody's access.

    Each new capability was declared with the role tuple already on its views,
    so `ROLE_DEFAULTS` is unchanged in effect. These assert that directly for
    the roles that would notice.
    """

    def test_accounts_still_manages_expenses_by_default(self):
        caps = ROLE_DEFAULTS['accounts']
        for code in ('expenses.view', 'expenses.manage', 'expenses.approve',
                     'installments.manage', 'offices.manage', 'refunds.manage'):
            with self.subTest(code=code):
                self.assertIn(code, caps)

    def test_sales_still_manages_leads_by_default(self):
        caps = ROLE_DEFAULTS['sales']
        self.assertIn('leads.view', caps)
        self.assertIn('leads.manage', caps)

    def test_sales_still_cannot_touch_expenses(self):
        caps = ROLE_DEFAULTS['sales']
        for code in ('expenses.view', 'expenses.manage', 'expenses.approve'):
            with self.subTest(code=code):
                self.assertNotIn(code, caps)

    def test_management_still_approves_company_expenses(self):
        self.assertIn('office_expenses.approve', ROLE_DEFAULTS['management'])

    def test_hr_still_pays_payroll_runs(self):
        self.assertIn('hr.payroll_pay', ROLE_DEFAULTS['hr'])


class RevocationNowWorksTests(TestCase):
    """What the split buys: read and write can be separated per user."""

    def setUp(self):
        self.user = User.objects.create_user('rbac', 'r@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='accounts')
        self.client.force_login(self.user)

    def revoke(self, code):
        UserPermission.objects.create(
            user=self.user, capability=code, effect=UserPermission.REVOKE)
        self.user.refresh_from_db()
        if hasattr(self.user, '_effective_capabilities'):
            del self.user._effective_capabilities

    def test_revoking_approval_leaves_the_expense_list_readable(self):
        """Impossible before: both lived on `expenses.view`."""
        self.revoke('expenses.approve')
        caps = effective_capabilities(self.user)
        self.assertNotIn('expenses.approve', caps)
        self.assertIn('expenses.view', caps)
        self.assertIn('expenses.manage', caps)
        self.assertEqual(self.client.get(reverse('expenses')).status_code, 200)

    def test_revoking_approval_actually_blocks_the_route(self):
        """Registry change is worthless unless the gate honours it."""
        self.revoke('expenses.approve')
        from expenses.models import Expense
        from finance.accounting import cash_bank_head
        from finance.models import AccountHead
        from properties.models import Project
        from decimal import Decimal
        project = Project.objects.create(
            name='RBAC Proj', location='Lahore', status='booking_open')
        expense = Expense.objects.create(
            project=project,
            expense_account=AccountHead.objects.filter(
                code__startswith='5.').exclude(parent__isnull=True).first(),
            paid_from=cash_bank_head('cash'), payment_method='cash',
            description='probe', amount=Decimal('100'),
            expense_date='2026-02-01', created_by=self.user)
        response = self.client.post(
            reverse('expense_approve', args=[expense.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/dashboard/', response['Location'])
        expense.refresh_from_db()
        self.assertEqual(expense.status, 'pending')

    def test_revoking_manage_leaves_reading_intact(self):
        self.revoke('expenses.manage')
        caps = effective_capabilities(self.user)
        self.assertNotIn('expenses.manage', caps)
        self.assertIn('expenses.view', caps)
        self.assertEqual(self.client.get(reverse('expenses')).status_code, 200)

    def test_revoking_read_still_closes_the_module(self):
        self.revoke('expenses.view')
        response = self.client.get(reverse('expenses'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/dashboard/', response['Location'])


class GrantingWorksTests(TestCase):
    """A super-admin can extend a user beyond their role."""

    def setUp(self):
        self.user = User.objects.create_user('grantee', 'g@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='sales')
        self.client.force_login(self.user)

    def grant(self, code):
        UserPermission.objects.create(
            user=self.user, capability=code, effect=UserPermission.GRANT)
        self.user.refresh_from_db()
        if hasattr(self.user, '_effective_capabilities'):
            del self.user._effective_capabilities

    def test_sales_denied_the_expense_list_by_default(self):
        self.assertEqual(self.client.get(reverse('expenses')).status_code, 302)

    def test_granting_read_opens_the_list_without_granting_write(self):
        """The grant is now genuinely read-only, which it could not be before."""
        self.grant('expenses.view')
        self.assertEqual(self.client.get(reverse('expenses')).status_code, 200)
        caps = effective_capabilities(self.user)
        self.assertIn('expenses.view', caps)
        self.assertNotIn('expenses.manage', caps)
        self.assertNotIn('expenses.approve', caps)

    def test_read_only_grant_cannot_create(self):
        self.grant('expenses.view')
        response = self.client.get(reverse('expense_create'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/dashboard/', response['Location'])

    def test_adding_manage_then_allows_creating(self):
        self.grant('expenses.view')
        self.grant('expenses.manage')
        self.assertEqual(self.client.get(reverse('expense_create')).status_code, 200)


class CustomerCreateGateTests(TestCase):
    """`customer_create_view` was `@login_required` only — the F15 hole again."""

    def setUp(self):
        self.url = reverse('customer_create')

    def as_role(self, username, role):
        user = User.objects.create_user(username, f'{username}@e.com', 'pass12345')
        if role:
            UserProfile.objects.create(user=user, role=role)
        self.client.force_login(user)
        return user

    def test_a_portal_customer_cannot_open_the_create_form(self):
        """No UserProfile at all — the exact F15 shape."""
        self.as_role('portal_user', None)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('/dashboard/', response['Location'])

    def test_sales_cannot_create_a_customer_directly(self):
        """Sales keeps the lead-conversion funnel instead."""
        self.as_role('sales_user', 'sales')
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)

    def test_management_can(self):
        self.as_role('mgmt_user', 'management')
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_it_matches_the_gate_on_the_customer_list(self):
        """The anomaly was create being wider than read."""
        self.as_role('mgmt_user2', 'management')
        self.assertEqual(self.client.get(reverse('customers')).status_code, 200)
        self.assertEqual(self.client.get(self.url).status_code, 200)
