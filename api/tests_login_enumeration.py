"""The login endpoint must not reveal which usernames exist (API-SEC-10).

`POST /api/auth/login/` answered differently depending on whether the username
was real:

    unknown username        -> 400 "Invalid username or password."
    known but deactivated   -> 403 "Your account has been deactivated."

…and the 403 did not depend on the password at all. So anyone could probe the
endpoint with a junk password and learn which usernames exist — a free
account-existence oracle, unauthenticated, as fast as they cared to ask.

The web login already takes the stricter line and says so in a comment
(`core/views.py`, finding F12): *"a distinct 'account deactivated' reply would
confirm the account exists"*. The two surfaces simply disagreed.

The fix keeps the helpful message for the person it was written for — someone
who knows their own password and cannot work out why they are locked out — by
gating it on the password being correct. A prober learns nothing, because
seeing the message already requires knowing the password.

This is why the existing `api/tests_edge_cases.py::test_login_deactivated_user_rejected`
still passes unchanged: it supplies the correct password.
"""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse


class LoginEnumerationTests(TestCase):
    def setUp(self):
        self.inactive = User.objects.create_user(
            'enum_inactive', 'i@example.com', 'right-password-123', is_active=False)
        self.active = User.objects.create_user(
            'enum_active', 'a@example.com', 'right-password-123')

    def login(self, username, password):
        return self.client.post(reverse('api_login'),
                                {'username': username, 'password': password},
                                content_type='application/json')

    def test_a_wrong_password_on_a_deactivated_account_looks_like_any_failure(self):
        """The regression: this returned 403 "deactivated" for any password."""
        response = self.login('enum_inactive', 'wrong-password')
        self.assertEqual(response.status_code, 400)
        self.assertNotIn(b'deactivated', response.content.lower())

    def test_it_is_indistinguishable_from_an_unknown_username(self):
        """The property that actually matters — the two must be identical."""
        unknown = self.login('no_such_user_at_all', 'wrong-password')
        inactive = self.login('enum_inactive', 'wrong-password')
        self.assertEqual(unknown.status_code, inactive.status_code)
        self.assertEqual(unknown.content, inactive.content)

    def test_a_wrong_password_on_an_active_account_is_the_same_too(self):
        active = self.login('enum_active', 'wrong-password')
        unknown = self.login('no_such_user_at_all', 'wrong-password')
        self.assertEqual(active.status_code, unknown.status_code)
        self.assertEqual(active.content, unknown.content)

    def test_the_correct_password_still_explains_the_deactivation(self):
        """The UX this message exists for is preserved."""
        response = self.login('enum_inactive', 'right-password-123')
        self.assertEqual(response.status_code, 403)
        self.assertIn(b'deactivated', response.content.lower())

    def test_a_valid_active_login_still_succeeds(self):
        response = self.login('enum_active', 'right-password-123')
        self.assertEqual(response.status_code, 200)

    def test_an_empty_password_does_not_leak_either(self):
        response = self.login('enum_inactive', '')
        self.assertEqual(response.status_code, 400)
        self.assertNotIn(b'deactivated', response.content.lower())
