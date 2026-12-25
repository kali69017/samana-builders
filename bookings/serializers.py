from rest_framework import serializers
from .models import (
    Booking, BookingGroup, BookingTransfer, BookingAmendment,
    InstallmentPlan, InstallmentPlanTemplate, Installment,
    Reservation, CancellationPolicy, CancellationTier,
    LateFeeConfiguration, PaymentReminder, EarlySettlement
)
from customers.serializers import CustomerSerializer
from properties.serializers import PlotSerializer


# ─── INSTALLMENTS ────────────────────────────────────────────────────────────────

class InstallmentSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    remaining_amount = serializers.ReadOnlyField()
    pending_payment_amount = serializers.ReadOnlyField()
    payment_pending_verification = serializers.ReadOnlyField()
    display_status = serializers.ReadOnlyField()
    # `plan` was missing entirely, so POST /api/installments/ dropped it and the
    # insert died on a NOT NULL constraint — the endpoint could never work.
    # `installment_number` is optional because the plan assigns it, exactly as
    # the web add view does, so a caller cannot collide with the unique
    # (plan, installment_number) pair.
    installment_number = serializers.IntegerField(required=False)

    def to_internal_value(self, data):
        """Fill in the installment number before validation sees it missing.

        ``(plan, installment_number)`` is unique, and DRF's
        ``UniqueTogetherValidator`` therefore demands both halves — so without
        this a caller has to go and find a free number first. The plan owns
        numbering (``perform_create`` renumbers in due-date order afterwards),
        and it has to be filled here rather than in ``validate``, which runs
        *after* that validator.
        """
        if hasattr(data, 'get') and not data.get('installment_number'):
            data = data.copy()
            if self.instance is not None:
                data['installment_number'] = self.instance.installment_number
            else:
                plan = Installment._meta.get_field('plan').related_model.objects.filter(
                    pk=data.get('plan') or 0).first()
                last = (plan.installments.order_by('-installment_number').first()
                        if plan else None)
                data['installment_number'] = (
                    last.installment_number + 1 if last else 1)
        return super().to_internal_value(data)

    class Meta:
        model = Installment
        fields = ['id', 'plan', 'installment_number', 'due_date', 'amount', 'late_fee',
                  'paid_amount', 'remaining_amount', 'pending_payment_amount',
                  'payment_pending_verification', 'display_status',
                  'status', 'status_display', 'paid_date', 'payment_allocation',
                  'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']

    def validate(self, attrs):
        """Apply the model guard the web form already applies.

        Without this, ``PATCH {"amount": 1}`` on a row with Rs. 50,000 verified
        against it strands the difference — ``paid_amount`` is capped at
        ``amount + late_fee``, so the money silently disappears from the
        schedule. The same rule, enforced in one place on the model.
        """
        attrs = super().validate(attrs)
        if self.instance is not None and 'amount' in attrs:
            self.instance.assert_amount_covers_payments(attrs['amount'])
        return attrs


# ─── INSTALLMENT PLANS ───────────────────────────────────────────────────────────

