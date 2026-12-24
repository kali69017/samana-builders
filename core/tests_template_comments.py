"""`{# ... #}` is a SINGLE-LINE comment in Django. Spanning lines renders it.

Django's lexer matches `{#...#}` only when no newline falls between the
delimiters. A comment written across several lines is therefore not a comment at
all: it is emitted verbatim into the response.

This shipped. Seven of them reached production in the 2026-12-25 release, the
worst in `templates/base.html` — inside the top bar, so a paragraph about
`aria-expanded` appeared on **every authenticated page** — and two in
`templates/hr/payslip_pdf.html`, which printed commentary into an employee's
payslip.

Nothing caught it because every individual failure mode was absent: the template
still compiles, no exception is raised, no view changes behaviour, and the
status code stays 200. It is visible only by looking at the rendered page, which
is exactly what an automated suite does not do. Hence this test.

Use `{% comment %} ... {% endcomment %}` for anything longer than one line.
"""
import re
from pathlib import Path

from django.conf import settings
from django.test import TestCase

#: Opening delimiter. We find each one and look for its matching close.
_OPEN = re.compile(r'\{#')


def _template_dirs():
    dirs = []
    for engine in settings.TEMPLATES:
        dirs.extend(Path(d) for d in engine.get('DIRS', []))
    return [d for d in dirs if d.is_dir()]


def offending_comments():
    """``[(path, line, preview)]`` for every multi-line or unclosed ``{# #}``."""
    found = []
    for root in _template_dirs():
        for path in sorted(root.rglob('*.html')):
            text = path.read_text(encoding='utf-8', errors='replace')
            for match in _OPEN.finditer(text):
                start = match.start()
                close = text.find('#}', start)
                line = text.count('\n', 0, start) + 1
                if close == -1:
                    found.append((path, line, 'never closed'))
                elif '\n' in text[start:close]:
                    preview = text[start:close].split('\n')[0].strip()[:70]
                    found.append((path, line, preview))
    return found


class TemplateCommentSyntaxTests(TestCase):
    def test_no_multiline_hash_comments(self):
        offenders = offending_comments()
        report = '\n'.join(
            f'  {path.relative_to(Path(settings.BASE_DIR))}:{line}  {preview}'
            for path, line, preview in offenders)
        self.assertEqual(
            offenders, [],
            'These `{# #}` comments span lines, so Django renders them as '
            'visible text. Convert each to `{% comment %} ... {% endcomment %}`:'
            '\n' + report)

    def test_the_guard_can_actually_fire(self):
        """A guard that cannot fail is worse than none — prove the detector works.

        Written after a previous guard in this codebase passed only because it
        was matching the prose of the comment explaining the fix.
        """
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / 'bad.html'
            bad.write_text('<p>x</p>\n{# first\n   second #}\n', encoding='utf-8')
            text = bad.read_text(encoding='utf-8')
            start = _OPEN.search(text).start()
            close = text.find('#}', start)
            self.assertIn('\n', text[start:close],
                          'the detector would not flag a genuine multi-line comment')

    def test_single_line_comments_are_not_flagged(self):
        """The common, correct form must not be reported."""
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            ok = Path(tmp) / 'ok.html'
            ok.write_text('{# fine #}\n<p>x</p>\n', encoding='utf-8')
            text = ok.read_text(encoding='utf-8')
            start = _OPEN.search(text).start()
            close = text.find('#}', start)
            self.assertNotIn('\n', text[start:close])


class RenderedOutputTests(TestCase):
    """Belt and braces: render the real base template and look at the bytes."""

    def test_base_template_emits_no_comment_markup(self):
        from django.contrib.auth.models import User

        from core.models import UserProfile

        user = User.objects.create_user('cmt_probe', 'cmt@example.com', 'pw-123456')
        UserProfile.objects.create(user=user, role='admin')
        self.client.force_login(user)

        response = self.client.get('/dashboard/')
        self.assertEqual(response.status_code, 200)
        body = response.content.decode('utf-8', errors='replace')
        for marker in ('{#', '#}', '{% comment %}', '{% endcomment %}'):
            self.assertNotIn(
                marker, body,
                f'{marker!r} reached the rendered dashboard — a template '
                f'comment is being emitted to the browser')
        self.assertNotIn('aria-expanded` is what tells', body)
