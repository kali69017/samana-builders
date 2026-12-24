import re
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase

from core.models import UserProfile
from properties.models import Plot, Project, ProjectPhase


XSS_NAME = "x');alert(document.domain);//<script>alert(1)</script>"

#: Same attack shape, short enough for the 50-character fields.
#:
#: `Plot.plot_number` and `Plot.block` are `max_length=50` and XSS_NAME is 54
#: characters. SQLite ignores VARCHAR limits so it stored the overflow
#: silently; PostgreSQL — production's backend — raises `DataError: value too
#: long for type character varying(50)` and the whole class errors in setUp.
#:
#: Truncating the payload is safe for what these tests assert: both halves that
#: matter are still here — the `');` JavaScript-context breakout and a literal
#: `<script>` tag — so an unescaped render still fails the assertions.
XSS_SHORT = "');alert(1)//<script>alert(1)</script>"
assert len(XSS_SHORT) <= 50


class PropertiesXSSRegressionTests(TestCase):
    """Project/phase/plot names must never render as raw HTML or raw JS."""

    def setUp(self):
        self.user = User.objects.create_user('xss-admin', 'xss@example.com', 'pass123456')
        UserProfile.objects.create(user=self.user, role='admin')
        self.client.login(username='xss-admin', password='pass123456')
        self.project = Project.objects.create(
            name=XSS_NAME, location=XSS_NAME, total_plots=10, status='booking_open',
        )
        self.phase = ProjectPhase.objects.create(
            project=self.project, phase_number=1, name=XSS_NAME, total_plots=10,
            status='booking_open', price_per_marla=Decimal('100'),
        )
        self.plot = Plot.objects.create(
            plot_number=XSS_SHORT, project=self.project, phase=self.phase, block=XSS_SHORT,
            plot_type='residential', size_marla=Decimal('5'), size_sqft=Decimal('1361.25'),
            price=Decimal('500'), holding_deposit=Decimal('50'), status='available',
        )

    def assert_escaped(self, response, label):
        self.assertEqual(response.status_code, 200, label)
        html = response.content.decode()
        # BOTH payloads. The plot fields carry XSS_SHORT because they are
        # 50-character columns, and XSS_SHORT is not a substring of XSS_NAME —
        # so checking only the latter would let an unescaped plot number or
        # block through while the test still passed.
        self.assertNotIn(XSS_NAME, html, f'{label} rendered the raw XSS payload')
        self.assertNotIn(XSS_SHORT, html,
                         f'{label} rendered the raw XSS payload (plot fields)')
        self.assertIn('&lt;script&gt;', html, f'{label} did not render an escaped payload')

    def test_properties_list_escapes_project_and_plot_names(self):
        self.assert_escaped(self.client.get('/properties/'), 'properties list')

    def test_project_detail_context_escapes_project_name(self):
        # There is no standalone project detail route; the filtered properties
        # page is the project-scoped list/detail view.
        self.assert_escaped(
            self.client.get('/properties/', {'project': self.project.pk}),
            'project detail context',
        )

    def test_project_edit_escapes_project_and_phase_names(self):
        self.assert_escaped(
            self.client.get(f'/properties/project/{self.project.pk}/edit/'),
            'project edit',
        )

    def test_plot_detail_escapes_project_phase_and_plot_names(self):
        self.assert_escaped(
            self.client.get(f'/properties/plot/{self.plot.pk}/'),
            'plot detail',
        )

    def test_plot_create_form_escapes_dropdown_labels(self):
        self.assert_escaped(self.client.get('/properties/plot/create/'), 'plot create form')

    def test_booking_create_form_escapes_plot_dropdown_labels(self):
        self.assert_escaped(self.client.get('/bookings/create/'), 'booking create form')


class TemplateXSSPolicyTests(TestCase):
    """No template or hand-written JS may bypass autoescaping for injected data."""

    def test_templates_and_js_have_no_unsafe_escapes(self):
        roots = [Path(settings.BASE_DIR) / 'templates', Path(settings.BASE_DIR) / 'static' / 'js']
        pattern = re.compile(r'\|safe\b|mark_safe|autoescape\s+off')
        hits = []
        for root in roots:
            for path in root.rglob('*'):
                if path.suffix not in {'.html', '.js'}:
                    continue
                text = path.read_text(encoding='utf-8')
                for number, line in enumerate(text.splitlines(), 1):
                    if pattern.search(line):
                        hits.append(f'{path.relative_to(settings.BASE_DIR)}:{number}')
        self.assertEqual(hits, [], 'Unsafe template/JS escaping: ' + ', '.join(hits))