class InstallmentPlanSerializer(serializers.ModelSerializer):
    installments = InstallmentSerializer(many=True, read_only=True)
    frequency_display = serializers.CharField(source='get_frequency_display', read_only=True)
    template_name = serializers.CharField(
        source='template.name', read_only=True, default=None)
    
    class Meta:
        model = InstallmentPlan
        fields = ['id', 'booking', 'template', 'template_name', 'total_installments',
                  'installment_amount',
                  'down_payment_amount', 'start_date', 'frequency', 'frequency_display',
                  'due_day', 'late_fee_per_day', 'grace_period_days',
                  'total_late_fee_applied', 'is_active', 'is_manually_edited',
                  'installments', 'created_at']
        # `template` is read-only because its balloon fields are read *live* by
        # auto_generate — repointing it silently changes what a regeneration
        # produces. Use the restructure/apply-template path instead.
        read_only_fields = ['id', 'template', 'total_late_fee_applied',
                            'is_manually_edited', 'created_at']

    def validate_installment_amount(self, value):
        """`Installment` has an `amount__gt=0` constraint; the API had no check.

        `POST /api/installment-plans/` with `installment_amount: 0` reached
        `auto_generate`, which built `Installment(amount=0)` and blew up on the
        constraint — a **500** where the caller should have seen a 400
        (finding F23 / BOOK-EC-04).
        """
        if value is not None and value <= 0:
            raise serializers.ValidationError(
                'Installment amount must be greater than 0.')
        return value

    def validate_total_installments(self, value):
        if value is not None and value < 1:
            raise serializers.ValidationError(
                'A plan needs at least one installment.')
        return value

    def validate_down_payment_amount(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError(
                'Down payment cannot be negative.')
        return value


class InstallmentPlanTemplateSerializer(serializers.ModelSerializer):
    frequency_display = serializers.CharField(source='get_frequency_display', read_only=True)
    
    class Meta:
        model = InstallmentPlanTemplate
        fields = ['id', 'name', 'project', 'total_installments', 'frequency',
                  'frequency_display', 'down_payment_percentage', 'late_fee_per_day',
                  'grace_period_days', 'has_balloon_payment',
                  'balloon_installment_number', 'balloon_multiplier',
                  'is_active', 'created_at']
        read_only_fields = ['id', 'created_at']


# ─── RESERVATIONS ────────────────────────────────────────────────────────────────

class ReservationSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source='customer.full_name', read_only=True)
    plot_number = serializers.CharField(source='plot.plot_number', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    def validate_token_amount(self, value):
        if value is not None and value <= 0:
            raise serializers.ValidationError('Token amount must be greater than 0')
        return value

    def validate(self, data):
        plot = data.get('plot')
        if plot:
            # `ReservationForm` filters the picker to available plots in an open
            # project; the API enforced neither, so it was a straight bypass of
            # both rules. Reserving a plot in a closed project makes no more
            # sense than booking one, and reserving an `on_hold` or `cancelled`
            # plot makes none at all.
            if plot.status in ('booked', 'sold'):
                raise serializers.ValidationError(
                    {'plot': f'Plot {plot.plot_number} is already booked or sold.'}
                )
            if plot.status != 'available':
                raise serializers.ValidationError(
                    {'plot': f'Plot {plot.plot_number} is '
                             f'{plot.get_status_display()} and cannot be reserved.'}
                )
            from properties.models import Project
            if (plot.project_id
                    and plot.project.status not in Project.BOOKABLE_STATUSES):
                raise serializers.ValidationError(
                    {'plot': f'Project {plot.project.name} is '
                             f'{plot.project.get_status_display()} and is closed for new '
                             f'reservations.'}
                )
        return data

    class Meta:
        model = Reservation
        fields = ['id', 'customer', 'customer_name', 'plot', 'plot_number',
                  'token_amount', 'reserved_at', 'expires_at', 'status', 'status_display']
        read_only_fields = ['id', 'reserved_at']


# ─── BOOKINGS ────────────────────────────────────────────────────────────────────

class BookingSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source='customer.full_name', read_only=True)
    plot_number = serializers.CharField(source='plot.plot_number', read_only=True)
    project_name = serializers.CharField(source='plot.project.name', read_only=True)
    remaining_balance = serializers.ReadOnlyField()
    payment_progress = serializers.ReadOnlyField()
    customer_advances_held = serializers.ReadOnlyField()
    pending_payment_amount = serializers.ReadOnlyField()
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    source_display = serializers.CharField(source='get_source_display', read_only=True)
    
    class Meta:
        model = Booking
        fields = ['id', 'booking_id', 'customer', 'customer_name', 'plot', 'plot_number',
                  'project_name', 'booking_date', 'total_amount', 'advance_paid',
                  'remaining_balance', 'payment_progress', 'customer_advances_held',
                  'pending_payment_amount', 'status', 'status_display',
                  'source', 'source_display', 'possession_date', 'is_possession_taken',
                  'delivery_date', 'delivered_by',
                  'notes', 'created_at', 'updated_at', 'created_by']
        read_only_fields = ['id', 'booking_id', 'booking_date', 'created_at',
                           'updated_at', 'created_by', 'advance_paid',
                           'payment_progress', 'customer_advances_held',
                           'delivery_date', 'delivered_by']
    
    def validate_total_amount(self, value):
        if value and value <= 0:
            raise serializers.ValidationError('Total amount must be greater than 0')
        return value
    
    def validate_advance_paid(self, value):
        if value and value < 0:
            raise serializers.ValidationError('Advance cannot be negative')
        return value

    def validate(self, data):
        """Re-apply the under-selling guards on update.

        `BookingCreateSerializer.validate` rejects a `total_amount` below the
        plot's `total_cost`, but this serializer — the one the ViewSet uses for
        PATCH/PUT — only checked `> 0`. So the price floor enforced at create
        could be walked straight back down afterwards:
        `PATCH {"total_amount": "100000.00"}` on a plot costing millions
        returned 200 (findings F22 / BOOK-SEC-07 / BOOK-API-07).

        `advance_paid` is read-only here, so the deposit floor is only re-checked
        when the booking is repointed at a different plot.
        """
        from decimal import Decimal

        plot = data.get('plot') or getattr(self.instance, 'plot', None)
        if plot is None:
            return data

        # Repointing a booking at a plot in a Completed or Inactive project is
        # the same act as booking one there, and `BookingCreateSerializer`
        # already refuses that. This serializer is what the ViewSet uses for
        # PATCH/PUT, so without the check here the API was a way round the rule.
        #
        # Fires only when `plot` is actually being changed. An unrelated PATCH
        # (notes, say) on a booking whose project has *since* closed must still
        # work — the same carve-out `BookingForm` makes by re-adding the
        # booking's own plot to its queryset on edit.
        if 'plot' in data:
            from properties.models import Project
            if (plot.project_id
                    and plot.project.status not in Project.BOOKABLE_STATUSES):
                raise serializers.ValidationError(
                    {'plot': f'Project {plot.project.name} is '
                             f'{plot.project.get_status_display()} and is closed for new '
                             f'bookings.'}
                )

        total = data.get('total_amount')
        if total is None and self.instance is not None:
            total = self.instance.total_amount
        plot_total_cost = getattr(plot, 'total_cost', None)
        if plot_total_cost is None:
            plot_total_cost = plot.price or 0
        if total is not None and plot_total_cost:
            if Decimal(str(total)) < Decimal(str(plot_total_cost)):
                raise serializers.ValidationError(
                    {'total_amount': f'Total amount (Rs. {int(total)}) is below the plot '
                                     f'total cost (Rs. {int(plot_total_cost)}, price + '
                                     f'development/lease/other charges).'}
                )

        required_deposit = plot.holding_deposit or 0
        advance = self.instance.advance_paid if self.instance is not None else None
        if required_deposit and advance is not None:
            if Decimal(str(advance)) < Decimal(str(required_deposit)):
                raise serializers.ValidationError(
                    {'plot': f'Advance already paid (Rs. {int(advance)}) is below the '
                             f'required token amount (Rs. {int(required_deposit)}) for '
                             f'plot {plot.plot_number}.'}
                )

        return data


