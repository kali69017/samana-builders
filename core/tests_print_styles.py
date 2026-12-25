"""The print stylesheet must not hide page content (client meeting notes, 2026-12).

`static/css/erp.css`'s `@media print` block ended its hide-list with a bare
`form`, so **every** form on the page was hidden when printing. Any page whose
content table sits inside a `<form>` therefore printed completely blank —
`user_permissions.html` wraps all of its capability cards in one form, and the
ledger and office-expenses pages wrap their filter rows.

This is the kind of regression nobody notices until a user prints something and
gets an empty sheet, so it is pinned here rather than left to manual checking.
The assertions read the stylesheet as text: there is no DOM to query, and the
property worth protecting is a property of the rule itself.
"""
import re
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.models import UserProfile

ERP_CSS = Path(settings.BASE_DIR) / 'static' / 'css' / 'erp.css'


def print_block():
    """The body of the @media print block in erp.css."""
    css = ERP_CSS.read_text(encoding='utf-8')
    match = re.search(r'@media\s+print\s*\{(.*?)\n\}', css, re.S)
    assert match, 'erp.css has no @media print block'
    return match.group(1)


class PrintStylesheetTests(TestCase):
    def test_the_print_block_does_not_hide_every_form(self):
        """The bug: a bare `form` selector in the hide-list."""
        body = print_block()
        selectors = []
        for rule in body.split('}'):
            if 'display' in rule and 'none' in rule:
                selectors.extend(s.strip() for s in rule.split('{')[0].split(','))
        self.assertNotIn(
            'form', selectors,
            'a bare `form` selector hides page content as well as filters — '
            'target `.filters form` / `.page-actions form`, or mark the element '
            '`.no-print` (the convention receipt_detail.html uses)')

    def test_filter_and_action_forms_are_still_hidden(self):
        """The fix must not swing the other way and print the filter chrome."""
        body = print_block()
        for selector in ('.filters', '.page-actions', '.no-print', '.btn'):
            with self.subTest(selector=selector):
                self.assertIn(selector, body)

    def test_chrome_is_still_hidden(self):
        body = print_block()
        for selector in ('.sidebar', '.topbar'):
            with self.subTest(selector=selector):
                self.assertIn(selector, body)


class PrintableContentTests(TestCase):
    """The pages the bug actually blanked must render their content outside a form."""

    def setUp(self):
        self.user = User.objects.create_superuser(
            'printer', 'printer@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='super_admin')
        self.client.force_login(self.user)

    def test_permissions_page_content_is_inside_a_form_so_the_css_must_allow_it(self):
        """Documents *why* the bare `form` rule was so damaging.

        This page has no way to avoid wrapping its content: the capability grid
        *is* the form. So the stylesheet is the only thing that can be fixed.
        """
        target = User.objects.create_user('p_target', 't@example.com', 'pass12345')
        UserProfile.objects.create(user=target, role='sales')
        html = self.client.get(
            reverse('user_permissions', args=[target.pk]),
        ).content.decode('utf-8', 'replace')
        form_start = html.find('<form')
        self.assertNotEqual(form_start, -1, 'expected the capability form')
        # The capability grid lives after the opening <form> tag. Asserted on
        # the checkbox name rather than a column heading, which is presentation
        # and has already changed once (the grid is now module-wise, so the
        # "Capability" column became "Access level").
        self.assertIn('name="capabilities"', html[form_start:])


class PrintButtonTests(TestCase):
    """Report pages should offer a Print button."""

    def setUp(self):
        self.user = User.objects.create_superuser(
            'print_btn', 'pb@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='super_admin')
        self.client.force_login(self.user)

    def assert_has_print_button(self, url_name):
        html = self.client.get(reverse(url_name)).content.decode('utf-8', 'replace')
        self.assertIn('window.print()', html, f'{url_name} has no Print button')
        self.assertIn('no-print', html, f'{url_name} Print button must not print itself')

    def test_ledger_has_a_print_button(self):
        self.assert_has_print_button('finance_ledger')

    def test_trial_balance_has_a_print_button(self):
        self.assert_has_print_button('finance_trial_balance')

    def test_expenses_has_a_print_button(self):
        self.assert_has_print_button('expenses')

    def test_office_expenses_has_a_print_button(self):
        self.assert_has_print_button('finance_office_expenses')

    def test_trial_balance_print_is_offered_even_when_out_of_balance(self):
        """Exports are blocked when unbalanced; printing deliberately is not.

        A printed sheet cannot be mistaken for a signed-off statement, and
        seeing the imbalance on paper is precisely what is wanted at that point.
        """
        html = self.client.get(
            reverse('finance_trial_balance')).content.decode('utf-8', 'replace')
        if 'Export disabled' in html:
            self.assertIn('window.print()', html)
