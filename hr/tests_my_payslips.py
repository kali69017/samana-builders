"""Employees view and download their own payslips (client meeting notes, 2026-12).

Every payslip route was `@payroll_access`, so an ordinary employee got a 302 to
the dashboard and there was no payslip PDF anywhere in the system.

The property this suite exists to protect is **object-level ownership**: a slip
belonging to someone else must be indistinguishable from one that does not
exist. The tests assert `404` explicitly rather than "not 200", because a 403
would confirm the slip exists and belongs to a colleague — and on a payroll
document that inference is itself the leak.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from hr.models import (
    Department, Designation, Employee, PayrollRun, SalaryComponent,
    SalarySlip, SalarySlipItem,
)


class PayslipTestCase(TestCase):
    def setUp(self):
        self.dept = Department.objects.create(name='Engineering')
        self.desig = Designation.objects.create(title='Engineer')
        self.basic = SalaryComponent.objects.create(
            name='Basic Pay', component_type='earning')
        self.tax = SalaryComponent.objects.create(
            name='Income Tax', component_type='deduction')

        self.user = User.objects.create_user('emp_self', 'self@example.com', 'pass12345')
        self.employee = self.make_employee('Mine', '40101-4010101-1', '03004010101',
                                           user=self.user)
        self.other_user = User.objects.create_user(
            'emp_other', 'other@example.com', 'pass12345')
        self.colleague = self.make_employee('Theirs', '40102-4010102-2', '03004010102',
                                            user=self.other_user)
        self.run = PayrollRun.objects.create(month=2, year=2026)

    def make_employee(self, first, cnic, phone, user=None):
        return Employee.objects.create(
            first_name=first, last_name='Person', cnic=cnic, phone=phone,
            department=self.dept, designation=self.desig,
            joining_date=date(2026, 1, 1), user=user)

    def make_slip(self, employee=None, status='approved', run=None):
        slip = SalarySlip.objects.create(
            employee=employee or self.employee, run=run or self.run, status=status)
        SalarySlipItem.objects.create(
            slip=slip, component=self.basic, amount=Decimal('80000'))
        SalarySlipItem.objects.create(
            slip=slip, component=self.tax, amount=Decimal('5000'))
        slip.recalculate()
        slip.refresh_from_db()
        return slip


class OwnershipTests(PayslipTestCase):
    """The boundary. A foreign slip must 404, never 403."""

    def setUp(self):
        super().setUp()
        self.mine = self.make_slip()
        self.theirs = self.make_slip(employee=self.colleague)
        self.client.force_login(self.user)

    def test_the_list_shows_only_my_slips(self):
        response = self.client.get(reverse('hr_my_payslips'))
        self.assertEqual(response.status_code, 200)
        slips = list(response.context['slips'])
        self.assertEqual(slips, [self.mine])
        self.assertNotIn(self.theirs, slips)

    def test_a_colleagues_slip_detail_is_404_not_403(self):
        response = self.client.get(
            reverse('hr_my_payslip_detail', args=[self.theirs.pk]))
        self.assertEqual(
            response.status_code, 404,
            'a 403 would confirm the slip exists and belongs to someone else')

    def test_a_colleagues_slip_pdf_is_404(self):
        """The PDF must not have its own route to the object."""
        response = self.client.get(
            reverse('hr_my_payslip_pdf', args=[self.theirs.pk]))
        self.assertEqual(response.status_code, 404)

    def test_a_nonexistent_slip_is_also_404(self):
        """Indistinguishable from a foreign one — that is the point."""
        response = self.client.get(reverse('hr_my_payslip_detail', args=[999999]))
        self.assertEqual(response.status_code, 404)

    def test_my_own_slip_opens(self):
        response = self.client.get(
            reverse('hr_my_payslip_detail', args=[self.mine.pk]))
        self.assertEqual(response.status_code, 200)


class VisibilityTests(PayslipTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)

    def test_a_draft_slip_is_hidden(self):
        """Draft items are still editable by HR, so the number will change."""
        draft = self.make_slip(status='draft')
        self.assertEqual(
            self.client.get(reverse('hr_my_payslip_detail', args=[draft.pk])).status_code,
            404)
        self.assertNotIn(draft, self.client.get(reverse('hr_my_payslips')).context['slips'])

    def test_approving_a_draft_makes_it_visible(self):
        slip = self.make_slip(status='draft')
        slip.status = 'approved'
        slip.save()
        self.assertEqual(
            self.client.get(reverse('hr_my_payslip_detail', args=[slip.pk])).status_code,
            200)

    def test_a_paid_slip_is_visible(self):
        slip = self.make_slip(status='paid')
        self.assertEqual(
            self.client.get(reverse('hr_my_payslip_detail', args=[slip.pk])).status_code,
            200)

    def test_an_approved_slip_is_marked_provisional(self):
        slip = self.make_slip(status='approved')
        html = self.client.get(
            reverse('hr_my_payslip_detail', args=[slip.pk]),
        ).content.decode('utf-8', 'replace')
        self.assertIn('not yet disbursed', html)

    def test_a_paid_slip_is_not_marked_provisional(self):
        slip = self.make_slip(status='paid')
        html = self.client.get(
            reverse('hr_my_payslip_detail', args=[slip.pk]),
        ).content.decode('utf-8', 'replace')
        self.assertNotIn('not yet disbursed', html)


class AccessTests(PayslipTestCase):
    def test_anonymous_is_sent_to_login(self):
        response = self.client.get(reverse('hr_my_payslips'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response['Location'])

    def test_a_user_with_no_employee_row_is_redirected_with_a_message(self):
        """Authenticated but unlinked — a message, not a 404."""
        stranger = User.objects.create_user('nobody', 'n@example.com', 'pass12345')
        self.client.force_login(stranger)
        slip = self.make_slip()
        for name, args in [('hr_my_payslips', []),
                           ('hr_my_payslip_detail', [slip.pk]),
                           ('hr_my_payslip_pdf', [slip.pk])]:
            with self.subTest(route=name):
                response = self.client.get(reverse(name, args=args), follow=True)
                self.assertContains(response, 'employee profile')

    def test_an_employee_needs_no_erp_role(self):
        """The whole point: an ordinary employee has no UserProfile at all."""
        self.assertFalse(hasattr(self.user, 'profile'))
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('hr_my_payslips')).status_code, 200)


class PdfTests(PayslipTestCase):
    def setUp(self):
        super().setUp()
        self.slip = self.make_slip(status='paid')
        self.client.force_login(self.user)

    def test_the_pdf_renders(self):
        response = self.client.get(reverse('hr_my_payslip_pdf', args=[self.slip.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertTrue(response.content.startswith(b'%PDF'))

    def test_the_filename_identifies_the_employee_and_period(self):
        response = self.client.get(reverse('hr_my_payslip_pdf', args=[self.slip.pk]))
        disposition = response['Content-Disposition']
        self.assertIn(self.employee.employee_id, disposition)
        self.assertIn('2026-02', disposition)

    def test_the_pdf_template_carries_the_figures(self):
        """Assert against the rendered HTML — pisa output is not greppable."""
        from django.template.loader import render_to_string
        from hr.views import _split_slip_items
        earnings, deductions = _split_slip_items(self.slip)
        html = render_to_string('hr/payslip_pdf.html', {
            'slip': self.slip, 'employee': self.employee, 'run': self.run,
            'earnings': earnings, 'deductions': deductions,
            'net_words': 'Seventy Five Thousand', 'payment': None,
        })
        self.assertIn('Basic Pay', html)
        self.assertIn('Income Tax', html)
        # Title case, not "SALARY SLIP". The document titles are set in
        # `{% block doc_title %}` and rendered as written: xhtml2pdf does not
        # implement `text-transform`, so a CSS-uppercased heading is a lie the
        # PDF never tells. All seven documents now read in title case.
        self.assertIn('Salary Slip', html)
        self.assertIn(self.employee.employee_id, html)
        # The figures themselves, separated — this file is named for them and
        # checked none of them before.
        self.assertIn('80,000.00', html)   # total earnings
        self.assertIn('5,000.00', html)    # total deductions
        self.assertIn('75,000.00', html)   # net pay

    def test_internal_notes_are_not_printed(self):
        """Employees download this PDF themselves."""
        from django.template.loader import render_to_string
        self.slip.notes = 'hold next increment'
        html = render_to_string('hr/payslip_pdf.html', {
            'slip': self.slip, 'employee': self.employee, 'run': self.run})
        self.assertNotIn('hold next increment', html)

    def test_the_provisional_banner_is_on_an_approved_pdf_only(self):
        from django.template.loader import render_to_string
        from hr.views import _split_slip_items

        def render(slip):
            earnings, deductions = _split_slip_items(slip)
            return render_to_string('hr/payslip_pdf.html', {
                'slip': slip, 'employee': slip.employee, 'run': slip.run,
                'earnings': earnings, 'deductions': deductions,
                'net_words': 'x', 'payment': None,
            })

        approved = self.make_slip(status='approved',
                                  run=PayrollRun.objects.create(month=3, year=2026))
        self.assertIn('PROVISIONAL', render(approved))
        self.assertNotIn('PROVISIONAL', render(self.slip))


class HrPdfTests(PayslipTestCase):
    """HR must be able to produce the payslip too."""

    def test_payroll_staff_can_download_any_slip(self):
        from core.models import UserProfile
        hr_user = User.objects.create_user('hr_pdf', 'hr@example.com', 'pass12345')
        UserProfile.objects.create(user=hr_user, role='hr')
        slip = self.make_slip(employee=self.colleague, status='paid')
        self.client.force_login(hr_user)
        response = self.client.get(reverse('hr_salary_slip_pdf', args=[slip.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b'%PDF'))

    def test_an_ordinary_employee_cannot_use_the_hr_route(self):
        slip = self.make_slip(employee=self.colleague, status='paid')
        self.client.force_login(self.user)
        response = self.client.get(reverse('hr_salary_slip_pdf', args=[slip.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/dashboard/', response['Location'])


class SidebarTests(PayslipTestCase):
    def test_an_employee_sees_the_link(self):
        self.client.force_login(self.user)
        html = self.client.get(reverse('hr_my_payslips')).content.decode('utf-8', 'replace')
        self.assertIn('/hr/my-payslips/', html)

    def test_a_non_employee_does_not(self):
        from core.models import UserProfile
        staff = User.objects.create_user('plain', 'p@example.com', 'pass12345')
        UserProfile.objects.create(user=staff, role='accounts')
        self.client.force_login(staff)
        html = self.client.get(reverse('dashboard')).content.decode('utf-8', 'replace')
        self.assertNotIn('/hr/my-payslips/', html)


class AmountInWordsTests(PayslipTestCase):
    """The words line must read once, not twice.

    `payments.utils.amount_in_words` returns the complete phrase — "Rupees
    Seventy Five Thousand Only" — so the payslip template adding its own
    "Rupees" prefix and "only." suffix printed

        Rupees Rupees Seventy Five Thousand Only only.

    on every payslip PDF, which is what a staff member sees when they download
    their own payslip. Found by looking at a real PDF from production, not by a
    test: the page rendered, the status was 200, and nothing raised.

    `receipt_pdf.html` and `receipt_detail.html` render the helper's output
    bare and were always correct; this pins all three to that convention.
    """

    def setUp(self):
        super().setUp()
        self.slip = self.make_slip()
        self.client.force_login(self.user)

    def pdf_text(self):
        """The payslip PDF's HTML source, before xhtml2pdf renders it.

        Asserting on the generated PDF bytes would test the PDF library; what
        matters here is the text the template produces.
        """
        from django.template.loader import render_to_string

        from payments.utils import amount_in_words
        return render_to_string('hr/payslip_pdf.html', {
            'slip': self.slip,
            'employee': self.employee,
            'earnings': [],
            'deductions': [],
            'net_words': amount_in_words(self.slip.net),
            'pdf_logo_uri': '',
        })

    def test_the_words_line_says_rupees_once(self):
        html = self.pdf_text()
        self.assertNotIn('Rupees Rupees', html)
        self.assertEqual(html.count('Rupees'), 1,
                         'the amount in words should name Rupees exactly once')

    def test_the_words_line_says_only_once(self):
        html = self.pdf_text()
        self.assertNotIn('Only only', html)
        self.assertNotIn('only only', html.lower().replace('Only only', 'X'))

    def test_the_words_line_matches_the_helper(self):
        from payments.utils import amount_in_words

        expected = amount_in_words(self.slip.net)
        self.assertIn(expected, self.pdf_text())
        # And the helper itself already carries both words.
        self.assertTrue(expected.startswith('Rupees'))
        self.assertTrue(expected.endswith('Only'))

    def test_the_pdf_route_still_renders(self):
        response = self.client.get(
            reverse('hr_my_payslip_pdf', args=[self.slip.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')

    def test_receipts_render_the_helper_bare(self):
        """The convention this fix aligns to — guard it against drift."""
        import pathlib
        for name in ('templates/receipt_pdf.html', 'templates/receipt_detail.html'):
            source = pathlib.Path(name).read_text(encoding='utf-8', errors='replace')
            self.assertNotIn('Rupees {{', source, f'{name} double-wraps the words')
