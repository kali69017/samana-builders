"""Bulk attendance import from a CSV or Excel sheet.

Mirrors `properties.importers`: parsing writes nothing, the caller previews a
per-row verdict, and only an explicit confirm commits. The spreadsheet reading
itself lives in `core.spreadsheets` so CSV and `.xlsx` behave identically here
and in the plot importer.

**What this checks that the model cannot**, and therefore why the validation is
not simply delegated to a form:

* `AttendanceForm` is a `ModelForm`, so `_post_clean` runs `validate_unique`
  against `Attendance.Meta.unique_together = ['employee', 'date']`. Re-importing
  a corrected sheet — the single most common reason to use this feature — would
  mark **every** row invalid. So rows are validated against the *model* with
  `validate_unique=False`, which still inherits the status choice list and any
  future `Attendance.clean()`.
* resolving `employee_id` to an `Employee` needs one batch-wide map, not a
  per-row query;
* an in-batch duplicate `(employee, date)` is invisible to a form, which only
  ever sees one row;
* whether a row will create or overwrite is a cross-row question, and the answer
  has to be shown *before* the user confirms — overwriting a manually marked day
  is the only destructive thing this importer does.
"""
from datetime import date as date_cls
from datetime import datetime

from django.utils import timezone

from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Attendance, Employee

#: `employee_id` and `date` carry the row; `status` defaults; `notes` is free text.
#: `check_in`/`check_out` are deliberately absent — migration
#: `0003_remove_attendance_check_in_and_more` removed them from the model.
ATTENDANCE_COLUMNS = ['employee_id', 'date', 'status', 'notes']
REQUIRED_COLUMNS = ('employee_id',)

#: One month x 100 employees is ~3,100 rows, so the plot importer's 2,000 is
#: too low to be useful here.
MAX_ROWS = 10000

#: Employees who may be marked. Mirrors `attendance_create_view`, which offers
#: only active and on-leave staff.
MARKABLE_EMPLOYEE_STATUSES = ('active', 'on_leave')

VALID_STATUSES = {key for key, _label in Attendance.STATUS_CHOICES}

#: A biometric device or a payroll bureau exports its own vocabulary.
STATUS_ALIASES = {
    'p': 'present', 'a': 'absent', 'l': 'leave', 'h': 'holiday',
    'hd': 'half_day', 'half day': 'half_day', 'half-day': 'half_day',
    'halfday': 'half_day', 'present': 'present', 'absent': 'absent',
    'leave': 'leave', 'holiday': 'holiday', 'half_day': 'half_day',
    'off': 'holiday', 'wfh': 'present',
}


class AttendanceImportError(Exception):
    """The file as a whole is unusable; row problems are reported per row."""


def template_csv():
    """The header plus one sample row, for the Download Template link."""
    import csv
    import io
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(ATTENDANCE_COLUMNS)
    writer.writerow(['EMP-00001', '2026-02-01', 'present', 'On site'])
    return buffer.getvalue()


def _norm(value):
    return (value or '').strip()


def _parse_date(raw, default_date, errors):
    """ISO only, deliberately.

    `03/04/2026` is 3 April or 4 March depending on where the sheet was made,
    and an attendance file silently shifted by nine months is the worst failure
    this importer could have. Excel date cells arrive already ISO-formatted via
    `core.spreadsheets`, so the common case needs no typing discipline at all.
    """
    text = _norm(raw)
    if not text:
        if default_date:
            return default_date
        errors.append('date: required (or set a default date for the whole file).')
        return None
    try:
        return date_cls.fromisoformat(text[:10])
    except ValueError:
        errors.append(
            f'date: "{text}" is not YYYY-MM-DD. Format the column as a date, '
            f'or type dates as 2026-02-01.')
        return None


def _parse_status(raw, errors):
    text = _norm(raw).lower()
    if not text:
        return 'present'
    resolved = STATUS_ALIASES.get(text, text)
    if resolved not in VALID_STATUSES:
        errors.append(
            f'status: "{raw}" is not one of {", ".join(sorted(VALID_STATUSES))}.')
        return None
    return resolved


