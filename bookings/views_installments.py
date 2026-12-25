"""Installment plan management views.

Provides visibility and manual control over installment schedules: list plans,
drill into a plan, mark an installment paid, reschedule a due date, and create,
edit or delete a plan and its individual installments by hand.
"""
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum, Count, Q
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_POST
from django.utils import timezone

from core.models import AuditLog
from core.permissions import management_or_above, finance_or_above
from .forms import (
    InstallmentForm, InstallmentPlanForm, InstallmentPlanTemplateForm,
    PlanRestructureForm,
)
from .models import InstallmentPlan, Installment, InstallmentReschedule, InstallmentPlanTemplate
from .restructure import restructure_from_template, restructure_plan


def _log(request, action, model, object_id, description):
    AuditLog.objects.create(
        user=request.user, action=action, model_name=model,
        object_id=str(object_id), description=description,
        ip_address=request.META.get('REMOTE_ADDR'),
    )


@login_required
@finance_or_above
def installment_plans_view(request):
    plans = InstallmentPlan.objects.select_related(
        'booking', 'booking__customer', 'booking__plot', 'booking__plot__project'
    ).all()

    search = request.GET.get('search', '').strip()
    if search:
        plans = plans.filter(
            Q(booking__booking_id__icontains=search) |
            Q(booking__customer__first_name__icontains=search) |
            Q(booking__customer__last_name__icontains=search)
        )

    for plan in plans:
        plan.paid_count = plan.installments.filter(status='paid').count()
        plan.overdue_count = plan.installments.filter(status='overdue').count()

    # Available plan templates (the preset schedules shown in dropdowns)
    templates = InstallmentPlanTemplate.objects.select_related('project').all()

    context = {
        'plans': plans,
        'search': search,
        'templates': templates,
        'total_count': InstallmentPlan.objects.count(),
        'active_count': InstallmentPlan.objects.filter(is_active=True).count(),
    }
    return render(request, 'installment_plans.html', context)


@login_required
@finance_or_above
def installment_plan_detail_view(request, pk):
    plan = get_object_or_404(
        InstallmentPlan.objects.select_related(
            'booking', 'booking__customer', 'booking__plot', 'booking__plot__project', 'template'
        ),
        pk=pk,
    )
    installments = plan.installments.select_related('plan').all().order_by('installment_number')
    reschedules = plan.reschedules.select_related(
        'installment', 'approved_by').all()

    total_amount = sum((i.amount + i.late_fee for i in installments), 0)
    total_paid = sum((i.paid_amount for i in installments), 0)

    # Only this project's live templates can be applied to this plan.
    applicable_templates = InstallmentPlanTemplate.objects.filter(
        project=plan.booking.plot.project, is_active=True)

    return render(request, 'installment_plan_detail.html', {
        'plan': plan,
        'installments': installments,
        'reschedules': reschedules,
        'total_amount': total_amount,
        'total_paid': total_paid,
        'applicable_templates': applicable_templates,
        'remaining_balance': plan.booking.remaining_balance,
        'reschedule_reasons': InstallmentReschedule.REASONS,
    })


