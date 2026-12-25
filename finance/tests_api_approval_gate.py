"""Approving or paying over the API needs the checker role (FIN-SEC-07).

Found by the Playwright sweep and reproduced by hand.

Expense approval is maker-checker: `accounts` records the expense, management
approves and pays it. The web routes enforce that — `office_expense_approve_view`,
`office_expense_pay_view`, `project_cost_approve_view` and
`project_cost_pay_view` are all `@management_or_above`, so an `accounts` user
gets a 302 to the dashboard.

The DRF actions enforced nothing beyond `IsFinanceOrAbove`, which *includes*
`accounts`. So the same person who recorded an expense could approve and pay it
without anyone checking:

    as qa_accounts:
      POST /finance/office-expenses/<id>/approve/   -> 302   (web: denied)
      POST /api/office-expenses/<id>/approve/       -> 200
      POST /api/office-expenses/<id>/pay/           -> 200
      status -> paid, voucher BP-00184 posted for Rs 100,000

That is money leaving the bank with no second signature, through a surface that
exists only because someone wrote the gate once and not twice. It is the same
defect as FIN-EC-05, which was closed on the form side and left open here.

These tests pin BOTH halves — that `accounts` is refused the checker actions,
and that it keeps the maker ones. A fix that locked `accounts` out of recording
expenses would pass a naive version of this file and break the business.
"""
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase

from core.models import UserProfile
from finance.models import (AccountHead, ExpenseCategory, Office, OfficeExpense,
                            ProjectCost, Voucher)
from properties.models import Project


def head(code_prefix, fallback_kind=None):
    qs = AccountHead.objects.filter(code__startswith=code_prefix, is_leaf=True)
    return qs.first() or AccountHead.objects.filter(account_kind=fallback_kind).first()


class ApprovalGateTestCase(TestCase):
    def setUp(self):
        self.office = Office.objects.create(name='Gate HQ', office_type='head_office')
        self.category = ExpenseCategory.objects.create(name='Gate Utilities')
        self.project = Project.objects.create(
            name='Gate Project', location='Gate City', total_plots=5,
            status='booking_open')
        self.expense_head = head('5.', 'expense')
        self.cash = AccountHead.objects.filter(account_kind='cash').first()

    def user(self, username, role):
        user = User.objects.create_user(username, f'{username}@e.com', 'pass12345')
        UserProfile.objects.create(user=user, role=role)
        return user

    def office_expense(self, status='pending'):
        return OfficeExpense.objects.create(
            office=self.office, category=self.category,
            description='Gate probe', amount=Decimal('100000.00'),
            expense_date='2026-02-01', status=status,
            expense_account=self.expense_head, paid_from=self.cash)

    def project_cost(self, status='pending'):
        return ProjectCost.objects.create(
            project=self.project, description='Gate probe',
            amount=Decimal('50000.00'), cost_date='2026-02-01', status=status,
            expense_account=self.expense_head, paid_from=self.cash)


class AccountsIsRefusedTheCheckerActionsTests(ApprovalGateTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.user('gate_accounts', 'accounts'))

    def test_office_expense_approve_is_refused(self):
        expense = self.office_expense()
        response = self.client.post(f'/api/office-expenses/{expense.pk}/approve/')
        self.assertEqual(response.status_code, 403)
        expense.refresh_from_db()
        self.assertEqual(expense.status, 'pending')

    def test_office_expense_pay_is_refused(self):
        expense = self.office_expense(status='approved')
        response = self.client.post(f'/api/office-expenses/{expense.pk}/pay/')
        self.assertEqual(response.status_code, 403)
        expense.refresh_from_db()
        self.assertEqual(expense.status, 'approved')

    def test_no_voucher_is_posted(self):
        """The consequence that made this a money bug, not a permissions nit."""
        expense = self.office_expense(status='approved')
        self.client.post(f'/api/office-expenses/{expense.pk}/pay/')
        self.assertFalse(
            Voucher.objects.filter(reference_type='OfficeExpense',
                                   reference_id=expense.pk).exists(),
            'an accounts user posted money to the ledger with no approver')

    def test_project_cost_approve_is_refused(self):
        cost = self.project_cost()
        self.assertEqual(
            self.client.post(f'/api/project-costs/{cost.pk}/approve/').status_code, 403)

    def test_project_cost_pay_is_refused(self):
        cost = self.project_cost(status='approved')
        self.assertEqual(
            self.client.post(f'/api/project-costs/{cost.pk}/pay/').status_code, 403)


