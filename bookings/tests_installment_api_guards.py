"""The installment API enforces the same guards as the web UI.

``InstallmentViewSet``, ``InstallmentPlanViewSet`` and
``InstallmentPlanTemplateViewSet`` were plain ``ModelViewSet``s: no ``destroy``
override, no ``assert_deletable()`` call, and no serializer ``validate``. So
every guard added for the web pages was bypassable with a single request —
``PATCH {"amount": 1}`` stranded verified money (``paid_amount`` is capped at
``amount + late_fee``), and ``DELETE`` orphaned payments outright because
``Payment.installment`` is ``SET_NULL``.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from bookings.models import (
    Booking, Installment, InstallmentPlan, InstallmentPlanTemplate,
)
from core.models import UserProfile
from customers.models import Customer
from finance.models import AccountHead
from payments.models import Payment
from properties.models import Plot, Project


class InstallmentApiGuardTest(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            'ia-admin', 'a@example.com', 'pass12345')
        self.client.force_authenticate(self.admin)
        self.cash = AccountHead.objects.get(system_role='cash_default')
        self.customer = Customer.objects.create(
            first_name='I', last_name='A', phone='03001234567',
            cnic='66666-6666666-6')
        self.project = Project.objects.create(
            name='IA', location='Lahore', status='booking_open')
        self.plot = Plot.objects.create(
            plot_number='IA-1', project=self.project, size_marla=Decimal('5'),
            price=Decimal('120000'))
        self.booking = Booking.objects.create(
            customer=self.customer, plot=self.plot,
            total_amount=Decimal('120000'), advance_paid=Decimal('0'),
            status='confirmed', created_by=self.admin)
        self.plan = InstallmentPlan.objects.create(
            booking=self.booking, total_installments=4,
            installment_amount=Decimal('30000'),
            down_payment_amount=Decimal('0'), start_date=date(2026, 1, 1),
            frequency='monthly', due_day=1)
        self.plan.auto_generate()
        self.first = self.plan.installments.order_by('installment_number').first()

    def verify_payment(self, installment, amount):
        payment = Payment.objects.create(
            booking=self.booking, installment=installment,
            received_into=self.cash, amount=Decimal(amount),
            payment_date=date(2026, 2, 1), payment_method='cash',
            payment_type='installment', status='pending',
            created_by=self.admin)
        payment.status = 'verified'
        payment.save()
        return payment

    # ── serializer validation ────────────────────────────────────────────────

    def test_lowering_the_amount_below_what_is_paid_is_rejected(self):
        self.verify_payment(self.first, '30000')
        response = self.client.patch(
            f'/api/installments/{self.first.pk}/', {'amount': '1.00'})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('amount', response.data)
        self.first.refresh_from_db()
        self.assertEqual(self.first.amount, Decimal('30000.00'))

    def test_the_error_names_the_verified_figure(self):
        self.verify_payment(self.first, '30000')
        response = self.client.patch(
            f'/api/installments/{self.first.pk}/', {'amount': '1.00'})
        self.assertIn('30000', str(response.data['amount']))

    def test_lowering_to_exactly_what_is_paid_is_allowed(self):
        """The restructure path depends on this being permitted."""
        self.verify_payment(self.first, '12000')
        response = self.client.patch(
            f'/api/installments/{self.first.pk}/', {'amount': '12000.00'})
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_raising_the_amount_is_still_allowed(self):
        self.verify_payment(self.first, '30000')
        response = self.client.patch(
            f'/api/installments/{self.first.pk}/', {'amount': '40000.00'})
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_an_unpaid_row_can_still_be_lowered(self):
        row = self.plan.installments.order_by('-installment_number').first()
        response = self.client.patch(
            f'/api/installments/{row.pk}/', {'amount': '5000.00'})
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_a_pending_payment_does_not_block_a_change(self):
        """Only verified money is real; a pending payment can still be rejected."""
        Payment.objects.create(
            booking=self.booking, installment=self.first,
            received_into=self.cash, amount=Decimal('30000'),
            payment_date=date(2026, 2, 1), payment_method='cash',
            payment_type='installment', status='pending',
            created_by=self.admin)
        response = self.client.patch(
            f'/api/installments/{self.first.pk}/', {'amount': '1000.00'})
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_creating_an_installment_now_works_at_all(self):
        """`plan` was absent from the serializer, so this 500'd on NOT NULL."""
        response = self.client.post('/api/installments/', {
            'plan': self.plan.pk, 'due_date': '2026-09-01', 'amount': '1000.00',
        })
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(self.plan.installments.count(), 5)

    def test_a_created_installment_is_numbered_by_the_plan(self):
        response = self.client.post('/api/installments/', {
            'plan': self.plan.pk, 'due_date': '2026-09-01', 'amount': '1000.00',
        })
        created = Installment.objects.get(pk=response.data['id'])
        self.assertEqual(created.installment_number, 5)
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.total_installments, 5)
        self.assertTrue(self.plan.is_manually_edited)

    def test_creating_without_a_plan_is_a_400_not_a_500(self):
        response = self.client.post('/api/installments/', {
            'due_date': '2026-09-01', 'amount': '1000.00',
        })
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('plan', response.data)

    def test_patching_an_amount_re_derives_the_paid_status(self):
        self.verify_payment(self.first, '30000')
        self.client.patch(f'/api/installments/{self.first.pk}/',
                          {'amount': '45000.00'})
        self.first.refresh_from_db()
        self.assertEqual(self.first.paid_amount, Decimal('30000.00'))
        self.assertEqual(self.first.status, 'partial')

    # ── delete guards ────────────────────────────────────────────────────────

    def test_deleting_an_installment_with_verified_money_is_refused(self):
        self.verify_payment(self.first, '30000')
        response = self.client.delete(f'/api/installments/{self.first.pk}/')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(Installment.objects.filter(pk=self.first.pk).exists())

    def test_the_payment_is_not_orphaned(self):
        payment = self.verify_payment(self.first, '30000')
        self.client.delete(f'/api/installments/{self.first.pk}/')
        payment.refresh_from_db()
        self.assertEqual(payment.installment_id, self.first.pk)

    def test_deleting_an_unpaid_installment_still_works(self):
        row = self.plan.installments.order_by('-installment_number').first()
        response = self.client.delete(f'/api/installments/{row.pk}/')
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Installment.objects.filter(pk=row.pk).exists())

    def test_deleting_through_the_api_renumbers_the_plan(self):
        row = self.plan.installments.order_by('installment_number').first()
        self.client.delete(f'/api/installments/{row.pk}/')
        numbers = list(self.plan.installments.order_by('installment_number')
                       .values_list('installment_number', flat=True))
        self.assertEqual(numbers, [1, 2, 3])

    def test_deleting_through_the_api_marks_the_plan_manually_edited(self):
        row = self.plan.installments.order_by('-installment_number').first()
        self.client.delete(f'/api/installments/{row.pk}/')
        self.plan.refresh_from_db()
        self.assertTrue(self.plan.is_manually_edited)
        self.assertEqual(self.plan.total_installments, 3)

    def test_deleting_a_plan_with_verified_money_is_refused(self):
        self.verify_payment(self.first, '30000')
        response = self.client.delete(f'/api/installment-plans/{self.plan.pk}/')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(InstallmentPlan.objects.filter(pk=self.plan.pk).exists())

    def test_deleting_an_unpaid_plan_still_works(self):
        response = self.client.delete(f'/api/installment-plans/{self.plan.pk}/')
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

    def test_deleting_a_template_in_use_is_refused(self):
        template = InstallmentPlanTemplate.objects.create(
            name='In Use', project=self.project, total_installments=6,
            frequency='monthly')
        self.plan.template = template
        self.plan.save(update_fields=['template'])

        response = self.client.delete(
            f'/api/installment-plan-templates/{template.pk}/')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(
            InstallmentPlanTemplate.objects.filter(pk=template.pk).exists())

    def test_deleting_an_unused_template_still_works(self):
        template = InstallmentPlanTemplate.objects.create(
            name='Unused', project=self.project, total_installments=6,
            frequency='monthly')
        response = self.client.delete(
            f'/api/installment-plan-templates/{template.pk}/')
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

    # ── plan serializer ──────────────────────────────────────────────────────

    def test_the_plan_exposes_its_template(self):
        template = InstallmentPlanTemplate.objects.create(
            name='Standard', project=self.project, total_installments=6,
            frequency='monthly')
        self.plan.template = template
        self.plan.save(update_fields=['template'])

        response = self.client.get(f'/api/installment-plans/{self.plan.pk}/')
        self.assertEqual(response.data['template'], template.pk)
        self.assertEqual(response.data['template_name'], 'Standard')

    def test_the_template_cannot_be_repointed_through_the_api(self):
        """Its balloon fields are read live, so repointing rewrites the future."""
        other = InstallmentPlanTemplate.objects.create(
            name='Other', project=self.project, total_installments=6,
            frequency='monthly')
        response = self.client.patch(
            f'/api/installment-plans/{self.plan.pk}/', {'template': other.pk})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.plan.refresh_from_db()
        self.assertIsNone(self.plan.template_id)

    def test_the_manual_flag_is_reported_but_read_only(self):
        response = self.client.get(f'/api/installment-plans/{self.plan.pk}/')
        self.assertFalse(response.data['is_manually_edited'])

        self.client.patch(f'/api/installment-plans/{self.plan.pk}/',
                          {'is_manually_edited': True})
        self.plan.refresh_from_db()
        self.assertFalse(self.plan.is_manually_edited)