@login_required
@finance_or_above
def installment_mark_paid_view(request, pk):
    """Record a pending payment for an installment.

    The installment becomes paid only when that payment is verified.
    """
    installment = get_object_or_404(Installment.objects.select_related('plan__booking'), pk=pk)
    booking = installment.plan.booking

    if request.method == 'POST':
        with transaction.atomic():
            installment = Installment.objects.select_for_update().get(pk=installment.pk)
            if installment.payments.filter(
                    status__in=['pending', 'under_clearing']).exists():
                messages.error(
                    request,
                    'A payment for this installment is already pending verification.',
                )
                return redirect('installment_plan_detail', pk=installment.plan_id)
            from finance.accounting import cash_bank_head
            from payments.models import Payment
            remaining = installment.remaining_amount
            if remaining <= 0:
                messages.error(request, 'This installment has no remaining amount.')
                return redirect('installment_plan_detail', pk=installment.plan_id)
            payment = Payment.objects.create(
                booking=booking,
                installment=installment,
                received_into=cash_bank_head('cash'),
                amount=remaining,
                payment_date=timezone.localdate(),
                payment_method='cash',
                payment_type='installment',
                status='pending',
                created_by=request.user,
                notes='Installment payment recorded, pending verification',
            )

        _log(request, 'update', 'Installment', pk,
             f'Recorded pending payment {payment.payment_id} for installment '
             f'{installment.installment_number} of {booking.booking_id}')
        messages.success(
            request,
            f'Payment {payment.payment_id} recorded for installment '
            f'#{installment.installment_number} and is pending verification.',
        )
    return redirect('installment_plan_detail', pk=installment.plan_id)


@login_required
@finance_or_above
def installment_reschedule_view(request, pk):
    installment = get_object_or_404(Installment.objects.select_related('plan'), pk=pk)

    if request.method == 'POST':
        new_due_date = request.POST.get('new_due_date', '')
        reason = request.POST.get('reason', 'customer_request')
        valid_reasons = dict(InstallmentReschedule.REASONS)
        if reason not in valid_reasons:
            reason = 'customer_request'

        if not new_due_date:
            messages.error(request, 'A new due date is required.')
            return redirect('installment_plan_detail', pk=installment.plan_id)
        if installment.status == 'paid':
            # Moving a settled row's due date rewrites history for no effect.
            messages.error(
                request,
                f'Installment #{installment.installment_number} is already paid '
                f'— there is nothing to reschedule.')
            return redirect('installment_plan_detail', pk=installment.plan_id)

        original = installment.due_date
        with transaction.atomic():
            installment.due_date = new_due_date
            if installment.status == 'overdue':
                installment.status = 'pending'
            installment.save()

            InstallmentReschedule.objects.create(
                plan=installment.plan,
                installment=installment,
                original_due_date=original,
                new_due_date=new_due_date,
                reason=reason,
                notes=(request.POST.get('notes') or '').strip(),
                approved_by=request.user,
            )
            # A hand-moved date can put the numbers out of due-date order, and
            # must stop recalculate() respreading the amounts.
            installment.plan.renumber()
            installment.plan.mark_manually_edited()

        _log(request, 'update', 'Installment', pk,
             f'Rescheduled installment {installment.installment_number} from {original} to {new_due_date}')
        messages.success(request, f'Installment #{installment.installment_number} rescheduled.')
    return redirect('installment_plan_detail', pk=installment.plan_id)


# ─── MANUAL PLAN & INSTALLMENT CRUD ──────────────────────────────────────────
# Installments are never posted to the ledger, and Booking.advance_paid /
# remaining_balance / payment_progress all derive from Payment and Refund rows —
# so editing a schedule has no accounting effect. The real risk is orphaning a
# verified payment (Payment.installment is SET_NULL), which the guards below
# refuse outright rather than allow silently.

@login_required
@finance_or_above
def installment_plan_create_view(request, booking_pk):
    """Create a schedule by hand for a booking that has none."""
    from bookings.models import Booking
    booking = get_object_or_404(Booking, pk=booking_pk)
    if hasattr(booking, 'installment_plan'):
        messages.info(request, 'This booking already has an installment plan.')
        return redirect('installment_plan_detail', pk=booking.installment_plan.pk)

    if request.method == 'POST':
        form = InstallmentPlanForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                plan = form.save(commit=False)
                plan.booking = booking
                # Hand-built from the start, so recalculate() must not respread
                # the amounts on the next payment.
                plan.is_manually_edited = True
                plan.save()
                if form.cleaned_data.get('generate_now'):
                    plan.auto_generate()
                    plan.renumber()
            _log(request, 'create', 'InstallmentPlan', plan.pk,
                 f'Created a manual installment plan for {booking.booking_id} '
                 f'({plan.total_installments} x {plan.installment_amount})')
            messages.success(request, 'Installment plan created.')
            return redirect('installment_plan_detail', pk=plan.pk)
    else:
        form = InstallmentPlanForm(initial={
            'start_date': booking.booking_date,
            'down_payment_amount': booking.advance_paid,
        })
    return render(request, 'installment_plan_form.html', {
        'form': form, 'booking': booking,
        'title': f'New Installment Plan - {booking.booking_id}',
    })


