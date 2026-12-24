"""A revoked capability closes the REST API, not just the web page.

The per-user permission screen has always bound on the web: ``request_allows``
resolves the capability from the URL name and decides on the user's effective
set. On the API it silently did not. Every DRF permission class passes a
*different* role tuple for writes than for reads — ``IsPaymentsRead`` reads on
``PAYMENTS_ACCESS_ROLES`` and writes on ``ADMIN_ROLES`` — and ``request_allows``
only consults capabilities when the tuple it was handed matches the capability's
exactly. On a write it never did, so the gate degraded to the plain role test
and the revoke was ignored.

Concretely: a super-admin revoked "Record a payment" from an accounts user, the
web form closed, and ``POST /api/payments/`` kept returning 201.

``core.permissions.api_write_allows`` closes that. The rule is narrow on
purpose — **an explicit revoke denies, and nothing else changes** — so the tests
below come in pairs: the revoke must bite, and everything around it must not
move. ``api.tests_api_permission_matrix`` holds the other end, pinning all 765
endpoint/role defaults.
"""
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from core.models import UserPermission, UserProfile

#: ``(label, role, endpoint, write capability)`` — one per permission class, so
#: every class that was rewired has at least one endpoint proving it.
REVOKE_CASES = [
    ('payments', 'accounts', 'payments', 'payments.create'),
    ('refunds', 'accounts', 'refunds', 'refunds.manage'),
    ('company expenses', 'accounts', 'office-expenses', 'office_expenses.manage'),
    ('vouchers', 'accounts', 'vouchers', 'vouchers.manage'),
    ('users', 'admin', 'users', 'users.manage'),
    ('customers', 'admin', 'customers', 'customers.manage'),
    ('leads', 'admin', 'leads', 'leads.manage'),
    ('HR departments', 'hr', 'departments', 'hr.manage'),
    ('projects', 'management', 'projects', 'properties.manage'),
    ('bookings', 'sales', 'bookings', 'bookings.create'),
]


def make_user(username, role):
    user = User.objects.create_user(username, f'{username}@example.com', 'probe-pass-123')
    UserProfile.objects.create(user=user, role=role)
    return user


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@override_settings(SECURE_SSL_REDIRECT=False)
class RevokeClosesTheApiTests(TestCase):
    """The hole itself: each revoke must turn a reachable POST into a 403."""

    def test_each_revoke_closes_its_endpoint(self):
        failures = []
        for label, role, endpoint, capability in REVOKE_CASES:
            user = make_user(f'rv_{endpoint.replace("-", "_")}', role)
            url = f'/api/{endpoint}/'

            before = client_for(user).post(url, {}, format='json').status_code
            if before == 403:
                failures.append(
                    f'{label}: {role} could not POST {url} even before the '
                    f'revoke (got 403) — the case proves nothing as written')
                continue

            UserPermission.objects.create(
                user=user, capability=capability, effect=UserPermission.REVOKE)
            after = client_for(User.objects.get(pk=user.pk)).post(
                url, {}, format='json').status_code
            if after != 403:
                failures.append(
                    f'{label}: revoking {capability} left POST {url} open '
                    f'(was {before}, now {after})')
        self.assertEqual(failures, [], '\n'.join([''] + failures))

    def test_a_revoke_also_closes_delete(self):
        """The modify half of the pair, not just create."""
        user = make_user('rv_delete', 'management')
        UserPermission.objects.create(
            user=user, capability='properties.manage',
            effect=UserPermission.REVOKE)
        response = client_for(user).delete('/api/projects/999999/')
        self.assertEqual(response.status_code, 403)


@override_settings(SECURE_SSL_REDIRECT=False)
class RevokeStaysNarrowTests(TestCase):
    """Everything the revoke must *not* do."""

    def test_revoking_a_write_leaves_reads_alone(self):
        """"Stop them creating payments" must not blind them to the list."""
        user = make_user('narrow_read', 'accounts')
        self.assertEqual(client_for(user).get('/api/payments/').status_code, 200)

        UserPermission.objects.create(
            user=user, capability='payments.create',
            effect=UserPermission.REVOKE)
        fresh = User.objects.get(pk=user.pk)
        self.assertEqual(client_for(fresh).get('/api/payments/').status_code, 200)
        self.assertEqual(
            client_for(fresh).post('/api/payments/', {}, format='json').status_code,
            403)

    def test_revoking_create_does_not_touch_a_custom_action(self):
        """A custom action carries its own gate; the basename is shared, the gate is not.

        Both `/api/office-expenses/` and `/api/office-expenses/<pk>/approve/`
        strip to the basename `officeexpense`, so resolving the write capability
        from the URL alone would have applied `office_expenses.manage` to an
        approval. It is keyed on `view.action` instead, and this pins that.

        `management` rather than `accounts` because `approve` is the checker
        half of maker-checker and `IsApprover` excludes the maker; the point
        here is only that the *create* revoke does not reach it.
        """
        user = make_user('narrow_action', 'management')
        UserPermission.objects.create(
            user=user, capability='office_expenses.manage',
            effect=UserPermission.REVOKE)
        response = client_for(user).post(
            '/api/office-expenses/999999/approve/', {}, format='json')
        # 404 — past the permission layer, no such row. A 403 would mean the
        # create revoke leaked onto the action.
        self.assertEqual(response.status_code, 404)

    def test_a_grant_does_not_widen_the_api(self):
        """Grants widen on the web only — here the role floor still governs.

        `properties.manage` is a `MANAGEMENT_ROLES` capability and the project
        write tuple is the same, but honouring grants on the API would move
        default access on the endpoints where those two diverge, so the rule is
        uniform: the API never widens.
        """
        user = make_user('narrow_grant', 'sales')
        UserPermission.objects.create(
            user=user, capability='properties.manage',
            effect=UserPermission.GRANT)
        self.assertEqual(
            client_for(user).post('/api/projects/', {}, format='json').status_code,
            403)

    def test_an_unrelated_revoke_does_not_close_the_endpoint(self):
        user = make_user('narrow_unrelated', 'accounts')
        UserPermission.objects.create(
            user=user, capability='leads.manage', effect=UserPermission.REVOKE)
        self.assertNotEqual(
            client_for(user).post('/api/payments/', {}, format='json').status_code,
            403)

    def test_a_superuser_ignores_revokes(self):
        """Consistent with every other gate: a Django superuser bypasses."""
        root = User.objects.create_superuser('narrow_root', 'root@example.com',
                                             'probe-pass-123')
        UserPermission.objects.create(
            user=root, capability='payments.create',
            effect=UserPermission.REVOKE)
        self.assertNotEqual(
            client_for(root).post('/api/payments/', {}, format='json').status_code,
            403)


@override_settings(SECURE_SSL_REDIRECT=False)
class WebAndApiAgreeTests(TestCase):
    """The point of the change: one revoke, both surfaces."""

    def test_one_revoke_closes_the_web_form_and_the_api(self):
        user = make_user('parity_user', 'accounts')
        UserPermission.objects.create(
            user=user, capability='payments.create',
            effect=UserPermission.REVOKE)

        web = self.client
        web.force_login(User.objects.get(pk=user.pk))
        web_response = web.get(reverse('payment_create'))
        self.assertEqual(web_response.status_code, 302,
                         'web payment form should redirect after the revoke')

        api = client_for(User.objects.get(pk=user.pk))
        self.assertEqual(
            api.post('/api/payments/', {}, format='json').status_code, 403)
