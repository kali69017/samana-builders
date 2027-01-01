"""Guards for the shared PDF chrome (`templates/pdf_base.html`).

Every one of these pins something that was actually wrong before the base
template existed, and every one of them is invisible to a status-code check —
the PDF renders, returns 200 and is a valid PDF in all of the broken cases.
That is why these assert on *drawn text*, not on the response.

What was wrong:

* money was formatted in zero of the seven templates, so a receipt printed
  "Rs. 1500"; the financial report used `intcomma` in its KPI tiles and nothing
  in its own table, and so contradicted itself on one page;
* none of the seven numbered their pages — the ledger ran to 60;
* the ledger's column headings did not repeat, leaving 59 unlabelled pages,
  because `repeat` is read off <table> and it was relying on <thead>;
* signature rules were empty `<div>`s with a `border-top`, which draw nothing
  at all in xhtml2pdf — an element with no content has no height;
* the company name, address and phone were hardcoded into each template, so
  editing Company Settings changed nothing on any document sent to a customer.
"""
import re
from datetime import date
from decimal import Decimal
from io import BytesIO

from django.contrib.auth.models import User
from django.test import TestCase

from bookings.models import Booking
from core.models import CompanySettings
from customers.models import Customer
from properties.models import Plot, Project, ProjectPhase

from .models import Payment, Receipt
from .pdf_utils import (generate_customer_profile_pdf, generate_invoice_pdf,
                        generate_receipt_pdf, render_to_pdf)

#: Every PDF template in the ERP. A new one must be added here.
PDF_TEMPLATES = [
    'receipt_pdf.html',
    'invoice_pdf.html',
    'customer_profile_pdf.html',
    'financial_reports_pdf.html',
    'finance/ledger_pdf.html',
    'finance/trial_balance_pdf.html',
    'hr/payslip_pdf.html',
]


def pdf_text(data):
    """All text drawn in a PDF, as one string."""
    from pypdf import PdfReader
    reader = PdfReader(BytesIO(data))
    return '\n'.join(page.extract_text() or '' for page in reader.pages)


class PdfBaseWiringTest(TestCase):
    """Structural checks that need no data."""

    def _source(self, name, strip_comments=False):
        from django.template.loader import get_template
        with open(get_template(name).origin.name, encoding='utf-8') as handle:
            source = handle.read()
        if strip_comments:
            # These templates document the xhtml2pdf traps they work around,
            # and that prose contains the very markup being searched for — the
            # repeat check below matched "<table>" inside the sentence
            # explaining that repeat goes on <table>. A guard that reads its
            # own documentation is not checking anything.
            source = re.sub(r'{%\s*comment\s*%}.*?{%\s*endcomment\s*%}', '',
                            source, flags=re.S)
            source = re.sub(r'{#.*?#}', '', source, flags=re.S)
        return source

    def test_every_pdf_template_extends_the_shared_base(self):
        """A template that does not inherit gets no page numbers, no footer
        and its own private idea of what a table looks like — which is how the
        seven drifted apart in the first place."""
        for name in PDF_TEMPLATES:
            with self.subTest(template=name):
                self.assertRegex(
                    self._source(name), r'{%\s*extends\s+"pdf_base\.html"\s*%}',
                    f'{name} does not extend pdf_base.html.')

    def test_no_pdf_template_hardcodes_the_office_address(self):
        """The address belongs to CompanySettings. It was pasted into all
        seven footers, so the client could edit their address and every
        document they sent still carried the old one."""
        for name in PDF_TEMPLATES:
            with self.subTest(template=name):
                self.assertNotIn(
                    'Shayan Iconic Tower', self._source(name, strip_comments=True),
                    f'{name} hardcodes the office address; pdf_base.html '
                    f'renders it from CompanySettings.')

    def test_the_base_draws_a_page_number(self):
        self.assertIn('<pdf:pagenumber>', self._source('pdf_base.html'))
        self.assertIn('<pdf:pagecount>', self._source('pdf_base.html'))

    def test_signature_rules_are_cell_borders_not_empty_divs(self):
        """`<div class="sig-line"></div>` drew nothing: an element with no
        content has no height in xhtml2pdf, so its border-top never painted
        and every signature caption floated under blank space."""
        for name in PDF_TEMPLATES:
            with self.subTest(template=name):
                self.assertNotIn(
                    '<div class="sig-line"></div>', self._source(name),
                    f'{name} uses an empty bordered div for a signature rule; '
                    f'it will not draw. Use <td class="sig"> instead.')

    def test_multi_page_tables_ask_for_repeating_headers(self):
        """`repeat="1"` goes on <table>; xhtml2pdf never reads it off <thead>.
        The ledger had a <thead> and still printed 59 unlabelled pages."""
        for name in ('finance/ledger_pdf.html', 'finance/trial_balance_pdf.html',
                     'customer_profile_pdf.html', 'financial_reports_pdf.html'):
            with self.subTest(template=name):
                source = self._source(name, strip_comments=True)
                for table in re.findall(r'<table[^>]*>(?=(?:(?!</table>).)*?<thead)',
                                        source, flags=re.S):
                    self.assertIn(
                        'repeat=', table,
                        f'{name} has a table with a <thead> and no repeat="1"; '
                        f'its headings will not repeat past page 1.')