class BookingCreateSerializer(serializers.ModelSerializer):
    idempotency_key = serializers.CharField(
        required=False, allow_null=True, allow_blank=True, validators=[])
    pending_payment_amount = serializers.ReadOnlyField()

    class Meta:
        model = Booking
        fields = ['customer', 'plot', 'total_amount', 'advance_paid',
                  'pending_payment_amount', 'source', 'agent', 'notes',
                  'idempotency_key']

    def validate_idempotency_key(self, value):
        if value:
            qs = Booking.objects.filter(idempotency_key=value)
            if self.instance:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError(
                    'This request was already processed. Refresh before creating another booking.')
        return value

    def validate_total_amount(self, value):
        if value and value <= 0:
            raise serializers.ValidationError('Total amount must be greater than 0')
        return value

    def validate_advance_paid(self, value):
        if value and value < 0:
            raise serializers.ValidationError('Advance cannot be negative')
        total = self.initial_data.get('total_amount', 0)
        if value and total and value > float(total):
            raise serializers.ValidationError('Advance cannot exceed total amount')
        return value

    def validate_agent(self, value):
        if value and not value.is_active:
            raise serializers.ValidationError(
                {'agent': f'Agent {value.name} is inactive and cannot be assigned to bookings.'}
            )
        return value

    def validate(self, data):
        from decimal import Decimal
        plot = data.get('plot')
        if plot:
            # ─── Task 1 + Task 12: no under-selling below the plot's total cost ──
            # The plot's total cost (price + development/lease/other charges) is
            # the single source of truth. The API must reject a booking value
            # below it, so callers cannot bypass the price check.
            total = data.get('total_amount')
            plot_total_cost = plot.total_cost if hasattr(plot, 'total_cost') else (plot.price or 0)
            if total is not None and plot_total_cost:
                if Decimal(str(total)) < Decimal(str(plot_total_cost)):
                    raise serializers.ValidationError(
                        f'Total amount (Rs. {int(total)}) is below the plot total cost '
                        f'(Rs. {int(plot_total_cost)}, price + development/lease/other charges).'
                    )

            # ─── Task 1: deposit/holding amount consistency ────────────────
            required_deposit = plot.holding_deposit if plot.holding_deposit is not None else 0
            advance = data.get('advance_paid')
            if required_deposit and (advance is None or Decimal(str(advance)) < Decimal(str(required_deposit))):
                raise serializers.ValidationError(
                    {'advance_paid': f'Advance/holding deposit must be at least the required '
                                     f'token amount (Rs. {required_deposit}) for this plot.'}
                )

            # A plot can only be booked if it is currently available or
            # reserved for this same customer. This prevents double-booking.
            if plot.status in ('booked', 'sold'):
                raise serializers.ValidationError(
                    {'plot': f'Plot {plot.plot_number} is already booked or sold.'}
                )
            if plot.status == 'cancelled':
                raise serializers.ValidationError(
                    {'plot': f'Plot {plot.plot_number} is cancelled and cannot be booked.'}
                )
            # The plot's project must still be open for sales. The web form
            # filters these out of the picker; without the same check here the
            # API would be a way round the rule.
            from properties.models import Project
            if (plot.project_id
                    and plot.project.status not in Project.BOOKABLE_STATUSES):
                raise serializers.ValidationError(
                    {'plot': f'Project {plot.project.name} is '
                             f'{plot.project.get_status_display()} and is closed for new '
                             f'bookings.'}
                )
            # Guard against a second active booking on the same plot.
            if Booking.objects.filter(
                plot=plot, status__in=['pending', 'confirmed', 'active']
            ).exclude(pk=self.instance.pk if self.instance else None).exists():
                raise serializers.ValidationError(
                    {'plot': f'Plot {plot.plot_number} already has an active booking.'}
                )
        return data

