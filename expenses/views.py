from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.contrib import messages
from django.db.models import Count, Q, Sum
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from datetime import date

from core.models import AuditLog
from core.permissions import finance_or_above
from payments.models import Payment
from properties.models import Project
from .models import Expense
from .forms import ExpenseForm


def _expense_log(request, action, expense, extra=''):
    AuditLog.objects.create(
        user=request.user,
        action=action,
        model_name='Expense',
        object_id=str(expense.pk),
        description=f"{action} expense of {expense.amount} for {expense.project.name} on {expense.expense_date}{extra}",
    )


@login_required
@finance_or_above
def expenses_view(request):
    expenses = Expense.objects.select_related('project', 'created_by').all()

    # Money that was asked for and refused is not money spent. A rejected
    # expense keeps its row — it is the record of what was turned down, by
    # whom and when — but it must not reach any of the figures below, and it
    # used to reach all of them: reject a 5,000 expense and "Total Expenses"
    # still read 5,000 higher, which is how this was reported.
    #
    # The ledger was never wrong. Rejecting posts no voucher, so Financial
    # Reports and the Trial Balance already excluded it; only this page's own
    # arithmetic disagreed with them.
    counted = expenses.exclude(status='rejected')

    # The stat cards, the per-type breakdown and the per-project table all
    # describe the whole book and are deliberately computed off the *unfiltered*
    # queryset — searching for one vendor must not make "Total Expenses" read as
    # that vendor's total. Only the table below is filtered. Same split as
    # `core.views.customers_view`, which this search is modelled on.
    total_expenses = counted.aggregate(total=Sum('amount'))['total'] or 0
    expense_count = counted.count()

    month_start = timezone.localdate().replace(day=1)
    month_expenses = counted.filter(expense_date__gte=month_start).aggregate(t=Sum('amount'))['t'] or 0

    by_type = []
    for t_key, t_label in Expense.EXPENSE_TYPES:
        agg = counted.filter(expense_type=t_key).aggregate(total=Sum('amount'), count=Count('id'))
        by_type.append({
            'key': t_key,
            'label': t_label,
            'total': agg['total'] or 0,
            'count': agg['count'] or 0,
        })

    project_rows = []
    project_names = []
    rev_data = []
    exp_data = []
    for project in Project.objects.exclude(status='inactive').order_by('name'):
        revenue = Payment.objects.filter(
            status='verified', booking__plot__project=project,
        ).aggregate(t=Sum('amount'))['t'] or 0
        # Same rule: a refused expense must not make a project look less
        # profitable than it is, here or in the chart built from these rows.
        spend = project.expenses.exclude(status='rejected').aggregate(
            t=Sum('amount'))['t'] or 0
        project_rows.append({
            'project': project,
            'revenue': revenue,
            'expenses': spend,
            'net': revenue - spend,
        })
        project_names.append(project.name)
        rev_data.append(float(revenue))
        exp_data.append(float(spend))

    search = request.GET.get('search', '')
    expense_type = request.GET.get('expense_type', '')
    rows = expenses
    if search:
        rows = rows.filter(
            Q(description__icontains=search)
            | Q(paid_to__icontains=search)
            | Q(payment_reference__icontains=search)
            | Q(project__name__icontains=search)
        )
    if expense_type:
        rows = rows.filter(expense_type=expense_type)

    return render(request, 'expenses.html', {
        'expenses': rows,
        'search': search,
        'expense_type': expense_type,
        'expense_types': Expense.EXPENSE_TYPES,
        'result_count': rows.count() if (search or expense_type) else None,
        'total_expenses': total_expenses,
        'expense_count': expense_count,
        'month_expenses': month_expenses,
        'by_type': by_type,
        'project_rows': project_rows,
        'project_names': project_names,
        'rev_data': rev_data,
        'exp_data': exp_data,
    })


@login_required
@finance_or_above
def expense_create_view(request):
    if request.method == 'POST':
        form = ExpenseForm(request.POST, request.FILES)
        if form.is_valid():
            expense = form.save(commit=False)
            expense.created_by = request.user
            expense.status = 'pending'
            expense.save()
            _expense_log(request, 'create', expense)
            messages.success(request, 'Expense recorded successfully. It is now Pending Approval.')
            return redirect('expenses')
    else:
        form = ExpenseForm()

    return render(request, 'expense_form.html', {'form': form, 'title': 'Add Expense', 'mode': 'add'})


