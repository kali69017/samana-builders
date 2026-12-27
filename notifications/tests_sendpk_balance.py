"""`SMSService.check_balance` against the shapes SendPK actually returns.

The reply was being read with a lowercase ``balance`` key. SendPK sends
``Balance``, so a funded, working account reported None and the channel looked
dead. These are the three replies observed live, verbatim.
"""
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from .services import SMSService


class _Reply:
    """Minimal stand-in for a requests.Response."""

    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


#: A funded account. Capital B, and no lowercase alias.
FUNDED = {'success': 'true',
          'results': [{'Package': '1', 'Balance': '4900.00 PKR',
                       'Expiry': '2027-04-18'}]}

#: A real key on an account whose API access has lapsed.
LAPSED = {'success': 'false',
          'results': [{'status': '1',
                       'error': 'API Disabled! Your API key has expired. '
                                'Please go to Profile and change your API key '
                                'first: https://sendpk.com/dashboard/profile.php'}]}

#: A key SendPK does not recognise at all — a different error, and the
#: distinction is the whole diagnostic value of this endpoint.
UNKNOWN_KEY = {'success': 'false',
               'results': [{'status': '1',
                            'error': 'Invalid Username Or Password Or API KEY'}]}


@override_settings(SENDPK_ENABLED=True, SENDPK_API_KEY='923206229330-test')
class CheckBalanceTests(SimpleTestCase):
    def _call(self, payload):
        with patch('notifications.services.requests.get',
                   return_value=_Reply(payload)):
            return SMSService.check_balance()

    def test_a_funded_account_returns_its_balance(self):
        self.assertEqual(self._call(FUNDED), '4900.00 PKR')

    def test_the_lookup_does_not_depend_on_the_provider_s_capitalisation(self):
        lowercased = {'success': 'true',
                      'results': [{'package': '1', 'balance': '12.50 PKR'}]}
        self.assertEqual(self._call(lowercased), '12.50 PKR')

    def test_a_lapsed_account_returns_none_and_logs_the_provider_s_words(self):
        with self.assertLogs('notifications.services', level='ERROR') as logs:
            self.assertIsNone(self._call(LAPSED))
        self.assertIn('API Disabled', '\n'.join(logs.output))

    def test_an_unrecognised_key_logs_a_different_message(self):
        """The two failures must stay distinguishable in the log.

        A wrong key is fixed by pasting the right one; a disabled account is
        not fixed by any key at all, and only the provider's own wording tells
        them apart.
        """
        with self.assertLogs('notifications.services', level='ERROR') as logs:
            self.assertIsNone(self._call(UNKNOWN_KEY))
        output = '\n'.join(logs.output)
        self.assertIn('Invalid Username Or Password Or API KEY', output)
        self.assertNotIn('API Disabled', output)

    def test_success_with_no_rows_is_not_an_exception(self):
        self.assertIsNone(self._call({'success': 'true', 'results': []}))

    def test_a_disabled_channel_never_calls_the_provider(self):
        with override_settings(SENDPK_ENABLED=False):
            with patch('notifications.services.requests.get') as get:
                self.assertIsNone(SMSService.check_balance())
            get.assert_not_called()
