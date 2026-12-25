"""A customer's portal login must not be silently replaced (CUS-SEC-07).

Found by the Playwright sweep and confirmed end-to-end over HTTP.

Both paths that issue a portal login — `CustomerProfileCreateSerializer.create`
and `CustomerProfileForm.save` — did `customer.user = user` with no check that
one was already set. Calling either twice re-pointed the FK and left the first
`User` behind, `is_active=True`, password unchanged.

That is a **privilege escalation, not litter.** `core.permissions
.is_portal_customer` defines a portal customer as "a User that some Customer row
points at". Severing the FK means the orphan is no longer a portal customer, and
`dashboard_view` is gated deny-by-exception — it redirects employees and portal
customers and lets everything else through. So the displaced account, using the
password its owner already knew, stopped landing on `/portal/` and started
landing on the full staff dashboard showing Total Bookings and Total Customers.

The fix refuses the second create. Re-issuing a login is still possible, but the
operator has to deactivate or delete the old `User` first, which is the step that
was silently missing.
"""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.models import UserProfile
from core.permissions import is_portal_customer
from customers.forms import CustomerProfileForm
from customers.models import Customer
from customers.serializers import CustomerProfileCreateSerializer


def make_customer(**kwargs):
    defaults = dict(first_name='Portal', last_name='Owner',
                    cnic='90101-9010101-1', phone='03009010101')
    defaults.update(kwargs)
    return Customer.objects.create(**defaults)


def profile_payload(customer, username):
    return {'customer': customer.pk, 'username': username,
            'email': f'{username}@example.com',
            'password': 'portal-pass-123', 'confirm_password': 'portal-pass-123'}


class SerializerGuardTests(TestCase):
    def setUp(self):
        self.customer = make_customer()

    def test_the_first_login_is_created(self):
        s = CustomerProfileCreateSerializer(data=profile_payload(self.customer, 'portal_one'))
        self.assertTrue(s.is_valid(), s.errors)
        user = s.save()
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.user, user)

    def test_a_second_login_is_refused(self):
        """The regression: this used to return 201 and orphan the first user."""
        first = CustomerProfileCreateSerializer(data=profile_payload(self.customer, 'portal_one'))
        self.assertTrue(first.is_valid(), first.errors)
        first.save()

        second = CustomerProfileCreateSerializer(data=profile_payload(self.customer, 'portal_two'))
        self.assertFalse(second.is_valid())
        self.assertIn('customer', second.errors)

    def test_the_refusal_names_the_existing_login(self):
        first = CustomerProfileCreateSerializer(data=profile_payload(self.customer, 'portal_one'))
        first.is_valid(); first.save()
        second = CustomerProfileCreateSerializer(data=profile_payload(self.customer, 'portal_two'))
        second.is_valid()
        self.assertIn('portal_one', str(second.errors['customer']))

    def test_the_second_user_is_never_created(self):
        """A refused request must not leave a usable account behind either."""
        first = CustomerProfileCreateSerializer(data=profile_payload(self.customer, 'portal_one'))
        first.is_valid(); first.save()
        second = CustomerProfileCreateSerializer(data=profile_payload(self.customer, 'portal_two'))
        second.is_valid()
        self.assertFalse(User.objects.filter(username='portal_two').exists())

    def test_the_original_login_still_works(self):
        first = CustomerProfileCreateSerializer(data=profile_payload(self.customer, 'portal_one'))
        first.is_valid(); user = first.save()
        second = CustomerProfileCreateSerializer(data=profile_payload(self.customer, 'portal_two'))
        second.is_valid()
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.user, user)
        self.assertTrue(is_portal_customer(user))

    def test_a_different_customer_can_still_get_a_login(self):
        """The guard is per-customer, not a global lock."""
        first = CustomerProfileCreateSerializer(data=profile_payload(self.customer, 'portal_one'))
        first.is_valid(); first.save()
        other = make_customer(cnic='90102-9010102-2', phone='03009010102')
        s = CustomerProfileCreateSerializer(data=profile_payload(other, 'portal_other'))
        self.assertTrue(s.is_valid(), s.errors)


