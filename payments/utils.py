"""Rupee amount → words, in Pakistani (South Asian) numbering.

The scale ladder is Kharab (10^11) → Arab (10^9) → Crore (10^7) → Lakh (10^5)
→ Thousand (10^3) → Hundred (10^2).  ``Arab`` and ``Kharab`` were missing
before, so once the crore component reached 100 the helper fell through to
``str(n)`` and a receipt for Rs 100,000,000,000 printed "Rupees 10000 Crore
Only" — raw digits on a printed financial document (PAY-EC-13).

The grouping below is byte-for-byte identical to the previous implementation
for every amount under one Arab, including the single "and" before the final
tens component.
"""

#: (divisor, name), largest first.  A component is itself rendered through
#: ``_num_to_words``, which recurses back through this ladder, so no input can
#: ever leak digits however large it is.
_SCALES = (
    (10 ** 11, 'Kharab'),
    (10 ** 9, 'Arab'),
    (10 ** 7, 'Crore'),
    (10 ** 5, 'Lakh'),
    (10 ** 3, 'Thousand'),
    (10 ** 2, 'Hundred'),
)


def amount_in_words(amount):
    if amount is None:
        return "Zero"
    amount = int(round(amount))
    if amount == 0:
        return "Zero"
    sign = ''
    if amount < 0:
        # Previously this produced garbage (``ones[-1]`` → "Nine") or an
        # IndexError; say what it is instead.
        sign = 'Minus '
        amount = -amount
    return "Rupees " + sign + " ".join(_group_words(amount)) + " Only"


def _group_words(n):
    """Pakistani-grouped word parts for a positive int."""
    parts = []
    for divisor, name in _SCALES:
        if n >= divisor:
            count, n = divmod(n, divisor)
            parts.append(f"{_num_to_words(count)} {name}")
    if n > 0:
        parts.append(f"and {_num_to_words(n)}" if parts else _num_to_words(n))
    return parts


def _num_to_words(n):
    if n == 0:
        return ""
    ones = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
            "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
            "Seventeen", "Eighteen", "Nineteen"]
    tens = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]
    if n < 20:
        return ones[n]
    if n < 100:
        t = tens[n // 10]
        o = ones[n % 10]
        return f"{t} {o}" if o else t
    # A component of 100 or more (only reachable above the top of the ladder)
    # groups again rather than falling through to str(n).
    return " ".join(_group_words(n))