class InstallmentApiRoleTest(APITestCase):
    """Deletes stay at the management tier, as ``IsStaffOrAbove`` intends."""

    def setUp(self):
        self.sales = User.objects.create_user('ia-sales', 's@e.com', 'pass12345')
        UserProfile.objects.create(user=self.sales, role='sales')
        admin = User.objects.create_superuser('ia-root', 'r@e.com', 'pass12345')
        customer = Customer.objects.create(
            first_name='I', last_name='R', phone='03009999999',
            cnic='88888-8888888-8')
        project = Project.objects.create(
            name='IR', location='Lahore', status='booking_open')
        plot = Plot.objects.create(
            plot_number='IR-1', project=project, size_marla=Decimal('5'),
            price=Decimal('120000'))
        booking = Booking.objects.create(
            customer=customer, plot=plot, total_amount=Decimal('120000'),
            advance_paid=Decimal('0'), status='confirmed', created_by=admin)
        self.plan = InstallmentPlan.objects.create(
            booking=booking, total_installments=2,
            installment_amount=Decimal('60000'),
            down_payment_amount=Decimal('0'), start_date=date(2026, 1, 1),
            frequency='monthly')
        self.plan.auto_generate()

    def test_sales_cannot_delete_an_installment(self):
        self.client.force_authenticate(self.sales)
        row = self.plan.installments.first()
        response = self.client.delete(f'/api/installments/{row.pk}/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(Installment.objects.filter(pk=row.pk).exists())
