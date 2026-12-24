"""Proves the capability registry agrees with the code that actually guards each view.

The capability layer is safe only while ``CAPABILITY_BY_URL_NAME`` maps each
guarded URL to a capability whose role tuple is *identical* to the tuple in the
decorator protecting that URL. If the two ever diverge, ``request_allows``
silently falls back to the plain role test — so access never widens, but
overrides stop applying. These tests fail the build instead of letting that
happen quietly.
"""
from django.test import TestCase
from django.urls import get_resolver

from core.capabilities import (
    ALL_CODES, BY_CODE, CAPABILITY_BY_URL_NAME, ROLE_DEFAULTS,
    UNGOVERNED_URL_NAMES,
)
from core.models import UserProfile
from core.permissions import ADMIN_ROLES


def _unwrap_gate(callback):
    """Return ``(gate_name, roles)`` stamped on a view by ``_web_gate``, or None."""
    seen = set()
    candidate = callback
    while candidate is not None and id(candidate) not in seen:
        seen.add(id(candidate))
        roles = getattr(candidate, '_erp_roles', None)
        if roles is not None:
            return getattr(candidate, '_erp_gate', '?'), tuple(roles)
        candidate = getattr(candidate, '__wrapped__', None)
    return None


def gated_urls():
    """``{url_name: (gate_name, roles)}`` for every role-decorated view.

    Walks the real URLconf rather than a hand-written list, so a newly added
    guarded view shows up here automatically.
    """
    found = {}

    def walk(patterns):
        for pattern in patterns:
            sub = getattr(pattern, 'url_patterns', None)
            if sub is not None:
                walk(sub)
                continue
            if not pattern.name:
                continue
            gate = _unwrap_gate(pattern.callback)
            if gate is not None:
                found[pattern.name] = gate

    walk(get_resolver().url_patterns)
    return found


class CapabilityRegistryTests(TestCase):
    def test_every_mapped_url_matches_its_decorator_role_tuple(self):
        """A mapping whose roles differ from the decorator would silently
        disable overrides for that view."""
        mismatches = []
        for name, (gate, roles) in gated_urls().items():
            code = CAPABILITY_BY_URL_NAME.get(name)
            if code is None:
                continue
            spec = BY_CODE.get(code)
            if spec is None:
                mismatches.append(f'{name}: unknown capability "{code}"')
                continue
            if tuple(spec.roles) != tuple(roles):
                mismatches.append(
                    f'{name} (@{gate}): decorator allows {sorted(roles)} but '
                    f'capability "{code}" is defined for {sorted(spec.roles)}')
        self.assertEqual(mismatches, [], '\n'.join([''] + mismatches))

    def test_every_gated_url_has_a_capability(self):
        """Fails loudly when a new guarded view ships without a capability."""
        unmapped = sorted(
            f'{name} (@{gate}, roles={sorted(roles)})'
            for name, (gate, roles) in gated_urls().items()
            if name not in CAPABILITY_BY_URL_NAME
            and name not in UNGOVERNED_URL_NAMES)
        self.assertEqual(
            unmapped, [],
            'Add these URL names to core.capabilities.CAPABILITY_BY_URL_NAME '
            '(or to UNGOVERNED_URL_NAMES if they must stay super-admin only):\n'
            + '\n'.join(unmapped))

    def test_ungoverned_routes_stay_admin_tier_or_narrower(self):
        """An ungoverned route must still be gated, and never below admin tier.

        These routes are outside the capability system, so no grant can reach
        them — which also means nothing but this test stops one quietly widening.

        ``payment_edit`` is intentionally `@admin_or_above`: it serves two
        operations. Amending a payment that is *currently* posted is super-admin
        only, enforced in the view body (see
        ``payments.views_workflow.payment_edit_view`` and the test
        ``AdminBouncedEditTests.test_admin_cannot_amend_a_live_payment``), while
        correcting a bounced/rejected payment — which has no live ledger
        exposure — is open to admin, matching the gate that can bounce or reject
        it in the first place.
        """
        gates = gated_urls()
        for name in UNGOVERNED_URL_NAMES:
            with self.subTest(url=name):
                self.assertIn(name, gates, f'{name} is not role-gated at all')
                _gate, roles = gates[name]
                self.assertTrue(
                    set(roles) <= set(ADMIN_ROLES),
                    f'{name} allows {sorted(roles)}, which is wider than '
                    f'{sorted(ADMIN_ROLES)}; an ungoverned route must stay '
                    f'admin tier or narrower.')

    def test_ungoverned_routes_are_not_also_mapped(self):
        overlap = UNGOVERNED_URL_NAMES & set(CAPABILITY_BY_URL_NAME)
        self.assertEqual(overlap, set())

    def test_every_mapped_capability_code_exists(self):
        unknown = sorted({code for code in CAPABILITY_BY_URL_NAME.values()
                          if code not in ALL_CODES})
        self.assertEqual(unknown, [])

    def test_capability_codes_are_unique(self):
        from core.capabilities import CAPABILITIES
        codes = [cap.code for cap in CAPABILITIES]
        self.assertEqual(len(codes), len(set(codes)))

    def test_permissions_manage_is_not_a_capability(self):
        """Managing permissions must never be grantable, or a granted admin
        could escalate themselves to super-admin powers."""
        for code in ALL_CODES:
            self.assertNotIn('permission', code)


