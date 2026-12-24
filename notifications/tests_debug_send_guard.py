"""A development server must not reach a real provider (finding F29).

`settings._provider_enabled` has always refused to send under
`manage.py test`, so a key-carrying `.env` could not make the Django suite a
real sender. That guard keys off `sys.argv[1:2] == ['test']`, which says
nothing about `runserver` — and the Playwright suites drive a real dev server.

Running them against a local `.env` holding production credentials put **278
WhatsApp messages** through the Graph API in a single afternoon, each returning
a real `wamid`, 37 of them to numbers belonging to actual `Customer` rows.
SendPK attempted 351 and was saved only by an expired key and an unwhitelisted
IP. The email relay accepted 566.

Nothing in the application was wrong: sending a booking notification when a
booking is created is precisely what it is for. The defect was that a dev box
could do it at all. These tests pin the guard and its escape hatch, because a
safety control nobody tests is a safety control that quietly stops working.
"""
import importlib

from django.test import SimpleTestCase

PROVIDERS = ('EMAIL_ENABLED', 'SENDPK_ENABLED', 'WHATSAPP_ENABLED', 'AI_ENABLED')


def load_settings(**env):
    """Import settings fresh under a given environment.

    The flags are computed at import time, so `override_settings` cannot
    exercise the guard — the module has to be re-imported with the environment
    in place.
    """
    import os
    import sys
    from unittest import mock

    base = {name: 'True' for name in PROVIDERS}
    base.update(env)
    with mock.patch.dict(os.environ, base, clear=False):
        # `TESTING` is `sys.argv[1:2] == ['test']`, which is true while this
        # suite runs — it would mask the DEBUG guard entirely. Present argv as a
        # server process would.
        with mock.patch.object(sys, 'argv', ['manage.py', 'runserver']):
            module = importlib.import_module('samana_erp.settings')
            return importlib.reload(module)


class DebugSendGuardTests(SimpleTestCase):
    def tearDown(self):
        # Leave the module as the rest of the suite expects to find it.
        load_settings(DJANGO_DEBUG='False')

    def test_a_debug_server_sends_nothing(self):
        cfg = load_settings(DJANGO_DEBUG='True')
        for name in PROVIDERS:
            with self.subTest(provider=name):
                self.assertFalse(
                    getattr(cfg, name),
                    f'{name} must be off on a DEBUG server even though .env '
                    f'enables it — this is what let 278 WhatsApp messages out')

    def test_the_escape_hatch_re_enables_them(self):
        cfg = load_settings(DJANGO_DEBUG='True', ALLOW_OUTBOUND_IN_DEBUG='true')
        for name in PROVIDERS:
            with self.subTest(provider=name):
                self.assertTrue(
                    getattr(cfg, name),
                    f'{name} must be reachable when outbound traffic is '
                    f'explicitly allowed in DEBUG')

    def test_production_is_unaffected(self):
        """The guard must not change how the deployed stack behaves."""
        cfg = load_settings(DJANGO_DEBUG='False')
        for name in PROVIDERS:
            with self.subTest(provider=name):
                self.assertTrue(
                    getattr(cfg, name),
                    f'{name} must still follow .env when DEBUG is off')

    def test_the_escape_hatch_is_off_by_default(self):
        cfg = load_settings(DJANGO_DEBUG='True')
        self.assertFalse(cfg.ALLOW_OUTBOUND_IN_DEBUG)

    def test_a_disabled_env_flag_still_wins(self):
        """The guard only ever subtracts permission, never grants it."""
        cfg = load_settings(
            DJANGO_DEBUG='False', WHATSAPP_ENABLED='False', SENDPK_ENABLED='False')
        self.assertFalse(cfg.WHATSAPP_ENABLED)
        self.assertFalse(cfg.SENDPK_ENABLED)

    def test_the_test_runner_guard_still_holds(self):
        """Guard 1 must survive the addition of guard 2."""
        import os
        import sys
        from unittest import mock
        env = {name: 'True' for name in PROVIDERS}
        env['DJANGO_DEBUG'] = 'False'
        with mock.patch.dict(os.environ, env, clear=False):
            with mock.patch.object(sys, 'argv', ['manage.py', 'test']):
                module = importlib.import_module('samana_erp.settings')
                cfg = importlib.reload(module)
                for name in PROVIDERS:
                    with self.subTest(provider=name):
                        self.assertFalse(getattr(cfg, name))
