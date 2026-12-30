"""The default refund is a configurable share of what was collected.

Owner's rule: 60% by default, changeable by a super admin.

Two things it is deliberately NOT:

* not a share of the booking total — on a 500,000 booking with 264,000
  collected, 60% is 158,400, not 300,000;
* not a ceiling — it pre-fills the amount and can be changed. The hard limit
  stays `refundable_amount`, exactly as before.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from bookings.models import Booking
from core.models import CompanySettings, UserProfile
from customers.models import Customer
from properties.models import Plot, Project, ProjectPhase

from .models import Payment, Refund


class RefundSuggestionTest(TestCase):
    def setUp(self):
        project = Project.objects.create(name='Riverside', location='Karachi',
                                         total_plots=1, status='booking_open')
        phase = ProjectPhase.objects.create(
            project=project, phase_number=1, name='Phase 1',
            total_plots=1, price_per_marla=Decimal('100000'))
        plot = Plot.objects.create(
            project=project, phase=phase, plot_number='A-1',
            size_marla=Decimal('5'), size_sqft=Decimal('1361.25'),
            price=Decimal('500000'), holding_deposit=Decimal('50000'),
            status='available')
        customer = Customer.objects.create(
            first_name='Ali', last_name='Kashif', cnic='35202-7777777-7',
            phone='+92-300-7777777')
        self.booking = Booking.objects.create(
            customer=customer, plot=plot, total_amount=Decimal('500000'),
            booking_date=date.today())
        Payment.objects.create(
            booking=self.booking, amount=Decimal('264000'),
            payment_date=date.today(), payment_type='down_payment',
            payment_method='cash', status='verified')

    def _set_percentage(self, value):
        settings_obj = CompanySettings.load()
        settings_obj.refund_percentage = Decimal(value)
        settings_obj.save(update_fields=['refund_percentage'])

    def test_sixty_percent_is_the_shipped_default(self):
        self.assertEqual(Refund.default_percentage(), Decimal('60.00'))

    def test_it_is_a_share_of_what_was_collected(self):
        """264,000 collected → 158,400. The booking total is 500,000, so a
        share of *that* would be 300,000 — the number this must not produce."""
        self.assertEqual(Refund.suggest_amount(self.booking), Decimal('158400.00'))
        self.assertNotEqual(Refund.suggest_amount(self.booking), Decimal('300000.00'))

    def test_changing_the_setting_changes_the_suggestion(self):
        self._set_percentage('75')
        self.assertEqual(Refund.suggest_amount(self.booking), Decimal('198000.00'))
        self._set_percentage('0')
        self.assertEqual(Refund.suggest_amount(self.booking), Decimal('0.00'))
        self._set_percentage('100')
        self.assertEqual(Refund.suggest_amount(self.booking), Decimal('264000.00'))

    def test_unverified_money_is_not_counted(self):
        """Only verified payments are refundable, so only they are suggested."""
        Payment.objects.create(
            booking=self.booking, amount=Decimal('100000'),
            payment_date=date.today(), payment_type='installment',
            payment_method='cash', status='pending')
        self.assertEqual(Refund.suggest_amount(self.booking), Decimal('158400.00'))

    def test_an_earlier_refund_reduces_the_suggestion(self):
        """The share is of what is still refundable, not of the original."""
        Refund.objects.create(booking=self.booking, amount=Decimal('64000'),
                              reason='overpayment', status='approved')
        # 264,000 - 64,000 = 200,000 refundable; 60% of that is 120,000.
        self.assertEqual(Refund.suggest_amount(self.booking), Decimal('120000.00'))

    def test_a_booking_with_nothing_collected_suggests_nothing(self):
        empty = Booking.objects.create(
            customer=self.booking.customer, plot=self.booking.plot,
            total_amount=Decimal('500000'), booking_date=date.today())
        self.assertEqual(Refund.suggest_amount(empty), Decimal('0.00'))

    def test_the_suggestion_never_exceeds_what_is_refundable(self):
        for percentage in ('0', '37.5', '60', '99.99', '100'):
            with self.subTest(percentage=percentage):
                self._set_percentage(percentage)
                probe = Refund(booking=self.booking, amount=Decimal('0'))
                self.assertLessEqual(Refund.suggest_amount(self.booking),
                                     probe.refundable_amount)

    def test_it_suggests_rather_than_caps(self):
        """A larger refund is still allowed; the limit is the full refundable.

        The owner asked for a default, not a ceiling.
        """
        refund = Refund(booking=self.booking, amount=Decimal('264000'),
                        reason='cancellation')
        refund.full_clean(exclude=['idempotency_key', 'approved_by'])  # must not raise

    def test_more_than_refundable_is_still_refused(self):
        refund = Refund(booking=self.booking, amount=Decimal('264001'),
                        reason='cancellation')
        with self.assertRaises(Exception):
            refund.full_clean(exclude=['idempotency_key', 'approved_by'])


class SuggestionEndpointTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('fin2', 'f@example.com', 'pass12345')
        UserProfile.objects.update_or_create(user=self.user, defaults={'role': 'accounts'})
        self.client.force_login(self.user)
        project = Project.objects.create(name='Hilltop', location='Lahore',
                                         total_plots=1, status='booking_open')
        phase = ProjectPhase.objects.create(
            project=project, phase_number=1, name='Phase 1',
            total_plots=1, price_per_marla=Decimal('100000'))
        plot = Plot.objects.create(
            project=project, phase=phase, plot_number='B-1',
            size_marla=Decimal('5'), size_sqft=Decimal('1361.25'),
            price=Decimal('500000'), holding_deposit=Decimal('50000'),
            status='available')
        customer = Customer.objects.create(
            first_name='Sara', last_name='Khan', cnic='35202-8888888-8',
            phone='+92-300-8888888')
        self.booking = Booking.objects.create(
            customer=customer, plot=plot, total_amount=Decimal('500000'),
            booking_date=date.today())
        Payment.objects.create(
            booking=self.booking, amount=Decimal('100000'),
            payment_date=date.today(), payment_type='down_payment',
            payment_method='cash', status='verified')

    def test_it_returns_the_parts_as_well_as_the_total(self):
        """The form shows its working; a bare number would be unexplained."""
        response = self.client.get(
            reverse('refund_suggestion_json', args=[self.booking.pk]))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(Decimal(data['collected']), Decimal('100000'))
        self.assertEqual(Decimal(data['refundable']), Decimal('100000'))
        self.assertEqual(Decimal(data['percentage']), Decimal('60.00'))
        self.assertEqual(Decimal(data['suggested']), Decimal('60000.00'))

    def test_it_needs_a_login(self):
        self.client.logout()
        response = self.client.get(
            reverse('refund_suggestion_json', args=[self.booking.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response['Location'])

    def test_an_unknown_booking_is_a_404(self):
        response = self.client.get(reverse('refund_suggestion_json', args=[999999]))
        self.assertEqual(response.status_code, 404)


class OnlySuperAdminMayChangeItTest(TestCase):
    """The settings page is admin_or_above; this one field is not."""

    def setUp(self):
        self.admin = User.objects.create_user('adm', 'a@example.com', 'pass12345')
        UserProfile.objects.update_or_create(user=self.admin, defaults={'role': 'admin'})
        self.boss = User.objects.create_superuser('boss', 'b@example.com', 'pass12345')
        UserProfile.objects.update_or_create(user=self.boss, defaults={'role': 'super_admin'})

    def _post(self, actor, percentage):
        self.client.force_login(actor)
        return self.client.post(reverse('company_settings'), {
            'company_name': 'Samana', 'tagline': '', 'phone': '', 'email': '',
            'address': '', 'website': '', 'currency': 'PKR',
            'currency_symbol': 'Rs.', 'tax_rate': '0',
            'refund_percentage': percentage, 'receipt_footer': '',
            'facebook': '', 'instagram': '', 'twitter': '',
            'ai_language': 'english',
        }, follow=True)

    def test_a_super_admin_can_change_it(self):
        self._post(self.boss, '45')
        self.assertEqual(CompanySettings.load().refund_percentage, Decimal('45.00'))

    def test_an_admin_cannot_even_by_posting_the_field(self):
        """The field is removed from the form, so the value is never read.

        An admin can still open the settings page — they just cannot move the
        number that decides how much money leaves on a cancellation.
        """
        before = CompanySettings.load().refund_percentage
        self._post(self.admin, '99')
        self.assertEqual(CompanySettings.load().refund_percentage, before)

    def test_an_admin_does_not_see_the_field(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse('company_settings'))
        self.assertNotIn('refund_percentage', response.context['form'].fields)

    def test_a_super_admin_does_see_it(self):
        self.client.force_login(self.boss)
        response = self.client.get(reverse('company_settings'))
        self.assertIn('refund_percentage', response.context['form'].fields)

    def test_a_percentage_outside_zero_to_one_hundred_is_refused(self):
        self._post(self.boss, '150')
        self.assertNotEqual(CompanySettings.load().refund_percentage, Decimal('150.00'))
