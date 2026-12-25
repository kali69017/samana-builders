"""Search on the two expense lists (client meeting notes, 2026-12).

Expenses was the conspicuous outlier: eight other list pages already had a
search box, and `expenses_view` read **no** query parameters at all.

The two pages deliberately treat their totals differently, and that difference
is the point of several tests below:

* `expenses_view` keeps its stat cards, per-type breakdown and per-project table
  computed off the **unfiltered** queryset — searching for one vendor must not
  make "Total Expenses" read as that vendor's total. This matches
  `core.views.customers_view`, whose stat cards are likewise unfiltered.
* `office_expenses_view`'s total has always described the **filtered** set, because
  that is what its existing office/status dropdowns do. The search follows that
  page's own established rule rather than importing the other page's.
"""
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.models import UserProfile
from expenses.models import Expense
from finance.accounting import cash_bank_head
from finance.models import ExpenseCategory, Office, OfficeExpense
from properties.models import Project


def finance_user(username='exp_search'):
    user = User.objects.create_user(username, f'{username}@example.com', 'pass12345')
    UserProfile.objects.create(user=user, role='accounts')
    return user


def expense_head():
    from finance.models import AccountHead
    return AccountHead.objects.filter(code__startswith='5.').exclude(
        parent__isnull=True).first()


class ExpenseSearchTests(TestCase):
    def setUp(self):
        self.user = finance_user()
        self.client.force_login(self.user)
        self.alpha = Project.objects.create(
            name='Alpha Heights', location='Lahore', status='booking_open')
        self.beta = Project.objects.create(
            name='Beta Gardens', location='Karachi', status='booking_open')
        common = dict(
            expense_account=expense_head(), paid_from=cash_bank_head('cash'),
            payment_method='cash', created_by=self.user)
        self.marketing = Expense.objects.create(
            project=self.alpha, description='Billboard campaign downtown',
            amount=Decimal('50000.00'), expense_type='external',
            paid_to='AdWorks Media', expense_date='2026-02-01', **common)
        self.utilities = Expense.objects.create(
            project=self.beta, description='Monthly electricity',
            amount=Decimal('12000.00'), expense_type='internal',
            paid_to='K-Electric', expense_date='2026-02-02',
            payment_reference='KE-99812', **common)

    def rows(self, **params):
        response = self.client.get(reverse('expenses'), params)
        self.assertEqual(response.status_code, 200)
        return list(response.context['expenses'])

    def test_no_search_returns_everything(self):
        self.assertEqual(len(self.rows()), 2)

    def test_search_matches_description(self):
        self.assertEqual(self.rows(search='billboard'), [self.marketing])

    def test_search_matches_paid_to(self):
        self.assertEqual(self.rows(search='K-Electric'), [self.utilities])

    def test_search_matches_payment_reference(self):
        self.assertEqual(self.rows(search='KE-998'), [self.utilities])

    def test_search_matches_project_name(self):
        self.assertEqual(self.rows(search='Alpha'), [self.marketing])

    def test_search_is_case_insensitive(self):
        self.assertEqual(self.rows(search='BILLBOARD'), [self.marketing])

    def test_search_with_no_match_returns_nothing(self):
        self.assertEqual(self.rows(search='no-such-vendor'), [])

    def test_type_filter_narrows_the_list(self):
        self.assertEqual(self.rows(expense_type='internal'), [self.utilities])

    def test_search_and_type_filter_combine(self):
        self.assertEqual(self.rows(search='Alpha', expense_type='internal'), [])

    def test_headline_totals_ignore_the_search(self):
        """The property this page's layout depends on.

        The stat cards describe the whole book. If they tracked the search, a
        user filtering to one vendor would read that vendor's spend as the
        company's total spend.
        """
        response = self.client.get(reverse('expenses'), {'search': 'billboard'})
        self.assertEqual(len(response.context['expenses']), 1)
        self.assertEqual(response.context['total_expenses'], Decimal('62000.00'))
        self.assertEqual(response.context['expense_count'], 2)

    def test_per_type_breakdown_ignores_the_search(self):
        response = self.client.get(reverse('expenses'), {'search': 'billboard'})
        by_type = {row['key']: row for row in response.context['by_type']}
        self.assertEqual(by_type['internal']['total'], Decimal('12000.00'))

    def test_result_count_is_shown_only_while_filtering(self):
        plain = self.client.get(reverse('expenses'))
        self.assertIsNone(plain.context['result_count'])
        filtered = self.client.get(reverse('expenses'), {'search': 'billboard'})
        self.assertEqual(filtered.context['result_count'], 1)

    def test_the_search_box_renders_and_echoes_the_term(self):
        html = self.client.get(
            reverse('expenses'), {'search': 'billboard'},
        ).content.decode('utf-8', 'replace')
        self.assertIn('name="search"', html)
        self.assertIn('value="billboard"', html)

    def test_a_search_with_no_results_says_so(self):
        html = self.client.get(
            reverse('expenses'), {'search': 'zzz'},
        ).content.decode('utf-8', 'replace')
        self.assertIn('No Matching Expenses', html)
        self.assertNotIn('No Expenses Yet', html)


class OfficeExpenseSearchTests(TestCase):
    def setUp(self):
        self.user = finance_user('office_search')
        self.client.force_login(self.user)
        self.office = Office.objects.create(name='Head Office', is_active=True)
        self.branch = Office.objects.create(name='Gulberg Branch', is_active=True)
        self.category = ExpenseCategory.objects.create(name='Stationery')
        self.stationery = OfficeExpense.objects.create(
            office=self.office, category=self.category,
            description='Printer paper and toner', paid_to='Office Depot',
            amount=Decimal('8000.00'), expense_date='2026-02-01')
        self.rent = OfficeExpense.objects.create(
            office=self.branch, description='Monthly rent',
            paid_to='Landlord Ltd', amount=Decimal('150000.00'),
            expense_date='2026-02-01')

    def rows(self, **params):
        response = self.client.get(reverse('finance_office_expenses'), params)
        self.assertEqual(response.status_code, 200)
        return list(response.context['expenses'])

    def test_search_matches_description(self):
        self.assertEqual(self.rows(search='toner'), [self.stationery])

    def test_search_matches_paid_to(self):
        self.assertEqual(self.rows(search='Landlord'), [self.rent])

    def test_search_matches_category_name(self):
        self.assertEqual(self.rows(search='Stationery'), [self.stationery])

    def test_search_matches_office_name(self):
        self.assertEqual(self.rows(search='Gulberg'), [self.rent])

    def test_search_combines_with_the_existing_office_filter(self):
        self.assertEqual(
            self.rows(search='rent', office=self.office.pk), [])
        self.assertEqual(
            self.rows(search='rent', office=self.branch.pk), [self.rent])

    def test_total_tracks_the_search_on_this_page(self):
        """This page's own convention — its dropdowns already work this way."""
        response = self.client.get(
            reverse('finance_office_expenses'), {'search': 'toner'})
        self.assertEqual(response.context['total_amount'], Decimal('8000.00'))

    def test_the_search_box_renders_and_echoes_the_term(self):
        html = self.client.get(
            reverse('finance_office_expenses'), {'search': 'toner'},
        ).content.decode('utf-8', 'replace')
        self.assertIn('name="search"', html)
        self.assertIn('value="toner"', html)
