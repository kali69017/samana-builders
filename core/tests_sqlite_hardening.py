"""SQLite concurrency settings — only meaningful on SQLite.

These assert WAL mode, IMMEDIATE transactions and a busy timeout, all of which
are `DATABASES['default']['OPTIONS']` entries that exist solely in the SQLite
branch of `settings.py`. On PostgreSQL the options dict has none of them and
`connection.transaction_mode` does not exist at all, so the class errored
outright when the suite was first run against PostgreSQL (`deploy/pg_test.ps1`).

Skipped rather than rewritten: there is nothing here to assert on PostgreSQL.
WAL and `busy_timeout` are answers to SQLite's single-writer lock, which
PostgreSQL does not have. Guarded on `connection.vendor` rather than on
`settings.DATABASES`, so it follows the connection actually in use.
"""
from unittest import skipUnless

from django.db import connection
from django.test import TestCase


@skipUnless(connection.vendor == 'sqlite',
            'SQLite-specific concurrency options; not applicable on '
            f'{connection.vendor}')
class SQLiteHardeningSettingsTests(TestCase):
    def test_sqlite_concurrency_options_are_loaded(self):
        options = connection.settings_dict['OPTIONS']
        self.assertEqual(options['timeout'], 20)
        self.assertEqual(options['transaction_mode'], 'IMMEDIATE')
        self.assertIn('PRAGMA journal_mode=WAL', options['init_command'])

    def test_connection_uses_immediate_transactions_and_busy_timeout(self):
        connection.ensure_connection()
        self.assertEqual(connection.transaction_mode, 'IMMEDIATE')
        busy_timeout = connection.connection.execute(
            'PRAGMA busy_timeout').fetchone()[0]
        self.assertGreaterEqual(busy_timeout, 20000)