@login_required
@finance_or_above
def installment_plan_edit_view(request, pk):
    """Edit a plan's terms. Leaves the existing installment rows alone."""
    plan = get_object_or_404(
        InstallmentPlan.objects.select_related('booking'), pk=pk)
    if request.method == 'POST':
        form = InstallmentPlanForm(request.POST, instance=plan)
        if form.is_valid():
            with transaction.atomic():
                plan = form.save(commit=False)
                plan.is_manually_edited = True
                plan.save()
            _log(request, 'update', 'InstallmentPlan', plan.pk,
                 f'Edited the installment plan for {plan.booking.booking_id}')
            messages.success(
                request,
                'Installment plan updated. The existing installments were left '
                'as they are — use Regenerate to rebuild the schedule from '
                'these terms.')
            return redirect('installment_plan_detail', pk=plan.pk)
    else:
        form = InstallmentPlanForm(instance=plan)
    return render(request, 'installment_plan_form.html', {
        'form': form, 'plan': plan, 'booking': plan.booking,
        'title': f'Edit Installment Plan - {plan.booking.booking_id}',
    })


@login_required
@management_or_above
def installment_plan_delete_view(request, pk):
    plan = get_object_or_404(
        InstallmentPlan.objects.select_related('booking'), pk=pk)
    try:
        plan.assert_deletable()
    except ValidationError as exc:
        for message in getattr(exc, 'messages', [str(exc)]):
            messages.error(request, message)
        return redirect('installment_plan_detail', pk=plan.pk)

    if request.method == 'POST':
        booking_id = plan.booking.booking_id
        count = plan.installments.count()
        plan.delete()
        _log(request, 'delete', 'InstallmentPlan', pk,
             f'Deleted the installment plan for {booking_id} '
             f'({count} installment(s))')
        messages.success(request, 'Installment plan deleted.')
        return redirect('installment_plans')
    return render(request, 'confirm_delete.html', {
        'object': plan, 'title': 'Delete Installment Plan',
        'cancel_url': 'installment_plans',
    })


@login_required
@finance_or_above
def installment_plan_regenerate_view(request, pk):
    """Rebuild the schedule from the plan's terms, discarding the current rows.

    Destructive by nature — ``auto_generate`` deletes every installment, taking
    paid state and payment links with it — so it is refused while any verified
    payment is allocated, and needs explicit confirmation on a manual plan.
    """
    plan = get_object_or_404(
        InstallmentPlan.objects.select_related('booking'), pk=pk)
    try:
        plan.assert_deletable()
    except ValidationError as exc:
        for message in getattr(exc, 'messages', [str(exc)]):
            messages.error(request, message)
        return redirect('installment_plan_detail', pk=plan.pk)

    if request.method == 'POST':
        if plan.is_manually_edited and not request.POST.get('confirm_overwrite'):
            messages.error(
                request,
                'This plan was edited by hand. Confirm the overwrite to discard '
                'those changes and rebuild it from the plan terms.')
            return redirect('installment_plan_detail', pk=plan.pk)
        with transaction.atomic():
            plan.auto_generate()
            plan.renumber()
            # Back to an automatic schedule, so recalculate() resumes.
            plan.is_manually_edited = False
            plan.save(update_fields=['is_manually_edited'])
        _log(request, 'update', 'InstallmentPlan', plan.pk,
             f'Regenerated the schedule for {plan.booking.booking_id} '
             f'({plan.total_installments} installment(s))')
        messages.success(request, 'Schedule regenerated from the plan terms.')
    return redirect('installment_plan_detail', pk=plan.pk)