def parse_attendance_file(upload, default_date=None):
    """Validate every row. Writes nothing.

    Returns ``{'rows': [...], 'valid_count': int, 'create_count': int,
    'update_count': int}`` where each row carries its source line, the resolved
    employee, and either an error list or the action it will take.
    """
    from core.spreadsheets import SpreadsheetError, read_table

    try:
        _, raw_rows = read_table(
            upload, required_columns=REQUIRED_COLUMNS, max_rows=MAX_ROWS)
    except SpreadsheetError as exc:
        raise AttendanceImportError(str(exc)) from exc

    # One query for the whole batch, like parse_plot_csv's phase prefetch.
    employees = {
        emp.employee_id.upper(): emp
        for emp in Employee.objects.select_related('department').all()
    }

    rows = []
    seen_keys = set()
    for row in raw_rows:
        raw = row.values
        errors = []

        code = _norm(raw.get('employee_id')).upper()
        employee = None
        if not code:
            errors.append('employee_id: required.')
        else:
            employee = employees.get(code)
            if employee is None:
                errors.append(f'employee_id: no employee with code "{code}".')
            elif employee.status not in MARKABLE_EMPLOYEE_STATUSES:
                errors.append(
                    f'employee_id: {code} is {employee.get_status_display()} '
                    f'and cannot be marked.')

        att_date = _parse_date(raw.get('date'), default_date, errors)
        status = _parse_status(raw.get('status'), errors)
        notes = _norm(raw.get('notes'))

        if employee and att_date:
            # `timezone.localdate()`, not `date_cls.today()`. The container
            # clock is UTC and the business runs Asia/Karachi, so for the first
            # five hours of each local day `today()` is still yesterday — and
            # an attendance row for the current day would be rejected as "in
            # the future" by an importer run first thing in the morning, which
            # is exactly when attendance gets imported.
            if att_date > timezone.localdate():
                errors.append(f'date: {att_date} is in the future.')
            if employee.joining_date and att_date < employee.joining_date:
                errors.append(
                    f'date: {att_date} is before {code} joined '
                    f'({employee.joining_date}).')
            key = (employee.pk, att_date)
            if key in seen_keys:
                errors.append(
                    f'Duplicate: this file already has a row for {code} on {att_date}.')
            seen_keys.add(key)

        if not errors and employee and att_date and status:
            # Inherit the model's own field validation — notably the status
            # choice list — without its uniqueness check, which would reject
            # exactly the re-import case this feature exists for.
            record = Attendance(
                employee=employee, date=att_date, status=status, notes=notes)
            try:
                record.full_clean(exclude=['employee'], validate_unique=False)
            except ValidationError as exc:
                for field, messages in getattr(exc, 'message_dict', {}).items():
                    errors.extend(f'{field}: {m}' for m in messages)

        rows.append({
            'row_number': row.number,
            'employee_id': code,
            'employee': employee,
            'date': att_date,
            'status': status,
            'notes': notes,
            'errors': errors,
            'valid': not errors,
            'action': None,
            'existing_status': None,
        })

    _classify_actions(rows)
    return {
        'rows': rows,
        'valid_count': sum(1 for r in rows if r['valid']),
        'invalid_count': sum(1 for r in rows if not r['valid']),
        'create_count': sum(1 for r in rows if r['action'] == 'create'),
        'update_count': sum(1 for r in rows if r['action'] == 'update'),
    }


def _classify_actions(rows):
    """Mark each valid row create-or-update, in one query.

    Overwriting a manual mark is the only destructive thing this importer does,
    so the preview has to say so before the user confirms rather than after.
    """
    valid = [r for r in rows if r['valid']]
    if not valid:
        return
    existing = {
        (emp_pk, day): status
        for emp_pk, day, status in Attendance.objects.filter(
            employee_id__in={r['employee'].pk for r in valid},
            date__in={r['date'] for r in valid},
        ).values_list('employee_id', 'date', 'status')
    }
    for row in valid:
        key = (row['employee'].pk, row['date'])
        if key in existing:
            row['action'] = 'update'
            row['existing_status'] = existing[key]
        else:
            row['action'] = 'create'


@transaction.atomic
def commit_attendance_rows(parsed):
    """Write the valid rows. Atomic: a mid-batch failure writes nothing."""
    created = updated = 0
    for row in parsed['rows']:
        if not row['valid']:
            continue
        defaults = {'status': row['status']}
        # Only overwrite notes when the sheet actually supplied some. A file
        # without a notes column would otherwise silently wipe notes HR typed
        # in by hand.
        if row['notes']:
            defaults['notes'] = row['notes']
        _, was_created = Attendance.objects.update_or_create(
            employee=row['employee'], date=row['date'], defaults=defaults)
        if was_created:
            created += 1
        else:
            updated += 1
    failed = sum(1 for r in parsed['rows'] if not r['valid'])
    errors = [
        f"Row {r['row_number']}: {'; '.join(r['errors'])}"
        for r in parsed['rows'] if not r['valid']
    ]
    return created, updated, failed, errors
