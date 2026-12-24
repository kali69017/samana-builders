"""Ledger report computation for the accounting module (spec §3).

The report is nature-aware: a debit-normal account's running balance grows with
debits (debit − credit); a credit-normal account's grows with credits
(credit − debit). Selecting a parent account rolls up every descendant leaf.
Only **posted** vouchers are included.
"""
from decimal import Decimal

from django.db.models import Q, Sum

from .models import AccountHead, VoucherLine

ZERO = Decimal('0.00')


def _leaf_ids(head):
    """Primary keys of every leaf account at or under ``head``."""
    leaves = []
    stack = [head]
    while stack:
        node = stack.pop()
        children = list(node.children.all())
        if children:
            stack.extend(children)
        else:
            leaves.append(node.pk)
    return leaves


def _contra_accounts_by_voucher(voucher_ids):
    """Map each voucher id to the distinct account heads posted on it.

    A ledger row shows the other accounts on the same voucher as its contra
    accounts. The row's own account is removed when the row is built.
    """
    contra = {}
    if not voucher_ids:
        return contra
    lines = (
        VoucherLine.objects.filter(voucher_id__in=voucher_ids)
        .select_related('account_head')
        .order_by('voucher_id', 'id')
    )
    for line in lines:
        heads = contra.setdefault(line.voucher_id, [])
        if all(head.pk != line.account_head_id for head in heads):
            heads.append(line.account_head)
    for heads in contra.values():
        heads.sort(key=lambda head: head.code)
    return contra


def build_ledger_report(head=None, date_from=None, date_to=None):
    """Return a ledger report dict for ``head`` (leaf) or its roll-up (parent).

    Keys: ``head``, ``nature``, ``rows`` (date, voucher_number, voucher_type,
    account, contra_accounts, narration, debit, credit, balance),
    ``opening_balance``, ``total_debit``, ``total_credit``, ``closing_balance``.
    """
    if head is not None:
        head_ids = _leaf_ids(head)
        nature = head.nature
    else:
        head_ids = list(
            AccountHead.objects.filter(is_leaf=True).values_list('pk', flat=True)
        )
        nature = 'debit'

    base = VoucherLine.objects.filter(
        voucher__status='posted', account_head_id__in=head_ids,
    )

    opening = ZERO
    if date_from:
        agg = base.filter(voucher__date__lt=date_from).aggregate(
            d=Sum('debit'), c=Sum('credit'))
        debits = agg['d'] or ZERO
        credits = agg['c'] or ZERO
        opening = (debits - credits) if nature == 'debit' else (credits - debits)

    lines = base.select_related('voucher', 'account_head')
    if date_from:
        lines = lines.filter(voucher__date__gte=date_from)
    if date_to:
        lines = lines.filter(voucher__date__lte=date_to)
    lines = list(lines.order_by('voucher__date', 'voucher__id', 'id'))
    contra_by_voucher = _contra_accounts_by_voucher(
        {line.voucher_id for line in lines}
    )

    rows = []
    running = opening
    total_debit = ZERO
    total_credit = ZERO
    for line in lines:
        total_debit += line.debit
        total_credit += line.credit
        delta = (line.debit - line.credit) if nature == 'debit' else (line.credit - line.debit)
        running += delta
        rows.append({
            'date': line.voucher.date,
            'voucher_number': line.voucher.voucher_number,
            'voucher_type': line.voucher.get_voucher_type_display(),
            'account': line.account_head,
            'contra_accounts': [
                head for head in contra_by_voucher.get(line.voucher_id, [])
                if head.pk != line.account_head_id
            ],
            'narration': line.narration or line.voucher.narration,
            'debit': line.debit,
            'credit': line.credit,
            'balance': running,
        })

    return {
        'head': head,
        'nature': nature,
        'rows': rows,
        'opening_balance': opening,
        'total_debit': total_debit,
        'total_credit': total_credit,
        'closing_balance': running,
    }


