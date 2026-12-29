"""Filtering the users page by "Customer".

A portal login is an ordinary `User` with a `Customer` row pointing at it. It
keeps whatever profile role it was given, so it cannot be found through the
role column — the filter has to look at the Customer link instead.

"Customer" is offered in the filter only. The same page has a per-row dropdown
that *changes* a user's role, and `UserProfile.role` has no customer member;
offering it there would write a value the field does not accept.
"""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from customers.models import Customer

from .models import UserProfile


class UsersCustomerFilterTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('boss', 'boss@example.com', 'pass12345')
        UserProfile.objects.update_or_create(
            user=self.admin, defaults={'role': 'admin'})
        self.client.force_login(self.admin)

        self.sales = User.objects.create_user('sales1', 's@example.com', 'pass12345')
        UserProfile.objects.update_or_create(
            user=self.sales, defaults={'role': 'sales'})

        # A portal login. Note it also carries a role — which is exactly why
        # the role column cannot identify it.
        self.portal = User.objects.create_user('buyer1', 'b@example.com', 'pass12345')
        UserProfile.objects.update_or_create(
            user=self.portal, defaults={'role': 'sales'})
        Customer.objects.create(
            first_name='Ali', last_name='Kashif', cnic='35202-4444444-4',
            phone='+92-300-4444444', user=self.portal)

    def _usernames(self, **params):
        response = self.client.get(reverse('users'), params)
        self.assertEqual(response.status_code, 200)
        return set(response.context['users'].values_list('username', flat=True))

    def test_the_filter_offers_a_customer_option(self):
        response = self.client.get(reverse('users'))
        keys = [key for key, _ in response.context['filter_choices']]
        self.assertIn('customer', keys)

    def test_filtering_by_customer_returns_only_portal_logins(self):
        self.assertEqual(self._usernames(role='customer'), {'buyer1'})

    def test_a_portal_login_is_not_found_by_its_role(self):
        """The reason the filter cannot just read the role column.

        buyer1 carries role 'sales', so filtering sales returns it too — which
        is correct, and why "Customer" had to be a separate option rather than
        a role value.
        """
        self.assertEqual(self._usernames(role='sales'), {'sales1', 'buyer1'})

    def test_filtering_by_a_real_role_is_unchanged(self):
        self.assertEqual(self._usernames(role='admin'), {'boss'})

    def test_no_filter_still_lists_everyone(self):
        self.assertEqual(self._usernames(), {'boss', 'sales1', 'buyer1'})

    def test_customer_is_not_offered_as_a_role_to_assign(self):
        """`role_choices` fills the per-row role-change dropdown.

        Putting the filter's Customer entry in there would let someone set
        `UserProfile.role = 'customer'`, which is not a valid choice.
        """
        response = self.client.get(reverse('users'))
        keys = [key for key, _ in response.context['role_choices']]
        self.assertNotIn('customer', keys)
        self.assertNotIn('customer', dict(UserProfile.ROLE_CHOICES))

    def test_search_and_the_customer_filter_combine(self):
        self.assertEqual(self._usernames(role='customer', search='buyer'), {'buyer1'})
        self.assertEqual(self._usernames(role='customer', search='sales1'), set())
