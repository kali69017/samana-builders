"""Tests for the Employee reporting-manager field and document uploads."""
from datetime import date

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from core.models import AuditLog, UserProfile

from .forms import EmployeeDocumentForm, EmployeeForm
from .models import Department, Employee, EmployeeDocument


def make_employee(first='Ada', last='Lovelace', **extra):
    return Employee.objects.create(
        first_name=first, last_name=last, joining_date=date(2026, 1, 1), **extra)


def pdf_upload(name='cnic.pdf'):
    return SimpleUploadedFile(name, b'%PDF-1.4 fake', content_type='application/pdf')


class ManagerFieldTest(TestCase):
    def test_manager_can_be_assigned_and_reverse_accessor_works(self):
        boss = make_employee('Grace', 'Hopper')
        report = make_employee(manager=boss)
        self.assertEqual(report.manager, boss)
        self.assertIn(report, boss.direct_reports.all())

    def test_manager_is_optional(self):
        emp = make_employee()
        # created_by is null=True but not blank=True (pre-existing), so exclude it.
        emp.full_clean(exclude=['created_by'])
        self.assertIsNone(emp.manager)

    def test_employee_cannot_report_to_themselves(self):
        emp = make_employee()
        emp.manager = emp
        with self.assertRaises(ValidationError) as ctx:
            emp.clean()
        self.assertIn('themselves', str(ctx.exception))

    def test_direct_cycle_is_rejected(self):
        a = make_employee('A', 'One')
        b = make_employee('B', 'Two', manager=a)
        a.manager = b
        with self.assertRaises(ValidationError) as ctx:
            a.clean()
        self.assertIn('already reports to this one', str(ctx.exception))

    def test_indirect_cycle_is_rejected(self):
        a = make_employee('A', 'One')
        b = make_employee('B', 'Two', manager=a)
        c = make_employee('C', 'Three', manager=b)
        a.manager = c
        with self.assertRaises(ValidationError):
            a.clean()

    def test_management_chain_is_ordered_nearest_first(self):
        top = make_employee('Top', 'Boss')
        mid = make_employee('Mid', 'Boss', manager=top)
        junior = make_employee('Jr', 'Dev', manager=mid)
        self.assertEqual([e.pk for e in junior.management_chain], [mid.pk, top.pk])

    def test_management_chain_terminates_on_a_cycle(self):
        """A cycle written straight to the DB must not hang the property."""
        a = make_employee('A', 'One')
        b = make_employee('B', 'Two', manager=a)
        Employee.objects.filter(pk=a.pk).update(manager=b)
        a.refresh_from_db()
        self.assertEqual(len(a.management_chain), 1)

    def test_manager_set_null_on_manager_delete(self):
        boss = make_employee('Grace', 'Hopper')
        report = make_employee(manager=boss)
        boss.delete()
        report.refresh_from_db()
        self.assertIsNone(report.manager)

    def test_form_excludes_self_from_manager_choices(self):
        emp = make_employee()
        other = make_employee('Other', 'Person')
        choices = EmployeeForm(instance=emp).fields['manager'].queryset
        self.assertNotIn(emp, choices)
        self.assertIn(other, choices)

    def test_form_excludes_resigned_employees_from_manager_choices(self):
        make_employee('Gone', 'Away', status='resigned')
        emp = make_employee()
        labels = [e.full_name for e in EmployeeForm(instance=emp).fields['manager'].queryset]
        self.assertNotIn('Gone Away', labels)

    def test_form_keeps_the_saved_manager_selectable_even_if_resigned(self):
        boss = make_employee('Gone', 'Away')
        emp = make_employee(manager=boss)
        boss.status = 'resigned'
        boss.save(update_fields=['status'])
        self.assertIn(boss, EmployeeForm(instance=emp).fields['manager'].queryset)


class EmployeeDocumentUploadTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('hruser', 'hr@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='hr')
        self.client.force_login(self.user)
        self.dept = Department.objects.create(name='Engineering')

    def _create_payload(self, **extra):
        payload = {
            'first_name': 'New', 'last_name': 'Hire',
            'department': self.dept.pk, 'joining_date': '2026-01-01',
            'status': 'active',
        }
        payload.update(extra)
        return payload

    def test_create_view_saves_uploaded_documents(self):
        """Regression: the view omitted request.FILES, silently dropping uploads."""
        response = self.client.post(
            reverse('hr_employee_create'),
            self._create_payload(documents=[pdf_upload('contract.pdf')]),
        )
        self.assertEqual(response.status_code, 302)
        emp = Employee.objects.get(first_name='New')
        self.assertEqual(emp.documents.count(), 1)
        doc = emp.documents.first()
        self.assertEqual(doc.title, 'contract.pdf')
        self.assertEqual(doc.uploaded_by, self.user)

    def test_create_view_saves_several_documents(self):
        self.client.post(
            reverse('hr_employee_create'),
            self._create_payload(documents=[pdf_upload('a.pdf'), pdf_upload('b.pdf')]),
        )
        self.assertEqual(Employee.objects.get(first_name='New').documents.count(), 2)

    def test_create_view_still_works_with_no_documents(self):
        response = self.client.post(reverse('hr_employee_create'), self._create_payload())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Employee.objects.get(first_name='New').documents.count(), 0)

    def test_create_view_persists_manager(self):
        boss = make_employee('Grace', 'Hopper')
        self.client.post(reverse('hr_employee_create'),
                         self._create_payload(manager=boss.pk))
        self.assertEqual(Employee.objects.get(first_name='New').manager, boss)

    def test_upload_view_attaches_document_with_given_title(self):
        emp = make_employee()
        response = self.client.post(
            reverse('hr_employee_document_upload', args=[emp.pk]),
            {'title': 'CNIC copy', 'documents': [pdf_upload()]},
        )
        self.assertRedirects(response, reverse('hr_employee_detail', args=[emp.pk]))
        self.assertEqual(emp.documents.get().title, 'CNIC copy')

    def test_upload_view_uses_filenames_when_several_files(self):
        emp = make_employee()
        self.client.post(
            reverse('hr_employee_document_upload', args=[emp.pk]),
            {'title': 'Ignored', 'documents': [pdf_upload('one.pdf'), pdf_upload('two.pdf')]},
        )
        self.assertEqual(
            sorted(emp.documents.values_list('title', flat=True)), ['one.pdf', 'two.pdf'])

    def test_upload_view_rejects_a_disallowed_extension(self):
        emp = make_employee()
        bad = SimpleUploadedFile('payload.exe', b'MZ binary', content_type='application/exe')
        self.client.post(reverse('hr_employee_document_upload', args=[emp.pk]),
                         {'documents': [bad]})
        self.assertEqual(emp.documents.count(), 0)

    def test_upload_view_rejects_an_empty_file(self):
        emp = make_employee()
        empty = SimpleUploadedFile('empty.pdf', b'', content_type='application/pdf')
        self.client.post(reverse('hr_employee_document_upload', args=[emp.pk]),
                         {'documents': [empty]})
        self.assertEqual(emp.documents.count(), 0)

    def test_upload_view_is_post_only(self):
        emp = make_employee()
        response = self.client.get(reverse('hr_employee_document_upload', args=[emp.pk]))
        self.assertEqual(response.status_code, 405)

    def test_upload_writes_an_audit_log(self):
        emp = make_employee()
        self.client.post(reverse('hr_employee_document_upload', args=[emp.pk]),
                         {'documents': [pdf_upload()]})
        self.assertTrue(AuditLog.objects.filter(
            model_name='EmployeeDocument', action='create').exists())

    def test_delete_view_removes_the_document(self):
        emp = make_employee()
        doc = EmployeeDocument.objects.create(
            employee=emp, title='Contract', file=pdf_upload('c.pdf'))
        response = self.client.post(
            reverse('hr_employee_document_delete', args=[doc.pk]))
        self.assertRedirects(response, reverse('hr_employee_detail', args=[emp.pk]))
        self.assertEqual(emp.documents.count(), 0)

    def test_detail_page_renders_the_documents_section(self):
        """Regression: the view always passed `documents` but no template used it."""
        emp = make_employee()
        EmployeeDocument.objects.create(
            employee=emp, title='Degree scan', file=pdf_upload('d.pdf'))
        response = self.client.get(reverse('hr_employee_detail', args=[emp.pk]))
        self.assertContains(response, 'Degree scan')

    def test_detail_page_shows_the_reporting_manager(self):
        boss = make_employee('Grace', 'Hopper')
        emp = make_employee(manager=boss)
        response = self.client.get(reverse('hr_employee_detail', args=[emp.pk]))
        self.assertContains(response, 'Reports To')
        self.assertContains(response, 'Grace Hopper')


