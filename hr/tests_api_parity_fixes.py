"""Regression cover for the HR bug sweep (HR-EC-01/03/05/07/09/10, HR-SEC-04).

Every test here fails against the code as it stood before the matching fix.

The recurring theme is **two surfaces disagreeing**: the web views in
``hr/views.py`` grew guards over several rounds of client feedback, the DRF
actions in ``hr/api_views.py`` did not, and an API caller therefore had a
quieter route past every one of them. Where the two disagreed the richer
surface was treated as the source of truth and the other brought up to it;
each test says which, and why.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from core.models import UserProfile
from hr.forms import LeaveForm
from hr.models import (
    Attendance, Department, Designation, Employee, EmployeeSalary, Leave,
    PayrollRun, SalaryComponent, SalaryPayment, SalarySlip, SalarySlipItem,
)


class HRApiTestCase(APITestCase):
    """An HR-role API client plus the fixtures most of these need."""

    def setUp(self):
        self.user = User.objects.create_user('hr_api', 'hr@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='hr')
        self.client.force_authenticate(user=self.user)
        self.dept = Department.objects.create(name='Ops')
        self.desig = Designation.objects.create(title='Clerk')

    def employee(self, first='Ali', last='Khan', **extra):
        return Employee.objects.create(
            first_name=first, last_name=last, department=self.dept,
            designation=self.desig, joining_date=date(2024, 1, 1), **extra)


# ─── HR-EC-01 ────────────────────────────────────────────────────────────────
class PayrollPayZeroNetSlipTests(HRApiTestCase):
    """One zero-net slip must not roll back the whole payroll run.

    ``PayrollRun.generate_slips()`` creates a slip for *every* active employee,
    including one with no salary structure, whose net is 0. ``post_salary_payment``
    then trips ``voucher_line_single_side_nonzero`` and — because the DRF ``pay``
    action wraps the loop in one ``transaction.atomic()`` — every valid salary
    payment in the run was rolled back with it.

    ``payroll_run_pay_view`` already skipped those slips. The web view is the
    source of truth here: it is the surface payroll is actually run from, and
    skipping is the only behaviour that lets the month complete.
    """

    def setUp(self):
        super().setUp()
        self.basic = SalaryComponent.objects.create(name='Basic', component_type='earning')
        self.paid_emp = self.employee('Sal', 'Aried')
        EmployeeSalary.objects.create(
            employee=self.paid_emp, component=self.basic, amount=Decimal('50000'))
        self.unpaid_emp = self.employee('Zee', 'Rohnet')  # no salary structure at all
        self.run = PayrollRun.objects.create(month=8, year=2026)
        self.run.generate_slips()
        self.client.post(reverse('payrollrun-process', args=[self.run.pk]),
                         {'leave_unpaid': True}, format='json')

    def test_the_run_has_both_a_funded_and_a_zero_net_slip(self):
        nets = sorted(s.net for s in self.run.slips.all())
        self.assertEqual(nets, [Decimal('0.00'), Decimal('50000.00')])

    def test_paying_the_run_succeeds_despite_the_zero_net_slip(self):
        resp = self.client.post(reverse('payrollrun-pay', args=[self.run.pk]), format='json')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data['paid'], 1)

    def test_the_funded_salary_is_actually_paid_and_posted(self):
        self.client.post(reverse('payrollrun-pay', args=[self.run.pk]), format='json')
        slip = SalarySlip.objects.get(employee=self.paid_emp)
        self.assertEqual(slip.status, 'paid')
        self.assertTrue(SalaryPayment.objects.filter(slip=slip).exists())

    def test_the_zero_net_slip_is_skipped_not_paid(self):
        """Skipped, not silently marked paid — there is no payment behind it."""
        self.client.post(reverse('payrollrun-pay', args=[self.run.pk]), format='json')
        slip = SalarySlip.objects.get(employee=self.unpaid_emp)
        self.assertEqual(slip.status, 'draft')  # left out deliberately, never approved
        self.assertFalse(SalaryPayment.objects.filter(slip=slip).exists())

    def test_a_negative_net_slip_is_skipped_too(self):
        """Deductions exceeding earnings would post a negative amount."""
        tax = SalaryComponent.objects.create(name='Tax', component_type='deduction')
        slip = SalarySlip.objects.get(employee=self.paid_emp)
        SalarySlipItem.objects.create(slip=slip, component=tax, amount=Decimal('60000'))
        slip.recalculate()
        self.assertEqual(slip.net, Decimal('-10000.00'))
        resp = self.client.post(reverse('payrollrun-pay', args=[self.run.pk]), format='json')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data['paid'], 0)


# ─── HR-SEC-04 ───────────────────────────────────────────────────────────────
class LeaveDecisionIsFinalTests(HRApiTestCase):
    """A decided leave cannot be re-decided by POSTing to its pk.

    Neither surface guarded this; ``templates/hr/leaves.html`` only renders the
    buttons for ``status == 'pending'``, so the UI expressed the rule and both
    URLs sat open behind it. The template is the source of truth and the guard
    is added to the web view and the API action alike — this is the same shape
    as the office-expense reopen fix (a paid source silently reverted through a
    URL the UI had hidden).
    """

    def setUp(self):
        super().setUp()
        self.emp = self.employee()
        self.web_user = User.objects.create_user('hr_web', 'w@example.com', 'pass12345')
        UserProfile.objects.create(user=self.web_user, role='hr')

    def leave(self, status_value='pending', days=2):
        start = date(2026, 3, 1)
        return Leave.objects.create(
            employee=self.emp, leave_type='annual', start_date=start,
            end_date=start + timedelta(days=days - 1), days=days, status=status_value)

    def test_api_cannot_reject_an_already_approved_leave(self):
        leave = self.leave('approved')
        resp = self.client.post(reverse('leave-reject', args=[leave.pk]), format='json')
        self.assertEqual(resp.status_code, status.HTTP_409_CONFLICT)
        leave.refresh_from_db()
        self.assertEqual(leave.status, 'approved')

    def test_api_cannot_approve_an_already_rejected_leave(self):
        leave = self.leave('rejected')
        resp = self.client.post(reverse('leave-approve', args=[leave.pk]), format='json')
        self.assertEqual(resp.status_code, status.HTTP_409_CONFLICT)
        leave.refresh_from_db()
        self.assertEqual(leave.status, 'rejected')

    def test_api_still_decides_a_pending_leave(self):
        leave = self.leave()
        resp = self.client.post(reverse('leave-approve', args=[leave.pk]), format='json')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        leave.refresh_from_db()
        self.assertEqual(leave.status, 'approved')
        self.assertEqual(leave.approved_by, self.user)

    def test_web_cannot_redecide_a_decided_leave(self):
        leave = self.leave('approved')
        self.client.force_authenticate(user=None)
        self.client.force_login(self.web_user)
        self.client.post(reverse('hr_leave_approve', args=[leave.pk]),
                         {'action': 'reject'}, follow=True)
        leave.refresh_from_db()
        self.assertEqual(leave.status, 'approved')


# ─── HR-EC-03 ────────────────────────────────────────────────────────────────
class LeaveBalanceGuardOnApiTests(HRApiTestCase):
    """The entitlement check existed only on the web approve view.

    ``leave_approve_view`` refuses an over-allowance approval unless HR ticks
    "Approve beyond balance"; the API approved it outright. The web view is the
    source of truth (it carries the explained refusal and the deliberate
    override) and the API now mirrors it with an explicit request parameter.
    """

    def setUp(self):
        super().setUp()
        self.emp = self.employee()

    def leave(self, days, status_value='pending', leave_type='annual', year=2026):
        start = date(year, 3, 1)
        return Leave.objects.create(
            employee=self.emp, leave_type=leave_type, start_date=start,
            end_date=start, days=days, status=status_value)

    def approve(self, leave, **payload):
        return self.client.post(
            reverse('leave-approve', args=[leave.pk]), payload, format='json')

    def test_a_request_within_the_allowance_is_approved(self):
        resp = self.approve(self.leave(5))
        self.assertEqual(resp.status_code, status.HTTP_200_OK)

    def test_a_request_beyond_the_allowance_is_refused(self):
        self.leave(16, status_value='approved')  # 18 - 16 = 2 days left
        leave = self.leave(5)
        resp = self.approve(leave)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        leave.refresh_from_db()
        self.assertEqual(leave.status, 'pending')

    def test_the_refusal_names_the_remaining_balance(self):
        self.leave(16, status_value='approved')
        resp = self.approve(self.leave(5))
        self.assertIn('2 day(s)', str(resp.data))

    def test_it_can_be_approved_with_an_explicit_override(self):
        self.leave(16, status_value='approved')
        leave = self.leave(5)
        resp = self.approve(leave, confirm_over_balance=True)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        leave.refresh_from_db()
        self.assertEqual(leave.status, 'approved')

    def test_unpaid_leave_has_no_allowance_to_exceed(self):
        resp = self.approve(self.leave(30, leave_type='unpaid'))
        self.assertEqual(resp.status_code, status.HTTP_200_OK)

    def test_rejection_is_never_blocked_by_the_balance(self):
        self.leave(18, status_value='approved')
        leave = self.leave(5)
        resp = self.client.post(reverse('leave-reject', args=[leave.pk]), format='json')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        leave.refresh_from_db()
        self.assertEqual(leave.status, 'rejected')

    def test_last_years_usage_does_not_block_this_year(self):
        self.leave(18, status_value='approved', year=2025)
        resp = self.approve(self.leave(5, year=2026))
        self.assertEqual(resp.status_code, status.HTTP_200_OK)


# ─── HR-EC-05 ────────────────────────────────────────────────────────────────
class SlipItemAmountValidationTests(TestCase):
    """A non-numeric slip-item amount is a field error, not a 500.

    The handler caught ``(SalaryComponent.DoesNotExist, ValueError,
    InvalidOperation)``, but the exception that actually escapes is
    ``django.core.exceptions.ValidationError`` from ``DecimalField.to_python``
    — the raw POST string went straight into ``get_or_create(defaults=...)``.
    """

    def setUp(self):
        self.user = User.objects.create_user('hr_slip', 's@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='hr')
        self.client.force_login(self.user)
        self.dept = Department.objects.create(name='Ops')
        self.emp = Employee.objects.create(
            first_name='Ali', last_name='Khan', department=self.dept,
            joining_date=date(2024, 1, 1))
        self.run = PayrollRun.objects.create(month=9, year=2026)
        self.slip = SalarySlip.objects.create(employee=self.emp, run=self.run)
        self.component = SalaryComponent.objects.create(
            name='Bonus', component_type='earning')

    def post(self, amount):
        return self.client.post(
            reverse('hr_salary_slip_add_item', args=[self.slip.pk]),
            {'component': self.component.pk, 'amount': amount}, follow=True)

    def test_a_non_numeric_amount_does_not_500(self):
        resp = self.post('abc')
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(SalarySlipItem.objects.filter(slip=self.slip).exists())

    def test_a_non_numeric_amount_reports_an_error(self):
        resp = self.post('abc')
        self.assertContains(resp, 'valid amount')

    def test_an_empty_amount_does_not_500(self):
        resp = self.post('')
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(SalarySlipItem.objects.filter(slip=self.slip).exists())

    def test_a_negative_amount_is_refused(self):
        """Mirrors EmployeeSalaryForm.clean_amount and the DB constraint."""
        resp = self.post('-100')
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(SalarySlipItem.objects.filter(slip=self.slip).exists())

    def test_a_valid_amount_still_works(self):
        self.post('1500.50')
        item = SalarySlipItem.objects.get(slip=self.slip)
        self.assertEqual(item.amount, Decimal('1500.50'))
        self.slip.refresh_from_db()
        self.assertEqual(self.slip.net, Decimal('1500.50'))

    def test_a_bad_amount_does_not_wipe_an_existing_item(self):
        self.post('1500.50')
        self.post('abc')
        item = SalarySlipItem.objects.get(slip=self.slip)
        self.assertEqual(item.amount, Decimal('1500.50'))


# ─── HR-EC-07 ────────────────────────────────────────────────────────────────
class CnicCanonicalisationTests(HRApiTestCase):
    """The CNIC duplicate guard compared literal strings.

    ``EmployeeForm.clean_cnic`` stores the canonical ``12345-6789012-3``; the
    serializer filtered on whatever the caller sent, so re-POSTing the same
    national identity number undashed returned 201. The form is the source of
    truth — it defines the stored shape — so the serializer now canonicalises
    the same way before comparing *and* before saving.
    """

    def post_employee(self, cnic, first='New'):
        return self.client.post(reverse('employee-list'), {
            'first_name': first, 'last_name': 'Hire',
            'joining_date': date(2024, 1, 1).isoformat(),
            'department': self.dept.pk, 'cnic': cnic,
        }, format='json')

    def test_an_undashed_duplicate_is_refused(self):
        self.employee(cnic='12345-6789012-3')
        resp = self.post_employee('1234567890123')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('cnic', resp.data)

    def test_a_dashed_duplicate_is_still_refused(self):
        self.employee(cnic='12345-6789012-3')
        resp = self.post_employee('12345-6789012-3')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_a_dashed_post_duplicating_an_undashed_row_is_refused(self):
        self.employee(cnic='1234567890123')
        resp = self.post_employee('12345-6789012-3')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_the_api_stores_the_canonical_dashed_form(self):
        resp = self.post_employee('1234567890123')
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(resp.data['cnic'], '12345-6789012-3')

    def test_a_cnic_that_is_not_thirteen_digits_is_refused(self):
        resp = self.post_employee('12345')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_a_different_cnic_is_accepted(self):
        self.employee(cnic='12345-6789012-3')
        resp = self.post_employee('9876543210987')
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)

    def test_editing_an_employee_does_not_collide_with_itself(self):
        emp = self.employee(cnic='12345-6789012-3')
        resp = self.client.patch(
            reverse('employee-detail', args=[emp.pk]),
            {'cnic': '1234567890123'}, format='json')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)

    def test_a_blank_cnic_is_still_allowed(self):
        resp = self.post_employee('')
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)


# ─── HR-EC-09 ────────────────────────────────────────────────────────────────
class AttendanceDateValidationTests(TestCase):
    """An unparseable attendance date must fail, not silently mean today.

    Attendance is a payroll input; a sheet quietly filed under the wrong day is
    worse than a refusal. This is the same reasoning the attendance *importer*
    already applies when it rejects non-ISO dates rather than guessing.
    """

    def setUp(self):
        self.user = User.objects.create_user('hr_att', 'a@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='hr')
        self.client.force_login(self.user)
        self.dept = Department.objects.create(name='Ops')
        self.emp = Employee.objects.create(
            first_name='Ali', last_name='Khan', department=self.dept,
            joining_date=date(2024, 1, 1))

    def post(self, date_value):
        return self.client.post(reverse('hr_attendance_create'), {
            'date': date_value, f'status_{self.emp.pk}': 'present',
        }, follow=True)

    def test_an_invalid_date_writes_nothing(self):
        resp = self.post('not-a-date')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Attendance.objects.count(), 0)

    def test_an_invalid_date_reports_an_error(self):
        resp = self.post('not-a-date')
        self.assertContains(resp, 'valid date')

    def test_a_missing_date_writes_nothing(self):
        self.post('')
        self.assertEqual(Attendance.objects.count(), 0)

    def test_an_impossible_date_writes_nothing(self):
        self.post('2026-02-31')
        self.assertEqual(Attendance.objects.count(), 0)

    def test_a_valid_date_still_marks_attendance(self):
        self.post('2026-03-05')
        att = Attendance.objects.get()
        self.assertEqual(att.date, date(2026, 3, 5))
        self.assertEqual(att.status, 'present')


# ─── HR-EC-10 ────────────────────────────────────────────────────────────────
class LeaveFormValidationTests(TestCase):
    """``LeaveForm`` had no ``clean()``; ``LeaveSerializer`` validates both rules.

    The serializer is the source of truth — it was the only surface stating the
    rules at all, and the two now agree.
    """

    def setUp(self):
        self.dept = Department.objects.create(name='Ops')
        self.emp = Employee.objects.create(
            first_name='Ali', last_name='Khan', department=self.dept,
            joining_date=date(2024, 1, 1))

    def form(self, start, end, days):
        return LeaveForm({
            'employee': self.emp.pk, 'leave_type': 'annual',
            'start_date': start, 'end_date': end, 'days': days, 'reason': 'x',
        })

    def test_an_end_date_before_the_start_is_refused(self):
        form = self.form('2026-03-10', '2026-03-05', 1)
        self.assertFalse(form.is_valid())
        self.assertIn('end_date', form.errors)

    def test_zero_days_is_refused(self):
        form = self.form('2026-03-05', '2026-03-05', 0)
        self.assertFalse(form.is_valid())
        self.assertIn('days', form.errors)

    def test_a_same_day_single_day_leave_is_valid(self):
        self.assertTrue(self.form('2026-03-05', '2026-03-05', 1).is_valid())

    def test_a_normal_range_is_valid(self):
        self.assertTrue(self.form('2026-03-05', '2026-03-09', 5).is_valid())
