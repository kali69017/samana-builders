from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.template.loader import render_to_string
from django.test import TestCase

from bookings.models import Booking
from customers.models import Customer
from properties.models import Plot, Project

from .models import Payment, Receipt
from .utils import amount_in_words


class ReceiptPrintPathTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            'receiptprint', 'receiptprint@example.com', 'pw12345!')
        self.client.force_login(self.user)
        self.customer = Customer.objects.create(
            first_name='Ahmed', last_name='Khan',
            phone='+92-300-1234567', cnic='35202-1234567-1',
            created_by=self.user,
        )
        self.project = Project.objects.create(name='Test', location='Lahore')
        self.plot = Plot.objects.create(
            plot_number='A-101', project=self.project,
            size_marla=Decimal('5.00'), price=Decimal('5000000'),
        )
        self.booking = Booking.objects.create(
            customer=self.customer, plot=self.plot,
            total_amount=Decimal('5000000'), created_by=self.user,
        )
        self.payment = Payment.objects.create(
            booking=self.booking,
            amount=Decimal('100000'),
            payment_date=date.today(),
            payment_method='bank_transfer',
            reference_number='REF-1',
            method_data={},
            status='verified',
            created_by=self.user,
        )
        self.receipt = Receipt.objects.create(
            payment=self.payment, generated_by=self.user)

    def test_receipt_detail_has_no_browser_print_button(self):
        response = self.client.get(f'/receipts/{self.receipt.pk}/')

        self.assertNotContains(response, 'window.print()')
        self.assertNotContains(response, 'Print Receipt')

    def test_receipt_detail_has_download_pdf_link(self):
        response = self.client.get(f'/receipts/{self.receipt.pk}/')

        self.assertContains(response, 'Download PDF')
        self.assertContains(response, f'/receipts/{self.receipt.pk}/pdf/')

    def test_receipt_pdf_uses_only_the_fixed_footer(self):
        html = render_to_string('receipt_pdf.html', {
            'receipt': self.receipt,
            'payment': self.payment,
            'booking': self.booking,
            'amount_words': amount_in_words(self.payment.amount),
            'pdf_logo_uri': '',
        })

        # The footer element id must match the id `@page`'s frame names in
        # `-pdf-frame-content`, or xhtml2pdf silently renders no footer at all
        # — no error, no warning, just a document with nothing at the bottom.
        # Asserting they agree is stronger than naming either one: the chrome
        # moved to pdf_base.html and the id changed with it.
        import re
        frame = re.search(r'-pdf-frame-content:\s*([A-Za-z0-9_-]+)', html)
        self.assertIsNotNone(frame, 'The @page block declares no footer frame.')
        self.assertIn(f'id="{frame.group(1)}"', html,
                      f'@page points at a frame named {frame.group(1)!r} but no '
                      f'element carries that id, so no footer will render.')

        self.assertNotIn('class="notice"', html)
        # Exactly once: the address comes from the shared footer only. Two
        # copies would mean a template reintroduced its own letterhead.
        self.assertEqual(html.count('Shayan Iconic Tower'), 1)
