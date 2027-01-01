from decimal import Decimal

from rest_framework import serializers

from .models import (
    Project, ProjectPhase, Plot, PriceHistory, PlotFeature, ProjectMilestone,
    MARLA_TO_SQFT, SQYARD_TO_SQFT, MARLA_TO_SQYARD, resolve_rate,
)


class PlotFeatureSerializer(serializers.ModelSerializer):
    class Meta:
        model = PlotFeature
        fields = ['id', 'name', 'icon']


class PlotSerializer(serializers.ModelSerializer):
    project_name = serializers.CharField(source='project.name', read_only=True)
    project_phase_name = serializers.CharField(source='phase.name', read_only=True, allow_null=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    plot_type_display = serializers.CharField(source='get_plot_type_display', read_only=True)
    # Size is entered as a unit + value; marla/sqft are derived server-side and
    # exposed read-only (users cannot write them).
    size_unit = serializers.ChoiceField(
        choices=[('marla', 'Size in Marla'), ('sqyards', 'Size in Square Yards')], write_only=True,
    )
    size_value = serializers.DecimalField(max_digits=12, decimal_places=2, write_only=True)
    size_marla = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    size_sqft = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True, allow_null=True)
    # Price is optional on input: auto-calculated from the phase, or set manually.
    price = serializers.DecimalField(max_digits=15, decimal_places=2, required=False, allow_null=True)

    class Meta:
        model = Plot
        fields = ['id', 'plot_number', 'project', 'project_name', 'phase', 'block',
                  'street_number', 'project_phase_name', 'plot_type', 'plot_type_display',
                  'size_unit', 'size_value', 'size_marla', 'size_sqft',
                  'price', 'price_overridden', 'holding_deposit', 'status',
                  'status_display', 'is_corner', 'is_park_facing', 'facing_direction',
                  'features', 'description', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']
        # No auto UniqueTogetherValidator: the friendly check in validate() reports
        # duplicates under plot_number; the DB constraint stays as the backstop.
        validators = []

    def validate_size_value(self, value):
        if value is None or value <= 0:
            raise serializers.ValidationError('Size must be greater than 0')
        return value

    def _resolve_size(self, unit, value):
        """One place for the size conversion (reuses the model constants)."""
        value = Decimal(value)
        if unit == 'sqyards':
            sqft = (value * SQYARD_TO_SQFT).quantize(Decimal('0.01'))
            marla = (sqft / MARLA_TO_SQFT).quantize(Decimal('0.01'))
        else:
            marla = value.quantize(Decimal('0.01'))
            sqft = (marla * MARLA_TO_SQFT).quantize(Decimal('0.01'))
        return marla, sqft

    def validate(self, attrs):
        # Size: only resolve if both unit and value provided (create) or on full update.
        size_unit = attrs.get('size_unit')
        size_value = attrs.get('size_value')
        if size_unit is not None and size_value is not None:
            marla, sqft = self._resolve_size(size_unit, size_value)
            attrs['size_marla'] = marla
            attrs['size_sqft'] = sqft
        else:
            # On partial update without size fields: keep existing derived sizes.
            if self.instance:
                attrs['size_marla'] = self.instance.size_marla
                attrs['size_sqft'] = self.instance.size_sqft
        attrs.pop('size_unit', None)
        attrs.pop('size_value', None)

        marla = attrs.get('size_marla')
        project = attrs.get('project', getattr(self.instance, 'project', None) if self.instance else None)
        phase = attrs.get('phase', getattr(self.instance, 'phase', None) if self.instance else None)

        if phase is not None and project is not None and phase.project_id != project.id:
            raise serializers.ValidationError({'phase': 'The phase must belong to the selected project.'})
        if phase is None and project is not None and project.phases.exists():
            raise serializers.ValidationError({'phase': 'Select a phase: this project has phases defined.'})
        if phase is not None:
            existing = phase.plots.count()
            if self.instance and self.instance.phase_id == phase.pk:
                existing -= 1
            if existing + 1 > phase.total_plots:
                raise serializers.ValidationError(
                    {'phase': f'Phase capacity reached: this phase allows {phase.total_plots} plots.'}
                )

        # Price: auto-fill from the phase on create only. Once a plot exists the
        # stored price is a snapshot and is never recalculated from the phase.
        manual_price = 'price' in attrs
        if self.instance is not None:
            if not manual_price:
                attrs['price'] = self.instance.price
                attrs['price_overridden'] = getattr(self.instance, 'price_overridden', False)
            else:
                price = attrs.get('price')
                if price is None or price <= 0:
                    raise serializers.ValidationError({'price': 'Price must be greater than 0.'})
                attrs['price_overridden'] = True
        elif not manual_price:
            if phase is not None and phase.price_per_marla:
                attrs['price'] = phase.price_for_size(
                    marla, attrs.get('size_sqft'), size_unit)
                attrs['price_overridden'] = False
            else:
                raise serializers.ValidationError(
                    {'price': 'Price must be greater than 0. It is auto-calculated from the phase '
                              'price per marla, or set a manual price.'}
                )
        else:
            price = attrs.get('price')
            if price is None or price <= 0:
                raise serializers.ValidationError({'price': 'Price must be greater than 0.'})
            attrs['price_overridden'] = True

        # On partial update, only validate holding_deposit if it's being changed.
        if 'holding_deposit' in attrs or self.instance is None:
            deposit = attrs.get('holding_deposit', getattr(self.instance, 'holding_deposit', None) if self.instance else None)
            if deposit is None or deposit <= 0:
                raise serializers.ValidationError({'holding_deposit': 'Holding deposit must be greater than 0.'})
            if deposit > attrs['price']:
                raise serializers.ValidationError({'holding_deposit': 'Holding deposit cannot exceed the price.'})

        # Friendly uniqueness check (kept in the serializer so the message lands on
        # plot_number instead of DRF's non-field unique-together error).
        if project is not None and attrs.get('plot_number'):
            dup = Plot.objects.filter(
                project=project,
                block=attrs.get('block') or '',
                plot_number=attrs.get('plot_number'),
            )
            if self.instance is not None:
                dup = dup.exclude(pk=self.instance.pk)
            if dup.exists():
                raise serializers.ValidationError(
                    {'plot_number': 'A plot with this number already exists in this project and block. '
                                    'Plot numbers must be unique per project and block.'}
                )

        if self.instance is None and attrs.get('status', 'available') in ('booked', 'sold', 'cancelled'):
            raise serializers.ValidationError(
                {'status': 'Booked, Sold and Cancelled can only be set by the booking/payment flow.'}
            )

        return attrs


class PlotDetailSerializer(serializers.ModelSerializer):
    """Detailed plot with price history and full related data."""
    project_name = serializers.CharField(source='project.name', read_only=True)
    project_phase_name = serializers.CharField(source='phase.name', read_only=True, allow_null=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    plot_type_display = serializers.CharField(source='get_plot_type_display', read_only=True)
    features = PlotFeatureSerializer(many=True, read_only=True)
    price_history = serializers.SerializerMethodField()

    class Meta:
        model = Plot
        fields = ['id', 'plot_number', 'project', 'project_name', 'phase',
                  'project_phase_name', 'plot_type', 'plot_type_display',
                  'size_marla', 'size_sqft', 'price', 'price_overridden',
                  'holding_deposit', 'status', 'status_display', 'block', 'street_number',
                  'is_corner', 'is_park_facing', 'facing_direction', 'features',
                  'price_history', 'description', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']

    def get_price_history(self, obj):
        history = PriceHistory.objects.filter(plot=obj).order_by('-changed_at')[:10]
        return PriceHistorySerializer(history, many=True).data


class PriceHistorySerializer(serializers.ModelSerializer):
    changed_by_name = serializers.CharField(source='changed_by.username', read_only=True, allow_null=True)

    class Meta:
        model = PriceHistory
        fields = ['id', 'plot', 'old_price', 'new_price', 'change_reason',
                  'changed_by', 'changed_by_name', 'changed_at']
        read_only_fields = ['id', 'changed_at']


class ProjectPhaseSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)  # writable so nested edits can reference existing phases
    available_plots = serializers.SerializerMethodField()
    is_sold_out = serializers.ReadOnlyField()
    # The model field carries `default=0`, so ModelSerializer made this
    # optional and a phase could be created with no price at all. The web form
    # (`ProjectPhaseForm.clean_price_per_marla`) demands > 0, so such a project
    # could not then be edited through the UI — the page just re-rendered with
    # "Price per marla must be greater than 0". Declared explicitly so the two
    # agree. Partial updates still skip it (DRF drops `required` when
    # `partial=True`).
    #
    # A rate may instead be given as `rate_value` + `rate_unit`, so
    # `price_per_marla` is no longer required on its own — `validate` insists
    # on one of the two and derives the stored rate from whichever arrived.
    price_per_marla = serializers.DecimalField(
        max_digits=15, decimal_places=2, required=False)
    rate_value = serializers.DecimalField(
        max_digits=15, decimal_places=2, required=False, allow_null=True,
        help_text='Rate in `rate_unit`. Converted to `price_per_marla`, which '
                  'remains the stored, authoritative rate.')
    price_per_sqyard = serializers.ReadOnlyField()

    class Meta:
        model = ProjectPhase
        fields = ['id', 'project', 'phase_number', 'name', 'description', 'launch_date',
                  'total_plots', 'available_plots', 'is_sold_out', 'price_per_marla',
                  'rate_value', 'rate_unit', 'price_per_sqyard', 'status']
        # Friendly duplicate message is raised from validate(); keep the DB
        # constraint as the backstop.
        validators = []

    def get_available_plots(self, obj):
        return obj.plots.filter(status='available').count()

    def _stored_phase(self, attrs):
        """The phase being edited, or None when this creates one."""
        return self.instance

    def _resolve_rate(self, attrs):
        """Derive the stored rate fields from whichever rate shape arrived.

        On an edit the incoming fields are compared with the stored phase, so a
        client can send back a whole object it read and have only the field it
        changed take effect. Combinations that contradict each other are
        refused rather than guessed at: a wrong guess prices plots wrongly.
        """
        stored = self._stored_phase(attrs)
        value = attrs.pop('rate_value', None)
        price = attrs.pop('price_per_marla', None)
        sent_unit = attrs.pop('rate_unit', None)
        unit = sent_unit or (stored.rate_unit if stored else 'marla')

        if stored is not None:
            unit_changed = unit != stored.rate_unit
            # Sent on its own, an unchanged value still counts if the stored
            # price has drifted from it: the client is restating the rate.
            if value == stored.rate_value and not unit_changed and (
                    price is not None or stored.entered_rate == value):
                value = None
            if price == stored.price_per_marla:
                price = None
            if value is None and price is None:
                if unit_changed:
                    raise serializers.ValidationError(
                        {'rate_unit': 'Send rate_value together with a new rate_unit.'})
                return attrs
        elif value is None and price is None:
            # A new phase nested in a partial project update is refused by
            # `ProjectSerializer.validate`, which has the better message.
            if not getattr(self.root, 'partial', False):
                raise serializers.ValidationError(
                    {'price_per_marla': 'Price per marla must be greater than 0'})
            return attrs

        if value is None:
            if sent_unit == 'sqyards':
                raise serializers.ValidationError(
                    {'rate_unit': 'price_per_marla is always per marla. To set a '
                                  'square-yard rate, send rate_value instead.'})
            attrs.update(rate_unit='marla', rate_value=price, price_per_marla=price)
            return attrs
        # Compared before rounding: quantize itself fails on an oversized rate.
        if value * (MARLA_TO_SQYARD if unit == 'sqyards' else 1) >= Decimal(10) ** 13:
            raise serializers.ValidationError({'rate_value': 'This rate is too large.'})
        resolved = resolve_rate(unit, value)
        if price is not None and price != resolved:
            raise serializers.ValidationError(
                {'rate_value': 'rate_value and price_per_marla disagree. Send only one.'})
        attrs.update(rate_unit=unit, rate_value=value, price_per_marla=resolved)
        return attrs

    def validate_phase_number(self, value):
        if value is not None and value <= 0:
            raise serializers.ValidationError('Phase number must be greater than 0.')
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        attrs = self._resolve_rate(attrs)
        number = attrs.get('phase_number', getattr(self.instance, 'phase_number', None))
        project = attrs.get('project', getattr(self.instance, 'project', None))
        if number is not None and project is not None:
            duplicate = ProjectPhase.objects.filter(project=project, phase_number=number)
            if self.instance is not None:
                duplicate = duplicate.exclude(pk=self.instance.pk)
            if duplicate.exists():
                raise serializers.ValidationError(
                    {'phase_number': 'A phase with this number already exists in this project.'}
                )
        status_value = attrs.get('status', getattr(self.instance, 'status', None))
        if project is not None and project.status in ('completed', 'inactive') and status_value == 'booking_open':
            raise serializers.ValidationError(
                {'status': 'Phases cannot be Booking Open when the project is Completed or Inactive.'}
            )
        return attrs

    def validate_total_plots(self, value):
        if value is None or value <= 0:
            raise serializers.ValidationError('Total plots must be greater than 0')
        return value

    def validate_price_per_marla(self, value):
        if value is None or value <= 0:
            raise serializers.ValidationError('Price per marla must be greater than 0')
        return value

    def validate_rate_value(self, value):
        if value is not None and value <= 0:
            raise serializers.ValidationError('Rate must be greater than 0')
        return value


class _NestedProjectPhaseSerializer(ProjectPhaseSerializer):
    """Phase representation nested inside a project: project is parent-set."""

    def _stored_phase(self, attrs):
        # DRF never sets `instance` on a nested item, so an edit has to be
        # recognised by its id, within the project being saved.
        project = self.root.instance
        if project is None or not attrs.get('id'):
            return None
        return ProjectPhase.objects.filter(pk=attrs['id'], project=project).first()

    class Meta(ProjectPhaseSerializer.Meta):
        fields = ['id', 'phase_number', 'name', 'description', 'launch_date',
                  'total_plots', 'available_plots', 'is_sold_out', 'price_per_marla',
                  'rate_value', 'rate_unit', 'price_per_sqyard', 'status']


class ProjectSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    available_plots = serializers.ReadOnlyField()
    booked_plots = serializers.ReadOnlyField()
    sold_plots = serializers.ReadOnlyField()
    total_phase_plots = serializers.SerializerMethodField()
    phases = _NestedProjectPhaseSerializer(many=True, required=False)

    class Meta:
        model = Project
        fields = ['id', 'name', 'description', 'location', 'total_plots',
                  'status', 'status_display', 'available_plots', 'booked_plots', 'sold_plots',
                  'total_phase_plots', 'phases', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']

    def get_total_phase_plots(self, obj):
        return sum((p.total_plots or 0) for p in obj.phases.all())

    def _effective_phases(self, attrs):
        """Return the phases that will exist after this save (merge existing for rules)."""
        if attrs.get('phases') is not None:
            return attrs['phases']
        if self.instance is not None:
            return [{'status': p.status, 'total_plots': p.total_plots} for p in self.instance.phases.all()]
        return []

    def validate(self, attrs):
        status_ = attrs.get('status', getattr(self.instance, 'status', None) if self.instance else None)
        total_plots = attrs.get('total_plots', getattr(self.instance, 'total_plots', 0) if self.instance else 0)
        phases = self._effective_phases(attrs)

        if not phases and status_ != 'coming_soon':
            raise serializers.ValidationError(
                {'phases': 'A project must have at least one phase unless its status is Coming Soon.'}
            )
        if status_ in ('completed', 'inactive'):
            for ph in phases:
                if ph.get('status') == 'booking_open':
                    raise serializers.ValidationError(
                        {'phases': 'Phases cannot be Booking Open when the project is Completed or Inactive.'}
                    )
        if phases:
            attrs['total_plots'] = sum(Decimal(str(ph.get('total_plots') or 0)) for ph in phases)
        elif self.instance is not None and attrs.get('phases') is None and self.instance.phases.exists():
            attrs['total_plots'] = sum(
                Decimal(str(p.total_plots or 0)) for p in self.instance.phases.all()
            )
        # A nested phase inside a PATCH escapes the field-level `required`,
        # because DRF skips required checks on every descendant of a partial
        # root. A *new* phase (no `id`) must still carry a price, or the
        # project becomes uneditable through the web form.
        for ph in attrs.get('phases') or []:
            if ph.get('id'):
                continue
            # By this point the nested serializer's `_resolve_rate` has already
            # turned any `rate_value` into `price_per_marla`, so one check
            # covers a phase quoted in either unit.
            price = ph.get('price_per_marla')
            if price is None or price <= 0:
                raise serializers.ValidationError(
                    {'phases': 'Each new phase needs a price per marla greater than 0.'}
                )

        seen_numbers = set()
        for ph in phases:
            number = ph.get('phase_number')
            if number is None:
                continue
            if number in seen_numbers:
                raise serializers.ValidationError(
                    {'phases': f'Phase number {number} is used more than once in this project.'}
                )
            seen_numbers.add(number)
        return attrs

    def create(self, validated_data):
        phases = validated_data.pop('phases', [])
        project = Project.objects.create(**validated_data)
        for pdata in phases:
            ProjectPhase.objects.create(project=project, **pdata)
        return project

    def update(self, instance, validated_data):
        phases = validated_data.pop('phases', None)
        project = super().update(instance, validated_data)
        if phases is not None:
            seen = set()
            for pdata in phases:
                pid = pdata.pop('id', None)
                if pid:
                    phase = ProjectPhase.objects.get(pk=pid, project=project)
                    for key, value in pdata.items():
                        setattr(phase, key, value)
                    phase.save()
                    seen.add(phase.pk)
                else:
                    phase = ProjectPhase.objects.create(project=project, **pdata)
                    seen.add(phase.pk)
            for old in project.phases.exclude(pk__in=seen):
                if old.plots.exists():
                    raise serializers.ValidationError(
                        {'phases': f'Phase "{old.name}" already has plots and cannot be removed.'}
                    )
                old.delete()
        return project


class ProjectMilestoneSerializer(serializers.ModelSerializer):
    project_name = serializers.CharField(source='project.name', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = ProjectMilestone
        fields = ['id', 'project', 'project_name', 'title', 'description',
                  'target_date', 'completed_date', 'status', 'status_display',
                  'order', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']