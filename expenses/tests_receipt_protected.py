"""Vendor invoices were served without any authentication (EXP-SEC-06).

`Expense.receipt_attachment` stored scanned bills and vendor invoices under
`MEDIA_ROOT`, and the Caddyfile maps `/media/*` straight at that directory with
`file_server`. Caddy answers before Django is reached, so the `@finance_or_above`
gate on the *pages* protected nothing: anyone with (or guessing) the URL could
download a supplier invoice — amounts, bank details, counterparties — with no
login at all.

Identical in shape to F31b on `EmployeeDocument`, and fixed the same way: the
bytes move to `PROTECTED_MEDIA_ROOT`, which Caddy has no route to, and the only
way in is a view that checks permission.

Note the two templates (`expenses.html`, `expense_detail.html`) render
`expense.receipt_attachment.url` directly. `ProtectedFileSystemStorage.url`
*raises*, so the field carries its own `FieldFile` that returns the gated
download path instead — the templates keep working and can never emit a public
`/media/` link again.
"""
import shutil
import tempfile
from datetime import date
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import UserProfile
from core.storage import ProtectedFileSystemStorage
from expenses.models import Expense
from finance.models import AccountHead
from properties.models import Project

_PUBLIC = tempfile.mkdtemp()
_PROTECTED = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=_PUBLIC, PROTECTED_MEDIA_ROOT=_PROTECTED)
class ExpenseReceiptStorageTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        for root in (_PUBLIC, _PROTECTED):
            shutil.rmtree(root, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.project = Project.objects.create(
            name='Receipt Project', location='Lahore', total_plots=1)
        self.expense = Expense.objects.create(
            project=self.project, description='Vendor invoice',
            amount=5000, expense_date=date(2026, 1, 5),
            receipt_attachment=SimpleUploadedFile(
                'invoice.pdf', b'%PDF-1.4 vendor bank details',
                content_type='application/pdf'))

    def tearDown(self):
        for expense in Expense.objects.exclude(receipt_attachment=''):
            try:
                expense.receipt_attachment.delete(save=False)
            except (PermissionError, OSError, ValueError):
                pass

    def test_the_field_uses_the_protected_storage(self):
        storage = Expense._meta.get_field('receipt_attachment').storage
        self.assertIsInstance(storage, ProtectedFileSystemStorage)

    def test_the_file_is_not_under_media_root(self):
        """The regression: Caddy serves everything below MEDIA_ROOT."""
        stored = Path(self.expense.receipt_attachment.path)
        self.assertFalse(
            str(stored).startswith(str(Path(settings.MEDIA_ROOT))),
            f'{stored} is under MEDIA_ROOT, which Caddy serves with file_server')

    def test_the_file_is_under_the_protected_root(self):
        stored = Path(self.expense.receipt_attachment.path)
        self.assertTrue(
            str(stored).startswith(str(Path(settings.PROTECTED_MEDIA_ROOT))))
        self.assertEqual(stored.read_bytes(), b'%PDF-1.4 vendor bank details')

    def test_the_url_is_not_a_public_media_url(self):
        """Whatever `.url` returns, it must not be a path Caddy can answer."""
        url = self.expense.receipt_attachment.url
        self.assertFalse(url.startswith(settings.MEDIA_URL),
                         f'{url} is served by Caddy without authentication')
        self.assertNotIn('expenses/receipts/', url)

    def test_the_url_identifies_the_expense_not_the_file(self):
        """So the gated view can authorise before opening anything."""
        self.assertIn(str(self.expense.pk),
                      self.expense.receipt_attachment.url)

    def test_an_empty_attachment_has_no_url(self):
        bare = Expense.objects.create(
            project=self.project, description='No receipt',
            amount=100, expense_date=date(2026, 1, 6))
        self.assertFalse(bare.receipt_attachment)
        with self.assertRaises(ValueError):
            _ = bare.receipt_attachment.url


@override_settings(MEDIA_ROOT=_PUBLIC, PROTECTED_MEDIA_ROOT=_PROTECTED)
class ExpensePagesStillRenderTests(TestCase):
    """Moving the field must not 500 the two pages that link to it."""

    @classmethod
    def tearDownClass(cls):
        for root in (_PUBLIC, _PROTECTED):
            shutil.rmtree(root, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.user = User.objects.create_user(
            'exp_receipt', 'e@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='accounts')
        self.client.force_login(self.user)
        self.project = Project.objects.create(
            name='Render Project', location='Lahore', total_plots=1)
        self.expense = Expense.objects.create(
            project=self.project, description='Vendor invoice',
            amount=5000, expense_date=date(2026, 1, 5),
            receipt_attachment=SimpleUploadedFile(
                'invoice2.pdf', b'%PDF-1.4 vendor',
                content_type='application/pdf'))

    def tearDown(self):
        for expense in Expense.objects.exclude(receipt_attachment=''):
            try:
                expense.receipt_attachment.delete(save=False)
            except (PermissionError, OSError, ValueError):
                pass

    def test_the_expense_list_renders(self):
        response = self.client.get(reverse('expenses'))
        self.assertEqual(response.status_code, 200)

    def test_the_expense_list_links_to_no_public_media_path(self):
        html = self.client.get(reverse('expenses')).content.decode(
            'utf-8', 'replace')
        self.assertNotIn('/media/expenses/receipts/', html)

    def test_the_expense_detail_renders(self):
        response = self.client.get(
            reverse('expense_detail', args=[self.expense.pk]))
        self.assertEqual(response.status_code, 200)

    def test_the_expense_detail_links_to_no_public_media_path(self):
        html = self.client.get(
            reverse('expense_detail', args=[self.expense.pk]),
        ).content.decode('utf-8', 'replace')
        self.assertNotIn('/media/expenses/receipts/', html)

    def test_the_edit_form_renders_with_an_existing_attachment(self):
        """`ClearableFileInput` reads `.url` for its "Currently:" link.

        `getattr(value, 'url', False)` only swallows `AttributeError`, so a
        storage whose `url()` raises `ValueError` — as the protected one does —
        would 500 the edit page of every expense that has a receipt.
        """
        response = self.client.get(reverse('expense_edit', args=[self.expense.pk]))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode('utf-8', 'replace')
        self.assertNotIn('/media/expenses/receipts/', html)


@override_settings(MEDIA_ROOT=_PUBLIC, PROTECTED_MEDIA_ROOT=_PROTECTED)
class ExpenseFormUploadTests(TestCase):
    """A new upload through the form must land in the protected root."""

    @classmethod
    def tearDownClass(cls):
        for root in (_PUBLIC, _PROTECTED):
            shutil.rmtree(root, ignore_errors=True)
        super().tearDownClass()

    def tearDown(self):
        for expense in Expense.objects.exclude(receipt_attachment=''):
            try:
                expense.receipt_attachment.delete(save=False)
            except (PermissionError, OSError, ValueError):
                pass

    def test_a_form_upload_is_stored_protected(self):
        from expenses.forms import ExpenseForm
        project = Project.objects.create(
            name='Form Project', location='Lahore', total_plots=1)
        account = AccountHead.objects.get(system_role='office_expenses')
        form = ExpenseForm(
            data={
                'project': project.pk, 'expense_account': account.pk,
                'description': 'Bill', 'amount': '250',
                'expense_type': 'internal', 'paid_to': 'Vendor',
                'expense_date': '2026-01-07', 'payment_method': 'cash',
                'payment_reference': '',
            },
            files={'receipt_attachment': SimpleUploadedFile(
                'bill.pdf', b'%PDF-1.4 bill', content_type='application/pdf')})
        self.assertTrue(form.is_valid(), form.errors.as_json())
        expense = form.save()
        self.assertTrue(
            Path(expense.receipt_attachment.path).is_relative_to(
                Path(settings.PROTECTED_MEDIA_ROOT)))
