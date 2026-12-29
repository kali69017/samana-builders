"""Long dropdowns are searchable; the plot form carries no copy of its own.

The project menu on the plot form used to rewrite the <select>'s options on
every keystroke and do nothing else — a <select> is closed until you click it,
so typing produced no visible change and the box read as broken.

The repair now lives in `static/js/searchable-select.js`, applied to every long
dropdown in the ERP from `base.html`. This file checks that the plot form no
longer carries a private implementation, and that the field it governs still
posts the way the server expects. The component's own contract is pinned in
`core/tests_searchable_select.py`.
"""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.models import UserProfile

from .models import Plot, Project, ProjectPhase


class PlotFormProjectFieldTest(TestCase):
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

    def test_the_project_field_is_a_plain_select(self):
        """The shared component enhances it; the template must not pre-empt it.

        A second implementation here would be two things to fix whenever the
        behaviour changes, and the two would drift.
        """
        html = self._page()
        self.assertIn('name="project"', html)
        for leftover in ('project-suggestions', 'project-select-fallback',
                         'combo-option', 'id="project-search"'):
            self.assertNotIn(
                leftover, html,
                f'{leftover} is back: the plot form has its own combobox again')

    def test_the_shared_component_is_loaded_on_the_page(self):
        self.assertIn('searchable-select.js', self._page())

    def test_the_project_still_posts_from_the_select(self):
        """Scripting off, or a screen reader driving the select directly."""
        response = self.client.post(reverse('plot_create'), {
            'project': self.project.pk, 'phase': self.phase.pk,
            'plot_number': 'A-1', 'plot_type': 'residential',
            'size_unit': 'marla', 'size_value': '5',
            'price': '2500000', 'holding_deposit': '250000',
            'status': 'available',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Plot.objects.get(plot_number='A-1').project_id,
                         self.project.pk)

    def test_a_missing_project_still_reports_itself(self):
        response = self.client.post(reverse('plot_create'), {
            'plot_number': 'A-9', 'plot_type': 'residential',
            'size_unit': 'marla', 'size_value': '5',
            'price': '100000', 'holding_deposit': '10000',
            'status': 'available',
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn('project', response.context['form'].errors)
