from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Sum

from bookings.models import Booking
from finance.models import Voucher, VoucherLine
from finance.accounting import customer_advance_head
from payments.models import Payment, PaymentAmendment, Refund


class Command(BaseCommand):
    help = (
        'Check posted debits equal credits, no root postings, payment vouchers '
        'match payment status, verified payments have receipt vouchers, and '
        'Customer Advances matches payments minus refunds for undelivered bookings.'
    )

    def handle(self, *args, **options):
        agg = VoucherLine.objects.filter(voucher__status='posted').aggregate(
            debit=Sum('debit'), credit=Sum('credit'))
        debit = agg['debit'] or Decimal('0.00')
        credit = agg['credit'] or Decimal('0.00')
        root_lines = VoucherLine.objects.filter(
            voucher__status='posted', account_head__parent__isnull=True,
        ).count()
        unbalanced = 0
        for voucher in VoucherLine.objects.filter(voucher__status='posted').values_list(
                'voucher_id', flat=True).distinct():
            line_agg = VoucherLine.objects.filter(voucher_id=voucher).aggregate(
                debit=Sum('debit'), credit=Sum('credit'))
            if (line_agg['debit'] or 0) != (line_agg['credit'] or 0):
                unbalanced += 1

        payment_issues = []
        for voucher in Voucher.objects.filter(
                reference_type='Payment', status='posted').order_by('id'):
            payment = Payment.objects.filter(pk=voucher.reference_id).first()
            if payment is None:
                payment_issues.append(
                    f'{voucher.voucher_number}: missing Payment #{voucher.reference_id}')
                continue
            reversals = list(Voucher.objects.filter(
                reference_type='PaymentReversal',
                reference_id=payment.pk,
                status='posted',
            ).order_by('id'))
            if payment.status == 'verified':
                if reversals:
                    payment_issues.append(
                        f'{payment.payment_id}: verified payment has a reversal')
            else:
                if len(reversals) != 1:
                    payment_issues.append(
                        f'{payment.payment_id}: status {payment.status} has '
                        f'{len(reversals)} reversal vouchers')
                elif reversals[0].total_debit != payment.amount:
                    payment_issues.append(
                        f'{payment.payment_id}: reversal amount '
                        f'{reversals[0].total_debit} does not match {payment.amount}')

        receipt_issues = []
        for payment in Payment.objects.filter(status='verified').order_by('id'):
            count = Voucher.objects.filter(
                reference_type='Payment', reference_id=payment.pk,
                status='posted').count()
            if count != 1:
                receipt_issues.append(
                    f'{payment.payment_id}: {count} receipt vouchers')

        advances = customer_advance_head()
        advances_lines = VoucherLine.objects.filter(
            voucher__status='posted', account_head=advances,
        ).aggregate(debit=Sum('debit'), credit=Sum('credit'))
        advances_balance = (
            (advances_lines['credit'] or Decimal('0.00'))
            - (advances_lines['debit'] or Decimal('0.00'))
        )
        expected_payments = Payment.objects.filter(
            status='verified', booking__delivery_date__isnull=True,
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
        expected_refunds = Refund.objects.filter(
            status='processed', booking__delivery_date__isnull=True,
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
        expected_advances = expected_payments - expected_refunds
        advances_mismatch = advances_balance != expected_advances

        bookings = {booking.pk: booking for booking in Booking.objects.all()}
        payments = {payment.pk: payment for payment in Payment.objects.all()}
        refunds = {refund.pk: refund for refund in Refund.objects.all()}
        # A super-admin amendment writes two vouchers keyed on the amendment's
        # own pk. They must be attributed to the payment's booking or a
        # delivered booking's Revenue would look short by the corrected delta.
        amendment_booking = dict(
            PaymentAmendment.objects.values_list('pk', 'payment__booking_id'))
        advances_by_booking = {}
        revenue_by_booking = {}
        linked_types = ('Payment', 'PaymentReversal', 'Refund', 'BookingDelivery',
                        'PaymentAmendmentReversal', 'PaymentAmendmentRepost')
        for line in VoucherLine.objects.filter(
                voucher__status='posted',
                voucher__reference_type__in=linked_types,
        ).select_related('voucher', 'account_head'):
            reference_type = line.voucher.reference_type
            reference_id = line.voucher.reference_id
            booking = None
            if reference_type in ('Payment', 'PaymentReversal'):
                payment = payments.get(reference_id)
                if payment is not None:
                    booking = bookings.get(payment.booking_id)
            elif reference_type in ('PaymentAmendmentReversal',
                                    'PaymentAmendmentRepost'):
                booking = bookings.get(amendment_booking.get(reference_id))
            elif reference_type == 'Refund':
                refund = refunds.get(reference_id)
                if refund is not None:
                    booking = bookings.get(refund.booking_id)
            else:
                booking = bookings.get(reference_id)
            if booking is None:
                continue
            net = line.credit - line.debit
            if line.account_head_id == advances.pk:
                advances_by_booking[booking.pk] = (
                    advances_by_booking.get(booking.pk, Decimal('0.00')) + net)
            elif line.account_head.code.startswith('4'):
                revenue_by_booking[booking.pk] = (
                    revenue_by_booking.get(booking.pk, Decimal('0.00')) + net)

        booking_issues = []
        for booking in bookings.values():
            advances_amount = advances_by_booking.get(booking.pk, Decimal('0.00'))
            revenue_amount = revenue_by_booking.get(booking.pk, Decimal('0.00'))
            if advances_amount < 0:
                booking_issues.append(
                    f'{booking.booking_id}: Customer Advances debit balance '
                    f'{abs(advances_amount)}')
            expected_revenue = Decimal('0.00')
            if booking.delivery_date is not None:
                collected = Payment.objects.filter(
                    booking=booking, status='verified',
                ).aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
                refunded = Refund.objects.filter(
                    booking=booking, status='processed',
                ).aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
                expected_revenue = collected - refunded
            if revenue_amount != expected_revenue:
                booking_issues.append(
                    f'{booking.booking_id}: Revenue {revenue_amount} does not '
                    f'match delivered net collected {expected_revenue}')

        self.stdout.write(f'Posted debit total: {debit}')
        self.stdout.write(f'Posted credit total: {credit}')
        self.stdout.write(f'Difference: {debit - credit}')
        self.stdout.write(f'Unbalanced posted vouchers: {unbalanced}')
        self.stdout.write(f'Posted lines on level 1 roots: {root_lines}')
        self.stdout.write(f'Payment posting issues: {len(payment_issues)}')
        for issue in payment_issues:
            self.stdout.write(f'  {issue}')
        self.stdout.write(f'Verified payment receipt issues: {len(receipt_issues)}')
        for issue in receipt_issues:
            self.stdout.write(f'  {issue}')
        self.stdout.write(f'Customer Advances balance: {advances_balance}')
        self.stdout.write(
            f'Customer Advances expected for undelivered bookings: {expected_advances}')
        if advances_mismatch:
            self.stdout.write(
                f'Customer Advances mismatch: {advances_balance - expected_advances}')
        self.stdout.write(f'Booking advances/revenue issues: {len(booking_issues)}')
        for issue in booking_issues:
            self.stdout.write(f'  {issue}')
        if (
            debit != credit or unbalanced or root_lines
            or payment_issues or receipt_issues or advances_mismatch
            or booking_issues
        ):
            raise CommandError('Finance integrity check failed.')
        self.stdout.write(self.style.SUCCESS('Finance integrity check passed.'))
