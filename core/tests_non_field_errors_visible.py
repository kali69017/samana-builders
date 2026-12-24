"""Non-field form errors reach the page, on every form template.

Regression cover for finding **F14**. `includes/form_errors_summary.html`
rendered `{% if items %}` and iterated `items`, but all six call sites pass
`with form=form` and nothing in the codebase ever built an `items` variable —
so the include produced **nothing**, and any error not attached to a field was
invisible. Field errors still appeared, because those templates loop
`field.errors` per field, which is exactly why the gap survived review.

The visible symptom: restructuring a fully-paid installment plan returned
HTTP 200, changed nothing, and told the user nothing at all.

These tests assert against the **rendered HTML**, not `form.errors` — the
pre-existing `core/tests_form_errors.py` inspects the form object and
therefore could never have caught this.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from bookings.models import Booking, InstallmentPlan
from core.models import UserProfile
from customers.models import Customer
from finance.accounting import cash_bank_head
from payments.models import Payment
from properties.models import Plot, Project


class NonFieldErrorsVisibleTests(TestCase):
    """The restructure page is the one that provably lost a message."""

    def setUp(self):
        self.user = User.objects.create_superuser(
            'nfe_admin', 'nfe@example.com', 'pass12345')
        self.client.force_login(self.user)
        customer = Customer.objects.create(
            first_name='NFE', last_name='Buyer', phone='03007778888',
            cnic='55555-6666666-7')
        project = Project.objects.create(
            name='NFE Project', location='Lahore', status='booking_open')
        plot = Plot.objects.create(
            plot_number='NFE-1', project=project, size_marla=Decimal('5'),
            price=Decimal('120000'))
        self.booking = Booking.objects.create(
            customer=customer, plot=plot, total_amount=Decimal('120000'),
            advance_paid=Decimal('0'), status='confirmed', created_by=self.user)
        self.plan = InstallmentPlan.objects.create(
            booking=self.booking, total_installments=2,
            installment_amount=Decimal('60000'), down_payment_amount=Decimal('0'),
            start_date=date(2026, 1, 1), frequency='monthly', due_day=1)
        self.plan.auto_generate()

    def pay_off(self):
        """Settle the booking so remaining_balance is zero."""
        self.booking.refresh_from_db()
        payment = Payment.objects.create(
            booking=self.booking, received_into=cash_bank_head('cash'),
            amount=self.booking.remaining_balance, payment_date=date(2026, 2, 1),
            payment_method='cash', payment_type='installment', status='pending',
            created_by=self.user)
        payment.status = 'verified'
        payment.save()
        self.booking.refresh_from_db()

    def restructure(self, **overrides):
        payload = {
            'count': '3', 'frequency': 'monthly', 'start_date': '2027-01-01',
            'due_day': '5', 'reason': 'customer_request',
            'notes': 'A perfectly adequate explanation of the change.',
        }
        payload.update(overrides)
        return self.client.post(
            reverse('installment_plan_restructure', args=[self.plan.pk]), payload)

    def test_a_fully_paid_plan_says_why_it_refused(self):
        self.pay_off()
        self.assertEqual(self.booking.remaining_balance, Decimal('0.00'))
        rows_before = list(
            self.plan.installments.order_by('installment_number')
            .values_list('pk', 'amount'))

        response = self.restructure()

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'fully paid')
        self.assertEqual(
            rows_before,
            list(self.plan.installments.order_by('installment_number')
                 .values_list('pk', 'amount')),
            'the refusal itself always worked — only the message was missing')

    def test_the_summary_block_is_rendered_at_all(self):
        self.pay_off()
        response = self.restructure()
        self.assertContains(response, 'Please correct the errors below')

    def test_field_errors_still_render(self):
        """They always did; make sure the fix did not displace them."""
        response = self.restructure(notes='short')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'at least 10 characters')

    def test_a_valid_restructure_shows_no_error_summary(self):
        response = self.restructure(count='2')
        self.assertEqual(response.status_code, 302)
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.installments.count(), 2)


class ErrorSummaryIncludeContractTests(TestCase):
    """Every caller must pass what the include actually reads."""

    CALLERS = [
        'templates/installment_plan_restructure.html',
        'templates/installment_form.html',
        'templates/installment_plan_form.html',
        'templates/installment_plan_template_form.html',
        'templates/payment_edit.html',
        'templates/plot_import_upload.html',
    ]

    def test_the_include_reads_the_variable_its_callers_pass(self):
        with open('templates/includes/form_errors_summary.html',
                  encoding='utf-8') as fh:
            include = fh.read()
        self.assertIn('form.non_field_errors', include,
                      'the include must render non-field errors, since the '
                      'standalone templates have no other summary')

    def test_every_caller_passes_form(self):
        for path in self.CALLERS:
            with self.subTest(template=path):
                with open(path, encoding='utf-8') as fh:
                    body = fh.read()
                self.assertIn('form_errors_summary.html', body)
                self.assertIn("with form=form", body,
                              f'{path} must pass the form the include reads')
