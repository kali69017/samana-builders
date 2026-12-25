"""Tests for super-admin payment amendment (reverse and repost).

The load-bearing properties under test:

* the trial balance ties after **every** individual voucher, not just at the end;
* a payment can be amended repeatedly despite ``voucher_source_unique``;
* the original ``('Payment', pk)`` voucher is never touched;
* all four immutability guards still block everyone who is not amending;
* no customer payment-confirmation is re-sent.
"""
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db.models import Sum
from django.test import TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from bookings.models import Booking
from core.models import AuditLog, UserProfile
from customers.models import Customer
from finance.accounting import current_payment_posting, post_booking_delivery
from finance.models import AccountHead, Voucher, VoucherLine
from payments.amendments import amend_payment
from payments.forms import PaymentForm
from payments.models import Payment, PaymentAmendment, Receipt
from properties.models import Plot, Project

ZERO = Decimal('0.00')


class AmendmentBase:
    def setUp(self):
        self.user = User.objects.create_superuser(
            'amend-super', 'super@example.com', 'pass123456')
        UserProfile.objects.create(user=self.user, role='super_admin')
        self.cash = AccountHead.objects.get(system_role='cash_default')
        self.bank = AccountHead.objects.get(system_role='bank_default')
        self.revenue = AccountHead.objects.get(system_role='revenue')
        self.advances = AccountHead.objects.get(system_role='customer_advances')
        self.customer = Customer.objects.create(
            first_name='Amend', last_name='Test', phone='03001234567',
            cnic='12345-1234567-1', created_by=self.user)
        self.project = Project.objects.create(
            name='Amend Project', location='Lahore', total_plots=2)
        self.plot = Plot.objects.create(
            plot_number='AM-1', project=self.project, size_marla=Decimal('5'),
            price=Decimal('100000'), status='available')
        self.booking = Booking.objects.create(
            customer=self.customer, plot=self.plot, total_amount=Decimal('100000'),
            advance_paid=ZERO, status='confirmed', created_by=self.user)

    def make_verified_payment(self, amount='100', method='cash'):
        return Payment.objects.create(
            booking=self.booking,
            received_into=self.cash if method == 'cash' else self.bank,
            amount=Decimal(amount), payment_date=date.today(),
            payment_method=method, payment_type='advance',
            status='verified', created_by=self.user)

    def second_booking(self):
        plot = Plot.objects.create(
            plot_number='AM-2', project=self.project, size_marla=Decimal('5'),
            price=Decimal('100000'), status='available')
        return Booking.objects.create(
            customer=self.customer, plot=plot, total_amount=Decimal('100000'),
            advance_paid=ZERO, status='confirmed', created_by=self.user)

    # ── assertions ───────────────────────────────────────────────────────────
    def assert_trial_balance_tied(self):
        agg = VoucherLine.objects.filter(voucher__status='posted').aggregate(
            debit=Sum('debit'), credit=Sum('credit'))
        self.assertEqual(agg['debit'] or ZERO, agg['credit'] or ZERO,
                         'posted debits do not equal posted credits')

    def assert_every_voucher_balanced(self):
        for voucher in Voucher.objects.filter(status='posted'):
            self.assertTrue(voucher.is_balanced,
                            f'{voucher.voucher_number} is not balanced')

    def assert_integrity(self):
        call_command('finance_integrity_check', stdout=StringIO())

    def advances_balance(self):
        agg = VoucherLine.objects.filter(
            voucher__status='posted', account_head=self.advances,
        ).aggregate(debit=Sum('debit'), credit=Sum('credit'))
        return (agg['credit'] or ZERO) - (agg['debit'] or ZERO)

    def revenue_balance(self):
        agg = VoucherLine.objects.filter(
            voucher__status='posted', account_head=self.revenue,
        ).aggregate(debit=Sum('debit'), credit=Sum('credit'))
        return (agg['credit'] or ZERO) - (agg['debit'] or ZERO)


