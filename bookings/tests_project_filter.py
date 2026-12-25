"""Closed projects must not be bookable.

A Completed or Inactive project is closed for new sales, so its plots must not
appear in the booking or reservation picker, and the API must refuse them too.

The edit case matters as much as the create case: a booking whose project has
since completed must still be editable, so the form re-adds that booking's own
plot even though its project is closed.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APITestCase

from bookings.forms import BookingForm, ReservationForm
from bookings.models import Booking
from bookings.serializers import BookingCreateSerializer
from core.models import UserProfile
from customers.models import Customer
from properties.models import Plot, Project


def make_plot(project, number='P-1'):
    return Plot.objects.create(
        plot_number=number, project=project, size_marla=Decimal('5'),
        price=Decimal('100000'), holding_deposit=Decimal('10000'),
        status='available')


class ProjectBookableStatusTest(TestCase):
    def test_constants_partition_the_status_choices(self):
        every = {key for key, _label in Project.STATUS_CHOICES}
        self.assertEqual(
            set(Project.BOOKABLE_STATUSES) | set(Project.CLOSED_STATUSES), every)
        self.assertEqual(
            set(Project.BOOKABLE_STATUSES) & set(Project.CLOSED_STATUSES), set())

    def test_closed_set_is_completed_and_inactive(self):
        self.assertEqual(sorted(Project.CLOSED_STATUSES), ['completed', 'inactive'])

    def test_coming_soon_is_deliberately_bookable(self):
        """Confirmed with the owner 2026-12-22, so pinned rather than assumed.

        The client's note listed "Active, Under Construction, Booking Open",
        which reads like the statuses they see day-to-day rather than an
        exhaustive rule — what they were explicit about was excluding Completed
        and Inactive, and that is what CLOSED_STATUSES does. Pre-launch booking
        is normal in this market, and the risk is asymmetric: removing
        `coming_soon` would silently block real pre-launch sales, whereas
        keeping it wrongly only shows one extra project in a picker.
        """
        self.assertIn('coming_soon', Project.BOOKABLE_STATUSES)
        self.assertNotIn('coming_soon', Project.CLOSED_STATUSES)


class BookingPickerFilterTest(TestCase):
    def setUp(self):
        self.open_project = Project.objects.create(
            name='Open', location='Lahore', status='booking_open')
        self.open_plot = make_plot(self.open_project, 'OPEN-1')

    def _plot_choices(self, **form_kwargs):
        return list(BookingForm(**form_kwargs).fields['plot'].queryset)

    def test_open_project_plot_is_offered(self):
        self.assertIn(self.open_plot, self._plot_choices())

    def test_completed_project_plot_is_hidden(self):
        closed = Project.objects.create(
            name='Done', location='Lahore', status='completed')
        plot = make_plot(closed, 'DONE-1')
        self.assertNotIn(plot, self._plot_choices())

    def test_inactive_project_plot_is_hidden(self):
        closed = Project.objects.create(
            name='Dead', location='Lahore', status='inactive')
        plot = make_plot(closed, 'DEAD-1')
        self.assertNotIn(plot, self._plot_choices())

    def test_coming_soon_and_under_construction_stay_offered(self):
        for status in ['coming_soon', 'under_construction']:
            with self.subTest(status=status):
                project = Project.objects.create(
                    name=f'P-{status}', location='Lahore', status=status)
                plot = make_plot(project, f'{status}-1')
                self.assertIn(plot, self._plot_choices())

    def test_editing_a_booking_in_a_now_closed_project_still_shows_its_plot(self):
        """Otherwise the edit form would be unsubmittable."""
        customer = Customer.objects.create(
            first_name='A', last_name='B', phone='03001234567',
            cnic='11111-1111111-1')
        booking = Booking.objects.create(
            customer=customer, plot=self.open_plot,
            total_amount=Decimal('100000'), advance_paid=Decimal('10000'),
            status='confirmed')
        self.open_plot.status = 'booked'
        self.open_plot.save(update_fields=['status'])
        self.open_project.status = 'completed'
        self.open_project.save(update_fields=['status'])

        choices = self._plot_choices(instance=booking)
        self.assertIn(self.open_plot, choices)

    def test_reservation_picker_applies_the_same_filter(self):
        closed = Project.objects.create(
            name='Done', location='Lahore', status='completed')
        closed_plot = make_plot(closed, 'DONE-2')
        choices = list(ReservationForm().fields['plot'].queryset)
        self.assertIn(self.open_plot, choices)
        self.assertNotIn(closed_plot, choices)

    def test_a_booked_plot_in_an_open_project_is_not_offered_for_a_new_booking(self):
        """Pre-existing rule, must not regress: only available plots are new-bookable.

        Note the second `Q` matches on ``bookings__pk=self.instance.pk``, which
        for an unsaved instance is ``None`` and so compiles to
        ``bookings__pk__isnull=True`` — meaning a plot flipped to `booked` with
        no Booking row behind it *does* still appear. That is pre-existing and
        out of scope here, so this test uses a realistic booked plot.
        """
        customer = Customer.objects.create(
            first_name='C', last_name='D', phone='03009999999',
            cnic='22222-2222222-2')
        Booking.objects.create(
            customer=customer, plot=self.open_plot,
            total_amount=Decimal('100000'), advance_paid=Decimal('10000'),
            status='confirmed')
        self.open_plot.status = 'booked'
        self.open_plot.save(update_fields=['status'])
        self.assertNotIn(self.open_plot, self._plot_choices())


class BookingCreateViewFilterTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('bk-mgmt', 'm@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='management')
        self.client.force_login(self.user)
        self.open_project = Project.objects.create(
            name='Open Project', location='Lahore', status='booking_open')
        self.open_plot = make_plot(self.open_project, 'OPEN-1')
        self.closed_project = Project.objects.create(
            name='Closed Project', location='Lahore', status='completed')
        self.closed_plot = make_plot(self.closed_project, 'DONE-1')

    def test_create_page_offers_only_the_open_plot(self):
        response = self.client.get('/bookings/create/')
        self.assertEqual(response.status_code, 200)
        choices = list(response.context['form'].fields['plot'].queryset)
        self.assertIn(self.open_plot, choices)
        self.assertNotIn(self.closed_plot, choices)

    def test_posting_a_closed_project_plot_is_rejected(self):
        customer = Customer.objects.create(
            first_name='A', last_name='B', phone='03001234567',
            cnic='11111-1111111-1')
        response = self.client.post('/bookings/create/', {
            'customer': customer.pk, 'plot': self.closed_plot.pk,
            'total_amount': '100000', 'advance_paid': '10000',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Booking.objects.count(), 0)

    def test_plan_templates_exclude_closed_projects(self):
        """Regression: this used to create no templates, so the loop never ran
        and the test asserted nothing."""
        from bookings.models import InstallmentPlanTemplate
        open_template = InstallmentPlanTemplate.objects.create(
            name='Open Plan', project=self.open_project, total_installments=12,
            frequency='monthly')
        closed_template = InstallmentPlanTemplate.objects.create(
            name='Closed Plan', project=self.closed_project,
            total_installments=12, frequency='monthly')

        response = self.client.get('/bookings/create/')
        offered = list(response.context['plan_templates'])

        self.assertIn(open_template, offered)
        self.assertNotIn(closed_template, offered)
        for template in offered:
            self.assertIn(template.project.status, Project.BOOKABLE_STATUSES)

    def test_plan_templates_exclude_inactive(self):
        from bookings.models import InstallmentPlanTemplate
        inactive = InstallmentPlanTemplate.objects.create(
            name='Retired Plan', project=self.open_project, total_installments=6,
            frequency='monthly', is_active=False)
        response = self.client.get('/bookings/create/')
        self.assertNotIn(inactive, list(response.context['plan_templates']))


class BookingApiProjectFilterTest(APITestCase):
    def setUp(self):
        self.customer = Customer.objects.create(
            first_name='A', last_name='B', phone='03001234567',
            cnic='11111-1111111-1')
        self.open_project = Project.objects.create(
            name='Open', location='Lahore', status='booking_open')
        self.open_plot = make_plot(self.open_project, 'OPEN-1')

    def _payload(self, plot):
        return {
            'customer': self.customer.pk, 'plot': plot.pk,
            'total_amount': '100000', 'advance_paid': '10000',
        }

    def test_api_accepts_an_open_project_plot(self):
        serializer = BookingCreateSerializer(data=self._payload(self.open_plot))
        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_api_rejects_a_completed_project_plot(self):
        closed = Project.objects.create(
            name='Done', location='Lahore', status='completed')
        serializer = BookingCreateSerializer(data=self._payload(make_plot(closed, 'D-1')))
        self.assertFalse(serializer.is_valid())
        self.assertIn('plot', serializer.errors)
        self.assertIn('closed for new bookings', str(serializer.errors['plot']))

    def test_api_rejects_an_inactive_project_plot(self):
        closed = Project.objects.create(
            name='Dead', location='Lahore', status='inactive')
        serializer = BookingCreateSerializer(data=self._payload(make_plot(closed, 'I-1')))
        self.assertFalse(serializer.is_valid())
        self.assertIn('plot', serializer.errors)

    def test_api_accepts_under_construction(self):
        project = Project.objects.create(
            name='Building', location='Lahore', status='under_construction')
        serializer = BookingCreateSerializer(data=self._payload(make_plot(project, 'U-1')))
        self.assertTrue(serializer.is_valid(), serializer.errors)


class ApiClosedProjectHoleTests(APITestCase):
    """Three API surfaces bypassed the rule the web forms enforce.

    `BookingCreateSerializer` has carried the check for a while, but it only
    guards POST /api/bookings/. The ViewSet uses the plain `BookingSerializer`
    for PATCH, and the reservation endpoints never checked at all — so a closed
    project was reachable three different ways.

    `specs/bookings.md` said the filter lived in `BookingSerializer.validate`.
    It did not; it was in `BookingCreateSerializer`. That wrong reference is why
    the PATCH hole was never noticed — the spec described a test that nothing
    performed.
    """

    def setUp(self):
        self.user = User.objects.create_user('api_closed', 'ac@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='super_admin')
        self.client.force_authenticate(user=self.user)
        self.open_project = Project.objects.create(
            name='Open Project', location='Lahore', status='booking_open')
        self.closed_project = Project.objects.create(
            name='Closed Project', location='Lahore', status='completed')
        self.open_plot = make_plot(self.open_project, 'OPEN-1')
        self.closed_plot = make_plot(self.closed_project, 'CLOSED-1')
        self.customer = Customer.objects.create(
            first_name='Api', last_name='Buyer', cnic='88888-8888888-8',
            phone='03008881111', email='apibuyer@example.com')
        self.booking = Booking.objects.create(
            customer=self.customer, plot=self.open_plot,
            total_amount=Decimal('100000'), advance_paid=Decimal('10000'),
            source='walk_in')

    # ── hole A: PATCH a booking onto a closed project's plot ────────────────
    def test_patch_cannot_move_a_booking_into_a_closed_project(self):
        res = self.client.patch(
            f'/api/bookings/{self.booking.pk}/',
            {'plot': self.closed_plot.pk}, format='json')
        self.assertEqual(res.status_code, 400, res.data)
        self.assertIn('plot', res.data)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.plot, self.open_plot)

    def test_patch_onto_an_open_project_plot_still_works(self):
        other = make_plot(self.open_project, 'OPEN-2')
        res = self.client.patch(
            f'/api/bookings/{self.booking.pk}/',
            {'plot': other.pk}, format='json')
        self.assertEqual(res.status_code, 200, res.data)

    def test_an_unrelated_patch_still_works_after_the_project_closes(self):
        """The carve-out. Mirrors `BookingForm`'s edit behaviour.

        A booking whose project has *since* completed must stay editable —
        otherwise closing a project freezes every booking in it.
        """
        self.open_project.status = 'completed'
        self.open_project.save()
        res = self.client.patch(
            f'/api/bookings/{self.booking.pk}/',
            {'notes': 'still editable'}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.notes, 'still editable')

    # ── hole B: POST a reservation on a closed project's plot ───────────────
    def reservation_payload(self, plot):
        from django.utils import timezone
        from datetime import timedelta
        return {
            'customer': self.customer.pk, 'plot': plot.pk,
            'token_amount': '5000.00',
            'expires_at': (timezone.now() + timedelta(days=7)).isoformat(),
        }

    def test_reservation_api_refuses_a_closed_project(self):
        res = self.client.post(
            '/api/reservations/', self.reservation_payload(self.closed_plot),
            format='json')
        self.assertEqual(res.status_code, 400, res.data)
        self.assertIn('plot', res.data)

    def test_reservation_api_refuses_a_non_available_plot(self):
        """It only ever blocked booked/sold, so on_hold and cancelled passed."""
        self.open_plot.status = 'on_hold'
        self.open_plot.save()
        res = self.client.post(
            '/api/reservations/', self.reservation_payload(self.open_plot),
            format='json')
        self.assertEqual(res.status_code, 400, res.data)

    def test_reservation_api_accepts_an_available_open_plot(self):
        res = self.client.post(
            '/api/reservations/', self.reservation_payload(self.open_plot),
            format='json')
        self.assertEqual(res.status_code, 201, res.data)

    # ── hole C: convert a reservation after its project closed ──────────────
    def test_convert_refuses_once_the_project_has_closed(self):
        """A reservation can outlive the project it was taken against."""
        from django.utils import timezone
        from datetime import timedelta
        from bookings.models import Reservation
        reservation = Reservation.objects.create(
            customer=self.customer, plot=self.open_plot,
            token_amount=Decimal('5000'),
            expires_at=timezone.now() + timedelta(days=7), status='active')
        self.open_project.status = 'completed'
        self.open_project.save()

        before = Booking.objects.count()
        res = self.client.post(
            f'/api/reservations/{reservation.pk}/convert/', {}, format='json')
        self.assertEqual(res.status_code, 400, res.data)
        self.assertEqual(Booking.objects.count(), before,
                         'converting must not create a booking in a closed project')
