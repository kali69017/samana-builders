"""`/bookings/create/` is role-gated, not merely authenticated.

Regression cover for finding **F15**. `booking_create_view` carried only
``@login_required`` (plus ``@transaction.atomic`` / ``@never_cache``), so every
authenticated principal could reach it — including a **portal customer**, who
could POST a booking **for a different customer**, flip an available plot to
``booked`` and create a pending payment, all attributed to themselves. They
then could not even open the booking they had just created.

The blast radius is what makes it serious rather than cosmetic: repeat the POST
and the whole saleable inventory can be marked ``booked``, which also removes
those plots from the public ``/api/plots/list/`` feed.
"""
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from bookings.models import Booking
from core.models import UserProfile
from customers.models import Customer
from payments.models import Payment
from properties.models import Plot, Project

# Sales and accounts ARE allowed: opening a booking records a pending advance,
# so the set is the same five that may record a payment. This is the set
# bookings/tests_maker_checker.py exercises for the web form.
DENIED_ROLES = ['hr', 'project_manager', 'contractor', 'staff']
ALLOWED_ROLES = ['super_admin', 'admin', 'management', 'accounts', 'sales']


class BookingCreateGateTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(
            name='Gate Project', location='Lahore', status='booking_open')
        self.plot = Plot.objects.create(
            plot_number='GATE-1', project=self.project, size_marla=Decimal('5'),
            price=Decimal('1200000'))
        self.victim = Customer.objects.create(
            first_name='Someone', last_name='Else', phone='03001112222',
            cnic='11111-2222222-3')
        # A portal customer: non-staff, linked to a Customer, no UserProfile —
        # the exact shape qa_customer has.
        self.portal_user = User.objects.create_user(
            'gate_portal', 'gp@example.com', 'pass12345')
        self.portal_customer = Customer.objects.create(
            user=self.portal_user, first_name='Portal', last_name='Buyer',
            phone='03003334444', cnic='33333-4444444-5')

    def staff(self, role):
        user = User.objects.create_user(
            f'gate_{role}', f'{role}@example.com', 'pass12345')
        UserProfile.objects.create(user=user, role=role)
        return user

    def payload(self, customer=None):
        return {
            'customer': (customer or self.victim).pk,
            'plot': self.plot.pk,
            'total_amount': str(self.plot.total_cost),
            'advance_paid': '150000',
            'source': 'walk_in',
        }

    def assert_nothing_created(self):
        self.plot.refresh_from_db()
        self.assertEqual(Booking.objects.count(), 0)
        self.assertEqual(Payment.objects.count(), 0)
        self.assertEqual(self.plot.status, 'available',
                         'the plot must not be taken off the market')

    # ── the hole itself ─────────────────────────────────────────────────────

    def test_portal_customer_cannot_get_the_form(self):
        self.client.force_login(self.portal_user)
        response = self.client.get(reverse('booking_create'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('dashboard'))

    def test_portal_customer_cannot_post_a_booking(self):
        self.client.force_login(self.portal_user)
        response = self.client.post(reverse('booking_create'), self.payload())
        self.assertEqual(response.status_code, 302)
        self.assert_nothing_created()

    def test_portal_customer_cannot_book_for_another_customer(self):
        """The original report: booking created for CUS-X by a different user."""
        self.client.force_login(self.portal_user)
        self.client.post(reverse('booking_create'),
                         self.payload(customer=self.victim))
        self.assertFalse(
            Booking.objects.filter(customer=self.victim).exists(),
            'a portal account must never create a booking against someone '
            'else\'s customer record')

    def test_anonymous_is_redirected_to_login(self):
        response = self.client.get(reverse('booking_create'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)

    # ── the role matrix ─────────────────────────────────────────────────────

    def test_lower_roles_cannot_reach_the_form(self):
        for role in DENIED_ROLES:
            with self.subTest(role=role):
                self.client.force_login(self.staff(role))
                get = self.client.get(reverse('booking_create'))
                post = self.client.post(reverse('booking_create'), self.payload())
                self.assertEqual(get.status_code, 302, f'{role} GET')
                self.assertEqual(get.url, reverse('dashboard'))
                self.assertEqual(post.status_code, 302, f'{role} POST')
                self.assert_nothing_created()

    def test_management_tier_can_still_create(self):
        for role in ALLOWED_ROLES:
            with self.subTest(role=role):
                Booking.objects.all().delete()
                Payment.objects.all().delete()
                self.plot.status = 'available'
                self.plot.save(update_fields=['status'])
                self.client.force_login(self.staff(role))
                response = self.client.post(reverse('booking_create'),
                                            self.payload())
                self.assertEqual(response.status_code, 302)
                self.assertEqual(Booking.objects.count(), 1, f'{role} may create')
                self.plot.refresh_from_db()
                self.assertEqual(self.plot.status, 'booked')

    def test_create_is_deliberately_wider_than_list_and_detail(self):
        """Sales may open a booking but not browse the book.

        Not an oversight: creation is `BOOKING_CREATE_ROLES` while the list and
        detail pages are `management_or_above`. Pinned so a future tidy-up does
        not "align" them and silently remove sales' ability to sell.
        """
        self.client.force_login(self.staff('sales'))
        self.assertEqual(self.client.get(reverse('booking_create')).status_code, 200)
        self.assertEqual(self.client.get(reverse('bookings')).status_code, 302)

    def test_sales_can_actually_complete_a_booking(self):
        """The maker half of maker-checker: advance lands pending, not verified."""
        self.client.force_login(self.staff('sales'))
        response = self.client.post(reverse('booking_create'), self.payload())
        self.assertEqual(response.status_code, 302)
        booking = Booking.objects.get(plot=self.plot)
        self.assertEqual(booking.advance_paid, Decimal('0.00'))
        payment = booking.payments.get()
        self.assertEqual(payment.status, 'pending')
        self.assertIsNone(payment.verified_by)
