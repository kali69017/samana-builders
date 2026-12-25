"""Employee documents are no longer world-readable (finding F31b).

`EmployeeDocument.file` lived under `MEDIA_ROOT`, and the Caddyfile maps
`/media/*` straight at that directory with `file_server`. So the upload *form*
was `@hr_required` while the resulting *file* — a CNIC scan, a contract — was
downloadable by anyone with the URL and no login at all. Caddy answers those
requests before Django sees them, so no view-level gate could have helped while
the files stayed there.

The fix is therefore about *location*, not about a decorator: the files moved to
`PROTECTED_MEDIA_ROOT`, which Caddy has no route to, and the only way in is a
view that checks permission. These tests pin both halves — the storage really is
elsewhere, and the view really does refuse.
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
from hr.models import Department, Designation, Employee, EmployeeDocument


class ProtectedMediaTestCase(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._tmp = tempfile.mkdtemp()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._tmp, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.dept = Department.objects.create(name='Docs')
        self.desig = Designation.objects.create(title='Staffer')
        self.owner_user = User.objects.create_user(
            'doc_owner', 'o@example.com', 'pass12345')
        self.employee = Employee.objects.create(
            first_name='Doc', last_name='Owner', cnic='60101-6010101-1',
            phone='03006010101', department=self.dept, designation=self.desig,
            joining_date=date(2026, 1, 1), user=self.owner_user)
        self.other = Employee.objects.create(
            first_name='Some', last_name='Else', cnic='60102-6010102-2',
            phone='03006010102', department=self.dept, designation=self.desig,
            joining_date=date(2026, 1, 1))
        self.document = EmployeeDocument.objects.create(
            employee=self.employee, title='CNIC scan',
            file=SimpleUploadedFile('cnic.pdf', b'%PDF-1.4 secret',
                                    content_type='application/pdf'))
        self.url = reverse('employee_document_download', args=[self.document.pk])

    def tearDown(self):
        # `FileResponse` holds the file handle until the response is closed,
        # and the test client does not close streaming responses for you — on
        # Windows that makes the unlink below fail with WinError 32. The files
        # live in a temp tree that is removed in tearDownClass regardless, so a
        # failure to unlink here is not worth failing a test over.
        for document in EmployeeDocument.objects.all():
            try:
                document.file.delete(save=False)
            except (PermissionError, OSError):
                pass

    @staticmethod
    def release(response):
        """Release the streamed file handle WITHOUT firing `request_finished`.

        `response.close()` does release it, but it also sends the
        `request_finished` signal, whose `close_old_connections` receiver
        closes the database connection. Under PostgreSQL that makes the very
        next query — `tearDown`'s — raise
        `InterfaceError: connection already closed`, failing three tests.
        SQLite reconnects transparently, so this only appears on the backend
        production actually runs.

        Calling the resource closers directly frees the handle (which is what
        Windows needs before the file can be unlinked) and skips the signal.
        """
        for closer in response._resource_closers:
            try:
                closer()
            except Exception:
                pass

    def login_as(self, username, role=None, employee=None):
        user = User.objects.create_user(username, f'{username}@e.com', 'pass12345')
        if role:
            UserProfile.objects.create(user=user, role=role)
        if employee:
            employee.user = user
            employee.save()
        self.client.force_login(user)
        return user


class StorageLocationTests(ProtectedMediaTestCase):
    """The mechanism: the bytes are not under the publicly served root."""

    def test_the_file_is_stored_outside_media_root(self):
        stored = Path(self.document.file.path)
        self.assertFalse(
            str(stored).startswith(str(Path(settings.MEDIA_ROOT))),
            f'{stored} is under MEDIA_ROOT, which Caddy serves with file_server')

    def test_the_file_is_under_the_protected_root(self):
        stored = Path(self.document.file.path)
        self.assertTrue(
            str(stored).startswith(str(Path(settings.PROTECTED_MEDIA_ROOT))))

    def test_asking_for_a_public_url_fails_loudly(self):
        """Better a hard error in dev than a link that leaks in production."""
        with self.assertRaises(ValueError):
            _ = self.document.file.url

    def test_the_two_roots_are_different(self):
        self.assertNotEqual(
            Path(settings.MEDIA_ROOT), Path(settings.PROTECTED_MEDIA_ROOT))


class DownloadAccessTests(ProtectedMediaTestCase):
    def test_anonymous_is_sent_to_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response['Location'])

    def test_hr_can_download_any_employees_document(self):
        self.login_as('hr_dl', 'hr')
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b''.join(response.streaming_content), b'%PDF-1.4 secret')
        self.release(response)

    def test_the_owning_employee_can_download_their_own(self):
        """Self-service: HR should not have to email people their own papers."""
        self.client.force_login(self.owner_user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.release(response)

    def test_a_different_employee_gets_404_not_403(self):
        """403 would confirm the document exists and belongs to a colleague."""
        self.login_as('other_emp', None, employee=self.other)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_a_portal_customer_gets_404(self):
        """No UserProfile, no Employee row — the F15/F31 shape."""
        self.login_as('portal_dl')
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_a_sales_user_gets_404(self):
        self.login_as('sales_dl', 'sales')
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_a_missing_file_is_404_not_a_500(self):
        """A restored database without its volume is a real situation."""
        self.login_as('hr_missing', 'hr')
        Path(self.document.file.path).unlink()
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_the_response_is_an_attachment_with_the_real_filename(self):
        self.login_as('hr_name', 'hr')
        response = self.client.get(self.url)
        self.assertIn('attachment', response['Content-Disposition'])
        self.assertIn('cnic', response['Content-Disposition'])
        self.release(response)


class TemplateLinkTests(ProtectedMediaTestCase):
    def test_the_employee_page_links_to_the_gated_view(self):
        self.login_as('hr_tpl', 'hr')
        html = self.client.get(
            reverse('hr_employee_detail', args=[self.employee.pk]),
        ).content.decode('utf-8', 'replace')
        self.assertIn(self.url, html)
        self.assertNotIn('/media/employee_documents/', html)


class MoveCommandTests(ProtectedMediaTestCase):
    """The one-off migration for files uploaded before the change."""

    def test_it_reports_a_file_already_in_place(self):
        from io import StringIO
        from django.core.management import call_command
        out = StringIO()
        call_command('move_protected_uploads', '--dry-run', stdout=out)
        self.assertIn('already in place', out.getvalue())

    def test_it_reports_a_missing_file_without_failing(self):
        from io import StringIO
        from django.core.management import call_command
        Path(self.document.file.path).unlink()
        out = StringIO()
        call_command('move_protected_uploads', '--dry-run', stdout=out)
        self.assertIn('missing', out.getvalue())
