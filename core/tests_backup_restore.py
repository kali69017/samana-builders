"""Backup and restore — the disaster-recovery path, previously untested.

`build_backup_zip`, `restore_from_backup` and `_restore_blocked` had **zero**
coverage before this file, which is how three separate defects reached
production unnoticed:

1. `_restore_blocked` filtered `AuditLog.created_at`. The field is `timestamp`,
   so the guard raised `FieldError` and **every restore attempt 500'd**.
2. `_reset_sequences` chained `.fetchone()` onto `cursor.execute()`. sqlite3
   returns the cursor so it works; psycopg2 returns `None`. The resulting
   `AttributeError` was swallowed by a bare `except Exception: continue`, so on
   PostgreSQL — the only backend that needs the step — no sequence was ever
   reset, and the next insert into every table would die on a duplicate key.
3. Employee documents moved to `PROTECTED_MEDIA_ROOT` (finding F31b) but the
   backup only ever swept `MEDIA_ROOT`, so CNIC scans and contracts were
   silently excluded while their rows were still dumped. A restore produced
   records pointing at files that no longer existed.

A note on why #1 was invisible: it is **not** that the suite runs with
`DJANGO_DEBUG=True` and takes the `if settings.DEBUG: return False` branch.
`DiscoverRunner` forces `settings.DEBUG = False` for the duration of a run
(`django/test/runner.py:718,907`), so any test reaching that call would have
caught it. Nothing reached it. These tests assert against the real non-DEBUG
path to keep it that way.
"""
import io
import shutil
import tempfile
import zipfile
from datetime import date
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase, override_settings

from core.backup import (_reset_sequences, build_backup_zip,
                         restore_from_backup)
from core.models import AuditLog, UserProfile
from customers.models import Customer
from hr.models import Department, Designation, Employee, EmployeeDocument


class RestoreBlockedGuardTests(TestCase):
    """The guard that 500'd every production restore."""

    def setUp(self):
        self.factory = RequestFactory()
        self.user = User.objects.create_superuser(
            'restore_admin', 'r@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='super_admin')

    def _request(self):
        request = self.factory.post('/backup/restore/')
        request.user = self.user
        request.META['REMOTE_ADDR'] = '10.0.0.5'
        return request

    @override_settings(DEBUG=False)
    def test_the_guard_runs_without_raising(self):
        """The regression: this raised FieldError on `created_at`."""
        from core.views import _restore_blocked
        self.assertIs(_restore_blocked(self._request(), 'backup.zip'), False)

    @override_settings(DEBUG=False)
    def test_it_blocks_a_second_restore_within_the_window(self):
        """And it has to actually work, not merely not raise."""
        from core.views import _restore_blocked
        AuditLog.objects.create(
            user=self.user, action='restore', model_name='Database',
            object_id='backup.zip', description='Restored from 10.0.0.5')
        self.assertIs(_restore_blocked(self._request(), 'backup.zip'), True)

    @override_settings(DEBUG=False)
    def test_a_different_backup_name_is_not_blocked(self):
        from core.views import _restore_blocked
        AuditLog.objects.create(
            user=self.user, action='restore', model_name='Database',
            object_id='other.zip', description='Restored from 10.0.0.5')
        self.assertIs(_restore_blocked(self._request(), 'backup.zip'), False)

    @override_settings(DEBUG=True)
    def test_debug_short_circuits(self):
        from core.views import _restore_blocked
        self.assertIs(_restore_blocked(self._request(), 'backup.zip'), False)

    @override_settings(DEBUG=False)
    def test_the_guard_filters_on_a_field_that_exists(self):
        """Pins the field name itself, so a rename cannot silently reintroduce this."""
        self.assertIn('timestamp', [f.name for f in AuditLog._meta.concrete_fields])
        self.assertNotIn('created_at', [f.name for f in AuditLog._meta.concrete_fields])


class ResetSequencesTests(TestCase):
    """`_reset_sequences` must fail loudly, not skip silently."""

    def test_a_failure_raises_instead_of_being_swallowed(self):
        with patch('core.backup._scalar', side_effect=AttributeError(
                "'NoneType' object has no attribute 'fetchone'")):
            with self.assertRaises(RuntimeError) as caught:
                _reset_sequences([Customer])
        message = str(caught.exception)
        self.assertIn('customers_customer', message)
        self.assertIn('rolled back', message)

    def test_the_error_names_the_underlying_cause(self):
        """So the psycopg2 shape is diagnosable from the message alone."""
        with patch('core.backup._scalar', side_effect=AttributeError('boom')):
            with self.assertRaises(RuntimeError) as caught:
                _reset_sequences([Customer])
        self.assertIn('AttributeError', str(caught.exception))

    def test_scalar_does_not_chain_off_execute(self):
        """The portability rule, asserted on the source.

        psycopg2's `execute()` returns None, so `cursor.execute(...).fetchone()`
        is a SQLite-only idiom. Pinned as source inspection because the suite
        cannot run against PostgreSQL.
        """
        import ast
        import inspect
        from core import backup
        tree = ast.parse(inspect.getsource(backup._reset_sequences))
        chained = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == 'fetchone'
            and isinstance(node.func.value, ast.Call)
            and getattr(node.func.value.func, 'attr', None) == 'execute'
        ]
        self.assertEqual(
            chained, [],
            'fetch via _scalar(); cursor.execute(...).fetchone() returns None '
            'on psycopg2 and only works because sqlite3 returns the cursor')

    def test_it_succeeds_on_the_real_connection(self):
        _reset_sequences([Customer])  # must not raise


