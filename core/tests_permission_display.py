"""The permissions screen speaks to staff, and says nothing it shouldn't.

The screen was built for developers: it printed permission codes, mixed nine
different access words, said "Role default: on/off", and hard-coded "Sales" in
its reset button. Its readers are sales staff, accountants and HR staff.

**None of that rewrite may move a single permission.** The first test class
below is the one that matters: it pins every role's effective capability set
against a recorded baseline, so a display change that quietly alters access
fails the build rather than reaching a customer's ledger.
"""
import json
import re

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.capabilities import (
    ALL_CODES, CAUTIONS, DELETIONS_ARE_AUDIT_LOGGED, DISPLAY,
    DISPLAY_GROUP_ORDER, LADDER, MAKER_CHECKER_AREAS, ROLE_DEFAULTS,
    VIEW_DEPENDENCY, display_for, effective_capabilities,
)
from core.models import UserPermission, UserProfile

#: Effective capability counts per role, recorded from the code as it stood
#: BEFORE the screen was rewritten. Any change here means access moved.
BASELINE_COUNTS = {
    'super_admin': 61, 'admin': 61, 'management': 53, 'accounts': 39,
    'sales': 10, 'hr': 11, 'project_manager': 4, 'contractor': 3, 'staff': 6,
}


def make_user(username, role):
    user = User.objects.create_user(username, f'{username}@example.com', 'pw-123456')
    UserProfile.objects.create(user=user, role=role)
    return user


class AccessIsUnchangedTests(TestCase):
    """The rewrite is presentation only — prove it."""

    def test_every_role_resolves_to_the_same_capabilities_as_before(self):
        drifted = []
        for role, expected in BASELINE_COUNTS.items():
            user = make_user(f'baseline_{role}', role)
            actual = len(effective_capabilities(user))
            if actual != expected:
                drifted.append(f'{role}: was {expected} capabilities, now {actual}')
        self.assertEqual(
            drifted, [],
            'The display rewrite changed real access:\n' + '\n'.join(drifted))

    def test_role_defaults_still_derive_from_the_role_tuples(self):
        """`ROLE_DEFAULTS` must stay derived, never a hand-written copy."""
        from core.capabilities import CAPABILITIES
        for role in BASELINE_COUNTS:
            expected = {c.code for c in CAPABILITIES if role in c.roles}
            self.assertEqual(set(ROLE_DEFAULTS[role]), expected, f'role {role}')

    def test_a_grant_and_a_revoke_still_resolve_the_same_way(self):
        user = make_user('baseline_override', 'sales')
        before = set(effective_capabilities(user))
        UserPermission.objects.create(
            user=user, capability='payments.view', effect=UserPermission.GRANT)
        UserPermission.objects.create(
            user=user, capability='leads.view', effect=UserPermission.REVOKE)
        after = set(effective_capabilities(User.objects.get(pk=user.pk)))
        self.assertEqual(after, (before | {'payments.view'}) - {'leads.view'})


class DisplayTableTests(TestCase):
    """Section 1, 3 and 4 of the brief, checked against the registry."""

    def test_every_capability_has_a_plain_label(self):
        missing = sorted(ALL_CODES - set(DISPLAY))
        self.assertEqual(
            missing, [],
            'These capabilities would render with a developer label:\n'
            + '\n'.join(missing))

    def test_no_display_entry_is_a_dead_code(self):
        self.assertEqual(sorted(set(DISPLAY) - ALL_CODES), [])

    def test_every_level_is_on_the_ladder(self):
        bad = sorted({level for _, _, level in DISPLAY.values()} - set(LADDER))
        self.assertEqual(bad, [], f'levels outside the ladder: {bad}')

    def test_every_group_is_in_the_display_order(self):
        bad = sorted({group for _, group, _ in DISPLAY.values()}
                     - set(DISPLAY_GROUP_ORDER))
        self.assertEqual(bad, [])

    def test_run_is_only_used_for_backup(self):
        """The brief restricts Run to backup/restore."""
        runs = sorted(c for c, (_, _, lvl) in DISPLAY.items() if lvl == 'Run')
        self.assertEqual(runs, ['backup.run'])

    def test_labels_are_plain_english_not_codes(self):
        for code, (label, _, _) in DISPLAY.items():
            self.assertNotIn('.', label.rstrip('.'), f'{code} label looks like a code')
            self.assertFalse(label.islower(), f'{code} label is not a sentence')

    def test_dependency_targets_are_view_capabilities(self):
        for code, (view_code, area) in VIEW_DEPENDENCY.items():
            self.assertIn(code, ALL_CODES)
            self.assertIn(view_code, ALL_CODES)
            self.assertEqual(DISPLAY[view_code][2], 'View',
                             f'{code} depends on {view_code}, which is not a View row')
            self.assertTrue(area, f'{code} has no area name for its warning')

    def test_a_higher_level_never_lacks_a_view_partner(self):
        """Any Create/Edit/Approve/Delete row whose area HAS a View row must pair."""
        unpaired = []
        for code, (_, _, level) in DISPLAY.items():
            if level in ('View', 'Run') or code in VIEW_DEPENDENCY:
                continue
            module = code.split('.', 1)[0]
            if f'{module}.view' in ALL_CODES:
                unpaired.append(code)
        self.assertEqual(sorted(unpaired), [],
                         f'these higher levels have a View row but no pairing: {unpaired}')

    def test_records_delete_is_the_documented_unpaired_switch(self):
        """It spans customers, bookings, plots and projects, so it pairs with none.

        Pinned so that if a `records.view` ever appears, somebody has to decide
        deliberately whether to pair them rather than leaving it dangling.
        """
        self.assertNotIn('records.delete', VIEW_DEPENDENCY)
        self.assertNotIn('records.view', ALL_CODES)


