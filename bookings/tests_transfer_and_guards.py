"""Regression cover for findings F20-F23, raised by the bookings Playwright suite.

Four independent pre-existing defects, all in the booking subsystem:

* **F20** — `booking_transfer.html` iterates `{% for field in form %}` but the
  view never passed `form`, so the page rendered **no fields at all** and the
  transfer feature was unreachable from the UI. The hand-rolled POST handler
  also had three validation holes behind it.
* **F21** — `InstallmentPlan.due_day` was unbounded in practice: the form's
  `if day and ...` skipped zero, and the serializer had no check.
* **F22** — `BookingSerializer` (the update serializer) never re-applied the
  under-selling guard that `BookingCreateSerializer` enforces, so a PATCH could
  walk a booking's value below the plot's total cost.
* **F23** — `installment_amount: 0` and tiny-balance rounding both reached
  `Installment`'s `amount__gt=0` constraint as a 500.
"""
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from bookings.models import Booking, BookingTransfer, Installment, InstallmentPlan
from core.models import UserProfile
from customers.models import Customer
from properties.models import Plot, Project


def make_staff(username, role='super_admin'):
    user = User.objects.create_user(username, f'{username}@example.com', 'pass12345')
    UserProfile.objects.create(user=user, role=role)
    return user


class BookingFixtureMixin:
    def build(self, price='1000000.00', holding='0.00'):
        self.project = Project.objects.create(
            name=f'Guard {self._testMethodName[:30]}', location='Lahore',
            status='booking_open',
        )
        self.plot = Plot.objects.create(
            project=self.project, plot_number=f'G-{self._testMethodName[:12]}',
            size_marla=Decimal('5.00'),
            price=Decimal(price), holding_deposit=Decimal(holding),
            status='available',
        )
        self.customer = Customer.objects.create(
            first_name='Guard', last_name='Customer', cnic='11111-1111111-1',
            phone='03001234567', email='guard@example.com',
        )
        self.other = Customer.objects.create(
            first_name='Other', last_name='Customer', cnic='22222-2222222-2',
            phone='03007654321', email='other@example.com',
        )
        self.booking = Booking.objects.create(
            customer=self.customer, plot=self.plot,
            total_amount=Decimal(price), advance_paid=Decimal('0.00'),
            source='walk_in',
        )


# ─── F20: booking transfer ───────────────────────────────────────────────────

class BookingTransferFormRendersTests(BookingFixtureMixin, TestCase):
    def setUp(self):
        self.build()
        self.user = make_staff('transfer_actor')
        self.client.force_login(self.user)
        self.url = reverse('booking_transfer', args=[self.booking.pk])

    def test_page_renders_the_four_transfer_fields(self):
        """The whole point of F20: the form was invisible."""
        html = self.client.get(self.url).content.decode('utf-8', 'replace')
        for name in ('to_customer', 'transfer_fee',
                     'previous_payments_handling', 'notes'):
            with self.subTest(field=name):
                self.assertIn(f'name="{name}"', html)

    def test_dropdown_excludes_the_current_owner(self):
        form = self.client.get(self.url).context['form']
        choices = set(form.fields['to_customer'].queryset)
        self.assertIn(self.other, choices)
        self.assertNotIn(self.customer, choices)

    def test_a_valid_transfer_moves_the_booking(self):
        res = self.client.post(self.url, {
            'to_customer': self.other.pk, 'transfer_fee': '5000.00',
            'previous_payments_handling': 'transfer', 'notes': 'agreed',
        })
        self.assertEqual(res.status_code, 302)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.customer, self.other)
        transfer = BookingTransfer.objects.get(booking=self.booking)
        self.assertEqual(transfer.from_customer, self.customer)
        self.assertEqual(transfer.to_customer, self.other)
        self.assertEqual(transfer.transfer_fee, Decimal('5000.00'))
        self.assertEqual(transfer.approved_by, self.user)

    def test_non_numeric_fee_is_a_field_error_not_a_500(self):
        """`Decimal(request.POST.get(...))` raised InvalidOperation."""
        res = self.client.post(self.url, {
            'to_customer': self.other.pk, 'transfer_fee': 'abc',
            'previous_payments_handling': 'transfer',
        })
        self.assertEqual(res.status_code, 200)
        self.assertIn('transfer_fee', res.context['form'].errors)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.customer, self.customer)

    def test_negative_fee_is_refused(self):
        res = self.client.post(self.url, {
            'to_customer': self.other.pk, 'transfer_fee': '-1',
            'previous_payments_handling': 'transfer',
        })
        self.assertEqual(res.status_code, 200)
        self.assertIn('transfer_fee', res.context['form'].errors)

    def test_transfer_to_the_same_customer_is_refused(self):
        """Excluded from the dropdown, but the POST was never checked."""
        res = self.client.post(self.url, {
            'to_customer': self.customer.pk, 'transfer_fee': '0',
            'previous_payments_handling': 'transfer',
        })
        self.assertEqual(res.status_code, 200)
        self.assertIn('to_customer', res.context['form'].errors)
        self.assertFalse(BookingTransfer.objects.filter(booking=self.booking).exists())

    def test_blank_fee_defaults_to_zero(self):
        res = self.client.post(self.url, {
            'to_customer': self.other.pk, 'transfer_fee': '',
            'previous_payments_handling': 'transfer',
        })
        self.assertEqual(res.status_code, 302)
        self.assertEqual(
            BookingTransfer.objects.get(booking=self.booking).transfer_fee,
            Decimal('0'))

    def test_missing_target_customer_is_refused(self):
        res = self.client.post(self.url, {
            'transfer_fee': '0', 'previous_payments_handling': 'transfer'})
        self.assertEqual(res.status_code, 200)
        self.assertIn('to_customer', res.context['form'].errors)


