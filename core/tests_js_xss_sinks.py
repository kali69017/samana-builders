"""`showToast` / `showConfirm` must not build HTML from their message.

Both helpers concatenated their `message` argument into `innerHTML`:

    toast.innerHTML = '<span>' + message + '</span>...'
    overlay.innerHTML = '<div class="modal">...<p>' + message + '</p>...'

The browser sweep verified an injected `<img onerror=...>` actually executing,
not merely rendering. The messages are not developer constants — they carry
server data (customer names, plot numbers, error text echoed back from a form),
so a name stored once is a stored-XSS payload that fires for every staff user
who later triggers a toast about that record.

Both now build DOM nodes and assign the message with `textContent`, which makes
the payload inert without hand-rolled escaping. `showConfirm` additionally
gained the dialog semantics it never had — `role="dialog"`, `aria-modal`, a
label, Escape-to-close and a focus trap between its two buttons (FE-A11Y-03).

These are source-level assertions. The behaviour itself is covered by the
Playwright suite (`FE-SEC-05`); what is pinned here is that the sink cannot
quietly come back, which is the part a browser test would not notice until it
had already shipped.
"""
import re
from pathlib import Path

from django.test import TestCase

ERP_JS = Path(__file__).resolve().parent.parent / 'static' / 'js' / 'erp.js'


def source():
    return ERP_JS.read_text(encoding='utf-8', errors='replace')


def body_of(function_name):
    """The source of one top-level function, by brace matching."""
    text = source()
    start = text.index(f'function {function_name}(')
    depth, i = 0, text.index('{', start)
    opened = False
    while i < len(text):
        if text[i] == '{':
            depth += 1
            opened = True
        elif text[i] == '}':
            depth -= 1
            if opened and depth == 0:
                return text[start:i + 1]
        i += 1
    raise AssertionError(f'could not find the body of {function_name}')


class NoInnerHtmlConcatenationTests(TestCase):
    #: `x.innerHTML = ... + something` or `+=` with a non-literal operand.
    CONCAT = re.compile(r'innerHTML\s*\+?=\s*[^;\n]*\+')

    def test_show_toast_does_not_concatenate_into_innerhtml(self):
        self.assertIsNone(
            self.CONCAT.search(body_of('showToast')),
            'showToast builds HTML by concatenation again — use textContent')

    def test_show_confirm_does_not_concatenate_into_innerhtml(self):
        self.assertIsNone(
            self.CONCAT.search(body_of('showConfirm')),
            'showConfirm builds HTML by concatenation again — use textContent')

    def test_both_assign_the_message_via_textcontent(self):
        for name in ('showToast', 'showConfirm'):
            with self.subTest(function=name):
                self.assertIn('textContent = message', body_of(name))

    def test_the_detector_can_actually_fire(self):
        """A guard that cannot fail is not a guard."""
        self.assertIsNotNone(
            self.CONCAT.search("el.innerHTML = '<p>' + message + '</p>';"))
        self.assertIsNone(
            self.CONCAT.search("el.innerHTML = '<span>static</span>';"))


class ConfirmDialogAccessibilityTests(TestCase):
    """FE-A11Y-03 — a modal asking you to confirm a deletion must be operable."""

    def setUp(self):
        self.body = body_of('showConfirm')

    def test_it_is_announced_as_a_dialog(self):
        self.assertIn("'role', 'dialog'", self.body)
        self.assertIn("'aria-modal', 'true'", self.body)

    def test_it_is_labelled(self):
        self.assertIn('aria-labelledby', self.body)

    def test_escape_closes_it(self):
        self.assertIn("'Escape'", self.body)

    def test_focus_is_trapped(self):
        self.assertIn("'Tab'", self.body)

    def test_focus_is_restored_to_the_opener(self):
        self.assertIn('lastFocused', self.body)

    def test_cancel_takes_initial_focus(self):
        """So a stray Enter cannot confirm a destructive action."""
        self.assertIn('no.focus()', self.body)


class SortableHeaderAccessibilityTests(TestCase):
    """FE-A11Y-04 — a sortable header is a control and must behave like one.

    It was click-only: no `tabindex`, so unreachable by keyboard, and no
    `aria-sort`, so a screen reader announced no sort state. The whole feature
    was unusable without a mouse.
    """

    def setUp(self):
        self.text = source()

    def test_headers_are_keyboard_focusable(self):
        self.assertIn("'tabindex', '0'", self.text)

    def test_headers_announce_themselves_as_controls(self):
        self.assertIn("'role', 'button'", self.text)

    def test_enter_and_space_sort(self):
        self.assertIn("e.key === 'Enter'", self.text)
        self.assertIn("e.key === ' '", self.text)

    def test_sort_state_is_announced(self):
        for value in ("'aria-sort', 'ascending'", "'aria-sort', 'descending'",
                      "'aria-sort', 'none'"):
            with self.subTest(value=value):
                self.assertIn(value, self.text)


class UserMenuAccessibilityTests(TestCase):
    """FE-A11Y-05 — the disclosure state must be exposed, not just styled."""

    def test_the_trigger_declares_its_state(self):
        base = (Path(__file__).resolve().parent.parent
                / 'templates' / 'base.html').read_text(encoding='utf-8')
        self.assertIn('aria-expanded="false"', base)
        self.assertIn('aria-haspopup="true"', base)
        self.assertIn('aria-controls="userMenuDropdown"', base)

    def test_the_toggle_keeps_the_attribute_in_step(self):
        body = body_of('toggleUserMenu')
        self.assertIn('aria-expanded', body)
        self.assertIn("classList.toggle('open')", body)

    def test_escape_closes_the_menu(self):
        self.assertIn('closeUserMenu', source())

    def test_the_rendered_page_carries_the_attributes(self):
        """Source alone could pass while the template diverged."""
        from django.contrib.auth.models import User
        from core.models import UserProfile
        user = User.objects.create_user('a11y_probe', 'a@example.com', 'pass12345')
        UserProfile.objects.create(user=user, role='admin')
        self.client.force_login(user)
        html = self.client.get('/dashboard/').content.decode('utf-8', 'replace')
        self.assertIn('aria-controls="userMenuDropdown"', html)
        self.assertIn('id="userMenuDropdown"', html)


class CacheBusterTests(TestCase):
    """A fixed script must actually reach the browser."""

    def test_the_erp_js_version_was_bumped(self):
        base = (Path(__file__).resolve().parent.parent
                / 'templates' / 'base.html').read_text(encoding='utf-8')
        match = re.search(r"js/erp\.js' %\}\?v=(\d+)", base)
        self.assertIsNotNone(match, 'erp.js is no longer cache-busted')
        self.assertGreaterEqual(
            int(match.group(1)), 4,
            'bump ?v= when erp.js changes or staff keep the cached copy')