@login_required
@finance_or_above
def expense_edit_view(request, pk):
    expense = get_object_or_404(Expense, pk=pk)
    if expense.status in ('approved', 'paid'):
        messages.error(request, 'An approved/paid expense can no longer be edited.')
        return redirect('expense_detail', pk=expense.pk)
    if request.method == 'POST':
        form = ExpenseForm(request.POST, request.FILES, instance=expense)
        if form.is_valid():
            form.save()
            _expense_log(request, 'update', expense)
            messages.success(request, 'Expense updated successfully!')
            return redirect('expenses')
    else:
        form = ExpenseForm(instance=expense)

    return render(request, 'expense_form.html', {'form': form, 'title': 'Edit Expense', 'expense': expense, 'mode': 'edit'})


@login_required
@finance_or_above
@require_POST
def expense_approve_view(request, pk):
    expense = get_object_or_404(Expense, pk=pk)
    if expense.status in ('paid', 'rejected'):
        messages.error(
            request,
            'This expense is already %s and cannot be approved.' % expense.get_status_display(),
        )
        return redirect('expense_detail', pk=expense.pk)
    from django.utils import timezone
    expense.status = 'approved'
    expense.approved_by = request.user
    expense.approved_at = timezone.now()
    expense.save()
    # Post to the final ledger exactly once (idempotent update_or_create).
    expense.post_to_ledger(user=request.user)
    _expense_log(request, 'verify', expense)
    messages.success(
        request,
        f'Expense approved. Posted to Financial Ledger ({expense.amount}).',
    )
    return redirect('expenses')


@login_required
@finance_or_above
@require_POST
def expense_mark_paid_view(request, pk):
    expense = get_object_or_404(Expense, pk=pk)
    if expense.status == 'rejected':
        messages.error(request, 'A rejected expense cannot be marked paid.')
        return redirect('expense_detail', pk=expense.pk)

    was_pending = expense.status == 'pending'
    expense.status = 'paid'
    if was_pending and not expense.approved_by:
        # Payment without a prior explicit approval: treat this action as
        # approval + payment in one step.
        from django.utils import timezone
        expense.approved_by = request.user
        expense.approved_at = timezone.now()
    expense.save()

    # Idempotent: update_or_create keyed on (Expense, pk) — never duplicates
    # the ledger entry, whether or not it was already posted at approval time.
    expense.post_to_ledger(user=request.user)
    _expense_log(request, 'update', expense, ' (marked PAID, posted to ledger)')
    messages.success(request, 'Expense marked as Paid and posted to the Financial Ledger.')
    return redirect('expenses')


@login_required
@finance_or_above
@require_POST
def expense_reject_view(request, pk):
    expense = get_object_or_404(Expense, pk=pk)
    if expense.status == 'paid':
        messages.error(request, 'A paid expense cannot be rejected.')
        return redirect('expense_detail', pk=expense.pk)
    expense.status = 'rejected'
    expense.save()
    _expense_log(request, 'reject', expense)
    messages.success(request, 'Expense rejected.')
    return redirect('expenses')


@login_required
@finance_or_above
def expense_detail_view(request, pk):
    expense = get_object_or_404(
        Expense.objects.select_related('project', 'created_by', 'approved_by'),
        pk=pk,
    )
    return render(request, 'expense_detail.html', {'expense': expense})


@login_required
@finance_or_above
def expense_delete_view(request, pk):
    expense = get_object_or_404(Expense, pk=pk)
    if request.method == 'POST':
        amt = expense.amount
        project = expense.project.name
        try:
            expense.delete()
        except Exception as exc:
            messages.error(request, str(exc))
            return redirect('expense_detail', pk=expense.pk)
        AuditLog.objects.create(
            user=request.user, action='delete', model_name='Expense',
            object_id=str(pk),
            description=f"Deleted expense of {amt} for {project}",
        )
        messages.success(request, 'Expense deleted successfully!')
        return redirect('expenses')

    return render(request, 'confirm_delete.html', {
        'object': expense,
        'title': 'Delete Expense',
        'cancel_url': 'expenses',
    })