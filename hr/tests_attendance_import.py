"""Bulk attendance import (client meeting notes, 2026-12).

The parser half. The behaviour that matters most here is **idempotency**:
correcting a sheet and re-importing it is the normal workflow, not an edge case,
so `(employee, date)` collisions must update rather than fail. That is also why
the rows are validated against the *model* with `validate_unique=False` instead
of through `AttendanceForm` — a `ModelForm` runs `validate_unique` in
`_post_clean` and would mark every re-imported row invalid.
"""
import io
from datetime import date, timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from hr.importers import (
    AttendanceImportError, commit_attendance_rows, parse_attendance_file,
)
from hr.models import Attendance, Department, Designation, Employee

HEADER = 'employee_id,date,status,notes'


def csv_upload(*rows, header=HEADER, name='attendance.csv'):
    body = '\n'.join([header, *rows]) + '\n'
    return SimpleUploadedFile(name, body.encode('utf-8'), content_type='text/csv')


def xlsx_upload(rows, header=None, name='attendance.xlsx'):
    from openpyxl import Workbook
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(header or HEADER.split(','))
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return SimpleUploadedFile(name, buffer.getvalue())


class AttendanceImportTestCase(TestCase):
    def setUp(self):
        self.dept = Department.objects.create(name='Site')
        self.desig = Designation.objects.create(title='Supervisor')
        self.alice = self.employee('Alice', '30101-3010101-1', '03003010101')
        self.bob = self.employee('Bob', '30102-3010102-2', '03003010102')

    def employee(self, first, cnic, phone, status='active',
                 joining=date(2026, 1, 1)):
        return Employee.objects.create(
            first_name=first, last_name='Tester', cnic=cnic, phone=phone,
            department=self.dept, designation=self.desig,
            joining_date=joining, status=status)

    def parse(self, *rows, **kwargs):
        return parse_attendance_file(csv_upload(*rows), **kwargs)

    def row(self, employee=None, day='2026-02-01', status='present', notes=''):
        code = (employee or self.alice).employee_id
        return f'{code},{day},{status},{notes}'


class ParsingTests(AttendanceImportTestCase):
    def test_a_valid_row_parses(self):
        parsed = self.parse(self.row())
        self.assertEqual(parsed['valid_count'], 1, parsed['rows'])
        self.assertEqual(parsed['rows'][0]['employee'], self.alice)
        self.assertEqual(parsed['rows'][0]['date'], date(2026, 2, 1))

    def test_an_unknown_employee_code_is_reported(self):
        parsed = self.parse('EMP-99999,2026-02-01,present,')
        self.assertEqual(parsed['valid_count'], 0)
        self.assertIn('EMP-99999', parsed['rows'][0]['errors'][0])

    def test_a_resigned_employee_is_refused(self):
        gone = self.employee('Gone', '30103-3010103-3', '03003010103',
                             status='resigned')
        parsed = self.parse(self.row(employee=gone))
        self.assertEqual(parsed['valid_count'], 0)
        self.assertIn('Resigned', parsed['rows'][0]['errors'][0])

    def test_an_on_leave_employee_may_still_be_marked(self):
        away = self.employee('Away', '30104-3010104-4', '03003010104',
                             status='on_leave')
        parsed = self.parse(self.row(employee=away, status='leave'))
        self.assertEqual(parsed['valid_count'], 1, parsed['rows'])

    def test_a_non_iso_date_is_refused_rather_than_guessed(self):
        """03/04/2026 is 3 April or 4 March depending on the author."""
        parsed = self.parse(f'{self.alice.employee_id},03/04/2026,present,')
        self.assertEqual(parsed['valid_count'], 0)
        self.assertIn('YYYY-MM-DD', parsed['rows'][0]['errors'][0])

    def test_a_future_date_is_refused(self):
        future = (date.today() + timedelta(days=3)).isoformat()
        parsed = self.parse(self.row(day=future))
        self.assertEqual(parsed['valid_count'], 0)
        self.assertIn('future', parsed['rows'][0]['errors'][0])

    def test_a_date_before_the_joining_date_is_refused(self):
        parsed = self.parse(self.row(day='2025-12-01'))
        self.assertEqual(parsed['valid_count'], 0)
        self.assertIn('before', parsed['rows'][0]['errors'][0])

    def test_an_unknown_status_lists_the_allowed_values(self):
        parsed = self.parse(self.row(status='maybe'))
        self.assertEqual(parsed['valid_count'], 0)
        message = parsed['rows'][0]['errors'][0]
        self.assertIn('present', message)
        self.assertIn('half_day', message)

    def test_a_blank_status_defaults_to_present(self):
        parsed = self.parse(f'{self.alice.employee_id},2026-02-01,,')
        self.assertEqual(parsed['rows'][0]['status'], 'present')

    def test_status_aliases_are_accepted(self):
        """A biometric export speaks its own vocabulary."""
        for alias, expected in [('P', 'present'), ('a', 'absent'),
                                ('HD', 'half_day'), ('half day', 'half_day'),
                                ('L', 'leave'), ('h', 'holiday')]:
            with self.subTest(alias=alias):
                parsed = self.parse(self.row(status=alias))
                self.assertEqual(parsed['rows'][0]['status'], expected,
                                 parsed['rows'][0]['errors'])

    def test_an_in_batch_duplicate_is_reported(self):
        parsed = self.parse(self.row(), self.row())
        self.assertEqual(parsed['valid_count'], 1)
        self.assertIn('Duplicate', parsed['rows'][1]['errors'][0])

    def test_the_same_employee_on_different_days_is_not_a_duplicate(self):
        parsed = self.parse(self.row(day='2026-02-01'), self.row(day='2026-02-02'))
        self.assertEqual(parsed['valid_count'], 2, parsed['rows'])

    def test_row_numbers_point_at_the_source_line(self):
        parsed = self.parse(self.row(day='2026-02-01'), self.row(day='2026-02-02'))
        self.assertEqual([r['row_number'] for r in parsed['rows']], [2, 3])

    def test_a_missing_employee_id_column_is_a_file_level_error(self):
        with self.assertRaises(AttendanceImportError):
            parse_attendance_file(csv_upload('2026-02-01,present', header='date,status'))

    def test_parsing_writes_nothing(self):
        self.parse(self.row())
        self.assertEqual(Attendance.objects.count(), 0)


