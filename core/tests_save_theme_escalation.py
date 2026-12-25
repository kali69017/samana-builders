"""Saving a theme must not mint a role (privilege escalation).

Found by the Playwright sweep. The smallest, most-exploitable hole in the
codebase, and nothing in the 2,100-test suite covered it.

`save_theme_view` did:

    profile, _ = UserProfile.objects.get_or_create(user=request.user)

and `UserProfile.role` is `CharField(..., default='sales')`. A portal customer
has **no** `UserProfile` by design — that is exactly how
`core.permissions.get_user_role` keeps them out of staff endpoints. So the act
of saving a UI preference created one, with the default role, and the customer
became `sales`.

Reproduced end-to-end:

    GET  /api/bookings/                      -> 403
    POST /api/save-theme/ {"theme": "..."}   -> 200
    profile.role                             -> "sales"
    GET  /api/bookings/                      -> 200   (every customer's name,
                                                        plot, total and balance)

One unauthenticated-looking preference POST, no CSRF trickery, no admin
involvement. It is the same escalation class as F1/F2 (role self-assignment via
the profile form and the API serializer), left open on a side door that nobody
thought of as a privilege surface because it only stores a colour.

The fix UPDATEs an existing profile and never creates one. There is no safe
role to create here — every member of `ROLE_CHOICES` grants something — so the
answer is not to create. A user with no profile has no theme preference to
store, and `erp_context` already falls back to the default theme.
"""
import json

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.models import UserProfile
from customers.models import Customer


class PortalCustomerCannotMintARoleTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('theme_portal', 'p@example.com', 'pass12345')
        Customer.objects.create(
            first_name='Theme', last_name='Portal', cnic='88101-8810101-1',
            phone='03008810101', user=self.user)
        # Portal customers have no UserProfile — the seed fixtures delete it
        # deliberately, and that absence IS the access control.
        UserProfile.objects.filter(user=self.user).delete()
        self.client.force_login(self.user)

    def post_theme(self, theme='modern-green'):
        return self.client.post(
            reverse('save_theme'), json.dumps({'theme': theme}),
            content_type='application/json')

    def test_no_profile_is_created(self):
        """The regression, stated at its root."""
        self.post_theme()
        self.assertFalse(
            UserProfile.objects.filter(user=self.user).exists(),
            'saving a theme created a UserProfile, which grants a role')

    def test_the_request_is_refused(self):
        self.assertEqual(self.post_theme().status_code, 403)

    def test_no_role_is_granted(self):
        from core.permissions import get_user_role
        self.post_theme()
        self.assertIsNone(get_user_role_or_none(self.user))

    def test_api_access_is_unchanged(self):
        """The consequence that made this critical."""
        before = self.client.get('/api/bookings/').status_code
        self.post_theme()
        after = self.client.get('/api/bookings/').status_code
        self.assertEqual(before, 403)
        self.assertEqual(after, 403, 'theme POST opened up the bookings API')

    def test_every_valid_theme_is_refused(self):
        """Not just the one the reproduction used."""
        for theme in ('professional-blue', 'modern-green', 'elegant-dark',
                      'warm-earth', 'minimalist-purple'):
            with self.subTest(theme=theme):
                self.assertEqual(self.post_theme(theme).status_code, 403)
                self.assertFalse(UserProfile.objects.filter(user=self.user).exists())

    def test_form_encoded_posts_are_refused_too(self):
        """The view falls back to request.POST when the body is not JSON."""
        response = self.client.post(reverse('save_theme'), {'theme': 'warm-earth'})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(UserProfile.objects.filter(user=self.user).exists())


def get_user_role_or_none(user):
    profile = UserProfile.objects.filter(user=user).first()
    return profile.role if profile else None


class RolelessAccountTests(TestCase):
    """Not only portal customers — any account without a profile."""

    def test_a_bare_user_cannot_mint_a_role(self):
        user = User.objects.create_user('bare_acct', 'b@example.com', 'pass12345')
        self.client.force_login(user)
        self.client.post(reverse('save_theme'), json.dumps({'theme': 'warm-earth'}),
                         content_type='application/json')
        self.assertFalse(UserProfile.objects.filter(user=user).exists())


class StaffThemeStillWorksTests(TestCase):
    """The feature must keep working for the people it is for."""

    def setUp(self):
        self.user = User.objects.create_user('theme_staff', 's@example.com', 'pass12345')
        self.profile = UserProfile.objects.create(user=self.user, role='sales')
        self.client.force_login(self.user)

    def test_a_staff_user_can_save_a_theme(self):
        response = self.client.post(
            reverse('save_theme'), json.dumps({'theme': 'elegant-dark'}),
            content_type='application/json')
        self.assertEqual(response.status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.theme, 'elegant-dark')

    def test_saving_a_theme_does_not_change_the_role(self):
        self.client.post(reverse('save_theme'), json.dumps({'theme': 'elegant-dark'}),
                         content_type='application/json')
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.role, 'sales')

    def test_an_invalid_theme_is_still_rejected(self):
        response = self.client.post(
            reverse('save_theme'), json.dumps({'theme': 'not-a-theme'}),
            content_type='application/json')
        self.assertEqual(response.status_code, 400)

    def test_a_superuser_with_a_profile_can_save(self):
        user = User.objects.create_superuser('theme_root', 'r@example.com', 'pass12345')
        UserProfile.objects.create(user=user, role='super_admin')
        self.client.force_login(user)
        self.assertEqual(
            self.client.post(reverse('save_theme'), json.dumps({'theme': 'warm-earth'}),
                             content_type='application/json').status_code, 200)


