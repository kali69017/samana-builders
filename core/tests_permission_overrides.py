"""Tests for per-user permission grants and revokes.

The three contracts that must survive the capability layer, asserted here
under both grant and revoke:

1. a web denial is a ``302`` to the dashboard with a message containing
   "permission" — never a 403;
2. an API denial is exactly ``403``;
3. ``is_superuser`` bypasses everything, grants and revokes alike.
"""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.db.utils import IntegrityError
from rest_framework import status
from rest_framework.test import APITestCase

from core.capabilities import (
    ALL_CODES, ROLE_DEFAULTS, effective_capabilities, has_capability,
)
from core.models import AuditLog, UserPermission, UserProfile


def make_user(username, role, **extra):
    user = User.objects.create_user(username, f'{username}@example.com', 'pass12345',
                                    **extra)
    UserProfile.objects.create(user=user, role=role)
    return user


class EffectiveCapabilityTests(TestCase):
    def test_no_overrides_matches_the_role_defaults(self):
        for role, _label in UserProfile.ROLE_CHOICES:
            with self.subTest(role=role):
                user = make_user(f'plain_{role}', role)
                self.assertEqual(effective_capabilities(user), ROLE_DEFAULTS[role])

    def test_a_grant_adds_one_capability(self):
        user = make_user('grantee', 'sales')
        self.assertNotIn('payments.view', effective_capabilities(user))
        UserPermission.objects.create(
            user=user, capability='payments.view', effect=UserPermission.GRANT)
        user = User.objects.get(pk=user.pk)  # fresh instance: drop the memo
        self.assertIn('payments.view', effective_capabilities(user))

    def test_a_revoke_removes_one_capability(self):
        user = make_user('revokee', 'accounts')
        self.assertIn('payments.view', effective_capabilities(user))
        UserPermission.objects.create(
            user=user, capability='payments.view', effect=UserPermission.REVOKE)
        user = User.objects.get(pk=user.pk)
        self.assertNotIn('payments.view', effective_capabilities(user))

    def test_revoking_something_the_role_never_had_is_harmless(self):
        user = make_user('norole', 'sales')
        UserPermission.objects.create(
            user=user, capability='backup.run', effect=UserPermission.REVOKE)
        user = User.objects.get(pk=user.pk)
        self.assertEqual(effective_capabilities(user), ROLE_DEFAULTS['sales'])

    def test_grant_and_revoke_of_the_same_capability_is_impossible(self):
        user = make_user('conflict', 'sales')
        UserPermission.objects.create(
            user=user, capability='payments.view', effect=UserPermission.GRANT)
        with self.assertRaises(IntegrityError):
            UserPermission.objects.create(
                user=user, capability='payments.view', effect=UserPermission.REVOKE)

    def test_an_unknown_capability_code_is_ignored(self):
        user = make_user('stale', 'sales')
        UserPermission.objects.create(
            user=user, capability='retired.code', effect=UserPermission.GRANT)
        user = User.objects.get(pk=user.pk)
        self.assertEqual(effective_capabilities(user), ROLE_DEFAULTS['sales'])

    def test_superuser_holds_everything_despite_a_revoke(self):
        root = User.objects.create_superuser('root3', 'r3@example.com', 'pass12345')
        UserPermission.objects.create(
            user=root, capability='payments.view', effect=UserPermission.REVOKE)
        root = User.objects.get(pk=root.pk)
        self.assertEqual(effective_capabilities(root), ALL_CODES)

    def test_role_change_reinherits_undeviated_capabilities(self):
        user = make_user('mover', 'sales')
        UserPermission.objects.create(
            user=user, capability='backup.run', effect=UserPermission.GRANT)
        user.profile.role = 'hr'
        user.profile.save(update_fields=['role'])
        user = User.objects.get(pk=user.pk)
        caps = effective_capabilities(user)
        self.assertIn('hr.manage', caps, 'should pick up the new role defaults')
        self.assertNotIn('leads.view', caps, 'should drop the old role defaults')
        self.assertIn('backup.run', caps, 'the explicit grant should persist')

    def test_capabilities_are_memoised_per_user_instance(self):
        user = make_user('memo', 'accounts')
        with self.assertNumQueries(1):
            effective_capabilities(user)
            effective_capabilities(user)
            effective_capabilities(user)

    def test_has_capability_accepts_a_user_or_a_request(self):
        user = make_user('dual', 'accounts')
        self.assertTrue(has_capability(user, 'payments.view'))
        self.assertFalse(has_capability(user, 'backup.run'))