class AmendmentAccountingTests(AmendmentBase, TestCase):
    def test_amend_amount_posts_a_reversal_and_a_repost(self):
        payment = self.make_verified_payment(amount='100')
        amendment = amend_payment(
            payment_pk=payment.pk, changes={'amount': Decimal('150')},
            reason='Bank advice showed 150, not 100.', user=self.user)

        self.assertTrue(amendment.ledger_effect)
        self.assertEqual(amendment.sequence, 1)
        self.assertIsNotNone(amendment.reversal_voucher)
        self.assertIsNotNone(amendment.repost_voucher)
        self.assertEqual(amendment.reversal_voucher.total_debit, Decimal('100'))
        self.assertEqual(amendment.repost_voucher.total_debit, Decimal('150'))
        self.assertEqual(amendment.changed_fields, ['amount'])
        self.assertIsNotNone(amendment.applied_at)

    def test_trial_balance_ties_after_an_amendment(self):
        payment = self.make_verified_payment(amount='100')
        self.assert_trial_balance_tied()
        amend_payment(payment_pk=payment.pk, changes={'amount': Decimal('150')},
                      reason='Corrected per bank advice.', user=self.user)
        self.assert_trial_balance_tied()
        # Tied at every step, not only overall.
        self.assert_every_voucher_balanced()
        self.assert_integrity()

    def test_advances_balance_reflects_the_corrected_amount(self):
        payment = self.make_verified_payment(amount='100')
        self.assertEqual(self.advances_balance(), Decimal('100'))
        amend_payment(payment_pk=payment.pk, changes={'amount': Decimal('150')},
                      reason='Corrected per bank advice.', user=self.user)
        self.assertEqual(self.advances_balance(), Decimal('150'))

    def test_two_amendments_on_the_same_payment(self):
        """The whole reason PaymentAmendment keys the vouchers, not the payment."""
        payment = self.make_verified_payment(amount='100')
        amend_payment(payment_pk=payment.pk, changes={'amount': Decimal('150')},
                      reason='First correction, bank advice.', user=self.user)
        amend_payment(payment_pk=payment.pk, changes={'amount': Decimal('75')},
                      reason='Second correction, partial return.', user=self.user)

        payment.refresh_from_db()
        self.assertEqual(payment.amount, Decimal('75'))
        self.assertEqual(payment.amendments.count(), 2)
        self.assertEqual([a.sequence for a in payment.amendments.all()], [1, 2])
        # 1 original + 2 per amendment
        self.assertEqual(Voucher.objects.filter(status='posted').count(), 5)
        self.assertEqual(self.advances_balance(), Decimal('75'))
        self.assert_trial_balance_tied()
        self.assert_every_voucher_balanced()
        self.assert_integrity()

    def test_second_amendment_reverses_the_live_amount_not_the_original(self):
        payment = self.make_verified_payment(amount='100')
        amend_payment(payment_pk=payment.pk, changes={'amount': Decimal('150')},
                      reason='First correction applied.', user=self.user)
        second = amend_payment(
            payment_pk=payment.pk, changes={'amount': Decimal('75')},
            reason='Second correction applied.', user=self.user)
        self.assertEqual(second.reversal_voucher.total_debit, Decimal('150'))

    def test_original_payment_voucher_is_untouched(self):
        payment = self.make_verified_payment(amount='100')
        original = Voucher.objects.get(reference_type='Payment', reference_id=payment.pk)
        before = (original.voucher_number, original.status, original.is_locked,
                  original.total_debit, original.date)

        amend_payment(payment_pk=payment.pk, changes={'amount': Decimal('150')},
                      reason='Corrected per bank advice.', user=self.user)

        original.refresh_from_db()
        self.assertEqual(
            (original.voucher_number, original.status, original.is_locked,
             original.total_debit, original.date), before)
        # And it was never unlocked or re-posted.
        events = set(original.audit_logs.values_list('event', flat=True))
        self.assertNotIn('unlocked', events)
        self.assertNotIn('reposted', events)

    def test_current_payment_posting_follows_the_latest_repost(self):
        payment = self.make_verified_payment(amount='100')
        amendment = amend_payment(
            payment_pk=payment.pk, changes={'amount': Decimal('150')},
            reason='Corrected per bank advice.', user=self.user)
        self.assertEqual(current_payment_posting(payment), amendment.repost_voucher)

    def test_reverse_after_amend_reverses_the_live_amount(self):
        """Regression: post_payment_reversal used the original voucher."""
        payment = self.make_verified_payment(amount='100')
        amend_payment(payment_pk=payment.pk, changes={'amount': Decimal('150')},
                      reason='Corrected per bank advice.', user=self.user)
        payment.refresh_from_db()
        payment.status = 'reversed'
        payment.save()

        reversal = Voucher.objects.get(
            reference_type='PaymentReversal', reference_id=payment.pk)
        self.assertEqual(reversal.total_debit, Decimal('150'))
        self.assertEqual(self.advances_balance(), ZERO)
        self.assert_trial_balance_tied()
        self.assert_integrity()

    def test_amend_on_a_delivered_booking_adjusts_revenue(self):
        payment = self.make_verified_payment(amount='100')
        self.booking.delivery_date = date.today()
        self.booking.save(update_fields=['delivery_date'])
        post_booking_delivery(self.booking, self.user)
        self.assertEqual(self.revenue_balance(), Decimal('100'))

        amend_payment(payment_pk=payment.pk, changes={'amount': Decimal('150')},
                      reason='Corrected per bank advice.', user=self.user)

        self.assertEqual(self.revenue_balance(), Decimal('150'))
        self.assertEqual(self.advances_balance(), ZERO)
        self.assert_trial_balance_tied()
        self.assert_integrity()

    def test_amend_payment_method_changes_the_cash_bank_leg(self):
        payment = self.make_verified_payment(amount='100', method='cash')
        amendment = amend_payment(
            payment_pk=payment.pk,
            changes={'payment_method': 'bank_transfer', 'received_into': self.bank},
            reason='Money actually arrived by bank transfer.', user=self.user)
        repost_heads = set(
            amendment.repost_voucher.lines.values_list('account_head_id', flat=True))
        self.assertIn(self.bank.pk, repost_heads)
        self.assertNotIn(self.cash.pk, repost_heads)
        self.assert_trial_balance_tied()

    def test_amend_booking_moves_money_between_bookings(self):
        other = self.second_booking()
        payment = self.make_verified_payment(amount='100')
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.advance_paid, Decimal('100'))

        amend_payment(payment_pk=payment.pk, changes={'booking': other},
                      reason='Payment was credited to the wrong booking.',
                      user=self.user)

        self.booking.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual(self.booking.advance_paid, ZERO)
        self.assertEqual(other.advance_paid, Decimal('100'))
        self.assert_trial_balance_tied()
        self.assert_integrity()

    def test_amendment_is_idempotent_on_retry(self):
        from finance.accounting import (
            post_payment_amendment_repost, post_payment_amendment_reversal,
        )
        payment = self.make_verified_payment(amount='100')
        amendment = amend_payment(
            payment_pk=payment.pk, changes={'amount': Decimal('150')},
            reason='Corrected per bank advice.', user=self.user)
        before = Voucher.objects.count()
        self.assertEqual(post_payment_amendment_reversal(amendment),
                         amendment.reversal_voucher)
        self.assertEqual(post_payment_amendment_repost(amendment),
                         amendment.repost_voucher)
        self.assertEqual(Voucher.objects.count(), before)