class EmployeeDocumentPermissionTest(TestCase):
    def setUp(self):
        self.employee = make_employee()
        self.doc = EmployeeDocument.objects.create(
            employee=self.employee, title='Contract', file=pdf_upload('c.pdf'))

    def test_non_hr_roles_cannot_upload_or_delete(self):
        for role in ['sales', 'accounts', 'staff']:
            with self.subTest(role=role):
                user = User.objects.create_user(f'u_{role}', f'{role}@e.com', 'pass12345')
                UserProfile.objects.create(user=user, role=role)
                self.client.force_login(user)

                upload = self.client.post(
                    reverse('hr_employee_document_upload', args=[self.employee.pk]),
                    {'documents': [pdf_upload()]})
                self.assertEqual(upload.status_code, 302)
                self.assertEqual(upload.url, reverse('dashboard'))

                delete = self.client.post(
                    reverse('hr_employee_document_delete', args=[self.doc.pk]))
                self.assertEqual(delete.status_code, 302)
                self.assertEqual(delete.url, reverse('dashboard'))
                self.assertTrue(EmployeeDocument.objects.filter(pk=self.doc.pk).exists())


class EmptyDocumentUploadTest(TestCase):
    """Uploading nothing must be refused, not reported as a success.

    `MultiFileField.clean` returned `[]` for an empty submission without
    consulting `required`, because the base `FileField` validates the raw
    value and a multi-upload hands it a list it does not understand. The form
    then validated, `employee_document_upload_view` looped over nothing, and
    the user was told "0 document(s) uploaded." — with an audit entry saying
    the same thing.
    """

    def setUp(self):
        self.user = User.objects.create_user('hr2', 'hr2@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='hr')
        self.client.force_login(self.user)
        self.employee = Employee.objects.create(
            first_name='Doc', last_name='Owner',
            joining_date=date(2026, 1, 1), status='active')

    def test_the_upload_form_refuses_an_empty_submission(self):
        form = EmployeeDocumentForm({'title': 'CNIC'}, {})
        self.assertFalse(form.is_valid())
        self.assertIn('at least one file', ' '.join(form.errors['documents']))

    def test_the_view_does_not_claim_success_for_nothing(self):
        response = self.client.post(
            reverse('hr_employee_document_upload', args=[self.employee.pk]),
            {'title': 'CNIC'}, follow=True)
        body = response.content.decode()
        self.assertEqual(self.employee.documents.count(), 0)
        self.assertNotIn('0 document(s) uploaded', body)
        self.assertIn('at least one file', body)

    def test_no_audit_entry_is_written_for_an_empty_upload(self):
        before = AuditLog.objects.filter(model_name='EmployeeDocument').count()
        self.client.post(
            reverse('hr_employee_document_upload', args=[self.employee.pk]),
            {'title': 'CNIC'}, follow=True)
        self.assertEqual(
            AuditLog.objects.filter(model_name='EmployeeDocument').count(), before,
            'an empty upload still recorded an audit entry')

    def test_documents_stay_optional_on_the_employee_form(self):
        """The create/edit form must not start demanding an attachment."""
        form = EmployeeForm({})
        form.is_valid()
        self.assertNotIn('documents', form.errors)