class WebOverrideTests(TestCase):
    def test_grant_opens_a_page_that_the_role_denies(self):
        user = make_user('web_grant', 'sales')
        self.client.force_login(user)
        denied = self.client.get(reverse('payments'))
        self.assertEqual(denied.status_code, 302)
        self.assertEqual(denied.url, reverse('dashboard'))

        UserPermission.objects.create(
            user=user, capability='payments.view', effect=UserPermission.GRANT)
        allowed = self.client.get(reverse('payments'))
        self.assertEqual(allowed.status_code, 200)

    def test_revoke_closes_a_page_that_the_role_allows(self):
        """Contract 1 still holds under a revoke: 302 + a 'permission' message."""
        user = make_user('web_revoke', 'accounts')
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse('payments')).status_code, 200)

        UserPermission.objects.create(
            user=user, capability='payments.view', effect=UserPermission.REVOKE)
        denied = self.client.get(reverse('payments'))
        self.assertEqual(denied.status_code, 302)
        self.assertEqual(denied.url, reverse('dashboard'))
        self.assertContains(
            self.client.get(reverse('payments'), follow=True), 'permission')

    def test_grant_makes_the_sidebar_link_appear(self):
        user = make_user('web_sidebar', 'sales')
        self.client.force_login(user)
        self.assertNotContains(self.client.get(reverse('dashboard')),
                               f'href="{reverse("payments")}"')
        UserPermission.objects.create(
            user=user, capability='payments.view', effect=UserPermission.GRANT)
        self.assertContains(self.client.get(reverse('dashboard')),
                            f'href="{reverse("payments")}"')

    def test_revoke_hides_the_sidebar_link(self):
        user = make_user('web_sidebar2', 'accounts')
        self.client.force_login(user)
        self.assertContains(self.client.get(reverse('dashboard')),
                            f'href="{reverse("payments")}"')
        UserPermission.objects.create(
            user=user, capability='payments.view', effect=UserPermission.REVOKE)
        self.assertNotContains(self.client.get(reverse('dashboard')),
                               f'href="{reverse("payments")}"')

    def test_granted_finance_role_reaches_the_trial_balance(self):
        user = make_user('web_tb', 'sales')
        UserPermission.objects.create(
            user=user, capability='ledger.view', effect=UserPermission.GRANT)
        self.client.force_login(user)
        self.assertEqual(
            self.client.get(reverse('finance_trial_balance')).status_code, 200)

    def test_superuser_is_unaffected_by_a_revoke(self):
        root = User.objects.create_superuser('root4', 'r4@example.com', 'pass12345')
        UserPermission.objects.create(
            user=root, capability='payments.view', effect=UserPermission.REVOKE)
        self.client.force_login(root)
        self.assertEqual(self.client.get(reverse('payments')).status_code, 200)