class AmendmentFieldTierTests(AmendmentBase, TestCase):
    def test_descriptive_change_writes_no_voucher(self):
        payment = self.make_verified_payment(amount='100')
        voucher_count = Voucher.objects.count()
        amendment = amend_payment(
            payment_pk=payment.pk, changes={'notes': 'Cheque number corrected.'},
            reason='Typo in the narration field.', user=self.user)
        self.assertFalse(amendment.ledger_effect)
        self.assertIsNone(amendment.reversal_voucher)
        self.assertIsNone(amendment.repost_voucher)
        self.assertEqual(Voucher.objects.count(), voucher_count)

    def test_descriptive_change_keeps_the_receipt_number(self):
        payment = self.make_verified_payment(amount='100')
        number = payment.current_receipt.receipt_number
        amend_payment(payment_pk=payment.pk, changes={'reference_number': 'TRX-9'},
                      reason='Reference number was mistyped.', user=self.user)
        payment.refresh_from_db()
        self.assertEqual(payment.current_receipt.receipt_number, number)
        self.assertEqual(payment.receipts.count(), 1)

    def test_non_amendable_field_is_rejected(self):
        payment = self.make_verified_payment(amount='100')
        with self.assertRaises(ValidationError) as ctx:
            amend_payment(payment_pk=payment.pk, changes={'status': 'rejected'},
                          reason='Trying to sneak a status change.', user=self.user)
        self.assertIn('cannot be amended', str(ctx.exception))

    def test_no_change_is_rejected(self):
        payment = self.make_verified_payment(amount='100')
        with self.assertRaises(ValidationError) as ctx:
            amend_payment(payment_pk=payment.pk,
                          changes={'amount': payment.amount},
                          reason='Nothing actually changed here.', user=self.user)
        self.assertIn('Nothing was changed', str(ctx.exception))

    def test_short_reason_is_rejected(self):
        payment = self.make_verified_payment(amount='100')
        with self.assertRaises(ValidationError):
            amend_payment(payment_pk=payment.pk, changes={'amount': Decimal('150')},
                          reason='typo', user=self.user)

    def test_unverified_payment_cannot_be_amended(self):
        payment = Payment.objects.create(
            booking=self.booking, received_into=self.cash, amount=Decimal('100'),
            payment_date=date.today(), payment_method='cash',
            payment_type='advance', status='pending', created_by=self.user)
        with self.assertRaises(ValidationError) as ctx:
            amend_payment(payment_pk=payment.pk, changes={'amount': Decimal('150')},
                          reason='Should not be allowed at all.', user=self.user)
        self.assertIn('verified', str(ctx.exception))


