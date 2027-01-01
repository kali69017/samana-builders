"""HR can see an employee's leave balance (client meeting notes, 2026-12).

> "Annual leave balance (e.g., 18 annual leaves) should be visible to HR."

The 18-day entitlement already existed (`LEAVE_POLICY_ALLOWANCES`) and the
balance was already computed — but only inside `my_leave_view`, i.e. on the
employee's *own* page. HR saw every leave request and no entitlement anywhere.

Two real bugs sat behind that, and they are what most of these tests cover:

* **No year window.** `used` was summed over the employee's entire history
  against an *annual* allowance, so after roughly two years every employee
  permanently read 0 days remaining.
* **No quota check on approval.** `leave_approve_view` flipped the status with
  no balance check and `LeaveForm` validated none either, so HR could approve
  the 25th annual leave of an 18-day allowance with nothing said.
"""
from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import UserProfile
from hr.models import (
    Department, Designation, Employee, Leave, LEAVE_POLICY_ALLOWANCES,
    annual_leave_remaining, leave_balance,
)


class LeaveBalanceTestCase(TestCase):
    def setUp(self):
        self.dept = Department.objects.create(name='Ops')
        self.desig = Designation.objects.create(title='Clerk')
        self.employee = Employee.objects.create(
            first_name='Lea', last_name='Ver', cnic='50101-5010101-1',
            phone='03005010101', department=self.dept, designation=self.desig,
            joining_date=date(2024, 1, 1))

    #: Both helpers default to the CURRENT year, not a hardcoded one.
    #
    #: They were pinned to 2026, and `leave_balance()` defaults to
    #: `timezone.localdate().year` — which is also what `hr_my_leave` and the
    #: employee detail page pass, i.e. nothing. So on 1 January 2027 every
    #: fixture landed in a year the view no longer counted, each employee read
    #: the full 18 days, and two tests that had passed all year failed on a
    #: tree nobody had touched. Tests that exercise the year *boundary* still
    #: name two explicit years, which is correct: they compare one year
    #: against another and any two distinct years will do.
    def take(self, days, year=None, leave_type='annual', status='approved'):
        start = date(year or timezone.localdate().year, 3, 1)
        return Leave.objects.create(
            employee=self.employee, leave_type=leave_type, start_date=start,
            end_date=start, days=days, status=status)

    def row(self, leave_type='annual', year=None):
        return next(r for r in leave_balance(self.employee,
                                             year or timezone.localdate().year)
                    if r['value'] == leave_type)


class BalanceComputationTests(LeaveBalanceTestCase):
    def test_a_fresh_employee_has_the_full_allowance(self):
        self.assertEqual(self.row()['remaining'], LEAVE_POLICY_ALLOWANCES['annual'])
        self.assertEqual(self.row()['remaining'], 18)

    def test_approved_leave_reduces_the_balance(self):
        self.take(5)
        self.assertEqual(self.row()['used'], 5)
        self.assertEqual(self.row()['remaining'], 13)

    def test_pending_leave_does_not_reduce_the_balance(self):
        self.take(5, status='pending')
        self.assertEqual(self.row()['remaining'], 18)

    def test_rejected_leave_does_not_reduce_the_balance(self):
        self.take(5, status='rejected')
        self.assertEqual(self.row()['remaining'], 18)

    def test_each_type_has_its_own_allowance(self):
        self.take(4, leave_type='sick')
        self.assertEqual(self.row('sick')['remaining'], 6)
        self.assertEqual(self.row('annual')['remaining'], 18)

    def test_the_balance_never_goes_negative(self):
        self.take(25)
        self.assertEqual(self.row()['remaining'], 0)
        self.assertTrue(self.row()['over'])

    def test_unpaid_leave_has_no_allowance_so_no_remaining(self):
        """`None` renders as a dash; 0 would read as "none left"."""
        self.assertIsNone(self.row('unpaid')['remaining'])


class YearWindowTests(LeaveBalanceTestCase):
    """The bug that made the balance degrade to zero for everyone."""

    def test_last_years_leave_does_not_count_against_this_year(self):
        self.take(18, year=2025)
        self.assertEqual(
            self.row(year=2026)['remaining'], 18,
            'an *annual* allowance resets each year — counting all history '
            'meant every employee read 0 remaining after about two years')

    def test_each_year_is_counted_separately(self):
        self.take(10, year=2025)
        self.take(4, year=2026)
        self.assertEqual(self.row(year=2025)['used'], 10)
        self.assertEqual(self.row(year=2026)['used'], 4)

    def test_leave_is_attributed_to_the_year_it_started(self):
        """A request spanning New Year belongs to the year it was granted in."""
        Leave.objects.create(
            employee=self.employee, leave_type='annual',
            start_date=date(2025, 12, 29), end_date=date(2026, 1, 3),
            days=6, status='approved')
        self.assertEqual(self.row(year=2025)['used'], 6)
        self.assertEqual(self.row(year=2026)['used'], 0)

    def test_the_convenience_helper_agrees(self):
        """Same year as the leave, whatever year that is — see `take`."""
        year = timezone.localdate().year
        self.take(3)
        self.assertEqual(annual_leave_remaining(self.employee, year), 15)