class PdfRenderingTest(TestCase):
    """The documents themselves, rendered and read back."""

    def setUp(self):
        self.user = User.objects.create_user('pdfu', 'p@example.com', 'pass12345')
        project = Project.objects.create(name='Riverside', location='Lahore',
                                         total_plots=1, status='booking_open')
        phase = ProjectPhase.objects.create(project=project, phase_number=1,
                                            name='Phase 1', total_plots=1,
                                            price_per_marla=Decimal('100000'))
        plot = Plot.objects.create(project=project, phase=phase, plot_number='A-1',
                                   size_marla=Decimal('5'), size_sqft=Decimal('1361.25'),
                                   price=Decimal('1500000'), holding_deposit=Decimal('50000'),
                                   status='available')
        self.customer = Customer.objects.create(
            first_name='Zainab', last_name='Hussain', cnic='42801-8901234-8',
            phone='+92-338-1000008')
        self.booking = Booking.objects.create(
            customer=self.customer, plot=plot, total_amount=Decimal('1500000'),
            booking_date=date(2026, 10, 18))
        self.payment = Payment.objects.create(
            booking=self.booking, amount=Decimal('1500'), payment_date=date(2026, 10, 18),
            payment_type='down_payment', payment_method='cash', status='verified')
        self.receipt = Receipt.objects.create(payment=self.payment,
                                              generated_by=self.user,
                                              receipt_date=date(2026, 10, 18))

    # -- money ------------------------------------------------------------
    def test_a_receipt_separates_thousands(self):
        """"Rs. 1500" was what a customer actually received."""
        text = pdf_text(generate_receipt_pdf(self.receipt))
        self.assertIn('1,500.00', text)
        self.assertNotRegex(text, r'Rs\. ?1500\b')

    def test_an_invoice_separates_thousands(self):
        text = pdf_text(generate_invoice_pdf(self.booking))
        self.assertIn('1,500,000', text)
        self.assertNotRegex(text, r'Rs\. ?1500000\b')

    # -- page numbers -----------------------------------------------------
    def test_documents_number_their_pages(self):
        for label, data in (
            ('receipt', generate_receipt_pdf(self.receipt)),
            ('invoice', generate_invoice_pdf(self.booking)),
            ('customer profile', generate_customer_profile_pdf(self.customer)),
        ):
            with self.subTest(document=label):
                self.assertRegex(pdf_text(data), r'Page\s*1\s*of\s*\d+')

    # -- data that was passed in and thrown away --------------------------
    def test_the_customer_profile_states_what_it_is(self):
        """It carried no title at all — a printed copy never said."""
        self.assertIn('Customer Profile', pdf_text(generate_customer_profile_pdf(self.customer)))

    def test_the_customer_profile_lists_payments(self):
        """`payments` was passed into the context and never rendered."""
        text = pdf_text(generate_customer_profile_pdf(self.customer))
        self.assertIn(self.payment.payment_id, text)

    def test_the_invoice_is_no_longer_titled_bank_invoice(self):
        """It promised payee bank details it has never carried."""
        text = pdf_text(generate_invoice_pdf(self.booking))
        self.assertIn('Booking Invoice', text)
        self.assertNotIn('BANK INVOICE', text.upper().replace('BOOKING INVOICE', ''))

    # -- company settings --------------------------------------------------
    def test_the_company_name_comes_from_settings(self):
        settings_obj = CompanySettings.load()
        settings_obj.company_name = 'Renamed Developers (Pvt) Ltd'
        settings_obj.save(update_fields=['company_name'])
        self.assertIn('Renamed Developers', pdf_text(generate_receipt_pdf(self.receipt)))

    def test_render_to_pdf_supplies_company_without_a_request(self):
        """These render from management commands and background jobs, where no
        request exists, so no context processor runs. Before this, every PDF
        fell back to the hardcoded company details."""
        from unittest.mock import patch

        captured = {}

        class _CapturingTemplate:
            def render(self, context):
                captured.update(context)
                return '<html><body>ok</body></html>'

        with patch('payments.pdf_utils.get_template',
                   return_value=_CapturingTemplate()):
            render_to_pdf('anything.html', {'thing': 1})

        self.assertIn('company', captured)
        self.assertIsNotNone(captured['company'])
        self.assertIn('pdf_logo_uri', captured)

    def test_an_explicit_company_in_the_context_is_not_overwritten(self):
        """A caller that has already resolved it keeps its own object."""
        from unittest.mock import patch

        captured = {}
        sentinel = CompanySettings.load()

        class _CapturingTemplate:
            def render(self, context):
                captured.update(context)
                return '<html><body>ok</body></html>'

        with patch('payments.pdf_utils.get_template',
                   return_value=_CapturingTemplate()):
            render_to_pdf('anything.html', {'company': sentinel})
        self.assertIs(captured['company'], sentinel)

    def test_a_multi_line_address_does_not_lose_the_footer(self):
        """xhtml2pdf silently drops a footer that does not fit its frame."""
        settings_obj = CompanySettings.load()
        settings_obj.address = ('Office No. 207, 2nd Floor, Shayan Iconic Tower,\n'
                                'Plot No. 5-A, Delhi Mercantile Cooperative Society,\n'
                                'Near Shahrah-e-Faisal, Block 7/8,\nKarachi, Pakistan')
        settings_obj.website = 'https://samanabuilders.com'
        settings_obj.save()
        text = pdf_text(generate_receipt_pdf(self.receipt))
        self.assertRegex(text, r'Page\s*1\s*of')
        self.assertIn('Karachi, Pakistan', text)

    def test_invoice_charges_add_up_when_sold_above_list_price(self):
        self.booking.total_amount = Decimal('1700000')
        text = pdf_text(generate_invoice_pdf(self.booking))
        self.assertIn('Adjustment to agreed price', text)
        self.assertIn('200,000.00', text)

    def test_no_adjustment_row_when_the_prices_match(self):
        self.assertNotIn('Adjustment', pdf_text(generate_invoice_pdf(self.booking)))
