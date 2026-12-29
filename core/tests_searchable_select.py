"""The shared searchable-select component.

`static/js/searchable-select.js` upgrades long dropdowns into type-to-filter
comboboxes across the whole ERP. The behaviour is JavaScript and this suite
cannot execute it, so what is pinned here is the contract it depends on: that
it is loaded everywhere, that it keeps the <select> as the field that posts,
and that the handful of decisions which are easy to undo by accident stay
made.
"""
import os
import re

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import UserProfile

SCRIPT = os.path.join(settings.BASE_DIR, 'static', 'js', 'searchable-select.js')


def script():
    with open(SCRIPT, encoding='utf-8') as handle:
        return handle.read()


class LoadedEverywhereTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser('ss', 'ss@example.com', 'pass12345')
        UserProfile.objects.update_or_create(
            user=self.user, defaults={'role': 'super_admin'})
        self.client.force_login(self.user)

    def test_every_erp_page_gets_the_component(self):
        """It is in base.html, so one page off the list would mean it moved."""
        for name in ('dashboard', 'customers', 'properties', 'bookings',
                     'payments', 'customer_create', 'plot_create'):
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 200)
                self.assertIn('searchable-select.js', response.content.decode())

    def test_the_stylesheet_carries_the_component_rules(self):
        path = os.path.join(settings.BASE_DIR, 'static', 'css', 'erp.css')
        with open(path, encoding='utf-8') as handle:
            css = handle.read()
        for rule in ('.ss-combo', '.ss-list', '.ss-option', '.ss-group'):
            self.assertIn(rule, css, f'{rule} has no styling; the list would '
                                     f'render as plain text over the page')


class ComponentContractTest(TestCase):
    def test_the_select_is_kept_and_keeps_posting(self):
        """Replacing the select outright would post a label, not an id."""
        source = script()
        self.assertNotIn('select.remove()', source)
        self.assertNotIn("select.parentNode.removeChild", source)
        self.assertIn('select.hidden = true', source)

    def test_the_select_is_hidden_only_after_the_combobox_exists(self):
        """Hiding it any earlier strands anyone without JavaScript.

        They would see no control at all: the combobox never appears and the
        select is already gone.
        """
        source = script()
        self.assertLess(
            source.index('select.parentNode.insertBefore(wrap, select)'),
            source.index('select.hidden = true'),
            'the select is hidden before its replacement is in the page')

    def test_choosing_an_option_notifies_the_rest_of_the_page(self):
        """Dependent menus hang off the select's change handler.

        Assigning .value in script does not fire change, so without this the
        project would be set and the plot and phase menus left empty.
        """
        self.assertIn("dispatchEvent(new Event('change'", script())

    def test_options_are_taken_on_mousedown_not_click(self):
        """blur fires first and would close the list before a click landed."""
        self.assertIn("addEventListener('mousedown'", script())

    def test_the_keyboard_can_drive_it(self):
        source = script()
        for key in ('ArrowDown', 'ArrowUp', 'Enter', 'Escape'):
            self.assertIn(key, source, f'{key} is not handled')

    def test_option_groups_are_preserved(self):
        """The plot picker groups plots by project.

        Flattening that loses the only thing distinguishing two plots that
        share a number across different projects.
        """
        source = script()
        self.assertIn('OPTGROUP', source)
        self.assertIn('ss-group', source)

    def test_short_menus_are_left_alone(self):
        """A native select of 8 options beats any replacement, and on a phone
        it opens the OS picker. The users page alone renders 66 of them."""
        source = script()
        self.assertIn('MIN_OPTIONS', source)
        match = re.search(r'MIN_OPTIONS\s*=\s*(\d+)', source)
        self.assertIsNotNone(match, 'the threshold is gone')
        self.assertGreaterEqual(int(match.group(1)), 2,
                                'every dropdown in the ERP would be replaced')

    def test_multi_selects_are_left_alone(self):
        """They need a different interaction; this one would break them."""
        self.assertIn('select.multiple', script())

    def test_a_page_can_opt_a_dropdown_out(self):
        source = script()
        self.assertIn("'off'", source)
        self.assertIn('dataset.search', source)

    def test_rebuilt_option_lists_are_picked_up(self):
        """A dependent menu's options are replaced wholesale.

        Without watching for that, the box would go on searching the options
        that existed when the page loaded.
        """
        self.assertIn('MutationObserver', script())

    def test_the_label_variable_does_not_shadow_the_label_function(self):
        """`var label = document.querySelector(...)` overwrote `label()`.

        var hoists and the assignment wins, so every later call threw
        "label is not a function" and the box kept whatever had been typed
        instead of showing the chosen option.
        """
        source = script()
        self.assertNotIn('var label =', source)
        self.assertIn('var labelEl =', source)


class ListEscapesTheCardTest(TestCase):
    """The suggestion list must not be painted over by the next card.

    Every card in this ERP carries `animate-fade-up`, whose keyframes apply a
    transform — and a transform creates a stacking context. A z-index on the
    list could therefore only ever compete inside its own card, so the card
    below simply painted over it. The role filter on the users page came out
    with one option visible and the rest hidden behind "System Users".

    Neither a bigger z-index nor `position: fixed` helps: a transformed
    ancestor becomes the containing block for fixed descendants as well. The
    list has to be attached to <body>, outside every card.
    """

    def test_the_list_is_attached_to_the_body(self):
        source = script()
        self.assertIn('document.body.appendChild(list)', source)
        self.assertNotIn('wrap.appendChild(list)', source,
                         'the list is back inside the card wrapper')

    def test_it_is_positioned_from_script(self):
        """Being on <body>, it no longer sits under the field on its own."""
        source = script()
        self.assertIn('getBoundingClientRect', source)
        self.assertIn('function place', source)

    def test_it_follows_the_field_when_the_page_moves(self):
        source = script()
        self.assertIn("addEventListener('scroll', track, true)", source)
        self.assertIn("addEventListener('resize', track)", source)
        self.assertIn("removeEventListener('scroll', track, true)", source,
                      'the scroll listener is never removed')

    def test_clicking_a_focused_box_reopens_the_list(self):
        """Clicking an already-focused input fires no `focus` event.

        Without this, picking an option and then clicking the box again did
        nothing: the only way back to the list was to click elsewhere first.
        """
        self.assertIn("addEventListener('click'", script())

    def test_the_stylesheet_no_longer_positions_it_against_the_wrapper(self):
        path = os.path.join(settings.BASE_DIR, 'static', 'css', 'erp.css')
        with open(path, encoding='utf-8') as handle:
            css = handle.read()
        block = css[css.index('.ss-list {'):css.index('}', css.index('.ss-list {'))]
        self.assertNotIn('top: calc(100%', block,
                         'the list is positioned relative to a wrapper it no '
                         'longer lives in')