class DefaultDateTests(AttendanceImportTestCase):
    def test_a_blank_date_uses_the_default(self):
        parsed = parse_attendance_file(
            csv_upload(f'{self.alice.employee_id},,present,'),
            default_date=date(2026, 2, 5))
        self.assertEqual(parsed['valid_count'], 1, parsed['rows'])
        self.assertEqual(parsed['rows'][0]['date'], date(2026, 2, 5))

    def test_a_blank_date_without_a_default_is_an_error(self):
        parsed = self.parse(f'{self.alice.employee_id},,present,')
        self.assertEqual(parsed['valid_count'], 0)
        self.assertIn('date', parsed['rows'][0]['errors'][0])

    def test_an_explicit_date_beats_the_default(self):
        parsed = parse_attendance_file(
            csv_upload(self.row(day='2026-02-03')), default_date=date(2026, 2, 5))
        self.assertEqual(parsed['rows'][0]['date'], date(2026, 2, 3))


class ExcelTests(AttendanceImportTestCase):
    def test_an_xlsx_with_real_date_cells_parses(self):
        parsed = parse_attendance_file(xlsx_upload(
            [[self.alice.employee_id, date(2026, 2, 1), 'present', '']]))
        self.assertEqual(parsed['valid_count'], 1, parsed['rows'])
        self.assertEqual(parsed['rows'][0]['date'], date(2026, 2, 1))

    def test_csv_and_xlsx_agree(self):
        from_csv = self.parse(self.row())
        from_xlsx = parse_attendance_file(xlsx_upload(
            [[self.alice.employee_id, '2026-02-01', 'present', '']]))
        self.assertEqual(from_csv['valid_count'], from_xlsx['valid_count'])
        self.assertEqual(from_csv['rows'][0]['date'], from_xlsx['rows'][0]['date'])


class ActionClassificationTests(AttendanceImportTestCase):
    """The preview must say which rows overwrite an existing mark."""

    def test_a_new_day_is_classified_create(self):
        parsed = self.parse(self.row())
        self.assertEqual(parsed['rows'][0]['action'], 'create')
        self.assertEqual(parsed['create_count'], 1)

    def test_an_existing_day_is_classified_update_and_shows_what_it_replaces(self):
        Attendance.objects.create(
            employee=self.alice, date=date(2026, 2, 1), status='absent')
        parsed = self.parse(self.row(status='present'))
        row = parsed['rows'][0]
        self.assertEqual(row['action'], 'update')
        self.assertEqual(
            row['existing_status'], 'absent',
            'the preview must show what the overwrite replaces, since this is '
            'the only destructive thing the importer does')
        self.assertEqual(parsed['update_count'], 1)


