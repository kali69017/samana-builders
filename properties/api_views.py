from rest_framework import viewsets, permissions, status
from rest_framework.decorators import api_view, action, permission_classes
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from django.db import models as db_models
from django.utils import timezone
from .models import Project, ProjectPhase, Plot, PriceHistory, PlotFeature, ProjectMilestone
from .serializers import (
    ProjectSerializer, ProjectPhaseSerializer,
    PlotSerializer, PlotDetailSerializer,
    PriceHistorySerializer, PlotFeatureSerializer,
    ProjectMilestoneSerializer,
)


class IsAdminOrSuperAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        if request.method in permissions.SAFE_METHODS:
            from core.permissions import is_portal_customer
            return not is_portal_customer(request.user)
        if request.user.is_superuser:
            return True
        if hasattr(request.user, 'profile'):
            return request.user.profile.role in ['super_admin', 'admin']
        return False


class ReadOnlyForLowerRoles(permissions.BasePermission):
    """Lower roles can view but not modify.

    Reads stay outside the capability system on purpose: the rule is "any
    authenticated non-portal-customer", which is not a role tuple, so there is
    nothing for ``request_allows`` to match. Writes are ``MANAGEMENT_ROLES`` and
    do go through the shared gate, so revoking ``properties.manage`` closes the
    API as well as the project and plot forms.
    """
    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        if request.method in permissions.SAFE_METHODS:
            from core.permissions import is_portal_customer
            return not is_portal_customer(request.user)
        from core.permissions import api_write_allows
        return api_write_allows(
            request, view, ('super_admin', 'admin', 'management'))