class HrVisibilityTests(LeaveBalanceTestCase):
    """The requirement itself: HR must be able to see the balance."""

    def setUp(self):
        super().setUp()
        self.hr_user = User.objects.create_user('bal_hr', 'hr@example.com', 'pass12345')
        UserProfile.objects.create(user=self.hr_user, role='hr')
        self.client.force_login(self.hr_user)

    def test_the_employee_detail_page_shows_the_balance(self):
        self.take(5)
        response = self.client.get(
            reverse('hr_employee_detail', args=[self.employee.pk]))
        self.assertEqual(response.status_code, 200)
        rows = {r['value']: r for r in response.context['leave_balance_rows']}
        self.assertEqual(rows['annual']['remaining'], 13)
        html = response.content.decode('utf-8', 'replace')
        self.assertIn('Leave Balance', html)

    def test_the_leaves_list_shows_each_requests_balance(self):
        self.take(5)
        self.take(2, status='pending')
        response = self.client.get(reverse('hr_leaves'))
        self.assertEqual(response.status_code, 200)
        for leave in response.context['leaves']:
            with self.subTest(leave=leave.pk):
                self.assertIsNotNone(leave.balance)
                self.assertEqual(leave.balance['allowance'], 18)

    def test_the_balance_shown_is_for_the_requests_own_year(self):
        self.take(18, year=2025)
        self.take(3, year=2026, status='pending')
        by_year = {
            leave.start_date.year: leave.balance
            for leave in self.client.get(reverse('hr_leaves')).context['leaves']
        }
        self.assertEqual(by_year[2025]['remaining'], 0)
        self.assertEqual(by_year[2026]['remaining'], 18)


class ApprovalGuardTests(LeaveBalanceTestCase):
    """Over-approval is allowed, but no longer silent."""

    def setUp(self):
        super().setUp()
        self.hr_user = User.objects.create_user('appr_hr', 'a@example.com', 'pass12345')
        UserProfile.objects.create(user=self.hr_user, role='hr')
        self.client.force_login(self.hr_user)

    def pending(self, days):
        return self.take(days, status='pending')

    def approve(self, leave, **extra):
        data = {'action': 'approve'}
        data.update(extra)
        return self.client.post(
            reverse('hr_leave_approve', args=[leave.pk]), data, follow=True)

    def test_a_request_within_the_balance_approves_normally(self):
        leave = self.pending(5)
        self.approve(leave)
        leave.refresh_from_db()
        self.assertEqual(leave.status, 'approved')

    def test_a_request_beyond_the_balance_is_refused_with_an_explanation(self):
        self.take(16)
        leave = self.pending(5)
        response = self.approve(leave)
        leave.refresh_from_db()
        self.assertEqual(leave.status, 'pending')
        text = response.content.decode('utf-8', 'replace')
        self.assertIn('2 day(s)', text)
        self.assertIn('5', text)

    def test_it_can_still_be_approved_deliberately(self):
        """Carried-over and compassionate leave are real — this is a speed bump."""
        self.take(16)
        leave = self.pending(5)
        self.approve(leave, confirm_over_balance='on')
        leave.refresh_from_db()
        self.assertEqual(leave.status, 'approved')

    def test_rejection_is_never_blocked_by_the_balance(self):
        self.take(18)
        leave = self.pending(5)
        self.client.post(reverse('hr_leave_approve', args=[leave.pk]),
                         {'action': 'reject'}, follow=True)
        leave.refresh_from_db()
        self.assertEqual(leave.status, 'rejected')

    def test_unpaid_leave_is_never_blocked(self):
        """No allowance means no quota to exceed."""
        leave = self.take(30, leave_type='unpaid', status='pending')
        self.approve(leave)
        leave.refresh_from_db()
        self.assertEqual(leave.status, 'approved')

    def test_last_years_usage_does_not_block_this_years_approval(self):
        """The year-window bug would have made this impossible to approve."""
        self.take(18, year=2025)
        leave = self.take(5, year=2026, status='pending')
        self.approve(leave)
        leave.refresh_from_db()
        self.assertEqual(leave.status, 'approved')


class EmployeeViewStillWorksTests(LeaveBalanceTestCase):
    """my_leave_view was the original home of this computation."""

    def test_the_employee_page_still_shows_their_balance(self):
        user = User.objects.create_user('selfbal', 's@example.com', 'pass12345')
        self.employee.user = user
        self.employee.save()
        self.take(4)
        self.client.force_login(user)
        response = self.client.get(reverse('hr_my_leave'))
        self.assertEqual(response.status_code, 200)
        rows = {r['value']: r for r in response.context['balance_rows']}
        self.assertEqual(rows['annual']['remaining'], 14)