@login_required
@finance_or_above
def installment_add_view(request, plan_pk):
    """Append an installment to an existing plan."""
    plan = get_object_or_404(
        InstallmentPlan.objects.select_related('booking'), pk=plan_pk)
    if request.method == 'POST':
        form = InstallmentForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                installment = form.save(commit=False)
                installment.plan = plan
                # The plan owns numbering, so the user never has to find a free
                # number for the unique (plan, installment_number) constraint.
                last = plan.installments.order_by('-installment_number').first()
                installment.installment_number = (
                    last.installment_number + 1 if last else 1)
                installment.save()
                plan.renumber()
                plan.mark_manually_edited()
            _log(request, 'create', 'Installment', installment.pk,
                 f'Added an installment ({installment.amount} due '
                 f'{installment.due_date}) to the plan for '
                 f'{plan.booking.booking_id}')
            messages.success(request, 'Installment added.')
            return redirect('installment_plan_detail', pk=plan.pk)
    else:
        form = InstallmentForm(initial={'amount': plan.installment_amount})
    return render(request, 'installment_form.html', {
        'form': form, 'plan': plan,
        'title': f'Add Installment - {plan.booking.booking_id}',
    })


@login_required
@finance_or_above
def installment_edit_view(request, pk):
    installment = get_object_or_404(
        Installment.objects.select_related('plan__booking'), pk=pk)
    plan = installment.plan
    if request.method == 'POST':
        form = InstallmentForm(request.POST, instance=installment)
        if form.is_valid():
            with transaction.atomic():
                form.save()
                # paid_amount is capped at amount + late_fee, so re-derive it
                # and the status after an amount change.
                installment.refresh_from_db()
                installment.recalculate_paid_amount()
                plan.renumber()
                plan.mark_manually_edited()
            _log(request, 'update', 'Installment', pk,
                 f'Edited installment #{installment.installment_number} of the '
                 f'plan for {plan.booking.booking_id}')
            messages.success(request, 'Installment updated.')
            return redirect('installment_plan_detail', pk=plan.pk)
    else:
        form = InstallmentForm(instance=installment)
    return render(request, 'installment_form.html', {
        'form': form, 'plan': plan, 'installment': installment,
        'title': f'Edit Installment #{installment.installment_number}',
    })


@login_required
@management_or_above
def installment_delete_view(request, pk):
    installment = get_object_or_404(
        Installment.objects.select_related('plan__booking'), pk=pk)
    plan = installment.plan
    try:
        installment.assert_deletable()
    except ValidationError as exc:
        for message in getattr(exc, 'messages', [str(exc)]):
            messages.error(request, message)
        return redirect('installment_plan_detail', pk=plan.pk)

    if request.method == 'POST':
        number = installment.installment_number
        with transaction.atomic():
            installment.delete()
            plan.renumber()
            plan.mark_manually_edited()
        _log(request, 'delete', 'Installment', pk,
             f'Deleted installment #{number} from the plan for '
             f'{plan.booking.booking_id}')
        messages.success(request, f'Installment #{number} deleted.')
        return redirect('installment_plan_detail', pk=plan.pk)
    return render(request, 'confirm_delete.html', {
        'object': installment, 'title': 'Delete Installment',
        'cancel_url': 'installment_plans',
    })


# ─── RESTRUCTURE A RUNNING PLAN ──────────────────────────────────────────────
# Regenerate is refused once any verified payment exists, because auto_generate
# deletes every row. Restructure answers the same need without that cost: the
# settled rows stay, only the unpaid tail is replaced.

