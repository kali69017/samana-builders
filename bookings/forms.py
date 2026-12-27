from django import forms
from django.db import models
from django.utils import timezone
from datetime import timedelta
from decimal import Decimal
from .models import (
    Booking, BookingGroup, BookingTransfer, Reservation,
    InstallmentPlan, InstallmentPlanTemplate, Installment, LateFeeConfiguration
)
from customers.models import Customer
from properties.models import Plot, Project
from core.forms_base import BlankNumericModelForm


class GroupedPlotChoiceField(forms.ModelChoiceField):
    """A plot picker whose options are grouped under their project.

    The client asked for "project name before plot selection, with plots listed
    under their respective projects instead of separate project selection".
    Django renders `<optgroup>` natively when `choices` yields
    `(group_label, [(value, label), ...])`, so this needs no custom widget and
    no JavaScript — and the submitted value is still a plain plot pk, which is
    what keeps the booking form's existing price-autofill and plan-template
    handlers working untouched.

    Two details that matter:

    * The grouping is built from **whatever queryset it is given**, never a
      re-derived one. `BookingForm.plot` has a deliberate second `Q` branch that
      re-adds this booking's own plot when editing a booking whose project has
      since closed; rebuilding the queryset here would silently drop it and make
      that form unsubmittable.
    * `Plot.__str__` is `"{project.name} - {plot_number}"`, which repeats the
      project name on every row once the rows are grouped under it. The label is
      shortened here instead — `Plot.__str__` itself is left alone because the
      audit log, the admin and `booking_detail` all render it.
    """

    #: `ModelChoiceField._get_choices` calls `self.iterator(self)`, so swapping
    #: the iterator is all that is needed — no `choices` property override.
    iterator = None  # set below, once GroupedPlotIterator is defined

    def label_from_instance(self, obj):
        bits = [obj.plot_number]
        if obj.block:
            bits.append(f'Block {obj.block}')
        if obj.size_marla:
            bits.append(f'{obj.size_marla:g} marla')
        total = getattr(obj, 'total_cost', None) or obj.price
        if total:
            bits.append(f'Rs. {total:,.0f}')
        return ' · '.join(bits)


class GroupedPlotIterator(forms.models.ModelChoiceIterator):
    """Yield `(project name, [plot options])` pairs, ordered by project name."""

    def __iter__(self):
        if self.field.empty_label is not None:
            yield ('', self.field.empty_label)
        groups = {}
        # order_by here, not in the caller's queryset: Plot.Meta.ordering is
        # ['project', 'block', 'plot_number'], i.e. by project *id*, so plots
        # clump by project but in insertion order rather than alphabetically.
        for plot in self.queryset.select_related('project').order_by(
                'project__name', 'block', 'plot_number'):
            groups.setdefault(plot.project.name, []).append(self.choice(plot))
        for project_name, options in groups.items():
            yield (project_name, options)


GroupedPlotChoiceField.iterator = GroupedPlotIterator


