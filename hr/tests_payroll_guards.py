"""A payroll run must not approve, skip or close over an unpayable slip unseen.

Found on a real payslip: no salary structure, approved at net 0, skipped by
Pay, run marked Paid, then a 5,000 deduction took net pay to -5,000.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from core.models import UserProfile

from .models import (
    Employee, EmployeeSalary, PayrollRun, SalaryComponent, SalaryPayment,
    SalarySlipItem,
)


class PayrollGuardTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('payg', 'p@example.com', 'pass12345')
        UserProfile.objects.update_or_create(user=self.user, defaults={'role': 'admin'})
        self.client.force_login(self.user)
        self.basic = SalaryComponent.objects.create(name='Basic', component_type='earning')
        self.late = SalaryComponent.objects.create(name='Late', component_type='deduction')
        self.funded = self._employee('Fida')
        EmployeeSalary.objects.create(employee=self.funded, component=self.basic,
                                      amount=Decimal('50000'))
        self.unfunded = self._employee('Umar')
        self.run = PayrollRun.objects.create(month=8, year=2026)
        self.run.generate_slips()

    def _employee(self, name):
        return Employee.objects.create(first_name=name, last_name='Khan',
                                       joining_date=date(2026, 1, 1), status='active')

    def _slip(self, employee):
        return self.run.slips.get(employee=employee)

    def _post(self, name, pk, **data):
        response = self.client.post(reverse(name, args=[pk]), data, follow=True)
        self.run.refresh_from_db()
        return response

    def _add(self, employee, component, amount):
        return self._post('hr_salary_slip_add_item', self._slip(employee).pk,
                          component=component.pk, amount=amount)

    def test_process_names_the_employee_with_no_pay(self):
        response = self._post('hr_payroll_run_process', self.run.pk)
        self.assertContains(response, 'No pay is due to: Umar Khan')
        self.assertEqual(self.run.status, 'draft')
        self.assertEqual(self._slip(self.funded).status, 'draft')

    def test_leaving_someone_unpaid_is_possible_when_chosen(self):
        self._post('hr_payroll_run_process', self.run.pk, leave_unpaid='on')
        self._post('hr_payroll_run_pay', self.run.pk)
        self.assertEqual(self.run.status, 'paid')
        self.assertEqual(self._slip(self.funded).status, 'paid')
        self.assertEqual(self._slip(self.unfunded).status, 'draft')

    def test_negative_pay_cannot_be_waved_through(self):
        SalarySlipItem.objects.create(slip=self._slip(self.unfunded),
                                      component=self.late, amount=Decimal('5000'))
        response = self._post('hr_payroll_run_process', self.run.pk, leave_unpaid='on')
        self.assertContains(response, 'Deductions are larger than earnings for: Umar Khan')
        self.assertEqual(self.run.status, 'draft')

    def test_a_paid_run_cannot_be_processed_again(self):
        self._post('hr_payroll_run_process', self.run.pk, leave_unpaid='on')
        self._post('hr_payroll_run_pay', self.run.pk)
        self._post('hr_payroll_run_process', self.run.pk, leave_unpaid='on')
        self.assertEqual(self.run.status, 'paid')
        self.assertEqual(self._slip(self.funded).status, 'paid')

    def test_someone_left_out_can_be_paid_before_the_run_closes(self):
        self._post('hr_payroll_run_process', self.run.pk, leave_unpaid='on')
        self._add(self.unfunded, self.basic, 30000)
        page = self.client.get(reverse('hr_payroll_run_detail', args=[self.run.pk]))
        self.assertContains(page, 'Process &amp; Approve')
        self._post('hr_payroll_run_process', self.run.pk)
        self._post('hr_payroll_run_pay', self.run.pk)
        self.assertEqual(SalaryPayment.objects.count(), 2)

    def test_a_slip_stranded_in_a_paid_run_can_be_recovered(self):
        """The state the live record was found in."""
        self._post('hr_payroll_run_process', self.run.pk, leave_unpaid='on')
        self._post('hr_payroll_run_pay', self.run.pk)
        self.run.slips.filter(employee=self.unfunded).update(status='approved')
        self._add(self.unfunded, self.basic, 30000)
        page = self.client.get(reverse('hr_payroll_run_detail', args=[self.run.pk]))
        self.assertContains(page, 'Mark Paid')
        self._post('hr_payroll_run_pay', self.run.pk)
        self.assertEqual(self._slip(self.unfunded).status, 'paid')
        self.assertEqual(SalaryPayment.objects.count(), 2)  # nobody paid twice

    def test_an_unpayable_approved_slip_keeps_the_run_open(self):
        self._post('hr_payroll_run_process', self.run.pk, leave_unpaid='on')
        self.run.slips.filter(employee=self.unfunded).update(status='approved')
        response = self._post('hr_payroll_run_pay', self.run.pk)
        self.assertContains(response, 'Not paid, because no pay is due: Umar Khan')
        self.assertEqual(self.run.status, 'processed')

    def test_a_deduction_larger_than_earnings_is_refused(self):
        response = self._add(self.funded, self.late, 50001)
        self.assertContains(response, 'cannot be larger than')
        slip = self._slip(self.funded)
        self.assertEqual(slip.net, Decimal('50000'))
        self.assertFalse(slip.items.filter(component=self.late).exists())

    def test_removing_the_earning_under_a_deduction_is_refused(self):
        self._add(self.funded, self.late, 5000)
        slip = self._slip(self.funded)
        self._post('hr_salary_slip_remove_item', slip.items.get(component=self.basic).pk)
        slip.refresh_from_db()
        self.assertEqual(slip.net, Decimal('45000'))

    def test_an_already_negative_slip_can_be_repaired(self):
        slip = self._slip(self.unfunded)
        SalarySlipItem.objects.create(slip=slip, component=self.late, amount=Decimal('5000'))
        slip.recalculate()
        self._add(self.unfunded, self.basic, 2000)
        slip.refresh_from_db()
        self.assertEqual(slip.net, Decimal('-3000'))

    def test_a_future_month_is_flagged(self):
        year = timezone.localdate().year
        url = reverse('hr_payroll_run_create')
        future = self.client.post(url, {'month': 1, 'year': year + 1}, follow=True)
        self.assertContains(future, 'is a future month')
        past = self.client.post(url, {'month': 1, 'year': year - 2}, follow=True)
        self.assertNotContains(past, 'is a future month')

    def test_the_api_applies_the_same_rules(self):
        api = APIClient()
        api.force_authenticate(self.user)
        process = reverse('payrollrun-process', args=[self.run.pk])
        pay = reverse('payrollrun-pay', args=[self.run.pk])
        self.assertEqual(api.post(pay).status_code, 409)
        refused = api.post(process)
        self.assertEqual(refused.status_code, 400)
        self.assertIn('Umar Khan', refused.data['detail'])
        self.assertEqual(api.post(process, {'leave_unpaid': True}, format='json').status_code, 200)
        self.assertEqual(api.post(pay).data, {'paid': 1, 'unpaid': []})
        self.assertEqual(api.post(process).status_code, 409)

    def _page(self):
        return self.client.get(reverse('hr_payroll_run_detail', args=[self.run.pk]))

    def test_mark_paid_will_not_pass_over_someone_owed_pay(self):
        self._post('hr_payroll_run_process', self.run.pk, leave_unpaid='on')
        self._add(self.unfunded, self.basic, 30000)
        self.assertNotContains(self._page(), 'Mark Paid')
        response = self._post('hr_payroll_run_pay', self.run.pk)
        self.assertContains(response, 'Pay is due but not approved for: Umar Khan')
        self.assertEqual(self.run.status, 'processed')
        self.assertFalse(SalaryPayment.objects.exists())

    def test_someone_left_out_can_be_paid_after_the_run_closed(self):
        self._post('hr_payroll_run_process', self.run.pk, leave_unpaid='on')
        self._post('hr_payroll_run_pay', self.run.pk)
        self._add(self.unfunded, self.basic, 30000)
        self.assertContains(self._page(), 'Process &amp; Approve')
        self._post('hr_payroll_run_process', self.run.pk)
        self.assertContains(self._page(), 'Mark Paid')
        self._post('hr_payroll_run_pay', self.run.pk)
        self.assertEqual(self.run.status, 'paid')
        self.assertEqual(self._slip(self.unfunded).status, 'paid')
        self.assertEqual(SalaryPayment.objects.count(), 2)

    def test_a_paid_run_is_not_reopened_by_an_approved_zero_slip(self):
        self._post('hr_payroll_run_process', self.run.pk, leave_unpaid='on')
        self._post('hr_payroll_run_pay', self.run.pk)
        self.run.slips.filter(employee=self.unfunded).update(status='approved')
        self.assertNotContains(self._page(), 'Mark Paid')
        self._post('hr_payroll_run_pay', self.run.pk)
        self.assertEqual(self.run.status, 'paid')

    def test_an_approved_zero_slip_can_be_left_out_of_an_open_run(self):
        self._post('hr_payroll_run_process', self.run.pk, leave_unpaid='on')
        self.run.slips.filter(employee=self.unfunded).update(status='approved')
        self.assertContains(self._page(), 'name="leave_unpaid"')
        self._post('hr_payroll_run_process', self.run.pk, leave_unpaid='on')
        self._post('hr_payroll_run_pay', self.run.pk)
        self.assertEqual(self.run.status, 'paid')
