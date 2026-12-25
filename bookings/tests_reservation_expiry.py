"""``manage.py expire_reservations`` — the job that releases dead reservations.

``Reservation`` has carried an ``expires_at`` column and an ``expired`` status
since it shipped, but the only writer of that status was
``ReservationViewSet.convert`` (which sets it when the plot has been taken in
the meantime). Nothing ever acted on the *date*, so a reservation whose window
closed stayed ``active`` and its plot stayed ``reserved`` forever — inventory
permanently locked out of sale.

The guard that matters is the plot side: the plot is released only when it is
still ``reserved`` for this reservation. A plot that has since been booked,
sold or re-reserved by someone else must not be touched.
"""
from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from bookings.models import Booking, Reservation
from customers.models import Customer
from properties.models import Plot, Project, ProjectPhase


class ExpireReservationsCommandTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser('exp-root', 'e@example.com', 'pass123456')
        self.project = Project.objects.create(
            name='Expiry', location='Karachi', total_plots=10, status='booking_open')
        self.phase = ProjectPhase.objects.create(
            project=self.project, phase_number=1, name='Phase 1', total_plots=10,
            price_per_marla=Decimal('100'), status='booking_open')
        self.customer = Customer.objects.create(
            first_name='Exp', last_name='Customer', cnic='35202-6666666-1',
            phone='+92-300-6666666', created_by=self.user)

    def make_plot(self, number, status_='reserved'):
        return Plot.objects.create(
            plot_number=number, project=self.project, phase=self.phase, block='A',
            plot_type='residential', size_marla=Decimal('5'), size_sqft=Decimal('1361.25'),
            price=Decimal('500000'), holding_deposit=Decimal('50000'), status=status_)

    def make_reservation(self, plot, days_ago=None, days_ahead=None, status_='active'):
        if days_ago is not None:
            expires = timezone.now() - timedelta(days=days_ago)
        else:
            expires = timezone.now() + timedelta(days=days_ahead or 3)
        reservation = Reservation.objects.create(
            customer=self.customer, plot=plot, token_amount=Decimal('50000'),
            expires_at=expires, created_by=self.user, status=status_)
        return reservation

    def run_command(self, *args):
        out = StringIO()
        call_command('expire_reservations', *args, stdout=out, stderr=StringIO())
        return out.getvalue()

    # ── the core behaviour ──────────────────────────────────────────────────
    def test_due_reservation_is_expired_and_plot_released(self):
        plot = self.make_plot('E-1')
        reservation = self.make_reservation(plot, days_ago=1)

        self.run_command()

        reservation.refresh_from_db()
        plot.refresh_from_db()
        self.assertEqual(reservation.status, 'expired')
        self.assertEqual(plot.status, 'available')

    def test_reservation_still_inside_its_window_is_untouched(self):
        plot = self.make_plot('E-2')
        reservation = self.make_reservation(plot, days_ahead=5)

        self.run_command()

        reservation.refresh_from_db()
        plot.refresh_from_db()
        self.assertEqual(reservation.status, 'active')
        self.assertEqual(plot.status, 'reserved')

    def test_dry_run_writes_nothing(self):
        plot = self.make_plot('E-3')
        reservation = self.make_reservation(plot, days_ago=2)

        output = self.run_command('--dry-run')

        reservation.refresh_from_db()
        plot.refresh_from_db()
        self.assertEqual(reservation.status, 'active')
        self.assertEqual(plot.status, 'reserved')
        self.assertIn('1', output)

    def test_idempotent_second_run_is_a_no_op(self):
        plot = self.make_plot('E-4')
        reservation = self.make_reservation(plot, days_ago=1)

        self.run_command()
        plot.refresh_from_db()
        plot.status = 'booked'          # a booking lands between the two runs
        plot.save(update_fields=['status'])

        self.run_command()

        reservation.refresh_from_db()
        plot.refresh_from_db()
        self.assertEqual(reservation.status, 'expired')
        self.assertEqual(plot.status, 'booked',
                         'a second pass must not re-release an already-expired row')

    # ── the plot must never be clobbered ────────────────────────────────────
    def test_booked_plot_is_not_released(self):
        """The reservation lapses, but the plot has since been booked."""
        plot = self.make_plot('E-5', status_='booked')
        reservation = self.make_reservation(plot, days_ago=1)
        booking = Booking.objects.create(
            customer=self.customer, plot=plot, total_amount=Decimal('500000'),
            advance_paid=Decimal('0'), status='confirmed', created_by=self.user)

        self.run_command()

        reservation.refresh_from_db()
        plot.refresh_from_db()
        self.assertEqual(reservation.status, 'expired')
        self.assertEqual(plot.status, 'booked')
        self.assertTrue(Booking.objects.filter(pk=booking.pk).exists())

    def test_sold_plot_is_not_released(self):
        plot = self.make_plot('E-6', status_='sold')
        reservation = self.make_reservation(plot, days_ago=1)

        self.run_command()

        reservation.refresh_from_db()
        plot.refresh_from_db()
        self.assertEqual(reservation.status, 'expired')
        self.assertEqual(plot.status, 'sold')

    def test_plot_held_by_another_live_reservation_is_not_released(self):
        plot = self.make_plot('E-7')
        stale = self.make_reservation(plot, days_ago=1)
        live = self.make_reservation(plot, days_ahead=10)

        self.run_command()

        stale.refresh_from_db()
        live.refresh_from_db()
        plot.refresh_from_db()
        self.assertEqual(stale.status, 'expired')
        self.assertEqual(live.status, 'active')
        self.assertEqual(plot.status, 'reserved',
                         'the live reservation still holds this plot')

    def test_already_converted_reservation_is_left_alone(self):
        plot = self.make_plot('E-8', status_='booked')
        reservation = self.make_reservation(plot, days_ago=30, status_='converted')

        self.run_command()

        reservation.refresh_from_db()
        plot.refresh_from_db()
        self.assertEqual(reservation.status, 'converted')
        self.assertEqual(plot.status, 'booked')

    def test_cancelled_reservation_is_left_alone(self):
        plot = self.make_plot('E-9', status_='available')
        reservation = self.make_reservation(plot, days_ago=30, status_='cancelled')

        self.run_command()

        reservation.refresh_from_db()
        self.assertEqual(reservation.status, 'cancelled')

    def test_handles_several_reservations_in_one_pass(self):
        rows = []
        for index in range(3):
            plot = self.make_plot(f'E-1{index}')
            rows.append(self.make_reservation(plot, days_ago=index + 1))

        self.run_command()

        for reservation in rows:
            reservation.refresh_from_db()
            reservation.plot.refresh_from_db()
            self.assertEqual(reservation.status, 'expired')
            self.assertEqual(reservation.plot.status, 'available')
