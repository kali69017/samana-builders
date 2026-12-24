"""Regression cover for finding F27 — API actions must not be laxer than the web.

Three DRF surfaces admitted a role that the equivalent web route refuses. None
was a deliberate difference; each was a viewset-level permission falling through
to a broad default:

* `POST /api/bookings/<pk>/confirm/` and `.../cancel/` fell through to
  `IsStaffOrAbove`, whose write tuple includes **sales**, while
  `booking_confirm_view` / `booking_cancel_view` are `management_or_above`
  (capability `bookings.manage`). The `deliver` action already checked that
  capability — `confirm` and `cancel` simply had not been given it.
* `POST /api/refunds/` allowed **sales**, because `IsStaffReadAdminWrite` is
  shared by the payment *and* refund viewsets and its create allowance exists
  for payments (`PAYMENT_CREATE_ROLES` includes sales). The web
  `refund_create_view` is `@finance_or_above`. A refund is money going out, so
  letting sales be its maker breaks the maker-checker boundary.

Each test checks the API and the web route agree for the *same* role, which is
the property that was actually broken — not just that one status code changed.
"""
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from bookings.models import Booking
from core.models import UserProfile
from customers.models import Customer
from finance.accounting import cash_bank_head
from payments.models import Payment
from properties.models import Plot, Project


def make_user(username, role):
    user = User.objects.create_user(username, f'{username}@example.com', 'pass12345')
    UserProfile.objects.create(user=user, role=role)
    return user


class GateParityMixin:
    def build(self):
        self.project = Project.objects.create(
            name=f'Gate {self._testMethodName[:26]}', location='Lahore',
            status='booking_open')
        self.plot = Plot.objects.create(
            project=self.project, plot_number=f'G-{self._testMethodName[:12]}',
            size_marla=Decimal('5.00'), price=Decimal('100000.00'),
            holding_deposit=Decimal('1000.00'), status='available')
        self.customer = Customer.objects.create(
            first_name='Gate', last_name='Buyer', cnic='77777-7777777-7',
            phone='03007778888', email='gate@example.com')
        self.booking = Booking.objects.create(
            customer=self.customer, plot=self.plot,
            total_amount=Decimal('100000.00'), advance_paid=Decimal('10000.00'),
            source='walk_in')

    def api_as(self, user):
        client = APIClient()
        client.force_authenticate(user=user)
        return client

    def web_denied(self, response):
        """A web gate denial is a 302 to the dashboard, never a 403."""
        return (response.status_code == 302
                and '/dashboard/' in response.get('Location', ''))


class BookingConfirmGateParityTests(GateParityMixin, TestCase):
    def setUp(self):
        self.build()
        self.sales = make_user('gate_sales', 'sales')
        self.management = make_user('gate_mgmt', 'management')

    def test_api_confirm_refuses_sales(self):
        res = self.api_as(self.sales).post(
            f'/api/bookings/{self.booking.pk}/confirm/', {}, format='json')
        self.assertEqual(res.status_code, 403, res.data)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, 'pending')

    def test_web_confirm_also_refuses_sales(self):
        """The property under test: both surfaces agree for the same role."""
        self.client.force_login(self.sales)
        res = self.client.post(reverse('booking_confirm', args=[self.booking.pk]))
        self.assertTrue(self.web_denied(res), res.get('Location', res.status_code))

    def test_api_confirm_allows_management(self):
        res = self.api_as(self.management).post(
            f'/api/bookings/{self.booking.pk}/confirm/', {}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, 'confirmed')


class BookingCancelGateParityTests(GateParityMixin, TestCase):
    def setUp(self):
        self.build()
        self.sales = make_user('cancel_sales', 'sales')
        self.management = make_user('cancel_mgmt', 'management')

    def test_api_cancel_refuses_sales(self):
        res = self.api_as(self.sales).post(
            f'/api/bookings/{self.booking.pk}/cancel/',
            {'reason': 'other'}, format='json')
        self.assertEqual(res.status_code, 403, res.data)
        self.booking.refresh_from_db()
        self.assertNotEqual(self.booking.status, 'cancelled')

    def test_web_cancel_also_refuses_sales(self):
        self.client.force_login(self.sales)
        res = self.client.post(reverse('booking_cancel', args=[self.booking.pk]),
                               {'cancellation_reason': 'other'})
        self.assertTrue(self.web_denied(res), res.get('Location', res.status_code))

    def test_api_cancel_allows_management(self):
        res = self.api_as(self.management).post(
            f'/api/bookings/{self.booking.pk}/cancel/',
            {'reason': 'other'}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, 'cancelled')


