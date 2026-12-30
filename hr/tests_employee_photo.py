"""Employee profile photos: who can set one, and who can see it.

HR can set anyone's from the employee form; an employee can set their own from
`/profile/` without going through HR.

The file lives on `protected_storage`, not under MEDIA_ROOT, because Caddy
serves `/media/*` with `file_server` and no login — a photo kept there would be
fetchable by anyone holding the URL. `employee_photo_view` is the only way to
it, and it checks who is asking.
"""
import shutil
import tempfile
from datetime import date

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import UserProfile

from .models import Employee

#: Separate roots on purpose: the point of the feature is that the photo does
#: NOT land under the public one, and a test pointing both at the same
#: directory could never show the difference.
PROTECTED = tempfile.mkdtemp()
PUBLIC = tempfile.mkdtemp()


def png(name='face.png'):
    """A real PNG.

    Written by Pillow rather than by hand — a hand-built one had a bad IDAT
    checksum, and `ImageField` runs Pillow over every upload, so it was
    rejected and the tests failed for a reason that had nothing to do with
    the code under test.
    """
    from io import BytesIO

    from PIL import Image

    buffer = BytesIO()
    Image.new('RGB', (8, 8), (30, 64, 175)).save(buffer, format='PNG')
    return SimpleUploadedFile(name, buffer.getvalue(), content_type='image/png')