class BookingForm(BlankNumericModelForm):
    idempotency_key = forms.CharField(widget=forms.HiddenInput, required=False)
    # Declared so the picker groups plots under their project. The queryset is
    # still assigned in __init__ below — this only changes how it is rendered.
    plot = GroupedPlotChoiceField(
        queryset=Plot.objects.none(),
        widget=forms.Select(attrs={'class': 'form-control'}),
        empty_label='Select a plot',
    )

    class Meta:
        model = Booking
        fields = ['customer', 'plot', 'total_amount', 'advance_paid', 'source', 'agent', 'notes']
        widgets = {
            'customer': forms.Select(attrs={'class': 'form-control'}),
            'plot': forms.Select(attrs={'class': 'form-control'}),
            'total_amount': forms.NumberInput(attrs={'class': 'form-control', 'placeholder': ' ', 'step': '0.01'}),
            'advance_paid': forms.NumberInput(attrs={'class': 'form-control', 'placeholder': ' ', 'step': '1', 'min': '0'}),
            'source': forms.Select(attrs={'class': 'form-control'}),
            'agent': forms.Select(attrs={'class': 'form-control'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': ' '}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['customer'].queryset = Customer.objects.filter(is_active=True)
        # Offer only plots in a project that is still open for sales — a
        # Completed or Inactive project must not take new bookings.
        #
        # The second branch is deliberately NOT project-filtered: it re-adds this
        # booking's own plot so that editing a booking whose project has since
        # completed still works. Without it the edit form would be unsubmittable.
        self.fields['plot'].queryset = Plot.objects.filter(
            models.Q(status='available', project__status__in=Project.BOOKABLE_STATUSES)
            | models.Q(status='booked', bookings__pk=self.instance.pk if self.instance else None)
        ).distinct()
        self.fields['advance_paid'].initial = 0
        self.fields['source'].required = False
        self.fields['agent'].required = False
        self.fields['notes'].required = False

    def clean_total_amount(self):
        amount = self.cleaned_data.get('total_amount')
        if amount and amount <= 0:
            raise forms.ValidationError('Total amount must be greater than 0')
        return amount

    def clean_advance_paid(self):
        advance = self.cleaned_data.get('advance_paid')
        total = self.cleaned_data.get('total_amount')
        if advance and total and advance > total:
            raise forms.ValidationError('Advance cannot exceed total amount')
        if advance and advance < 0:
            raise forms.ValidationError('Advance cannot be negative')
        return advance

    def clean(self):
        cleaned = super().clean()
        from decimal import Decimal
        plot = cleaned.get('plot')
        total = cleaned.get('total_amount')
        advance = cleaned.get('advance_paid')

        if plot:
            # ─── Task 1: booking amount must match the plot/unit price ─────
            # The plot's defined price + charges is the source of truth. A
            # booking may only be created at a value the plot supports; sellers
            # cannot silently sell below the defined price without an explicit
            # discount/approval mechanism (a Group with a discount_amount).
            # ─── Task 1 + Task 12: booking amount must not under-sell the plot ──
            plot_total_cost = plot.total_cost if hasattr(plot, 'total_cost') else (plot.price or 0)
            if total is not None:
                if plot_total_cost and Decimal(str(total)) < Decimal(str(plot_total_cost)):
                    raise forms.ValidationError(
                        'Total amount (Rs. {:,}) is below the plot total cost of Rs. {:,} '
                        '(price + development/lease/other charges). You cannot sell below '
                        'the defined cost.'.format(int(total), int(plot_total_cost))
                    )

            # ─── Task 1: deposit/holding amount consistency ─────────────────
            # The upfront advance/holding deposit recorded on the booking must
            # be at least the plot's holding_deposit (the token required to
            # reserve/confirm the plot), when one is defined.
            required_deposit = plot.holding_deposit if plot.holding_deposit is not None else 0
            if required_deposit:
                if advance is None or advance < required_deposit:
                    raise forms.ValidationError(
                        'Advance/holding deposit (Rs. {:,}) is below the required '
                        'token/holding amount (Rs. {:,}) for this plot.'.format(
                            int(advance or 0), int(required_deposit))
                    )

        return cleaned


class ReservationForm(BlankNumericModelForm):
    # Same grouped picker as BookingForm — reserving a plot is the same choice
    # as booking one, made from the same list.
    plot = GroupedPlotChoiceField(
        queryset=Plot.objects.none(),
        widget=forms.Select(attrs={'class': 'form-control'}),
        empty_label='Select a plot',
    )

    class Meta:
        model = Reservation
        fields = ['customer', 'plot', 'token_amount', 'expires_at']
        widgets = {
            'customer': forms.Select(attrs={'class': 'form-control'}),
            'plot': forms.Select(attrs={'class': 'form-control'}),
            'token_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'expires_at': forms.DateTimeInput(attrs={'class': 'form-control', 'type': 'datetime-local'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['customer'].queryset = Customer.objects.filter(is_active=True)
        # Same rule as BookingForm: reserving a plot in a closed project makes no
        # more sense than booking one.
        self.fields['plot'].queryset = Plot.objects.filter(
            status='available', project__status__in=Project.BOOKABLE_STATUSES)
        self.fields['expires_at'].initial = timezone.now() + timedelta(days=7)

    def clean_token_amount(self):
        amount = self.cleaned_data.get('token_amount')
        if amount and amount <= 0:
            raise forms.ValidationError('Token amount must be greater than 0')
        return amount


class InstallmentPlanForm(BlankNumericModelForm):
    generate_now = forms.BooleanField(
        required=False, initial=True,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        label='Generate installments immediately'
    )

    class Meta:
        model = InstallmentPlan
        fields = ['total_installments', 'installment_amount', 'down_payment_amount',
                  'start_date', 'frequency', 'due_day', 'late_fee_per_day', 'grace_period_days']
        widgets = {
            'total_installments': forms.NumberInput(attrs={'class': 'form-control', 'placeholder': 'Number of Installments'}),
            'installment_amount': forms.NumberInput(attrs={'class': 'form-control', 'placeholder': 'Amount per Installment', 'step': '0.01'}),
            'down_payment_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'start_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'frequency': forms.Select(attrs={'class': 'form-control'}),
            'due_day': forms.NumberInput(attrs={'class': 'form-control', 'placeholder': 'Day of Month (1-28)'}),
            'late_fee_per_day': forms.NumberInput(attrs={'class': 'form-control', 'placeholder': 'Late Fee Per Day', 'step': '0.01'}),
            'grace_period_days': forms.NumberInput(attrs={'class': 'form-control', 'placeholder': 'Grace Period (days)'}),
        }

    def clean_due_day(self):
        day = self.cleaned_data.get('due_day')
        # `if day` would skip zero, which PositiveIntegerField accepts.
        if day is not None and (day < 1 or day > 28):
            raise forms.ValidationError('Day must be between 1 and 28')
        return day

    def clean_total_installments(self):
        count = self.cleaned_data.get('total_installments')
        if count and count <= 0:
            raise forms.ValidationError('Must have at least 1 installment')
        return count

    def clean_installment_amount(self):
        amount = self.cleaned_data.get('installment_amount')
        # auto_generate() writes this straight onto every row, where the DB
        # enforces amount > 0 — so a zero here would fail opaquely later.
        if amount is None or amount <= 0:
            raise forms.ValidationError('Installment amount must be greater than 0.')
        return amount

    def clean_down_payment_amount(self):
        down = self.cleaned_data.get('down_payment_amount')
        if down is not None and down < 0:
            raise forms.ValidationError('Down payment cannot be negative.')
        return down or 0


class InstallmentForm(BlankNumericModelForm):
    """Add or edit a single installment by hand.

    ``installment_number`` is deliberately absent: the plan assigns it, so the
    user never has to avoid a collision with ``(plan, installment_number)``.
    """

    class Meta:
        model = Installment
        fields = ['due_date', 'amount', 'late_fee']
        widgets = {
            'due_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'late_fee': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['late_fee'].required = False

    def clean_amount(self):
        amount = self.cleaned_data.get('amount')
        # The DB has a strict amount > 0 CheckConstraint; surface it as a field
        # error rather than an IntegrityError.
        if amount is None or amount <= 0:
            raise forms.ValidationError('Amount must be greater than 0.')
        return amount

    def clean_late_fee(self):
        fee = self.cleaned_data.get('late_fee')
        if fee is not None and fee < 0:
            raise forms.ValidationError('Late fee cannot be negative.')
        return fee or 0

    def clean(self):
        cleaned = super().clean()
        # Lowering the amount below what has already been verified would strand
        # money: paid_amount is capped at amount + late_fee.
        if self.instance and self.instance.pk and cleaned.get('amount') is not None:
            from django.core.exceptions import ValidationError as DjangoValidationError
            try:
                self.instance.assert_amount_covers_payments(cleaned['amount'])
            except DjangoValidationError as exc:
                for field, errors in getattr(exc, 'message_dict', {}).items():
                    for error in errors:
                        self.add_error(field if field in self.fields else None, error)
        return cleaned


class InstallmentPlanTemplateForm(BlankNumericModelForm):
    """A reusable, project-scoped preset schedule."""

    class Meta:
        model = InstallmentPlanTemplate
        fields = ['name', 'project', 'total_installments', 'frequency',
                  'down_payment_percentage', 'late_fee_per_day', 'grace_period_days',
                  'has_balloon_payment', 'balloon_installment_number',
                  'balloon_multiplier', 'is_active']
        widgets = {
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'project': forms.Select(attrs={'class': 'form-control'}),
            'total_installments': forms.NumberInput(attrs={'class': 'form-control'}),
            'frequency': forms.Select(attrs={'class': 'form-control'}),
            'down_payment_percentage': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'late_fee_per_day': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'grace_period_days': forms.NumberInput(attrs={'class': 'form-control'}),
            'has_balloon_payment': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'balloon_installment_number': forms.NumberInput(attrs={'class': 'form-control'}),
            'balloon_multiplier': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # A template on a closed project could never be applied — the booking
        # picker only offers bookable projects. Keep the current project
        # selectable on edit so a project closing does not freeze the template.
        qs = Project.objects.filter(status__in=Project.BOOKABLE_STATUSES)
        if self.instance and self.instance.pk and self.instance.project_id:
            qs = qs | Project.objects.filter(pk=self.instance.project_id)
        self.fields['project'].queryset = qs.distinct()
        self.fields['balloon_installment_number'].required = False
        self.fields['balloon_multiplier'].required = False
        self.fields['is_active'].required = False

    def clean_total_installments(self):
        count = self.cleaned_data.get('total_installments')
        if count is None or count < 1:
            raise forms.ValidationError('A template needs at least 1 installment.')
        return count

    def clean_down_payment_percentage(self):
        pct = self.cleaned_data.get('down_payment_percentage')
        if pct is None or pct < 0 or pct > 100:
            raise forms.ValidationError('Down payment must be between 0 and 100 percent.')
        return pct

    def clean_late_fee_per_day(self):
        fee = self.cleaned_data.get('late_fee_per_day')
        if fee is not None and fee < 0:
            raise forms.ValidationError('Late fee cannot be negative.')
        return fee or 0

    def clean(self):
        cleaned = super().clean()
        # The balloon trio: nothing in the model ties these together, so a
        # half-configured balloon would silently do nothing at generation time
        # (auto_generate only applies it when all three line up).
        if cleaned.get('has_balloon_payment'):
            number = cleaned.get('balloon_installment_number')
            multiplier = cleaned.get('balloon_multiplier')
            total = cleaned.get('total_installments')
            if not number:
                self.add_error(
                    'balloon_installment_number',
                    'Required when a balloon payment is enabled — otherwise the '
                    'balloon is never applied.')
            elif total and number > total:
                self.add_error(
                    'balloon_installment_number',
                    f'Must be within the schedule (1 to {total}).')
            if not multiplier:
                self.add_error(
                    'balloon_multiplier',
                    'Required when a balloon payment is enabled.')
            elif multiplier <= 1:
                self.add_error(
                    'balloon_multiplier',
                    'A balloon multiplier must be greater than 1 to enlarge the '
                    'installment.')
        else:
            # Keep the stored values consistent with the flag.
            cleaned['balloon_installment_number'] = None
            cleaned['balloon_multiplier'] = None
        return cleaned

    def balloon_changed_for_live_plans(self):
        """Warn when a balloon edit will change existing plans' regeneration.

        The balloon fields are the only ones read live by ``auto_generate``;
        everything else was copied onto the plan at creation.
        """
        if not (self.instance and self.instance.pk):
            return 0
        balloon_fields = {'has_balloon_payment', 'balloon_installment_number',
                          'balloon_multiplier'}
        if not balloon_fields & set(self.changed_data):
            return 0
        return self.instance.plans_using_count


class PlanRestructureForm(forms.Form):
    """Terms for the replacement tail of a running schedule.

    Deliberately not a ``ModelForm``: the operation rewrites ``Installment``
    rows, and the plan fields it touches (``frequency`` / ``start_date`` /
    ``due_day``) are a by-product. ``bookings.restructure`` owns the real
    validation — the rules that need the booking's balance live there so the
    API path is guarded too. This covers only what the field widgets can.
    """
    count = forms.IntegerField(
        min_value=1, label='Number of installments',
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': '1'}),
        help_text='The remaining balance is spread evenly across these.')
    frequency = forms.ChoiceField(
        choices=InstallmentPlan.FREQUENCY_CHOICES,
        widget=forms.Select(attrs={'class': 'form-control'}))
    start_date = forms.DateField(
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
        help_text='The first new installment falls one period after this date.')
    due_day = forms.IntegerField(
        min_value=1, max_value=28, initial=1, label='Due day of month',
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': '1', 'max': '28'}),
        help_text='Capped at 28 so every month has the date.')
    reason = forms.ChoiceField(
        choices=[], widget=forms.Select(attrs={'class': 'form-control'}))
    notes = forms.CharField(
        label='What changed and why',
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        help_text='Recorded permanently against the plan and cannot be removed.')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import InstallmentReschedule
        self.fields['reason'].choices = InstallmentReschedule.REASONS


class BookingCancelForm(forms.Form):
    cancellation_reason = forms.ChoiceField(
        choices=[
            ('customer_request', 'Customer Request'),
            ('payment_default', 'Payment Default'),
            ('transfer', 'Transfer to Another Booking'),
            ('other', 'Other'),
        ],
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Cancellation notes...'})
    )
    apply_cancellation_fee = forms.BooleanField(
        required=False, initial=True,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'})
    )


class BookingTransferForm(BlankNumericModelForm):
    """Transfer a booking to another customer.

    `booking_transfer.html` has always iterated `{% for field in form %}`, but
    the view only ever passed `booking` and `customers` — so `form` resolved to
    the empty string, the loop produced nothing, and the page rendered a submit
    button with no fields at all (finding F20). The POST handler then read
    `to_customer=None` and died on `Customer.DoesNotExist`, so the whole
    transfer feature was unreachable from the UI.

    Three validations the hand-rolled POST handler did not have:

    * `transfer_fee` was `Decimal(request.POST.get(...))`, which raises
      `InvalidOperation` — a **500** — on any non-numeric input. A form field
      makes it a field error.
    * the same-customer transfer was excluded from the dropdown but never
      checked on POST, so a forged post could transfer a booking to its own
      customer and write a meaningless `from == to` audit row.
    * `transfer_fee` had no lower bound, so a negative fee was accepted.
    """

    class Meta:
        model = BookingTransfer
        fields = ['to_customer', 'transfer_fee', 'previous_payments_handling', 'notes']
        widgets = {
            'to_customer': forms.Select(attrs={'class': 'form-control'}),
            'transfer_fee': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0'}),
            'previous_payments_handling': forms.Select(attrs={'class': 'form-control'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Transfer notes...'}),
        }
        labels = {
            'to_customer': 'Transfer To',
            'transfer_fee': 'Transfer Fee',
            'previous_payments_handling': 'Previous Payments',
        }

    def __init__(self, *args, booking=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.booking = booking
        queryset = Customer.objects.filter(is_active=True)
        if booking is not None:
            queryset = queryset.exclude(pk=booking.customer_id)
        # `full_name` is a property, not a column — order by the real fields.
        self.fields['to_customer'].queryset = queryset.order_by(
            'first_name', 'last_name')
        self.fields['to_customer'].empty_label = 'Select customer'
        self.fields['transfer_fee'].required = False

    def clean_transfer_fee(self):
        fee = self.cleaned_data.get('transfer_fee')
        if fee is None:
            return Decimal('0')
        if fee < 0:
            raise forms.ValidationError('Transfer fee cannot be negative.')
        return fee

    def clean_to_customer(self):
        to_customer = self.cleaned_data.get('to_customer')
        if (self.booking is not None and to_customer is not None
                and to_customer.pk == self.booking.customer_id):
            raise forms.ValidationError(
                'This booking already belongs to that customer.')
        return to_customer