from decimal import Decimal, ROUND_HALF_UP

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone
from customers.models import Customer
from properties.models import Plot


class BookingGroup(models.Model):
    group_id = models.CharField(max_length=20, unique=True, editable=False)
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='booking_groups')
    total_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    discount_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    payment_plan = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
    def save(self, *args, **kwargs):
        if not self.group_id:
            from django.db import transaction
            from core.models import IdSequence
            with transaction.atomic():
                self.group_id = IdSequence.allocate('GRP', BookingGroup, 'group_id')
        super().save(*args, **kwargs)


class CancellationPolicy(models.Model):
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return self.name


class CancellationTier(models.Model):
    policy = models.ForeignKey(CancellationPolicy, on_delete=models.CASCADE, related_name='tiers')
    from_days = models.IntegerField(help_text="Days from booking date (inclusive)")
    to_days = models.IntegerField(help_text="Days from booking date (inclusive)")
    refund_percentage = models.DecimalField(max_digits=5, decimal_places=2)
    deduction_notes = models.TextField(blank=True)
    
    class Meta:
        ordering = ['from_days']


class Reservation(models.Model):
    STATUS_CHOICES = [
        ('active', 'Active'),
        ('converted', 'Converted to Booking'),
        ('expired', 'Expired'),
        ('cancelled', 'Cancelled'),
    ]
    
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='reservations')
    plot = models.ForeignKey(Plot, on_delete=models.CASCADE, related_name='reservations')
    token_amount = models.DecimalField(max_digits=15, decimal_places=2)
    reserved_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active')
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    
    def __str__(self):
        return f"Reservation - {self.customer.full_name} - {self.plot.plot_number}"
    
    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(token_amount__gt=0),
                name='reservation_token_positive',
            ),
        ]


