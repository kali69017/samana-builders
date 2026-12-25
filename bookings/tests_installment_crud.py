"""Manual installment-plan CRUD.

Three things this has to get right:

* ``recalculate()`` rewrites the amount on every non-paid row after each
  payment, so a hand-set schedule needs the ``is_manually_edited`` flag or it is
  silently overwritten;
* ``Payment.installment`` is ``SET_NULL``, so deleting a row or a plan would
  otherwise orphan a verified payment rather than failing;
* ``plan.total_installments`` must track the row count — an existing test pins
  ``count == total_installments``.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from bookings.models import Booking, Installment, InstallmentPlan
from core.models import AuditLog, UserProfile
from customers.models import Customer
from finance.models import AccountHead
from payments.models import Payment
from properties.models import Plot, Project


class InstallmentCrudBase(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            'ic-admin', 'a@example.com', 'pass12345')
        self.client.force_login(self.admin)
        self.cash = AccountHead.objects.get(system_role='cash_default')
        self.customer = Customer.objects.create(
            first_name='I', last_name='C', phone='03001234567',
            cnic='44444-4444444-4')
        project = Project.objects.create(name='IC', location='Lahore')
        self.plot = Plot.objects.create(
            plot_number='IC-1', project=project, size_marla=Decimal('5'),
            price=Decimal('120000'))
        self.booking = Booking.objects.create(
            customer=self.customer, plot=self.plot,
            total_amount=Decimal('120000'), advance_paid=Decimal('0'),
            status='confirmed', created_by=self.admin)

    def make_plan(self, total=4, amount='30000', generate=True):
        plan = InstallmentPlan.objects.create(
            booking=self.booking, total_installments=total,
            installment_amount=Decimal(amount), down_payment_amount=Decimal('0'),
            start_date=date(2026, 1, 1), frequency='monthly')
        if generate:
            plan.auto_generate()
        return plan

    def verify_payment(self, installment, amount):
        payment = Payment.objects.create(
            booking=self.booking, installment=installment,
            received_into=self.cash, amount=Decimal(amount),
            payment_date=date.today(), payment_method='cash',
            payment_type='installment', status='pending',
            created_by=self.admin)
        payment.status = 'verified'
        payment.save()
        return payment

    def _plan_payload(self, **extra):
        payload = {
            'total_installments': '4', 'installment_amount': '30000',
            'down_payment_amount': '0', 'start_date': '2026-01-01',
            'frequency': 'monthly', 'due_day': '1',
            'late_fee_per_day': '0', 'grace_period_days': '0',
        }
        payload.update(extra)
        return payload

    def _installment_payload(self, **extra):
        payload = {'due_date': '2026-06-01', 'amount': '10000', 'late_fee': '0'}
        payload.update(extra)
        return payload


class ManualFlagTest(InstallmentCrudBase):
    def test_a_new_plan_is_not_manual(self):
        self.assertFalse(self.make_plan().is_manually_edited)

    def test_recalculate_respreads_an_automatic_plan(self):
        """Existing behaviour, must not regress."""
        plan = self.make_plan(total=4, amount='30000')
        self.verify_payment(plan.installments.first(), '30000')
        plan.refresh_from_db()
        # Re-read: advance_paid moved, so the in-memory booking is stale.
        self.booking.refresh_from_db()
        unpaid = plan.installments.exclude(status='paid')
        self.assertEqual(self.booking.remaining_balance, Decimal('90000'))
        self.assertEqual(sum(i.amount for i in unpaid),
                         self.booking.remaining_balance)

    def test_recalculate_leaves_a_manual_plan_alone(self):
        plan = self.make_plan(total=4, amount='30000')
        rows = list(plan.installments.order_by('installment_number'))
        # A deliberately uneven, hand-built schedule.
        for inst, amount in zip(rows, ['60000', '30000', '20000', '10000']):
            inst.amount = Decimal(amount)
            inst.save(update_fields=['amount'])
        plan.is_manually_edited = True
        plan.save(update_fields=['is_manually_edited'])

        self.verify_payment(rows[0], '60000')

        plan.refresh_from_db()
        amounts = [i.amount for i in plan.installments.order_by('installment_number')]
        self.assertEqual(
            amounts,
            [Decimal('60000'), Decimal('30000'), Decimal('20000'), Decimal('10000')])

    def test_a_manual_plan_still_refreshes_statuses(self):
        plan = self.make_plan(total=4, amount='30000')
        plan.is_manually_edited = True
        plan.save(update_fields=['is_manually_edited'])
        first = plan.installments.order_by('installment_number').first()

        self.verify_payment(first, '30000')

        first.refresh_from_db()
        self.assertEqual(first.status, 'paid')
        self.assertEqual(first.paid_amount, Decimal('30000'))

    def test_partial_payment_sets_partial_on_a_manual_plan(self):
        plan = self.make_plan(total=4, amount='30000')
        plan.is_manually_edited = True
        plan.save(update_fields=['is_manually_edited'])
        first = plan.installments.order_by('installment_number').first()

        self.verify_payment(first, '10000')

        first.refresh_from_db()
        self.assertEqual(first.status, 'partial')


class PlanCrudViewTest(InstallmentCrudBase):
    def test_create_a_plan_by_hand(self):
        response = self.client.post(
            reverse('installment_plan_create', args=[self.booking.pk]),
            self._plan_payload(generate_now='on'))
        plan = InstallmentPlan.objects.get(booking=self.booking)
        self.assertRedirects(
            response, reverse('installment_plan_detail', args=[plan.pk]))
        self.assertTrue(plan.is_manually_edited)
        self.assertEqual(plan.installments.count(), 4)
        self.assertEqual(plan.total_installments, 4)

    def test_create_without_generating_leaves_an_empty_schedule(self):
        self.client.post(reverse('installment_plan_create', args=[self.booking.pk]),
                         self._plan_payload())
        plan = InstallmentPlan.objects.get(booking=self.booking)
        self.assertEqual(plan.installments.count(), 0)

    def test_create_is_refused_when_a_plan_already_exists(self):
        plan = self.make_plan()
        response = self.client.post(
            reverse('installment_plan_create', args=[self.booking.pk]),
            self._plan_payload())
        self.assertRedirects(
            response, reverse('installment_plan_detail', args=[plan.pk]))
        self.assertEqual(InstallmentPlan.objects.count(), 1)

    def test_zero_installment_amount_is_rejected(self):
        """auto_generate writes it onto rows where the DB demands amount > 0."""
        response = self.client.post(
            reverse('installment_plan_create', args=[self.booking.pk]),
            self._plan_payload(installment_amount='0'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(InstallmentPlan.objects.count(), 0)

    def test_edit_a_plan_marks_it_manual_and_keeps_the_rows(self):
        plan = self.make_plan()
        response = self.client.post(
            reverse('installment_plan_edit', args=[plan.pk]),
            self._plan_payload(installment_amount='25000'))
        self.assertRedirects(
            response, reverse('installment_plan_detail', args=[plan.pk]))
        plan.refresh_from_db()
        self.assertEqual(plan.installment_amount, Decimal('25000'))
        self.assertTrue(plan.is_manually_edited)
        self.assertEqual(plan.installments.count(), 4)

    def test_delete_a_plan_with_no_verified_payments(self):
        plan = self.make_plan()
        response = self.client.post(
            reverse('installment_plan_delete', args=[plan.pk]))
        self.assertRedirects(response, reverse('installment_plans'))
        self.assertFalse(InstallmentPlan.objects.filter(pk=plan.pk).exists())
        self.assertEqual(Installment.objects.count(), 0)

    def test_delete_a_plan_is_refused_when_a_payment_is_verified(self):
        plan = self.make_plan()
        self.verify_payment(plan.installments.first(), '30000')
        response = self.client.post(
            reverse('installment_plan_delete', args=[plan.pk]), follow=True)
        self.assertTrue(InstallmentPlan.objects.filter(pk=plan.pk).exists())
        self.assertContains(response, 'cannot be deleted')

    def test_regenerate_rebuilds_and_clears_the_manual_flag(self):
        plan = self.make_plan()
        first = plan.installments.order_by('installment_number').first()
        first.amount = Decimal('99999')
        first.save(update_fields=['amount'])
        plan.is_manually_edited = True
        plan.save(update_fields=['is_manually_edited'])

        self.client.post(reverse('installment_plan_regenerate', args=[plan.pk]),
                         {'confirm_overwrite': '1'})

        plan.refresh_from_db()
        self.assertFalse(plan.is_manually_edited)
        self.assertEqual(plan.installments.count(), 4)
        self.assertNotIn(
            Decimal('99999'), [i.amount for i in plan.installments.all()])

    def test_regenerate_needs_confirmation_on_a_manual_plan(self):
        plan = self.make_plan()
        plan.is_manually_edited = True
        plan.save(update_fields=['is_manually_edited'])
        first = plan.installments.order_by('installment_number').first()
        first.amount = Decimal('99999')
        first.save(update_fields=['amount'])

        response = self.client.post(
            reverse('installment_plan_regenerate', args=[plan.pk]), follow=True)

        first.refresh_from_db()
        self.assertEqual(first.amount, Decimal('99999'))
        self.assertContains(response, 'Confirm the overwrite')

    def test_regenerate_is_refused_when_a_payment_is_verified(self):
        """auto_generate deletes every row, which would orphan the payment."""
        plan = self.make_plan()
        self.verify_payment(plan.installments.first(), '30000')
        response = self.client.post(
            reverse('installment_plan_regenerate', args=[plan.pk]), follow=True)
        self.assertContains(response, 'cannot be deleted')
        self.assertEqual(plan.installments.count(), 4)


class InstallmentCrudViewTest(InstallmentCrudBase):
    def test_add_an_installment(self):
        plan = self.make_plan(total=4)
        response = self.client.post(
            reverse('installment_add', args=[plan.pk]),
            self._installment_payload(amount='12345'))
        self.assertRedirects(
            response, reverse('installment_plan_detail', args=[plan.pk]))
        plan.refresh_from_db()
        self.assertEqual(plan.installments.count(), 5)
        self.assertEqual(plan.total_installments, 5)
        self.assertTrue(plan.is_manually_edited)

    def test_added_rows_are_numbered_contiguously(self):
        plan = self.make_plan(total=2)
        self.client.post(reverse('installment_add', args=[plan.pk]),
                         self._installment_payload(due_date='2026-05-01'))
        numbers = list(plan.installments.order_by('installment_number')
                       .values_list('installment_number', flat=True))
        self.assertEqual(numbers, [1, 2, 3])

    def test_add_to_an_empty_plan_starts_at_one(self):
        plan = self.make_plan(total=1, generate=False)
        self.client.post(reverse('installment_add', args=[plan.pk]),
                         self._installment_payload())
        self.assertEqual(plan.installments.get().installment_number, 1)

    def test_zero_amount_is_rejected(self):
        plan = self.make_plan()
        response = self.client.post(reverse('installment_add', args=[plan.pk]),
                                    self._installment_payload(amount='0'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(plan.installments.count(), 4)

    def test_edit_an_installment(self):
        plan = self.make_plan()
        inst = plan.installments.order_by('installment_number').first()
        response = self.client.post(
            reverse('installment_edit', args=[inst.pk]),
            self._installment_payload(amount='45000', due_date='2026-02-15'))
        self.assertRedirects(
            response, reverse('installment_plan_detail', args=[plan.pk]))
        inst.refresh_from_db()
        plan.refresh_from_db()
        self.assertEqual(inst.amount, Decimal('45000'))
        self.assertEqual(inst.due_date, date(2026, 2, 15))
        self.assertTrue(plan.is_manually_edited)

    def test_edit_cannot_drop_the_amount_below_what_is_paid(self):
        plan = self.make_plan()
        inst = plan.installments.order_by('installment_number').first()
        self.verify_payment(inst, '30000')
        response = self.client.post(
            reverse('installment_edit', args=[inst.pk]),
            self._installment_payload(amount='5000'))
        self.assertEqual(response.status_code, 200)
        inst.refresh_from_db()
        self.assertEqual(inst.amount, Decimal('30000'))

    def test_edit_can_raise_the_amount_above_what_is_paid(self):
        plan = self.make_plan()
        inst = plan.installments.order_by('installment_number').first()
        self.verify_payment(inst, '30000')
        self.client.post(reverse('installment_edit', args=[inst.pk]),
                         self._installment_payload(amount='50000'))
        inst.refresh_from_db()
        self.assertEqual(inst.amount, Decimal('50000'))
        self.assertEqual(inst.status, 'partial')

    def test_delete_an_unpaid_installment(self):
        plan = self.make_plan(total=4)
        inst = plan.installments.order_by('-installment_number').first()
        response = self.client.post(reverse('installment_delete', args=[inst.pk]))
        self.assertRedirects(
            response, reverse('installment_plan_detail', args=[plan.pk]))
        plan.refresh_from_db()
        self.assertEqual(plan.installments.count(), 3)
        self.assertEqual(plan.total_installments, 3)

    def test_delete_is_refused_when_a_payment_is_verified(self):
        """Payment.installment is SET_NULL, so this would silently orphan it."""
        plan = self.make_plan()
        inst = plan.installments.order_by('installment_number').first()
        payment = self.verify_payment(inst, '30000')
        response = self.client.post(
            reverse('installment_delete', args=[inst.pk]), follow=True)
        self.assertTrue(Installment.objects.filter(pk=inst.pk).exists())
        self.assertContains(response, 'cannot be deleted')
        payment.refresh_from_db()
        self.assertEqual(payment.installment_id, inst.pk)

    def test_delete_renumbers_the_remaining_rows(self):
        plan = self.make_plan(total=4)
        middle = plan.installments.order_by('installment_number')[1]
        self.client.post(reverse('installment_delete', args=[middle.pk]))
        numbers = list(plan.installments.order_by('installment_number')
                       .values_list('installment_number', flat=True))
        self.assertEqual(numbers, [1, 2, 3])

    def test_total_installments_tracks_the_row_count(self):
        """api/tests_audit_money.py pins count == total_installments."""
        plan = self.make_plan(total=4)
        self.client.post(reverse('installment_add', args=[plan.pk]),
                         self._installment_payload())
        plan.refresh_from_db()
        self.assertEqual(plan.installments.count(), plan.total_installments)
        last = plan.installments.order_by('-installment_number').first()
        self.client.post(reverse('installment_delete', args=[last.pk]))
        plan.refresh_from_db()
        self.assertEqual(plan.installments.count(), plan.total_installments)

    def test_editing_a_schedule_writes_no_voucher(self):
        from finance.models import Voucher
        plan = self.make_plan()
        before = Voucher.objects.count()
        inst = plan.installments.first()
        self.client.post(reverse('installment_edit', args=[inst.pk]),
                         self._installment_payload(amount='45000'))
        self.assertEqual(Voucher.objects.count(), before)

    def test_crud_writes_audit_logs(self):
        plan = self.make_plan()
        self.client.post(reverse('installment_add', args=[plan.pk]),
                         self._installment_payload())
        self.assertTrue(AuditLog.objects.filter(
            model_name='Installment', action='create').exists())


class InstallmentCrudPermissionTest(InstallmentCrudBase):
    def setUp(self):
        super().setUp()
        self.plan = self.make_plan()
        self.inst = self.plan.installments.order_by('installment_number').first()

    def test_accounts_can_create_and_edit_but_not_delete(self):
        user = User.objects.create_user('ic-acc', 'acc@e.com', 'pass12345')
        UserProfile.objects.create(user=user, role='accounts')
        self.client.force_login(user)

        edit = self.client.post(reverse('installment_edit', args=[self.inst.pk]),
                                self._installment_payload(amount='45000'))
        self.assertEqual(edit.status_code, 302)
        self.inst.refresh_from_db()
        self.assertEqual(self.inst.amount, Decimal('45000'))

        # Deleting is management-tier, like every other delete in the ERP.
        delete = self.client.post(
            reverse('installment_delete', args=[self.inst.pk]))
        self.assertEqual(delete.url, reverse('dashboard'))
        self.assertTrue(Installment.objects.filter(pk=self.inst.pk).exists())

    def test_management_can_delete(self):
        user = User.objects.create_user('ic-mgmt', 'm@e.com', 'pass12345')
        UserProfile.objects.create(user=user, role='management')
        self.client.force_login(user)
        last = self.plan.installments.order_by('-installment_number').first()
        self.client.post(reverse('installment_delete', args=[last.pk]))
        self.assertFalse(Installment.objects.filter(pk=last.pk).exists())

    def test_sales_is_denied_every_route(self):
        user = User.objects.create_user('ic-sales', 's@e.com', 'pass12345')
        UserProfile.objects.create(user=user, role='sales')
        self.client.force_login(user)
        for name, args in [
            ('installment_plan_create', [self.booking.pk]),
            ('installment_plan_edit', [self.plan.pk]),
            ('installment_plan_delete', [self.plan.pk]),
            ('installment_add', [self.plan.pk]),
            ('installment_edit', [self.inst.pk]),
            ('installment_delete', [self.inst.pk]),
        ]:
            with self.subTest(route=name):
                response = self.client.get(reverse(name, args=args))
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.url, reverse('dashboard'))


class ModelGuardTest(InstallmentCrudBase):
    def test_assert_deletable_raises_for_a_paid_installment(self):
        plan = self.make_plan()
        inst = plan.installments.first()
        self.verify_payment(inst, '30000')
        with self.assertRaises(ValidationError):
            inst.assert_deletable()

    def test_assert_deletable_passes_for_an_unpaid_installment(self):
        plan = self.make_plan()
        plan.installments.first().assert_deletable()

    def test_plan_assert_deletable_raises_when_any_row_is_paid(self):
        plan = self.make_plan()
        self.verify_payment(plan.installments.first(), '30000')
        with self.assertRaises(ValidationError):
            plan.assert_deletable()

    def test_verified_paid_total_is_uncapped(self):
        """paid_amount is capped at amount + late_fee; this must not be."""
        plan = self.make_plan()
        inst = plan.installments.order_by('installment_number').first()
        self.verify_payment(inst, '30000')
        inst.refresh_from_db()
        self.assertEqual(inst.verified_paid_total, Decimal('30000'))

    def test_renumber_closes_gaps(self):
        plan = self.make_plan(total=3)
        plan.installments.order_by('installment_number')[1].delete()
        plan.renumber()
        self.assertEqual(
            list(plan.installments.order_by('installment_number')
                 .values_list('installment_number', flat=True)),
            [1, 2])
        plan.refresh_from_db()
        self.assertEqual(plan.total_installments, 2)
