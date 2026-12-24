"""Tests for editable salary deductions.

Two gaps closed here:

* an employee's deduction amount had no edit view at all — the only way to
  change one was Remove then Add, because ``(employee, component)`` is unique;
* the Salary Components list rendered no action column, so its edit and delete
  views were unreachable.

Plus the lock move: a payslip's items stay correctable while the run is draft or
processed, and lock only once the slip is **paid** (at which point its
``SalaryPayment`` has snapshotted ``slip.net`` and posted an immutable voucher).
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.models import AuditLog, UserProfile

from .forms import EmployeeSalaryForm
from .models import (
    Department, Employee, EmployeeSalary, PayrollRun, SalaryComponent,
    SalaryPayment, SalarySlip, SalarySlipItem,
)


def seed_components():
    basic = SalaryComponent.objects.create(name='Basic Salary', component_type='earning')
    tax = SalaryComponent.objects.create(name='Income Tax', component_type='deduction')
    loan = SalaryComponent.objects.create(name='Loan Repayment', component_type='deduction')
    return basic, tax, loan


class SalaryStructureBase(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser('hradmin', 'a@example.com', 'pass12345')
        self.client.force_login(self.admin)
        self.dept = Department.objects.create(name='Engineering')
        self.basic, self.tax, self.loan = seed_components()
        self.emp = Employee.objects.create(
            first_name='Ali', last_name='Khan', department=self.dept,
            joining_date=date.today())
        self.basic_row = EmployeeSalary.objects.create(
            employee=self.emp, component=self.basic, amount=Decimal('50000'))
        self.tax_row = EmployeeSalary.objects.create(
            employee=self.emp, component=self.tax, amount=Decimal('2000'))


class EmployeeSalaryEditTest(SalaryStructureBase):
    def test_edit_view_changes_a_deduction_amount(self):
        response = self.client.post(
            reverse('hr_employee_salary_edit', args=[self.tax_row.pk]),
            {'component': self.tax.pk, 'amount': '3500'})
        self.assertRedirects(
            response, reverse('hr_employee_detail', args=[self.emp.pk]))
        self.tax_row.refresh_from_db()
        self.assertEqual(self.tax_row.amount, Decimal('3500'))

    def test_edit_view_changes_an_earning_amount(self):
        self.client.post(reverse('hr_employee_salary_edit', args=[self.basic_row.pk]),
                         {'component': self.basic.pk, 'amount': '60000'})
        self.basic_row.refresh_from_db()
        self.assertEqual(self.basic_row.amount, Decimal('60000'))

    def test_edit_page_renders(self):
        response = self.client.get(
            reverse('hr_employee_salary_edit', args=[self.tax_row.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Edit Salary Component')

    def test_component_is_locked_on_edit(self):
        """(employee, component) is unique, so re-pointing the row would collide."""
        form = EmployeeSalaryForm(instance=self.tax_row)
        self.assertTrue(form.fields['component'].disabled)

    def test_component_is_selectable_on_add(self):
        self.assertFalse(EmployeeSalaryForm().fields['component'].disabled)

    def test_editing_cannot_repoint_the_component(self):
        self.client.post(reverse('hr_employee_salary_edit', args=[self.tax_row.pk]),
                         {'component': self.loan.pk, 'amount': '2000'})
        self.tax_row.refresh_from_db()
        self.assertEqual(self.tax_row.component, self.tax)

    def test_negative_amount_is_rejected(self):
        response = self.client.post(
            reverse('hr_employee_salary_edit', args=[self.tax_row.pk]),
            {'component': self.tax.pk, 'amount': '-100'})
        self.assertEqual(response.status_code, 200)
        self.tax_row.refresh_from_db()
        self.assertEqual(self.tax_row.amount, Decimal('2000'))

    def test_edit_writes_an_audit_log(self):
        self.client.post(reverse('hr_employee_salary_edit', args=[self.tax_row.pk]),
                         {'component': self.tax.pk, 'amount': '3500'})
        self.assertTrue(AuditLog.objects.filter(
            model_name='EmployeeSalary', action='update').exists())

    def test_delete_now_writes_an_audit_log(self):
        """Regression: the add view logged but the delete view did not."""
        self.client.post(reverse('hr_employee_salary_delete', args=[self.tax_row.pk]))
        self.assertFalse(EmployeeSalary.objects.filter(pk=self.tax_row.pk).exists())
        self.assertTrue(AuditLog.objects.filter(
            model_name='EmployeeSalary', action='delete').exists())

    def test_detail_page_offers_an_edit_link(self):
        response = self.client.get(reverse('hr_employee_detail', args=[self.emp.pk]))
        self.assertContains(
            response, reverse('hr_employee_salary_edit', args=[self.tax_row.pk]))

    def test_inactive_component_is_not_offered_on_add(self):
        self.loan.is_active = False
        self.loan.save(update_fields=['is_active'])
        self.assertNotIn(self.loan, EmployeeSalaryForm().fields['component'].queryset)

    def test_assigned_component_stays_selectable_if_deactivated(self):
        """An unrelated amount edit must not fail because the component retired."""
        self.tax.is_active = False
        self.tax.save(update_fields=['is_active'])
        form = EmployeeSalaryForm(instance=self.tax_row)
        self.assertIn(self.tax, form.fields['component'].queryset)

    def test_lower_roles_cannot_edit(self):
        for role in ['sales', 'accounts', 'staff']:
            with self.subTest(role=role):
                user = User.objects.create_user(f'u_{role}', f'{role}@e.com', 'pass12345')
                UserProfile.objects.create(user=user, role=role)
                self.client.force_login(user)
                response = self.client.post(
                    reverse('hr_employee_salary_edit', args=[self.tax_row.pk]),
                    {'component': self.tax.pk, 'amount': '9999'})
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.url, reverse('dashboard'))
                self.tax_row.refresh_from_db()
                self.assertEqual(self.tax_row.amount, Decimal('2000'))

    def test_editing_the_structure_does_not_touch_an_existing_slip(self):
        """generate_slips copies items only `if created`, so a structure change
        applies to future slips only — including posted ones."""
        run = PayrollRun.objects.create(month=8, year=2026)
        run.generate_slips()
        slip = run.slips.get(employee=self.emp)
        self.assertEqual(slip.total_deductions, Decimal('2000'))

        self.client.post(reverse('hr_employee_salary_edit', args=[self.tax_row.pk]),
                         {'component': self.tax.pk, 'amount': '9000'})

        slip.refresh_from_db()
        self.assertEqual(slip.total_deductions, Decimal('2000'))
        self.assertEqual(
            slip.items.get(component=self.tax).amount, Decimal('2000'))

    def test_the_change_applies_to_the_next_run(self):
        self.client.post(reverse('hr_employee_salary_edit', args=[self.tax_row.pk]),
                         {'component': self.tax.pk, 'amount': '9000'})
        run = PayrollRun.objects.create(month=9, year=2026)
        run.generate_slips()
        slip = run.slips.get(employee=self.emp)
        self.assertEqual(slip.total_deductions, Decimal('9000'))
        self.assertEqual(slip.net, Decimal('41000'))


class SalaryComponentListActionsTest(SalaryStructureBase):
    def test_list_now_offers_edit(self):
        """Regression: the views existed but the template had no action column."""
        response = self.client.get(reverse('hr_salary_components'))
        self.assertContains(
            response, reverse('hr_salary_component_edit', args=[self.tax.pk]))

    def test_list_shows_usage_counts(self):
        response = self.client.get(reverse('hr_salary_components'))
        self.assertContains(response, 'In use')

    def test_unused_component_offers_delete(self):
        spare = SalaryComponent.objects.create(name='Bonus', component_type='earning')
        response = self.client.get(reverse('hr_salary_components'))
        self.assertContains(
            response, reverse('hr_salary_component_delete', args=[spare.pk]))

    def test_component_in_use_cannot_be_deleted(self):
        """Both inbound FKs are CASCADE, so deleting would destroy history."""
        response = self.client.post(
            reverse('hr_salary_component_delete', args=[self.tax.pk]), follow=True)
        self.assertTrue(SalaryComponent.objects.filter(pk=self.tax.pk).exists())
        self.assertTrue(EmployeeSalary.objects.filter(pk=self.tax_row.pk).exists())
        self.assertContains(response, 'Deactivate it instead')

    def test_component_on_a_payslip_cannot_be_deleted(self):
        run = PayrollRun.objects.create(month=8, year=2026)
        run.generate_slips()
        EmployeeSalary.objects.filter(component=self.tax).delete()
        response = self.client.post(
            reverse('hr_salary_component_delete', args=[self.tax.pk]), follow=True)
        self.assertTrue(SalaryComponent.objects.filter(pk=self.tax.pk).exists())
        self.assertContains(response, 'Deactivate it instead')

    def test_unused_component_can_still_be_deleted(self):
        spare = SalaryComponent.objects.create(name='Bonus', component_type='earning')
        self.client.post(reverse('hr_salary_component_delete', args=[spare.pk]))
        self.assertFalse(SalaryComponent.objects.filter(pk=spare.pk).exists())


class SlipItemLockTest(SalaryStructureBase):
    def _run_with_slip(self):
        run = PayrollRun.objects.create(month=8, year=2026)
        run.generate_slips()
        return run, run.slips.get(employee=self.emp)

    def _post_item(self, slip, amount):
        return self.client.post(
            reverse('hr_salary_slip_add_item', args=[slip.pk]),
            {'component': self.loan.pk, 'amount': amount})

    def test_draft_slip_items_are_editable(self):
        _run, slip = self._run_with_slip()
        self._post_item(slip, '1500')
        slip.refresh_from_db()
        self.assertEqual(slip.items.get(component=self.loan).amount, Decimal('1500'))

    def test_approved_slip_items_are_still_editable(self):
        """The user's rule: processed stays correctable, only paid locks."""
        _run, slip = self._run_with_slip()
        slip.status = 'approved'
        slip.save(update_fields=['status'])
        self._post_item(slip, '1500')
        slip.refresh_from_db()
        self.assertEqual(slip.items.get(component=self.loan).amount, Decimal('1500'))
        self.assertEqual(slip.total_deductions, Decimal('3500'))

    def test_paid_slip_items_are_locked(self):
        _run, slip = self._run_with_slip()
        slip.recalculate()
        slip.status = 'paid'
        slip.save(update_fields=['status'])
        response = self._post_item(slip, '1500')
        self.assertRedirects(
            response, reverse('hr_salary_slip_detail', args=[slip.pk]))
        self.assertFalse(slip.items.filter(component=self.loan).exists())

    def test_paid_slip_items_cannot_be_removed(self):
        _run, slip = self._run_with_slip()
        slip.status = 'paid'
        slip.save(update_fields=['status'])
        item = slip.items.get(component=self.tax)
        self.client.post(reverse('hr_salary_slip_remove_item', args=[item.pk]))
        self.assertTrue(SalarySlipItem.objects.filter(pk=item.pk).exists())

    def test_approved_slip_items_can_be_removed(self):
        _run, slip = self._run_with_slip()
        slip.status = 'approved'
        slip.save(update_fields=['status'])
        item = slip.items.get(component=self.tax)
        self.client.post(reverse('hr_salary_slip_remove_item', args=[item.pk]))
        self.assertFalse(SalarySlipItem.objects.filter(pk=item.pk).exists())

    def test_a_paid_slip_keeps_agreeing_with_its_posted_voucher(self):
        """The reason paid locks: the voucher snapshotted slip.net."""
        _run, slip = self._run_with_slip()
        slip.recalculate()
        net_at_payment = slip.net
        payment = SalaryPayment.objects.create(
            slip=slip, amount=net_at_payment, payment_date=date.today())
        payment.post_to_ledger()
        slip.status = 'paid'
        slip.save(update_fields=['status'])

        self._post_item(slip, '5000')

        slip.refresh_from_db()
        self.assertEqual(slip.net, net_at_payment)
        self.assertEqual(payment.amount, net_at_payment)