class RefundCreateGateParityTests(GateParityMixin, TestCase):
    def setUp(self):
        self.build()
        self.sales = make_user('refund_sales', 'sales')
        self.accounts = make_user('refund_accounts', 'accounts')
        Payment.objects.create(
            booking=self.booking, received_into=cash_bank_head('cash'),
            amount=Decimal('50000.00'), payment_date='2026-02-01',
            payment_method='cash', payment_type='installment',
            status='verified', created_by=self.accounts,
            verified_by=self.accounts)
        self.booking.refresh_from_db()

    def payload(self):
        return {
            'booking': self.booking.pk,
            'amount': '1000.00',
            'reason': 'overpayment',
            'refund_method': 'cash',
            'paid_from': cash_bank_head('cash').pk,
        }

    def test_api_refund_create_refuses_sales(self):
        """A *valid* body, so this proves the gate and not just validation.

        The original symptom was a 400 rather than a 403 — the permission class
        let sales through and the empty test body failed validation instead,
        which looked like a refusal but was not one.
        """
        res = self.api_as(self.sales).post(
            '/api/refunds/', self.payload(), format='json')
        self.assertEqual(res.status_code, 403, res.data)
        self.assertEqual(self.booking.refunds.count(), 0)

    def test_web_refund_create_also_refuses_sales(self):
        self.client.force_login(self.sales)
        res = self.client.post(reverse('refund_create'), self.payload())
        self.assertTrue(self.web_denied(res), res.get('Location', res.status_code))
        self.assertEqual(self.booking.refunds.count(), 0)

    def test_api_refund_create_allows_accounts(self):
        res = self.api_as(self.accounts).post(
            '/api/refunds/', self.payload(), format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(self.booking.refunds.count(), 1)

    def test_sales_may_still_create_a_payment(self):
        """The allowance the shared class exists for must survive the fix."""
        res = self.api_as(self.sales).post('/api/payments/', {
            'booking': self.booking.pk,
            'received_into': cash_bank_head('cash').pk,
            'amount': '2500.00',
            'payment_date': '2026-02-02',
            'payment_method': 'cash',
            'payment_type': 'installment',
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)


class UserCreateResponseTests(TestCase):
    """`POST /api/users/` must identify the user it created (finding F27b).

    Without `id` in the response a caller cannot act on the new user at all, and
    the symptom is misleading: the follow-up request goes to
    `/api/users/undefined/toggle_active/` and comes back **404**, which reads as
    "that action does not exist" rather than "the create response was
    incomplete". The action existed and was registered the whole time.
    """

    def setUp(self):
        self.admin = make_user('mk_admin', 'admin')
        self.client_api = APIClient()
        self.client_api.force_authenticate(user=self.admin)

    def test_create_response_includes_the_new_user_id(self):
        res = self.client_api.post('/api/users/', {
            'username': 'created_via_api', 'email': 'cva@example.com',
            'password': 'pass12345', 'first_name': 'Created',
            'last_name': 'ViaApi', 'role': 'sales',
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertIn('id', res.data)
        created = User.objects.get(username='created_via_api')
        self.assertEqual(res.data['id'], created.pk)

    def test_the_returned_id_is_usable_for_a_follow_up_action(self):
        res = self.client_api.post('/api/users/', {
            'username': 'toggle_target', 'email': 'tt@example.com',
            'password': 'pass12345', 'first_name': 'Toggle',
            'last_name': 'Target', 'role': 'sales',
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        toggle = self.client_api.post(
            f"/api/users/{res.data['id']}/toggle_active/", {}, format='json')
        self.assertEqual(toggle.status_code, 200, toggle.data)
        self.assertFalse(User.objects.get(username='toggle_target').is_active)

    def test_the_password_is_not_echoed_back(self):
        res = self.client_api.post('/api/users/', {
            'username': 'secret_check', 'email': 'sc@example.com',
            'password': 'pass12345', 'first_name': 'Secret',
            'last_name': 'Check', 'role': 'sales',
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertNotIn('password', res.data)
