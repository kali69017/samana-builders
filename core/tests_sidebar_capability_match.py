"""A sidebar link appears exactly when its own route is reachable.

Regression cover for finding **F17**. The whole Finance section hung off
`can_view_payments`, while the pages inside it are governed by other
capabilities — `installments.view` for the two installment pages,
`refunds.view` for refunds, `ledger.view` for the trial balance. Both
directions were wrong:

* granting `installments.view` opened the page but rendered **no link**, so the
  grant was undiscoverable;
* granting `payments.view` rendered links to pages that then **refused** the
  user and bounced them to the dashboard.

Neither was a security hole — the route gate is authoritative, and the stricter
of the two always won for access — but it undermines the point of a
per-user grant system. These tests assert the invariant directly: **link
rendered ⇔ route reachable**, driven through real `UserPermission` grants.
"""
import re

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.capabilities import ROLE_DEFAULTS
from core.models import UserPermission, UserProfile

#: sidebar href → the capability that governs that route
GOVERNED = {
    '/installment-plans/': 'installments.view',
    '/installment-plan-templates/': 'installments.view',
    '/refunds/': 'refunds.view',
    '/finance/trial-balance/': 'ledger.view',
    '/payments/': 'payments.view',
    # The Main section had the same fault in a different form: these links were
    # gated by *role-name exclusion* (`user_role != 'project_manager' and ...`)
    # rather than by capability, so a sales user saw Customers and Bookings
    # links to pages that then refused them. Properties genuinely does admit
    # sales, which is why only two of the three lied.
    '/customers/': 'customers.view',
    '/bookings/': 'bookings.view',
    '/properties/': 'properties.view',
}


class SidebarCapabilityMatchTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            'nav_target', 'nav@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='sales')
        self.defaults = set(ROLE_DEFAULTS.get('sales', ()))

    def grant(self, *capabilities):
        UserPermission.objects.filter(user=self.user).delete()
        # dict.fromkeys dedupes while keeping order: two sidebar entries can
        # share one capability, and (user, capability) is unique.
        for code in dict.fromkeys(capabilities):
            if code not in self.defaults:
                UserPermission.objects.create(
                    user=self.user, capability=code, effect=UserPermission.GRANT)

    def nav(self):
        self.client.force_login(self.user)
        html = self.client.get(reverse('dashboard')).content.decode(
            'utf-8', 'replace')
        match = re.search(r'<nav class="sidebar-nav">(.*?)</nav>', html, re.S)
        return match.group(1) if match else ''

    def observe(self, url):
        """(link rendered, route reachable) for one sidebar entry."""
        linked = f'href="{url}"' in self.nav()
        self.client.force_login(self.user)
        reachable = self.client.get(url).status_code == 200
        return linked, reachable

    def not_default(self):
        """URLs whose capability sales do NOT hold by default.

        `properties.view` *is* a sales default (PROPERTY_VIEW_ROLES includes
        sales), so Properties is legitimately linked and reachable with no
        grants at all — it must be excluded from the negative assertions.
        """
        return {u: c for u, c in GOVERNED.items() if c not in self.defaults}

    def test_baseline_sales_sees_only_what_their_role_grants(self):
        self.grant()
        for url in self.not_default():
            with self.subTest(url=url):
                self.assertEqual(self.observe(url), (False, False))
        for url, capability in GOVERNED.items():
            if capability in self.defaults:
                with self.subTest(url=url, note='role default'):
                    self.assertEqual(self.observe(url), (True, True))

    def test_granting_a_capability_reveals_its_link_and_opens_its_route(self):
        for url, capability in GOVERNED.items():
            with self.subTest(url=url, capability=capability):
                self.grant(capability)
                linked, reachable = self.observe(url)
                self.assertTrue(reachable, f'{capability} must open {url}')
                self.assertTrue(
                    linked,
                    f'{capability} opens {url} but renders no link — the user '
                    f'cannot discover a page they have been granted')

    def test_granting_payments_view_does_not_advertise_other_pages(self):
        """The reverse direction: a link to a page that would refuse them."""
        self.grant('payments.view')
        for url, capability in self.not_default().items():
            if capability == 'payments.view':
                continue
            with self.subTest(url=url):
                linked, reachable = self.observe(url)
                self.assertFalse(
                    linked,
                    f'{url} is linked on the strength of payments.view but is '
                    f'governed by {capability}')
                self.assertFalse(reachable)

    def test_link_and_route_always_agree(self):
        """The invariant, across a few representative grant combinations."""
        combos = [
            (),
            ('installments.view',),
            ('payments.view',),
            ('refunds.view',),
            ('ledger.view',),
            ('payments.view', 'installments.view'),
            tuple(GOVERNED.values()),
        ]
        for combo in combos:
            self.grant(*combo)
            for url in GOVERNED:
                with self.subTest(granted=combo, url=url):
                    linked, reachable = self.observe(url)
                    self.assertEqual(
                        linked, reachable,
                        f'granted={combo}: {url} linked={linked} but '
                        f'reachable={reachable}')