class BookingDetailSerializer(serializers.ModelSerializer):
    """Full booking detail with payments and installments."""
    customer = CustomerSerializer(read_only=True)
    plot_detail = PlotSerializer(source='plot', read_only=True)
    installment_plan = InstallmentPlanSerializer(read_only=True)
    remaining_balance = serializers.ReadOnlyField()
    payment_progress = serializers.ReadOnlyField()
    customer_advances_held = serializers.ReadOnlyField()
    pending_payment_amount = serializers.ReadOnlyField()
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    source_display = serializers.CharField(source='get_source_display', read_only=True)
    
    class Meta:
        model = Booking
        fields = ['id', 'booking_id', 'customer', 'plot', 'plot_detail',
                  'booking_date', 'total_amount', 'advance_paid', 'remaining_balance',
                  'payment_progress', 'customer_advances_held',
                  'pending_payment_amount', 'status', 'status_display',
                  'source', 'source_display',
                  'possession_date', 'is_possession_taken', 'delivery_date',
                  'delivered_by', 'notes',
                  'installment_plan', 'created_at', 'updated_at', 'created_by']
        read_only_fields = ['id', 'booking_id', 'booking_date', 'created_at',
                           'updated_at', 'created_by', 'advance_paid',
                           'payment_progress', 'customer_advances_held',
                           'delivery_date', 'delivered_by']


# ─── TRANSFERS ───────────────────────────────────────────────────────────────────

class BookingTransferSerializer(serializers.ModelSerializer):
    from_customer_name = serializers.CharField(source='from_customer.full_name', read_only=True)
    to_customer_name = serializers.CharField(source='to_customer.full_name', read_only=True)
    booking_id_display = serializers.CharField(source='booking.booking_id', read_only=True)
    approved_by_name = serializers.CharField(source='approved_by.username', read_only=True, allow_null=True)

    def validate(self, attrs):
        from_customer = attrs.get('from_customer')
        to_customer = attrs.get('to_customer')
        transfer_fee = attrs.get('transfer_fee')
        if from_customer and to_customer and from_customer.pk == to_customer.pk:
            raise serializers.ValidationError(
                {'to_customer': 'The transfer target cannot be the same customer as the source.'}
            )
        if transfer_fee is not None and transfer_fee < 0:
            raise serializers.ValidationError(
                {'transfer_fee': 'Transfer fee cannot be negative.'}
            )
        return attrs

    class Meta:
        model = BookingTransfer
        fields = ['id', 'booking', 'booking_id_display', 'from_customer',
                  'from_customer_name', 'to_customer', 'to_customer_name',
                  'transfer_fee', 'previous_payments_handling',
                  'approved_by', 'approved_by_name', 'transfer_date', 'notes']
        read_only_fields = ['id', 'transfer_date']


class BookingAmendmentSerializer(serializers.ModelSerializer):
    changed_by_name = serializers.CharField(source='changed_by.username', read_only=True)
    
    class Meta:
        model = BookingAmendment
        fields = ['id', 'booking', 'field_name', 'old_value', 'new_value',
                  'changed_by', 'changed_by_name', 'changed_at']
        read_only_fields = ['id', 'changed_at']


# ─── EARLY SETTLEMENT ────────────────────────────────────────────────────────────

class EarlySettlementSerializer(serializers.ModelSerializer):
    class Meta:
        model = EarlySettlement
        fields = ['id', 'plan', 'remaining_installments', 'total_remaining_amount',
                  'discount_percentage', 'discount_amount', 'settlement_amount',
                  'approved', 'settled_at', 'created_at']
        read_only_fields = ['id', 'created_at']