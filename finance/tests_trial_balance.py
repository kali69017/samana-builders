"""Tests for the Trial Balance report.

The report's defining property is that the two column totals tie. That holds
because ``Σ debit == Σ credit`` over all posted lines is an invariant of the
ledger (``Voucher.post`` refuses an unbalanced voucher), and because the net
for each account is split into columns by its own sign rather than by the
account's nature.
"""
import re
from datetime import date
from decimal import Decimal
from io import BytesIO

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.models import UserProfile

from .models import AccountHead, Voucher, VoucherLine
from .reports import build_trial_balance

ZERO = Decimal('0.00')


class TrialBalanceBase(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser('tb', 'tb@example.com', 'pass12345')
        # The chart of accounts is seeded by migration finance/0011.
        self.cash = AccountHead.objects.get(system_role='cash_default')
        self.bank = AccountHead.objects.get(system_role='bank_default')
        self.capital = AccountHead.objects.get(code='3.1')
        self.revenue = AccountHead.objects.get(system_role='revenue')
        self.advances = AccountHead.objects.get(system_role='customer_advances')
        self.office_exp = AccountHead.objects.get(system_role='office_expenses')

    def _voucher(self, when, lines, vtype='JV', post=True):
        voucher = Voucher.objects.create(voucher_type=vtype, date=when, created_by=self.user)
        for head, debit, credit in lines:
            VoucherLine.objects.create(
                voucher=voucher, account_head=head,
                debit=Decimal(debit), credit=Decimal(credit))
        if post:
            voucher.post(self.user)
        return voucher

    def _row(self, report, head):
        for row in report['rows']:
            if row['account'].pk == head.pk:
                return row
        return None


class TrialBalanceComputationTest(TrialBalanceBase):
    def test_debit_and_credit_columns_from_a_single_voucher(self):
        self._voucher(date(2026, 1, 1), [(self.cash, '35400', '0'),
                                         (self.capital, '0', '35400')])
        report = build_trial_balance(as_of=date(2026, 1, 31))
        self.assertEqual(self._row(report, self.cash)['debit'], Decimal('35400'))
        self.assertEqual(self._row(report, self.cash)['credit'], ZERO)
        self.assertEqual(self._row(report, self.capital)['credit'], Decimal('35400'))
        self.assertEqual(self._row(report, self.capital)['debit'], ZERO)

    def test_totals_tie(self):
        self._voucher(date(2026, 1, 1), [(self.cash, '35400', '0'),
                                         (self.capital, '0', '35400')])
        self._voucher(date(2026, 1, 5), [(self.office_exp, '3700', '0'),
                                         (self.cash, '0', '3700')])
        self._voucher(date(2026, 1, 9), [(self.bank, '10800', '0'),
                                         (self.revenue, '0', '10800')])
        report = build_trial_balance(as_of=date(2026, 1, 31))
        self.assertEqual(report['total_debit'], report['total_credit'])
        self.assertEqual(report['difference'], ZERO)
        self.assertTrue(report['is_balanced'])

    def test_totals_equal_the_sum_of_the_columns(self):
        self._voucher(date(2026, 1, 1), [(self.cash, '100', '0'), (self.capital, '0', '100')])
        self._voucher(date(2026, 1, 2), [(self.office_exp, '40', '0'), (self.cash, '0', '40')])
        report = build_trial_balance(as_of=date(2026, 1, 31))
        self.assertEqual(report['total_debit'], sum(r['debit'] for r in report['rows']))
        self.assertEqual(report['total_credit'], sum(r['credit'] for r in report['rows']))

    def test_net_is_used_not_gross(self):
        """Cash in 100 then out 40 shows a single 60 debit, not 100 and 40."""
        self._voucher(date(2026, 1, 1), [(self.cash, '100', '0'), (self.capital, '0', '100')])
        self._voucher(date(2026, 1, 2), [(self.office_exp, '40', '0'), (self.cash, '0', '40')])
        row = self._row(build_trial_balance(as_of=date(2026, 1, 31)), self.cash)
        self.assertEqual(row['debit'], Decimal('60'))
        self.assertEqual(row['credit'], ZERO)

    def test_draft_vouchers_are_excluded(self):
        self._voucher(date(2026, 1, 1), [(self.cash, '100', '0'), (self.capital, '0', '100')])
        self._voucher(date(2026, 1, 2), [(self.cash, '999', '0'), (self.capital, '0', '999')],
                      post=False)
        row = self._row(build_trial_balance(as_of=date(2026, 1, 31)), self.cash)
        self.assertEqual(row['debit'], Decimal('100'))

    def test_as_of_date_excludes_later_vouchers(self):
        self._voucher(date(2026, 1, 1), [(self.cash, '100', '0'), (self.capital, '0', '100')])
        self._voucher(date(2026, 3, 1), [(self.cash, '500', '0'), (self.capital, '0', '500')])
        row = self._row(build_trial_balance(as_of=date(2026, 1, 31)), self.cash)
        self.assertEqual(row['debit'], Decimal('100'))

    def test_as_of_date_is_inclusive(self):
        self._voucher(date(2026, 1, 31), [(self.cash, '100', '0'), (self.capital, '0', '100')])
        row = self._row(build_trial_balance(as_of=date(2026, 1, 31)), self.cash)
        self.assertEqual(row['debit'], Decimal('100'))

    def test_as_of_date_still_ties_mid_period(self):
        self._voucher(date(2026, 1, 1), [(self.cash, '100', '0'), (self.capital, '0', '100')])
        self._voucher(date(2026, 3, 1), [(self.bank, '500', '0'), (self.revenue, '0', '500')])
        report = build_trial_balance(as_of=date(2026, 2, 1))
        self.assertTrue(report['is_balanced'])
        self.assertEqual(report['total_debit'], Decimal('100'))

    def test_zero_balance_accounts_hidden_by_default(self):
        self._voucher(date(2026, 1, 1), [(self.cash, '100', '0'), (self.capital, '0', '100')])
        self._voucher(date(2026, 1, 2), [(self.capital, '100', '0'), (self.cash, '0', '100')])
        report = build_trial_balance(as_of=date(2026, 1, 31))
        self.assertEqual(report['rows'], [])
        self.assertTrue(report['is_balanced'])

    def test_zero_balance_accounts_shown_on_request(self):
        self._voucher(date(2026, 1, 1), [(self.cash, '100', '0'), (self.capital, '0', '100')])
        self._voucher(date(2026, 1, 2), [(self.capital, '100', '0'), (self.cash, '0', '100')])
        report = build_trial_balance(as_of=date(2026, 1, 31), include_zero=True)
        self.assertGreater(len(report['rows']), 0)
        self.assertEqual(report['total_debit'], ZERO)
        self.assertEqual(report['total_credit'], ZERO)

    def test_only_leaf_accounts_are_listed(self):
        self._voucher(date(2026, 1, 1), [(self.cash, '100', '0'), (self.capital, '0', '100')])
        report = build_trial_balance(as_of=date(2026, 1, 31), include_zero=True)
        self.assertTrue(all(row['account'].is_leaf for row in report['rows']))
        codes = {row['code'] for row in report['rows']}
        self.assertNotIn('1', codes)  # the Assets root must never appear

    def test_rows_are_in_account_code_order(self):
        self._voucher(date(2026, 1, 1), [(self.cash, '100', '0'), (self.capital, '0', '100')])
        self._voucher(date(2026, 1, 2), [(self.office_exp, '40', '0'), (self.bank, '0', '40')])
        report = build_trial_balance(as_of=date(2026, 1, 31))
        codes = [row['code'] for row in report['rows']]
        self.assertEqual(codes, sorted(codes))

    def test_active_only_filter_restricts_rows(self):
        self._voucher(date(2026, 1, 1), [(self.cash, '100', '0'), (self.capital, '0', '100')])
        self.bank.is_active = False
        self.bank.save(update_fields=['is_active'])
        report = build_trial_balance(as_of=date(2026, 1, 31),
                                     active_only=True, include_zero=True)
        self.assertNotIn(self.bank.pk, {row['account'].pk for row in report['rows']})
        self.assertTrue(report['active_only'])

    def test_contra_position_is_flagged(self):
        """A credit-normal account carrying a debit balance is marked contra."""
        self._voucher(date(2026, 1, 1), [(self.advances, '500', '0'), (self.cash, '0', '500')])
        row = self._row(build_trial_balance(as_of=date(2026, 1, 31)), self.advances)
        self.assertEqual(row['nature'], 'credit')
        self.assertEqual(row['debit'], Decimal('500'))
        self.assertTrue(row['is_contra'])

    def test_normal_position_is_not_flagged_contra(self):
        self._voucher(date(2026, 1, 1), [(self.cash, '500', '0'), (self.advances, '0', '500')])
        self.assertFalse(self._row(build_trial_balance(as_of=date(2026, 1, 31)),
                                   self.advances)['is_contra'])

    def test_empty_ledger_is_balanced(self):
        report = build_trial_balance(as_of=date(2026, 1, 31))
        self.assertEqual(report['rows'], [])
        self.assertTrue(report['is_balanced'])
        self.assertEqual(report['account_count'], 0)

    def test_aggregation_runs_in_a_constant_number_of_queries(self):
        """Must not be O(accounts) — AccountHead.balance would be 2 per account."""
        self._voucher(date(2026, 1, 1), [(self.cash, '100', '0'), (self.capital, '0', '100')])
        self._voucher(date(2026, 1, 2), [(self.bank, '50', '0'), (self.revenue, '0', '50')])
        self._voucher(date(2026, 1, 3), [(self.office_exp, '20', '0'), (self.advances, '0', '20')])
        with self.assertNumQueries(2):  # one for the heads, one for the aggregate
            build_trial_balance(as_of=date(2026, 1, 31))


class TrialBalanceViewTest(TrialBalanceBase):
    def setUp(self):
        super().setUp()
        self.accounts_user = User.objects.create_user(
            'tb-accounts', 'a@example.com', 'pass12345')
        UserProfile.objects.create(user=self.accounts_user, role='accounts')
        self.sales_user = User.objects.create_user('tb-sales', 's@example.com', 'pass12345')
        UserProfile.objects.create(user=self.sales_user, role='sales')
        self._voucher(date(2026, 1, 1), [(self.cash, '35400', '0'),
                                         (self.capital, '0', '35400')])

    def test_page_renders_for_a_finance_role(self):
        self.client.force_login(self.accounts_user)
        response = self.client.get(reverse('finance_trial_balance'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Trial Balance')
        self.assertContains(response, self.cash.code)

    def test_page_denied_for_sales(self):
        self.client.force_login(self.sales_user)
        response = self.client.get(reverse('finance_trial_balance'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('dashboard'))
        self.assertContains(self.client.get(reverse('finance_trial_balance'), follow=True),
                            'permission')

    def test_as_of_filter_is_applied(self):
        self._voucher(date(2026, 6, 1), [(self.bank, '9999', '0'),
                                         (self.revenue, '0', '9999')])
        self.client.force_login(self.accounts_user)
        response = self.client.get(reverse('finance_trial_balance'), {'as_of': '2026-01-31'})
        self.assertNotContains(response, '9999')

    def test_invalid_as_of_date_is_reported_not_silently_ignored(self):
        self.client.force_login(self.accounts_user)
        response = self.client.get(reverse('finance_trial_balance'),
                                   {'as_of': 'not-a-date'}, follow=True)
        self.assertContains(response, 'not a valid date')

    def test_excel_export_returns_a_workbook(self):
        from openpyxl import load_workbook
        self.client.force_login(self.accounts_user)
        response = self.client.get(reverse('finance_trial_balance_export_excel'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('spreadsheetml', response['Content-Type'])
        wb = load_workbook(BytesIO(response.content))
        rows = list(wb.active.values)
        self.assertEqual(rows[2], ('Account', 'Account #', 'Debit Amount', 'Credit Amount'))
        self.assertEqual(rows[-1][0], 'Totals')
        self.assertEqual(rows[-1][2], rows[-1][3])  # totals tie in the export too

    def test_pdf_export_returns_a_pdf(self):
        self.client.force_login(self.accounts_user)
        response = self.client.get(reverse('finance_trial_balance_export_pdf'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertTrue(response.content.startswith(b'%PDF'))

    def test_exports_are_denied_for_sales(self):
        self.client.force_login(self.sales_user)
        for name in ['finance_trial_balance_export_excel', 'finance_trial_balance_export_pdf']:
            with self.subTest(view=name):
                response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.url, reverse('dashboard'))

    def _untie_the_ledger(self):
        """Create a genuine imbalance the way production could reach one.

        A locked voucher refuses new lines, so the only route is the supervisor
        ``unlock`` path: unlock leaves ``status='posted'`` (it only clears
        ``is_locked``), so a line added afterwards is counted by the report
        while no balance assertion re-runs. This is exactly the scenario
        ``finance_integrity_check`` exists to catch.
        """
        voucher = Voucher.objects.filter(status='posted').first()
        voucher.unlock(self.user, 'Deliberate imbalance for the export-guard test')
        VoucherLine.objects.create(
            voucher=voucher, account_head=self.bank, debit=Decimal('5'), credit=ZERO)
        return voucher

    def test_exports_blocked_when_out_of_balance(self):
        """A report that does not add up must not be exportable."""
        self._untie_the_ledger()
        report = build_trial_balance(as_of=date(2026, 12, 31))
        self.assertFalse(report['is_balanced'])
        self.assertEqual(report['difference'], Decimal('5'))

        self.client.force_login(self.accounts_user)
        for name in ['finance_trial_balance_export_excel', 'finance_trial_balance_export_pdf']:
            with self.subTest(view=name):
                response = self.client.get(reverse(name), {'as_of': '2026-12-31'})
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.url, reverse('finance_trial_balance'))
                followed = self.client.get(reverse(name), {'as_of': '2026-12-31'}, follow=True)
                self.assertContains(followed, 'out of balance')

    def test_page_warns_when_out_of_balance(self):
        self._untie_the_ledger()
        self.client.force_login(self.accounts_user)
        response = self.client.get(reverse('finance_trial_balance'), {'as_of': '2026-12-31'})
        self.assertContains(response, 'does not balance')
        self.assertContains(response, 'Export disabled')

    def test_row_links_to_the_account_ledger(self):
        self.client.force_login(self.accounts_user)
        response = self.client.get(reverse('finance_trial_balance'), {'as_of': '2026-01-31'})
        self.assertContains(response, f'head={self.cash.pk}')


class PostedParentAccountTest(TrialBalanceBase):
    """An account posted to, then given a child, must stay in the report.

    Found on production 2026-12-25. `5.1.3 Salaries Expenses` carried two
    posted lines worth 1,300,000 and had since acquired one child, so
    `is_leaf` was False. `build_trial_balance` listed leaves only, those debits
    vanished from the report, and the page declared itself out of balance —
    which also blocks the PDF and Excel exports the client asked for.

    The ledger itself was never wrong: `finance_integrity_check` reported
    debits == credits == 21,313,832.89 at the same moment. Only the report
    disagreed, which is what made it confusing to look at.
    """

    def _post_then_add_a_child(self):
        """Post to an ordinary leaf, then give it a child.

        Deliberately NOT a system-role account: `AccountHead.clean` now refuses
        to put a child under one of those, which is the separate fix in
        `SystemAccountMustStayPostableTest`. The trial-balance defect is wider
        than system accounts — any posted leaf that later gains a child used to
        disappear from the report.
        """
        self.posted = AccountHead.objects.create(
            code=f'{self.office_exp.parent.code}.90', name='Sundry expense',
            parent=self.office_exp.parent, nature=self.office_exp.nature)
        self._voucher(date(2026, 3, 1), [
            (self.posted, '1300000', '0'),
            (self.cash, '0', '1300000'),
        ])
        self.posted.refresh_from_db()
        self.assertTrue(self.posted.is_leaf, 'precondition: posted while a leaf')

        child = AccountHead.objects.create(
            code=f'{self.posted.code}.9', name='Sub expense',
            parent=self.posted, nature=self.posted.nature)
        self.posted.refresh_from_db()
        self.assertFalse(self.posted.is_leaf,
                         'adding a child should make the parent a non-leaf')
        return child

    def test_a_posted_account_that_became_a_parent_still_balances(self):
        self._post_then_add_a_child()
        report = build_trial_balance(as_of=date(2026, 12, 31))
        self.assertTrue(
            report['is_balanced'],
            f"trial balance untied by {report['difference']} after an account "
            f"that holds postings gained a child")
        self.assertEqual(report['difference'], ZERO)

    def test_the_parents_own_balance_is_still_reported(self):
        self._post_then_add_a_child()
        report = build_trial_balance(as_of=date(2026, 12, 31))
        row = self._row(report, self.posted)
        self.assertIsNotNone(row, 'the posted parent should appear as a row')
        self.assertEqual(row['debit'], Decimal('1300000'))

    def test_the_child_is_not_double_counted(self):
        """Totals are summed per account and never rolled up into parents."""
        child = self._post_then_add_a_child()
        self._voucher(date(2026, 4, 1), [
            (child, '250000', '0'),
            (self.cash, '0', '250000'),
        ])
        report = build_trial_balance(as_of=date(2026, 12, 31))
        self.assertTrue(report['is_balanced'])
        parent_row = self._row(report, self.posted)
        child_row = self._row(report, child)
        self.assertEqual(parent_row['debit'], Decimal('1300000'))
        self.assertEqual(child_row['debit'], Decimal('250000'))
        # 1,300,000 + 250,000 of debit, matched by 1,550,000 credited to cash.
        self.assertEqual(report['total_debit'], report['total_credit'])

    def test_exports_are_unblocked_once_it_balances(self):
        self._post_then_add_a_child()
        user = User.objects.create_user('tb_exp', 'tb_exp@example.com', 'pass12345')
        UserProfile.objects.create(user=user, role='accounts')
        self.client.force_login(user)
        response = self.client.get(
            reverse('finance_trial_balance_export_pdf'), {'as_of': '2026-12-31'})
        self.assertEqual(response.status_code, 200,
                         'a balanced trial balance must export')


class SystemAccountMustStayPostableTest(TrialBalanceBase):
    """A system-role account that gains a child breaks automatic posting.

    Found on production 2026-12-25, as the second symptom of the same data
    problem behind `PostedParentAccountTest`: somebody created
    `5.1.3.1 Hamza Sharif` under `5.1.3 Salaries Expenses`, whose
    `system_role` is `salaries`. `VoucherLine.clean` allows postings on leaves
    only, so every salary payment then failed deep inside `Voucher.post` with
    an uncaught ValidationError and reached the user as a bare **500** on
    "pay payroll run".
    """

    def test_a_system_account_refuses_a_child(self):
        from django.core.exceptions import ValidationError as DjangoValidationError

        salaries = AccountHead.objects.filter(system_role='salaries').first()
        if salaries is None:
            self.skipTest('no salaries system account in the seeded chart')
        child = AccountHead(
            code=f'{salaries.code}.1', name='Some Employee',
            parent=salaries, nature=salaries.nature)
        with self.assertRaises(DjangoValidationError) as caught:
            child.full_clean()
        self.assertIn('parent', caught.exception.message_dict)
        self.assertIn('system account', ' '.join(
            caught.exception.message_dict['parent']).lower())

    def test_posting_names_the_account_instead_of_crashing(self):
        """Legacy data can still be in this state — the error must be readable."""
        from django.core.exceptions import ValidationError as DjangoValidationError

        from finance.accounting import get_system_account

        salaries = AccountHead.objects.filter(system_role='salaries').first()
        if salaries is None:
            self.skipTest('no salaries system account in the seeded chart')
        # Recreate the production shape as LEGACY data: write the parent link
        # with a direct UPDATE so `clean()` — which now forbids exactly this —
        # is bypassed, the way rows created before the guard shipped were.
        orphan = AccountHead.objects.create(
            code=f'{salaries.parent.code}.91', name='Legacy Child',
            parent=salaries.parent, nature=salaries.nature)
        AccountHead.objects.filter(pk=orphan.pk).update(parent=salaries)
        AccountHead.objects.filter(pk=salaries.pk).update(is_leaf=False)
        salaries.refresh_from_db()
        self.assertFalse(salaries.is_leaf)

        with self.assertRaises(DjangoValidationError) as caught:
            get_system_account('salaries')
        message = ' '.join(caught.exception.messages)
        self.assertIn(salaries.name, message)
        self.assertIn('leaf', message.lower())

    def test_a_normal_parent_still_accepts_children(self):
        """The guard must only bite on system-role accounts."""
        parent = AccountHead.objects.filter(
            is_leaf=False, system_role='').exclude(parent=None).first()
        if parent is None:
            self.skipTest('no ordinary parent account to test against')
        child = AccountHead(
            code=f'{parent.code}.99', name='Ordinary Child',
            parent=parent, nature=parent.nature)
        child.full_clean()  # must not raise


class TrialBalancePdfLayoutTest(TrialBalanceBase):
    """The PDF must not print a debit amount on top of an account number.

    This was live. The table's columns carried fixed pixel widths — `70px` for
    the account number, `80px` for each amount — inside a 180mm frame, and
    xhtml2pdf neither wraps nor shrinks a long numeric token: it draws it where
    it does not fit. So `1.1.1.1` and `4481833.11` printed over one another as
    `1.1.4481833.11`, and the heading came out as `A #`.

    **This has to be measured, not read.** Extracting the text finds both
    strings present and in the right order even while they are drawn on top of
    each other, because they remain separate text runs — an earlier version of
    this test did exactly that and passed against the broken template. What
    gives it away is where the runs sit: the amount begins to the *left* of
    where the account number ends. So the check walks the page's text
    operators, takes each run's absolute x, and compares it against the width
    of the run before it.
    """

    #: Wide enough to overflow a too-narrow column, as the live figures did.
    BIG_DEBIT = Decimal('4481833.11')

    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)
        self._voucher(date(2026, 1, 1), [(self.cash, self.BIG_DEBIT, '0'),
                                         (self.capital, '0', self.BIG_DEBIT)])

    def _runs(self):
        """Every drawn string on page 1 as (x, y, size, text), top row first."""
        from pypdf import PdfReader

        response = self.client.get(
            reverse('finance_trial_balance_export_pdf'), {'as_of': '2026-01-31'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b'%PDF-'))

        found = []

        def visit(text, cm, tm, font, size):
            stripped = text.strip()
            if stripped:
                # xhtml2pdf positions each cell with the CTM and the text
                # matrix together, so neither alone gives the page coordinate.
                found.append((cm[4] + tm[4], cm[5] + tm[5], size, stripped))

        PdfReader(BytesIO(response.content)).pages[0].extract_text(
            visitor_text=visit)
        return sorted(found, key=lambda run: (-run[1], run[0]))

    @staticmethod
    def _width(text, size):
        from reportlab.pdfbase.pdfmetrics import stringWidth
        # The table is Helvetica throughout (`body { font-family: Helvetica … }`).
        return stringWidth(text, 'Helvetica', size)

    def _run_for(self, runs, text, row_y):
        for x, y, size, drawn in runs:
            if drawn == text and abs(y - row_y) < 1:
                return x, size
        self.fail(f'{text!r} was not drawn on the row at y={row_y}.')

    def _cash_row_y(self, runs):
        for x, y, size, drawn in runs:
            if drawn == self.cash.code:
                return y
        self.fail(f'The account number {self.cash.code!r} is missing from the PDF.')

    def test_the_debit_amount_starts_after_the_account_number_ends(self):
        runs = self._runs()
        row_y = self._cash_row_y(runs)
        code_x, code_size = self._run_for(runs, self.cash.code, row_y)
        # Thousands separators: amounts go through the `money` filter, so the
        # drawn run is "4,481,833.11". Worth keeping as a formatted string
        # rather than relaxing the match — a separator makes the token WIDER,
        # which is precisely the condition this test exists to catch.
        amount = f'{self.BIG_DEBIT:,.2f}'
        amount_x, _ = self._run_for(runs, amount, row_y)

        code_ends = code_x + self._width(self.cash.code, code_size)
        self.assertGreaterEqual(
            amount_x, code_ends,
            f'The debit amount is drawn at x={amount_x:.1f}, but the account '
            f'number {self.cash.code} runs to x={code_ends:.1f} — they overlap '
            f'on the page. Widen the columns in '
            f'templates/finance/trial_balance_pdf.html.')

    def test_each_column_heading_fits_on_one_line(self):
        """A heading that wrapped was the visible half of the same bug.

        `Account #` broke to `A` / `#` and `Debit Amount` to `Debit` / `Amount`,
        which is how a too-narrow column announces itself before any data does.
        """
        runs = self._runs()
        drawn = {text for _, _, _, text in runs}
        for heading in ('Account #', 'Debit Amount', 'Credit Amount'):
            self.assertIn(
                heading, drawn,
                f'{heading!r} was not drawn as one run, so it wrapped — its '
                f'column is too narrow. Drawn runs: '
                f'{sorted(t for t in drawn if len(t) < 20)}')

    def test_the_blank_footer_cell_still_declares_its_width(self):
        """The one-line cause, guarded where it is easy to undo.

        `xhtml2pdf/tables.py` sets a column's width from every cell in it, last
        writer wins, and for a cell with no child nodes it uses the sum of the
        left and right padding — "nothing within the column can change the
        width". The footer's empty `<th>` therefore overrode the heading's
        width and squeezed the account-number column to 9pt. Deleting the width
        from that cell, which looks like tidying, brings the whole bug back.
        """
        table = self._table_markup()
        footer = table[table.index('<tfoot>'):]
        blank = [cell for cell in re.findall(r'<th[^>]*>\s*</th>', footer)]
        self.assertTrue(blank, 'The footer no longer has a blank cell — if the '
                               'layout changed, this guard needs revisiting.')
        for cell in blank:
            self.assertIn(
                'width', cell,
                f'The blank footer cell {cell!r} has no width. xhtml2pdf will '
                f'collapse its column to the padding and the amounts will '
                f'print on top of the account numbers again.')

    def test_the_declared_widths_fit_inside_the_page_frame(self):
        """Overshooting the frame starves a column just as the blank cell did.

        A4 portrait less the 15mm side margins is 180mm, and xhtml2pdf reads
        px at 0.75pt, so the four columns have 680px between them. Past that,
        xhtml2pdf has to take the difference out of some column, and a starved
        column is what put the debit figures on top of the account numbers.
        """
        table = self._table_markup()
        header = table[:table.index('</thead>')]
        widths = [int(value) for value in
                  re.findall(r'width:\s*(\d+)px', header)]
        self.assertEqual(
            len(widths), 4,
            f'Expected a width on each of the four columns, found {widths}.')
        frame_px = round(180 / 25.4 * 72 / 0.75)      # 180mm in px at 0.75pt/px
        self.assertLessEqual(
            sum(widths), frame_px,
            f'The columns declare {sum(widths)}px inside a {frame_px}px frame. '
            f'xhtml2pdf will starve one of them.')

    def _table_markup(self):
        import os

        from django.conf import settings

        path = os.path.join(settings.BASE_DIR, 'templates', 'finance',
                            'trial_balance_pdf.html')
        with open(path, encoding='utf-8') as handle:
            source = handle.read()
        # Matched with a regex, not a literal: the tag carries attributes now
        # (`repeat="1"`, which is what makes the headings repeat on page 2+),
        # and a literal match turns a presentation tweak into a test error.
        opening = re.search(r'<table class="tb"[^>]*>', source)
        self.assertIsNotNone(opening, 'The trial-balance table is no longer '
                                      'class="tb" — this guard needs revisiting.')
        start = opening.start()
        # Search from `start`: the letterhead above is a table too, and its
        # closing tag is the first one in the file.
        table = source[start:source.index('</table>', start)]
        # The comments quote old widths while explaining them; the markup is
        # what these checks are about.
        return re.sub(r'\{%\s*comment\s*%\}.*?\{%\s*endcomment\s*%\}',
                      '', table, flags=re.S)