class MediaRootLayoutTests(TestCase):
    """A config invariant the backup depends on.

    Deliberately NOT inside the `override_settings` classes below — those
    repoint both roots at temp directories, so asserting there would test the
    fixture rather than the deployment.
    """

    def test_the_protected_root_is_not_nested_inside_media_root(self):
        """`build_backup_zip` sweeps the two roots as separate trees.

        If the protected root ever sat *inside* the public one, the first sweep
        would also pick those files up under the `media/` prefix, and a restore
        would faithfully write CNIC scans back into the directory Caddy serves
        with `file_server` — reintroducing F31b via a settings change, with
        nothing in the code to object.
        """
        from django.conf import settings
        media = Path(settings.MEDIA_ROOT).resolve()
        protected = Path(settings.PROTECTED_MEDIA_ROOT).resolve()
        self.assertNotEqual(media, protected)
        self.assertFalse(
            protected.is_relative_to(media),
            f'{protected} sits inside {media}, which Caddy serves publicly')
        self.assertFalse(
            media.is_relative_to(protected),
            f'{media} sits inside {protected}; the protected sweep would '
            f'archive public media under the protected prefix')


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(),
                   PROTECTED_MEDIA_ROOT=tempfile.mkdtemp())
class ProtectedMediaBackupTests(TestCase):
    """Employee documents live outside MEDIA_ROOT and must still be backed up."""

    @classmethod
    def tearDownClass(cls):
        from django.conf import settings
        for root in (settings.MEDIA_ROOT, settings.PROTECTED_MEDIA_ROOT):
            shutil.rmtree(root, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        # `tempfile.mkdtemp()` in the class decorator runs once at import, so
        # every test in this class shares one tree. The database rolls back
        # between tests; the filesystem does not, so uploads accumulate and a
        # count assertion would read the leftovers of earlier tests.
        from django.conf import settings
        for root in (settings.MEDIA_ROOT, settings.PROTECTED_MEDIA_ROOT):
            shutil.rmtree(root, ignore_errors=True)
            Path(root).mkdir(parents=True, exist_ok=True)

        dept = Department.objects.create(name='Backup')
        desig = Designation.objects.create(title='Tester')
        self.employee = Employee.objects.create(
            first_name='Backup', last_name='Subject', cnic='80101-8010101-1',
            phone='03008010101', department=dept, designation=desig,
            joining_date=date(2026, 1, 1))
        self.document = EmployeeDocument.objects.create(
            employee=self.employee, title='CNIC scan',
            file=SimpleUploadedFile('cnic.pdf', b'%PDF-1.4 protected bytes',
                                    content_type='application/pdf'))

    def names(self):
        with zipfile.ZipFile(io.BytesIO(build_backup_zip())) as zf:
            return zf.namelist()

    def test_the_document_is_in_the_archive(self):
        """The regression: it was silently omitted."""
        protected = [n for n in self.names() if n.startswith('protected_media/')]
        self.assertTrue(protected, 'employee documents missing from the backup')
        self.assertTrue(any('cnic' in n for n in protected))

    def test_its_bytes_are_intact(self):
        with zipfile.ZipFile(io.BytesIO(build_backup_zip())) as zf:
            name = next(n for n in zf.namelist()
                        if n.startswith('protected_media/') and 'cnic' in n)
            self.assertEqual(zf.read(name), b'%PDF-1.4 protected bytes')

    def test_it_is_not_filed_under_the_public_media_prefix(self):
        """Restoring it to MEDIA_ROOT would undo F31b and expose it via Caddy."""
        for name in self.names():
            if 'cnic' in name:
                self.assertFalse(
                    name.startswith('media/'),
                    f'{name} would restore into the world-readable root')

    def test_the_archive_records_both_roots(self):
        with zipfile.ZipFile(io.BytesIO(build_backup_zip())) as zf:
            info = zf.read('backup_info.txt').decode('utf-8')
        self.assertIn('Protected Media Root:', info)

    def test_a_restore_puts_it_back_under_the_protected_root(self):
        from django.conf import settings
        data = build_backup_zip()
        stored = Path(self.document.file.path)
        stored.unlink()
        summary = restore_from_backup(data)
        self.assertTrue(stored.exists(), 'the document was not restored')
        self.assertEqual(stored.read_bytes(), b'%PDF-1.4 protected bytes')
        self.assertTrue(
            str(stored).startswith(str(Path(settings.PROTECTED_MEDIA_ROOT))))
        self.assertEqual(summary['protected_files'], 1)

    def test_the_restore_counts_the_two_roots_separately(self):
        summary = restore_from_backup(build_backup_zip())
        self.assertIn('media_files', summary)
        self.assertIn('protected_files', summary)

    def test_a_legacy_archive_without_protected_files_still_restores(self):
        """Backups taken before this change must not break the restore path."""
        source = io.BytesIO(build_backup_zip())
        trimmed = io.BytesIO()
        with zipfile.ZipFile(source) as old, \
                zipfile.ZipFile(trimmed, 'w', zipfile.ZIP_DEFLATED) as new:
            for item in old.namelist():
                if not item.startswith('protected_media/'):
                    new.writestr(item, old.read(item))
        summary = restore_from_backup(trimmed.getvalue())
        self.assertEqual(summary['protected_files'], 0)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(),
                   PROTECTED_MEDIA_ROOT=tempfile.mkdtemp())
