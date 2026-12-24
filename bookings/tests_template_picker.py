"""The booking form's plan-template picker must not silently lose a plan.

Before this, `booking_create_view` resolved the template with
`.get(pk=..., project=booking.plot.project)` and then `except DoesNotExist: pass`
— while the picker offered every project's templates in one unlabelled list. So
a reachable mis-click produced a confirmed booking with no schedule and a
success message. No test covered that branch.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from bookings.models import Booking, InstallmentPlanTemplate
from core.models import UserProfile
from customers.models import Customer
from properties.models import Plot, Project


def make_plot(project, number, price='120000', deposit='0'):
    return Plot.objects.create(
        plot_number=number, project=project, size_marla=Decimal('5'),
        price=Decimal(price), holding_deposit=Decimal(deposit), status='available')


class TemplatePickerBase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('tp-mgmt', 'm@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='management')
        self.client.force_login(self.user)

        self.customer = Customer.objects.create(
            first_name='T', last_name='P', phone='03001234567',
            cnic='55555-5555555-5')
        self.project_a = Project.objects.create(
            name='Project A', location='Lahore', status='booking_open')
        self.project_b = Project.objects.create(
            name='Project B', location='Karachi', status='booking_open')
        self.plot_a = make_plot(self.project_a, 'A-1')
        self.plot_b = make_plot(self.project_b, 'B-1')

        self.template_a = InstallmentPlanTemplate.objects.create(
            name='A 12 Monthly', project=self.project_a, total_installments=12,
            frequency='monthly', down_payment_percentage=Decimal('10.00'))
        self.template_b = InstallmentPlanTemplate.objects.create(
            name='B 6 Monthly', project=self.project_b, total_installments=6,
            frequency='monthly', down_payment_percentage=Decimal('10.00'))

    def _payload(self, plot, **extra):
        payload = {
            'customer': self.customer.pk, 'plot': plot.pk,
            'total_amount': '120000', 'advance_paid': '12000',
        }
        payload.update(extra)
        return payload


class MismatchedTemplateTest(TemplatePickerBase):
    def test_a_matching_template_creates_the_plan(self):
        response = self.client.post(
            reverse('booking_create'),
            self._payload(self.plot_a, installment_template=self.template_a.pk))
        self.assertEqual(response.status_code, 302)
        booking = Booking.objects.get(plot=self.plot_a)
        self.assertTrue(hasattr(booking, 'installment_plan'))
        self.assertEqual(booking.installment_plan.installments.count(), 12)

    def test_a_template_from_another_project_is_reported_not_swallowed(self):
        """The regression. The booking is still saved, but the user is told."""
        response = self.client.post(
            reverse('booking_create'),
            self._payload(self.plot_a, installment_template=self.template_b.pk),
            follow=True)
        booking = Booking.objects.get(plot=self.plot_a)
        self.assertFalse(hasattr(booking, 'installment_plan'))
        self.assertContains(response, 'No installment plan was created')
        self.assertContains(response, 'Project A')

    def test_an_inactive_template_is_refused(self):
        """The GET context filtered on is_active; the POST lookup did not."""
        self.template_a.is_active = False
        self.template_a.save(update_fields=['is_active'])
        response = self.client.post(
            reverse('booking_create'),
            self._payload(self.plot_a, installment_template=self.template_a.pk),
            follow=True)
        booking = Booking.objects.get(plot=self.plot_a)
        self.assertFalse(hasattr(booking, 'installment_plan'))
        self.assertContains(response, 'No installment plan was created')

    def test_a_nonexistent_template_id_is_refused(self):
        response = self.client.post(
            reverse('booking_create'),
            self._payload(self.plot_a, installment_template='999999'),
            follow=True)
        self.assertContains(response, 'No installment plan was created')

    def test_no_template_selected_still_creates_the_booking(self):
        response = self.client.post(
            reverse('booking_create'), self._payload(self.plot_a))
        self.assertEqual(response.status_code, 302)
        booking = Booking.objects.get(plot=self.plot_a)
        self.assertFalse(hasattr(booking, 'installment_plan'))

    def test_a_full_down_payment_template_is_refused_not_crashed(self):
        """Installment.amount has a strict > 0 constraint, so this used to raise
        IntegrityError — outside the DoesNotExist handler."""
        full = InstallmentPlanTemplate.objects.create(
            name='Full Payment', project=self.project_a, total_installments=1,
            frequency='monthly', down_payment_percentage=Decimal('100.00'))
        response = self.client.post(
            reverse('booking_create'),
            self._payload(self.plot_a, advance_paid='120000',
                          installment_template=full.pk),
            follow=True)
        booking = Booking.objects.get(plot=self.plot_a)
        self.assertFalse(hasattr(booking, 'installment_plan'))
        self.assertContains(response, 'nothing to schedule')

    def test_the_picker_labels_each_option_with_its_project(self):
        response = self.client.get(reverse('booking_create'))
        self.assertContains(response, 'Project A')
        self.assertContains(response, 'data-project=')


class PlanTemplatesApiTest(TemplatePickerBase):
    url = '/api/plan-templates/'

    def test_filters_to_the_plots_project(self):
        response = self.client.get(self.url, {'plot_id': self.plot_a.pk})
        data = response.json()
        names = [t['name'] for t in data['templates']]
        self.assertEqual(names, ['A 12 Monthly'])
        self.assertEqual(data['project']['name'], 'Project A')

    def test_filters_by_project_id(self):
        response = self.client.get(self.url, {'project_id': self.project_b.pk})
        names = [t['name'] for t in response.json()['templates']]
        self.assertEqual(names, ['B 6 Monthly'])

    def test_excludes_inactive_templates(self):
        self.template_a.is_active = False
        self.template_a.save(update_fields=['is_active'])
        response = self.client.get(self.url, {'plot_id': self.plot_a.pk})
        self.assertEqual(response.json()['templates'], [])

    def test_an_unknown_plot_returns_nothing_not_everything(self):
        """It used to fall through to an unfiltered list."""
        response = self.client.get(self.url, {'plot_id': '999999'})
        self.assertEqual(response.json()['templates'], [])

    def test_a_non_numeric_id_returns_nothing(self):
        self.assertEqual(
            self.client.get(self.url, {'plot_id': 'abc'}).json()['templates'], [])
        self.assertEqual(
            self.client.get(self.url, {'project_id': 'abc'}).json()['templates'], [])

    def test_plot_id_and_project_id_are_resolved_separately(self):
        """They shared one variable, so a project id that collided with a plot id
        resolved to the wrong project."""
        response = self.client.get(self.url, {'project_id': self.project_a.pk})
        self.assertEqual(response.json()['project']['name'], 'Project A')

    def test_no_params_returns_every_active_template(self):
        names = sorted(t['name'] for t in self.client.get(self.url).json()['templates'])
        self.assertEqual(names, ['A 12 Monthly', 'B 6 Monthly'])

    def test_payload_carries_the_project_and_display_frequency(self):
        row = self.client.get(self.url, {'plot_id': self.plot_a.pk}).json()['templates'][0]
        self.assertEqual(row['project_id'], self.project_a.pk)
        self.assertEqual(row['project_name'], 'Project A')
        self.assertEqual(row['frequency_display'], 'Monthly')

    def test_a_portal_customer_is_refused(self):
        """@login_required alone admitted portal customers."""
        portal_user = User.objects.create_user('tp-portal', 'p@e.com', 'pass12345')
        Customer.objects.create(
            first_name='P', last_name='C', phone='03007777777',
            cnic='66666-6666666-6', user=portal_user)
        self.client.force_login(portal_user)
        response = self.client.get(self.url, {'plot_id': self.plot_a.pk})
        self.assertEqual(response.status_code, 403)

    def test_anonymous_is_sent_to_login(self):
        self.client.logout()
        response = self.client.get(self.url, {'plot_id': self.plot_a.pk})
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response.url)