#: Router basenames whose writes are deliberately not capability-governed.
#: Keep this list short and reasoned — each entry is a revoke that will not
#: bind on the API.
UNGOVERNED_API_BASENAMES = frozenset({
    # No agent write capability exists; the web offers only `agents.view`.
    'agent',
})


class ApiWriteCapabilityTests(TestCase):
    """Every writable API endpoint declares the capability a revoke should close.

    The web half is covered by ``test_every_gated_url_has_a_capability``. This
    is its API twin: without it, a viewset added later silently ships with the
    old behaviour, where a super-admin's revoke closed the web page and left the
    endpoint open — the exact defect ``api_write_allows`` was added to fix.
    """

    @staticmethod
    def _writable_basenames():
        from api.urls import router
        found = set()
        for _prefix, viewset, basename in router.registry:
            if any(hasattr(viewset, verb)
                   for verb in ('create', 'update', 'partial_update', 'destroy')):
                found.add(basename)
        return found

    def test_every_writable_viewset_has_a_write_capability(self):
        from core.capabilities import API_WRITE_CAPABILITY_BY_BASENAME
        missing = sorted(self._writable_basenames()
                         - set(API_WRITE_CAPABILITY_BY_BASENAME)
                         - UNGOVERNED_API_BASENAMES)
        self.assertEqual(
            missing, [],
            'Add these router basenames to '
            'core.capabilities.API_WRITE_CAPABILITY_BY_BASENAME, or to '
            'UNGOVERNED_API_BASENAMES with a reason:\n' + '\n'.join(missing))

    def test_write_capability_codes_exist(self):
        from core.capabilities import API_WRITE_CAPABILITY_BY_BASENAME
        unknown = sorted({
            code
            for pair in API_WRITE_CAPABILITY_BY_BASENAME.values()
            for code in pair
            if code is not None and code not in ALL_CODES})
        self.assertEqual(unknown, [])

    def test_the_write_map_has_no_stale_basenames(self):
        """A renamed or removed viewset must not leave a dead mapping behind."""
        from core.capabilities import API_WRITE_CAPABILITY_BY_BASENAME
        stale = sorted(set(API_WRITE_CAPABILITY_BY_BASENAME)
                       - self._writable_basenames())
        self.assertEqual(stale, [])


