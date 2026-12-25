"""Bulk plot-inventory import from CSV.

Three steps — upload, preview, confirm — so nothing is written until the user
has seen exactly what will be created and what was rejected. The uploaded file
is persisted on the ``PlotImport`` row between steps (rather than held in the
session) so the preview can be re-rendered, shared or revisited, and so the
import leaves a permanent record of what was loaded and when.

Lives here, not in ``properties/views.py``, because every ERP property page is
routed to ``core`` — see the module note in CLAUDE.md. Split into its own file
for the same reason as ``core/views_crm.py``: ``core/views.py`` is already long.
"""
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_POST

from properties.forms import PlotImportForm
from properties.importers import (
    CSV_COLUMNS, PlotImportError, commit_plot_rows, parse_plot_csv, template_csv,
)
from properties.models import PlotImport

from .models import AuditLog
from .permissions import management_or_above


def _log(request, action, model, object_id, description):
    AuditLog.objects.create(
        user=request.user, action=action, model_name=model,
        object_id=str(object_id), description=description,
        ip_address=request.META.get('REMOTE_ADDR'),
    )


@login_required
@management_or_above
def plot_import_template_view(request):
    """Download the header + sample-row CSV template."""
    response = HttpResponse(template_csv(), content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="plot_import_template.csv"'
    return response


@login_required
@management_or_above
def plot_import_upload_view(request):
    """Step 1 — choose a project, upload a CSV, go to the preview."""
    if request.method == 'POST':
        form = PlotImportForm(request.POST, request.FILES)
        if form.is_valid():
            record = PlotImport.objects.create(
                project=form.cleaned_data['project'],
                file=form.cleaned_data['file'],
                uploaded_by=request.user,
                status='pending',
            )
            _log(request, 'create', 'PlotImport', record.pk,
                 f'Uploaded plot inventory file for {record.project.name}')
            return redirect('plot_import_preview', pk=record.pk)
    else:
        form = PlotImportForm()
    return render(request, 'plot_import_upload.html', {
        'form': form,
        'columns': CSV_COLUMNS,
        'recent': PlotImport.objects.select_related('project', 'uploaded_by')
                                    .order_by('-uploaded_at')[:10],
    })


def _parse_or_fail(request, record):
    """Parse the stored file, reporting a file-level failure on the record."""
    try:
        with record.file.open('rb') as handle:
            return parse_plot_csv(handle, record.project)
    except PlotImportError as exc:
        record.status = 'failed'
        record.error_log = str(exc)
        record.save(update_fields=['status', 'error_log'])
        messages.error(request, str(exc))
        return None


@login_required
@management_or_above
def plot_import_preview_view(request, pk):
    """Step 2 — show what would be created, and why each rejected row failed."""
    record = get_object_or_404(
        PlotImport.objects.select_related('project'), pk=pk)
    if record.status == 'completed':
        messages.info(
            request,
            f'This file was already imported on '
            f'{record.uploaded_at:%d %b %Y} — {record.plots_created} plot(s) created.')
        return redirect('properties')

    parsed = _parse_or_fail(request, record)
    if parsed is None:
        return redirect('plot_import_upload')

    return render(request, 'plot_import_preview.html', {
        'record': record,
        'parsed': parsed,
    })


@login_required
@management_or_above
@require_POST
def plot_import_confirm_view(request, pk):
    """Step 3 — create the valid rows, atomically."""
    record = get_object_or_404(
        PlotImport.objects.select_related('project'), pk=pk)
    if record.status == 'completed':
        messages.info(request, 'This file has already been imported.')
        return redirect('properties')

    parsed = _parse_or_fail(request, record)
    if parsed is None:
        return redirect('plot_import_upload')

    if not parsed['valid_count']:
        messages.error(request, 'There are no valid rows to import. Fix the file and re-upload.')
        return redirect('plot_import_preview', pk=record.pk)

    record.status = 'processing'
    record.save(update_fields=['status'])
    try:
        created, failed, _ = commit_plot_rows(parsed, record.project, request.user)
    except PlotImportError as exc:
        record.status = 'failed'
        record.error_log = str(exc)
        record.plots_created = 0
        record.plots_failed = parsed['total_count']
        record.save(update_fields=['status', 'error_log', 'plots_created', 'plots_failed'])
        messages.error(request, str(exc))
        return redirect('plot_import_preview', pk=record.pk)

    record.status = 'completed'
    record.plots_created = created
    record.plots_failed = failed
    record.error_log = '\n'.join(
        f'Row {row["row_number"]} ({row["plot_number"]}): {"; ".join(row["errors"])}'
        for row in parsed['rows'] if not row['ok']
    )
    record.save(update_fields=['status', 'plots_created', 'plots_failed', 'error_log'])

    _log(request, 'create', 'PlotImport', record.pk,
         f'Imported {created} plot(s) into {record.project.name} '
         f'({failed} row(s) skipped)')
    if failed:
        messages.success(
            request,
            f'{created} plot(s) created. {failed} row(s) were skipped — '
            'see the import record for the reasons.')
    else:
        messages.success(request, f'{created} plot(s) created.')
    return redirect('properties')
