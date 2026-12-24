import re

from django.core.validators import MinValueValidator
from django.db import models
from django.contrib.auth.models import User
from decimal import Decimal

# Single source of truth for size conversions (one place, reused by forms,
# serializers, read-only previews). 1 marla = 272.25 sq ft; 1 sq yard = 9 sq ft.
MARLA_TO_SQFT = Decimal('272.25')
SQYARD_TO_SQFT = Decimal('9')


def parse_phase_number(name):
    """Return N for a society-style phase name like "Phase 3", else None."""
    match = re.fullmatch(r'\s*Phase\s+(\d+)\s*', name or '', re.IGNORECASE)
    return int(match.group(1)) if match else None


class Project(models.Model):
    STATUS_CHOICES = [
        ('coming_soon', 'Coming Soon'),
        ('booking_open', 'Booking Open'),
        ('under_construction', 'Under Construction'),
        ('completed', 'Completed'),
        ('inactive', 'Inactive'),
    ]

    #: Statuses whose plots may still be booked or reserved. A Completed or
    #: Inactive project is closed for new sales, so its plots must not appear in
    #: the booking and reservation pickers. Mirrors the naming of
    #: ``Plot.CREATABLE_STATUSES``, and formalises the closed-set rule already
    #: applied by ``properties.forms.get_project_phase_errors``.
    BOOKABLE_STATUSES = ['coming_soon', 'booking_open', 'under_construction']
    CLOSED_STATUSES = ['completed', 'inactive']

    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    location = models.CharField(max_length=200)
    total_plots = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='booking_open')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return self.name
    
    @property
    def available_plots(self):
        return self.plots.filter(status='available').count()
    
    @property
    def booked_plots(self):
        return self.plots.filter(status__in=['booked', 'reserved']).count()
    
    @property
    def sold_plots(self):
        return self.plots.filter(status='sold').count()
    
    class Meta:
        verbose_name_plural = 'Projects'


class ProjectPhase(models.Model):
    STATUS_CHOICES = [
        ('coming_soon', 'Coming Soon'),
        ('booking_open', 'Booking Open'),
        ('inactive', 'Inactive'),
    ]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='phases')
    phase_number = models.PositiveIntegerField(
        validators=[MinValueValidator(1)],
        help_text='Society-style phase number, for example 3 in Phase 3',
    )
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    launch_date = models.DateField(null=True, blank=True)
    total_plots = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='booking_open')
    price_per_marla = models.DecimalField(max_digits=15, decimal_places=2, default=0)

    def __str__(self):
        return f"{self.project.name} - {self.name}"

    @property
    def is_sold_out(self):
        """Derived status: every plot in the phase is sold and capacity exists."""
        total = self.total_plots or 0
        if not self.pk:
            return False
        return total > 0 and self.plots.filter(status='sold').count() == total

    class Meta:
        ordering = ['project', 'phase_number', 'name']
        constraints = [
            models.UniqueConstraint(
                fields=['project', 'phase_number'],
                name='uniq_project_phase_number',
            ),
        ]


class PlotFeature(models.Model):
    name = models.CharField(max_length=100)
    icon = models.CharField(max_length=50, blank=True)
    
    def __str__(self):
        return self.name


class PlotDocument(models.Model):
    plot = models.ForeignKey('Plot', on_delete=models.CASCADE, related_name='documents')
    title = models.CharField(max_length=100)
    file = models.FileField(upload_to='plot_documents/%Y/%m/')
    uploaded_at = models.DateTimeField(auto_now_add=True)