class RoundTripTests(TestCase):
    """The restore has to leave a database you can still write to."""

    @classmethod
    def tearDownClass(cls):
        from django.conf import settings
        for root in (settings.MEDIA_ROOT, settings.PROTECTED_MEDIA_ROOT):
            shutil.rmtree(root, ignore_errors=True)
        super().tearDownClass()

    def test_rows_survive_the_round_trip(self):
        customer = Customer.objects.create(
            first_name='Round', last_name='Trip', cnic='80102-8010102-2',
            phone='03008010102')
        data = build_backup_zip()
        Customer.objects.all().delete()
        restore_from_backup(data)
        self.assertTrue(Customer.objects.filter(pk=customer.pk).exists())

    def test_a_new_row_can_be_created_after_a_restore(self):
        """What a stale sequence breaks — and only after the restore 'succeeds'."""
        Customer.objects.create(
            first_name='Seq', last_name='One', cnic='80103-8010103-3',
            phone='03008010103')
        restore_from_backup(build_backup_zip())
        fresh = Customer.objects.create(
            first_name='Seq', last_name='Two', cnic='80104-8010104-4',
            phone='03008010104')
        self.assertIsNotNone(fresh.pk)

    def test_the_summary_reports_what_it_restored(self):
        Customer.objects.create(
            first_name='Sum', last_name='Mary', cnic='80105-8010105-5',
            phone='03008010105')
        summary = restore_from_backup(build_backup_zip())
        self.assertGreater(summary['total_rows'], 0)
        self.assertGreater(len(summary['tables']), 0)