class BookingDetailTimelineTests(BookingFixtureMixin, TestCase):
    """`booking_detail.html` referenced two fields that do not exist."""

    def setUp(self):
        self.build()
        self.client.force_login(make_staff('timeline_actor'))

    def test_cancelled_timeline_shows_the_cancellation_date(self):
        from django.utils import timezone
        self.booking.status = 'cancelled'
        self.booking.cancelled_at = timezone.now()
        self.booking.save()
        html = self.client.get(
            reverse('booking_detail', args=[self.booking.pk]),
        ).content.decode('utf-8', 'replace')
        self.assertIn('Booking Cancelled', html)
        # `cancelled_at` is stored in UTC and the template renders it in the
        # project's local zone, so compare against the localised value. Using a
        # naive strftime made this test fail for the hours of each day when the
        # two dates differ.
        self.assertIn(
            timezone.localtime(self.booking.cancelled_at).strftime('%d %b %Y'),
            html)

    def test_completed_timeline_shows_the_delivery_date(self):
        from datetime import date
        self.booking.status = 'completed'
        self.booking.delivery_date = date(2026, 3, 4)
        self.booking.save()
        html = self.client.get(
            reverse('booking_detail', args=[self.booking.pk]),
        ).content.decode('utf-8', 'replace')
        self.assertIn('Booking Completed', html)
        self.assertIn('04 Mar 2026', html)


# ─── F21: due_day bounds ─────────────────────────────────────────────────────

