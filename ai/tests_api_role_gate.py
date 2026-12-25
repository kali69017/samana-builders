"""AI endpoints require an ERP role, not merely a session (AI-SEC-04/05/06/12).

Found by the Playwright sweep and confirmed by hand against a real portal
customer.

Every view in `ai/api_views.py` was `permissions.IsAuthenticated`. A portal
customer **is** authenticated, so 6 of the 12 endpoints let one straight
through to the handler:

    200  GET  /api/ai/health/              {"api_key_configured": true, "model": ...}
    400  POST /api/ai/assistant/           (400 == body validation, i.e. PASSED the gate)
    400  POST /api/ai/lead-score/
    400  POST /api/ai/reminder-draft/
    400  POST /api/ai/property-description/
    200  GET  /api/ai/language/

The 400s are the important ones: a 400 proves the request reached the handler
and failed on its *body*, not on permission. With `AI_ENABLED=True` — which is
how production is meant to run — `/api/ai/assistant/` answers from a full
business snapshot (revenue, bookings, customers), so a customer could have
asked it about the business.

What makes this a plain oversight rather than a judgement call: `AI_VIEW_ROLES`
already existed in `core/permissions.py` and already gated the AI *page*
(`core/views.py`, `@role_required(*AI_VIEW_ROLES)`). Only the API behind the
page was left open, so gating the page protected nothing.

The fix applies that same tuple via `IsAiUser` and changes nothing else. The
pre-existing finer checks still stand — HR endpoints require `HR_ROLES`,
payroll `PAYROLL_ROLES`, insights the `ai.insights` capability, and the
language write `ADMIN_ROLES` — and the tests below pin that those still differ
per role, so the blanket gate cannot be mistaken for "any staff sees
everything".
"""
from django.contrib.auth.models import User
from django.test import TestCase

from core.models import UserProfile
from customers.models import Customer

#: Every AI endpoint, with a method that reaches the permission layer.
ENDPOINTS = [
    ('get', '/api/ai/health/'),
    ('post', '/api/ai/assistant/'),
    ('post', '/api/ai/lead-score/'),
    ('post', '/api/ai/reminder-draft/'),
    ('post', '/api/ai/property-description/'),
    ('get', '/api/ai/insights/'),
    ('get', '/api/ai/language/'),
    ('post', '/api/ai/hr/assistant/'),
    ('post', '/api/ai/hr/payroll/'),
    ('post', '/api/ai/hr/attendance/'),
    ('post', '/api/ai/hr/leave-review/'),
    ('post', '/api/ai/hr/job-description/'),
]


def call(client, method, url):
    if method == 'get':
        return client.get(url)
    return client.post(url, {}, content_type='application/json')


class PortalCustomerTests(TestCase):
    """The hole: a customer is authenticated, so IsAuthenticated let them in."""

    def setUp(self):
        self.user = User.objects.create_user('ai_portal', 'p@example.com', 'pass12345')
        Customer.objects.create(
            first_name='AI', last_name='Portal', cnic='77101-7710101-1',
            phone='03007710101', user=self.user)
        self.client.force_login(self.user)

    def test_every_ai_endpoint_refuses_a_portal_customer(self):
        for method, url in ENDPOINTS:
            with self.subTest(url=url):
                self.assertEqual(
                    call(self.client, method, url).status_code, 403,
                    f'{url} let a portal customer through')

    def test_health_no_longer_discloses_the_api_key_state(self):
        """It returned 200 with `api_key_configured` and the model name."""
        response = self.client.get('/api/ai/health/')
        self.assertEqual(response.status_code, 403)
        self.assertNotIn(b'api_key_configured', response.content)

    def test_the_assistant_is_refused_before_body_validation(self):
        """A 400 here would mean the gate was passed and only the body failed."""
        response = self.client.post('/api/ai/assistant/',
                                    {'question': 'what is total revenue?'},
                                    content_type='application/json')
        self.assertEqual(response.status_code, 403)


class AnonymousTests(TestCase):
    def test_anonymous_is_refused(self):
        for method, url in ENDPOINTS:
            with self.subTest(url=url):
                self.assertIn(call(self.client, method, url).status_code, (401, 403))


class StaffStillWorkTests(TestCase):
    """The gate must not break the people the feature is for."""

    def login(self, username, role):
        user = User.objects.create_user(username, f'{username}@e.com', 'pass12345')
        UserProfile.objects.create(user=user, role=role)
        self.client.force_login(user)
        return user

    def test_admin_reaches_every_endpoint(self):
        self.login('ai_admin', 'super_admin')
        for method, url in ENDPOINTS:
            with self.subTest(url=url):
                self.assertNotEqual(
                    call(self.client, method, url).status_code, 403,
                    f'{url} wrongly refused an admin')

    def test_sales_reaches_the_business_endpoints(self):
        self.login('ai_sales', 'sales')
        for url in ('/api/ai/assistant/', '/api/ai/lead-score/',
                    '/api/ai/property-description/'):
            with self.subTest(url=url):
                self.assertNotEqual(
                    self.client.post(url, {}, content_type='application/json')
                    .status_code, 403)

    def test_sales_is_still_kept_out_of_hr_and_insights(self):
        """The blanket gate must not flatten the finer in-body checks."""
        self.login('ai_sales2', 'sales')
        self.assertEqual(
            self.client.post('/api/ai/hr/assistant/', {},
                             content_type='application/json').status_code, 403)
        self.assertEqual(self.client.get('/api/ai/insights/').status_code, 403)

    def test_hr_reaches_hr_tooling_but_not_insights(self):
        self.login('ai_hr', 'hr')
        self.assertNotEqual(
            self.client.post('/api/ai/hr/assistant/', {},
                             content_type='application/json').status_code, 403)
        self.assertEqual(self.client.get('/api/ai/insights/').status_code, 403)

    def test_a_superuser_without_a_profile_is_allowed(self):
        user = User.objects.create_superuser('ai_root', 'r@e.com', 'pass12345')
        self.client.force_login(user)
        self.assertEqual(self.client.get('/api/ai/health/').status_code, 200)


class GateSourceTests(TestCase):
    """Pin the mechanism, so nobody reverts to IsAuthenticated."""

    def test_no_ai_view_uses_bare_isauthenticated(self):
        import inspect
        from ai import api_views
        source = inspect.getsource(api_views)
        self.assertNotIn(
            'permission_classes = [permissions.IsAuthenticated]', source,
            'an AI endpoint is gated on being logged in rather than on a role; '
            'portal customers are logged in')

    def test_the_gate_uses_the_same_tuple_as_the_ai_page(self):
        """The page and its API must not drift apart again."""
        import inspect
        from ai.api_views import IsAiUser
        self.assertIn('AI_VIEW_ROLES', inspect.getsource(IsAiUser.has_permission))