class AmendmentReceiptTests(AmendmentBase, TestCase):
    def test_receipt_is_superseded_and_reissued(self):
        payment = self.make_verified_payment(amount='100')
        old = payment.current_receipt
        self.assertIsNotNone(old)

        amendment = amend_payment(
            payment_pk=payment.pk, changes={'amount': Decimal('150')},
            reason='Corrected per bank advice.', user=self.user)

        old.refresh_from_db()
        new = amendment.new_receipt
        self.assertTrue(old.is_superseded)
        self.assertEqual(old.superseded_by, new)
        self.assertIsNotNone(old.superseded_at)
        self.assertEqual(old.superseded_reason, amendment.reason)
        self.assertFalse(new.is_superseded)
        self.assertNotEqual(old.receipt_number, new.receipt_number)
        self.assertEqual(payment.receipts.count(), 2)

    def test_current_receipt_is_the_replacement(self):
        payment = self.make_verified_payment(amount='100')
        amendment = amend_payment(
            payment_pk=payment.pk, changes={'amount': Decimal('150')},
            reason='Corrected per bank advice.', user=self.user)
        payment.refresh_from_db()
        self.assertEqual(payment.current_receipt, amendment.new_receipt)

    def test_ensure_receipt_does_not_resurrect_a_superseded_receipt(self):
        payment = self.make_verified_payment(amount='100')
        old = payment.current_receipt
        amendment = amend_payment(
            payment_pk=payment.pk, changes={'amount': Decimal('150')},
            reason='Corrected per bank advice.', user=self.user)
        payment.refresh_from_db()
        self.assertEqual(payment._ensure_receipt(), amendment.new_receipt)
        self.assertNotEqual(payment._ensure_receipt(), old)

    def test_superseded_number_is_never_reused(self):
        payment = self.make_verified_payment(amount='100')
        first = payment.current_receipt.receipt_number
        amend_payment(payment_pk=payment.pk, changes={'amount': Decimal('150')},
                      reason='First correction here.', user=self.user)
        payment.refresh_from_db()
        second = payment.current_receipt.receipt_number
        amend_payment(payment_pk=payment.pk, changes={'amount': Decimal('175')},
                      reason='Second correction here.', user=self.user)
        payment.refresh_from_db()
        third = payment.current_receipt.receipt_number
        self.assertEqual(len({first, second, third}), 3)