class ProfilePageCannotMintARoleTests(TestCase):
    """The SECOND door to the same escalation — `/profile/`.

    `profile_view` fell back to `UserProfileForm(request.POST)` when the user
    had no profile, and saving that form creates a row that takes the model's
    `'sales'` default. Different code shape from `save_theme_view`'s
    `get_or_create`, identical consequence — which is why the grep guard below
    alone was not enough to catch it.

    Note the form being `theme`-only (the F1/F2 hardening) does not help here:
    the escalation is in the row being *created* with a default role, not in
    any field the user submits.
    """

    def setUp(self):
        self.user = User.objects.create_user('prof_portal', 'pp@example.com', 'pass12345')
        Customer.objects.create(
            first_name='Prof', last_name='Portal', cnic='88102-8810102-2',
            phone='03008810102', user=self.user)
        UserProfile.objects.filter(user=self.user).delete()
        self.client.force_login(self.user)

    def post_profile(self):
        return self.client.post(reverse('profile'), {
            'theme': 'modern-green', 'first_name': 'A',
            'last_name': 'B', 'email': 'a@b.com'})

    def test_no_profile_is_created(self):
        self.post_profile()
        self.assertFalse(UserProfile.objects.filter(user=self.user).exists())

    def test_api_access_is_unchanged(self):
        self.assertEqual(self.client.get('/api/bookings/').status_code, 403)
        self.post_profile()
        self.assertEqual(
            self.client.get('/api/bookings/').status_code, 403,
            'POSTing /profile/ opened up the bookings API')

    def test_the_user_fields_still_save(self):
        """The page must keep working for the half that is legitimately theirs."""
        self.post_profile()
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, 'A')

    def test_the_page_still_renders(self):
        self.assertEqual(self.client.get(reverse('profile')).status_code, 200)


class StaffProfilePageStillWorksTests(TestCase):
    def test_a_staff_user_can_still_change_their_theme(self):
        user = User.objects.create_user('prof_staff', 'ps@example.com', 'pass12345')
        profile = UserProfile.objects.create(user=user, role='accounts')
        self.client.force_login(user)
        self.client.post(reverse('profile'), {
            'theme': 'elegant-dark', 'first_name': 'S', 'last_name': 'T',
            'email': 's@t.com'})
        profile.refresh_from_db()
        self.assertEqual(profile.theme, 'elegant-dark')
        self.assertEqual(profile.role, 'accounts', 'role must not change')


class NoOtherAutoCreationTests(TestCase):
    """Guard the pattern, not just this one view."""

    """Two shapes create a profile carrying the default role, and both were
    live: `UserProfile.objects.get_or_create(...)` in `save_theme_view`, and
    `UserProfileForm(request.POST)` with no `instance=` in `profile_view`.
    Catching only the first is how the second survived the first fix.

    Matched on the AST, not on text — a regex over source also matches the
    comments *explaining* the fix, which is how the first version of this guard
    failed on the very code it was guarding.
    """

    def source_files(self):
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        for path in root.rglob('*.py'):
            parts = set(path.relative_to(root).parts)
            if parts & {'.venv312', 'migrations', 'node_modules', 'pw', '.claude'}:
                continue
            if path.name.startswith('tests') or 'tests' in parts:
                continue
            yield root, path

    @staticmethod
    def offenders_in(tree):
        """Calls that would persist a UserProfile with the model's default role."""
        import ast
        found = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            kwargs = {k.arg for k in node.keywords if k.arg}
            func = node.func
            # UserProfile.objects.get_or_create(...) / .create(...)
            if (isinstance(func, ast.Attribute)
                    and func.attr in ('get_or_create', 'create')
                    and isinstance(func.value, ast.Attribute)
                    and func.value.attr == 'objects'
                    and getattr(func.value.value, 'id', None) == 'UserProfile'
                    and 'role' not in kwargs
                    and 'defaults' not in kwargs):
                found.append((node.lineno,
                              f'UserProfile.objects.{func.attr}() with no explicit role'))
            # UserProfileForm(data) with no instance= — saving creates a new row
            if (isinstance(func, ast.Name) and func.id == 'UserProfileForm'
                    and node.args and 'instance' not in kwargs):
                found.append((node.lineno,
                              'UserProfileForm bound without instance= creates a profile'))
        return found

    def test_no_view_creates_a_userprofile_with_the_default_role(self):
        import ast
        offenders = []
        for root, path in self.source_files():
            try:
                tree = ast.parse(path.read_text(encoding='utf-8', errors='replace'))
            except SyntaxError:
                continue
            for lineno, why in self.offenders_in(tree):
                offenders.append(f'{path.relative_to(root)}:{lineno} — {why}')
        self.assertEqual(
            offenders, [],
            'A UserProfile would be created carrying role="sales" (the model '
            'default), granting staff access to whoever triggered it. '
            f'Offenders: {offenders}')

    def test_the_guard_can_actually_see_both_shapes(self):
        """A guard that cannot fail is not a guard."""
        import ast
        self.assertEqual(len(self.offenders_in(ast.parse(
            'UserProfile.objects.get_or_create(user=request.user)'))), 1)
        self.assertEqual(len(self.offenders_in(ast.parse(
            'f = UserProfileForm(request.POST)'))), 1)

    def test_the_guard_accepts_the_safe_spellings(self):
        import ast
        self.assertEqual(self.offenders_in(ast.parse(
            'UserProfile.objects.create(user=u, role="staff")')), [])
        self.assertEqual(self.offenders_in(ast.parse(
            'f = UserProfileForm(request.POST, instance=profile)')), [])