class FormGuardTests(TestCase):
    """The web path has the same hole and needs the same guard."""

    def setUp(self):
        self.customer = make_customer(cnic='90103-9010103-3', phone='03009010103')

    def test_a_second_login_is_refused(self):
        first = CustomerProfileForm(data=profile_payload(self.customer, 'web_one'))
        self.assertTrue(first.is_valid(), first.errors)
        first.save()
        second = CustomerProfileForm(data=profile_payload(self.customer, 'web_two'))
        self.assertFalse(second.is_valid())
        self.assertIn('customer', second.errors)

    def test_the_displaced_user_is_not_created(self):
        first = CustomerProfileForm(data=profile_payload(self.customer, 'web_one'))
        first.is_valid(); first.save()
        second = CustomerProfileForm(data=profile_payload(self.customer, 'web_two'))
        second.is_valid()
        self.assertFalse(User.objects.filter(username='web_two').exists())


class EscalationTests(TestCase):
    """What made this security rather than hygiene — pinned so it stays fixed."""

    def setUp(self):
        self.customer = make_customer(cnic='90104-9010104-4', phone='03009010104')
        s = CustomerProfileCreateSerializer(data=profile_payload(self.customer, 'portal_live'))
        s.is_valid(); self.user = s.save()

    def test_a_linked_portal_customer_is_redirected_off_the_dashboard(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/portal/', response['Location'])

    def test_severing_the_link_would_grant_the_dashboard(self):
        """Demonstrates the escalation the guard now prevents.

        Done by hand here because the application no longer offers a way to
        reach this state. If this ever starts failing it means `dashboard_view`
        gained a positive role requirement — good, but then this test should be
        rewritten rather than deleted.
        """
        self.customer.user = None
        self.customer.save(update_fields=['user'])
        self.assertFalse(is_portal_customer(self.user))
        self.client.force_login(self.user)
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(
            response.status_code, 200,
            'dashboard_view is deny-by-exception, so a role-less account '
            'reaches it; the guard works by never creating one')


class AuditCommandTests(TestCase):
    def test_it_reports_a_role_less_account(self):
        from io import StringIO
        from django.core.management import call_command
        User.objects.create_user('limbo_acct', 'limbo@example.com', 'pass12345')
        out = StringIO()
        call_command('audit_dashboard_access', stdout=out)
        self.assertIn('limbo_acct', out.getvalue())

    def test_a_profiled_user_is_not_reported(self):
        from io import StringIO
        from django.core.management import call_command
        user = User.objects.create_user('staffer', 's@example.com', 'pass12345')
        UserProfile.objects.create(user=user, role='sales')
        out = StringIO()
        call_command('audit_dashboard_access', stdout=out)
        self.assertNotIn('staffer', out.getvalue())

    def test_a_portal_customer_is_not_reported(self):
        from io import StringIO
        from django.core.management import call_command
        customer = make_customer(cnic='90105-9010105-5', phone='03009010105')
        s = CustomerProfileCreateSerializer(data=profile_payload(customer, 'portal_ok'))
        s.is_valid(); s.save()
        out = StringIO()
        call_command('audit_dashboard_access', stdout=out)
        self.assertNotIn('portal_ok', out.getvalue())

    def test_superusers_are_excluded_by_default(self):
        from io import StringIO
        from django.core.management import call_command
        User.objects.create_superuser('root_acct', 'r@example.com', 'pass12345')
        out = StringIO()
        call_command('audit_dashboard_access', stdout=out)
        self.assertNotIn('root_acct', out.getvalue())
        out2 = StringIO()
        call_command('audit_dashboard_access', '--include-superusers', stdout=out2)
        self.assertIn('root_acct', out2.getvalue())