class AmendmentGuardTests(AmendmentBase, TestCase):
    """The four immutability layers must still block everyone else."""

    def test_plain_save_is_still_blocked(self):
        payment = self.make_verified_payment(amount='100')
        payment.amount = Decimal('999')
        with self.assertRaises(ValidationError) as ctx:
            payment.save()
        self.assertIn('posted payment cannot be changed', str(ctx.exception))

    def test_plain_save_is_still_blocked_after_an_amendment_exists(self):
        payment = self.make_verified_payment(amount='100')
        amend_payment(payment_pk=payment.pk, changes={'amount': Decimal('150')},
                      reason='Corrected per bank advice.', user=self.user)
        payment.refresh_from_db()
        payment.amount = Decimal('999')
        with self.assertRaises(ValidationError):
            payment.save()

    def test_queryset_update_is_still_blocked(self):
        payment = self.make_verified_payment(amount='100')
        with self.assertRaises(ValidationError):
            Payment.objects.filter(pk=payment.pk).update(amount=Decimal('999'))

    def test_payment_form_is_still_blocked(self):
        payment = self.make_verified_payment(amount='100')
        form = PaymentForm({
            'booking': self.booking.pk, 'received_into': self.cash.pk,
            'amount': '999', 'payment_date': date.today().isoformat(),
            'payment_method': 'cash', 'payment_type': 'advance',
        }, instance=payment)
        self.assertFalse(form.is_valid())
        self.assertIn('posted payment cannot be changed', str(form.errors))

    def test_a_bogus_token_is_rejected(self):
        payment = self.make_verified_payment(amount='100')
        payment.amount = Decimal('999')
        with self.assertRaises(ValidationError):
            payment.save(amendment=True)

    def test_an_amendment_of_another_payment_is_rejected(self):
        payment = self.make_verified_payment(amount='100')
        other = Payment.objects.create(
            booking=self.booking, received_into=self.cash, amount=Decimal('50'),
            payment_date=date.today(), payment_method='cash',
            payment_type='advance', status='verified', created_by=self.user)
        foreign = amend_payment(
            payment_pk=other.pk, changes={'amount': Decimal('60')},
            reason='An unrelated correction.', user=self.user)
        payment.amount = Decimal('999')
        with self.assertRaises(ValidationError):
            payment.save(amendment=foreign)

    def test_token_before_the_reversal_is_posted_is_rejected(self):
        """Structural invariant: cannot mutate before the old posting is out."""
        payment = self.make_verified_payment(amount='100')
        unapplied = PaymentAmendment.objects.create(
            payment=payment, sequence=99, reason='Not yet reversed at all.',
            ledger_effect=True, amended_by=self.user)
        payment.amount = Decimal('999')
        with self.assertRaises(ValidationError):
            payment.save(amendment=unapplied)

    def test_an_applied_amendment_cannot_be_reused(self):
        payment = self.make_verified_payment(amount='100')
        amendment = amend_payment(
            payment_pk=payment.pk, changes={'amount': Decimal('150')},
            reason='Corrected per bank advice.', user=self.user)
        payment.refresh_from_db()
        payment.amount = Decimal('999')
        with self.assertRaises(ValidationError):
            payment.save(amendment=amendment)

    def test_amendment_rows_cannot_be_deleted(self):
        payment = self.make_verified_payment(amount='100')
        amendment = amend_payment(
            payment_pk=payment.pk, changes={'amount': Decimal('150')},
            reason='Corrected per bank advice.', user=self.user)
        with self.assertRaises(ValidationError):
            amendment.delete()


