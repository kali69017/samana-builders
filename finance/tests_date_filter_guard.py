"""Malformed date filters degrade, never 500.

Regression cover for finding **F9**. `django.utils.dateparse.parse_date`
returns `None` for a string that does not *match* the date shape, but
**raises `ValueError`** for one that matches and is not a real calendar date.
`finance/views.py` handled only the `None` case, so `?as_of=2026-13-45` or
`?as_of=2026-02-30` produced an unhandled 500 on six routes: the trial balance,
both of its exports, and the ledger's `date_from` / `date_to`.
"""
from django.contrib.auth.models import User
from django.test import TestCase

from core.models import UserProfile
from finance.views import _safe_parse_date

GARBAGE = ['notadate', '', '2026', 'yesterday', '31-12-2026', '2026/12/31']
IMPOSSIBLE = ['2026-13-45', '2026-02-30', '2026-00-10', '2026-12-32', '2026-13-01']


class SafeParseDateTests(TestCase):
    def test_unparseable_strings_return_none(self):
        for raw in GARBAGE:
            with self.subTest(raw=raw):
                self.assertIsNone(_safe_parse_date(raw))

    def test_impossible_calendar_dates_return_none_instead_of_raising(self):
        for raw in IMPOSSIBLE:
            with self.subTest(raw=raw):
                self.assertIsNone(_safe_parse_date(raw))

    def test_valid_dates_still_parse(self):
        parsed = _safe_parse_date('2026-02-28')
        self.assertIsNotNone(parsed)
        self.assertEqual((parsed.year, parsed.month, parsed.day), (2026, 2, 28))

    def test_a_leap_day_parses_in_a_leap_year_and_not_otherwise(self):
        self.assertIsNotNone(_safe_parse_date('2024-02-29'))
        self.assertIsNone(_safe_parse_date('2026-02-29'))


class FinanceDateFilterRouteTests(TestCase):
    """Every route that takes a date must survive a hostile one."""

    def setUp(self):
        self.user = User.objects.create_user(
            'fin_date', 'fd@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='accounts')
        self.client.force_login(self.user)

    def routes(self, raw):
        return [
            f'/finance/trial-balance/?as_of={raw}',
            f'/finance/trial-balance/export/excel/?as_of={raw}',
            f'/finance/trial-balance/export/pdf/?as_of={raw}',
            f'/finance/ledger/?date_to={raw}',
            f'/finance/ledger/?date_from={raw}',
            f'/finance/ledger/?date_from={raw}&date_to={raw}',
        ]

    def test_impossible_dates_never_500(self):
        for raw in IMPOSSIBLE:
            for url in self.routes(raw):
                with self.subTest(url=url):
                    response = self.client.get(url)
                    self.assertLess(
                        response.status_code, 500,
                        f'{url} returned {response.status_code}')

    def test_unparseable_dates_never_500(self):
        for raw in GARBAGE:
            for url in self.routes(raw):
                with self.subTest(url=url):
                    self.assertLess(self.client.get(url).status_code, 500)

    def test_the_trial_balance_reports_the_bad_date_and_falls_back_to_today(self):
        response = self.client.get('/finance/trial-balance/?as_of=2026-13-45',
                                   follow=True)
        self.assertEqual(response.status_code, 200)
        body = response.content.decode('utf-8', 'replace')
        self.assertIn('not a valid date', body,
                      'a silent fallback would show the wrong period under the '
                      'heading the user asked for')

    def test_a_bad_date_does_not_emit_an_export_file(self):
        """Worst case: a file leaves the building under a wrong as-of heading."""
        for url in ('/finance/trial-balance/export/excel/?as_of=2026-13-45',
                    '/finance/trial-balance/export/pdf/?as_of=2026-02-30'):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertNotIn('attachment', response.get('Content-Disposition', ''))
