"""Marla and square yards, for both sizes and phase rates.

Sizes already accepted either unit. What was missing was the *rate*: a phase
could only be quoted per marla, and square yards were never displayed anywhere
even though the data to do it was already stored.

The design point these tests defend: `price_per_marla` stays the single stored,
authoritative rate. `rate_unit` / `rate_value` only record how it was entered.
Everything that calculates a price still reads `price_per_marla` and none of it
changed — which is why a per-square-yard phase prices its plots correctly
without a single pricing code path knowing square yards exist.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from core.models import UserProfile

from .forms import PlotForm, ProjectPhaseForm
from .models import (
    MARLA_TO_SQFT, MARLA_TO_SQYARD, SQYARD_TO_SQFT, Plot, Project,
    ProjectPhase, resolve_rate,
)


class ConversionTest(TestCase):
    def test_a_marla_is_exactly_thirty_point_two_five_square_yards(self):
        """272.25 / 9 = 30.25 with no remainder.

        The whole design leans on this: a rate typed per square yard converts
        to a per-marla rate exactly, so nothing is lost by storing only the
        per-marla figure.
        """
        self.assertEqual(MARLA_TO_SQYARD, Decimal('30.25'))
        self.assertEqual(MARLA_TO_SQFT / SQYARD_TO_SQFT, MARLA_TO_SQYARD)

    def test_a_square_yard_rate_converts_exactly(self):
        self.assertEqual(resolve_rate('sqyards', Decimal('100000')),
                         Decimal('3025000.00'))
        self.assertEqual(resolve_rate('sqyards', Decimal('12345.67')),
                         Decimal('373456.52'))

    def test_a_marla_rate_passes_straight_through(self):
        self.assertEqual(resolve_rate('marla', Decimal('3025000')),
                         Decimal('3025000.00'))

    def test_an_unknown_unit_is_read_as_marla(self):
        """A blank or junk unit must never silently multiply the rate by 30.25."""
        for unit in ('', None, 'marlas', 'sqft'):
            with self.subTest(unit=unit):
                self.assertEqual(resolve_rate(unit, Decimal('1000')),
                                 Decimal('1000.00'))


class PhaseRateModelTest(TestCase):
    def setUp(self):
        self.project = Project.objects.create(
            name='Karachi Heights', location='Karachi', total_plots=10,
            status='booking_open')

    def _phase(self, **kwargs):
        defaults = dict(project=self.project, phase_number=1, name='Phase 1',
                        total_plots=10, price_per_marla=Decimal('3025000'))
        defaults.update(kwargs)
        return ProjectPhase.objects.create(**defaults)

    def test_an_existing_phase_reads_as_marla(self):
        """Every phase that existed before this change has a null rate_value.

        It must read exactly as it always did — this is what makes the change
        safe with no data migration.
        """
        phase = self._phase()
        self.assertEqual(phase.rate_unit, 'marla')
        self.assertIsNone(phase.rate_value)
        self.assertEqual(phase.entered_rate, Decimal('3025000'))
        self.assertEqual(phase.rate_display, 'Rs. 3,025,000.00 / marla')

    def test_a_square_yard_phase_reports_the_figure_that_was_typed(self):
        phase = self._phase(rate_unit='sqyards', rate_value=Decimal('100000'))
        self.assertEqual(phase.entered_rate, Decimal('100000'))
        self.assertEqual(phase.rate_display, 'Rs. 100,000.00 / sq yd')

    def test_price_per_sqyard_is_always_derivable(self):
        self.assertEqual(self._phase().price_per_sqyard, Decimal('100000.00'))

    def test_entered_rate_falls_back_when_rate_value_no_longer_reconciles(self):
        """`price_per_marla` is authoritative; `rate_value` is a convenience.

        A fixture, the seed command or a hand-run data fix can write
        `price_per_marla` directly and leave `rate_value` stale. The stored
        rate must win, or the edit form would show a figure that disagrees
        with the price plots are actually being sold at.
        """
        phase = self._phase(rate_unit='sqyards', rate_value=Decimal('100000'))
        phase.price_per_marla = Decimal('6050000')  # rate doubled elsewhere
        phase.save(update_fields=['price_per_marla'])
        phase.refresh_from_db()
        self.assertEqual(phase.entered_rate, Decimal('200000.00'))

    def test_a_zero_rate_does_not_divide_by_anything_silly(self):
        phase = self._phase(price_per_marla=Decimal('0'))
        self.assertEqual(phase.price_per_sqyard, Decimal('0.00'))


class PhaseRateFormTest(TestCase):
    def setUp(self):
        self.project = Project.objects.create(
            name='Gold City', location='Lahore', total_plots=10,
            status='booking_open')

    def _data(self, **overrides):
        data = {
            'project': self.project.pk, 'phase_number': '1',
            'name': 'Phase 1', 'description': '', 'launch_date': '',
            'total_plots': '10', 'status': 'booking_open',
        }
        data.update(overrides)
        return data

    def test_a_square_yard_rate_is_stored_per_marla(self):
        form = ProjectPhaseForm(self._data(
            rate_value='100000', rate_unit='sqyards'))
        self.assertTrue(form.is_valid(), form.errors)
        phase = form.save()
        self.assertEqual(phase.price_per_marla, Decimal('3025000.00'))
        self.assertEqual(phase.rate_unit, 'sqyards')
        self.assertEqual(phase.rate_value, Decimal('100000'))

    def test_a_marla_rate_is_stored_unchanged(self):
        form = ProjectPhaseForm(self._data(
            rate_value='250000', rate_unit='marla'))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().price_per_marla, Decimal('250000.00'))

    def test_price_per_marla_alone_still_works(self):
        """The backwards-compatibility guard, and the reason it is here.

        Around sixty existing callers — tests, fixtures, both seed commands —
        post `price_per_marla` with no rate fields at all. Breaking them would
        have meant editing sixty call sites to ship a UI change.
        """
        form = ProjectPhaseForm(self._data(price_per_marla='250000'))
        self.assertTrue(form.is_valid(), form.errors)
        phase = form.save()
        self.assertEqual(phase.price_per_marla, Decimal('250000.00'))
        self.assertEqual(phase.rate_unit, 'marla')

    def test_a_posted_rate_wins_over_a_posted_price_per_marla(self):
        """The visible control beats the hidden one it derives.

        The browser posts both; if they ever disagree — a stale hidden value
        left by a JS error — the figure the user can actually see must win.
        """
        form = ProjectPhaseForm(self._data(
            rate_value='100000', rate_unit='sqyards', price_per_marla='999'))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().price_per_marla, Decimal('3025000.00'))

    def test_no_rate_at_all_is_refused(self):
        form = ProjectPhaseForm(self._data())
        self.assertFalse(form.is_valid())
        self.assertIn('rate_value', form.errors)

    def test_a_zero_or_negative_rate_is_refused(self):
        for value in ('0', '-5'):
            with self.subTest(value=value):
                form = ProjectPhaseForm(self._data(
                    rate_value=value, rate_unit='marla'))
                self.assertFalse(form.is_valid())
                self.assertIn('rate_value', form.errors)

    def test_the_error_lands_on_a_field_the_user_can_see(self):
        """`price_per_marla` is a HiddenInput, and an error on a hidden input
        renders nowhere — the page would reject the save with no explanation."""
        form = ProjectPhaseForm(self._data())
        self.assertFalse(form.is_valid())
        self.assertNotIn('price_per_marla', form.errors)
        self.assertTrue(form.fields['rate_value'].widget.input_type != 'hidden')

    def test_editing_a_square_yard_phase_shows_the_typed_figure(self):
        """Not the recurring decimal that re-deriving it would produce."""
        phase = ProjectPhase.objects.create(
            project=self.project, phase_number=2, name='Phase 2',
            total_plots=5, price_per_marla=Decimal('3025000'),
            rate_unit='sqyards', rate_value=Decimal('100000'))
        form = ProjectPhaseForm(instance=phase)
        self.assertEqual(form['rate_value'].value(), Decimal('100000'))

    def test_editing_a_marla_phase_shows_its_per_marla_rate(self):
        phase = ProjectPhase.objects.create(
            project=self.project, phase_number=3, name='Phase 3',
            total_plots=5, price_per_marla=Decimal('250000'))
        form = ProjectPhaseForm(instance=phase)
        self.assertEqual(form['rate_value'].value(), Decimal('250000'))


class PlotSizeDisplayTest(TestCase):
    def setUp(self):
        self.project = Project.objects.create(
            name='Riverside', location='Lahore', total_plots=5,
            status='booking_open')
        self.phase = ProjectPhase.objects.create(
            project=self.project, phase_number=1, name='Phase 1',
            total_plots=5, price_per_marla=Decimal('100000'))

    def _plot(self, marla, sqft):
        return Plot.objects.create(
            project=self.project, phase=self.phase, plot_number='A-1',
            size_marla=Decimal(marla), size_sqft=Decimal(sqft),
            price=Decimal('500000'), status='available')

    def test_square_yards_are_derived_from_square_feet(self):
        self.assertEqual(self._plot('5', '1361.25').size_sqyards,
                         Decimal('151.25'))

    def test_both_units_are_shown(self):
        self.assertEqual(self._plot('5', '1361.25').size_display,
                         '5 Marla · 151.25 sq yd')

    def test_trailing_zeros_are_not_shown(self):
        """`5.00 Marla` reads like a precision claim nobody made."""
        self.assertEqual(self._plot('5.00', '1361.25').size_display,
                         '5 Marla · 151.25 sq yd')

    def test_a_large_size_is_not_rendered_in_scientific_notation(self):
        """Decimal.normalize() turns 3000 into 3E+3; the format must undo it."""
        plot = self._plot('3000', '816750')
        self.assertIn('3000 Marla', plot.size_display)
        self.assertNotIn('E+', plot.size_display)

    def test_a_plot_with_no_square_footage_falls_back_to_marla(self):
        """`size_sqft` is nullable and older rows do not carry it."""
        plot = Plot.objects.create(
            project=self.project, phase=self.phase, plot_number='A-2',
            size_marla=Decimal('5'), size_sqft=None,
            price=Decimal('500000'), status='available')
        self.assertEqual(plot.size_sqyards, Decimal('151.25'))
        self.assertEqual(plot.size_display, '5 Marla · 151.25 sq yd')

    def test_square_feet_is_preferred_over_the_rounded_marla(self):
        """240 sq yd stores 2160 sq ft exactly but only 7.93 marla.

        Converting back from the rounded marla gives 239.88 — so the buyer's
        own figure would not survive a round trip through the plot list.
        """
        plot = Plot.objects.create(
            project=self.project, phase=self.phase, plot_number='A-3',
            size_marla=Decimal('7.93'), size_sqft=Decimal('2160'),
            price=Decimal('500000'), status='available')
        self.assertEqual(plot.size_sqyards, Decimal('240.00'))
        plot.size_sqft = None
        self.assertEqual(plot.size_sqyards, Decimal('239.88'))

    def test_a_plot_with_no_size_at_all_renders_nothing_silly(self):
        plot = Plot(project=self.project, phase=self.phase, plot_number='A-4',
                    size_marla=None, size_sqft=None, price=Decimal('500000'))
        self.assertIsNone(plot.size_sqyards)


class SquareYardPhasePricesPlotsTest(TestCase):
    """The point of the whole change: a square-yard phase prices plots right.

    No pricing code knows square yards exist — it reads `price_per_marla`, as
    it always has. That is what makes this safe.
    """

    def setUp(self):
        self.project = Project.objects.create(
            name='Karachi Heights', location='Karachi', total_plots=10,
            status='booking_open')
        self.phase = ProjectPhase.objects.create(
            project=self.project, phase_number=1, name='Phase 1',
            total_plots=10, price_per_marla=resolve_rate('sqyards', 100000),
            rate_unit='sqyards', rate_value=Decimal('100000'))

    def test_a_plot_sized_in_square_yards_prices_off_the_square_yard_rate(self):
        """240 sq yd at Rs. 100,000/sq yd is Rs. 24,000,000.

        This once expected 23,988,250, the result of rounding the size to 7.93
        marla first. That was the bug, recorded as if it were correct.
        """
        form = PlotForm({
            'plot_number': 'B-12', 'project': self.project.pk,
            'phase': self.phase.pk, 'plot_type': 'residential',
            'size_unit': 'sqyards', 'size_value': '240',
            'price': '', 'holding_deposit': '50000', 'status': 'available',
        })
        form.fields['price'].required = False
        self.assertTrue(form.is_valid(), form.errors)
        plot = form.save()
        self.assertEqual(plot.size_marla, Decimal('7.93'))
        self.assertEqual(plot.size_sqyards, Decimal('240.00'))
        self.assertEqual(plot.price, Decimal('24000000.00'))
        self.assertFalse(plot.price_overridden)

    def test_the_price_the_browser_fills_in_is_not_an_override(self):
        form = PlotForm({
            'plot_number': 'B-13', 'project': self.project.pk,
            'phase': self.phase.pk, 'plot_type': 'residential',
            'size_unit': 'sqyards', 'size_value': '120',
            'price': '12000000.00', 'holding_deposit': '50000', 'status': 'available',
        })
        self.assertTrue(form.is_valid(), form.errors)
        self.assertFalse(form.save().price_overridden)

    def test_a_plot_sized_in_marla_keeps_the_marla_arithmetic(self):
        self.assertEqual(
            self.phase.price_for_size(Decimal('3.33'), Decimal('906.59'), 'marla'),
            Decimal('10073250.00'))

    def test_the_api_prices_it_the_same(self):
        user = User.objects.create_user('sqapi', 's@example.com', 'pass12345')
        UserProfile.objects.update_or_create(user=user, defaults={'role': 'admin'})
        api = APIClient()
        api.force_authenticate(user)
        response = api.post('/api/plots/', {
            'plot_number': 'B-14', 'project': self.project.pk, 'phase': self.phase.pk,
            'plot_type': 'residential', 'size_unit': 'sqyards', 'size_value': '240',
            'holding_deposit': '50000', 'status': 'available'}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Plot.objects.get(plot_number='B-14').price, Decimal('24000000.00'))


class PhaseRateApiTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('mgr', 'm@example.com', 'pass12345')
        UserProfile.objects.update_or_create(
            user=self.user, defaults={'role': 'management'})
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.project = Project.objects.create(
            name='Seaview', location='Karachi', total_plots=10,
            status='booking_open')

    def _post(self, **rate):
        payload = {'project': self.project.pk, 'phase_number': 1,
                   'name': 'Phase 1', 'total_plots': 10,
                   'status': 'booking_open'}
        payload.update(rate)
        return self.client.post('/api/project-phases/', payload, format='json')

    def test_a_square_yard_rate_is_accepted_and_converted(self):
        response = self._post(rate_value='100000', rate_unit='sqyards')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Decimal(response.data['price_per_marla']),
                         Decimal('3025000.00'))
        self.assertEqual(response.data['rate_unit'], 'sqyards')

    def test_price_per_marla_alone_still_works(self):
        response = self._post(price_per_marla='250000')
        self.assertEqual(response.status_code, 201, response.data)
        phase = ProjectPhase.objects.get(pk=response.data['id'])
        self.assertEqual(phase.price_per_marla, Decimal('250000.00'))
        self.assertEqual(phase.rate_unit, 'marla')

    def test_neither_is_refused(self):
        response = self._post()
        self.assertEqual(response.status_code, 400)
        self.assertIn('price_per_marla', response.data)

    def test_a_zero_rate_value_is_refused(self):
        response = self._post(rate_value='0', rate_unit='sqyards')
        self.assertEqual(response.status_code, 400)
        self.assertIn('rate_value', response.data)

    def test_the_square_yard_rate_is_exposed_for_reading(self):
        self._post(price_per_marla='3025000')
        response = self.client.get('/api/project-phases/')
        row = response.data['results'][0] if 'results' in response.data else response.data[0]
        self.assertEqual(Decimal(row['price_per_sqyard']), Decimal('100000.00'))

    def test_a_patch_that_touches_no_rate_leaves_it_alone(self):
        created = self._post(rate_value='100000', rate_unit='sqyards')
        pk = created.data['id']
        response = self.client.patch(f'/api/project-phases/{pk}/',
                                     {'name': 'Renamed'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        phase = ProjectPhase.objects.get(pk=pk)
        self.assertEqual(phase.price_per_marla, Decimal('3025000.00'))
        self.assertEqual(phase.rate_unit, 'sqyards')


class ReviewedRateBugsTest(PhaseRateApiTest):
    """Found by review after the unit choice shipped."""

    def _phase(self, **kwargs):
        defaults = dict(project=self.project, phase_number=1, name='P1', total_plots=10,
                        price_per_marla=Decimal('3025000'), rate_value=Decimal('100000'),
                        rate_unit='sqyards')
        defaults.update(kwargs)
        return ProjectPhase.objects.create(**defaults)

    def _rate(self, phase):
        phase.refresh_from_db()
        return phase.price_per_marla, phase.rate_value, phase.rate_unit

    def _patch(self, phase, **data):
        return self.client.patch(f'/api/project-phases/{phase.pk}/', data, format='json')

    def _patch_nested(self, phase, **data):
        item = {'id': phase.pk, 'phase_number': 1, 'name': 'Renamed', 'total_plots': 10, **data}
        return self.client.patch(f'/api/projects/{self.project.pk}/',
                                 {'phases': [item]}, format='json')

    def test_a_phase_from_before_the_change_shows_its_rate_on_the_page(self):
        phase = self._phase(price_per_marla=Decimal('250000'), rate_value=None,
                            rate_unit='marla')
        from django.test import Client
        web = Client()
        web.force_login(self.user)
        page = web.get(reverse('project_edit', args=[self.project.pk]))
        self.assertRegex(page.content.decode(),
                         r'name="phases-0-rate_value" value="250000\.00"')
        self.assertEqual(ProjectPhaseForm(instance=phase)['rate_value'].value(),
                         Decimal('250000'))

    def test_a_nested_rate_keeps_the_phases_own_unit(self):
        phase = self._phase()
        self.assertEqual(self._patch_nested(phase, rate_value='110000').status_code, 200)
        self.assertEqual(self._rate(phase)[0], Decimal('3327500'))

    def test_a_nested_edit_need_not_resend_the_price(self):
        phase = self._phase()
        self.assertEqual(self._patch_nested(phase).status_code, 200)
        self.assertEqual(phase.price_per_marla, self._rate(phase)[0])
        self.assertEqual(phase.name, 'Renamed')

    def test_sending_back_a_read_object_applies_the_changed_price(self):
        phase = self._phase(price_per_marla=Decimal('100000'), rate_unit='marla')
        url = f'/api/project-phases/{phase.pk}/'
        data = dict(self.client.get(url).data, price_per_marla='120000')
        self.assertEqual(self.client.put(url, data, format='json').status_code, 200)
        self.assertEqual(self._rate(phase), (Decimal('120000'), Decimal('120000'), 'marla'))

    def test_sending_back_an_unchanged_object_changes_nothing(self):
        phase = self._phase()
        url = f'/api/project-phases/{phase.pk}/'
        before = self._rate(phase)
        self.assertEqual(
            self.client.put(url, dict(self.client.get(url).data), format='json').status_code, 200)
        self.assertEqual(self._rate(phase), before)

    def test_a_lone_unit_is_refused(self):
        phase = self._phase()
        response = self._patch(phase, rate_unit='marla')
        self.assertEqual(response.status_code, 400)
        self.assertIn('rate_unit', response.data)

    def test_contradicting_figures_are_refused(self):
        response = self._patch(self._phase(), rate_value='5', price_per_marla='7')
        self.assertEqual(response.status_code, 400)

    def test_an_oversized_rate_is_a_message_not_a_crash(self):
        response = self._post(rate_value='999999999999.00', rate_unit='sqyards')
        self.assertEqual(response.status_code, 400)
        self.assertIn('rate_value', response.data)

    def test_the_plot_list_sorts_on_marla(self):
        phase = self._phase()
        Plot.objects.create(project=self.project, phase=phase, plot_number='S-1',
                            size_marla=Decimal('7.93'), size_sqft=Decimal('2160'),
                            price=Decimal('1'), status='available')
        from django.test import Client
        web = Client()
        web.force_login(self.user)
        self.assertContains(web.get(reverse('properties')), 'data-sort="7.93"')

    def test_a_square_yard_unit_with_a_marla_price_is_refused(self):
        response = self._post(rate_unit='sqyards', price_per_marla='100000')
        self.assertEqual(response.status_code, 400)
        self.assertIn('rate_unit', response.data)

    def test_a_square_yard_phase_is_not_silently_turned_into_a_marla_one(self):
        phase = self._phase()
        url = f'/api/project-phases/{phase.pk}/'
        data = dict(self.client.get(url).data, price_per_marla='3327500')
        self.assertEqual(self.client.put(url, data, format='json').status_code, 400)
        self.assertEqual(self._rate(phase)[2], 'sqyards')