class CommitTests(AttendanceImportTestCase):
    def test_commit_writes_the_valid_rows(self):
        parsed = self.parse(self.row(), self.row(employee=self.bob))
        created, updated, failed, errors = commit_attendance_rows(parsed)
        self.assertEqual((created, updated, failed), (2, 0, 0))
        self.assertEqual(errors, [])
        self.assertEqual(Attendance.objects.count(), 2)

    def test_invalid_rows_are_skipped_and_reported(self):
        parsed = self.parse(self.row(), 'EMP-99999,2026-02-01,present,')
        created, updated, failed, errors = commit_attendance_rows(parsed)
        self.assertEqual((created, updated, failed), (1, 0, 1))
        self.assertEqual(len(errors), 1)
        self.assertIn('Row 3', errors[0])

    def test_re_importing_the_same_file_updates_rather_than_duplicating(self):
        """The whole reason this is not delegated to a ModelForm."""
        first = self.parse(self.row())
        commit_attendance_rows(first)
        second = parse_attendance_file(csv_upload(self.row()))
        created, updated, _, _ = commit_attendance_rows(second)
        self.assertEqual((created, updated), (0, 1))
        self.assertEqual(Attendance.objects.count(), 1)

    def test_a_correction_overwrites_the_status(self):
        commit_attendance_rows(self.parse(self.row(status='absent')))
        commit_attendance_rows(
            parse_attendance_file(csv_upload(self.row(status='present'))))
        record = Attendance.objects.get(employee=self.alice, date=date(2026, 2, 1))
        self.assertEqual(record.status, 'present')

    def test_a_blank_notes_cell_does_not_wipe_an_existing_note(self):
        """A sheet without a notes column must not erase HR's typing."""
        Attendance.objects.create(
            employee=self.alice, date=date(2026, 2, 1), status='present',
            notes='Called in early')
        commit_attendance_rows(self.parse(self.row(notes='')))
        record = Attendance.objects.get(employee=self.alice, date=date(2026, 2, 1))
        self.assertEqual(record.notes, 'Called in early')

    def test_a_supplied_note_does_overwrite(self):
        Attendance.objects.create(
            employee=self.alice, date=date(2026, 2, 1), status='present',
            notes='old')
        commit_attendance_rows(self.parse(self.row(notes='new note')))
        record = Attendance.objects.get(employee=self.alice, date=date(2026, 2, 1))
        self.assertEqual(record.notes, 'new note')