class Booking(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('confirmed', 'Confirmed'),
        ('active', 'Active'),
        ('cancelled', 'Cancelled'),
        ('completed', 'Completed'),
    ]
    
    SOURCE_CHOICES = [
        ('website', 'Website'),
        ('walk_in', 'Walk-In'),
        ('referral', 'Referral'),
        ('agent', 'Agent'),
        ('other', 'Other'),
    ]
    
    booking_id = models.CharField(max_length=20, unique=True, editable=False)
    idempotency_key = models.CharField(max_length=64, unique=True, null=True, blank=True)
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='bookings')
    plot = models.ForeignKey(Plot, on_delete=models.CASCADE, related_name='bookings')
    group = models.ForeignKey(BookingGroup, on_delete=models.SET_NULL, null=True, blank=True, related_name='bookings')
    receivable_account = models.ForeignKey(
        'finance.AccountHead', on_delete=models.PROTECT, null=True, blank=True,
        related_name='bookings_receivable',
        help_text='Accounts receivable control account for this booking.',
    )
    revenue_account = models.ForeignKey(
        'finance.AccountHead', on_delete=models.PROTECT, null=True, blank=True,
        related_name='bookings_revenue',
        help_text='Revenue account credited when the booking posts.',
    )
    booking_date = models.DateField(auto_now_add=True)
    total_amount = models.DecimalField(max_digits=15, decimal_places=2)
    advance_paid = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES, default='walk_in')
    agent = models.ForeignKey(
        'core.Agent', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='bookings'
    )
    cancellation_policy = models.ForeignKey(CancellationPolicy, on_delete=models.SET_NULL, null=True, blank=True)
    cancellation_fee = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    possession_date = models.DateField(null=True, blank=True)
    is_possession_taken = models.BooleanField(default=False)
    delivery_date = models.DateField(null=True, blank=True)
    delivered_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='bookings_delivered',
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='bookings_cancelled')
    cancelled_reason = models.CharField(max_length=100, blank=True)
    reopened_at = models.DateTimeField(null=True, blank=True)
    
    def save(self, *args, **kwargs):
        if not self.booking_id:
            from django.db import transaction
            from core.models import IdSequence
            with transaction.atomic():
                self.booking_id = IdSequence.allocate('BKG', Booking, 'booking_id')
        
        # Track status change for audit
        original = Booking.objects.filter(pk=self.pk).first() if self.pk else None
        if original is not None and original.status != self.status:
            from core.models import AuditLog
            AuditLog.objects.create(
                action='update',
                model_name='Booking',
                object_id=self.booking_id,
                description=f'Booking status changed from {original.status} to {self.status}'
            )

        super().save(*args, **kwargs)

        # Spec §3.12/§3.18: a customer becomes "mature" (linked to the shared
        # Accounts Receivable control head) on the confirmed transition — and
        # not before.
        if self.status == 'confirmed' and (original is None or original.status != 'confirmed'):
            self.customer.link_account_head()

    def post_to_ledger(self):
        """Bookings do not post at creation. Delivery posts the liability release."""
        return None

    @property
    def is_delivered(self):
        return self.delivery_date is not None

    @property
    def can_be_delivered(self):
        return (
            self.delivery_date is None
            and self.status in ('confirmed', 'active', 'completed')
        )

    @property
    def customer_advances_held(self):
        """Posted customer money held for this booking, net of posted refunds."""
        if not self.pk:
            return 0
        from finance.accounting import booking_net_advances
        return booking_net_advances(self, as_of=self.delivery_date)

    def mark_delivered(self, user=None, delivery_date=None):
        """Record delivery and release the booking's customer advances to revenue.

        Only a confirmed, active or completed booking can be delivered, and only once.
        The status change and the ledger journal are one transaction.
        """
        from datetime import date
        from django.core.exceptions import ValidationError
        from django.db import transaction
        from django.utils import timezone

        delivery_date = delivery_date or timezone.localdate()
        if isinstance(delivery_date, str):
            delivery_date = date.fromisoformat(delivery_date)
        if delivery_date > timezone.localdate():
            raise ValidationError({'delivery_date': 'Delivery date cannot be in the future.'})

        with transaction.atomic():
            booking = Booking.objects.select_for_update().select_related(
                'customer', 'plot'
            ).get(pk=self.pk)
            if booking.delivery_date is not None:
                raise ValidationError('This booking has already been delivered.')
            if booking.status not in ('confirmed', 'active', 'completed'):
                raise ValidationError(
                    'Only a confirmed, active or completed booking can be marked as delivered.'
                )
            booking.delivery_date = delivery_date
            booking.delivered_by = user
            booking.status = 'completed'
            booking.save(update_fields=[
                'delivery_date', 'delivered_by', 'status', 'updated_at',
            ])
            from finance.accounting import post_booking_delivery
            post_booking_delivery(booking, user=user)
        self.refresh_from_db()
        return self

    def delete(self, *args, **kwargs):
        from django.core.exceptions import ValidationError
        from finance.models import Voucher
        if self.pk and Voucher.objects.filter(
                reference_type='Booking', reference_id=self.pk).exists():
            raise ValidationError('A booking with a posted voucher cannot be deleted.')
        payment_ids = list(self.payments.values_list('pk', flat=True))
        if payment_ids and Voucher.objects.filter(
                reference_type='Payment', reference_id__in=payment_ids).exists():
            raise ValidationError('A booking with posted payment vouchers cannot be deleted.')
        refund_ids = list(self.refunds.values_list('pk', flat=True))
        if refund_ids and Voucher.objects.filter(
                reference_type='Refund', reference_id__in=refund_ids).exists():
            raise ValidationError('A booking with posted refund vouchers cannot be deleted.')
        return super().delete(*args, **kwargs)
    
    def __str__(self):
        return f"{self.booking_id} - {self.customer.full_name}"
    
    @property
    def remaining_balance(self):
        return self.total_amount - self.advance_paid

    def recalculate_advance_paid(self, save=True):
        """Set advance_paid from verified payments, less approved refunds."""
        from django.db.models import Sum
        verified = self.payments.filter(status='verified').aggregate(
            total=Sum('amount'))['total'] or Decimal('0.00')
        refunded = self.refunds.filter(
            status__in=['approved', 'processed'],
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
        amount = max(verified - refunded, Decimal('0.00'))
        amount = min(amount, self.total_amount)
        if save:
            Booking.objects.filter(pk=self.pk).update(advance_paid=amount)
            self.advance_paid = amount
        return amount

    @property
    def pending_payment_amount(self):
        if not self.pk:
            return Decimal('0.00')
        from django.db.models import Sum
        total = self.payments.filter(
            status__in=['pending', 'under_clearing'],
        ).aggregate(total=Sum('amount'))['total']
        return total or Decimal('0.00')

    @property
    def payment_progress(self):
        if self.total_amount > 0:
            return int((self.advance_paid / self.total_amount) * 100)
        return 0

    @property
    def agent_commission(self):
        """Commission earned by the sourcing agent on this booking."""
        if self.agent and self.agent.commission_rate:
            return (self.total_amount * self.agent.commission_rate) / 100
        return 0

    @property
    def payment_plan(self):
        """Human-readable payment plan label from the installment plan/group."""
        if hasattr(self, 'installment_plan') and self.installment_plan:
            plan = self.installment_plan
            return f"{plan.total_installments} {plan.get_frequency_display() or 'installments'}"
        group = self.group
        if group and group.payment_plan:
            return group.payment_plan
        return "Standard plan"

    @property
    def payment_plan_display(self):
        return self.payment_plan



    @property
    def amount_paid(self):
        """Verified money actually paid against this booking, net of refunds.

        Defaults to advance_paid (the single source of truth for the ledger);
        where verified Payment records exist, their sum is used instead so the
        figure reflects actual collections even when it exceeds advance_paid
        (which `recalculate_advance_paid` caps at `total_amount`).

        **Refunds are subtracted.** They were not, and that is finding F25: the
        only two readers of this property are the web and API *delivery* gates
        (`core/views.py::booking_deliver_view`,
        `BookingViewSet.deliver`), which compute
        `unpaid = total_amount - amount_paid` and demand an explicit
        `confirm_unpaid` when it is positive. Ignoring refunds overstated the
        money collected, so `unpaid` understated the debt — and a booking whose
        payments had largely been refunded could be delivered with no
        confirmation at all. `recalculate_advance_paid` has always netted off
        the same two refund statuses; this property simply disagreed with it.
        """
        from payments.models import Payment
        from django.db.models import Sum
        verified = Payment.objects.filter(booking=self, status='verified').aggregate(
            total=Sum('amount'))['total'] or Decimal('0.00')
        refunded = self.refunds.filter(
            status__in=['approved', 'processed'],
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
        net = max(verified - refunded, Decimal('0.00'))
        if net > 0:
            return net
        # No live verified money. Fall through to advance_paid so rows that
        # carry an advance without Payment rows (legacy/imported data) keep
        # reporting it rather than silently reading zero.
        return self.advance_paid

    @property
    def total_charges(self):
        """Applicable plot charges on this booking's plot (excl. base price)."""
        return self.plot.total_charges if hasattr(self.plot, 'total_charges') else 0

    def get_payment_plan_display(self):
        """Django template-compatible accessor for the payment plan."""
        return self.payment_plan


    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(total_amount__gt=0),
                name='booking_total_amount_positive',
            ),
            models.CheckConstraint(
                condition=models.Q(advance_paid__gte=0),
                name='booking_advance_non_negative',
            ),
        ]