class ProjectViewSet(viewsets.ModelViewSet):
    queryset = Project.objects.all()
    serializer_class = ProjectSerializer
    permission_classes = [ReadOnlyForLowerRoles]
    
    def get_queryset(self):
        qs = super().get_queryset()
        status = self.request.query_params.get('status')
        if status:
            qs = qs.filter(status=status)
        return qs

    def destroy(self, request, *args, **kwargs):
        """Refuse to delete a project that still has plots.

        `Plot.project` is CASCADE and `Booking.plot` is CASCADE under it, so a
        bare DELETE here takes the plots, their bookings, those bookings'
        payments and the receipts with them. `core.views.project_delete_view`
        has always refused this; the API simply never grew the guard.
        """
        project = self.get_object()
        plot_count = project.plots.count()
        if plot_count:
            return Response(
                {'error': f'Cannot delete project "{project.name}" — it has {plot_count} '
                          'plot(s). Delete or move those plots first, or mark the project '
                          'inactive instead.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().destroy(request, *args, **kwargs)


class ProjectPhaseViewSet(viewsets.ModelViewSet):
    queryset = ProjectPhase.objects.all()
    serializer_class = ProjectPhaseSerializer
    permission_classes = [ReadOnlyForLowerRoles]
    
    def get_queryset(self):
        qs = super().get_queryset()
        project_id = self.request.query_params.get('project')
        if project_id:
            qs = qs.filter(project_id=project_id)
        return qs

    def destroy(self, request, *args, **kwargs):
        phase = self.get_object()
        from .forms import phase_has_dependents
        if phase_has_dependents(phase):
            return Response(
                {'error': f'Phase "{phase.name}" already has plots or bookings and cannot be '
                          'deleted. Move or delete those plots first.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().destroy(request, *args, **kwargs)


class PlotViewSet(viewsets.ModelViewSet):
    queryset = Plot.objects.select_related('project', 'phase').prefetch_related('features').all()
    serializer_class = PlotSerializer
    permission_classes = [ReadOnlyForLowerRoles]
    
    def get_serializer_class(self):
        if self.action == 'retrieve':
            return PlotDetailSerializer
        return PlotSerializer
    
    def get_queryset(self):
        qs = super().get_queryset()
        project_id = self.request.query_params.get('project')
        status_filter = self.request.query_params.get('status')
        plot_type = self.request.query_params.get('plot_type')
        
        if project_id:
            qs = qs.filter(project_id=project_id)
        if status_filter:
            qs = qs.filter(status=status_filter)
        if plot_type:
            qs = qs.filter(plot_type=plot_type)
        
        return qs
    
    def perform_create(self, serializer):
        from django.db import IntegrityError
        from rest_framework import serializers as drf_serializers
        try:
            plot = serializer.save()
        except IntegrityError:
            raise drf_serializers.ValidationError(
                {'plot_number': 'A plot with this number already exists in this project and block. '
                                'Plot numbers must be unique per project and block.'}
            )
        from core.models import AuditLog
        AuditLog.objects.create(
            user=self.request.user, action='create', model_name='Plot',
            object_id=str(plot.id),
            description=f'Created plot {plot.plot_number} in {plot.project.name}'
        )
    
    def perform_update(self, serializer):
        from django.db import IntegrityError
        from rest_framework import serializers as drf_serializers
        old_price = None
        if self.get_object():
            old_price = self.get_object().price
        try:
            plot = serializer.save()
        except IntegrityError:
            raise drf_serializers.ValidationError(
                {'plot_number': 'A plot with this number already exists in this project and block.'}
            )
        # Track price change
        if old_price and old_price != plot.price:
            PriceHistory.objects.create(
                plot=plot, old_price=old_price, new_price=plot.price,
                changed_by=self.request.user,
                change_reason='API update'
            )
    
    def destroy(self, request, *args, **kwargs):
        """Refuse to delete a plot that has bookings or reservations.

        `Booking.plot` and `Reservation.plot` are both CASCADE, so deleting a
        booked plot takes its bookings — and, through them, the payments,
        allocations and receipts. Mirrors `core.views.plot_delete_view`.
        """
        plot = self.get_object()
        booking_count = plot.bookings.count()
        reservation_count = plot.reservations.count()
        if booking_count or reservation_count:
            return Response(
                {'error': f'Cannot delete plot {plot.plot_number} — it has '
                          f'{booking_count} booking(s) and {reservation_count} '
                          'reservation(s). Mark it inactive instead.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().destroy(request, *args, **kwargs)

    @action(detail=True, methods=['post'])
    def change_status(self, request, pk=None):
        plot = self.get_object()
        new_status = request.data.get('status')
        if new_status not in dict(Plot.STATUS_CHOICES):
            return Response({'error': f'Invalid status. Must be one of: {dict(Plot.STATUS_CHOICES).keys()}'},
                           status=status.HTTP_400_BAD_REQUEST)
        # Membership of STATUS_CHOICES was the only test here, so `sold ->
        # available` silently re-listed a sold plot. The web closes this by
        # refusing to edit a booked/sold plot at all; express the same rule as
        # a transition table (Plot.MANUAL_STATUS_TRANSITIONS).
        transition_error = Plot.manual_transition_error(plot.status, new_status)
        if transition_error:
            return Response({'error': transition_error},
                            status=status.HTTP_400_BAD_REQUEST)
        if new_status == plot.status:
            return Response(PlotSerializer(plot).data)
        plot.status = new_status
        plot.save(update_fields=['status', 'updated_at'])
        return Response(PlotSerializer(plot).data)


class PlotFeatureViewSet(viewsets.ModelViewSet):
    queryset = PlotFeature.objects.all()
    serializer_class = PlotFeatureSerializer
    permission_classes = [ReadOnlyForLowerRoles]


class PriceHistoryViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = PriceHistory.objects.select_related('plot', 'changed_by').all()
    serializer_class = PriceHistorySerializer
    # Was `IsAuthenticated`, which let a portal customer read every plot's
    # pricing history. Every other properties ViewSet uses this class.
    permission_classes = [ReadOnlyForLowerRoles]
    
    def get_queryset(self):
        qs = super().get_queryset()
        plot_id = self.request.query_params.get('plot')
        if plot_id:
            qs = qs.filter(plot_id=plot_id)
        return qs


@api_view(['GET'])
@permission_classes([AllowAny])
def plots_list_api(request):
    """Public endpoint for homepage project locations.

    Only AVAILABLE plots are exposed — booked/sold inventory is a data leak.
    """
    from .models import Plot
    from .serializers import PlotSerializer

    plots = Plot.objects.select_related('project', 'phase').filter(
        status='available'
    )[:20]
    serializer = PlotSerializer(plots, many=True)
    return Response(serializer.data)


class ProjectMilestoneViewSet(viewsets.ModelViewSet):
    queryset = ProjectMilestone.objects.select_related('project').all()
    serializer_class = ProjectMilestoneSerializer
    permission_classes = [ReadOnlyForLowerRoles]

    def get_queryset(self):
        qs = super().get_queryset()
        project_id = self.request.query_params.get('project')
        if project_id:
            qs = qs.filter(project_id=project_id)
        return qs

    @action(detail=True, methods=['post'])
    def set_status(self, request, pk=None):
        milestone = self.get_object()
        new_status = request.data.get('status')
        if new_status not in dict(ProjectMilestone.STATUS_CHOICES):
            return Response({'error': f'Invalid status. Must be one of {list(dict(ProjectMilestone.STATUS_CHOICES).keys())}'},
                            status=status.HTTP_400_BAD_REQUEST)
        milestone.status = new_status
        milestone.completed_date = timezone.localdate() if new_status == 'completed' else None
        milestone.save()
        return Response(ProjectMilestoneSerializer(milestone).data)
