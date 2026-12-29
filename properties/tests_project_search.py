"""The project search box on the plot form.

It used to rewrite the <select>'s option list on every keystroke and do
nothing else. A <select> is closed until you click it, so typing produced no
visible change at all and the box read as broken — which is exactly how it was
reported. It also wiped and rebuilt the options, dropping any existing choice.

It is now a combobox that shows the matches underneath the input. The
behaviour is JavaScript, which this suite cannot run; what is pinned here is
the markup it needs, that the <select> is still the field the form posts, and
that the page keeps working for someone with scripting off.
"""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.models import UserProfile

from .models import Plot, Project, ProjectPhase


class ProjectSearchMarkupTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('pm2', 'pm2@example.com', 'pass12345')
        UserProfile.objects.update_or_create(
            user=self.user, defaults={'role': 'management'})
        self.client.force_login(self.user)
        self.project = Project.objects.create(
            name='Gold City Housing Scheme', location='Karachi',
            total_plots=10, status='booking_open')
        self.phase = ProjectPhase.objects.create(
            project=self.project, phase_number=1, name='Phase 1',
            total_plots=10, price_per_marla=500000)

    def _page(self):
        response = self.client.get(reverse('plot_create'))
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_the_search_box_has_a_list_to_render_suggestions_into(self):
        html = self._page()
        self.assertIn('id="project-search"', html)
        self.assertIn('id="project-suggestions"', html,
                      'there is nowhere for the suggestions to appear')
        self.assertIn('role="combobox"', html)
        self.assertIn('role="listbox"', html)

    def test_the_select_is_still_the_posted_field(self):
        """The combobox writes into it; it is not decoration.

        If the name ever moves to the search input, every plot would be
        submitted with a project name where the view expects a primary key.
        """
        html = self._page()
        self.assertIn('name="project"', html)
        self.assertNotIn('name="project-search"', html)

    def test_the_project_still_posts_from_the_select_alone(self):
        """Scripting off, or a screen reader driving the select directly."""
        response = self.client.post(reverse('plot_create'), {
            'project': self.project.pk, 'phase': self.phase.pk,
            'plot_number': 'A-1', 'plot_type': 'residential',
            'size_unit': 'marla', 'size_value': '5',
            'price': '2500000', 'holding_deposit': '250000',
            'status': 'available',
        })
        self.assertEqual(response.status_code, 302, getattr(response, 'context', None)
                         and response.context['form'].errors)
        plot = Plot.objects.get(plot_number='A-1')
        self.assertEqual(plot.project_id, self.project.pk)


class ProjectSearchScriptTest(TestCase):
    """Guards on the script itself; losing any of these restores the fault."""

    def _script(self):
        import os

        from django.conf import settings

        path = os.path.join(settings.BASE_DIR, 'templates', 'plot_form.html')
        with open(path, encoding='utf-8') as handle:
            return handle.read()

    def test_suggestions_are_rendered_rather_than_the_select_rewritten(self):
        script = self._script()
        self.assertIn('combo-option', script,
                      'nothing renders a suggestion row')
        self.assertNotIn("projectSel.innerHTML = ''", script,
                         'the old handler is back: it rebuilds the select and '
                         'shows the user nothing')

    def test_choosing_a_suggestion_notifies_the_select(self):
        """The phase dropdown is filled by the select's change handler.

        Assigning .value in script does not fire change, so without the
        dispatch the project would be set and the phase list left empty.
        """
        script = self._script()
        self.assertIn("dispatchEvent(new Event('change'", script)

    def test_the_keyboard_can_drive_it(self):
        script = self._script()
        for key in ('ArrowDown', 'ArrowUp', 'Enter', 'Escape'):
            self.assertIn(key, script, f'{key} is not handled')

    def test_a_suggestion_is_taken_on_mousedown_not_click(self):
        """blur fires before click and closes the list, eating the choice."""
        script = self._script()
        self.assertIn("addEventListener('mousedown'", script)
