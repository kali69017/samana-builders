"""Overdue installments are derived from the due date, not a stored status.

Regression cover for finding **F10**. `'overdue'` is a member of
`Installment.STATUS_CHOICES` but **no application code ever assigns it** — it is
written only by seed scripts and tests, and every `refresh_statuses()` /
`recalculate_paid_amount()` pass rewrites a row to pending/partial/paid. Four
readers filtered on it:

* the receivables aging report (`core/views_settings.py`),
* the dashboard **Overdue Installments** card and top-defaulters list,
* the AI context builder.

So all of them reported **zero** overdue while installments sat months past due.
Measured on the real dev data during the manual run: 10 genuinely past-due
unpaid installments, `status='overdue'` count of 0.

`Installment.objects.overdue()` now derives it. These tests pin the derivation
and the two consumers most likely to regress.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from bookings.models import Booking, Installment, InstallmentPlan
from core.models import UserProfile
from customers.models import Customer
from properties.models import Plot, Project


class OverdueDerivationTests(TestCase):
    def setUp(self):
        self.today = date.today()
        customer = Customer.objects.create(
            first_name='Od', last_name='Buyer', phone='03001234567',
            cnic='12121-2121212-1')
        project = Project.objects.create(
            name='Od Project', location='Lahore', status='booking_open')
        plot = Plot.objects.create(
            plot_number='OD-1', project=project, size_marla=Decimal('5'),
            price=Decimal('400000'))
        self.booking = Booking.objects.create(
            customer=customer, plot=plot, total_amount=Decimal('400000'),
            advance_paid=Decimal('0'), status='confirmed')
        self.plan = InstallmentPlan.objects.create(
            booking=self.booking, total_installments=4,
            installment_amount=Decimal('100000'),
            down_payment_amount=Decimal('0'), start_date=date(2026, 1, 1),
            frequency='monthly', due_day=1)
        self.plan.is_manually_edited = True   # keep recalculate() off the amounts
        self.plan.save(update_fields=['is_manually_edited'])

    def row(self, days_offset, status='pending', number=None):
        return Installment.objects.create(
            plan=self.plan,
            installment_number=number or (self.plan.installments.count() + 1),
            due_date=self.today + timedelta(days=days_offset),
            amount=Decimal('100000'), status=status)

    # ── the derivation itself ───────────────────────────────────────────────

    def test_a_past_due_unpaid_row_is_overdue_without_the_status(self):
        row = self.row(-45, status='pending')
        self.assertEqual(row.status, 'pending')
        self.assertIn(row, Installment.objects.overdue())

    def test_a_past_due_partial_row_is_overdue(self):
        self.assertIn(self.row(-10, status='partial'), Installment.objects.overdue())

    def test_a_past_due_paid_row_is_not_overdue(self):
        self.assertNotIn(self.row(-10, status='paid'), Installment.objects.overdue())

    def test_a_future_row_is_not_overdue(self):
        self.assertNotIn(self.row(30), Installment.objects.overdue())

    def test_a_row_due_today_is_not_yet_overdue(self):
        self.assertNotIn(self.row(0), Installment.objects.overdue())

    def test_a_legacy_row_carrying_the_status_is_still_counted_when_past_due(self):
        """Historical and seeded rows must not drop out of the report."""
        self.assertIn(self.row(-5, status='overdue'), Installment.objects.overdue())

    def test_as_of_lets_the_caller_ask_about_another_date(self):
        row = self.row(10)
        self.assertNotIn(row, Installment.objects.overdue())
        self.assertIn(row, Installment.objects.overdue(
            as_of=self.today + timedelta(days=20)))

    def test_the_old_status_filter_would_have_found_nothing(self):
        """The defect, stated as a test: three overdue rows, status says zero."""
        for offset in (-90, -45, -5):
            self.row(offset)
        self.assertEqual(Installment.objects.filter(status='overdue').count(), 0)
        self.assertEqual(Installment.objects.overdue().count(), 3)


class OverdueConsumerTests(TestCase):
    """The report and the dashboard must show what the derivation finds."""

    def setUp(self):
        self.today = date.today()
        self.user = User.objects.create_user(
            'od_acc', 'oa@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='accounts')
        self.client.force_login(self.user)

        customer = Customer.objects.create(
            first_name='Od', last_name='Late', phone='03009998888',
            cnic='13131-3131313-1')
        project = Project.objects.create(
            name='Od Late Project', location='Lahore', status='booking_open')
        plot = Plot.objects.create(
            plot_number='ODL-1', project=project, size_marla=Decimal('5'),
            price=Decimal('300000'))
        booking = Booking.objects.create(
            customer=customer, plot=plot, total_amount=Decimal('300000'),
            advance_paid=Decimal('0'), status='confirmed')
        plan = InstallmentPlan.objects.create(
            booking=booking, total_installments=3,
            installment_amount=Decimal('100000'),
            down_payment_amount=Decimal('0'), start_date=date(2026, 1, 1),
            frequency='monthly', due_day=1)
        plan.is_manually_edited = True
        plan.save(update_fields=['is_manually_edited'])
        # 100 days past due — comfortably into the 90+ bucket.
        Installment.objects.create(
            plan=plan, installment_number=1,
            due_date=self.today - timedelta(days=100),
            amount=Decimal('100000'), status='pending')
        self.booking = booking

    def test_the_aging_report_does_not_bucket_a_100_day_debt_as_current(self):
        response = self.client.get(reverse('receivables_aging'))
        self.assertEqual(response.status_code, 200)
        buckets = response.context['buckets']
        self.assertEqual(
            len(buckets['current']['customers']), 0,
            'a 100-day-old unpaid installment must not read as "current"')
        self.assertEqual(len(buckets['90_plus']['customers']), 1)

    def test_the_dashboard_counts_it(self):
        self.client.force_login(
            User.objects.create_superuser('od_root', 'or@example.com', 'pass12345'))
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['overdue_installments'], 1)
