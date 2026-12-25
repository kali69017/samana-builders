"""Search on the list pages that grow (client meeting notes, 2026-12).

Part of the bounded "consistency sweep" agreed in place of the open-ended
"make the ERP user-friendly" item: rather than guess at what frustrates users,
finish a convention the codebase already had in most places.

Scoped by **row count, not by template count**. 61 templates contain a table,
but most are *detail* pages where a search box over a sub-list of one record
would be noise. The lists that actually grow — and the counts in the live dev
database — are vouchers (318), users (95), plus refunds and leave requests,
which are small now and will not stay that way.

Each follows `core.views.customers_view`: `request.GET.get('search', '')`, a
`Q(...)|Q(...)` icontains chain, and the term echoed back so the box keeps its
value.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.models import UserProfile


class SearchTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            'sweep_admin', 'sweep@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='super_admin')
        self.client.force_login(self.user)

    def page(self, url_name, **params):
        response = self.client.get(reverse(url_name), params)
        self.assertEqual(response.status_code, 200)
        return response


class UserSearchTests(SearchTestCase):
    def setUp(self):
        super().setUp()
        for username, first, role in [('alice_s', 'Alice', 'sales'),
                                      ('bob_a', 'Bob', 'accounts')]:
            user = User.objects.create_user(
                username, f'{first.lower()}@example.com', 'pass12345',
                first_name=first, last_name='Tester')
            UserProfile.objects.create(user=user, role=role)

    def usernames(self, **params):
        return {u.username for u in self.page('users', **params).context['users']}

    def test_search_matches_username(self):
        self.assertEqual(self.usernames(search='alice_s'), {'alice_s'})

    def test_search_matches_first_name(self):
        self.assertEqual(self.usernames(search='Bob'), {'bob_a'})

    def test_search_matches_email(self):
        self.assertEqual(self.usernames(search='alice@example'), {'alice_s'})

    def test_role_filter_narrows_the_list(self):
        self.assertEqual(self.usernames(role='sales'), {'alice_s'})

    def test_search_and_role_combine(self):
        self.assertEqual(self.usernames(search='Bob', role='sales'), set())

    def test_no_search_returns_everyone(self):
        self.assertEqual(len(self.usernames()), 3)

    def test_the_box_echoes_the_term(self):
        html = self.page('users', search='alice').content.decode('utf-8', 'replace')
        self.assertIn('name="search"', html)
        self.assertIn('value="alice"', html)


class VoucherSearchTests(SearchTestCase):
    def setUp(self):
        super().setUp()
        from finance.models import AccountHead, Voucher, VoucherLine
        cash = AccountHead.objects.filter(account_kind='cash').first()
        expense = AccountHead.objects.filter(
            code__startswith='5.').exclude(parent__isnull=True).first()
        self.voucher = Voucher.objects.create(
            voucher_type='JV', date=date(2026, 2, 1),
            narration='Rent for the Gulberg office')
        VoucherLine.objects.create(
            voucher=self.voucher, account_head=expense,
            debit=Decimal('5000'), credit=Decimal('0'), narration='rent line')
        VoucherLine.objects.create(
            voucher=self.voucher, account_head=cash,
            debit=Decimal('0'), credit=Decimal('5000'))
        self.other = Voucher.objects.create(
            voucher_type='JV', date=date(2026, 2, 2), narration='Stationery')
        VoucherLine.objects.create(
            voucher=self.other, account_head=expense,
            debit=Decimal('100'), credit=Decimal('0'))
        VoucherLine.objects.create(
            voucher=self.other, account_head=cash,
            debit=Decimal('0'), credit=Decimal('100'))

    def numbers(self, **params):
        return {v.voucher_number
                for v in self.page('finance_vouchers', **params).context['vouchers']}

    def test_search_matches_narration(self):
        self.assertEqual(self.numbers(search='Gulberg'), {self.voucher.voucher_number})

    def test_search_matches_the_voucher_number(self):
        self.assertIn(self.voucher.voucher_number,
                      self.numbers(search=self.voucher.voucher_number))

    def test_search_matches_a_line_narration(self):
        """A voucher is findable by what its lines say, not only its header."""
        self.assertEqual(self.numbers(search='rent line'),
                         {self.voucher.voucher_number})

    def test_a_voucher_is_not_duplicated_by_a_multi_line_match(self):
        """Joining to lines without `.distinct()` would repeat the row."""
        rows = list(self.page('finance_vouchers', search='5000').context['vouchers'])
        self.assertEqual(len(rows), len({v.pk for v in rows}))

    def test_search_combines_with_the_existing_type_filter(self):
        self.assertEqual(self.numbers(search='Gulberg', type='BP'), set())

    def test_no_search_returns_everything(self):
        self.assertEqual(len(self.numbers()), 2)


class RefundSearchTests(SearchTestCase):
    def test_the_box_renders(self):
        html = self.page('refunds').content.decode('utf-8', 'replace')
        self.assertIn('name="search"', html)

    def test_searching_an_empty_list_is_not_an_error(self):
        self.assertEqual(list(self.page('refunds', search='nothing').context['refunds']), [])


class LeaveSearchTests(SearchTestCase):
    def setUp(self):
        super().setUp()
        from hr.models import Department, Designation, Employee, Leave
        dept = Department.objects.create(name='Sweep')
        desig = Designation.objects.create(title='Sweeper')
        self.employee = Employee.objects.create(
            first_name='Nadia', last_name='Khan', cnic='70101-7010101-1',
            phone='03007010101', department=dept, designation=desig,
            joining_date=date(2026, 1, 1))
        self.leave = Leave.objects.create(
            employee=self.employee, leave_type='annual',
            start_date=date(2026, 3, 1), end_date=date(2026, 3, 3), days=3,
            reason='Family wedding', status='pending')

    def ids(self, **params):
        return {l.pk for l in self.page('hr_leaves', **params).context['leaves']}

    def test_search_matches_the_employee_name(self):
        self.assertEqual(self.ids(search='Nadia'), {self.leave.pk})

    def test_search_matches_the_employee_code(self):
        self.assertEqual(self.ids(search=self.employee.employee_id), {self.leave.pk})

    def test_search_matches_the_reason(self):
        self.assertEqual(self.ids(search='wedding'), {self.leave.pk})

    def test_a_non_match_returns_nothing(self):
        self.assertEqual(self.ids(search='zzz'), set())

    def test_the_balance_column_survives_the_search(self):
        """The search must not break the per-row balance added alongside it."""
        for leave in self.page('hr_leaves', search='Nadia').context['leaves']:
            self.assertIsNotNone(leave.balance)