class Plot(models.Model):
    STATUS_CHOICES = [
        ('available', 'Available'),
        ('reserved', 'Reserved'),
        ('on_hold', 'On Hold'),
        ('booked', 'Booked'),
        ('sold', 'Sold'),
        ('cancelled', 'Cancelled'),
    ]
    
    TYPE_CHOICES = [
        ('residential', 'Residential'),
        ('commercial', 'Commercial'),
        ('industrial', 'Industrial'),
    ]

    FACING_CHOICES = [
        ('N', 'N'), ('S', 'S'), ('E', 'E'), ('W', 'W'),
        ('NE', 'NE'), ('NW', 'NW'), ('SE', 'SE'), ('SW', 'SW'),
    ]
    # Statuses a user may set directly on create; booked/sold/cancelled are
    # reserved for the booking/payment flow.
    CREATABLE_STATUSES = ['available', 'on_hold', 'reserved']

    # Statuses only the booking/payment flow may assign. A plot reaches these
    # through `Booking`/`Payment`, never through a hand-made status change —
    # which is why the web form refuses to edit a plot once it is in one
    # (`core.views.plot_edit_view`).
    FLOW_MANAGED_STATUSES = ['booked', 'sold']

    # Legal targets for a *manual* status change (the `change_status` API
    # action). The web has no equivalent control: `plot_edit_view` simply
    # refuses to open a booked or sold plot, so the same shape is expressed
    # here as "no transition in or out of a flow-managed status".
    #
    # Note this is deliberately NOT enforced in `save()` — the booking and
    # payment flows assign `booked`/`sold`/`available` directly and must stay
    # free to do so.
    MANUAL_STATUS_TRANSITIONS = {
        'available': {'reserved', 'on_hold', 'cancelled'},
        'reserved': {'available', 'on_hold', 'cancelled'},
        'on_hold': {'available', 'reserved', 'cancelled'},
        'cancelled': {'available', 'on_hold'},
        'booked': set(),
        'sold': set(),
    }

    plot_number = models.CharField(max_length=50)
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='plots')
    phase = models.ForeignKey(ProjectPhase, on_delete=models.SET_NULL, null=True, blank=True, related_name='plots')
    plot_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default='residential')
    size_marla = models.DecimalField(max_digits=10, decimal_places=2, help_text="Size in Marla")
    size_sqft = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True, help_text="Size in Square Feet")
    price = models.DecimalField(max_digits=15, decimal_places=2)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='available')
    block = models.CharField(max_length=50, blank=True, help_text="Block/Sector e.g. A, B, C")
    street_number = models.CharField(max_length=20, blank=True)
    is_corner = models.BooleanField(default=False)
    is_park_facing = models.BooleanField(default=False)
    facing_direction = models.CharField(max_length=20, choices=FACING_CHOICES, blank=True, help_text="North/South/East/West and diagonals")
    price_overridden = models.BooleanField(default=False, help_text="True when the price was set manually, not auto-calculated from phase price per marla")
    features = models.ManyToManyField(PlotFeature, blank=True)
    holding_deposit = models.DecimalField(max_digits=15, decimal_places=2, default=0, help_text="Required token/holding amount")
    development_charge = models.DecimalField(max_digits=15, decimal_places=2, default=0, help_text="Development/infrastructure charge payable by the buyer")
    lease_charge = models.DecimalField(max_digits=15, decimal_places=2, default=0, help_text="Lease/registration charge payable by the buyer")
    other_charges = models.DecimalField(max_digits=15, decimal_places=2, default=0, help_text="Other one-off plot charges (e.g. documentation)")
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return f"{self.project.name} - {self.plot_number}"

    @classmethod
    def manual_transition_error(cls, current, target):
        """Return why `current -> target` is not a legal manual change, or None.

        Same-status is a no-op, not an error: a caller re-asserting the state
        it already sees should not get a 400.
        """
        if current == target:
            return None
        allowed = cls.MANUAL_STATUS_TRANSITIONS.get(current, set())
        if target in allowed:
            return None
        labels = dict(cls.STATUS_CHOICES)
        if current in cls.FLOW_MANAGED_STATUSES:
            return (
                f'This plot is {labels.get(current, current)}. Its status is set by '
                f'the booking and payment flow — cancel or refund the booking '
                f'instead of changing the plot by hand.'
            )
        if target in cls.FLOW_MANAGED_STATUSES:
            return (
                f'{labels.get(target, target)} can only be set by the booking and '
                f'payment flow, not by a direct status change.'
            )
        readable = ', '.join(sorted(allowed)) or 'none'
        return (
            f'Cannot change a {labels.get(current, current)} plot to '
            f'{labels.get(target, target)}. Allowed: {readable}.'
        )
    
    @property
    def total_charges(self):
        """Sum of all additional plot charges (excluding base price)."""
        from decimal import Decimal
        return (
            Decimal(self.development_charge or 0)
            + Decimal(self.lease_charge or 0)
            + Decimal(self.other_charges or 0)
        )

    @property
    def total_cost(self):
        """Full payable price for the plot = base price + all charges.

        Single source of truth for 'total plot cost' used by bookings,
        payment screens, receipts, customer statements, and reports so
        nothing double-counts or omits a charge.
        """
        from decimal import Decimal
        return Decimal(self.price or 0) + self.total_charges

    class Meta:
        unique_together = ['project', 'block', 'plot_number']
        ordering = ['project', 'block', 'plot_number']
        indexes = [
            models.Index(fields=['status']),
            models.Index(fields=['project', 'status']),
        ]


class ProjectMilestone(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('in_progress', 'In Progress'),
        ('completed', 'Completed'),
        ('delayed', 'Delayed'),
    ]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='milestones')
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    target_date = models.DateField(null=True, blank=True)
    completed_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    start_date = models.DateField(null=True, blank=True, help_text='Planned start date')
    milestone_type = models.CharField(
        max_length=20,
        choices=[
            ('construction', 'Construction'),
            ('payment', 'Payment'),
            ('development', 'Development'),
            ('documentation', 'Documentation'),
            ('handover', 'Handover'),
            ('other', 'Other'),
        ],
        default='construction',
        help_text='Category of this milestone'
    )
    completion_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0, blank=True, null=True, help_text='Completion % (0-100)')
    progress_date = models.DateField(null=True, blank=True, help_text='Date of last progress/completion update')
    order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.project.name} — {self.title}"

    class Meta:
        ordering = ['order', 'target_date']


class PriceHistory(models.Model):
    plot = models.ForeignKey(Plot, on_delete=models.CASCADE, related_name='price_history')
    old_price = models.DecimalField(max_digits=15, decimal_places=2)
    new_price = models.DecimalField(max_digits=15, decimal_places=2)
    change_reason = models.CharField(max_length=100, blank=True)
    changed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    changed_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        verbose_name_plural = 'Price Histories'
        ordering = ['-changed_at']


class PlotImport(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    file = models.FileField(upload_to='plot_imports/')
    uploaded_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=20, choices=[
        ('pending', 'Pending'),
        ('processing', 'Processing'),
        ('completed', 'Completed'),
        ('failed', 'Failed'),
    ], default='pending')
    error_log = models.TextField(blank=True)
    plots_created = models.PositiveIntegerField(default=0)
    plots_failed = models.PositiveIntegerField(default=0)