class CautionTests(TestCase):
    """Section 6 — each warning must be attached to the right switches."""

    def test_money_warning_covers_exactly_the_money_movers(self):
        money = sorted(c for c, (kind, _) in CAUTIONS.items() if kind == 'money')
        self.assertEqual(money, sorted([
            'expenses.approve', 'hr.payroll_pay', 'office_expenses.approve',
            'project_costs.approve', 'refunds.process',
        ]))

    def test_delete_warning_covers_exactly_the_delete_switches(self):
        deletes = sorted(c for c, (kind, _) in CAUTIONS.items() if kind == 'delete')
        ladder_deletes = sorted(c for c, (_, _, lvl) in DISPLAY.items() if lvl == 'Delete')
        self.assertEqual(deletes, ladder_deletes)

    def test_reverse_warning_is_only_on_payment_reversal(self):
        self.assertEqual(
            sorted(c for c, (kind, _) in CAUTIONS.items() if kind == 'reverse'),
            ['payments.reject'])

    def test_ai_hr_warning_is_only_on_ai_hr(self):
        self.assertEqual(
            sorted(c for c, (kind, _) in CAUTIONS.items() if kind == 'hr'), ['ai.hr'])

    def test_payments_are_not_in_the_maker_checker_list(self):
        """`payment_verify_view` already refuses to let the recorder verify.

        Warning the user that "the same person can create and approve payments"
        would be false, and a false warning cheapens the five true ones.
        """
        areas = [area for area, _, _ in MAKER_CHECKER_AREAS]
        self.assertNotIn('payments', areas)
        self.assertEqual(sorted(areas), [
            'company expenses', 'expenses', 'project costs', 'refunds', 'vouchers'])

    def test_maker_checker_codes_all_exist(self):
        for area, makers, checkers in MAKER_CHECKER_AREAS:
            for code in list(makers) + list(checkers):
                self.assertIn(code, ALL_CODES, f'{area}: unknown code {code}')

    def test_deletions_really_are_logged(self):
        """The delete caution claims deletions are audit-logged — verify it.

        If a future refactor drops the AuditLog write after `.delete()`, this
        fails and the claim must come out of the UI rather than mislead.
        """
        import pathlib
        source = pathlib.Path('core/views.py').read_text(encoding='utf-8', errors='replace')
        block = source[source.index('def customer_delete_view'):][:1500]
        self.assertIn('AuditLog.objects.create', block)
        self.assertTrue(DELETIONS_ARE_AUDIT_LOGGED)