class AccountsKeepsTheMakerActionsTests(ApprovalGateTestCase):
    """The other half. Locking `accounts` out of recording would break the job."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.user('gate_accounts2', 'accounts'))

    def test_it_can_still_read_the_list(self):
        self.assertEqual(self.client.get('/api/office-expenses/').status_code, 200)

    def test_it_can_still_read_a_detail(self):
        expense = self.office_expense()
        self.assertEqual(
            self.client.get(f'/api/office-expenses/{expense.pk}/').status_code, 200)

    def test_it_can_still_record_an_expense(self):
        """A 400 proves the gate was passed and only the body was rejected."""
        response = self.client.post('/api/office-expenses/', {},
                                    content_type='application/json')
        self.assertEqual(response.status_code, 400)

    def test_it_can_still_read_project_costs(self):
        self.assertEqual(self.client.get('/api/project-costs/').status_code, 200)


class ApproversStillWorkTests(ApprovalGateTestCase):
    def test_management_can_approve_and_pay(self):
        self.client.force_login(self.user('gate_mgmt', 'management'))
        expense = self.office_expense()
        self.assertEqual(
            self.client.post(f'/api/office-expenses/{expense.pk}/approve/').status_code, 200)
        self.assertEqual(
            self.client.post(f'/api/office-expenses/{expense.pk}/pay/').status_code, 200)
        expense.refresh_from_db()
        self.assertEqual(expense.status, 'paid')

    def test_admin_can_approve(self):
        self.client.force_login(self.user('gate_admin', 'admin'))
        expense = self.office_expense()
        self.assertEqual(
            self.client.post(f'/api/office-expenses/{expense.pk}/approve/').status_code, 200)

    def test_management_can_approve_a_project_cost(self):
        self.client.force_login(self.user('gate_mgmt2', 'management'))
        cost = self.project_cost()
        self.assertEqual(
            self.client.post(f'/api/project-costs/{cost.pk}/approve/').status_code, 200)

    def test_sales_is_refused_everything(self):
        self.client.force_login(self.user('gate_sales', 'sales'))
        expense = self.office_expense()
        self.assertEqual(
            self.client.post(f'/api/office-expenses/{expense.pk}/approve/').status_code, 403)
        self.assertEqual(self.client.get('/api/office-expenses/').status_code, 403)


class WebAndApiAgreeTests(ApprovalGateTestCase):
    """The two surfaces drew different lines; pin that they now match."""

    def test_accounts_is_refused_on_both_surfaces(self):
        self.client.force_login(self.user('gate_parity', 'accounts'))
        expense = self.office_expense()

        web = self.client.post(f'/finance/office-expenses/{expense.pk}/approve/')
        self.assertEqual(web.status_code, 302)
        self.assertIn('/dashboard/', web['Location'])

        api = self.client.post(f'/api/office-expenses/{expense.pk}/approve/')
        self.assertEqual(api.status_code, 403)

        expense.refresh_from_db()
        self.assertEqual(expense.status, 'pending')

    def test_management_is_allowed_on_both_surfaces(self):
        self.client.force_login(self.user('gate_parity2', 'management'))
        first, second = self.office_expense(), self.office_expense()
        self.assertEqual(
            self.client.post(f'/finance/office-expenses/{first.pk}/approve/').status_code, 302)
        first.refresh_from_db()
        self.assertEqual(first.status, 'approved', 'web approve should have worked')
        self.assertEqual(
            self.client.post(f'/api/office-expenses/{second.pk}/approve/').status_code, 200)
