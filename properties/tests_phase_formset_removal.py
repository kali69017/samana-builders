"""Removing a phase row on the project form.

The page builds the phase rows in the browser, and Django reads them back by
index — ``phases-0-*``, ``phases-1-*``, contiguously, with ``TOTAL_FORMS``
saying how many to expect. The Remove button used to pull a new row out of the
DOM without touching either, so the formset went looking for fields the browser
had never sent and answered with "This field is required." against inputs that
were no longer on the page. There was no way to fix those errors and no way to
submit; the only escape was reloading and starting again.

The repair is in the template's JavaScript, which these tests cannot execute.
What they pin is the contract it has to satisfy — what the server does with
each shape of POST — plus a guard that the two halves of the fix stay in the
template, since deleting either one silently restores the trap.
"""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.models import UserProfile

from .forms import ProjectPhaseFormSet
from .models import Project, ProjectPhase


def management_form(total, initial=0):
    return {
        'phases-TOTAL_FORMS': str(total),
        'phases-INITIAL_FORMS': str(initial),
        'phases-MIN_NUM_FORMS': '0',
        'phases-MAX_NUM_FORMS': '1000',
    }


def phase_fields(index, number, plots, rate, **extra):
    data = {
        f'phases-{index}-phase_number': str(number),
        f'phases-{index}-name': f'Phase {number}',
        f'phases-{index}-status': 'booking_open',
        f'phases-{index}-total_plots': str(plots),
        f'phases-{index}-price_per_marla': str(rate),
        f'phases-{index}-description': '',
        f'phases-{index}-launch_date': '',
    }
    data.update({f'phases-{index}-{k}': v for k, v in extra.items()})
    return data


class StaleTotalFormsTest(TestCase):
    """What the browser used to send after Add Phase then Remove."""

    def test_a_count_that_overshoots_the_posted_rows_is_rejected(self):
        """The bug, stated as the server sees it.

        TOTAL_FORMS says one row, no `phases-0-*` keys were sent. Django
        cannot tell this from a row the user left blank, so it validates a
        phantom phase and reports required-field errors the page cannot show.
        """
        formset = ProjectPhaseFormSet(management_form(1), prefix='phases')
        self.assertFalse(formset.is_valid())
        errors = formset.forms[0].errors
        for field in ('phase_number', 'name', 'status'):
            self.assertIn(field, errors)

    def test_the_corrected_count_validates(self):
        """What the fixed JavaScript sends instead."""
        formset = ProjectPhaseFormSet(management_form(0), prefix='phases')
        self.assertTrue(formset.is_valid(), formset.errors)
        self.assertEqual(len(formset.forms), 0)

    def test_rows_must_be_numbered_contiguously_from_zero(self):
        """Removing the first of two and leaving the survivor at index 1.

        Django reads `phases-0-*` first, finds nothing, and the surviving
        phase is silently ignored — which is why the fix renumbers the
        remaining rows rather than only decrementing the count.
        """
        data = management_form(1)
        data.update(phase_fields(1, 2, 7, 200000))     # survivor left at index 1
        formset = ProjectPhaseFormSet(data, prefix='phases')
        self.assertFalse(formset.is_valid())

        data = management_form(1)
        data.update(phase_fields(0, 2, 7, 200000))     # renumbered to index 0
        formset = ProjectPhaseFormSet(data, prefix='phases')
        self.assertTrue(formset.is_valid(), formset.errors)


class PhaseRemovalThroughTheViewTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('pm', 'pm@example.com', 'pass12345')
        UserProfile.objects.update_or_create(
            user=self.user, defaults={'role': 'management'})
        self.client.force_login(self.user)

    def _create_payload(self, phases):
        data = {'name': 'Formset Project', 'location': 'Karachi',
                'status': 'booking_open', 'description': ''}
        data.update(management_form(len(phases)))
        for index, (number, plots, rate) in enumerate(phases):
            data.update(phase_fields(index, number, plots, rate))
        data['total_plots'] = str(sum(p[1] for p in phases))
        return data

    def test_the_surviving_phase_is_the_one_that_is_saved(self):
        """Remove the first of two: the second must be what lands.

        With the indices left as they were, the survivor sat at `phases-1-*`
        and was dropped — the project would save with the phase the user
        deleted, or with none at all.
        """
        response = self.client.post(
            reverse('project_create'), self._create_payload([(2, 7, 200000)]))
        self.assertEqual(response.status_code, 302)
        project = Project.objects.get(name='Formset Project')
        phases = list(project.phases.all())
        self.assertEqual(len(phases), 1)
        self.assertEqual(phases[0].total_plots, 7)
        self.assertEqual(phases[0].phase_number, 2)

    def test_removing_the_only_phase_is_refused_with_a_readable_reason(self):
        self.client.post(reverse('project_create'),
                         self._create_payload([(1, 5, 100000)]))
        project = Project.objects.get(name='Formset Project')
        phase = project.phases.get()

        data = {'name': project.name, 'location': project.location,
                'status': 'booking_open', 'description': '',
                'total_plots': '5'}
        data.update(management_form(1, initial=1))
        data.update(phase_fields(0, 1, 5, 100000))
        data[f'phases-0-id'] = str(phase.pk)
        data[f'phases-0-DELETE'] = 'on'

        response = self.client.post(
            reverse('project_edit', args=[project.pk]), data, follow=True)
        self.assertContains(response, 'at least one phase')
        self.assertTrue(ProjectPhase.objects.filter(pk=phase.pk).exists(),
                        'the phase was deleted despite the refusal')


class TemplateKeepsBothHalvesOfTheFixTest(TestCase):
    """The repair lives in JavaScript; this is what stops it being undone.

    Dropping either half restores the original trap silently — the page still
    renders, nothing throws, and it only misbehaves once somebody removes a
    phase and presses Save.
    """

    def _script(self):
        import os

        from django.conf import settings

        path = os.path.join(settings.BASE_DIR, 'templates', 'project_form.html')
        with open(path, encoding='utf-8') as handle:
            return handle.read()

    def test_removing_a_row_renumbers_and_recounts(self):
        script = self._script()
        self.assertIn('function reindexForms', script)
        self.assertIn('totalInput.value = cards.length', script,
                      'TOTAL_FORMS is no longer kept in step with the rows')
        self.assertIn('reindexForms();', script,
                      'reindexForms is defined but never called')

    def test_a_phase_pending_removal_can_be_put_back(self):
        script = self._script()
        self.assertIn('Undo remove', script,
                      'a refused save leaves DELETE ticked with no way to undo it')
        self.assertIn('Will be removed on save', script,
                      'a phase marked for deletion looks untouched')