class BookingTransfer(models.Model):
    PAYMENT_HANDLING_CHOICES = [
        ('transfer', 'Transfer to New Customer'),
        ('refund', 'Refund to Original Customer'),
    ]
    
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name='transfers')
    from_customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='transfers_out')
    to_customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='transfers_in')
    transfer_fee = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    previous_payments_handling = models.CharField(max_length=20, choices=PAYMENT_HANDLING_CHOICES, default='transfer')
    approved_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='transfers_approved')
    transfer_date = models.DateField(auto_now_add=True)
    notes = models.TextField(blank=True)
    
    def __str__(self):
        return f"Transfer {self.booking.booking_id}: {self.from_customer} → {self.to_customer}"


class BookingAmendment(models.Model):
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name='amendments')
    field_name = models.CharField(max_length=100)
    old_value = models.TextField()
    new_value = models.TextField()
    changed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    changed_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-changed_at']


class InstallmentPlanTemplate(models.Model):
    FREQUENCY_CHOICES = [
        ('monthly', 'Monthly'),
        ('quarterly', 'Quarterly'),
        ('half_yearly', 'Half-Yearly'),
        ('yearly', 'Yearly'),
    ]
    
    name = models.CharField(max_length=100)
    project = models.ForeignKey('properties.Project', on_delete=models.CASCADE, related_name='plan_templates')
    total_installments = models.PositiveIntegerField()
    frequency = models.CharField(max_length=20, choices=FREQUENCY_CHOICES, default='monthly')
    down_payment_percentage = models.DecimalField(max_digits=5, decimal_places=2, default=10.00)
    late_fee_per_day = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    grace_period_days = models.PositiveIntegerField(default=0)
    has_balloon_payment = models.BooleanField(default=False)
    balloon_installment_number = models.PositiveIntegerField(null=True, blank=True)
    balloon_multiplier = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['project', 'name']

    def __str__(self):
        return f"{self.name} - {self.total_installments} {self.frequency}"

    @property
    def plans_using_count(self):
        """Plans still pointing at this template.

        Most of a template's values are copied onto the plan at creation, but
        the three balloon fields are read **live** by
        ``InstallmentPlan.auto_generate``. So editing those changes what every
        one of these plans produces on its next regeneration, and deleting the
        template (``SET_NULL``) makes them regenerate flat, with no balloon.
        """
        return self.installmentplan_set.count()

    def assert_deletable(self):
        from django.core.exceptions import ValidationError
        used = self.plans_using_count
        if used:
            raise ValidationError(
                f"'{self.name}' cannot be deleted: {used} installment plan(s) "
                f"still reference it, and deleting it would make them regenerate "
                f"without their balloon payment. Deactivate it instead, which "
                f"keeps the history and stops it being offered again.")


