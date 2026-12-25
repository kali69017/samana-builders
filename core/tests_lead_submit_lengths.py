"""The public lead form must not be able to 500 production.

`lead_submit_view` is the corporate site's enquiry handler: unauthenticated,
reachable by anyone, and it wrote raw POST strings straight into bounded
CharFields (`name` 100, `email` 254, `phone` 20) with no form and no
`full_clean()`.

SQLite ignores `VARCHAR(n)` entirely, so over-length values are stored happily
and a test suite running on SQLite sees nothing wrong. PostgreSQL — which is
what production runs — raises `DataError: value too long for type character
varying(100)`. That is an unhandled 500 on a public page, triggerable by a
single long form field.

These tests pin the truncation on **field length**, which is the property that
matters on PostgreSQL, rather than on the database accepting the write (which
proves nothing on SQLite).
"""
from django.test import TestCase
from django.urls import reverse

from core.models import Lead


class LeadSubmitLengthTests(TestCase):
    def post(self, **data):
        payload = {'name': 'Normal Visitor', 'email': 'v@example.com',
                   'phone': '03001234567'}
        payload.update(data)
        return self.client.post(reverse('lead_submit'), payload)

    def limit(self, field):
        return Lead._meta.get_field(field).max_length

    def test_an_ordinary_submission_still_works(self):
        response = self.post()
        self.assertEqual(response.status_code, 302)
        lead = Lead.objects.get()
        self.assertEqual(lead.name, 'Normal Visitor')
        self.assertEqual(lead.phone, '03001234567')

    def test_an_over_length_name_does_not_error(self):
        """The regression: a 500 on PostgreSQL, from a public page."""
        response = self.post(name='A' * 500)
        self.assertEqual(response.status_code, 302)

    def test_every_bounded_field_is_truncated_to_its_limit(self):
        self.post(name='A' * 500, email='B' * 400 + '@example.com',
                  phone='0' * 90)
        lead = Lead.objects.get()
        for field in ('name', 'email', 'phone'):
            with self.subTest(field=field):
                self.assertLessEqual(len(getattr(lead, field)), self.limit(field))

    def test_the_full_value_is_preserved_in_notes(self):
        """Truncating must not lose what the visitor actually typed."""
        self.post(name='Z' * 500)
        lead = Lead.objects.get()
        self.assertIn('Z' * 500, lead.notes)
        self.assertIn('name', lead.notes)

    def test_a_value_at_exactly_the_limit_is_not_truncated(self):
        exact = 'C' * self.limit('name')
        self.post(name=exact)
        lead = Lead.objects.get()
        self.assertEqual(lead.name, exact)
        self.assertNotIn('submitted in full', lead.notes)

    def test_nothing_is_added_to_notes_when_nothing_overflows(self):
        self.post(name='Short', phone='0300')
        self.assertNotIn('submitted in full', Lead.objects.get().notes)

    def test_the_interest_and_message_notes_still_work(self):
        """The overflow lines are appended, not substituted."""
        self.post(name='Y' * 500, interest='Villa', message='Call me')
        notes = Lead.objects.get().notes
        self.assertIn('Interest: Villa', notes)
        self.assertIn('Message: Call me', notes)
        self.assertIn('Y' * 500, notes)

    def test_an_ajax_submission_gets_json_not_a_500(self):
        response = self.client.post(
            reverse('lead_submit'),
            {'name': 'A' * 500, 'email': '', 'phone': ''},
            headers={'x-requested-with': 'XMLHttpRequest'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['success'])

    def test_an_empty_submission_is_still_rejected(self):
        """The existing guard must survive the change."""
        self.client.post(reverse('lead_submit'),
                         {'name': '', 'email': '', 'phone': ''})
        self.assertEqual(Lead.objects.count(), 0)

    def test_an_unknown_source_still_falls_back(self):
        self.post(lead_type='not-a-real-source')
        self.assertEqual(Lead.objects.get().source, 'hero')
