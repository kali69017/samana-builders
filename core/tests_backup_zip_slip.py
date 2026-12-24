"""Zip-slip on restore (CORE-SEC-08).

`restore_from_backup` wrote every `media/` and `protected_media/` member with

    dest = root / Path(name).relative_to(rel)

and no containment check. `Path('media/../../evil.txt').relative_to('media')`
is `../../evil.txt`, so the join resolves **above** the root and the write lands
wherever the entry points — arbitrary file write as the application user, while
the view still reported "restored successfully".

These tests build real archives with traversing members and assert on the
filesystem, not on a helper: the point is that nothing is written outside the
two roots, and a helper-only test would not notice if the writer stopped
calling it.
"""
import io
import shutil
import tempfile
import zipfile
from pathlib import Path

from django.test import TestCase, override_settings

from core.backup import build_backup_zip, restore_from_backup
from customers.models import Customer

_BASE = Path(tempfile.mkdtemp())


@override_settings(MEDIA_ROOT=str(_BASE / 'public'),
                   PROTECTED_MEDIA_ROOT=str(_BASE / 'protected'))
class ZipSlipRestoreTests(TestCase):
    """A hostile archive must not be able to write outside its roots."""

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(_BASE, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        for child in _BASE.iterdir():
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink()
        (_BASE / 'public').mkdir(parents=True, exist_ok=True)
        (_BASE / 'protected').mkdir(parents=True, exist_ok=True)
        Customer.objects.create(
            first_name='Zip', last_name='Slip', cnic='80901-8090101-1',
            phone='03008090101')

    def _archive_with(self, extra):
        """A genuine backup plus the given {name: bytes} members."""
        source = io.BytesIO(build_backup_zip())
        out = io.BytesIO()
        with zipfile.ZipFile(source) as old, \
                zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as new:
            for item in old.namelist():
                new.writestr(item, old.read(item))
            for name, payload in extra.items():
                new.writestr(name, payload)
        return out.getvalue()

    def test_a_traversing_media_entry_is_refused(self):
        data = self._archive_with({'media/../../evil.txt': b'pwned'})
        with self.assertRaises(ValueError) as caught:
            restore_from_backup(data)
        self.assertIn('media/../../evil.txt', str(caught.exception))

    def test_nothing_is_written_above_media_root(self):
        """The assertion that actually matters: no file outside the root."""
        escapee = _BASE / 'evil.txt'
        data = self._archive_with({'media/../evil.txt': b'pwned'})
        with self.assertRaises(ValueError):
            restore_from_backup(data)
        self.assertFalse(escapee.exists(),
                         f'{escapee} was written outside MEDIA_ROOT')

    def test_nothing_is_written_above_the_protected_root(self):
        escapee = _BASE / 'stolen.pdf'
        data = self._archive_with({'protected_media/../stolen.pdf': b'cnic'})
        with self.assertRaises(ValueError):
            restore_from_backup(data)
        self.assertFalse(escapee.exists(),
                         f'{escapee} was written outside PROTECTED_MEDIA_ROOT')

    def test_a_protected_entry_cannot_be_redirected_into_public_media(self):
        """The F31b inversion: ../public/ from the protected root."""
        leaked = _BASE / 'public' / 'cnic.pdf'
        data = self._archive_with({'protected_media/../public/cnic.pdf': b'cnic'})
        with self.assertRaises(ValueError):
            restore_from_backup(data)
        self.assertFalse(leaked.exists(),
                         'a protected file was redirected into the public root')

    def test_a_deeply_nested_traversal_is_refused(self):
        escapee = _BASE / 'deep.txt'
        data = self._archive_with({'media/a/b/../../../deep.txt': b'pwned'})
        with self.assertRaises(ValueError):
            restore_from_backup(data)
        self.assertFalse(escapee.exists())

    def test_nothing_at_all_is_written_when_an_entry_traverses(self):
        """Validation runs before the first write, so the restore is all-or-nothing.

        A skip-and-continue fix would leave the legitimate members of a hostile
        archive on disk and the database restored from it, which is the state
        an operator is least able to reason about.
        """
        data = self._archive_with({
            'media/legit.txt': b'ok',
            'media/../../evil.txt': b'pwned',
        })
        with self.assertRaises(ValueError):
            restore_from_backup(data)
        self.assertFalse((_BASE / 'public' / 'legit.txt').exists(),
                         'a partial restore was left on disk')

    def test_the_database_is_rolled_back_too(self):
        data = self._archive_with({'media/../../evil.txt': b'pwned'})
        Customer.objects.create(
            first_name='Still', last_name='Here', cnic='80902-8090102-2',
            phone='03008090102')
        with self.assertRaises(ValueError):
            restore_from_backup(data)
        self.assertTrue(Customer.objects.filter(first_name='Still').exists())

    def test_an_honest_archive_still_restores(self):
        """The guard must not reject ordinary nested paths."""
        data = self._archive_with({'media/sub/dir/file.txt': b'fine'})
        summary = restore_from_backup(data)
        self.assertTrue((_BASE / 'public' / 'sub' / 'dir' / 'file.txt').exists())
        self.assertGreater(summary['media_files'], 0)

    def test_a_drive_relative_entry_cannot_escape_on_windows(self):
        """`media/C:/evil` is a *drive-relative* path once the prefix is stripped.

        `Path('media/C:/evil').relative_to('media')` is `WindowsPath('C:evil')`,
        and joining a differently-drived path onto the root replaces it — so on
        Windows this writes to `C:evil`, not inside MEDIA_ROOT. On POSIX the
        same entry is an ordinary directory called `C:`. The guard has to cope
        with both, so this asserts the outcome rather than the mechanism.
        """
        data = self._archive_with({'media/C:/evil.txt': b'pwned'})
        try:
            restore_from_backup(data)
        except ValueError:
            return   # refused, which is the Windows result
        written = list((_BASE / 'public').rglob('evil.txt'))
        self.assertTrue(written, 'the entry was neither refused nor contained')
        for path in written:
            self.assertTrue(path.is_relative_to(_BASE / 'public'))

    def test_an_absolute_looking_entry_stays_inside_the_root(self):
        """`media//etc/passwd` normalises to `<root>/etc/passwd` — inside, so allowed."""
        data = self._archive_with({'media//etc/passwd': b'not really'})
        restore_from_backup(data)
        self.assertTrue((_BASE / 'public' / 'etc' / 'passwd').exists())
