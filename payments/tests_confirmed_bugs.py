"""Regression cover for confirmed payments-module findings.

* PAY-EC-12 — a PATCH could turn a payment into a cheque with no cheque
  number and no bank name (the rule existed only on the create serializer).
* PAY-EC-13 — ``amount_in_words`` fell through to ``str(n)`` once the crore
  component reached 100, printing raw digits on a receipt.
* PAY-SEC-08 — ``refunds.html`` offered Approve / Reject / Process to roles
  whose routes refuse them.
* Maker-checker — the self-verification refusal message described a rule the
  code does not implement.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from bookings.models import Booking
from core.models import UserProfile
from customers.models import Customer
from finance.models import AccountHead
from payments.models import Payment, Refund
from payments.utils import amount_in_words
from properties.models import Plot, Project


# ─── PAY-EC-13 — amount_in_words ────────────────────────────────────────────
class AmountInWordsTests(TestCase):
    """The first block pins output that already worked, byte for byte, so a
    change to the large-number path cannot silently reword a normal receipt."""

    PINNED = [
        (0, 'Zero'),
        (1, 'Rupees One Only'),
        (19, 'Rupees Nineteen Only'),
        (21, 'Rupees Twenty One Only'),
        (100, 'Rupees One Hundred Only'),
        (101, 'Rupees One Hundred and One Only'),
        (999, 'Rupees Nine Hundred and Ninety Nine Only'),
        (1000, 'Rupees One Thousand Only'),
        (1001, 'Rupees One Thousand and One Only'),
        (1100, 'Rupees One Thousand One Hundred Only'),
        (10000, 'Rupees Ten Thousand Only'),
        (100000, 'Rupees One Lakh Only'),
        (999999, 'Rupees Nine Lakh Ninety Nine Thousand Nine Hundred and Ninety Nine Only'),
        (1000000, 'Rupees Ten Lakh Only'),
        (10000000, 'Rupees One Crore Only'),
        (12345678,
         'Rupees One Crore Twenty Three Lakh Forty Five Thousand Six Hundred and Seventy Eight Only'),
        (100000000, 'Rupees Ten Crore Only'),
        (999999999,
         'Rupees Ninety Nine Crore Ninety Nine Lakh Ninety Nine Thousand '
         'Nine Hundred and Ninety Nine Only'),
    ]

    def test_existing_amounts_are_unchanged(self):
        for amount, expected in self.PINNED:
            self.assertEqual(amount_in_words(amount), expected, amount)

    def test_none_is_zero(self):
        self.assertEqual(amount_in_words(None), 'Zero')

    def test_decimal_input_is_rounded(self):
        self.assertEqual(amount_in_words(Decimal('1000.49')), 'Rupees One Thousand Only')

    def test_one_arab_renders_in_words(self):
        # 10^9. Previously "Rupees 100 Crore Only".
        self.assertEqual(amount_in_words(1000000000), 'Rupees One Arab Only')

    def test_arab_component_renders_in_words(self):
        self.assertEqual(
            amount_in_words(1234567890),
            'Rupees One Arab Twenty Three Crore Forty Five Lakh Sixty Seven '
            'Thousand Eight Hundred and Ninety Only',
        )

    def test_one_kharab_renders_in_words(self):
        # The PAY-EC-13 amount. Previously "Rupees 10000 Crore Only".
        self.assertEqual(amount_in_words(100000000000), 'Rupees One Kharab Only')

    def test_largest_storable_amount_has_no_digits(self):
        # DecimalField(max_digits=15, decimal_places=2) tops out here.
        words = amount_in_words(Decimal('9999999999999.00'))
        self.assertFalse(any(ch.isdigit() for ch in words), words)
        self.assertTrue(words.startswith('Rupees Ninety Nine Kharab'), words)
        # …and the rounded-up value above the ladder's top unit is still words.
        self.assertEqual(
            amount_in_words(Decimal('9999999999999.99')),
            'Rupees One Hundred Kharab Only')

    def test_no_amount_leaks_raw_digits(self):
        for exponent in range(0, 16):
            for amount in (10 ** exponent, 10 ** exponent + 4567):
                words = amount_in_words(amount)
                self.assertFalse(
                    any(ch.isdigit() for ch in words), f'{amount} -> {words}')


# ─── shared fixture ─────────────────────────────────────────────────────────
class PaymentsBugBase:
    def setUp(self):
        self.cash = AccountHead.objects.get(system_role='cash_default')
        self.admin = User.objects.create_superuser(
            'bugs_admin', 'bugs_admin@example.com', 'pass123456')
        UserProfile.objects.update_or_create(
            user=self.admin, defaults={'role': 'super_admin'})
        self.customer = Customer.objects.create(
            first_name='Bug', last_name='Fixture', phone='03009998877',
            email='bug.fixture@example.com', cnic='11111-1111111-1',
            created_by=self.admin,
        )
        self.project = Project.objects.create(
            name='Bug Fixture Project', location='Lahore', total_plots=1)
        self.plot = Plot.objects.create(
            plot_number='BF-1', project=self.project, size_marla=Decimal('5'),
            price=Decimal('1000000'), status='available',
        )
        self.booking = Booking.objects.create(
            customer=self.customer, plot=self.plot,
            total_amount=Decimal('1000000'), advance_paid=Decimal('0'),
            status='confirmed', created_by=self.admin,
        )

    def make_user(self, username, role):
        user = User.objects.create_user(
            username, f'{username}@example.com', 'pass123456')
        UserProfile.objects.update_or_create(user=user, defaults={'role': role})
        return user

    def make_payment(self, **kwargs):
        defaults = dict(
            booking=self.booking, received_into=self.cash,
            amount=Decimal('100000'), payment_date=date.today(),
            payment_method='cash', payment_type='advance',
            status='pending', created_by=self.admin,
        )
        defaults.update(kwargs)
        return Payment.objects.create(**defaults)


# ─── PAY-EC-12 — cheque fields on the update path ───────────────────────────
class ChequePatchValidationTests(PaymentsBugBase, TestCase):
    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.client.force_authenticate(user=self.admin)

    def patch(self, payment, data):
        return self.client.patch(
            reverse('payment-detail', args=[payment.pk]), data, format='json')

    def test_patch_to_cheque_without_cheque_number_is_rejected(self):
        payment = self.make_payment()
        response = self.patch(payment, {'payment_method': 'cheque'})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('cheque_number', response.data)
        payment.refresh_from_db()
        self.assertEqual(payment.payment_method, 'cash')

    def test_patch_to_cheque_without_bank_name_is_rejected(self):
        payment = self.make_payment()
        response = self.patch(
            payment, {'payment_method': 'cheque', 'cheque_number': 'CHQ-9'})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('bank_name', response.data)
        payment.refresh_from_db()
        self.assertEqual(payment.payment_method, 'cash')

    def test_patch_to_cheque_with_both_fields_succeeds(self):
        payment = self.make_payment()
        response = self.patch(payment, {
            'payment_method': 'cheque', 'cheque_number': 'CHQ-9',
            'bank_name': 'HBL',
        })
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        payment.refresh_from_db()
        self.assertEqual(payment.payment_method, 'cheque')

    def test_blanking_the_cheque_number_of_a_cheque_payment_is_rejected(self):
        payment = self.make_payment(
            payment_method='cheque', cheque_number='CHQ-9', bank_name='HBL')
        response = self.patch(payment, {'cheque_number': ''})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        payment.refresh_from_db()
        self.assertEqual(payment.cheque_number, 'CHQ-9')

    def test_partial_patch_not_touching_payment_method_still_works(self):
        """The merged-state rule must not refuse an unrelated PATCH."""
        payment = self.make_payment(
            payment_method='cheque', cheque_number='CHQ-9', bank_name='HBL')
        response = self.patch(payment, {'notes': 'rechecked with the branch'})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        payment.refresh_from_db()
        self.assertEqual(payment.notes, 'rechecked with the branch')

    def test_patch_away_from_cheque_is_not_blocked(self):
        payment = self.make_payment(
            payment_method='cheque', cheque_number='', bank_name='')
        response = self.patch(payment, {'payment_method': 'cash'})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        payment.refresh_from_db()
        self.assertEqual(payment.payment_method, 'cash')

    def test_non_cheque_patch_is_unaffected(self):
        payment = self.make_payment()
        response = self.patch(payment, {'payment_method': 'bank_transfer'})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        payment.refresh_from_db()
        self.assertEqual(payment.payment_method, 'bank_transfer')


# ─── PAY-SEC-08 — refund action buttons ─────────────────────────────────────
class RefundButtonVisibilityTests(PaymentsBugBase, TestCase):
    def setUp(self):
        super().setUp()
        self.client = Client()
        self.refund = Refund.objects.create(
            booking=self.booking, amount=Decimal('1000'), reason='cancellation',
            status='pending', paid_from=self.cash,
        )

    def approved_refund(self):
        self.refund.status = 'approved'
        self.refund.save(update_fields=['status'])
        return self.refund

    def test_accounts_is_not_offered_approve_or_reject(self):
        self.client.force_login(self.make_user('refund_accounts', 'accounts'))
        response = self.client.get(reverse('refunds'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(
            response, reverse('refund_approve', args=[self.refund.pk]))
        self.assertNotContains(response, '>Approve<')
        self.assertNotContains(response, '>Reject<')

    def test_accounts_is_not_offered_process(self):
        self.approved_refund()
        self.client.force_login(self.make_user('refund_accounts2', 'accounts'))
        response = self.client.get(reverse('refunds'))
        self.assertNotContains(
            response, reverse('refund_process', args=[self.refund.pk]))

    def test_admin_still_sees_approve_and_reject(self):
        self.client.force_login(self.make_user('refund_admin', 'admin'))
        response = self.client.get(reverse('refunds'))
        self.assertContains(
            response, reverse('refund_approve', args=[self.refund.pk]))

    def test_management_still_sees_process(self):
        self.approved_refund()
        self.client.force_login(self.make_user('refund_manager', 'management'))
        response = self.client.get(reverse('refunds'))
        self.assertContains(
            response, reverse('refund_process', args=[self.refund.pk]))

    def test_the_route_refuses_accounts_either_way(self):
        """The buttons were only misleading — confirm the real gate holds."""
        self.client.force_login(self.make_user('refund_accounts3', 'accounts'))
        self.client.post(
            reverse('refund_approve', args=[self.refund.pk]), {'action': 'approve'})
        self.refund.refresh_from_db()
        self.assertEqual(self.refund.status, 'pending')


# ─── maker-checker message accuracy ─────────────────────────────────────────
class SelfVerifyMessageTests(PaymentsBugBase, TestCase):
    def setUp(self):
        super().setUp()
        self.client = Client()

    def test_message_names_the_rule_actually_enforced(self):
        """A `super_admin` by role but not by `is_superuser` is refused, and
        the message must not imply the role alone would have let them through."""
        role_only = self.make_user('role_only_super', 'super_admin')
        self.assertFalse(role_only.is_superuser)
        payment = self.make_payment(created_by=role_only)
        self.client.force_login(role_only)
        response = self.client.post(
            reverse('payment_verify', args=[payment.pk]), follow=True)
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'pending')
        self.assertContains(response, 'cannot verify a payment you created')
        self.assertContains(response, 'Django superuser account')
