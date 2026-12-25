"""Editing a user silently wiped their email address (CORE-HP-06).

`user_form.html` wrapped the username **and** the email inputs in one
`{% if form.username %}` block. `UserEditForm` has no `username` field — the
username is immutable — so the edit page rendered no email input at all, while
`Meta.fields` still *bound* `email`. `User.email` is `blank=True`, so the
missing input bound as `''` and the form saved an empty address over a real
one, with a success message. The same gap meant an admin could not change an
email from the ERP at all.

The consequence is not cosmetic: `NotificationService` resolves staff email
from `User.email`, so a wiped address silently stops every notification that
user was meant to receive, and nothing in the UI says so.
"""
import re

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.forms import UserEditForm
from core.models import UserProfile


class UserEditEmailRenderingTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            'email_admin', 'admin@example.com', 'pass12345')
        UserProfile.objects.create(user=self.admin, role='super_admin')
        self.target = User.objects.create_user(
            'email_target', 'probe@example.com', 'pass12345',
            first_name='Probe', last_name='Subject')
        UserProfile.objects.create(user=self.target, role='sales')
        self.client.force_login(self.admin)

    def _edit_url(self):
        return reverse('user_edit', args=[self.target.pk])

    def test_the_edit_page_renders_an_email_input(self):
        """The regression: zero `name="email"` inputs on the edit page."""
        html = self.client.get(self._edit_url()).content.decode()
        self.assertEqual(
            len(re.findall(r'name="email"', html)), 1,
            'the edit page must render exactly one email input')

    def test_the_input_is_prefilled_with_the_current_address(self):
        html = self.client.get(self._edit_url()).content.decode()
        self.assertIn('probe@example.com', html)

    def test_posting_the_rendered_form_keeps_the_email(self):
        """What actually bit: a round-trip through the page blanked it."""
        response = self.client.post(self._edit_url(), {
            'first_name': 'Probe', 'last_name': 'Subject',
            'email': 'probe@example.com',
            'role': 'sales', 'phone': '', 'cnic': '', 'is_active': 'on',
            'new_password': '', 'confirm_password': '',
        })
        self.assertEqual(response.status_code, 302)
        self.target.refresh_from_db()
        self.assertEqual(self.target.email, 'probe@example.com')

    def test_posting_only_what_the_page_renders_keeps_the_email(self):
        """The actual user journey: open edit, press Update, change nothing.

        A browser can only submit the controls that exist, so this scrapes the
        rendered inputs and posts exactly those. Hand-writing `email` into the
        payload (as the test above does) hides the bug entirely — which is why
        it went unnoticed.
        """
        html = self.client.get(self._edit_url()).content.decode()
        payload = {}
        for name, value in re.findall(
                r'<input[^>]*name="([^"]+)"[^>]*value="([^"]*)"', html):
            payload[name] = value
        for name in re.findall(r'<input[^>]*name="([^"]+)"', html):
            payload.setdefault(name, '')
        for name in re.findall(r'<select[^>]*name="([^"]+)"', html):
            payload.setdefault(name, 'sales')
        payload.pop('csrfmiddlewaretoken', None)
        payload['role'] = 'sales'
        payload['is_active'] = 'on'

        self.assertIn('email', payload, 'the page renders no email control')
        response = self.client.post(self._edit_url(), payload)
        self.assertEqual(response.status_code, 302)
        self.target.refresh_from_db()
        self.assertEqual(self.target.email, 'probe@example.com')

    def test_an_admin_can_change_the_email(self):
        self.client.post(self._edit_url(), {
            'first_name': 'Probe', 'last_name': 'Subject',
            'email': 'changed@example.com',
            'role': 'sales', 'phone': '', 'cnic': '', 'is_active': 'on',
            'new_password': '', 'confirm_password': '',
        })
        self.target.refresh_from_db()
        self.assertEqual(self.target.email, 'changed@example.com')

    def test_the_create_page_still_renders_its_email_input(self):
        """The fix must not move the field off the create form."""
        html = self.client.get(reverse('user_create')).content.decode()
        self.assertEqual(len(re.findall(r'name="email"', html)), 1)

    def test_the_label_is_associated_with_the_input(self):
        """`core/tests_form_label_association.py`'s rule, kept for the moved field."""
        html = self.client.get(self._edit_url()).content.decode()
        field_id = UserEditForm(instance=self.target)['email'].id_for_label
        self.assertIn(f'id="{field_id}"', html)
        self.assertIn(f'for="{field_id}"', html)

    def test_an_email_error_is_shown_on_the_edit_page(self):
        response = self.client.post(self._edit_url(), {
            'first_name': 'Probe', 'last_name': 'Subject',
            'email': 'not-an-email',
            'role': 'sales', 'phone': '', 'cnic': '', 'is_active': 'on',
            'new_password': '', 'confirm_password': '',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Enter a valid email address')
        self.target.refresh_from_db()
        self.assertEqual(self.target.email, 'probe@example.com')
