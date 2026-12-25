"""Every visible form control must have a label that points at it (finding F28).

`templates/plot_form.html` hand-wrote `<label>Plot Number *</label>` with no
`for`, while the shared `base_form.html` has always rendered
`for="{{ field.id_for_label }}"`. On `/properties/plot/create/` only 3 of 19
labels were associated, so a screen reader announced the price and the holding
deposit as unlabelled boxes — on the form that creates sellable inventory.

It also had a pathological testing cost: `getByLabel()` matches nothing, so a
browser test waits out its whole timeout instead of failing fast.
"""
import re

from django.contrib.auth.models import User
from django.test import TestCase

from core.models import UserProfile

#: Controls that are deliberately unlabelled: derived read-only displays and
#: hidden inputs the user never interacts with.
EXEMPT = {'size_marla', 'size_sqft'}


class PlotFormLabelAssociationTests(TestCase):
    url = '/properties/plot/create/'

    def setUp(self):
        user = User.objects.create_user('a11y', 'a11y@example.com', 'pass12345')
        UserProfile.objects.create(user=user, role='management')
        self.client.force_login(user)

    def rendered(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        return response.content.decode('utf-8', 'replace')

    def visible_controls(self, html):
        """name -> id for each control the user can actually focus."""
        found = {}
        for tag in re.findall(r'<(?:input|select|textarea)[^>]*>', html):
            if 'type="hidden"' in tag:
                continue
            name = re.search(r'name="([^"]+)"', tag)
            ident = re.search(r'id="([^"]+)"', tag)
            if not name or not ident:
                continue
            if name.group(1) in EXEMPT or name.group(1) == 'csrfmiddlewaretoken':
                continue
            found[name.group(1)] = ident.group(1)
        return found

    def test_every_visible_control_has_a_label_pointing_at_it(self):
        html = self.rendered()
        targets = set(re.findall(r'<label[^>]*\bfor="([^"]+)"', html))
        controls = self.visible_controls(html)
        self.assertTrue(controls, 'no controls found — did the form change?')
        unlabelled = sorted(
            name for name, ident in controls.items() if ident not in targets)
        self.assertEqual(
            unlabelled, [],
            f'these controls have no <label for=...>: {unlabelled}. Render them '
            f'the way base_form.html does: for="{{{{ form.<field>.id_for_label }}}}"')

    def test_the_money_fields_in_particular_are_labelled(self):
        """The two F28 called out by name."""
        html = self.rendered()
        for field in ('price', 'holding_deposit', 'plot_number', 'size_value'):
            with self.subTest(field=field):
                self.assertRegex(
                    html, rf'<label[^>]*for="id_{field}"',
                    f'{field} must have an associated label')
