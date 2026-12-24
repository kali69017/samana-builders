"""Gated download for uploads that are not publicly served.

Employee documents are CNIC scans, contracts and certificates. They used to sit
under `MEDIA_ROOT`, which Caddy serves directly with `file_server` — so the
upload *form* was `@hr_required` while the resulting *file* was downloadable by
anyone who had or guessed the URL, with no login at all (finding F31b).

They now live on `PROTECTED_MEDIA_ROOT`, which Caddy has no route to, and this
view is the only way in.

Two access rules, deliberately different from a plain role gate:

* HR/payroll staff may fetch any employee's documents — that is their job;
* an employee may fetch **their own**, which is the self-service counterpart of
  `my_payslips` and means HR no longer has to email people their own paperwork.

Anyone else gets a 404, not a 403: a 403 would confirm that a document with
that id exists, which on an identity document is itself worth withholding.
"""
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404

from core.capabilities import has_capability


@login_required
def employee_document_download_view(request, pk):
    from hr.models import EmployeeDocument

    document = get_object_or_404(
        EmployeeDocument.objects.select_related('employee'), pk=pk)

    is_hr = has_capability(request, 'employees.view')
    employee = getattr(request.user, 'employee', None)
    is_owner = employee is not None and employee.pk == document.employee_id
    if not (is_hr or is_owner):
        raise Http404

    try:
        handle = document.file.open('rb')
    except (FileNotFoundError, ValueError):
        # The row outlived its file — a restored database without its volume,
        # or a file moved by hand. A 404 is the honest answer.
        raise Http404
    return FileResponse(handle, as_attachment=True, filename=document.filename)


@login_required
def expense_receipt_download_view(request, pk):
    """The same treatment for expense receipts (finding EXP-SEC-06).

    `Expense.receipt_attachment` holds vendor invoices and payment proofs and
    sat under `MEDIA_ROOT` too, so an anonymous request for its `/media/...`
    URL returned 200 — Caddy's `handle /media/*` answers before Django, so no
    decorator could have helped while the bytes lived there.

    Access is `expenses.view` (FINANCE_ROLES: super_admin, admin, management,
    accounts) — exactly the set that can already open the expense pages, so
    this grants nothing new; it only stops the file being readable *without*
    that. Unlike employee documents there is no owner rule: a vendor invoice
    has no employee counterpart.

    404 rather than 403, matching the view above and for the same reason — a
    403 confirms the record exists.
    """
    from pathlib import Path

    from expenses.models import Expense

    expense = get_object_or_404(Expense, pk=pk)

    if not has_capability(request, 'expenses.view'):
        raise Http404

    attachment = expense.receipt_attachment
    if not attachment:
        raise Http404

    try:
        handle = attachment.open('rb')
    except (FileNotFoundError, ValueError):
        raise Http404
    return FileResponse(handle, as_attachment=True,
                        filename=Path(attachment.name).name)
