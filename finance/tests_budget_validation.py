"""FIN-EC-07 / FIN-EC-08 / FIN-API-08 / FIN-API-09.

``ProjectBudget.total_budget`` and ``ProjectInvestment.total_investment`` each
carry a ``CheckConstraint … __gte=0``.  Django evaluates constraints in
``Model.full_clean()``, which the HTML ModelForms run and DRF does not — so a
negative value posted to the API reached the database and the ``IntegrityError``
surfaced as an unhandled HTTP 500.  A serializer-level check makes it a 400 and
the constraint is never reached.
"""
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from core.models import UserProfile
from finance.models import ProjectBudget, ProjectInvestment
from properties.models import Project


class NegativeBudgetAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = User.objects.create_superuser(
            'budget_admin', 'budget_admin@example.com', 'pass123456')
        UserProfile.objects.update_or_create(
            user=self.admin, defaults={'role': 'super_admin'})
        self.client.force_authenticate(user=self.admin)
        self.project = Project.objects.create(
            name='Budget Guard Project', location='Lahore', total_plots=1)

    # ── budgets ────────────────────────────────────────────────────────────
    def test_negative_total_budget_is_400_not_500(self):
        response = self.client.post(reverse('projectbudget-list'), {
            'project': self.project.pk, 'total_budget': '-1',
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('total_budget', response.data)
        self.assertFalse(ProjectBudget.objects.filter(project=self.project).exists())

    def test_patching_a_budget_negative_is_400(self):
        budget = ProjectBudget.objects.create(
            project=self.project, total_budget=Decimal('1000'))
        response = self.client.patch(
            reverse('projectbudget-detail', args=[budget.pk]),
            {'total_budget': '-5'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        budget.refresh_from_db()
        self.assertEqual(budget.total_budget, Decimal('1000'))

    def test_zero_and_positive_budgets_still_accepted(self):
        response = self.client.post(reverse('projectbudget-list'), {
            'project': self.project.pk, 'total_budget': '0',
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        other = Project.objects.create(
            name='Budget Guard Project 2', location='Lahore', total_plots=1)
        response = self.client.post(reverse('projectbudget-list'), {
            'project': other.pk, 'total_budget': '1000000',
            'material_budget': '500000',
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)

    # ── investments ────────────────────────────────────────────────────────
    def test_negative_total_investment_is_400_not_500(self):
        response = self.client.post(reverse('projectinvestment-list'), {
            'project': self.project.pk, 'total_investment': '-1',
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('total_investment', response.data)
        self.assertFalse(
            ProjectInvestment.objects.filter(project=self.project).exists())

    def test_patching_an_investment_negative_is_400(self):
        investment = ProjectInvestment.objects.create(
            project=self.project, total_investment=Decimal('8000'))
        response = self.client.patch(
            reverse('projectinvestment-detail', args=[investment.pk]),
            {'total_investment': '-0.01'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        investment.refresh_from_db()
        self.assertEqual(investment.total_investment, Decimal('8000'))

    def test_zero_and_positive_investments_still_accepted(self):
        response = self.client.post(reverse('projectinvestment-list'), {
            'project': self.project.pk, 'total_investment': '0',
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