class InstallmentPlan(models.Model):
    FREQUENCY_CHOICES = [
        ('monthly', 'Monthly'),
        ('quarterly', 'Quarterly'),
        ('half_yearly', 'Half-Yearly'),
        ('yearly', 'Yearly'),
    ]
    
    booking = models.OneToOneField(Booking, on_delete=models.CASCADE, related_name='installment_plan')
    template = models.ForeignKey(InstallmentPlanTemplate, on_delete=models.SET_NULL, null=True, blank=True)
    total_installments = models.PositiveIntegerField(default=12)
    installment_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    down_payment_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    start_date = models.DateField()
    frequency = models.CharField(max_length=20, choices=FREQUENCY_CHOICES, default='monthly')
    # 1-28 so every month has the day. The bound lives on the field rather than
    # in `InstallmentPlanForm.clean_due_day` because the form missed `0`
    # (`if day and ...` — zero is falsy, and PositiveIntegerField permits it)
    # and the serializer had no check at all. `auto_generate` catches the
    # resulting ValueError and falls back to the 28th, so an out-of-range value
    # was accepted and then silently applied as a different day (finding F21).
    # ModelForm and DRF's ModelSerializer both inherit field validators.
    due_day = models.PositiveIntegerField(
        default=1, help_text="Day of month for due date (1-28)",
        validators=[MinValueValidator(1), MaxValueValidator(28)],
    )
    late_fee_per_day = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    grace_period_days = models.PositiveIntegerField(default=0)
    total_late_fee_applied = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    is_active = models.BooleanField(default=True)
    #: Sticky flag, set the moment a human edits the plan or its installments by
    #: hand. Mirrors ``properties.Plot.price_overridden``: once a person has
    #: chosen the numbers, ``recalculate()`` stops spreading the remaining
    #: balance across them. Never cleared implicitly — only by regenerating.
    is_manually_edited = models.BooleanField(
        default=False,
        help_text='True when the schedule was set by hand; automatic '
                  'recalculation then leaves the amounts alone.')
    created_at = models.DateTimeField(auto_now_add=True)
    last_auto_processed = models.DateTimeField(null=True, blank=True)
    
    def __str__(self):
        return f"Plan for {self.booking.booking_id} - {self.total_installments} installments"
    
    @property
    def verified_paid_total(self):
        """Verified money allocated to this plan's installments."""
        from django.db.models import Sum
        from decimal import Decimal
        from payments.models import Payment
        return Payment.objects.filter(
            installment__plan=self, status='verified',
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

    def assert_deletable(self):
        """Refuse deletion while verified payments point at this plan.

        ``Payment.installment`` is ``SET_NULL``, so deleting a plan would
        silently detach verified payments from their schedule rather than
        failing. Mirrors the guards on project, office and payment deletion.
        """
        from django.core.exceptions import ValidationError
        from payments.models import Payment
        linked = Payment.objects.filter(
            installment__plan=self, status='verified').count()
        if linked:
            raise ValidationError(
                f'This plan cannot be deleted: {linked} verified payment(s) are '
                f'allocated to its installments. Reverse or reallocate those '
                f'payments first.')

    def renumber(self):
        """Number the installments 1..N in due-date order and sync the count.

        Done in two passes through a high, temporary range: ``(plan,
        installment_number)`` is unique, so assigning final numbers directly
        would collide with a row that has not been moved yet. The parking range
        starts above the current maximum, because ``installment_number`` is a
        ``PositiveIntegerField`` and cannot hold the negative offsets that would
        otherwise be the obvious choice.
        """
        from django.db.models import Max

        rows = list(self.installments.order_by('due_date', 'installment_number'))
        if rows:
            current_max = self.installments.aggregate(
                m=Max('installment_number'))['m'] or 0
            parking = max(current_max, len(rows)) + 1
            for offset, inst in enumerate(rows):
                self.installments.filter(pk=inst.pk).update(
                    installment_number=parking + offset)
            for number, inst in enumerate(rows, start=1):
                self.installments.filter(pk=inst.pk).update(
                    installment_number=number)
        if self.total_installments != len(rows):
            self.total_installments = len(rows)
            self.save(update_fields=['total_installments'])

    def mark_manually_edited(self):
        if not self.is_manually_edited:
            self.is_manually_edited = True
            self.save(update_fields=['is_manually_edited'])

    def auto_generate(self):
        """Generate all installments based on plan configuration."""
        from datetime import date, timedelta
        from dateutil.relativedelta import relativedelta
        
        remaining = self.booking.total_amount - self.down_payment_amount
        self.installments.all().delete()
        
        for i in range(1, self.total_installments + 1):
            if self.frequency == 'monthly':
                due = self.start_date + relativedelta(months=i)
            elif self.frequency == 'quarterly':
                due = self.start_date + relativedelta(months=i * 3)
            elif self.frequency == 'half_yearly':
                due = self.start_date + relativedelta(months=i * 6)
            else:
                due = self.start_date + relativedelta(years=i)
            
            # Adjust to due_day
            try:
                due = due.replace(day=min(self.due_day, 28))
            except ValueError:
                due = due.replace(day=28)
            
            # Balloon payment
            amount = self.installment_amount
            if self.template and self.template.has_balloon_payment and i == self.template.balloon_installment_number:
                amount *= self.template.balloon_multiplier
            
            Installment.objects.create(
                plan=self,
                installment_number=i,
                due_date=due,
                amount=amount,
                status='pending'
            )

    def refresh_statuses(self):
        """Re-derive each installment's status from what has been paid.

        The status-only half of :meth:`recalculate`, used for a manually edited
        plan where the amounts are whatever a human entered and must be left
        alone.
        """
        from datetime import date

        for inst in self.installments.all():
            total = inst.amount + inst.late_fee
            if total > 0 and inst.paid_amount >= total:
                inst.status = 'paid'
                inst.paid_date = inst.paid_date or timezone.localdate()
            elif inst.paid_amount > 0:
                inst.status = 'partial'
                inst.paid_date = None
            else:
                inst.status = 'pending'
                inst.paid_date = None
            inst.save(update_fields=['status', 'paid_date', 'updated_at'])

    def recalculate(self):
        """Recalculate the plan so unpaid installments cover exactly the
        booking's current remaining balance, preserving paid installments
        and the schedule (count and due dates). Called automatically after
        every payment is recorded, verified, or reversed.

        A **manually edited** plan is exempt from the amount-spreading half: the
        schedule is whatever the user entered, so rewriting it on the next
        payment would silently discard their work. Statuses are still refreshed
        so rows keep flipping to partial/paid as money arrives.
        """
        from datetime import date
        from decimal import Decimal

        if self.is_manually_edited:
            self.refresh_statuses()
            return

        remaining = self.booking.remaining_balance
        unpaid = list(
            self.installments.exclude(status='paid').order_by('installment_number')
        )
        n = len(unpaid)
        if n == 0:
            return

        if remaining <= 0:
            # Fully paid: settle every unpaid installment.
            for inst in unpaid:
                inst.paid_amount = inst.amount + inst.late_fee
                inst.status = 'paid'
                inst.paid_date = inst.paid_date or timezone.localdate()
                inst.save()
            return

        # Money already allocated to partially-paid installments stays put;
        # the remaining balance is spread evenly across all unpaid ones.
        allocated = sum((inst.paid_amount for inst in unpaid), Decimal('0'))
        target_total = remaining + allocated
        base = (target_total / n).quantize(Decimal('0.01'))
        base = Decimal(base)
        # The last row absorbs the rounding remainder.
        last = target_total - base * (n - 1)

        # `Installment` carries a `amount__gt=0` check constraint, and the even
        # spread above can produce a zero or negative row whenever the balance
        # is too small for the row count: 0.10 over 30 rows quantizes `base` to
        # 0.00, and 0.29 over 30 rows rounds `base` up to 0.01 so `last` lands
        # on 0.00. Either way `inst.save()` raised IntegrityError — a 500 on an
        # ordinary payment (finding F23 / BOOK-EC-10).
        amounts = None
        if base <= 0 or last <= 0:
            total_paisa = int((target_total * 100).to_integral_value(
                rounding=ROUND_HALF_UP))
            if total_paisa < n:
                # Fewer paisa than rows. Every row must stay strictly positive,
                # so each takes the one-paisa minimum; the plan total rounds up
                # to n paisa, which is the only outcome the constraint allows.
                amounts = [Decimal('0.01')] * n
            else:
                share = total_paisa // n
                amounts = [Decimal(share) / 100] * (n - 1)
                amounts.append(Decimal(total_paisa - share * (n - 1)) / 100)

        for idx, inst in enumerate(unpaid):
            if amounts is not None:
                inst.amount = amounts[idx]
            elif idx < n - 1:
                inst.amount = base
            else:
                inst.amount = last
            if inst.paid_amount >= inst.amount:
                inst.status = 'paid'
                inst.paid_date = inst.paid_date or timezone.localdate()
            elif inst.paid_amount > 0:
                inst.status = 'partial'
            else:
                inst.status = 'pending'
            inst.save()

    class Meta:
        verbose_name_plural = 'Installment Plans'


class LateFeeConfiguration(models.Model):
    CALCULATION_CHOICES = [
        ('per_day', 'Per Day Fixed'),
        ('per_day_percentage', 'Percentage Per Day'),
        ('monthly_percentage', 'Monthly Percentage'),
        ('tiered', 'Tiered'),
    ]
    
    plan = models.OneToOneField(InstallmentPlan, on_delete=models.CASCADE, related_name='late_fee_config')
    calculation_method = models.CharField(max_length=20, choices=CALCULATION_CHOICES, default='per_day')
    rate = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    max_late_fee_per_installment = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    min_late_fee = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    waiver_allowed = models.BooleanField(default=True)
    tiered_rules = models.JSONField(blank=True, default=dict)


class InstallmentReschedule(models.Model):
    """An audited change to a schedule — one row, or the whole remaining tail.

    ``installment`` identifies a single-row due-date change; when it is **null**
    the row records a **plan-level restructure**, which is what
    ``new_installment_count`` / ``new_installment_amount`` describe. Those two
    fields and the nullable FK were in the model from the start and never
    written by anything — this is the use they were shaped for.
    """
    REASONS = [
        ('customer_request', 'Customer Request'),
        ('financial_hardship', 'Financial Hardship'),
        ('system_error', 'System Error'),
        ('other', 'Other'),
    ]

    plan = models.ForeignKey(InstallmentPlan, on_delete=models.CASCADE, related_name='reschedules')
    installment = models.ForeignKey('Installment', on_delete=models.CASCADE, null=True, blank=True)
    original_due_date = models.DateField()
    new_due_date = models.DateField()
    reason = models.CharField(max_length=30, choices=REASONS)
    approved_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    rescheduled_at = models.DateTimeField(auto_now_add=True)
    new_installment_count = models.PositiveIntegerField(null=True, blank=True)
    new_installment_amount = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    notes = models.TextField(
        blank=True,
        help_text='Free-text detail alongside the structured reason. Permanent.')
    replaced_snapshot = models.JSONField(
        default=list, blank=True,
        help_text='The installment rows this change removed, so what was '
                  'discarded stays inspectable.')

    class Meta:
        ordering = ['-rescheduled_at']

    def __str__(self):
        if self.installment_id:
            return f'Reschedule of installment {self.installment_id}'
        return f'Restructure of plan {self.plan_id} into {self.new_installment_count}'

    @property
    def is_plan_level(self):
        return self.installment_id is None

    def delete(self, *args, **kwargs):
        from django.core.exceptions import ValidationError
        raise ValidationError(
            'Schedule-change records are an audit trail and cannot be deleted.')


class InstallmentQuerySet(models.QuerySet):
    """Queryset helpers for installments.

    ``overdue()`` exists because the ``'overdue'`` **status** is a trap: it is a
    member of ``STATUS_CHOICES`` but **no application code ever assigns it**, and
    every ``refresh_statuses()`` / ``recalculate_paid_amount()`` pass rewrites a
    row to pending/partial/paid. Several readers — the receivables aging report,
    the dashboard counter, the AI context builder — filtered on it and therefore
    reported **zero** defaulters while installments sat months past due
    (finding F10). Derive it instead: past the due date and not settled. That
    needs no background job and cannot quietly stop working.
    """

    def overdue(self, as_of=None):
        # `timezone.localdate()`, not `date.today()`: the container clock is UTC
        # and the business runs Asia/Karachi, so for the first five hours of
        # every local day `date.today()` returns yesterday and an installment
        # that fell due at local midnight is excluded from the overdue set.
        as_of = as_of or timezone.localdate()
        return self.filter(due_date__lt=as_of).exclude(status='paid')

    def settled(self):
        return self.filter(status='paid')


class Installment(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('paid', 'Paid'),
        #: Never written by application code — see InstallmentQuerySet.overdue().
        #: Retained only because historical rows and seed data carry it.
        ('overdue', 'Overdue'),
        ('partial', 'Partial'),
    ]

    objects = InstallmentQuerySet.as_manager()

    plan = models.ForeignKey(InstallmentPlan, on_delete=models.CASCADE, related_name='installments')
    receivable_account = models.ForeignKey(
        'finance.AccountHead', on_delete=models.PROTECT, null=True, blank=True,
        related_name='installments_receivable',
        help_text='Accounts receivable account linked to this installment.',
    )
    installment_number = models.PositiveIntegerField()
    due_date = models.DateField()
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    late_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    paid_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    paid_date = models.DateField(null=True, blank=True)
    payment_allocation = models.JSONField(blank=True, default=dict, help_text="Audit trail of which payments covered this installment")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    def save(self, *args, **kwargs):
        if self.receivable_account_id is None and self.plan_id:
            booking = self.plan.booking
            if booking.receivable_account_id:
                self.receivable_account = booking.receivable_account
            else:
                from finance.accounting import receivable_head
                self.receivable_account = receivable_head()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Installment {self.installment_number} - {self.plan.booking.booking_id}"
    
    @property
    def remaining_amount(self):
        return (self.amount + self.late_fee) - self.paid_amount

    @property
    def pending_payment_amount(self):
        if not self.pk:
            return Decimal('0.00')
        from django.db.models import Sum
        total = self.payments.filter(
            status__in=['pending', 'under_clearing'],
        ).aggregate(total=Sum('amount'))['total']
        return total or Decimal('0.00')

    @property
    def payment_pending_verification(self):
        return self.pending_payment_amount > 0 and self.status != 'paid'

    @property
    def display_status(self):
        if self.payment_pending_verification:
            return 'Payment pending verification'
        return self.get_status_display()

    def recalculate_paid_amount(self, save=True):
        """Set paid_amount from verified payments linked to this installment."""
        from django.db.models import Sum
        verified = self.payments.filter(status='verified').aggregate(
            total=Sum('amount'))['total'] or Decimal('0.00')
        total = self.amount + self.late_fee
        paid = min(verified, total)
        self.paid_amount = paid
        if total > 0 and paid >= total:
            self.status = 'paid'
            latest = self.payments.filter(
                status='verified').order_by('-payment_date').first()
            self.paid_date = latest.payment_date if latest else self.paid_date
        elif paid > 0:
            self.status = 'partial'
            self.paid_date = None
        else:
            self.status = 'pending'
            self.paid_date = None
        if save:
            self.save(update_fields=[
                'paid_amount', 'status', 'paid_date', 'updated_at',
            ])
        return paid

    @property
    def verified_paid_total(self):
        """Verified money paid against this installment, before capping.

        ``paid_amount`` is capped at ``amount + late_fee``, so it cannot be used
        to decide whether lowering the amount would strand money.
        """
        from django.db.models import Sum
        from decimal import Decimal
        return self.payments.filter(status='verified').aggregate(
            total=Sum('amount'))['total'] or Decimal('0.00')

    def assert_deletable(self):
        """Refuse deletion while a verified payment points at this row.

        ``Payment.installment`` is ``SET_NULL``, so a delete would silently
        orphan the payment and cascade away its ``PaymentAllocation``,
        ``PaymentReminder`` and reschedule history instead of failing.
        """
        from django.core.exceptions import ValidationError
        linked = self.payments.filter(status='verified').count()
        if linked:
            raise ValidationError(
                f'Installment #{self.installment_number} cannot be deleted: '
                f'{linked} verified payment(s) are allocated to it. Reverse or '
                f'reallocate those payments first.')

    def assert_amount_covers_payments(self, amount):
        """Refuse an amount below what has already been verified against it."""
        from django.core.exceptions import ValidationError
        paid = self.verified_paid_total
        if amount is not None and paid and amount < paid:
            raise ValidationError({
                'amount': f'Amount cannot be less than the Rs. {paid} already '
                          f'verified against this installment.',
            })
    
    class Meta:
        ordering = ['due_date']
        unique_together = ['plan', 'installment_number']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name='installment_amount_positive',
            ),
            models.CheckConstraint(
                condition=models.Q(paid_amount__gte=0),
                name='installment_paid_non_negative',
            ),
        ]


class PaymentReminder(models.Model):
    TYPE_CHOICES = [
        ('upcoming', 'Upcoming Due Reminder'),
        ('overdue', 'Overdue Reminder'),
        ('grace_period', 'Grace Period Ending'),
        ('late_fee', 'Late Fee Applied'),
    ]
    
    installment = models.ForeignKey(Installment, on_delete=models.CASCADE, related_name='reminders')
    reminder_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    sent_at = models.DateTimeField(auto_now_add=True)
    sent_via = models.CharField(max_length=20, choices=[('sms', 'SMS'), ('email', 'Email'), ('both', 'Both')])
    message = models.TextField()
    delivery_status = models.CharField(max_length=20, default='pending')


class EarlySettlement(models.Model):
    plan = models.ForeignKey(InstallmentPlan, on_delete=models.CASCADE, related_name='early_settlements')
    remaining_installments = models.PositiveIntegerField()
    total_remaining_amount = models.DecimalField(max_digits=15, decimal_places=2)
    discount_percentage = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    discount_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    settlement_amount = models.DecimalField(max_digits=15, decimal_places=2)
    approved = models.BooleanField(default=False)
    settled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)