class ApiOverrideTests(APITestCase):
    """Note: capabilities are memoised on the *user instance* for the life of a
    request. ``force_authenticate`` pins one instance across several calls, so
    each test re-authenticates with a freshly loaded user after changing
    overrides — which is what a real second request does anyway.
    """

    def auth(self, user):
        self.client.force_authenticate(User.objects.get(pk=user.pk))

    def test_grant_opens_an_endpoint_the_role_denies(self):
        user = make_user('api_grant', 'sales')
        self.auth(user)
        self.assertEqual(self.client.get('/api/payments/').status_code,
                         status.HTTP_403_FORBIDDEN)

        UserPermission.objects.create(
            user=user, capability='payments.view', effect=UserPermission.GRANT)
        self.auth(user)
        self.assertEqual(self.client.get('/api/payments/').status_code,
                         status.HTTP_200_OK)

    def test_revoke_closes_an_endpoint_the_role_allows(self):
        """Contract 2 still holds under a revoke: exactly 403."""
        user = make_user('api_revoke', 'accounts')
        self.auth(user)
        self.assertEqual(self.client.get('/api/payments/').status_code,
                         status.HTTP_200_OK)

        UserPermission.objects.create(
            user=user, capability='payments.view', effect=UserPermission.REVOKE)
        self.auth(user)
        self.assertEqual(self.client.get('/api/payments/').status_code,
                         status.HTTP_403_FORBIDDEN)

    def test_grant_on_hr_manage_opens_the_hr_endpoint(self):
        """The HR API is gated by IsHRManagement, so hr.manage is the capability
        whose role tuple matches it — see CAPABILITY_BY_API_BASENAME."""
        user = make_user('api_hr', 'sales')
        self.auth(user)
        self.assertEqual(self.client.get('/api/employees/').status_code,
                         status.HTTP_403_FORBIDDEN)
        UserPermission.objects.create(
            user=user, capability='hr.manage', effect=UserPermission.GRANT)
        self.auth(user)
        self.assertEqual(self.client.get('/api/employees/').status_code,
                         status.HTTP_200_OK)

    def test_payment_create_stays_available_to_sales_without_payments_view(self):
        """The read/create asymmetry on one URL name must survive."""
        user = make_user('api_salescreate', 'sales')
        self.client.force_authenticate(user)
        self.assertEqual(self.client.get('/api/payments/').status_code,
                         status.HTTP_403_FORBIDDEN)
        # A POST is gated by payments.create, which sales does hold. The request
        # is expected to fail validation, not permission.
        response = self.client.post('/api/payments/', {}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class GrantCannotDefeatSeparationOfDutiesTests(TestCase):
    """A capability is not a licence to break the maker-checker rule."""

    def setUp(self):
        from datetime import date
        from decimal import Decimal

        from bookings.models import Booking
        from customers.models import Customer
        from finance.models import AccountHead
        from payments.models import Payment
        from properties.models import Plot, Project

        self.user = make_user('maker', 'sales')
        UserPermission.objects.create(
            user=self.user, capability='payments.verify',
            effect=UserPermission.GRANT)
        cash = AccountHead.objects.get(system_role='cash_default')
        customer = Customer.objects.create(
            first_name='MC', last_name='Test', phone='03001234567',
            cnic='12345-7654321-1')
        project = Project.objects.create(name='MC', location='Karachi')
        plot = Plot.objects.create(
            plot_number='MC-1', project=project, size_marla=Decimal('5'),
            price=Decimal('1000'))
        booking = Booking.objects.create(
            customer=customer, plot=plot, total_amount=Decimal('1000'),
            advance_paid=Decimal('0'), status='confirmed')
        # Created *by this same user*, which is what the rule turns on.
        self.payment = Payment.objects.create(
            booking=booking, received_into=cash, amount=Decimal('100'),
            payment_date=date.today(), payment_method='cash',
            payment_type='advance', status='pending', created_by=self.user)

    def test_granted_verifier_still_cannot_verify_their_own_payment(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse('payment_verify', args=[self.payment.pk]), follow=True)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, 'pending')
        self.assertContains(response, 'cannot verify a payment you created')

    def test_granted_verifier_can_verify_someone_elses_payment(self):
        other = make_user('other_maker', 'accounts')
        self.payment.created_by = other
        self.payment.save(update_fields=['created_by'])
        self.client.force_login(self.user)
        self.client.post(reverse('payment_verify', args=[self.payment.pk]))
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, 'verified')


