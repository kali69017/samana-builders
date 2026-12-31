"""Plots are listed under their project, not as a flat list (meeting notes, 2026-12).

> "Project name should appear before plot selection, with plots listed under
> their respective projects instead of separate project selection."

Before this, `booking_form.html` rendered a flat `<select>` whose option labels
came from `Plot.__str__` — `"{project.name} - {plot_number}"` — so the project
name was repeated on every single row rather than used as a heading, and there
was no `<optgroup>` anywhere in the codebase.

Two properties are load-bearing and have their own tests below:

* the submitted value is still a plain plot pk, so the booking form's existing
  price-autofill and plan-template JavaScript keeps working untouched;
* the grouping is built from whatever queryset the form assigns, so
  `BookingForm`'s deliberate carve-out — re-adding this booking's own plot when
  editing a booking whose project has since closed — survives.
"""
import re
from decimal import Decimal

from django.test import TestCase

from bookings.forms import BookingForm, ReservationForm
from bookings.models import Booking
from customers.models import Customer
from properties.models import Plot, Project


def plot_in(project, number, block='', price='1000000'):
    return Plot.objects.create(
        project=project, plot_number=number, block=block,
        size_marla=Decimal('5'), price=Decimal(price),
        holding_deposit=Decimal('10000'), status='available')


class GroupedPlotPickerTests(TestCase):
    def setUp(self):
        # Deliberately created so alphabetical order differs from id order —
        # Plot.Meta.ordering is by project *id*, which is why the iterator
        # re-orders by project name.
        self.zed = Project.objects.create(
            name='Zed Gardens', location='Lahore', status='booking_open')
        self.alpha = Project.objects.create(
            name='Alpha Heights', location='Karachi', status='booking_open')
        self.z1 = plot_in(self.zed, 'Z-1')
        self.a1 = plot_in(self.alpha, 'A-1', block='A')
        self.a2 = plot_in(self.alpha, 'A-2', block='A')

    def rendered(self, form=None):
        return str((form or BookingForm())['plot'])

    def groups(self, html):
        return re.findall(r'<optgroup label="([^"]+)">', html)

    def test_the_picker_renders_optgroups(self):
        self.assertIn('<optgroup', self.rendered())

    def test_each_project_is_a_group(self):
        groups = self.groups(self.rendered())
        self.assertIn('Alpha Heights', groups)
        self.assertIn('Zed Gardens', groups)

    def test_groups_are_ordered_by_project_name(self):
        """Not by project id, which is what Plot.Meta.ordering gives."""
        groups = self.groups(self.rendered())
        self.assertEqual(groups, sorted(groups))
        self.assertLess(groups.index('Alpha Heights'), groups.index('Zed Gardens'))

    def test_the_option_label_no_longer_repeats_the_project_name(self):
        """It is the group heading now, so repeating it is noise."""
        html = self.rendered()
        labels = re.findall(r'<option value="\d+"[^>]*>([^<]+)</option>', html)
        plot_labels = [l for l in labels if 'Select a plot' not in l]
        self.assertTrue(plot_labels)
        for label in plot_labels:
            self.assertNotIn('Alpha Heights', label)
            self.assertNotIn('Zed Gardens', label)

    def test_the_label_carries_what_the_user_needs_to_choose(self):
        """Plot number, size and price.

        The size is now rendered by `Plot.size_display`, which shows both
        units — "5 Marla · 151.25 sq yd". This assertion used to look for a
        lowercase "marla" and broke on the capital M when that landed; both
        units are asserted here so the test fails if either one goes missing
        rather than merely if the casing changes.
        """
        html = self.rendered()
        self.assertIn('A-1', html)
        self.assertIn('5 Marla', html)
        self.assertIn('151.25 sq yd', html)
        self.assertIn('Rs.', html)

    def test_the_submitted_value_is_still_a_plot_pk(self):
        """What keeps the existing booking-form JavaScript working."""
        html = self.rendered()
        self.assertIn(f'value="{self.a1.pk}"', html)

    def test_plot_dunder_str_is_unchanged(self):
        """Audit descriptions, the admin and booking_detail all render it."""
        self.assertEqual(str(self.a1), 'Alpha Heights - A-1')

    def test_a_closed_project_contributes_no_group(self):
        closed = Project.objects.create(
            name='Closed Estate', location='Lahore', status='completed')
        plot_in(closed, 'C-1')
        self.assertNotIn('Closed Estate', self.groups(self.rendered()))

    def test_the_reservation_picker_is_grouped_too(self):
        html = str(ReservationForm()['plot'])
        self.assertIn('<optgroup', html)
        self.assertIn('Alpha Heights', self.groups(html))


class EditCarveOutTests(TestCase):
    """Editing a booking whose project has since closed must still work."""

    def setUp(self):
        self.project = Project.objects.create(
            name='Soon Closed', location='Lahore', status='booking_open')
        self.plot = plot_in(self.project, 'SC-1')
        self.customer = Customer.objects.create(
            first_name='Edit', last_name='Case', cnic='55555-5555555-5',
            phone='03005555555', email='edit@example.com')
        self.booking = Booking.objects.create(
            customer=self.customer, plot=self.plot,
            total_amount=Decimal('1000000'), advance_paid=Decimal('10000'),
            source='walk_in')
        self.plot.status = 'booked'
        self.plot.save()
        self.project.status = 'completed'
        self.project.save()

    def test_the_bookings_own_plot_survives_the_grouping(self):
        """The carve-out would be silently lost if the iterator re-derived the
        queryset instead of grouping the one the form assigns."""
        html = str(BookingForm(instance=self.booking)['plot'])
        self.assertIn(f'value="{self.plot.pk}"', html)
        self.assertIn('Soon Closed', re.findall(r'<optgroup label="([^"]+)">', html))

    def test_that_plot_is_absent_from_a_fresh_create_form(self):
        html = str(BookingForm()['plot'])
        self.assertNotIn(f'value="{self.plot.pk}"', html)

    def test_the_edit_form_still_validates(self):
        form = BookingForm(instance=self.booking, data={
            'customer': self.customer.pk,
            'plot': self.plot.pk,
            'total_amount': '1000000',
            'advance_paid': '10000',
            'source': 'walk_in',
            'notes': 'edited',
        })
        self.assertTrue(form.is_valid(), form.errors)