class ImportViewTests(AttendanceImportTestCase):
    """The three-step flow through the real client."""

    def setUp(self):
        super().setUp()
        from django.contrib.auth.models import User
        from core.models import UserProfile
        self.hr_user = User.objects.create_user('imp_hr', 'hr@example.com', 'pass12345')
        UserProfile.objects.create(user=self.hr_user, role='hr')
        self.staff_user = User.objects.create_user('imp_staff', 's@example.com', 'pass12345')
        UserProfile.objects.create(user=self.staff_user, role='staff')

    def upload_as_hr(self, *rows, default_date=''):
        from django.urls import reverse
        self.client.force_login(self.hr_user)
        return self.client.post(
            reverse('hr_attendance_import_upload'),
            {'file': csv_upload(*rows), 'default_date': default_date},
            follow=False)

    def record(self):
        from hr.models import AttendanceImport
        return AttendanceImport.objects.latest('uploaded_at')

    # ── gating ──────────────────────────────────────────────────────────────
    def test_every_route_refuses_an_ordinary_staff_user(self):
        from django.urls import reverse
        self.client.force_login(self.staff_user)
        for name, args in [
            ('hr_attendance_import_upload', []),
            ('hr_attendance_import_template', []),
            ('hr_attendance_import_preview', [1]),
            ('hr_attendance_import_confirm', [1]),
        ]:
            with self.subTest(route=name):
                response = self.client.post(reverse(name, args=args))
                self.assertEqual(response.status_code, 302)
                self.assertIn('/dashboard/', response['Location'])

    def test_hr_may_open_the_upload_page(self):
        from django.urls import reverse
        self.client.force_login(self.hr_user)
        self.assertEqual(
            self.client.get(reverse('hr_attendance_import_upload')).status_code, 200)

    def test_confirm_rejects_a_get(self):
        from django.urls import reverse
        self.upload_as_hr(self.row())
        response = self.client.get(
            reverse('hr_attendance_import_confirm', args=[self.record().pk]))
        self.assertEqual(response.status_code, 405)

    def test_the_template_downloads(self):
        from django.urls import reverse
        self.client.force_login(self.hr_user)
        response = self.client.get(reverse('hr_attendance_import_template'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('employee_id', response.content.decode())

    # ── the flow ────────────────────────────────────────────────────────────
    def test_preview_writes_nothing(self):
        from django.urls import reverse
        self.upload_as_hr(self.row())
        response = self.client.get(
            reverse('hr_attendance_import_preview', args=[self.record().pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Attendance.objects.count(), 0)

    def test_preview_shows_what_an_overwrite_would_replace(self):
        from django.urls import reverse
        Attendance.objects.create(
            employee=self.alice, date=date(2026, 2, 1), status='absent')
        self.upload_as_hr(self.row(status='present'))
        html = self.client.get(
            reverse('hr_attendance_import_preview', args=[self.record().pk]),
        ).content.decode('utf-8', 'replace')
        self.assertIn('Overwrite', html)
        self.assertIn('absent', html)

    def test_confirm_writes_and_records_the_counts(self):
        from django.urls import reverse
        self.upload_as_hr(self.row(), self.row(employee=self.bob))
        record = self.record()
        self.client.post(reverse('hr_attendance_import_confirm', args=[record.pk]))
        record.refresh_from_db()
        self.assertEqual(record.status, 'completed')
        self.assertEqual(record.records_created, 2)
        self.assertEqual(record.records_updated, 0)
        self.assertEqual(Attendance.objects.count(), 2)

    def test_importing_the_same_sheet_twice_updates_rather_than_duplicating(self):
        from django.urls import reverse
        self.upload_as_hr(self.row())
        self.client.post(
            reverse('hr_attendance_import_confirm', args=[self.record().pk]))
        self.upload_as_hr(self.row(status='absent'))
        second = self.record()
        self.client.post(reverse('hr_attendance_import_confirm', args=[second.pk]))
        second.refresh_from_db()
        self.assertEqual(second.records_created, 0)
        self.assertEqual(second.records_updated, 1)
        self.assertEqual(Attendance.objects.count(), 1)
        self.assertEqual(
            Attendance.objects.get().status, 'absent', 'the correction must stick')

    def test_a_completed_import_cannot_be_confirmed_twice(self):
        from django.urls import reverse
        self.upload_as_hr(self.row())
        record = self.record()
        url = reverse('hr_attendance_import_confirm', args=[record.pk])
        self.client.post(url)
        self.client.post(url)
        self.assertEqual(Attendance.objects.count(), 1)

    def test_a_sheet_with_no_valid_rows_is_refused_at_confirm(self):
        from django.urls import reverse
        self.upload_as_hr('EMP-99999,2026-02-01,present,')
        record = self.record()
        self.client.post(reverse('hr_attendance_import_confirm', args=[record.pk]))
        record.refresh_from_db()
        self.assertEqual(Attendance.objects.count(), 0)
        self.assertNotEqual(record.status, 'completed')

    def test_an_unreadable_file_lands_the_record_in_failed(self):
        from django.urls import reverse
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.client.force_login(self.hr_user)
        self.client.post(reverse('hr_attendance_import_upload'), {
            'file': SimpleUploadedFile('bad.csv', b'nothing_useful\nx\n'),
            'default_date': '',
        })
        record = self.record()
        self.client.get(reverse('hr_attendance_import_preview', args=[record.pk]))
        record.refresh_from_db()
        self.assertEqual(record.status, 'failed')
        self.assertIn('employee_id', record.error_log)

    def test_an_audit_row_is_written_with_a_valid_action(self):
        from django.urls import reverse
        from core.models import AuditLog
        self.upload_as_hr(self.row())
        self.client.post(
            reverse('hr_attendance_import_confirm', args=[self.record().pk]))
        logs = AuditLog.objects.filter(model_name='AttendanceImport')
        self.assertTrue(logs.exists())
        allowed = {key for key, _label in AuditLog.ACTION_CHOICES}
        for log in logs:
            self.assertIn(
                log.action, allowed,
                'attendance_create_view writes "bulk_create", which is not a '
                'valid ACTION_CHOICES member — do not propagate that')
