"""API-side guards that the web views already enforced.

Four holes closed here, all of them cases where the HTML view refused an
operation and the DRF ViewSet happily did it:

* ``DELETE /api/projects/<id>/`` cascaded a project's plots, bookings and
  payments away (``core.views.project_delete_view`` refuses).
* ``DELETE /api/plots/<id>/`` did the same for a booked plot
  (``core.views.plot_delete_view`` refuses).
* ``POST /api/plots/<id>/change_status/`` accepted any member of
  ``STATUS_CHOICES``, so ``sold -> available`` silently re-listed a sold plot
  (``core.views.plot_edit_view`` refuses to edit a booked/sold plot at all).
* ``GET /api/price-history/`` was open to every authenticated user, portal
  customers included, while every other properties ViewSet uses
  ``ReadOnlyForLowerRoles``.

Plus one consistency fix: a phase created through the API could carry
``price_per_marla = 0`` (the model field defaults to 0, so DRF made it
optional), which ``ProjectPhaseForm.clean_price_per_marla`` then refuses —
leaving the project uneditable through the web form.
"""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from bookings.models import Booking, Reservation
from core.models import UserProfile
from customers.models import Customer
from properties.models import Plot, PriceHistory, Project, ProjectPhase


class PropertiesGuardBase(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser('pg-root', 'pg@example.com', 'pass123456')
        self.client.force_authenticate(user=self.admin)
        self.project = Project.objects.create(
            name='Guarded', location='Karachi', total_plots=10, status='booking_open')
        self.phase = ProjectPhase.objects.create(
            project=self.project, phase_number=1, name='Phase 1', total_plots=10,
            price_per_marla=Decimal('100'), status='booking_open')

    def make_plot(self, number='G-1', status_='available', project=None, phase=None):
        return Plot.objects.create(
            plot_number=number, project=project or self.project,
            phase=phase if phase is not None else self.phase,
            block='A', plot_type='residential',
            size_marla=Decimal('5'), size_sqft=Decimal('1361.25'),
            price=Decimal('500000'), holding_deposit=Decimal('50000'), status=status_)

    def make_booking(self, plot):
        customer = Customer.objects.create(
            first_name='Guard', last_name='Case', cnic='35202-7777777-1',
            phone='+92-300-7777777', created_by=self.admin)
        return Booking.objects.create(
            customer=customer, plot=plot, total_amount=Decimal('500000'),
            advance_paid=Decimal('0'), status='pending', created_by=self.admin)


class ProjectDeleteGuardTests(PropertiesGuardBase):
    def test_project_with_plots_cannot_be_deleted(self):
        self.make_plot()
        response = self.client.delete(reverse('project-detail', args=[self.project.pk]))
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertTrue(Project.objects.filter(pk=self.project.pk).exists())

    def test_project_delete_does_not_cascade_bookings(self):
        plot = self.make_plot()
        booking = self.make_booking(plot)
        self.client.delete(reverse('project-detail', args=[self.project.pk]))
        self.assertTrue(Booking.objects.filter(pk=booking.pk).exists())

    def test_empty_project_is_still_deletable(self):
        """The legitimate case must keep working."""
        empty = Project.objects.create(
            name='Empty', location='L', total_plots=0, status='coming_soon')
        response = self.client.delete(reverse('project-detail', args=[empty.pk]))
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Project.objects.filter(pk=empty.pk).exists())


class PlotDeleteGuardTests(PropertiesGuardBase):
    def test_plot_with_booking_cannot_be_deleted(self):
        plot = self.make_plot(status_='booked')
        booking = self.make_booking(plot)
        response = self.client.delete(reverse('plot-detail', args=[plot.pk]))
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertTrue(Plot.objects.filter(pk=plot.pk).exists())
        self.assertTrue(Booking.objects.filter(pk=booking.pk).exists())

    def test_plot_with_reservation_cannot_be_deleted(self):
        from django.utils import timezone

        plot = self.make_plot(number='G-2', status_='reserved')
        customer = Customer.objects.create(
            first_name='Res', last_name='Holder', cnic='35202-7777777-2',
            phone='+92-300-7777778', created_by=self.admin)
        Reservation.objects.create(
            customer=customer, plot=plot, token_amount=Decimal('50000'),
            expires_at=timezone.now() + timedelta(days=3), created_by=self.admin)
        response = self.client.delete(reverse('plot-detail', args=[plot.pk]))
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertTrue(Plot.objects.filter(pk=plot.pk).exists())

    def test_unbooked_plot_is_still_deletable(self):
        plot = self.make_plot(number='G-3')
        response = self.client.delete(reverse('plot-detail', args=[plot.pk]))
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Plot.objects.filter(pk=plot.pk).exists())


class PlotChangeStatusTransitionTests(PropertiesGuardBase):
    def post_status(self, plot, value):
        return self.client.post(
            reverse('plot-change-status', args=[plot.pk]), {'status': value}, format='json')

    def test_sold_plot_cannot_be_relisted(self):
        plot = self.make_plot(status_='sold')
        response = self.post_status(plot, 'available')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        plot.refresh_from_db()
        self.assertEqual(plot.status, 'sold')

    def test_booked_plot_cannot_be_relisted(self):
        plot = self.make_plot(number='G-4', status_='booked')
        response = self.post_status(plot, 'available')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        plot.refresh_from_db()
        self.assertEqual(plot.status, 'booked')

    def test_plot_cannot_be_marked_sold_by_hand(self):
        """Booked/sold belong to the booking and payment flow, as on create."""
        plot = self.make_plot(number='G-5')
        response = self.post_status(plot, 'sold')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        plot.refresh_from_db()
        self.assertEqual(plot.status, 'available')

    def test_available_to_reserved_still_allowed(self):
        plot = self.make_plot(number='G-6')
        response = self.post_status(plot, 'reserved')
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        plot.refresh_from_db()
        self.assertEqual(plot.status, 'reserved')

    def test_reserved_back_to_available_still_allowed(self):
        plot = self.make_plot(number='G-7', status_='reserved')
        response = self.post_status(plot, 'available')
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        plot.refresh_from_db()
        self.assertEqual(plot.status, 'available')

    def test_same_status_is_a_no_op_not_an_error(self):
        plot = self.make_plot(number='G-8', status_='on_hold')
        response = self.post_status(plot, 'on_hold')
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)

    def test_unknown_status_still_rejected(self):
        plot = self.make_plot(number='G-9')
        self.assertEqual(self.post_status(plot, 'nope').status_code,
                         status.HTTP_400_BAD_REQUEST)