@override_settings(PROTECTED_MEDIA_ROOT=PROTECTED, MEDIA_ROOT=PUBLIC)
class EmployeePhotoTest(TestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(PROTECTED, ignore_errors=True)
        shutil.rmtree(PUBLIC, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.hr = User.objects.create_user('hr9', 'hr9@example.com', 'pass12345')
        UserProfile.objects.update_or_create(user=self.hr, defaults={'role': 'hr'})

        self.own_login = User.objects.create_user('ahmed', 'a@example.com', 'pass12345')
        self.employee = Employee.objects.create(
            first_name='Ahmed', last_name='Raza', joining_date=date(2026, 1, 1),
            status='active', user=self.own_login)

        self.other_login = User.objects.create_user('sara', 's@example.com', 'pass12345')
        self.other = Employee.objects.create(
            first_name='Sara', last_name='Khan', joining_date=date(2026, 1, 1),
            status='active', user=self.other_login)

    # ── the employee setting their own ─────────────────────────────────────
    def test_an_employee_can_set_their_own_photo(self):
        self.client.force_login(self.own_login)
        response = self.client.post(reverse('hr_my_photo'), {'photo': png()},
                                    follow=True)
        self.assertEqual(response.status_code, 200)
        self.employee.refresh_from_db()
        self.assertTrue(self.employee.photo)

    def test_it_can_only_ever_touch_their_own_record(self):
        """There is no pk in the URL; the record comes from request.user.

        So there is nothing to tamper with — posting as Ahmed cannot reach
        Sara's row however the request is shaped.
        """
        self.client.force_login(self.own_login)
        self.client.post(reverse('hr_my_photo'),
                         {'photo': png(), 'pk': self.other.pk, 'id': self.other.pk},
                         follow=True)
        self.other.refresh_from_db()
        self.assertFalse(self.other.photo)

    def test_a_user_with_no_employee_record_is_told_so(self):
        outsider = User.objects.create_user('nobody', 'n@example.com', 'pass12345')
        UserProfile.objects.update_or_create(user=outsider, defaults={'role': 'sales'})
        self.client.force_login(outsider)
        response = self.client.post(reverse('hr_my_photo'), {'photo': png()},
                                    follow=True)
        self.assertContains(response, 'not linked to an employee record')

    def test_a_get_is_refused(self):
        self.client.force_login(self.own_login)
        self.assertEqual(self.client.get(reverse('hr_my_photo')).status_code, 405)

    def test_a_non_image_is_refused(self):
        self.client.force_login(self.own_login)
        self.client.post(
            reverse('hr_my_photo'),
            {'photo': SimpleUploadedFile('cv.pdf', b'%PDF-1.4', 'application/pdf')},
            follow=True)
        self.employee.refresh_from_db()
        self.assertFalse(self.employee.photo)

    # ── HR setting anyone's ────────────────────────────────────────────────
    def test_hr_can_set_a_photo_through_the_employee_form(self):
        self.client.force_login(self.hr)
        response = self.client.post(
            reverse('hr_employee_edit', args=[self.employee.pk]), {
                'first_name': 'Ahmed', 'last_name': 'Raza',
                'joining_date': '2026-01-01', 'status': 'active',
                'photo': png(),
            }, follow=True)
        self.assertEqual(response.status_code, 200)
        self.employee.refresh_from_db()
        self.assertTrue(self.employee.photo)

    # ── who may look at it ─────────────────────────────────────────────────
    def _give_photo(self):
        self.employee.photo.save('face.png', png(), save=True)

    def test_hr_can_view_any_photo(self):
        self._give_photo()
        self.client.force_login(self.hr)
        response = self.client.get(
            reverse('hr_employee_photo', args=[self.employee.pk]))
        self.assertEqual(response.status_code, 200)

    def test_an_employee_can_view_their_own(self):
        self._give_photo()
        self.client.force_login(self.own_login)
        response = self.client.get(
            reverse('hr_employee_photo', args=[self.employee.pk]))
        self.assertEqual(response.status_code, 200)

    def test_another_employee_cannot(self):
        """404, not 403 — a 403 confirms the record exists."""
        self._give_photo()
        self.client.force_login(self.other_login)
        response = self.client.get(
            reverse('hr_employee_photo', args=[self.employee.pk]))
        self.assertEqual(response.status_code, 404)

    def test_an_anonymous_request_is_sent_to_login(self):
        self._give_photo()
        response = self.client.get(
            reverse('hr_employee_photo', args=[self.employee.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response['Location'])

    def test_an_employee_with_no_photo_is_a_404(self):
        self.client.force_login(self.hr)
        self.assertEqual(
            self.client.get(
                reverse('hr_employee_photo', args=[self.employee.pk])).status_code,
            404)

    # ── where the bytes land ───────────────────────────────────────────────
    def test_the_file_is_not_written_under_the_public_media_root(self):
        """The whole reason for protected storage.

        Caddy answers /media/* itself, before Django, so a photo stored there
        could not be gated by any decorator.
        """
        import os

        self._give_photo()
        self.assertEqual(
            self.employee.photo.storage.__class__.__name__,
            'ProtectedFileSystemStorage',
            'the photo is on the storage Caddy serves without a login')
        written = [f for _root, _dirs, files in os.walk(PROTECTED) for f in files]
        public = [f for _root, _dirs, files in os.walk(PUBLIC) for f in files]
        self.assertTrue(written, 'nothing was written to protected storage')
        self.assertFalse(
            public,
            f'the photo landed under the public media root ({public}), where '
            f'Caddy serves it with no login')

    def test_an_employee_can_remove_their_photo(self):
        """A plain FileInput sends nothing when empty, which a ModelForm reads
        as "unchanged" — so removal has to be asked for explicitly."""
        self._give_photo()
        self.client.force_login(self.own_login)
        self.client.post(reverse('hr_my_photo'), {'remove': 'on'}, follow=True)
        self.employee.refresh_from_db()
        self.assertFalse(self.employee.photo)

    def test_saving_without_choosing_a_file_keeps_the_existing_one(self):
        self._give_photo()
        before = self.employee.photo.name
        self.client.force_login(self.own_login)
        self.client.post(reverse('hr_my_photo'), {}, follow=True)
        self.employee.refresh_from_db()
        self.assertEqual(self.employee.photo.name, before)

    def test_the_profile_page_renders_for_someone_who_has_a_photo(self):
        """ClearableFileInput links to `value.url`, and a protected file
        raises there by design — the page 500ed with a photo set."""
        self._give_photo()
        self.client.force_login(self.own_login)
        response = self.client.get(reverse('profile'))
        self.assertEqual(response.status_code, 200)

    def test_the_hr_edit_page_renders_for_an_employee_who_has_a_photo(self):
        self._give_photo()
        self.client.force_login(self.hr)
        response = self.client.get(
            reverse('hr_employee_edit', args=[self.employee.pk]))
        self.assertEqual(response.status_code, 200)


@override_settings(PROTECTED_MEDIA_ROOT=PROTECTED, MEDIA_ROOT=PUBLIC)
class ChromeAvatarTest(TestCase):
    """The avatars in the top bar and the sidebar, not just the profile card.

    Setting a photo changed the picture on `/profile/` and nothing else — the
    two avatars in the page chrome went on showing initials on every screen,
    which is where you actually look to see whether it worked.

    They both read `user_initials` from the context processor, so the photo is
    resolved in the same place rather than in each template.
    """

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(PROTECTED, ignore_errors=True)
        shutil.rmtree(PUBLIC, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.login = User.objects.create_user('amir', 'amir@example.com', 'pass12345')
        UserProfile.objects.update_or_create(user=self.login, defaults={'role': 'hr'})
        self.employee = Employee.objects.create(
            first_name='Amir', last_name='Khan', joining_date=date(2026, 1, 1),
            status='active', user=self.login)
        self.client.force_login(self.login)

    def test_without_a_photo_the_chrome_shows_initials(self):
        response = self.client.get(reverse('hr_employees'))
        self.assertEqual(response.context['user_photo_url'], '')
        self.assertContains(response, 'class="user-avatar"')

    def test_with_a_photo_the_chrome_points_at_the_gated_view(self):
        self.employee.photo.save('face.png', png(), save=True)
        response = self.client.get(reverse('hr_employees'))
        expected = reverse('hr_employee_photo', args=[self.employee.pk])
        self.assertEqual(response.context['user_photo_url'], expected)
        body = response.content.decode()
        self.assertIn(f'<img src="{expected}" class="user-avatar"', body)
        # Both slots, not just one — top bar and sidebar.
        self.assertEqual(body.count(f'<img src="{expected}" class="user-avatar"'), 2)

    def test_a_user_with_no_employee_record_is_unaffected(self):
        other = User.objects.create_user('plain', 'p@example.com', 'pass12345')
        UserProfile.objects.update_or_create(user=other, defaults={'role': 'admin'})
        self.client.force_login(other)
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.context['user_photo_url'], '')

    def test_removing_the_photo_returns_the_chrome_to_initials(self):
        self.employee.photo.save('face.png', png(), save=True)
        self.employee.photo.delete(save=True)
        response = self.client.get(reverse('hr_employees'))
        self.assertEqual(response.context['user_photo_url'], '')
