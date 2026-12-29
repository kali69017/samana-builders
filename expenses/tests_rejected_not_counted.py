"""A rejected expense must not count as money spent.

Reported from production: a 5,000 expense was entered and then rejected, and
"Total Expenses" still included it. The ledger was never wrong — rejecting
posts no voucher, so Financial Reports and the Trial Balance already excluded
it — but this page's own arithmetic summed every row whatever its status, so
the two disagreed by exactly the rejected amount.

The row itself stays listed. It is the record of what was asked for and turned
down; deleting it would lose that.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.models import UserProfile
from properties.models import Project

from .models import Expense


class RejectedExpenseNotCountedTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('fin', 'fin@example.com', 'pass12345')
        UserProfile.objects.update_or_create(
            user=self.user, defaults={'role': 'accounts'})
        self.client.force_login(self.user)
        self.project = Project.objects.create(
            name='Riverside', location='Karachi', total_plots=0,
            status='booking_open')

        def spend(amount, status, description):
            return Expense.objects.create(
                project=self.project, description=description,
                amount=Decimal(amount), expense_date=date.today(),
                expense_type='internal', status=status, created_by=self.user)

        self.paid_a = spend('25000', 'paid', 'Miscellaneous')
        self.paid_b = spend('7000', 'paid', 'cable')
        self.rejected = spend('5000', 'rejected', 'tea')
        # Creating through the ORM skips the posting the pay view performs, so
        # post the two paid ones by hand. Without this the ledger reads zero
        # and the parity check below compares against nothing.
        self.paid_a.post_to_ledger(self.user)
        self.paid_b.post_to_ledger(self.user)

    def _page(self):
        response = self.client.get(reverse('expenses'))
        self.assertEqual(response.status_code, 200)
        return response

    def test_the_headline_total_leaves_out_the_rejected_amount(self):
        """32,000 was spent. 37,000 is what the page used to show."""
        self.assertEqual(self._page().context['total_expenses'], Decimal('32000'))

    def test_the_record_count_leaves_it_out_too(self):
        self.assertEqual(self._page().context['expense_count'], 2)

    def test_this_month_leaves_it_out(self):
        self.assertEqual(self._page().context['month_expenses'], Decimal('32000'))

    def test_the_per_type_breakdown_leaves_it_out(self):
        internal = [row for row in self._page().context['by_type']
                    if row['key'] == 'internal'][0]
        self.assertEqual(internal['total'], Decimal('32000'))
        self.assertEqual(internal['count'], 2)

    def test_the_project_spend_leaves_it_out(self):
        """Or a refused expense makes the project look less profitable."""
        row = [r for r in self._page().context['project_rows']
               if r['project'].pk == self.project.pk][0]
        self.assertEqual(row['expenses'], Decimal('32000'))

    def test_the_rejected_row_is_still_listed(self):
        """It is the audit trail of what was turned down."""
        rows = list(self._page().context['expenses'])
        self.assertIn(self.rejected, rows)
        self.assertEqual(len(rows), 3)

    def test_rejecting_posts_nothing_to_the_ledger(self):
        """The half that was always right, pinned so it stays that way."""
        from finance.models import Voucher
        self.assertFalse(
            Voucher.objects.filter(reference_type='Expense',
                                   reference_id=self.rejected.pk).exists())

    def test_the_page_agrees_with_the_financial_reports(self):
        """The disagreement between the two is what the client noticed."""
        from finance.reporting import get_financial_metrics
        metrics = get_financial_metrics(date(2000, 1, 1), date.today())
        page_total = self._page().context['total_expenses']
        self.assertEqual(
            page_total, metrics.expenses,
            f'the expenses page says {page_total} and the financial reports '
            f'say {metrics.expenses}')
