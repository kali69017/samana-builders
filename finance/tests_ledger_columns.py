"""Ledger column selection (client meeting notes, 2026-12).

> "Ledger report PDF download should include column selection before generating
> the PDF."

Built into the **filter form** rather than behind a modal on the export button,
for one reason worth stating: the export links already re-serialise
`request.GET`, so `cols` rides along with no new plumbing, and because the
screen honours the same parameter the user sees exactly what the download will
contain instead of choosing blind.

The Trial Balance is deliberately untouched. Its four columns *are* the report —
there is nothing meaningful to deselect — and its PDF commits to a portrait
layout keyed to that fixed count.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.models import UserProfile
from finance.models import AccountHead, Voucher, VoucherLine
from finance.views import LEDGER_COLUMN_KEYS, LEDGER_REQUIRED_COLUMNS


class LedgerColumnTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ledg', 'l@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='accounts')
        self.client.force_login(self.user)

        self.cash = AccountHead.objects.filter(account_kind='cash').first()
        self.expense = AccountHead.objects.filter(
            code__startswith='5.').exclude(parent__isnull=True).first()
        voucher = Voucher.objects.create(
            voucher_type='JV', date=date(2026, 2, 1), narration='column probe')
        VoucherLine.objects.create(
            voucher=voucher, account_head=self.expense,
            debit=Decimal('1000'), credit=Decimal('0'), narration='probe debit')
        VoucherLine.objects.create(
            voucher=voucher, account_head=self.cash,
            debit=Decimal('0'), credit=Decimal('1000'), narration='probe credit')
        voucher.status = 'posted'
        voucher.save()

    def html(self, **params):
        response = self.client.get(reverse('finance_ledger'), params)
        self.assertEqual(response.status_code, 200)
        return response

    def pdf(self, **params):
        return self.client.get(reverse('finance_ledger_export_pdf'), params)

    def excel(self, **params):
        return self.client.get(reverse('finance_ledger_export_excel'), params)


class ScreenTests(LedgerColumnTestCase):
    def test_no_selection_shows_every_column(self):
        response = self.html()
        for column in response.context['columns']:
            self.assertTrue(column['selected'], column['key'])

    def test_the_picker_renders_in_the_filter_form(self):
        text = self.html().content.decode('utf-8', 'replace')
        self.assertIn('name="cols"', text)
        self.assertIn('Columns', text)

    def test_selecting_a_subset_hides_the_rest(self):
        response = self.html(cols=['date', 'debit', 'credit', 'narration'])
        show = response.context['show']
        self.assertTrue(show['narration'])
        self.assertFalse(show['voucher_type'])
        self.assertFalse(show['contra_accounts'])
        text = response.content.decode('utf-8', 'replace')
        self.assertNotIn('<th>Contra Account</th>', text)
        self.assertIn('<th>Narration</th>', text)

    def test_required_columns_cannot_be_dropped(self):
        """Rows with no date or amounts reconcile to nothing."""
        show = self.html(cols=['narration'])['context' if False else 'show'] \
            if False else self.html(cols=['narration']).context['show']
        for key in LEDGER_REQUIRED_COLUMNS:
            with self.subTest(key=key):
                self.assertTrue(show[key], f'{key} must always be included')

    def test_an_unknown_column_is_ignored(self):
        """A hand-edited querystring must not break the page."""
        response = self.html(cols=['date', 'debit', 'credit', 'nonsense'])
        self.assertNotIn('nonsense', response.context['show'])

    def test_balance_is_offered_only_for_a_single_account(self):
        """A running balance across mixed-nature accounts is meaningless."""
        all_accounts = self.html()
        self.assertNotIn(
            'balance', [c['key'] for c in all_accounts.context['columns']])
        one_account = self.html(head=self.cash.pk)
        self.assertIn(
            'balance', [c['key'] for c in one_account.context['columns']])

    def test_every_known_column_key_is_offered_somewhere(self):
        offered = {c['key'] for c in self.html(head=self.cash.pk).context['columns']}
        self.assertEqual(offered, set(LEDGER_COLUMN_KEYS))


class ExportTests(LedgerColumnTestCase):
    def test_the_pdf_honours_the_selection(self):
        response = self.pdf(cols=['date', 'debit', 'credit'])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertTrue(response.content.startswith(b'%PDF'))

    def test_the_pdf_template_drops_the_unselected_headers(self):
        """Asserted on the rendered HTML — pisa output is not greppable."""
        from django.template.loader import render_to_string
        from finance.views import _ledger_from_request
        request = self.client.get(
            reverse('finance_ledger'), {'cols': ['date', 'debit', 'credit']}).wsgi_request
        report, params = _ledger_from_request(request)
        html = render_to_string('finance/ledger_pdf.html',
                                {'report': report, **params})
        self.assertIn('>Date<', html)
        self.assertNotIn('>Contra Account<', html)
        self.assertNotIn('>Narration<', html)

    def test_the_excel_header_matches_the_selection(self):
        from io import BytesIO
        from openpyxl import load_workbook
        response = self.excel(cols=['date', 'debit', 'credit'])
        self.assertEqual(response.status_code, 200)
        sheet = load_workbook(BytesIO(response.content)).active
        header = [cell.value for cell in sheet[1]]
        self.assertEqual(header, ['Date', 'Debit', 'Credit'])

    def test_the_excel_totals_land_under_a_visible_column(self):
        """With a narrowed selection the old fixed indexes wrote off the end."""
        from io import BytesIO
        from openpyxl import load_workbook
        response = self.excel(cols=['date', 'debit', 'credit'])
        sheet = load_workbook(BytesIO(response.content)).active
        text = [
            [cell.value for cell in row]
            for row in sheet.iter_rows()
        ]
        flat = [v for row in text for v in row if v is not None]
        self.assertIn('Total debit', flat)
        self.assertIn('Total credit', flat)

    def test_the_full_export_still_has_every_column(self):
        from io import BytesIO
        from openpyxl import load_workbook
        sheet = load_workbook(BytesIO(self.excel().content)).active
        header = [cell.value for cell in sheet[1]]
        self.assertIn('Contra Account', header)
        self.assertIn('Narration', header)

    def test_filters_and_columns_combine(self):
        response = self.excel(head=self.cash.pk, cols=['date', 'debit', 'credit', 'balance'])
        self.assertEqual(response.status_code, 200)
        from io import BytesIO
        from openpyxl import load_workbook
        header = [c.value for c in load_workbook(BytesIO(response.content)).active[1]]
        self.assertIn('Ledger balance', header)


class TrialBalanceUntouchedTests(LedgerColumnTestCase):
    """Its four columns are the report; its PDF is portrait by design."""

    def test_the_trial_balance_has_no_column_picker(self):
        response = self.client.get(reverse('finance_trial_balance'))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('name="cols"', response.content.decode('utf-8', 'replace'))