@login_required
@management_or_above
def installment_plan_restructure_view(request, pk):
    plan = get_object_or_404(
        InstallmentPlan.objects.select_related(
            'booking', 'booking__customer', 'booking__plot'), pk=pk)
    booking = plan.booking

    if request.method == 'POST':
        form = PlanRestructureForm(request.POST)
        if form.is_valid():
            try:
                record = restructure_plan(
                    plan.pk,
                    count=form.cleaned_data['count'],
                    frequency=form.cleaned_data['frequency'],
                    start_date=form.cleaned_data['start_date'],
                    due_day=form.cleaned_data['due_day'],
                    reason=form.cleaned_data['reason'],
                    notes=form.cleaned_data['notes'],
                    user=request.user,
                )
            except ValidationError as exc:
                # The service owns the rules that need the booking's balance, so
                # its errors have to come back to the right fields.
                if hasattr(exc, 'error_dict'):
                    for field, errors in exc.message_dict.items():
                        for error in errors:
                            form.add_error(
                                field if field in form.fields else None, error)
                else:
                    for message in exc.messages:
                        form.add_error(None, message)
            else:
                _log(request, 'update', 'InstallmentPlan', plan.pk,
                     f'Restructured the schedule for {booking.booking_id} into '
                     f'{record.new_installment_count} x '
                     f'{record.new_installment_amount} '
                     f'({record.get_reason_display()}): {record.notes}')
                messages.success(
                    request,
                    f'Schedule restructured into {record.new_installment_count} '
                    f'installment(s). Settled installments were left untouched.')
                return redirect('installment_plan_detail', pk=plan.pk)
    else:
        form = PlanRestructureForm(initial={
            'frequency': plan.frequency,
            'due_day': plan.due_day or 1,
            'start_date': timezone.localdate(),
            'count': plan.installments.exclude(status='paid').count() or 1,
        })

    installments = list(plan.installments.order_by('installment_number'))
    settled = [i for i in installments if i.verified_paid_total > 0]
    return render(request, 'installment_plan_restructure.html', {
        'form': form,
        'plan': plan,
        'booking': booking,
        'remaining_balance': booking.remaining_balance,
        'settled': settled,
        'replaceable_count': len(installments) - len(settled),
        'title': f'Restructure Schedule - {booking.booking_id}',
    })


@login_required
@finance_or_above
@require_POST
def installment_plan_apply_template_view(request, pk):
    """Rebuild a plan's unpaid tail from one of its project's templates."""
    plan = get_object_or_404(
        InstallmentPlan.objects.select_related('booking', 'booking__plot'), pk=pk)
    template = InstallmentPlanTemplate.objects.select_related('project').filter(
        pk=request.POST.get('template') or 0).first()

    if template is None:
        messages.error(request, 'Choose a plan template to apply.')
        return redirect('installment_plan_detail', pk=plan.pk)

    try:
        record = restructure_from_template(
            plan.pk, template=template,
            reason=request.POST.get('reason') or 'customer_request',
            notes=(request.POST.get('notes') or '').strip(),
            user=request.user)
    except ValidationError as exc:
        for message in getattr(exc, 'messages', [str(exc)]):
            messages.error(request, message)
        return redirect('installment_plan_detail', pk=plan.pk)

    _log(request, 'update', 'InstallmentPlan', plan.pk,
         f'Applied plan template "{template.name}" to '
         f'{plan.booking.booking_id}: {record.new_installment_count} x '
         f'{record.new_installment_amount}')
    messages.success(
        request,
        f'Applied "{template.name}": {record.new_installment_count} '
        f'installment(s). Settled installments were left untouched.')
    return redirect('installment_plan_detail', pk=plan.pk)


# ─── PLAN TEMPLATES ──────────────────────────────────────────────────────────
# Reusable, project-scoped preset schedules. Until now these could only be
# created through Django admin, the DRF API or a seed script — the web UI listed
# them read-only and its empty state claimed they "are created with each
# project", which was true of nothing in the code.
#
# Shaped on finance.ExpenseCategory: list / create / edit / toggle-active /
# delete, with a usage guard that runs before the confirm page.