class AmendmentNotificationTests(AmendmentBase, TestCase):
    def test_amendment_sends_no_payment_confirmation(self):
        payment = self.make_verified_payment(amount='100')
        with patch('notifications.services.NotificationService.'
                   'send_payment_confirmation') as confirm:
            amend_payment(payment_pk=payment.pk, changes={'amount': Decimal('150')},
                          reason='Corrected per bank advice.', user=self.user)
        confirm.assert_not_called()

    def test_amendment_does_not_resend_the_receipt_by_default(self):
        payment = self.make_verified_payment(amount='100')
        with patch('notifications.services.NotificationService.'
                   'send_receipt_notification') as receipt:
            amend_payment(payment_pk=payment.pk, changes={'amount': Decimal('150')},
                          reason='Corrected per bank advice.', user=self.user)
        receipt.assert_not_called()

    def test_amendment_does_not_touch_verification_fields(self):
        payment = self.make_verified_payment(amount='100')
        payment.refresh_from_db()
        before = (payment.status, payment.verified_by_id, payment.verified_at)
        amend_payment(payment_pk=payment.pk, changes={'amount': Decimal('150')},
                      reason='Corrected per bank advice.', user=self.user)
        payment.refresh_from_db()
        self.assertEqual(
            (payment.status, payment.verified_by_id, payment.verified_at), before)


