"""AI endpoints are rate limited (AI-SEC-07).

Every AI call is a paid request to OpenRouter, and there was **no limit of any
kind**. One authenticated user — or a loop in a browser tab, or a stuck retry —
could burn the account's credit unbounded, and the first anyone would know is
the bill.

Two scopes, declared on `AiApiView`:

* `ai` 60/min — stops a runaway loop within seconds.
* `ai-burst` 600/hour — bounds a patient caller who stays under the per-minute
  cap.

The rates are deliberately generous. The point is to bound the damage, not to
ration the feature: a person using the assistant normally will never see a 429.

A note for whoever adds tests here: DRF checks throttles in `initial()` **after**
permissions, so a request that 403s never consumes quota — which is why the
role-gate suite's many denied calls do not trip this. Authenticated calls do
count, and the throttle state lives in the cache, which persists across tests in
one process. Clear it in `setUp` as below, or an unrelated test will fail with a
429 that looks like a bug in whatever it was actually testing.
"""
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase

from core.models import UserProfile


class AiThrottleTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user('ai_throttle', 't@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='admin')
        self.client.force_login(self.user)

    def tearDown(self):
        # Leave no throttle state behind for the next test.
        cache.clear()

    def call(self, n):
        return [self.client.get('/api/ai/health/').status_code for _ in range(n)]

    def test_normal_use_is_never_throttled(self):
        """The limit must be invisible to a real user."""
        self.assertNotIn(429, self.call(20))

    def test_a_runaway_loop_is_stopped(self):
        """The regression: this ran forever, one paid call at a time."""
        self.assertIn(429, self.call(70))

    def test_it_allows_the_configured_budget_first(self):
        codes = self.call(70)
        self.assertEqual(codes.index(429), 60,
                         'the per-minute budget changed; update the docstring too')

    def test_the_limit_is_per_user_not_global(self):
        """One user's loop must not lock out everyone else."""
        self.call(70)
        other = User.objects.create_user('ai_throttle2', 't2@example.com', 'pass12345')
        UserProfile.objects.create(user=other, role='admin')
        self.client.force_login(other)
        self.assertEqual(self.client.get('/api/ai/health/').status_code, 200)

    def test_both_scopes_are_declared(self):
        from django.conf import settings
        rates = settings.REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']
        self.assertIn('ai', rates)
        self.assertIn('ai-burst', rates)

    def test_the_throttle_is_attached_to_the_ai_base_view(self):
        """Two throttles: the per-minute scope and the hourly burst.

        `ScopedRateThrottle.scope` is only populated once it sees the view (it
        reads `view.throttle_scope` inside `allow_request`), so the per-minute
        one has no `scope` attribute yet here — its scope comes from
        `AiApiView.throttle_scope`, asserted separately.
        """
        from ai.api_views import AiApiView
        self.assertEqual(AiApiView.throttle_scope, 'ai')
        throttles = AiApiView().get_throttles()
        self.assertEqual(len(throttles), 2)
        self.assertIn('ai-burst', {getattr(t, 'scope', None) for t in throttles})

    def test_a_denied_request_does_not_consume_quota(self):
        """Otherwise a portal customer could exhaust an admin's budget."""
        from customers.models import Customer
        customer_user = User.objects.create_user('ai_cust', 'c@example.com', 'pass12345')
        Customer.objects.create(
            first_name='Throttle', last_name='Probe', cnic='99101-9910101-1',
            phone='03009910101', user=customer_user)
        UserProfile.objects.filter(user=customer_user).delete()
        self.client.force_login(customer_user)
        for _ in range(70):
            self.assertEqual(self.client.get('/api/ai/health/').status_code, 403)

        self.client.force_login(self.user)
        self.assertEqual(self.client.get('/api/ai/health/').status_code, 200)
