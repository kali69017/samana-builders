"""Bulk attendance import from CSV or Excel.

Three steps — upload, preview, confirm — so nothing is written until HR has
seen exactly which rows will be created, which will **overwrite** an existing
mark, and why any were rejected. That middle category is why the preview is not
optional here: re-marking a day is legitimate and expected, so the importer
cannot simply refuse collisions, and silently overwriting a manually entered
day would be worse than refusing.

The uploaded file is persisted on the ``AttendanceImport`` row between steps
(rather than held in the session) so the preview can be re-rendered or
revisited, and so the import leaves a permanent record.

Its own module for the same reason as ``core/views_plot_import.py``:
``hr/views.py`` is already long.
"""
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_POST

from core.models import AuditLog
from core.permissions import hr_required

from .forms import AttendanceImportForm
from .importers import (
    ATTENDANCE_COLUMNS, AttendanceImportError, commit_attendance_rows,
    parse_attendance_file, template_csv,
)
from .models import AttendanceImport


def _log(request, action, model, object_id, description):
    # `action` must be a member of AuditLog.ACTION_CHOICES. Note
    # `attendance_create_view` writes 'bulk_create', which is NOT in that list;
    # do not copy it.
    AuditLog.objects.create(
        user=request.user, action=action, model_name=model,
        object_id=str(object_id), description=description,
        ip_address=request.META.get('REMOTE_ADDR'),
    )


@login_required
@hr_required
def attendance_import_template_view(request):
    """Download the header + sample-row CSV template."""
    response = HttpResponse(template_csv(), content_type='text/csv')
    response['Content-Disposition'] = (
        'attachment; filename="attendance_import_template.csv"')
    return response


@login_required
@hr_required
def attendance_import_upload_view(request):
    """Step 1 — upload a sheet, go to the preview."""
    if request.method == 'POST':
        form = AttendanceImportForm(request.POST, request.FILES)
        if form.is_valid():
            record = AttendanceImport.objects.create(
                file=form.cleaned_data['file'],
                default_date=form.cleaned_data.get('default_date'),
                uploaded_by=request.user,
                status='pending',
            )
            _log(request, 'create', 'AttendanceImport', record.pk,
                 'Uploaded an attendance sheet')
            return redirect('hr_attendance_import_preview', pk=record.pk)
    else:
        form = AttendanceImportForm()
    return render(request, 'hr/attendance_import_upload.html', {
        'form': form,
        'columns': ATTENDANCE_COLUMNS,
        'recent': AttendanceImport.objects.select_related('uploaded_by')[:10],
    })


def _parse_or_fail(request, record):
    """Parse the stored file, recording a file-level failure on the record."""
    try:
        with record.file.open('rb') as handle:
            return parse_attendance_file(handle, default_date=record.default_date)
    except AttendanceImportError as exc:
        record.status = 'failed'
        record.error_log = str(exc)
        record.save(update_fields=['status', 'error_log'])
        messages.error(request, str(exc))
        return None


@login_required
@hr_required
def attendance_import_preview_view(request, pk):
    """Step 2 — show what will be created, what will be overwritten, what failed."""
    record = get_object_or_404(AttendanceImport, pk=pk)
    if record.status == 'completed':
        messages.info(
            request,
            f'This sheet was already imported on {record.uploaded_at:%d %b %Y} — '
            f'{record.records_created} created, {record.records_updated} updated.')
        return redirect('hr_attendance')

    parsed = _parse_or_fail(request, record)
    if parsed is None:
        return redirect('hr_attendance_import_upload')

    return render(request, 'hr/attendance_import_preview.html', {
        'record': record,
        'parsed': parsed,
    })


@login_required
@hr_required
@require_POST
def attendance_import_confirm_view(request, pk):
    """Step 3 — write the valid rows, atomically."""
    record = get_object_or_404(AttendanceImport, pk=pk)
    if record.status == 'completed':
        messages.info(request, 'This sheet has already been imported.')
        return redirect('hr_attendance')

    parsed = _parse_or_fail(request, record)
    if parsed is None:
        return redirect('hr_attendance_import_upload')

    if parsed['valid_count'] == 0:
        messages.error(
            request, 'Nothing to import — every row in this sheet was rejected.')
        return redirect('hr_attendance_import_preview', pk=record.pk)

    created, updated, failed, errors = commit_attendance_rows(parsed)
    record.status = 'completed'
    record.records_created = created
    record.records_updated = updated
    record.rows_failed = failed
    record.error_log = '\n'.join(errors)
    record.save(update_fields=['status', 'records_created', 'records_updated',
                               'rows_failed', 'error_log'])

    _log(request, 'create', 'AttendanceImport', record.pk,
         f'Imported attendance: {created} created, {updated} updated, {failed} rejected')
    summary = f'{created} attendance record(s) created, {updated} updated.'
    if failed:
        summary += f' {failed} row(s) were rejected — see the import log.'
    messages.success(request, summary)
    return redirect('hr_attendance')
