"""A payslip line can say why.

A deduction used to carry a component name and an amount and nothing else.
"Late Deduction, Rs. 5,000" does not tell an employee which days, and the only
places to write it were the slip's notes — one note for the whole slip, not
tied to the deduction — or a new component named after the reason, which would
pollute the shared component list for everyone.

The reason lives on the slip line, so it varies per month and travels with the
deduction it explains, onto the payslip the employee receives.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.models import UserProfile

from .models import (
    Employee, PayrollRun, SalaryComponent, SalarySlip, SalarySlipItem,
)


class DeductionReasonTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('hr3', 'hr3@example.com', 'pass12345')
        UserProfile.objects.update_or_create(user=self.user, defaults={'role': 'hr'})
        self.client.force_login(self.user)

        self.employee = Employee.objects.create(
            first_name='Ahmed', last_name='Raza',
            joining_date=date(2026, 1, 1), status='active')
        self.run = PayrollRun.objects.create(month=12, year=2026)
        self.slip = SalarySlip.objects.create(employee=self.employee, run=self.run)
        self.basic = SalaryComponent.objects.create(
            name='Basic Salary', component_type='earning')
        self.late = SalaryComponent.objects.create(
            name='Late Deduction', component_type='deduction')
        SalarySlipItem.objects.create(
            slip=self.slip, component=self.basic, amount=Decimal('100000'))

    def _add_item(self, component, amount, reason=''):
        return self.client.post(
            reverse('hr_salary_slip_add_item', args=[self.slip.pk]),
            {'component': component.pk, 'amount': str(amount), 'reason': reason},
            follow=True)

    def test_a_reason_is_saved_with_the_line(self):
        self._add_item(self.late, 5000, '3 late arrivals in December')
        item = SalarySlipItem.objects.get(slip=self.slip, component=self.late)
        self.assertEqual(item.reason, '3 late arrivals in December')

    def test_a_line_without_a_reason_still_works(self):
        """It is optional; a deduction that needs no explanation is normal."""
        self._add_item(self.late, 5000)
        self.assertEqual(
            SalarySlipItem.objects.get(slip=self.slip, component=self.late).reason, '')

    def test_the_reason_can_be_changed_on_a_later_edit(self):
        self._add_item(self.late, 5000, 'Three late arrivals')
        self._add_item(self.late, 6000, 'Four late arrivals')
        item = SalarySlipItem.objects.get(slip=self.slip, component=self.late)
        self.assertEqual(item.amount, Decimal('6000'))
        self.assertEqual(item.reason, 'Four late arrivals')

    def test_resubmitting_without_one_does_not_wipe_it(self):
        """Correcting an amount must not silently erase the explanation."""
        self._add_item(self.late, 5000, '3 late arrivals in December')
        self._add_item(self.late, 4500)
        item = SalarySlipItem.objects.get(slip=self.slip, component=self.late)
        self.assertEqual(item.amount, Decimal('4500'))
        self.assertEqual(item.reason, '3 late arrivals in December')

    def test_an_over_long_reason_is_trimmed_rather_than_500ing(self):
        """`Model.objects.create` is unvalidated, and the column is 200 chars.

        On PostgreSQL an over-length value raises DataError; SQLite would
        accept it silently, so this is the kind of difference the suite is
        otherwise blind to.
        """
        self._add_item(self.late, 5000, 'x' * 500)
        item = SalarySlipItem.objects.get(slip=self.slip, component=self.late)
        self.assertEqual(len(item.reason), 200)

    def test_hr_sees_the_reason_on_the_slip(self):
        self._add_item(self.late, 5000, '3 late arrivals in December')
        response = self.client.get(
            reverse('hr_salary_slip_detail', args=[self.slip.pk]))
        self.assertContains(response, '3 late arrivals in December')


class EmployeeSeesTheReasonTest(TestCase):
    """The point of the field: it reaches the person who was docked."""

    def setUp(self):
        self.login = User.objects.create_user('ahmed', 'a@example.com', 'pass12345')
        self.employee = Employee.objects.create(
            first_name='Ahmed', last_name='Raza',
            joining_date=date(2026, 1, 1), status='active', user=self.login)
        run = PayrollRun.objects.create(month=12, year=2026)
        self.slip = SalarySlip.objects.create(
            employee=self.employee, run=run, status='approved')
        late = SalaryComponent.objects.create(
            name='Late Deduction', component_type='deduction')
        SalarySlipItem.objects.create(
            slip=self.slip, component=late, amount=Decimal('5000'),
            reason='3 late arrivals in December')
        self.slip.recalculate()
        self.client.force_login(self.login)

    def test_the_reason_appears_on_their_payslip_page(self):
        response = self.client.get(
            reverse('hr_my_payslip_detail', args=[self.slip.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '3 late arrivals in December')

    def test_the_reason_appears_on_the_payslip_pdf(self):
        from io import BytesIO

        from pypdf import PdfReader

        response = self.client.get(
            reverse('hr_my_payslip_pdf', args=[self.slip.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b'%PDF-'))
        text = '\n'.join(page.extract_text() or ''
                         for page in PdfReader(BytesIO(response.content)).pages)
        self.assertIn('late arrivals', text,
                      'the reason is missing from the document the employee '
                      'actually keeps')