def build_trial_balance(as_of, active_only=False, include_zero=False):
    """Closing debit/credit balance per postable account as at ``as_of``.

    One row per leaf account, because only leaves can carry postings
    (``VoucherLine.clean``). Parent accounts are never listed, so no amount is
    ever counted twice and the two column totals tie exactly.

    **The net is split into columns by its own sign, not by the account's
    nature.** For each account ``net = Σ debit − Σ credit``; a positive net
    goes in the debit column and a negative one goes, absolute, in the credit
    column. That is what makes the report balance: summed over every posted
    line, ``Σ debit == Σ credit`` is an invariant (``Voucher.post`` refuses an
    unbalanced voucher and ``VoucherLine`` has a one-sided check constraint),
    so the per-account nets necessarily cancel to zero. The nature-signed net
    used by ``build_ledger_report`` is the right thing for a single account's
    running balance but does *not* tie across mixed-nature accounts.

    ``nature`` is still reported per row for display, and the sign of the net
    is compared against it to flag an account sitting on the "wrong" side
    (a contra position, e.g. Customer Advances in debit) — informational only.

    Args:
        as_of: inclusive cut-off date. Vouchers dated later are excluded.
        active_only: restrict to ``is_active`` accounts. Off by default —
            deactivation is this codebase's documented alternative to deleting
            an account, so an inactive account can legitimately hold a
            historical balance and hiding it would untie the totals.
        include_zero: keep accounts whose net is exactly zero.

    Keys: ``rows`` (account, code, name, nature, debit, credit, is_contra),
    ``total_debit``, ``total_credit``, ``difference``, ``is_balanced``,
    ``as_of``, ``active_only``, ``include_zero``, ``account_count``.
    """
    # Leaves, PLUS any account that carries its own postings even though it is
    # no longer a leaf.
    #
    # `VoucherLine.clean` forbids posting to a parent, but an account can
    # *become* a parent after it was posted to — somebody adds a child under it
    # later — and those historical lines then disappear from this report while
    # remaining in the ledger. The totals stop tying and the report declares
    # itself out of balance, which also blocks the PDF and Excel exports.
    #
    # Production hit exactly this: `5.1.3 Salaries Expenses` gained one child
    # and took 1,300,000 of posted debits out of the report with it, while
    # `finance_integrity_check` still (correctly) reported the ledger balanced.
    #
    # Summing is strictly per account and never rolled up into parents, so
    # including a parent that has its own lines cannot double count.
    # Left unevaluated on purpose: as a subquery this folds into the heads
    # query, so the report still runs in a constant two queries rather than
    # three (pinned by `test_aggregation_runs_in_a_constant_number_of_queries`).
    posted_head_ids = (
        VoucherLine.objects
        .filter(voucher__status='posted', voucher__date__lte=as_of)
        .values('account_head_id')
    )
    heads = AccountHead.objects.filter(
        Q(is_leaf=True) | Q(pk__in=posted_head_ids))
    if active_only:
        heads = heads.filter(is_active=True)
    heads_by_id = {head.pk: head for head in heads}

    aggregates = (
        VoucherLine.objects
        .filter(voucher__status='posted',
                voucher__date__lte=as_of,
                account_head_id__in=heads_by_id.keys())
        .values('account_head_id')
        .annotate(debit=Sum('debit'), credit=Sum('credit'))
    )
    totals_by_head = {
        row['account_head_id']: ((row['debit'] or ZERO), (row['credit'] or ZERO))
        for row in aggregates
    }

    rows = []
    total_debit = ZERO
    total_credit = ZERO
    # AccountHead.Meta.ordering is ['code'], so iterating the queryset gives
    # chart-of-accounts order for free.
    for head in heads:
        debits, credits = totals_by_head.get(head.pk, (ZERO, ZERO))
        net = debits - credits
        if net == ZERO and not include_zero:
            continue
        debit_col = net if net > ZERO else ZERO
        credit_col = -net if net < ZERO else ZERO
        total_debit += debit_col
        total_credit += credit_col
        rows.append({
            'account': head,
            'code': head.code,
            'name': head.name,
            'nature': head.nature,
            'debit': debit_col,
            'credit': credit_col,
            # True when the balance sits opposite to the account's normal side.
            'is_contra': bool(net) and (
                (net < ZERO) if head.nature == 'debit' else (net > ZERO)
            ),
        })

    difference = total_debit - total_credit
    return {
        'rows': rows,
        'total_debit': total_debit,
        'total_credit': total_credit,
        'difference': difference,
        'is_balanced': difference == ZERO,
        'as_of': as_of,
        'active_only': active_only,
        'include_zero': include_zero,
        'account_count': len(rows),
    }