class PermissionScreenTests(TestCase):
    def setUp(self):
        self.super_admin = make_user('perm_super', 'super_admin')
        self.target = make_user('perm_target', 'sales')
        self.client.force_login(self.super_admin)
        self.url = reverse('user_permissions', args=[self.target.pk])

    def _payload(self, codes):
        return {'capabilities': list(codes)}

    def test_page_renders_the_grid(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'payments.view')
        self.assertContains(response, 'Sales')

    def test_only_super_admin_can_open_it(self):
        for role in ['admin', 'management', 'accounts', 'sales', 'hr', 'staff']:
            with self.subTest(role=role):
                user = make_user(f'ps_{role}', role)
                self.client.force_login(user)
                response = self.client.get(self.url)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.url, reverse('dashboard'))

    def test_super_admin_cannot_edit_their_own_permissions(self):
        own = reverse('user_permissions', args=[self.super_admin.pk])
        response = self.client.get(own, follow=True)
        self.assertContains(response, 'cannot edit your own permissions')

    def test_super_admin_cannot_edit_another_super_admin(self):
        other = make_user('perm_super2', 'super_admin')
        response = self.client.get(
            reverse('user_permissions', args=[other.pk]), follow=True)
        self.assertContains(response, 'cannot be edited')

    def test_ticking_a_role_default_creates_no_row(self):
        """Keeping the template means staying on the template."""
        defaults = ROLE_DEFAULTS['sales']
        self.client.post(self.url, self._payload(defaults))
        self.assertEqual(UserPermission.objects.filter(user=self.target).count(), 0)

    def test_adding_a_capability_creates_one_grant_row(self):
        codes = set(ROLE_DEFAULTS['sales']) | {'payments.view'}
        self.client.post(self.url, self._payload(codes))
        row = UserPermission.objects.get(user=self.target)
        self.assertEqual(row.capability, 'payments.view')
        self.assertEqual(row.effect, UserPermission.GRANT)
        self.assertEqual(row.granted_by, self.super_admin)

    def test_removing_a_default_creates_one_revoke_row(self):
        codes = set(ROLE_DEFAULTS['sales']) - {'leads.view'}
        self.client.post(self.url, self._payload(codes))
        row = UserPermission.objects.get(user=self.target)
        self.assertEqual(row.capability, 'leads.view')
        self.assertEqual(row.effect, UserPermission.REVOKE)

    def test_returning_a_capability_to_its_default_deletes_the_row(self):
        UserPermission.objects.create(
            user=self.target, capability='payments.view',
            effect=UserPermission.GRANT)
        self.client.post(self.url, self._payload(ROLE_DEFAULTS['sales']))
        self.assertEqual(UserPermission.objects.filter(user=self.target).count(), 0)

    def test_reset_clears_every_override(self):
        UserPermission.objects.create(
            user=self.target, capability='payments.view',
            effect=UserPermission.GRANT)
        UserPermission.objects.create(
            user=self.target, capability='leads.view',
            effect=UserPermission.REVOKE)
        self.client.post(self.url, {'reset': '1'})
        self.assertEqual(UserPermission.objects.filter(user=self.target).count(), 0)

    def test_unknown_codes_in_the_post_are_dropped(self):
        codes = set(ROLE_DEFAULTS['sales']) | {'totally.invented'}
        response = self.client.post(self.url, self._payload(codes))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            UserPermission.objects.filter(capability='totally.invented').exists())

    def test_save_writes_at_most_two_audit_rows(self):
        codes = (set(ROLE_DEFAULTS['sales']) | {'payments.view', 'backup.run'}) - {'leads.view'}
        AuditLog.objects.all().delete()
        self.client.post(self.url, self._payload(codes))
        logs = AuditLog.objects.filter(model_name='UserPermission')
        self.assertEqual(logs.count(), 2)
        self.assertEqual({log.action for log in logs}, {'grant', 'revoke'})
        for log in logs:
            self.assertIsNotNone(log.ip_address)

    def test_grant_takes_effect_immediately_for_the_target(self):
        codes = set(ROLE_DEFAULTS['sales']) | {'payments.view'}
        self.client.post(self.url, self._payload(codes))
        self.client.force_login(self.target)
        self.assertEqual(self.client.get(reverse('payments')).status_code, 200)

    def test_users_list_shows_the_permissions_button_to_super_admin_only(self):
        self.assertContains(self.client.get(reverse('users')), 'Permissions')
        admin = make_user('perm_admin', 'admin')
        self.client.force_login(admin)
        self.assertNotContains(self.client.get(reverse('users')), '🔐 Permissions')
