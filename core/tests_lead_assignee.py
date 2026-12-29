"""A lead can only be assigned to staff, never to a customer.

The assignee dropdown listed every active user, which includes the portal
logins issued to buyers. A customer cannot work a lead, and seeing their own
name in that list invites assigning one to them by mistake.
"""
from django.contrib.auth.models import User
from django.test import TestCase

from customers.models import Customer

from .forms import LeadForm
from .models import Lead, UserProfile


class LeadAssigneeTest(TestCase):
    def setUp(self):
        self.sales = User.objects.create_user('sales1', 's@example.com', 'pass12345')
        UserProfile.objects.update_or_create(
            user=self.sales, defaults={'role': 'sales'})

        self.portal_login = User.objects.create_user(
            'buyer1', 'buyer@example.com', 'pass12345')
        self.customer = Customer.objects.create(
            first_name='Ali', last_name='Kashif', cnic='35202-1111111-1',
            phone='+92-300-1111111', user=self.portal_login)

        self.staff_without_portal = User.objects.create_user(
            'admin1', 'a@example.com', 'pass12345')
        UserProfile.objects.update_or_create(
            user=self.staff_without_portal, defaults={'role': 'admin'})

    def _assignable(self, form=None):
        form = form or LeadForm()
        return set(form.fields['assigned_to'].queryset.values_list('username', flat=True))

    def test_a_customers_portal_login_is_not_offered(self):
        self.assertNotIn('buyer1', self._assignable())

    def test_staff_are_still_offered(self):
        offered = self._assignable()
        self.assertIn('sales1', offered)
        self.assertIn('admin1', offered)

    def test_an_inactive_user_is_still_excluded(self):
        """The existing rule, kept while adding the new one."""
        self.staff_without_portal.is_active = False
        self.staff_without_portal.save(update_fields=['is_active'])
        self.assertNotIn('admin1', self._assignable())

    def test_assigning_to_a_customer_is_refused_on_submit(self):
        """Not just hidden — the queryset is what validates the POST."""
        form = LeadForm(data={
            'name': 'Walk-in enquiry', 'email': '', 'phone': '',
            'source': 'walk_in', 'status': 'new',
            'assigned_to': self.portal_login.pk,
            'interest_project': '', 'budget': '', 'notes': '',
        })
        self.assertFalse(form.is_valid())
        self.assertIn('assigned_to', form.errors)

    def test_a_lead_already_assigned_to_one_can_still_be_edited(self):
        """A portal login issued *after* the assignment must not trap the form.

        Without keeping the current value selectable, editing that lead would
        either fail validation or silently drop the assignment.
        """
        lead = Lead.objects.create(name='Old enquiry', source='walk_in',
                                   status='new', assigned_to=self.portal_login)
        form = LeadForm(instance=lead)
        self.assertIn('buyer1', self._assignable(form))

        bound = LeadForm(instance=lead, data={
            'name': lead.name, 'email': '', 'phone': '',
            'source': 'walk_in', 'status': 'contacted',
            'assigned_to': self.portal_login.pk,
            'interest_project': '', 'budget': '', 'notes': '',
        })
        self.assertTrue(bound.is_valid(), bound.errors)

    def test_a_fresh_form_does_not_offer_that_customer_to_everyone_else(self):
        """Keeping one lead editable must not reopen the list in general."""
        Lead.objects.create(name='Old enquiry', source='walk_in',
                            status='new', assigned_to=self.portal_login)
        self.assertNotIn('buyer1', self._assignable(LeadForm()))