class RenderedScreenTests(TestCase):
    """Section 2 and 8 — what reaches the browser."""

    def setUp(self):
        self.admin = User.objects.create_user('disp_root', 'r@example.com', 'pw-123456')
        UserProfile.objects.create(user=self.admin, role='super_admin')
        self.target = make_user('disp_target', 'sales')
        self.client.force_login(self.admin)
        self.url = reverse('user_permissions', args=[self.target.pk])

    def body(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        return response.content.decode('utf-8', errors='replace')

    def visible_text(self, html):
        """Strip scripts and tags — what a reader actually sees."""
        html = re.sub(r'<script.*?</script>', '', html, flags=re.S)
        return re.sub(r'<[^>]+>', ' ', html)

    def test_no_permission_code_is_visible(self):
        text = self.visible_text(self.body())
        showing = sorted(code for code in ALL_CODES if code in text)
        self.assertEqual(
            showing, [],
            'These permission codes are visible to the user:\n' + '\n'.join(showing))

    def test_no_role_default_text(self):
        text = self.visible_text(self.body())
        self.assertNotIn('Role default', text)

    def test_no_hard_coded_sales(self):
        """The reset button must name no role, and never 'Sales' for an accountant."""
        accountant = make_user('disp_accounts', 'accounts')
        response = self.client.get(reverse('user_permissions', args=[accountant.pk]))
        text = self.visible_text(response.content.decode('utf-8', errors='replace'))
        self.assertIn('Reset to default', text)
        self.assertNotIn('Reset to Sales', text)

    def test_header_names_the_person_and_their_role(self):
        text = self.visible_text(self.body())
        self.assertIn('Editing permissions for', text)
        self.assertIn('disp_target', text)
        self.assertIn('Sales', text)

    def test_every_level_shown_is_a_ladder_word(self):
        html = self.body()
        shown = set(re.findall(r'class="badge badge-secondary level-badge">([^<]+)<', html))
        self.assertTrue(shown, 'no access levels rendered at all')
        self.assertEqual(shown - set(LADDER), set())

    def test_old_level_words_are_gone(self):
        text = self.visible_text(self.body())
        for retired in ('Read-only', 'Read (all)', 'Create / edit', 'Authorise', 'No access'):
            self.assertNotIn(retired, text, f'retired level word still shown: {retired}')

    def test_every_capability_has_a_switch(self):
        html = self.body()
        rendered = set(re.findall(r'name="capabilities" value="([^"]+)"', html))
        self.assertEqual(ALL_CODES - rendered, set(), 'some permissions are not on screen')

    def test_plain_labels_are_used(self):
        text = self.visible_text(self.body())
        for code in ('bookings.create', 'refunds.process', 'ai.hr'):
            self.assertIn(DISPLAY[code][0], text)

    def test_administrator_section_carries_its_note(self):
        text = self.visible_text(self.body())
        self.assertIn('Only the company owner or administrator should have these.', text)

    def test_dependency_data_reaches_the_browser(self):
        html = self.body()
        payload = re.search(
            r'id="permDependencies" type="application/json">(.*?)</script>', html, re.S)
        self.assertIsNotNone(payload, 'dependency data missing')
        data = json.loads(payload.group(1))
        self.assertEqual(data['bookings.create']['view'], 'bookings.view')
        self.assertEqual(data['bookings.create']['area'], 'bookings')

    def test_maker_checker_data_excludes_payments(self):
        html = self.body()
        payload = re.search(
            r'id="permMakerChecker" type="application/json">(.*?)</script>', html, re.S)
        areas = [pair['area'] for pair in json.loads(payload.group(1))]
        self.assertNotIn('payments', areas)

    def warning_style(self, html, code):
        """The style attribute of a row's needs-view warning div."""
        row = re.search(r'<tr data-code="%s".*?</tr>' % re.escape(code), html, re.S)
        self.assertIsNotNone(row, f'no row rendered for {code}')
        div = re.search(r'<div class="perm-needs-view"[^>]*style="([^"]*)"', row.group(0))
        self.assertIsNotNone(div, f'no needs-view warning in the {code} row')
        return div.group(1)

    def test_needs_view_warning_shows_for_a_real_mismatch(self):
        """Grant a create without its view and the warning must be visible."""
        UserPermission.objects.create(
            user=self.target, capability='payments.create',
            effect=UserPermission.GRANT)
        self.assertNotIn('display:none', self.warning_style(self.body(), 'payments.create'))

    def test_needs_view_warning_hidden_when_view_is_on(self):
        for code in ('payments.create', 'payments.view'):
            UserPermission.objects.create(
                user=self.target, capability=code, effect=UserPermission.GRANT)
        self.assertIn('display:none', self.warning_style(self.body(), 'payments.create'))

    def test_saving_is_unchanged(self):
        """The save branch was not touched; prove it still stores an override."""
        response = self.client.post(self.url, {'capabilities': ['payments.view']})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(UserPermission.objects.filter(
            user=self.target, capability='payments.view',
            effect=UserPermission.GRANT).exists())

    def test_reset_still_clears_overrides(self):
        UserPermission.objects.create(
            user=self.target, capability='payments.view', effect=UserPermission.GRANT)
        self.client.post(self.url, {'reset': '1'})
        self.assertFalse(UserPermission.objects.filter(user=self.target).exists())

    def test_a_prerequisite_sorts_above_the_rows_that_need_it(self):
        """Two rows can share a level and still depend on one another.

        "See everyone's notifications" needs "See their own notifications" and
        both are View, so alphabetical order alone put the dependent first —
        which made "turn everything off" impossible from the top down, because
        the guard kept re-checking the prerequisite.
        """
        html = self.body()
        order = re.findall(r'<tr data-code="([^"]+)"', html)
        for code, (view_code, _) in VIEW_DEPENDENCY.items():
            self.assertLess(
                order.index(view_code), order.index(code),
                f'{view_code} must be listed above {code}, which depends on it')
