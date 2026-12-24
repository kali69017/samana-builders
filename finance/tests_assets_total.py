"""Consolidated Assets / Projects / Expenses (client meeting notes, 2026-12).

> "Show consolidated totals for Assets, Projects, and Expenses, including the
> overall assets amount."

"Assets" was undefined in the codebase — there is no fixed-asset register, and
no asset aggregation existed anywhere, only classification plumbing. Resolved
with the owner as **balance-sheet asset accounts** (chart code `1`), computed
from posted voucher lines. A fixed-asset register (acquisition, depreciation
schedule, disposal) is a module rather than a total and remains a separate
decision.

**The point these tests exist to protect:** assets are a *balance*, not a
*flow*. Every other figure in `FinancialMetrics` describes what happened
between two dates; summing asset movements within a period gives the **change**
in assets, which is not what "total assets" means. `assets_as_at` therefore
ignores the start date and accumulates from the beginning of the ledger.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.models import UserProfile
from finance.models import AccountHead, Voucher, VoucherLine
from finance.reporting import assets_as_at, get_financial_metrics


class AssetsTestCase(TestCase):
    def setUp(self):
        self.cash = AccountHead.objects.filter(account_kind='cash').first()
        self.revenue = AccountHead.objects.filter(
            code__startswith='4.').exclude(parent__isnull=True).first()

    def post(self, day, debit_head, credit_head, amount):
        voucher = Voucher.objects.create(
            voucher_type='JV', date=day, narration='asset probe')
        VoucherLine.objects.create(
            voucher=voucher, account_head=debit_head,
            debit=Decimal(amount), credit=Decimal('0'))
        VoucherLine.objects.create(
            voucher=voucher, account_head=credit_head,
            debit=Decimal('0'), credit=Decimal(amount))
        voucher.status = 'posted'
        voucher.save()
        return voucher


class AssetsAsAtTests(AssetsTestCase):
    def test_an_empty_ledger_reports_zero(self):
        total, groups = assets_as_at(date(2026, 1, 1))
        self.assertEqual(total, Decimal('0.00'))
        self.assertEqual(groups, {})

    def test_a_debit_to_cash_increases_assets(self):
        self.post(date(2026, 2, 1), self.cash, self.revenue, '50000')
        total, _ = assets_as_at(date(2026, 2, 28))
        self.assertEqual(total, Decimal('50000'))

    def test_a_credit_to_cash_decreases_assets(self):
        self.post(date(2026, 2, 1), self.cash, self.revenue, '50000')
        self.post(date(2026, 2, 2), self.revenue, self.cash, '20000')
        total, _ = assets_as_at(date(2026, 2, 28))
        self.assertEqual(total, Decimal('30000'))

    def test_a_net_credit_balance_is_reported_negative_not_clamped(self):
        """An overdrawn bank account is real; hiding it would be a lie."""
        self.post(date(2026, 2, 1), self.revenue, self.cash, '7000')
        total, _ = assets_as_at(date(2026, 2, 28))
        self.assertEqual(total, Decimal('-7000'))

    def test_it_is_a_balance_not_a_period_flow(self):
        """The property worth protecting.

        A period-based sum would report only January's movement when asked for
        February. The balance must carry January forward.
        """
        self.post(date(2026, 1, 15), self.cash, self.revenue, '80000')
        self.post(date(2026, 2, 10), self.cash, self.revenue, '20000')
        self.assertEqual(assets_as_at(date(2026, 1, 31))[0], Decimal('80000'))
        self.assertEqual(assets_as_at(date(2026, 2, 28))[0], Decimal('100000'))

    def test_entries_after_the_date_are_excluded(self):
        self.post(date(2026, 3, 5), self.cash, self.revenue, '90000')
        self.assertEqual(assets_as_at(date(2026, 2, 28))[0], Decimal('0.00'))

    def test_draft_vouchers_are_excluded(self):
        voucher = Voucher.objects.create(
            voucher_type='JV', date=date(2026, 2, 1), narration='draft')
        VoucherLine.objects.create(
            voucher=voucher, account_head=self.cash,
            debit=Decimal('5000'), credit=Decimal('0'))
        VoucherLine.objects.create(
            voucher=voucher, account_head=self.revenue,
            debit=Decimal('0'), credit=Decimal('5000'))
        self.assertEqual(assets_as_at(date(2026, 2, 28))[0], Decimal('0.00'))

    def test_non_asset_accounts_are_excluded(self):
        """Only chart code 1."""
        self.post(date(2026, 2, 1), self.cash, self.revenue, '10000')
        _total, groups = assets_as_at(date(2026, 2, 28))
        for key in groups:
            with self.subTest(key=key):
                self.assertTrue(key.startswith('1'))

    def test_groups_are_keyed_at_the_second_chart_level(self):
        """So the panel is a handful of lines, not every leaf account."""
        self.post(date(2026, 2, 1), self.cash, self.revenue, '10000')
        _total, groups = assets_as_at(date(2026, 2, 28))
        self.assertIn('1.1', groups)
        self.assertEqual(groups['1.1']['total'], Decimal('10000'))

    def test_the_groups_sum_to_the_total(self):
        self.post(date(2026, 2, 1), self.cash, self.revenue, '33000')
        total, groups = assets_as_at(date(2026, 2, 28))
        self.assertEqual(
            sum((row['total'] for row in groups.values()), Decimal('0.00')), total)


class MetricsIntegrationTests(AssetsTestCase):
    def test_metrics_carries_assets_and_groups(self):
        self.post(date(2026, 2, 1), self.cash, self.revenue, '12000')
        metrics = get_financial_metrics(date(2026, 2, 1), date(2026, 2, 28))
        self.assertEqual(metrics.assets, Decimal('12000'))
        self.assertIn('1.1', metrics.asset_groups)

    def test_assets_ignore_the_start_date_while_expenses_respect_it(self):
        """The two figures are different kinds of number, in one dataclass."""
        self.post(date(2026, 1, 10), self.cash, self.revenue, '40000')
        february = get_financial_metrics(date(2026, 2, 1), date(2026, 2, 28))
        self.assertEqual(
            february.assets, Decimal('40000'),
            'the January balance must carry into February')
        self.assertEqual(
            february.collected, Decimal('0.00'),
            'but a flow figure must not')


class ConsolidatedPanelTests(AssetsTestCase):
    def setUp(self):
        super().setUp()
        user = User.objects.create_user('assets', 'a@example.com', 'pass12345')
        UserProfile.objects.create(user=user, role='accounts')
        self.client.force_login(user)

    def test_the_report_page_shows_the_consolidated_panel(self):
        self.post(date(2026, 2, 1), self.cash, self.revenue, '25000')
        response = self.client.get(reverse('financial_reports'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['total_assets'], Decimal('25000'))
        text = response.content.decode('utf-8', 'replace')
        self.assertIn('Consolidated Position', text)
        self.assertIn('Total Assets', text)

    def test_the_panel_lists_each_asset_head(self):
        self.post(date(2026, 2, 1), self.cash, self.revenue, '25000')
        response = self.client.get(reverse('financial_reports'))
        groups = response.context['asset_groups']
        self.assertTrue(groups)
        self.assertEqual(groups[0]['code'], '1.1')

    def test_an_empty_ledger_says_so_rather_than_showing_a_bare_zero(self):
        response = self.client.get(reverse('financial_reports'))
        text = response.content.decode('utf-8', 'replace')
        self.assertIn('No posted entries against an asset account', text)

    def test_the_panel_reports_the_project_count(self):
        response = self.client.get(reverse('financial_reports'))
        self.assertIn('project_count', response.context)
