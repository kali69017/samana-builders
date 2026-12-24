"""The brute-force login guard: per account, per IP, and expiry.

Regression cover for finding **F19**. Two properties were wrong and both are
pinned here:

1. The per-IP ceiling counted failures against **any** username, including
   invented ones, so 15 requests naming nobody at all locked out every real
   account behind that address. Most offices NAT their whole staff behind one
   IP, so that was a company-wide denial of service for 15 requests.
2. A request rejected *by* the lockout was itself written back as a failed
   attempt, so each retry pushed the 15-minute window forward. Once tripped,
   the lock never expired while traffic continued — including correct
   credentials, which got 429 forever.
"""
import json
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone

from api.views import (
    LOGIN_LOCKOUT_MINUTES, MAX_LOGIN_ATTEMPTS, MAX_LOGIN_ATTEMPTS_PER_IP,
    _login_locked_out,
)
from core.models import LoginAttempt, UserProfile

LOCKED = 'Too many failed attempts'


class LoginLockoutTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('lock_target', 'lt@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='sales')
        self.other = User.objects.create_user('lock_other', 'lo@example.com', 'pass12345')
        UserProfile.objects.create(user=self.other, role='sales')

    def fail(self, username, times=1, client=None):
        c = client or Client()
        for _ in range(times):
            c.post('/login/', {'username': username, 'password': 'wrong'})
        return c

    def body(self, response):
        return response.content.decode('utf-8', 'replace')

    # ── the per-account lock still works ────────────────────────────────────

    def test_five_failures_lock_that_account(self):
        self.fail('lock_target', MAX_LOGIN_ATTEMPTS)
        c = Client()
        r = c.post('/login/', {'username': 'lock_target', 'password': 'pass12345'})
        self.assertIn(LOCKED, self.body(r))
        self.assertNotIn('_auth_user_id', c.session)

    def test_four_failures_do_not_lock(self):
        self.fail('lock_target', MAX_LOGIN_ATTEMPTS - 1)
        c = Client()
        c.post('/login/', {'username': 'lock_target', 'password': 'pass12345'})
        self.assertIn('_auth_user_id', c.session)

    def test_one_account_lock_does_not_affect_another(self):
        self.fail('lock_target', MAX_LOGIN_ATTEMPTS)
        c = Client()
        c.post('/login/', {'username': 'lock_other', 'password': 'pass12345'})
        self.assertIn('_auth_user_id', c.session,
                      'locking one account must not lock its neighbours')

    # ── F19 part 1: a username sweep must not lock the shared IP ───────────

    def test_failures_against_unknown_usernames_do_not_lock_the_ip(self):
        """15 requests naming nobody used to lock out the whole building."""
        for i in range(MAX_LOGIN_ATTEMPTS_PER_IP + 10):
            self.fail(f'no_such_user_{i}')
        self.assertFalse(_login_locked_out('lock_target', '127.0.0.1'))
        c = Client()
        c.post('/login/', {'username': 'lock_target', 'password': 'pass12345'})
        self.assertIn('_auth_user_id', c.session)

    def test_the_ip_ceiling_still_exists_for_real_accounts(self):
        """A genuine distributed attempt across real accounts is still caught."""
        # Each account stays one below its own limit, so only the IP tally can
        # trip: ceil(50 / 4) = 13 accounts, plus one for headroom.
        per_user = MAX_LOGIN_ATTEMPTS - 1
        needed = -(-MAX_LOGIN_ATTEMPTS_PER_IP // per_user) + 1
        for i in range(needed):
            u = User.objects.create_user(f'ip_real_{i}', f'r{i}@e.com', 'pass12345')
            UserProfile.objects.create(user=u, role='sales')
            self.fail(u.username, per_user)
        total = LoginAttempt.objects.filter(is_success=False).count()
        self.assertGreaterEqual(total, MAX_LOGIN_ATTEMPTS_PER_IP)
        self.assertTrue(_login_locked_out('lock_target', '127.0.0.1'))

    def test_the_ip_ceiling_is_well_above_the_account_limit(self):
        self.assertGreater(MAX_LOGIN_ATTEMPTS_PER_IP, MAX_LOGIN_ATTEMPTS * 5,
                           'a shared office IP must tolerate many fumbled passwords')

    # ── F19 part 2: a rejected attempt must not extend the window ──────────

    def test_a_rejected_attempt_is_not_recorded(self):
        self.fail('lock_target', MAX_LOGIN_ATTEMPTS)
        before = LoginAttempt.objects.filter(username='lock_target').count()
        for _ in range(5):
            Client().post('/login/', {'username': 'lock_target', 'password': 'pass12345'})
        after = LoginAttempt.objects.filter(username='lock_target').count()
        self.assertEqual(before, after,
                         'rejections must not be written back as failures, or the '
                         'window never expires')

    def test_the_window_expires_even_under_continuous_retries(self):
        """The case that made this permanent: retry throughout the window."""
        self.fail('lock_target', MAX_LOGIN_ATTEMPTS)
        # Hammer it while locked, then age the ORIGINAL failures past the window.
        for _ in range(10):
            Client().post('/login/', {'username': 'lock_target', 'password': 'pass12345'})
        LoginAttempt.objects.filter(username='lock_target').update(
            timestamp=timezone.now() - timedelta(minutes=LOGIN_LOCKOUT_MINUTES + 1))
        c = Client()
        c.post('/login/', {'username': 'lock_target', 'password': 'pass12345'})
        self.assertIn('_auth_user_id', c.session,
                      'the lock must lift once the original failures age out, '
                      'however many retries happened in between')

    def test_api_login_does_not_record_a_rejected_attempt(self):
        self.fail('lock_target', MAX_LOGIN_ATTEMPTS)
        before = LoginAttempt.objects.filter(username='lock_target').count()
        r = self.client.post(
            '/api/auth/login/',
            data=json.dumps({'username': 'lock_target', 'password': 'pass12345'}),
            content_type='application/json')
        self.assertEqual(r.status_code, 429)
        self.assertEqual(
            before, LoginAttempt.objects.filter(username='lock_target').count())

    # ── a successful login must not be punished ────────────────────────────

    def test_successful_logins_never_count_toward_either_threshold(self):
        for _ in range(MAX_LOGIN_ATTEMPTS_PER_IP + 5):
            c = Client()
            c.post('/login/', {'username': 'lock_target', 'password': 'pass12345'})
            c.get('/logout/')
        self.assertFalse(_login_locked_out('lock_target', '127.0.0.1'))
        self.assertFalse(_login_locked_out('lock_other', '127.0.0.1'))

    def test_a_missing_ip_does_not_crash_the_check(self):
        self.assertFalse(_login_locked_out('lock_target', None))
        self.assertFalse(_login_locked_out('lock_target', ''))
