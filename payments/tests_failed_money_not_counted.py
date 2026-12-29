"""Money that never arrived must not appear in a total labelled as money.

The same fault as the rejected expense, in two more places: the payments list
summed every status — so a refused, bounced or reversed payment counted as
though it had been received — and the refunds list summed every refund,
including the ones that were rejected.

The ledger was never involved. A rejected payment posts no voucher and a
reversal posts an offsetting one, so the dashboard and Financial Reports were
always right; only these pages' own arithmetic disagreed with them.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from bookings.models import Booking
from core.models import UserProfile
from customers.models import Customer
from properties.models import Plot, Project, ProjectPhase

from .models import Payment, Refund


class FailedPaymentsNotCountedTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('acct', 'a@example.com', 'pass12345')
        UserProfile.objects.update_or_create(
            user=self.user, defaults={'role': 'accounts'})
        self.client.force_login(self.user)

        project = Project.objects.create(name='Riverside', location='Karachi',
                                         total_plots=1, status='booking_open')
        phase = ProjectPhase.objects.create(
            project=project, phase_number=1, name='Phase 1',
            total_plots=1, price_per_marla=Decimal('100000'))
        plot = Plot.objects.create(
            project=project, phase=phase, plot_number='A-1',
            size_marla=Decimal('5'), size_sqft=Decimal('1361.25'),
            price=Decimal('500000'), holding_deposit=Decimal('50000'),
            status='available')
        customer = Customer.objects.create(
            first_name='Ali', last_name='Kashif', cnic='35202-2222222-2',
            phone='+92-300-2222222')
        self.booking = Booking.objects.create(
            customer=customer, plot=plot, total_amount=Decimal('500000'),
            booking_date=date.today())

        def pay(amount, status):
            return Payment.objects.create(
                booking=self.booking, amount=Decimal(amount),
                payment_date=date.today(), payment_type='installment',
                payment_method='cash', status=status)

        self.good = pay('100000', 'verified')
        self.in_flight = pay('50000', 'pending')
        self.rejected = pay('9000', 'rejected')
        self.bounced = pay('8000', 'bounced')
        self.reversed = pay('7000', 'reversed')

    def _context(self, **params):
        response = self.client.get(reverse('payments'), params)
        self.assertEqual(response.status_code, 200)
        return response.context

    def test_failed_payments_are_left_out_of_the_total(self):
        """150,000 is real. The page used to say 174,000."""
        self.assertEqual(self._context()['total_amount'], Decimal('150000'))

    def test_failed_payments_are_left_out_of_this_month(self):
        self.assertEqual(self._context()['month_amount'], Decimal('150000'))

    def test_in_flight_payments_still_count(self):
        """Pending is recorded and not failed; excluding it is a different
        question, and the dashboard already answers it from verified only."""
        total = self._context()['total_amount']
        self.assertEqual(total, self.good.amount + self.in_flight.amount)

    def test_the_failed_rows_are_still_listed(self):
        rows = list(self._context()['payments'])
        for payment in (self.rejected, self.bounced, self.reversed):
            self.assertIn(payment, rows)

    def test_filtering_to_bounced_totals_the_bounced(self):
        """Then it is what was asked for, and the filter is on screen."""
        context = self._context(status='bounced')
        self.assertEqual(context['total_amount'], Decimal('8000'))

    def test_filtering_to_rejected_totals_the_rejected(self):
        self.assertEqual(self._context(status='rejected')['total_amount'],
                         Decimal('9000'))


class RejectedRefundsNotCountedTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('acct2', 'a2@example.com', 'pass12345')
        UserProfile.objects.update_or_create(
            user=self.user, defaults={'role': 'admin'})
        self.client.force_login(self.user)

        project = Project.objects.create(name='Hilltop', location='Lahore',
                                         total_plots=1, status='booking_open')
        phase = ProjectPhase.objects.create(
            project=project, phase_number=1, name='Phase 1',
            total_plots=1, price_per_marla=Decimal('100000'))
        plot = Plot.objects.create(
            project=project, phase=phase, plot_number='B-1',
            size_marla=Decimal('5'), size_sqft=Decimal('1361.25'),
            price=Decimal('500000'), holding_deposit=Decimal('50000'),
            status='available')
        customer = Customer.objects.create(
            first_name='Sara', last_name='Khan', cnic='35202-3333333-3',
            phone='+92-300-3333333')
        booking = Booking.objects.create(
            customer=customer, plot=plot, total_amount=Decimal('500000'),
            booking_date=date.today())

        def refund(amount, status):
            return Refund.objects.create(
                booking=booking, amount=Decimal(amount), status=status,
                reason='overpayment', approved_by=self.user)

        self.processed = refund('60000', 'processed')
        self.pending = refund('20000', 'pending')
        self.rejected = refund('5000', 'rejected')

    def _context(self, **params):
        response = self.client.get(reverse('refunds'), params)
        self.assertEqual(response.status_code, 200)
        return response.context

    def test_a_rejected_refund_is_left_out_of_the_total(self):
        """80,000 is live. The page used to say 85,000."""
        self.assertEqual(self._context()['total_amount'], Decimal('80000'))

    def test_the_rejected_row_is_still_listed(self):
        self.assertIn(self.rejected, list(self._context()['refunds']))

    def test_filtering_to_rejected_totals_the_rejected(self):
        self.assertEqual(self._context(status='rejected')['total_amount'],
                         Decimal('5000'))
