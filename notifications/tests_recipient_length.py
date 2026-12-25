"""`NotificationLog` columns were narrower than what writes into them (NOTIF-EC-05).

`Customer.first_name` and `last_name` are `CharField(max_length=100)` each, so
`full_name` reaches **201** characters — against `recipient_name =
CharField(max_length=200)`. `Customer.email` is an `EmailField`, whose default
ceiling is **254** — against `recipient_contact = CharField(max_length=200)`.

SQLite ignores declared widths, so locally the row just stores fine and nobody
notices. PostgreSQL — which production runs — raises `DataError`. The worst
caller is `send_customer_welcome`, which fires inside the customer-create
transaction: its blanket `except Exception` swallows the error, but the
transaction is already poisoned, so the *customer* fails to save and the log
says nothing useful.

Because SQLite cannot reproduce the `DataError`, these tests assert on the
declared widths and on the model's own clamp, which is where PostgreSQL's
behaviour is actually decided.
"""
from django.test import TestCase

from customers.models import Customer
from notifications.models import NotificationLog
from notifications.services import NotificationService

LONGEST_FULL_NAME = ('A' * 100) + ' ' + ('B' * 100)          # 201
LONGEST_EMAIL = ('x' * 64) + '@' + ('y' * 185) + '.com'      # 254


class ColumnWidthTests(TestCase):
    """The columns must be at least as wide as what the app can produce."""

    def _width(self, name):
        return NotificationLog._meta.get_field(name).max_length

    def test_recipient_name_fits_the_longest_possible_full_name(self):
        """The regression: 200 < 201."""
        self.assertGreaterEqual(self._width('recipient_name'), 201)

    def test_recipient_contact_fits_the_longest_valid_email(self):
        self.assertGreaterEqual(
            self._width('recipient_contact'),
            Customer._meta.get_field('email').max_length)

    def test_the_widths_still_track_the_source_fields(self):
        """Pins the derivation, so widening Customer surfaces here first."""
        customer_name_ceiling = (
            Customer._meta.get_field('first_name').max_length
            + 1
            + Customer._meta.get_field('last_name').max_length)
        self.assertGreaterEqual(self._width('recipient_name'), customer_name_ceiling)


class LongNameRoundTripTests(TestCase):
    def test_a_201_character_name_is_stored_intact(self):
        log = NotificationLog.objects.create(
            recipient_name=LONGEST_FULL_NAME,
            recipient_contact='long@example.com',
            channel='email', notification_type='customer_welcome',
            message='hello')
        log.refresh_from_db()
        self.assertEqual(log.recipient_name, LONGEST_FULL_NAME)
        self.assertEqual(len(log.recipient_name), 201)

    def test_a_254_character_email_is_stored_intact(self):
        log = NotificationLog.objects.create(
            recipient_name='Long Address',
            recipient_contact=LONGEST_EMAIL,
            channel='email', notification_type='customer_welcome',
            message='hello')
        log.refresh_from_db()
        self.assertEqual(log.recipient_contact, LONGEST_EMAIL)

    def test_full_clean_accepts_the_longest_name(self):
        """`full_clean` enforces max_length in Python, so this failed on SQLite too."""
        NotificationLog(
            recipient_name=LONGEST_FULL_NAME,
            recipient_contact='long@example.com',
            channel='email', notification_type='customer_welcome',
            message='hello',
        ).full_clean()


class OverlongValueClampTests(TestCase):
    """Beyond the widened column, the model clamps rather than raising.

    Widening is the honest fix for a *name* — truncating a customer's name in
    the one record that says who was contacted is a lie in an audit trail. But
    the writers are spread across `notifications/services.py` and
    `core/views.py`, and the hottest of them runs inside a customer-create
    transaction where a `DataError` costs the customer, not the notification.
    So the width is set to fit every value the app can actually produce, and
    the clamp exists only for values beyond that — where losing the tail of a
    log field is unambiguously better than poisoning a business transaction.
    """

    def test_an_absurd_name_is_clamped_not_raised(self):
        log = NotificationLog.objects.create(
            recipient_name='Z' * 5000,
            recipient_contact='clamp@example.com',
            channel='email', notification_type='general', message='hi')
        log.refresh_from_db()
        self.assertEqual(
            len(log.recipient_name),
            NotificationLog._meta.get_field('recipient_name').max_length)

    def test_an_absurd_contact_is_clamped_not_raised(self):
        log = NotificationLog.objects.create(
            recipient_name='Clamp',
            recipient_contact='z' * 5000,
            channel='email', notification_type='general', message='hi')
        log.refresh_from_db()
        self.assertEqual(
            len(log.recipient_contact),
            NotificationLog._meta.get_field('recipient_contact').max_length)

    def test_an_absurd_subject_is_clamped_not_raised(self):
        log = NotificationLog.objects.create(
            recipient_name='Clamp', recipient_contact='c@example.com',
            channel='email', notification_type='general',
            subject='S' * 5000, message='hi')
        log.refresh_from_db()
        self.assertEqual(
            len(log.subject),
            NotificationLog._meta.get_field('subject').max_length)

    def test_ordinary_values_are_untouched(self):
        log = NotificationLog.objects.create(
            recipient_name='Ahmed Khan', recipient_contact='ahmed@example.com',
            channel='email', notification_type='general',
            subject='Hello', message='hi')
        log.refresh_from_db()
        self.assertEqual(log.recipient_name, 'Ahmed Khan')
        self.assertEqual(log.recipient_contact, 'ahmed@example.com')
        self.assertEqual(log.subject, 'Hello')

    def test_update_fields_saves_still_work(self):
        """The clamp must not break `save(update_fields=[...])` in the outbox."""
        log = NotificationLog.objects.create(
            recipient_name='Partial', recipient_contact='p@example.com',
            channel='email', notification_type='general', message='hi')
        log.attempts += 1
        log.save(update_fields=['attempts'])
        log.refresh_from_db()
        self.assertEqual(log.attempts, 1)
        self.assertEqual(log.recipient_name, 'Partial')


class CustomerWelcomeWithALongNameTests(TestCase):
    """The caller that made this dangerous rather than merely untidy."""

    def test_the_welcome_logs_a_row_for_a_maximal_name(self):
        customer = Customer.objects.create(
            first_name='A' * 100, last_name='B' * 100,
            cnic='80301-8030101-1', phone='03008030101',
            email='maximal@example.com')
        NotificationService.send_customer_welcome(customer)
        logs = NotificationLog.objects.filter(
            notification_type='customer_welcome',
            related_customer_id=customer.customer_id)
        self.assertTrue(logs.exists(), 'the welcome produced no log row')
        self.assertEqual(logs.first().recipient_name, customer.full_name)
