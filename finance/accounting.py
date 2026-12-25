"""Shared helpers for the double-entry accounting writers (Phase 2).

The auto-writers resolve well-known chart-of-accounts heads by system role and
post an idempotent ``Voucher`` keyed on ``(reference_type, reference_id)``. See
``specs/accounting-module.md`` §3.5–§3.9.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from .models import AccountHead, Voucher, VoucherLine

# Methods treated as bank (everything except literal cash).
BANK_METHODS = {'bank_transfer', 'cheque', 'online', 'jazzcash', 'easypaisa', 'raast'}


def get_system_account(role):
    """Resolve a system account by stable role, never by a hard-coded code."""
    try:
        head = AccountHead.objects.get(system_role=role)
    except AccountHead.DoesNotExist as exc:
        raise RuntimeError(
            f'System account role "{role}" is not configured. Run the finance seed migration.'
        ) from exc
    # `VoucherLine.clean` posts to leaves only, so a system account that has
    # acquired a child can no longer receive the postings it exists for. Say so
    # here, naming the account, rather than letting the failure surface deep in
    # `Voucher.post` as an uncaught ValidationError — which reached the user as
    # a bare 500 on "pay payroll run" in production.
    #
    # `AccountHead.clean` now refuses to create such a child, so this is a guard
    # for data that predates it.
    if not head.is_leaf:
        children = ', '.join(
            head.children.values_list('name', flat=True)[:5]) or 'a sub-account'
        raise ValidationError(
            f'The "{head.name}" account ({head.code}) is used for automatic '
            f'{role} postings, but it now has sub-accounts ({children}), and '
            f'postings are only allowed on leaf accounts. Move or remove the '
            f'sub-account, or point the {role} role at a leaf account.'
        )
    return head


def cash_bank_head(method, explicit=None):
    """Resolve the user-selected or default Cash/Bank asset head."""
    if explicit is not None:
        return explicit
    return get_system_account('cash_default' if method == 'cash' else 'bank_default')


def receivable_head():
    return get_system_account('receivable')


def refund_head():
    return get_system_account('refunds')


def customer_advance_head():
    return get_system_account('customer_advances')


def revenue_head():
    return get_system_account('revenue')


def payable_head():
    return get_system_account('payable')


def office_expense_head():
    return get_system_account('office_expenses')


def project_cost_head():
    return get_system_account('project_costs')


def salaries_head():
    return get_system_account('salaries')


def account_is_under(account, root_code):
    if account is None or account.parent_id is None:
        return False
    return account.root.code == root_code


def validate_cash_bank_account(account, method=None):
    from django.core.exceptions import ValidationError
    if account is None:
        raise ValidationError('Select a cash or bank account.')
    if account.parent_id is None:
        raise ValidationError('Postings are not allowed on a level 1 root.')
    expected = 'cash' if method == 'cash' else 'bank'
    if account.account_kind != expected:
        raise ValidationError(f'Select an account flagged as {expected}.')


def validate_expense_account(account):
    from django.core.exceptions import ValidationError
    if account is None:
        raise ValidationError('Select an expense account.')
    if account.parent_id is None:
        raise ValidationError('Postings are not allowed on a level 1 root.')
    if not account_is_under(account, '5'):
        raise ValidationError('The expense account must be under Expenses.')


def block_source_delete(instance, reference_type):
    """Refuse deletion of a source record once it has a posted voucher."""
    if not instance.pk:
        return
    if Voucher.objects.filter(reference_type=reference_type, reference_id=instance.pk).exists():
        from django.core.exceptions import ValidationError
        raise ValidationError(
            f'{reference_type} {instance.pk} has a posted voucher and cannot be deleted.'
        )


def voucher_type_for(method, direction):
    """``direction`` is 'receipt' (money in) or 'payment' (money out)."""
    is_cash = method == 'cash'
    if direction == 'receipt':
        return 'CR' if is_cash else 'BR'
    return 'CP' if is_cash else 'BP'


def post_payment(payment):
    """Post money received from a customer.

    Before delivery the money is a customer liability (credit Customer
    Advances & Bookings). A payment received on or after the delivery date is
    recognised as revenue immediately.
    """
    booking = payment.booking
    delivered = bool(
        booking.delivery_date and payment.payment_date >= booking.delivery_date
    )
    credit_head = revenue_head() if delivered else customer_advance_head()
    return post_source_voucher(
        reference_type='Payment', reference_id=payment.pk,
        voucher_type=voucher_type_for(payment.payment_method, 'receipt'),
        date=payment.payment_date,
        narration=f'Payment {payment.payment_id} - {payment.get_payment_method_display()}',
        lines=[
            (cash_bank_head(payment.payment_method, payment.received_into),
             payment.amount, Decimal('0.00')),
            (credit_head, Decimal('0.00'), payment.amount),
        ],
        user=payment.created_by,
    )


#: Receipt ↔ payment voucher-type inverses, used when reversing.
INVERSE_VOUCHER_TYPES = {'CR': 'CP', 'BR': 'BP', 'CP': 'CR', 'BP': 'BR'}


def customer_money_head_for(booking):
    """The head that currently holds this booking's customer money.

    Before the delivery journal is posted it is a liability in Customer
    Advances; once delivery is posted the money has been recognised as Revenue.

    **Both legs of an amendment must use this one function.** Deriving the
    repost leg from ``post_payment``'s ``payment_date >= delivery_date`` test
    instead would, when a payment's date is amended across the delivery
    boundary, credit Customer Advances while the reversal debited Revenue —
    stranding a credit in Advances with no matching delivery debit.
    """
    delivery_posted = Voucher.objects.filter(
        reference_type='BookingDelivery',
        reference_id=booking.pk if hasattr(booking, 'pk') else booking,
        status='posted',
    ).exists()
    return revenue_head() if delivery_posted else customer_advance_head()


def current_payment_posting(payment):
    """The voucher representing the payment's *live* position in the ledger.

    After an amendment that is the newest repost voucher, not the original
    ``('Payment', pk)`` receipt. Anything that reverses a payment must start
    from here or it will reverse a stale amount.
    """
    last = (payment.amendments
            .filter(applied_at__isnull=False, ledger_effect=True,
                    repost_voucher__isnull=False)
            .order_by('-sequence')
            .first())
    if last is not None:
        return last.repost_voucher
    return Voucher.objects.filter(
        reference_type='Payment', reference_id=payment.pk, status='posted',
    ).first()


def post_payment_reversal(payment):
    """Reverse a posted payment receipt using the correct head at reversal time.

    If the delivery journal is already posted, the customer money has moved from
    Customer Advances to Revenue, so the reversal debits Revenue. Otherwise it
    debits Customer Advances. The cash or bank line comes from the payment's
    *live* posting — the latest amendment repost if there is one, else the
    original receipt — so reversing an amended payment reverses the corrected
    amount rather than the superseded one. Idempotent on
    ``('PaymentReversal', payment id)``.
    """
    original = current_payment_posting(payment)
    if original is None:
        return None
    cash_bank_line = original.lines.filter(debit__gt=0).select_related(
        'account_head').first()
    if cash_bank_line is None:
        return None
    debit_head = customer_money_head_for(payment.booking)
    amount = cash_bank_line.debit
    return post_source_voucher(
        reference_type='PaymentReversal', reference_id=payment.pk,
        voucher_type=INVERSE_VOUCHER_TYPES.get(original.voucher_type, 'JV'),
        date=timezone.localdate(),
        narration=(
            f'Reversal of Payment {payment.payment_id} - '
            f'{payment.get_status_display()}'
        ),
        lines=[
            (debit_head, amount, Decimal('0.00')),
            (cash_bank_line.account_head, Decimal('0.00'), amount),
        ],
        user=payment.verified_by or payment.created_by,
    )


def post_payment_amendment_reversal(amendment):
    """Reverse the payment's live posting, keyed on the amendment's own pk.

    Dated today, not on the amended payment date: a period that has already
    been reported must not silently restate.
    """
    payment = amendment.payment
    live = current_payment_posting(payment)
    if live is None:
        return None
    cash_bank_line = live.lines.filter(debit__gt=0).select_related(
        'account_head').first()
    if cash_bank_line is None:
        return None
    amount = cash_bank_line.debit  # the LIVE amount, not necessarily the original
    # The booking as it stood before this amendment — a cross-booking
    # correction must credit the account the money actually sat in.
    booking = payment.booking
    before_booking_id = (amendment.before or {}).get('booking')
    if before_booking_id and before_booking_id != booking.pk:
        from bookings.models import Booking
        booking = Booking.objects.filter(pk=before_booking_id).first() or booking
    return post_source_voucher(
        reference_type='PaymentAmendmentReversal', reference_id=amendment.pk,
        voucher_type=INVERSE_VOUCHER_TYPES.get(live.voucher_type, 'JV'),
        date=timezone.localdate(),
        narration=(
            f'Amendment {amendment.sequence} of Payment {payment.payment_id}: '
            f'reversal of {live.voucher_number}'
        ),
        lines=[
            (customer_money_head_for(booking), amount, Decimal('0.00')),
            (cash_bank_line.account_head, Decimal('0.00'), amount),
        ],
        user=amendment.amended_by,
    )


def post_payment_amendment_repost(amendment):
    """Post the corrected receipt. Call *after* the payment row is amended."""
    payment = amendment.payment
    return post_source_voucher(
        reference_type='PaymentAmendmentRepost', reference_id=amendment.pk,
        voucher_type=voucher_type_for(payment.payment_method, 'receipt'),
        date=timezone.localdate(),
        narration=(
            f'Amendment {amendment.sequence} of Payment {payment.payment_id}: '
            f'corrected posting - {amendment.reason[:120]}'
        ),
        lines=[
            (cash_bank_head(payment.payment_method, payment.received_into),
             payment.amount, Decimal('0.00')),
            (customer_money_head_for(payment.booking),
             Decimal('0.00'), payment.amount),
        ],
        user=amendment.amended_by,
    )


def post_refund(refund):
    """Post money paid back to a customer.

    A refund paid before delivery reduces the customer liability. A refund paid
    on or after delivery reduces revenue.
    """
    # `processed_date` is an aware UTC datetime (`timezone.now()`), so calling
    # `.date()` on it yields the **UTC** calendar date, not the Karachi one. A
    # refund processed at 01:30 PKT on 1 January posts to 31 December — into a
    # year whose trial balance may already be signed off. `localtime()` converts
    # to settings.TIME_ZONE first; `localdate()` is the same fix for "today".
    post_date = refund.refund_date or (
        timezone.localtime(refund.processed_date).date()
        if refund.processed_date else timezone.localdate())
    delivery_date = refund.booking.delivery_date
    after_delivery = bool(delivery_date and post_date >= delivery_date)
    debit_head = revenue_head() if after_delivery else customer_advance_head()
    return post_source_voucher(
        reference_type='Refund', reference_id=refund.pk,
        voucher_type=voucher_type_for(refund.refund_method, 'payment'),
        date=post_date,
        narration=f'Refund of Rs. {refund.amount} for booking '
                  f'{refund.booking.booking_id} - {refund.get_reason_display()}',
        lines=[
            (debit_head, refund.amount, Decimal('0.00')),
            (cash_bank_head(refund.refund_method, refund.paid_from),
             Decimal('0.00'), refund.amount),
        ],
        user=refund.processed_by,
    )


def booking_net_advances(booking, as_of=None):
    """Posted customer money held for a booking, net of reversals and refunds.

    Uses only verified Payment records that actually have a posted receipt
    voucher, minus posted PaymentReversal vouchers and posted Refund vouchers.
    Vouchers dated after ``as_of`` are excluded, which is the delivery date for
    the delivery posting.
    """
    from payments.models import Payment, Refund

    payment_vouchers = Voucher.objects.filter(
        reference_type='Payment', status='posted',
    )
    reversal_vouchers = Voucher.objects.filter(
        reference_type='PaymentReversal', status='posted',
    )
    refund_vouchers = Voucher.objects.filter(
        reference_type='Refund', status='posted',
    )
    if as_of is not None:
        payment_vouchers = payment_vouchers.filter(date__lte=as_of)
        reversal_vouchers = reversal_vouchers.filter(date__lte=as_of)
        refund_vouchers = refund_vouchers.filter(date__lte=as_of)

    payment_ids = payment_vouchers.values_list('reference_id', flat=True)
    reversed_payment_ids = reversal_vouchers.values_list('reference_id', flat=True)
    refund_ids = refund_vouchers.values_list('reference_id', flat=True)

    paid = Payment.objects.filter(
        booking=booking, status='verified', pk__in=payment_ids,
    ).exclude(pk__in=reversed_payment_ids).aggregate(
        total=Sum('amount'))['total'] or Decimal('0.00')
    refunded = Refund.objects.filter(
        booking=booking, status='processed', pk__in=refund_ids,
    ).aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
    return paid - refunded


def post_booking_delivery(booking, user=None):
    """Move a delivered booking's net advances from liability to revenue.

    Idempotent through the standard ``(reference_type, reference_id)`` guard.
    """
    amount = booking_net_advances(booking, as_of=booking.delivery_date)
    if amount <= 0:
        return None
    return post_source_voucher(
        reference_type='BookingDelivery', reference_id=booking.pk,
        voucher_type='JV', date=booking.delivery_date,
        narration=f'Delivery of booking {booking.booking_id}: customer advances recognised as revenue',
        lines=[
            (customer_advance_head(), amount, Decimal('0.00')),
            (revenue_head(), Decimal('0.00'), amount),
        ],
        user=user,
    )


def post_expense(expense):
    expense_head = expense.expense_account or project_cost_head()
    credit_head = expense.paid_from or (
        cash_bank_head(expense.payment_method) if expense.status == 'paid' else payable_head()
    )
    return post_source_voucher(
        reference_type='Expense', reference_id=expense.pk,
        voucher_type=voucher_type_for(expense.payment_method, 'payment'),
        date=expense.expense_date,
        narration=f"{expense.project.name} - {expense.get_expense_type_display()}: "
                  f"{expense.description or expense.paid_to}",
        lines=[
            (expense_head, expense.amount, Decimal('0.00')),
            (credit_head, Decimal('0.00'), expense.amount),
        ],
        user=expense.created_by,
    )


def post_project_cost(cost):
    if cost.status != 'paid':
        return None
    return post_source_voucher(
        reference_type='ProjectCost', reference_id=cost.pk,
        voucher_type=voucher_type_for(cost.payment_method, 'payment'),
        date=cost.cost_date,
        narration=f'{cost.project.name} - {cost.get_cost_category_display()}',
        lines=[
            (cost.expense_account or project_cost_head(), cost.amount, Decimal('0.00')),
            (cash_bank_head(cost.payment_method, cost.paid_from),
             Decimal('0.00'), cost.amount),
        ],
        user=cost.created_by,
    )


def post_office_expense(expense):
    return post_source_voucher(
        reference_type='OfficeExpense', reference_id=expense.pk,
        voucher_type=voucher_type_for(expense.payment_method, 'payment'),
        date=expense.expense_date,
        narration=f'Office expense - {expense.office.name}'
                  f"{f' - {expense.category.name}' if expense.category else ''}",
        lines=[
            (expense.expense_account or office_expense_head(), expense.amount, Decimal('0.00')),
            (cash_bank_head(expense.payment_method, expense.paid_from),
             Decimal('0.00'), expense.amount),
        ],
        user=expense.created_by,
    )


def post_salary_payment(payment):
    employee = payment.slip.employee
    return post_source_voucher(
        reference_type='SalaryPayment', reference_id=payment.pk,
        voucher_type=voucher_type_for(payment.method, 'payment'),
        date=payment.payment_date,
        narration=f'Salary payment for {employee.full_name} '
                  f'({payment.slip.run.period_label})',
        lines=[
            (salaries_head(), payment.amount, Decimal('0.00')),
            (cash_bank_head(payment.method), Decimal('0.00'), payment.amount),
        ],
        user=payment.created_by,
    )


def post_source_voucher(*, reference_type, reference_id, voucher_type, date,
                        narration, lines, user=None):
    """Idempotently create + post a voucher for a source object.

    ``lines`` is an iterable of ``(account_head, debit, credit)`` triples. If a
    voucher already exists for ``(reference_type, reference_id)`` it is returned
    untouched — re-saving the source object never duplicates a voucher.
    """
    existing = Voucher.objects.filter(
        reference_type=reference_type, reference_id=reference_id,
    ).first()
    if existing:
        return existing
    with transaction.atomic():
        voucher = Voucher.objects.create(
            voucher_type=voucher_type, date=date, narration=narration,
            reference_type=reference_type, reference_id=reference_id,
            created_by=user,
        )
        for head, debit, credit in lines:
            VoucherLine.objects.create(
                voucher=voucher, account_head=head, debit=debit, credit=credit,
            )
        voucher.post(user)
    return voucher