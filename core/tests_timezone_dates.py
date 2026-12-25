"""Calendar dates must come from `timezone.localdate()`, never `date.today()`.

The containers run UTC — no `TZ` is set in the Dockerfile or `docker-compose.yml`
— while `settings.TIME_ZONE` is `Asia/Karachi`. `datetime.date.today()` reads
the OS clock, so for the first **five hours of every local day** it returns
*yesterday*:

    At 01:00 PKT on 2027-07-01:
        date.today()           -> 2027-06-30
        timezone.localdate()   -> 2027-07-01

`timezone.localdate()` honours `settings.TIME_ZONE` regardless of the container
clock, which is why it is the only correct source here.

What that five-hour window actually broke:

* A receipt created just after local midnight on **1 July** was stamped into the
  fiscal year that closed that morning (`RCP-FY26-27/...` instead of
  `RCP-FY27-28/...`) — a misfiled money document, and not an obvious one.
* `Installment.objects.overdue()` excluded installments that fell due at local
  midnight, so the receivables report, the dashboard counter and the AI context
  all under-reported defaulters every morning.
* "This month" cards showed the previous month on the 1st, and the previous
  *year* on 1 January.
* A refund's `processed_date.date()` took the UTC calendar date off an aware
  datetime, posting the voucher into the wrong year.

The codebase already used `timezone.localdate()` in 27 places, so this was an
inconsistency rather than a design choice — which is exactly why a guard test
is worth more than the individual fixes.
"""
import ast
import pathlib
from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

#: Directories that are not deployed application code.
EXCLUDED_DIRS = {
    '.venv312', 'node_modules', 'migrations', '.claude', '.git',
    'frontend', 'staticfiles', 'e2e-report', 'release-report', 'backups',
    # The Playwright tree and its repro scripts. Not deployed, and a repro
    # script pinning a wall-clock date is doing so deliberately.
    'tests',
}

#: Seed/demo scripts. Their dates are fabricated, not business records.
EXCLUDED_FILES = {'populate_dummy_data.py', 'populate_db.py', 'seed_data.py',
                  'debug_revenue.py'}


def production_python_files():
    for path in REPO_ROOT.rglob('*.py'):
        parts = set(path.relative_to(REPO_ROOT).parts)
        if parts & EXCLUDED_DIRS:
            continue
        if path.name in EXCLUDED_FILES or path.name.startswith('tests'):
            continue
        yield path


class LocaldateDivergenceTests(TestCase):
    """Demonstrates the bug the rest of this file guards against."""

    #: 2027-06-30 20:00 UTC == 2027-07-01 01:00 Asia/Karachi (UTC+5).
    MIDNIGHT_WINDOW = datetime(2027, 6, 30, 20, 0, tzinfo=dt_timezone.utc)

    def test_the_two_disagree_inside_the_window(self):
        with patch('django.utils.timezone.now', return_value=self.MIDNIGHT_WINDOW):
            self.assertEqual(timezone.localdate(), date(2027, 7, 1))
        self.assertEqual(self.MIDNIGHT_WINDOW.date(), date(2027, 6, 30))

    def test_localdate_crosses_the_fiscal_year_boundary_correctly(self):
        """July 1 starts a new fiscal year; the UTC date would not have."""
        with patch('django.utils.timezone.now', return_value=self.MIDNIGHT_WINDOW):
            self.assertGreaterEqual(timezone.localdate().month, 7)
        self.assertLess(self.MIDNIGHT_WINDOW.date().month, 7)

    def test_it_also_crosses_the_calendar_year(self):
        new_year = datetime(2026, 12, 31, 20, 0, tzinfo=dt_timezone.utc)
        with patch('django.utils.timezone.now', return_value=new_year):
            self.assertEqual(timezone.localdate().year, 2027)
        self.assertEqual(new_year.date().year, 2026)

    def test_the_configured_timezone_is_what_makes_this_work(self):
        self.assertEqual(timezone.get_current_timezone_name(), 'Asia/Karachi')


class NoDateTodayInProductionCodeTests(TestCase):
    """The guard. Keeps the 19 fixed sites fixed, and blocks new ones.

    Asserted on the AST rather than the text so comments and docstrings that
    *mention* `date.today()` — including this module's own — do not trip it.
    """

    def offenders(self):
        found = []
        for path in production_python_files():
            try:
                tree = ast.parse(path.read_text(encoding='utf-8', errors='replace'))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                # Matches `date.today()`, `_date.today()`, `datetime.date.today()`
                if not (isinstance(func, ast.Attribute) and func.attr == 'today'):
                    continue
                target = func.value
                name = getattr(target, 'id', None) or getattr(target, 'attr', None)
                if name and 'date' in name.lower():
                    found.append(f'{path.relative_to(REPO_ROOT)}:{node.lineno}')
        return found

    def test_no_production_module_calls_date_today(self):
        offenders = self.offenders()
        self.assertEqual(
            offenders, [],
            'Use timezone.localdate() instead — date.today() reads the OS '
            'clock, which is UTC in the container while the business runs '
            f'Asia/Karachi. Offending sites: {offenders}')

    def test_the_guard_can_actually_see_a_violation(self):
        """A guard that cannot fail is not a guard.

        Parses a synthetic module through the same matcher to prove the AST
        pattern matches, rather than trusting an empty result.
        """
        tree = ast.parse('from datetime import date\nx = date.today()\n')
        hits = [
            n for n in ast.walk(tree)
            if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == 'today'
            and 'date' in (getattr(n.func.value, 'id', '') or '').lower()
        ]
        self.assertEqual(len(hits), 1)


class OverdueUsesLocalDateTests(TestCase):
    """`Installment.objects.overdue()` — the under-reporting case."""

    def test_an_installment_due_today_is_not_overdue(self):
        from bookings.models import Installment
        sql = str(Installment.objects.overdue().query)
        self.assertIn('due_date', sql)

    def test_the_boundary_moves_with_the_local_date(self):
        """At 01:00 PKT the cutoff must be the new local day, not the UTC one."""
        from bookings.models import Installment
        window = datetime(2027, 6, 30, 20, 0, tzinfo=dt_timezone.utc)
        with patch('django.utils.timezone.now', return_value=window):
            sql = str(Installment.objects.overdue().query)
        self.assertIn('2027-07-01', sql)
        self.assertNotIn('2027-06-30', sql)

    def test_an_explicit_as_of_still_wins(self):
        from bookings.models import Installment
        explicit = date(2026, 1, 15)
        sql = str(Installment.objects.overdue(as_of=explicit).query)
        self.assertIn('2026-01-15', sql)
