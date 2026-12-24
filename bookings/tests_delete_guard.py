"""``DELETE /api/bookings/<id>/`` must refuse with 400, never 500.

``BookingViewSet.destroy`` guarded only on payments still ``status='verified'``.
Once a payment is reversed the verified total drops back to 0, so the guard let
the request through to ``Booking.delete()``, which raises a *Django*
``ValidationError`` ('A booking with posted payment vouchers cannot be
deleted.'). DRF only translates its own ``rest_framework`` ValidationError, so
the Django one escaped the view as an unhandled exception — HTTP 500.

The still-verified branch always returned 400, which is why this only showed up
on reversed payments.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from bookings.models import Booking
from customers.models import Customer
from finance.models import Voucher
from payments.models import Payment
from properties.models import Plot, Project, ProjectPhase


class BookingDeleteGuardTests(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser('bd-root', 'bd@example.com', 'pass123456')
        self.client.force_authenticate(user=self.admin)
        self.project = Project.objects.create(
            name='DeleteGuard', location='Karachi', total_plots=10, status='booking_open')
        self.phase = ProjectPhase.objects.create(
            project=self.project, phase_number=1, name='Phase 1', total_plots=10,
            price_per_marla=Decimal('100'), status='booking_open')
        self.customer = Customer.objects.create(
            first_name='Del', last_name='Guard', cnic='35202-5555555-1',
            phone='+92-300-5555555', created_by=self.admin)

    def make_plot(self, number, status_='booked'):
        return Plot.objects.create(
            plot_number=number, project=self.project, phase=self.phase, block='A',
            plot_type='residential', size_marla=Decimal('5'), size_sqft=Decimal('1361.25'),
            price=Decimal('500000'), holding_deposit=Decimal('50000'), status=status_)

    def make_booking(self, number, plot_status='booked'):
        plot = self.make_plot(number, plot_status)
        return Booking.objects.create(
            customer=self.customer, plot=plot, total_amount=Decimal('500000'),
            advance_paid=Decimal('0'), status='confirmed', created_by=self.admin)

    def make_verified_payment(self, booking, amount='100000'):
        from finance.accounting import cash_bank_head
        payment = Payment.objects.create(
            booking=booking, received_into=cash_bank_head('cash'),
            amount=Decimal(amount), payment_date=date.today(), payment_method='cash',
            payment_type='advance', status='pending', created_by=self.admin)
        payment.status = 'verified'
        payment.verified_by = self.admin
        payment.save()
        return payment

    def test_reversed_payment_returns_400_not_500(self):
        booking = self.make_booking('DG-1')
        payment = self.make_verified_payment(booking)
        payment.status = 'reversed'
        payment.save()

        booking.refresh_from_db()
        self.assertEqual(booking.payments.filter(status='verified').count(), 0,
                         'precondition: the old guard saw no verified money here')
        self.assertTrue(
            Voucher.objects.filter(reference_type='Payment', reference_id=payment.pk).exists(),
            'precondition: the receipt voucher is still on the books')

        response = self.client.delete(reverse('booking-detail', args=[booking.pk]))

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(Booking.objects.filter(pk=booking.pk).exists())
        self.assertTrue(Payment.objects.filter(pk=payment.pk).exists())

    def test_bounced_payment_returns_400_not_500(self):
        """Same shape: bouncing a cleared cheque also posts a reversal."""
        booking = self.make_booking('DG-2')
        payment = self.make_verified_payment(booking)
        payment.status = 'bounced'
        payment.save()

        response = self.client.delete(reverse('booking-detail', args=[booking.pk]))

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(Booking.objects.filter(pk=booking.pk).exists())

    def test_still_verified_payment_keeps_returning_400(self):
        booking = self.make_booking('DG-3')
        self.make_verified_payment(booking)

        response = self.client.delete(reverse('booking-detail', args=[booking.pk]))

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(Booking.objects.filter(pk=booking.pk).exists())

    def test_booking_without_payments_is_still_deletable(self):
        """The legitimate case must keep working, and release the plot."""
        booking = self.make_booking('DG-4')
        plot = booking.plot

        response = self.client.delete(reverse('booking-detail', args=[booking.pk]))

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Booking.objects.filter(pk=booking.pk).exists())
        plot.refresh_from_db()
        self.assertEqual(plot.status, 'available')

    def test_booking_with_only_a_pending_payment_is_still_deletable(self):
        """A pending payment has never posted, so nothing financial is lost."""
        from finance.accounting import cash_bank_head
        booking = self.make_booking('DG-5')
        Payment.objects.create(
            booking=booking, received_into=cash_bank_head('cash'),
            amount=Decimal('10000'), payment_date=date.today(), payment_method='cash',
            payment_type='advance', status='pending', created_by=self.admin)

        response = self.client.delete(reverse('booking-detail', args=[booking.pk]))

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Booking.objects.filter(pk=booking.pk).exists())