class AmendmentViewTests(AmendmentBase, TestCase):
    def test_super_admin_can_open_the_edit_page(self):
        payment = self.make_verified_payment(amount='100')
        self.client.force_login(self.user)
        response = self.client.get(reverse('payment_edit', args=[payment.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Amend Payment')

    def test_super_admin_can_amend_through_the_form(self):
        payment = self.make_verified_payment(amount='100')
        self.client.force_login(self.user)
        response = self.client.post(reverse('payment_edit', args=[payment.pk]), {
            'booking': self.booking.pk, 'received_into': self.cash.pk,
            'amount': '150', 'payment_date': date.today().isoformat(),
            'payment_method': 'cash', 'payment_type': 'advance',
            'amendment_reason': 'Bank advice showed 150, not 100.',
        })
        self.assertRedirects(response, reverse('payment_detail', args=[payment.pk]))
        payment.refresh_from_db()
        self.assertEqual(payment.amount, Decimal('150'))
        self.assertEqual(payment.amendments.count(), 1)

    def test_form_requires_a_reason(self):
        payment = self.make_verified_payment(amount='100')
        self.client.force_login(self.user)
        response = self.client.post(reverse('payment_edit', args=[payment.pk]), {
            'booking': self.booking.pk, 'received_into': self.cash.pk,
            'amount': '150', 'payment_date': date.today().isoformat(),
            'payment_method': 'cash', 'payment_type': 'advance',
            'amendment_reason': '',
        })
        self.assertEqual(response.status_code, 200)
        payment.refresh_from_db()
        self.assertEqual(payment.amount, Decimal('100'))

    def test_amendment_writes_an_audit_log(self):
        payment = self.make_verified_payment(amount='100')
        self.client.force_login(self.user)
        self.client.post(reverse('payment_edit', args=[payment.pk]), {
            'booking': self.booking.pk, 'received_into': self.cash.pk,
            'amount': '150', 'payment_date': date.today().isoformat(),
            'payment_method': 'cash', 'payment_type': 'advance',
            'amendment_reason': 'Bank advice showed 150, not 100.',
        })
        self.assertTrue(AuditLog.objects.filter(
            model_name='Payment', description__icontains='Amended payment').exists())

    def test_roles_below_admin_cannot_reach_the_edit_route(self):
        """The route is @admin_or_above, so everything below is bounced."""
        payment = self.make_verified_payment(amount='100')
        for role in ['management', 'accounts', 'sales', 'hr', 'staff']:
            with self.subTest(role=role):
                user = User.objects.create_user(f'am-{role}', f'{role}@e.com', 'pass12345')
                UserProfile.objects.create(user=user, role=role)
                self.client.force_login(user)
                response = self.client.get(reverse('payment_edit', args=[payment.pk]))
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.url, reverse('dashboard'))
                self.assertEqual(payment.amendments.count(), 0)

    def test_admin_cannot_amend_a_live_payment(self):
        """`admin` may correct a bounced payment, but amending one that is
        currently posted stays super-admin only — enforced in the view body."""
        payment = self.make_verified_payment(amount='100')
        admin = User.objects.create_user('am-admin', 'admin@e.com', 'pass12345')
        UserProfile.objects.create(user=admin, role='admin')
        self.client.force_login(admin)

        response = self.client.get(reverse('payment_edit', args=[payment.pk]))
        self.assertRedirects(
            response, reverse('payment_detail', args=[payment.pk]))

        posted = self.client.post(reverse('payment_edit', args=[payment.pk]), {
            'booking': self.booking.pk, 'received_into': self.cash.pk,
            'amount': '150', 'payment_date': date.today().isoformat(),
            'payment_method': 'cash', 'payment_type': 'advance',
            'amendment_reason': 'An admin should not be able to do this.',
        })
        self.assertEqual(posted.status_code, 302)
        payment.refresh_from_db()
        self.assertEqual(payment.amount, Decimal('100'))
        self.assertEqual(payment.amendments.count(), 0)

    def test_unposted_payment_is_an_ordinary_edit(self):
        payment = Payment.objects.create(
            booking=self.booking, received_into=self.cash, amount=Decimal('100'),
            payment_date=date.today(), payment_method='cash',
            payment_type='advance', status='pending', created_by=self.user)
        self.client.force_login(self.user)
        response = self.client.post(reverse('payment_edit', args=[payment.pk]), {
            'booking': self.booking.pk, 'received_into': self.cash.pk,
            'amount': '120', 'payment_date': date.today().isoformat(),
            'payment_method': 'cash', 'payment_type': 'advance',
        })
        self.assertRedirects(response, reverse('payment_detail', args=[payment.pk]))
        payment.refresh_from_db()
        self.assertEqual(payment.amount, Decimal('120'))
        self.assertEqual(PaymentAmendment.objects.count(), 0)

    def test_detail_page_offers_amend_only_to_super_admin(self):
        payment = self.make_verified_payment(amount='100')
        self.client.force_login(self.user)
        self.assertContains(
            self.client.get(reverse('payment_detail', args=[payment.pk])),
            'Amend Payment')

        accounts = User.objects.create_user('am-acc2', 'a2@e.com', 'pass12345')
        UserProfile.objects.create(user=accounts, role='accounts')
        self.client.force_login(accounts)
        self.assertNotContains(
            self.client.get(reverse('payment_detail', args=[payment.pk])),
            'Amend Payment')


class AmendmentApiTests(AmendmentBase, APITestCase):
    def test_super_admin_can_amend_via_the_api(self):
        payment = self.make_verified_payment(amount='100')
        self.client.force_authenticate(self.user)
        response = self.client.post(
            reverse('payment-amend', args=[payment.pk]),
            {'amount': '150', 'reason': 'Bank advice showed 150, not 100.'},
            format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        payment.refresh_from_db()
        self.assertEqual(payment.amount, Decimal('150'))

    def test_api_requires_a_reason(self):
        payment = self.make_verified_payment(amount='100')
        self.client.force_authenticate(self.user)
        response = self.client.post(
            reverse('payment-amend', args=[payment.pk]),
            {'amount': '150'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_api_amend_is_denied_to_non_super_admins(self):
        payment = self.make_verified_payment(amount='100')
        for role in ['admin', 'management', 'accounts', 'sales']:
            with self.subTest(role=role):
                user = User.objects.create_user(f'api-{role}', f'{role}@e.com', 'pass12345')
                UserProfile.objects.create(user=user, role=role)
                self.client.force_authenticate(user)
                response = self.client.post(
                    reverse('payment-amend', args=[payment.pk]),
                    {'amount': '150', 'reason': 'Trying it on as a lower role.'},
                    format='json')
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_plain_patch_still_refuses_a_posted_payment(self):
        """The serializer guard is deliberately left in place for superusers."""
        payment = self.make_verified_payment(amount='100')
        self.client.force_authenticate(self.user)
        response = self.client.patch(
            reverse('payment-detail', args=[payment.pk]),
            {'amount': '150'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        payment.refresh_from_db()
        self.assertEqual(payment.amount, Decimal('100'))
