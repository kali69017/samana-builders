"""Expense receipts are reachable only through a gated view (EXP-SEC-06).

`Expense.receipt_attachment` holds vendor invoices and payment proofs. They sat
under `MEDIA_ROOT`, and the Caddyfile maps `/media/*` straight at that directory
with `file_server` — so an anonymous `GET` of the receipt URL returned 200. No
decorator could have helped: Caddy answers before Django is reached.

The field now uses `core.storage.protected_storage`, which roots it at
`PROTECTED_MEDIA_ROOT` (a path Caddy has no route to), and this view is the only
way in. Same shape as `employee_document_download_view`, with one deliberate
difference: there is no owner rule. A vendor invoice has no employee
counterpart, so access is simply `expenses.view` — the same set that can already
open the expense pages, which means this grants nothing new and only stops the
file being readable *without* it.

404 rather than 403 throughout, matching the sibling view: a 403 confirms the
record exists.
"""
import shutil
import tempfile
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import UserProfile
from expenses.models import Expense
from properties.models import Project


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(),
                   PROTECTED_MEDIA_ROOT=tempfile.mkdtemp())
class ExpenseReceiptDownloadTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        for root in (settings.MEDIA_ROOT, settings.PROTECTED_MEDIA_ROOT):
            shutil.rmtree(root, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        for root in (settings.MEDIA_ROOT, settings.PROTECTED_MEDIA_ROOT):
            shutil.rmtree(root, ignore_errors=True)
            Path(root).mkdir(parents=True, exist_ok=True)
        # `Expense.project` is a non-null FK — expenses are project-scoped.
        self.project = Project.objects.create(
            name='Receipt Probe Project', location='Lahore', total_plots=1)
        self.expense = Expense.objects.create(
            project=self.project,
            description='Vendor invoice probe', amount=Decimal('5000.00'),
            expense_date='2026-02-01', paid_to='Acme Supplies',
            receipt_attachment=SimpleUploadedFile(
                'invoice.pdf', b'%PDF-1.4 vendor invoice',
                content_type='application/pdf'))
        self.url = reverse('expense_receipt_download', args=[self.expense.pk])

    def tearDown(self):
        for expense in Expense.objects.exclude(receipt_attachment=''):
            try:
                expense.receipt_attachment.delete(save=False)
            except (PermissionError, OSError):
                pass

    def login_as(self, username, role=None):
        user = User.objects.create_user(username, f'{username}@e.com', 'pass12345')
        if role:
            UserProfile.objects.create(user=user, role=role)
        self.client.force_login(user)
        return user

    # ── where the bytes live ────────────────────────────────────────────────
    def test_the_file_is_outside_media_root(self):
        stored = Path(self.expense.receipt_attachment.path)
        self.assertFalse(
            str(stored).startswith(str(Path(settings.MEDIA_ROOT))),
            f'{stored} is under MEDIA_ROOT, which Caddy serves with file_server')

    def test_the_file_is_under_the_protected_root(self):
        stored = Path(self.expense.receipt_attachment.path)
        self.assertTrue(
            str(stored).startswith(str(Path(settings.PROTECTED_MEDIA_ROOT))))

    def test_the_url_points_at_the_gated_view_not_media(self):
        """Templates render `.url` directly, so it must not be a /media/ path."""
        url = self.expense.receipt_attachment.url
        self.assertEqual(url, self.url)
        self.assertNotIn('/media/', url)

    # ── who may fetch it ────────────────────────────────────────────────────
    def test_anonymous_is_sent_to_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response['Location'])

    def test_a_finance_role_can_download(self):
        self.login_as('exp_accounts', 'accounts')
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b''.join(response.streaming_content),
                         b'%PDF-1.4 vendor invoice')
        for closer in response._resource_closers:
            closer()

    def test_an_admin_can_download(self):
        self.login_as('exp_admin', 'admin')
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        for closer in response._resource_closers:
            closer()

    def test_sales_gets_404(self):
        self.login_as('exp_sales', 'sales')
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_hr_gets_404(self):
        """HR can read employee documents but has no business with invoices."""
        self.login_as('exp_hr', 'hr')
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_a_role_less_account_gets_404(self):
        self.login_as('exp_bare')
        self.assertEqual(self.client.get(self.url).status_code, 404)

    # ── edge cases ──────────────────────────────────────────────────────────
    def test_a_missing_file_is_404_not_500(self):
        self.login_as('exp_missing', 'admin')
        Path(self.expense.receipt_attachment.path).unlink()
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_an_expense_with_no_receipt_is_404(self):
        bare = Expense.objects.create(
            project=self.project,
            description='No receipt', amount=Decimal('100.00'),
            expense_date='2026-02-01', paid_to='Nobody')
        self.login_as('exp_none', 'admin')
        self.assertEqual(
            self.client.get(
                reverse('expense_receipt_download', args=[bare.pk])).status_code, 404)

    def test_an_unknown_expense_is_404(self):
        self.login_as('exp_unknown', 'admin')
        self.assertEqual(
            self.client.get(
                reverse('expense_receipt_download', args=[999999])).status_code, 404)

    def test_it_is_served_as_an_attachment(self):
        self.login_as('exp_disp', 'admin')
        response = self.client.get(self.url)
        self.assertIn('attachment', response['Content-Disposition'])
        self.assertIn('invoice', response['Content-Disposition'])
        for closer in response._resource_closers:
            closer()


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(),
                   PROTECTED_MEDIA_ROOT=tempfile.mkdtemp())
class MoveCommandCoversExpensesTests(TestCase):
    """The one-time migration has to move receipts too, or they all 404."""

    @classmethod
    def tearDownClass(cls):
        for root in (settings.MEDIA_ROOT, settings.PROTECTED_MEDIA_ROOT):
            shutil.rmtree(root, ignore_errors=True)
        super().tearDownClass()

    def test_the_command_walks_expense_receipts(self):
        from core.management.commands.move_protected_uploads import Command
        labels = {label for label, _qs, _field in Command().sources()}
        self.assertIn('expense receipt', labels)
        self.assertIn('employee document', labels)

    def test_it_reports_a_receipt_already_in_place(self):
        from io import StringIO
        from django.core.management import call_command
        project = Project.objects.create(
            name='Move Probe Project', location='Lahore', total_plots=1)
        Expense.objects.create(
            project=project,
            description='Move probe', amount=Decimal('10.00'),
            expense_date='2026-02-01', paid_to='Acme',
            receipt_attachment=SimpleUploadedFile(
                'moved.pdf', b'%PDF-1.4', content_type='application/pdf'))
        out = StringIO()
        call_command('move_protected_uploads', '--dry-run', stdout=out)
        self.assertIn('already in place', out.getvalue())