class PriceHistoryPermissionTests(PropertiesGuardBase):
    def setUp(self):
        super().setUp()
        plot = self.make_plot(number='PH-1')
        PriceHistory.objects.create(
            plot=plot, old_price=Decimal('500000'), new_price=Decimal('600000'),
            changed_by=self.admin)

    def test_portal_customer_cannot_read_price_history(self):
        """Every other properties ViewSet blocks portal customers; this one did not."""
        portal_user = User.objects.create_user('pg-portal', 'p@example.com', 'pass123456')
        Customer.objects.create(
            first_name='Portal', last_name='User', cnic='35202-7777777-9',
            phone='+92-300-7777779', user=portal_user, created_by=self.admin)
        self.client.force_authenticate(user=portal_user)
        response = self.client.get(reverse('pricehistory-list'))
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_sales_staff_can_still_read_price_history(self):
        """ReadOnlyForLowerRoles permits staff reads — matching the sibling sets."""
        sales = User.objects.create_user('pg-sales', 's@example.com', 'pass123456')
        UserProfile.objects.create(user=sales, role='sales')
        self.client.force_authenticate(user=sales)
        self.assertEqual(self.client.get(reverse('pricehistory-list')).status_code,
                         status.HTTP_200_OK)

    def test_plot_detail_embeds_the_same_history_for_the_same_audience(self):
        """Documents why this ViewSet was matched to its siblings rather than
        locked to management.

        ``PlotDetailSerializer.price_history`` returns the same rows from
        ``GET /api/plots/<id>/``, under ``ReadOnlyForLowerRoles``. Restricting
        only the list endpoint would be a fix in name only — closing the sales
        exposure means deciding whether sales may see pricing history at all,
        and changing both places together. If one is ever tightened without the
        other, this test says so.
        """
        sales = User.objects.create_user('pg-sales3', 's3@example.com', 'pass123456')
        UserProfile.objects.create(user=sales, role='sales')
        self.client.force_authenticate(user=sales)
        plot = Plot.objects.get(plot_number='PH-1')

        list_status = self.client.get(reverse('pricehistory-list')).status_code
        detail = self.client.get(reverse('plot-detail', args=[plot.pk]))

        self.assertEqual(detail.status_code, status.HTTP_200_OK)
        embedded = detail.data.get('price_history') or []
        self.assertEqual(
            list_status == status.HTTP_200_OK, len(embedded) > 0,
            'the dedicated endpoint and the embedded copy must agree on who may '
            'read price history')

    def test_sales_staff_cannot_write_price_history(self):
        sales = User.objects.create_user('pg-sales2', 's2@example.com', 'pass123456')
        UserProfile.objects.create(user=sales, role='sales')
        self.client.force_authenticate(user=sales)
        response = self.client.post(reverse('pricehistory-list'), {}, format='json')
        self.assertIn(response.status_code,
                      (status.HTTP_403_FORBIDDEN, status.HTTP_405_METHOD_NOT_ALLOWED))


class PhasePricePerMarlaTests(PropertiesGuardBase):
    def phase_body(self, **kw):
        body = {'phase_number': 2, 'name': 'Phase 2', 'total_plots': 5,
                'price_per_marla': '100', 'status': 'booking_open'}
        body.update(kw)
        return body

    def test_direct_phase_requires_price_per_marla(self):
        body = self.phase_body(project=self.project.pk)
        body.pop('price_per_marla')
        response = self.client.post(reverse('projectphase-list'), body, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertIn('price_per_marla', response.data)

    def test_direct_phase_rejects_zero_price_per_marla(self):
        body = self.phase_body(project=self.project.pk, phase_number=3,
                               price_per_marla='0')
        response = self.client.post(reverse('projectphase-list'), body, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertIn('price_per_marla', response.data)

    def test_nested_phase_requires_price_per_marla(self):
        body = self.phase_body(phase_number=1)
        body.pop('price_per_marla')
        response = self.client.post(reverse('project-list'), {
            'name': 'Nested', 'location': 'L', 'total_plots': 5,
            'status': 'booking_open', 'phases': [body],
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.data)
        self.assertFalse(Project.objects.filter(name='Nested').exists())

    def test_nested_phase_with_a_price_still_creates(self):
        response = self.client.post(reverse('project-list'), {
            'name': 'Priced', 'location': 'L', 'total_plots': 5,
            'status': 'booking_open', 'phases': [self.phase_body(phase_number=1)],
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        created = Project.objects.get(name='Priced')
        self.assertEqual(created.phases.first().price_per_marla, Decimal('100'))

    def test_phase_patch_without_price_still_works(self):
        """Partial update must not demand every field back."""
        response = self.client.patch(
            reverse('projectphase-detail', args=[self.phase.pk]),
            {'name': 'Renamed'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.phase.refresh_from_db()
        self.assertEqual(self.phase.name, 'Renamed')
