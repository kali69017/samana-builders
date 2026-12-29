"""Several documents per customer, and the list that makes them visible.

`Customer.document` is a single FileField, so a second upload replaced the
first: the new name went into the column and the old file stayed on disk with
nothing pointing at it — invisible to the ERP and impossible to delete through
it. `CustomerDocument` is the child table that fixes that; these tests pin the
behaviour that matters rather than the markup.
"""
import shutil
import tempfile

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import UserProfile

from .models import Customer, CustomerDocument

MEDIA = tempfile.mkdtemp()


def upload(name='scan.pdf', content=b'%PDF-1.4 test'):
    return SimpleUploadedFile(name, content, content_type='application/pdf')


@override_settings(MEDIA_ROOT=MEDIA)
class CustomerDocumentTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(MEDIA, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.user = User.objects.create_user('mgr', 'mgr@example.com', 'pass12345')
        UserProfile.objects.update_or_create(
            user=self.user, defaults={'role': 'management'})
        self.client.force_login(self.user)
        self.customer = Customer.objects.create(
            first_name='Ali', last_name='Kashif', cnic='35202-1507818-1',
            phone='+92-332-1507818')

    def _upload(self, files, title=''):
        return self.client.post(
            reverse('customer_document_upload', args=[self.customer.pk]),
            {'title': title, 'documents': files}, follow=True)

    # ── the thing that was broken ──────────────────────────────────────────
    def test_a_second_upload_does_not_replace_the_first(self):
        self._upload([upload('first.pdf')])
        self._upload([upload('second.pdf')])
        titles = list(self.customer.documents.values_list('title', flat=True))
        self.assertEqual(len(titles), 2, f'expected both documents, got {titles}')
        self.assertIn('first.pdf', titles)
        self.assertIn('second.pdf', titles)

    def test_several_files_upload_in_one_go(self):
        self._upload([upload('a.pdf'), upload('b.pdf'), upload('c.pdf')])
        self.assertEqual(self.customer.documents.count(), 3)

    def test_the_detail_page_lists_every_document(self):
        self._upload([upload('cnic.pdf')])
        self._upload([upload('agreement.pdf')])
        response = self.client.get(
            reverse('customer_detail', args=[self.customer.pk]))
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn('cnic.pdf', body)
        self.assertIn('agreement.pdf', body)

    # ── titles ─────────────────────────────────────────────────────────────
    def test_a_title_is_used_when_one_file_is_uploaded(self):
        self._upload([upload('scan.pdf')], title='CNIC copy')
        self.assertEqual(self.customer.documents.first().title, 'CNIC copy')

    def test_the_filename_wins_when_several_files_share_one_title(self):
        """"Contract (2)" tells nobody which file they are looking at."""
        self._upload([upload('a.pdf'), upload('b.pdf')], title='Contract')
        titles = set(self.customer.documents.values_list('title', flat=True))
        self.assertEqual(titles, {'a.pdf', 'b.pdf'})

    # ── validation ─────────────────────────────────────────────────────────
    def test_a_disallowed_type_is_refused_and_named(self):
        response = self._upload([SimpleUploadedFile('payload.exe', b'MZ')])
        self.assertEqual(self.customer.documents.count(), 0)
        self.assertContains(response, 'payload.exe')

    def test_an_empty_file_is_refused(self):
        """Django's own wording — FileField rejects it before our checks."""
        response = self._upload([SimpleUploadedFile('empty.pdf', b'')])
        self.assertEqual(self.customer.documents.count(), 0)
        self.assertContains(response, 'empty')

    def test_uploading_nothing_reports_it(self):
        """This submitted cleanly before `required` was enforced in clean().

        The base FileField checks the raw value, which for a multi-upload is a
        list it does not understand, so an empty submission validated and the
        view reported "0 document(s) uploaded" as a success.
        """
        response = self.client.post(
            reverse('customer_document_upload', args=[self.customer.pk]),
            {'title': 'x'}, follow=True)
        self.assertEqual(self.customer.documents.count(), 0)
        self.assertContains(response, 'at least one file')
        self.assertNotContains(response, '0 document')

    # ── delete ─────────────────────────────────────────────────────────────
    def test_delete_removes_the_row_and_the_file(self):
        self._upload([upload('gone.pdf')])
        doc = self.customer.documents.get()
        storage, name = doc.file.storage, doc.file.name
        self.assertTrue(storage.exists(name))
        self.client.post(reverse('customer_document_delete', args=[doc.pk]),
                         follow=True)
        self.assertEqual(self.customer.documents.count(), 0)
        self.assertFalse(
            storage.exists(name),
            'the file is still on disk — it would stay downloadable by URL')

    def test_deleting_the_legacy_document_clears_the_old_field_too(self):
        """Otherwise the page header keeps offering a link to a deleted file."""
        self.customer.document.save('legacy.pdf', upload('legacy.pdf'), save=True)
        doc = CustomerDocument.objects.create(
            customer=self.customer, title='legacy.pdf',
            file=self.customer.document.name)
        self.client.post(reverse('customer_document_delete', args=[doc.pk]),
                         follow=True)
        self.customer.refresh_from_db()
        self.assertFalse(self.customer.document)

    # ── the two upload paths stay in step ──────────────────────────────────
    def test_a_file_uploaded_through_the_customer_form_is_listed(self):
        """The single field still exists; what goes through it must show up."""
        data = {
            'first_name': 'Ali', 'last_name': 'Kashif',
            'cnic': '35202-1507818-1', 'phone': '+92-332-1507818',
            'is_active': 'on',
        }
        data['document'] = upload('via-form.pdf')
        response = self.client.post(
            reverse('customer_edit', args=[self.customer.pk]), data, follow=True)
        self.assertEqual(response.status_code, 200)
        titles = list(self.customer.documents.values_list('title', flat=True))
        self.assertIn('via-form.pdf', titles,
                      'a file uploaded on the customer form is missing from '
                      'the document list')

    def test_mirroring_does_not_duplicate_on_a_later_save(self):
        self.customer.document.save('once.pdf', upload('once.pdf'), save=True)
        data = {
            'first_name': 'Ali', 'last_name': 'Kashif',
            'cnic': '35202-1507818-1', 'phone': '+92-332-1507818',
            'is_active': 'on', 'city': 'Karachi',
        }
        self.client.post(reverse('customer_edit', args=[self.customer.pk]),
                         data, follow=True)
        self.client.post(reverse('customer_edit', args=[self.customer.pk]),
                         data, follow=True)
        self.assertEqual(
            self.customer.documents.filter(file=self.customer.document.name).count(),
            1, 'the same file was recorded more than once')

    # ── access ─────────────────────────────────────────────────────────────
    def test_a_sales_user_cannot_upload(self):
        other = User.objects.create_user('sales1', 's@example.com', 'pass12345')
        UserProfile.objects.update_or_create(
            user=other, defaults={'role': 'sales'})
        self.client.force_login(other)
        self._upload([upload('nope.pdf')])
        self.assertEqual(self.customer.documents.count(), 0)

    def test_upload_rejects_get(self):
        response = self.client.get(
            reverse('customer_document_upload', args=[self.customer.pk]))
        self.assertEqual(response.status_code, 405)
