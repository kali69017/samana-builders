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


class OneControlPerFieldTest(TestCase):
    """Only one project control is visible, but the other is still there.

    The search box and the <select> were both on screen, which is two inputs
    for one value — the sort of thing that leaves a user wondering which one
    counts. The select is now hidden *by the script*, after the combobox has
    wired itself up.
    """

    def setUp(self):
        self.user = User.objects.create_user('pm3', 'pm3@example.com', 'pass12345')
        UserProfile.objects.update_or_create(
            user=self.user, defaults={'role': 'management'})
        self.client.force_login(self.user)

    def _page(self):
        return self.client.get(reverse('plot_create')).content.decode()

    def test_the_select_ships_visible_and_is_hidden_by_script(self):
        """Hiding it in the template or in CSS would strand a no-JS user.

        They would see no project control at all: the combobox is only usable
        with scripting, and the select would already be gone.
        """
        html = self._page()
        self.assertIn('id="project-select-fallback"', html)
        marker = html.index('id="project-select-fallback"')
        tag_end = html.index('>', marker)
        self.assertNotIn('hidden', html[marker:tag_end],
                         'the fallback is hidden before any script runs')
        self.assertIn("getElementById('project-select-fallback')", html)
        self.assertIn('fallback.hidden = true', html)

    def test_the_project_error_sits_outside_the_hidden_block(self):
        """Or a required-project error would be invisible once JS hides it.

        Posting without a project is the case that matters: the message
        belongs to the `project` field, whose <select> is hidden by then.
        """
        response = self.client.post(reverse('plot_create'), {
            'plot_number': 'A-8', 'plot_type': 'residential',
            'size_unit': 'marla', 'size_value': '5',
            'price': '100000', 'holding_deposit': '10000',
            'status': 'available',
        })
        html = response.content.decode()
        # Target the project error by id. Matching on the message text alone
        # found the summary at the top of the page instead, which made an
        # earlier version of this test pass against the broken layout.
        error_at = html.index('id="project-error"')
        fallback_at = html.index('id="project-select-fallback"')
        self.assertLess(
            error_at, fallback_at,
            'the project error is rendered inside the block the script hides, '
            'so the user would be bounced back with nothing explaining why')
        self.assertIn('This field is required',
                      html[error_at:fallback_at],
                      'the project error element is empty')

    def test_a_missing_project_still_reports_itself(self):
        response = self.client.post(reverse('plot_create'), {
            'plot_number': 'A-9', 'plot_type': 'residential',
            'size_unit': 'marla', 'size_value': '5',
            'price': '100000', 'holding_deposit': '10000',
            'status': 'available',
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn('project', response.context['form'].errors)