class DueDayBoundsTests(BookingFixtureMixin, TestCase):
    def setUp(self):
        self.build()
        self.user = make_staff('due_day_actor')
        self.api = APIClient()
        self.api.force_authenticate(user=self.user)

    def plan_payload(self, due_day):
        return {
            'booking': self.booking.pk, 'total_installments': 4,
            'installment_amount': '1000.00', 'down_payment_amount': '0',
            'start_date': '2026-02-01', 'frequency': 'monthly',
            'due_day': due_day,
        }

    def test_api_refuses_day_zero(self):
        """`if day and ...` in the form skipped zero; the API had no check."""
        res = self.api.post('/api/installment-plans/', self.plan_payload(0), format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('due_day', res.data)

    def test_api_refuses_day_above_28(self):
        res = self.api.post('/api/installment-plans/', self.plan_payload(31), format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('due_day', res.data)

    def test_api_accepts_the_boundaries(self):
        for day in (1, 28):
            with self.subTest(due_day=day):
                InstallmentPlan.objects.filter(booking=self.booking).delete()
                res = self.api.post(
                    '/api/installment-plans/', self.plan_payload(day), format='json')
                self.assertEqual(res.status_code, 201, res.data)

    def test_form_refuses_day_zero(self):
        from bookings.forms import InstallmentPlanForm
        form = InstallmentPlanForm(data={
            'booking': self.booking.pk, 'total_installments': 4,
            'installment_amount': '1000.00', 'down_payment_amount': '0',
            'start_date': '2026-02-01', 'frequency': 'monthly', 'due_day': 0,
            'late_fee_per_day': '0', 'grace_period_days': 0,
        })
        self.assertFalse(form.is_valid())
        self.assertIn('due_day', form.errors)


# ─── F22: the update serializer's missing price floor ────────────────────────

class BookingUpdateUnderSellTests(BookingFixtureMixin, TestCase):
    def setUp(self):
        self.build(price='1000000.00')
        self.api = APIClient()
        self.api.force_authenticate(user=make_staff('patch_actor'))

    def test_patch_below_plot_total_cost_is_refused(self):
        res = self.api.patch(
            f'/api/bookings/{self.booking.pk}/',
            {'total_amount': '100000.00'}, format='json')
        self.assertEqual(res.status_code, 400, res.data)
        self.assertIn('total_amount', res.data)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.total_amount, Decimal('1000000.00'))

    def test_patch_at_or_above_total_cost_is_accepted(self):
        res = self.api.patch(
            f'/api/bookings/{self.booking.pk}/',
            {'total_amount': '1200000.00'}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.total_amount, Decimal('1200000.00'))

    def test_charges_count_towards_the_floor(self):
        """`total_cost` is price + development/lease/other, not just price."""
        self.plot.development_charge = Decimal('300000.00')
        self.plot.save()
        res = self.api.patch(
            f'/api/bookings/{self.booking.pk}/',
            {'total_amount': '1000000.00'}, format='json')
        self.assertEqual(res.status_code, 400, res.data)

    def test_an_unrelated_patch_still_succeeds(self):
        """The new validate() must not block edits that touch no money."""
        res = self.api.patch(
            f'/api/bookings/{self.booking.pk}/',
            {'notes': 'a note'}, format='json')
        self.assertEqual(res.status_code, 200, res.data)


# ─── F23: zero installment amounts ───────────────────────────────────────────

class ZeroInstallmentAmountTests(BookingFixtureMixin, TestCase):
    def setUp(self):
        self.build(price='1000000.00')
        self.api = APIClient()
        self.api.force_authenticate(user=make_staff('inst_actor'))

    def post_plan(self, **overrides):
        payload = {
            'booking': self.booking.pk, 'total_installments': 12,
            'installment_amount': '1000.00', 'down_payment_amount': '0',
            'start_date': '2026-02-01', 'frequency': 'monthly',
        }
        payload.update(overrides)
        return self.api.post('/api/installment-plans/', payload, format='json')

    def test_zero_installment_amount_is_400_not_500(self):
        res = self.post_plan(installment_amount='0')
        self.assertEqual(res.status_code, 400)
        self.assertIn('installment_amount', res.data)

    def test_negative_installment_amount_is_refused(self):
        res = self.post_plan(installment_amount='-5')
        self.assertEqual(res.status_code, 400)
        self.assertIn('installment_amount', res.data)

    def test_zero_installment_count_is_refused(self):
        res = self.post_plan(total_installments=0)
        self.assertEqual(res.status_code, 400)
        self.assertIn('total_installments', res.data)

    def test_negative_down_payment_is_refused(self):
        res = self.post_plan(down_payment_amount='-1')
        self.assertEqual(res.status_code, 400)
        self.assertIn('down_payment_amount', res.data)


class RecalculateRoundingTests(BookingFixtureMixin, TestCase):
    """`recalculate()` could emit a 0.00 row and trip `amount__gt=0`."""

    def setUp(self):
        self.build(price='10000.00')

    def plan_with(self, advance, count):
        self.booking.advance_paid = Decimal(advance)
        self.booking.save()
        plan = InstallmentPlan.objects.create(
            booking=self.booking, total_installments=count,
            installment_amount=Decimal('0.01'),
            down_payment_amount=Decimal('0'),
            start_date='2026-02-01', frequency='monthly',
        )
        for number in range(1, count + 1):
            Installment.objects.create(
                plan=plan, installment_number=number,
                amount=Decimal('0.01'), due_date='2026-02-01',
            )
        return plan

    def assert_all_positive(self, plan):
        amounts = list(plan.installments.values_list('amount', flat=True))
        self.assertEqual(len(amounts), plan.total_installments)
        for amount in amounts:
            self.assertGreater(amount, Decimal('0'), amounts)

    def test_base_rounding_to_zero_does_not_raise(self):
        """0.10 spread over 30 rows -> base quantizes to 0.00."""
        plan = self.plan_with('9999.90', 30)
        plan.recalculate()
        self.assert_all_positive(plan)

    def test_last_row_rounding_to_zero_does_not_raise(self):
        """0.29 over 30 rows -> base rounds up, remainder lands on 0.00."""
        plan = self.plan_with('9999.71', 30)
        plan.recalculate()
        self.assert_all_positive(plan)

    def test_an_ordinary_spread_is_unchanged(self):
        """The fix must only fire on the degenerate case."""
        plan = self.plan_with('1000.00', 4)
        plan.recalculate()
        amounts = list(
            plan.installments.order_by('installment_number')
            .values_list('amount', flat=True))
        self.assertEqual(amounts, [Decimal('2250.00')] * 4)
        self.assertEqual(sum(amounts), Decimal('9000.00'))