class RoleDefaultsTests(TestCase):
    """Independent check of the derived defaults against the documented matrix."""

    def test_every_role_has_defaults(self):
        for role, _label in UserProfile.ROLE_CHOICES:
            self.assertIn(role, ROLE_DEFAULTS, role)

    def test_super_admin_and_admin_hold_the_broadest_sets(self):
        for role in ('super_admin', 'admin'):
            caps = ROLE_DEFAULTS[role]
            for code in ('users.manage', 'backup.run', 'settings.manage',
                         'payments.verify', 'vouchers.delete', 'refunds.approve'):
                self.assertIn(code, caps, f'{role} should hold {code}')

    def test_management_is_excluded_from_admin_only_capabilities(self):
        caps = ROLE_DEFAULTS['management']
        for code in ('users.manage', 'backup.run', 'settings.manage',
                     'payments.verify', 'payments.reject', 'refunds.approve',
                     'vouchers.delete', 'notifications.view_all'):
            self.assertNotIn(code, caps, f'management must not hold {code}')
        # But it does hold the management-tier ones.
        for code in ('bookings.view', 'customers.view', 'vouchers.post',
                     'office_expenses.approve', 'refunds.process', 'records.delete'):
            self.assertIn(code, caps, f'management should hold {code}')

    def test_accounts_verifies_payments_but_cannot_post_vouchers(self):
        caps = ROLE_DEFAULTS['accounts']
        self.assertIn('payments.verify', caps)
        self.assertIn('payments.view', caps)
        self.assertNotIn('vouchers.post', caps)
        # Company-expense approval is management-tier. (This assertion used to
        # name `expenses.approve`; that code was renamed to
        # `office_expenses.approve` because it only ever guarded the
        # finance_office_expense_* routes, and the old name is now used by the
        # *project* expense approval it was being confused with.)
        self.assertNotIn('office_expenses.approve', caps)
        self.assertNotIn('customers.view', caps)
        self.assertNotIn('users.manage', caps)

    def test_the_two_expense_approval_surfaces_differ_by_design_of_the_code(self):
        """Documents an inconsistency the rename made visible.

        Approving a **company/office** expense is management-tier, but
        approving a **project** expense is open to `accounts` as well — the two
        decorators have always differed. Splitting the capabilities did not
        create this; it just gave the two surfaces separate names so the
        difference is statable. Worth a product decision, but not one to make
        silently inside a refactor, so the current behaviour is pinned here.
        """
        accounts = ROLE_DEFAULTS['accounts']
        self.assertIn('expenses.approve', accounts,
                      'project-expense approval is FINANCE_ROLES today')
        self.assertNotIn('office_expenses.approve', accounts,
                         'company-expense approval is MANAGEMENT_ROLES today')

    def test_sales_can_record_a_payment_but_not_view_payments(self):
        caps = ROLE_DEFAULTS['sales']
        self.assertIn('payments.create', caps)
        self.assertNotIn('payments.view', caps)
        self.assertIn('leads.view', caps)
        self.assertIn('properties.view', caps)
        self.assertNotIn('customers.view', caps)
        self.assertNotIn('bookings.view', caps)

    def test_hr_holds_hr_and_nothing_financial(self):
        caps = ROLE_DEFAULTS['hr']
        self.assertIn('hr.manage', caps)
        self.assertIn('hr.view', caps)
        self.assertIn('ai.hr', caps)
        self.assertNotIn('payments.view', caps)
        self.assertNotIn('ledger.view', caps)
        self.assertNotIn('leads.view', caps)

    def test_staff_holds_base_view_only(self):
        caps = ROLE_DEFAULTS['staff']
        self.assertIn('dashboard.view', caps)
        self.assertIn('properties.view', caps)
        self.assertIn('milestones.view', caps)
        self.assertIn('agents.view', caps)
        self.assertIn('ai.view', caps)
        self.assertNotIn('payments.view', caps)
        self.assertNotIn('customers.view', caps)
        self.assertNotIn('bookings.view', caps)
        self.assertNotIn('hr.view', caps)

    def test_project_manager_holds_properties_and_milestones_only(self):
        caps = ROLE_DEFAULTS['project_manager']
        self.assertEqual(
            caps,
            frozenset({'dashboard.view', 'profile.view',
                       'properties.view', 'milestones.view'}))

    def test_contractor_holds_milestones_only(self):
        caps = ROLE_DEFAULTS['contractor']
        self.assertEqual(
            caps,
            frozenset({'dashboard.view', 'profile.view', 'milestones.view'}))

    def test_no_profile_means_no_capabilities(self):
        from django.contrib.auth.models import User

        from core.capabilities import effective_capabilities
        user = User.objects.create_user('noprofile', 'np@example.com', 'pass12345')
        self.assertEqual(effective_capabilities(user), frozenset())

    def test_superuser_holds_everything(self):
        from django.contrib.auth.models import User

        from core.capabilities import effective_capabilities
        root = User.objects.create_superuser('root2', 'r2@example.com', 'pass12345')
        self.assertEqual(effective_capabilities(root), ALL_CODES)