@login_required
@finance_or_above
def plan_templates_view(request):
    templates = InstallmentPlanTemplate.objects.select_related('project').annotate(
        plans_count=Count('installmentplan'))
    return render(request, 'installment_plan_templates.html', {
        'templates': templates,
        'active_count': sum(1 for t in templates if t.is_active),
    })


@login_required
@finance_or_above
def plan_template_create_view(request):
    if request.method == 'POST':
        form = InstallmentPlanTemplateForm(request.POST)
        if form.is_valid():
            template = form.save()
            _log(request, 'create', 'InstallmentPlanTemplate', template.pk,
                 f'Created plan template "{template.name}" for '
                 f'{template.project.name} ({template.total_installments} '
                 f'{template.frequency})')
            messages.success(request, f'Plan template "{template.name}" created.')
            return redirect('plan_templates')
    else:
        form = InstallmentPlanTemplateForm()
    return render(request, 'installment_plan_template_form.html', {
        'form': form, 'title': 'Add Plan Template',
    })


@login_required
@finance_or_above
def plan_template_edit_view(request, pk):
    template = get_object_or_404(
        InstallmentPlanTemplate.objects.select_related('project'), pk=pk)
    if request.method == 'POST':
        form = InstallmentPlanTemplateForm(request.POST, instance=template)
        if form.is_valid():
            affected = form.balloon_changed_for_live_plans()
            form.save()
            _log(request, 'update', 'InstallmentPlanTemplate', pk,
                 f'Updated plan template "{template.name}"'
                 + (f' (balloon terms changed; {affected} live plan(s) affected '
                    f'on next regeneration)' if affected else ''))
            messages.success(request, f'Plan template "{template.name}" updated.')
            if affected:
                # The only template fields read live by auto_generate.
                messages.warning(
                    request,
                    f'Balloon terms changed: {affected} existing plan(s) still '
                    f'reference this template and will pick up the new balloon '
                    f'rule if they are ever regenerated. Their current schedules '
                    f'are unchanged.')
            return redirect('plan_templates')
    else:
        form = InstallmentPlanTemplateForm(instance=template)
    return render(request, 'installment_plan_template_form.html', {
        'form': form, 'template': template,
        'plans_using': template.plans_using_count,
        'title': f'Edit Plan Template - {template.name}',
    })


@login_required
@finance_or_above
@require_POST
def plan_template_toggle_active_view(request, pk):
    template = get_object_or_404(InstallmentPlanTemplate, pk=pk)
    template.is_active = not template.is_active
    template.save(update_fields=['is_active'])
    action = 'activated' if template.is_active else 'deactivated'
    _log(request, 'update', 'InstallmentPlanTemplate', pk,
         f'{action.title()} plan template "{template.name}"')
    messages.success(request, f'Plan template "{template.name}" {action}.')
    return redirect('plan_templates')


@login_required
@management_or_above
def plan_template_delete_view(request, pk):
    template = get_object_or_404(
        InstallmentPlanTemplate.objects.select_related('project'), pk=pk)
    # Guard before the confirm page, so an undeletable template never shows one.
    try:
        template.assert_deletable()
    except ValidationError as exc:
        for message in getattr(exc, 'messages', [str(exc)]):
            messages.error(request, message)
        return redirect('plan_templates')

    if request.method == 'POST':
        name = template.name
        template.delete()
        _log(request, 'delete', 'InstallmentPlanTemplate', pk,
             f'Deleted plan template "{name}"')
        messages.success(request, f'Plan template "{name}" deleted.')
        return redirect('plan_templates')
    return render(request, 'confirm_delete.html', {
        'object': template, 'title': 'Delete Plan Template',
        'cancel_url': 'plan_templates',
    })
