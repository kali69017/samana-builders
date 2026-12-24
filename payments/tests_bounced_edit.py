"""Bounced and rejected payments must be correctable.

The guards used to key on ``_posted_receipt_exists()``, which stays true forever
once a payment has been verified — because the ledger is append-only and a
reversal is a *separate* voucher, never an un-posting. That locked a bounced
payment permanently even though its receipt voucher and its reversal cancel out.

They now key on ``_has_live_ledger_exposure()`` instead: posted **and not
reversed**. So:

* never verified      → plain edit, and may return to pending;
* verified → bounced  → plain edit (net ledger effect is nil), status stays;
* verified (live)     → amendment path, super-admin only.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from bookings.models import Booking
from core.models import AuditLog, UserProfile
from customers.models import Customer
from finance.models import AccountHead, Voucher
from payments.forms import PaymentBouncedEditForm
from payments.models import Payment, PaymentAmendment
from properties.models import Plot, Project


class BouncedEditBase:
    def setUp(self):
        self.super_admin = User.objects.create_superuser(
            'be-super', 'super@example.com', 'pass12345')
        UserProfile.objects.create(user=self.super_admin, role='super_admin')
        self.admin = User.objects.create_user('be-admin', 'admin@example.com', 'pass12345')
        UserProfile.objects.create(user=self.admin, role='admin')
        self.cash = AccountHead.objects.get(system_role='cash_default')
        self.bank = AccountHead.objects.get(system_role='bank_default')
        customer = Customer.objects.create(
            first_name='B', last_name='E', phone='03001234567',
            cnic='33333-3333333-3')
        project = Project.objects.create(name='BE', location='Karachi')
        plot = Plot.objects.create(
            plot_number='BE-1', project=project, size_marla=Decimal('5'),
            price=Decimal('100000'))
        self.booking = Booking.objects.create(
            customer=customer, plot=plot, total_amount=Decimal('100000'),
            advance_paid=Decimal('0'), status='confirmed',
            created_by=self.super_admin)

    def make_payment(self, status_value='pending', amount='100'):
        return Payment.objects.create(
            booking=self.booking, received_into=self.cash,
            amount=Decimal(amount), payment_date=date.today(),
            payment_method='cash', payment_type='advance',
            status=status_value, created_by=self.super_admin)

    def bounced_never_verified(self, amount='100'):
        payment = self.make_payment('pending', amount)
        payment.status = 'bounced'
        payment.save()
        return payment

    def bounced_after_verified(self, amount='100'):
        payment = self.make_payment('verified', amount)
        payment.status = 'bounced'
        payment.save()
        return payment

    def _edit_payload(self, **extra):
        payload = {
            'booking': self.booking.pk, 'received_into': self.cash.pk,
            'amount': '100', 'payment_date': date.today().isoformat(),
            'payment_method': 'cash', 'payment_type': 'advance',
        }
        payload.update(extra)
        return payload


class LiveLedgerExposureTest(BouncedEditBase, TestCase):
    def test_pending_payment_has_no_exposure(self):
        payment = self.make_payment('pending')
        self.assertFalse(payment._posted_receipt_exists())
        self.assertFalse(payment._has_live_ledger_exposure())

    def test_verified_payment_has_live_exposure(self):
        payment = self.make_payment('verified')
        self.assertTrue(payment._posted_receipt_exists())
        self.assertTrue(payment._has_live_ledger_exposure())

    def test_bounced_from_pending_has_neither(self):
        payment = self.bounced_never_verified()
        self.assertFalse(payment._posted_receipt_exists())
        self.assertFalse(payment._has_live_ledger_exposure())

    def test_bounced_after_verified_posted_but_not_live(self):
        """The distinction the whole change rests on."""
        payment = self.bounced_after_verified()
        self.assertTrue(payment._posted_receipt_exists())
        self.assertFalse(payment._has_live_ledger_exposure())
        self.assertTrue(Voucher.objects.filter(
            reference_type='PaymentReversal', reference_id=payment.pk,
            status='posted').exists())

    def test_reversed_payment_is_not_live(self):
        payment = self.make_payment('verified')
        payment.status = 'reversed'
        payment.save()
        self.assertFalse(payment._has_live_ledger_exposure())

    def test_rejected_after_verified_is_not_live(self):
        payment = self.make_payment('verified')
        payment.status = 'rejected'
        payment.save()
        self.assertFalse(payment._has_live_ledger_exposure())


class GuardsStillProtectLivePaymentsTest(BouncedEditBase, TestCase):
    """Loosening the guards must not weaken them for a live posting."""

    def test_plain_save_still_blocked_on_a_live_payment(self):
        payment = self.make_payment('verified')
        payment.amount = Decimal('999')
        with self.assertRaises(ValidationError) as ctx:
            payment.save()
        self.assertIn('posted payment cannot be changed', str(ctx.exception))

    def test_queryset_update_still_blocked_on_a_live_payment(self):
        payment = self.make_payment('verified')
        with self.assertRaises(ValidationError):
            Payment.objects.filter(pk=payment.pk).update(amount=Decimal('999'))

    def test_queryset_update_allowed_on_a_reversed_payment(self):
        payment = self.bounced_after_verified()
        Payment.objects.filter(pk=payment.pk).update(amount=Decimal('80'))
        payment.refresh_from_db()
        self.assertEqual(payment.amount, Decimal('80'))

    def test_bulk_update_blocked_when_any_row_is_live(self):
        """A mixed queryset must be refused, not partially applied."""
        live = self.make_payment('verified', '100')
        reversed_out = self.bounced_after_verified('50')
        with self.assertRaises(ValidationError):
            Payment.objects.filter(pk__in=[live.pk, reversed_out.pk]).update(
                amount=Decimal('7'))
        live.refresh_from_db()
        reversed_out.refresh_from_db()
        self.assertEqual(live.amount, Decimal('100'))
        self.assertEqual(reversed_out.amount, Decimal('50'))

    def test_model_save_allowed_on_a_reversed_payment(self):
        payment = self.bounced_after_verified()
        payment.amount = Decimal('75')
        payment.save()
        payment.refresh_from_db()
        self.assertEqual(payment.amount, Decimal('75'))

    def test_editing_a_reversed_payment_writes_no_voucher(self):
        payment = self.bounced_after_verified()
        before = Voucher.objects.count()
        payment.amount = Decimal('75')
        payment.save()
        self.assertEqual(Voucher.objects.count(), before)

    def test_the_ledger_still_ties_after_editing_a_reversed_payment(self):
        from django.db.models import Sum

        from finance.models import VoucherLine
        payment = self.bounced_after_verified()
        payment.amount = Decimal('75')
        payment.save()
        agg = VoucherLine.objects.filter(voucher__status='posted').aggregate(
            debit=Sum('debit'), credit=Sum('credit'))
        self.assertEqual(agg['debit'], agg['credit'])


class BouncedEditFormTest(BouncedEditBase, TestCase):
    def test_bounce_fields_are_editable(self):
        payment = self.bounced_never_verified()
        form = PaymentBouncedEditForm(instance=payment)
        self.assertIn('bounce_reason', form.fields)
        self.assertIn('bounce_fee', form.fields)

    def test_return_to_pending_offered_when_never_verified(self):
        form = PaymentBouncedEditForm(instance=self.bounced_never_verified())
        self.assertIn('return_to_pending', form.fields)

    def test_return_to_pending_hidden_when_previously_verified(self):
        """Re-verifying would not re-post, so the option must not be offered."""
        form = PaymentBouncedEditForm(instance=self.bounced_after_verified())
        self.assertNotIn('return_to_pending', form.fields)

    def test_negative_bounce_fee_is_rejected(self):
        payment = self.bounced_never_verified()
        form = PaymentBouncedEditForm(
            self._edit_payload(bounce_fee='-5'), instance=payment)
        self.assertFalse(form.is_valid())
        self.assertIn('bounce_fee', form.errors)


class BouncedEditViewTest(BouncedEditBase, TestCase):
    def test_admin_can_edit_a_bounced_payment(self):
        payment = self.bounced_never_verified()
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse('payment_edit', args=[payment.pk]),
            self._edit_payload(amount='80', bounce_reason='Insufficient funds',
                               bounce_fee='250'))
        self.assertRedirects(
            response, reverse('payment_detail', args=[payment.pk]))
        payment.refresh_from_db()
        self.assertEqual(payment.amount, Decimal('80'))
        self.assertEqual(payment.bounce_reason, 'Insufficient funds')
        self.assertEqual(payment.bounce_fee, Decimal('250'))

    def test_admin_can_edit_a_previously_verified_bounced_payment(self):
        payment = self.bounced_after_verified()
        self.client.force_login(self.admin)
        self.client.post(reverse('payment_edit', args=[payment.pk]),
                         self._edit_payload(amount='80'))
        payment.refresh_from_db()
        self.assertEqual(payment.amount, Decimal('80'))
        self.assertEqual(payment.status, 'bounced')
        self.assertEqual(PaymentAmendment.objects.count(), 0)

    def test_return_to_pending_works_when_never_verified(self):
        payment = self.bounced_never_verified()
        self.client.force_login(self.admin)
        self.client.post(reverse('payment_edit', args=[payment.pk]),
                         self._edit_payload(return_to_pending='on'))
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'pending')
        self.assertIsNone(payment.verified_by)
        self.assertIsNone(payment.verified_at)

    def test_a_reopened_payment_can_then_be_verified(self):
        payment = self.bounced_never_verified()
        self.client.force_login(self.admin)
        self.client.post(reverse('payment_edit', args=[payment.pk]),
                         self._edit_payload(return_to_pending='on'))
        payment.refresh_from_db()
        payment.status = 'verified'
        payment.save()
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'verified')
        self.assertTrue(payment._has_live_ledger_exposure())

    def test_return_to_pending_refused_for_a_previously_verified_payment(self):
        payment = self.bounced_after_verified()
        self.client.force_login(self.admin)
        self.client.post(reverse('payment_edit', args=[payment.pk]),
                         self._edit_payload(return_to_pending='on'))
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'bounced')

    def test_edit_writes_an_audit_log(self):
        payment = self.bounced_never_verified()
        self.client.force_login(self.admin)
        self.client.post(reverse('payment_edit', args=[payment.pk]),
                         self._edit_payload(amount='80'))
        self.assertTrue(AuditLog.objects.filter(
            model_name='Payment', action='update').exists())

    def test_detail_page_now_offers_an_edit_link_for_a_bounced_payment(self):
        """Regression: bounced matched neither action branch, so the page
        rendered no buttons at all."""
        payment = self.bounced_never_verified()
        self.client.force_login(self.admin)
        response = self.client.get(reverse('payment_detail', args=[payment.pk]))
        self.assertContains(response, reverse('payment_edit', args=[payment.pk]))
        self.assertContains(response, 'Edit Payment')

    def test_lower_roles_cannot_edit_a_bounced_payment(self):
        payment = self.bounced_never_verified()
        for role in ['management', 'accounts', 'sales']:
            with self.subTest(role=role):
                user = User.objects.create_user(f'be-{role}', f'{role}@e.com', 'pass12345')
                UserProfile.objects.create(user=user, role=role)
                self.client.force_login(user)
                response = self.client.post(
                    reverse('payment_edit', args=[payment.pk]),
                    self._edit_payload(amount='999'))
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.url, reverse('dashboard'))
                payment.refresh_from_db()
                self.assertEqual(payment.amount, Decimal('100'))


class BouncedEditApiTest(BouncedEditBase, APITestCase):
    def test_patch_allowed_on_a_reversed_payment(self):
        payment = self.bounced_after_verified()
        self.client.force_authenticate(self.super_admin)
        response = self.client.patch(
            reverse('payment-detail', args=[payment.pk]),
            {'amount': '80'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        payment.refresh_from_db()
        self.assertEqual(payment.amount, Decimal('80'))

    def test_patch_still_refused_on_a_live_payment(self):
        payment = self.make_payment('verified')
        self.client.force_authenticate(self.super_admin)
        response = self.client.patch(
            reverse('payment-detail', args=[payment.pk]),
            {'amount': '80'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        payment.refresh_from_db()
        self.assertEqual(payment.amount, Decimal('100'))


class BounceFeeCoercionTest(BouncedEditBase, TestCase):
    def test_blank_bounce_fee_becomes_zero(self):
        """Regression: the raw POST string was assigned to a DecimalField."""
        payment = self.make_payment('pending')
        self.client.force_login(self.admin)
        self.client.post(reverse('payment_bounce', args=[payment.pk]),
                         {'bounce_reason': 'Cheque returned'})
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'bounced')
        self.assertEqual(payment.bounce_fee, Decimal('0'))

    def test_valid_bounce_fee_is_stored(self):
        payment = self.make_payment('pending')
        self.client.force_login(self.admin)
        self.client.post(reverse('payment_bounce', args=[payment.pk]),
                         {'bounce_reason': 'Cheque returned', 'bounce_fee': '500.50'})
        payment.refresh_from_db()
        self.assertEqual(payment.bounce_fee, Decimal('500.50'))

    def test_garbage_bounce_fee_is_rejected(self):
        payment = self.make_payment('pending')
        self.client.force_login(self.admin)
        self.client.post(reverse('payment_bounce', args=[payment.pk]),
                         {'bounce_reason': 'x', 'bounce_fee': 'abc'})
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'pending')

    def test_negative_bounce_fee_is_rejected(self):
        payment = self.make_payment('pending')
        self.client.force_login(self.admin)
        self.client.post(reverse('payment_bounce', args=[payment.pk]),
                         {'bounce_reason': 'x', 'bounce_fee': '-10'})
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'pending')
