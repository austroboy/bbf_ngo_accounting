from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()


def _lakh(n):
    """1234567 -> '12,34,567' (Bangladeshi grouping)."""
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts) + "," + tail


def _to_dec(v):
    try:
        return Decimal(str(v if v not in (None, "") else 0))
    except (InvalidOperation, ValueError):
        return None


@register.filter
def bdt(value, decimals=2):
    """Bangladeshi number format; negatives shown in brackets (accounting style)."""
    d = _to_dec(value)
    if d is None:
        return value
    decimals = int(decimals)
    neg = d < 0
    d = abs(d).quantize(Decimal(1) / (Decimal(10) ** decimals)) if decimals else abs(d).quantize(Decimal(1))
    whole, _, frac = f"{d:f}".partition(".")
    out = _lakh(whole) + (f".{frac}" if decimals else "")
    return f"({out})" if neg else out


@register.filter
def bdt0(value):
    return bdt(value, 0)


@register.filter
def blank_zero(value):
    d = _to_dec(value)
    if d is None or d == 0:
        return ""
    return bdt(d)


@register.filter
def short_bdt(value):
    """Compact: 12.5L, 1.2Cr, 45K."""
    d = _to_dec(value) or Decimal(0)
    a = abs(d)
    sign = "-" if d < 0 else ""
    if a >= 10_000_000:
        return f"{sign}{a / 10_000_000:.2f} Cr"
    if a >= 100_000:
        return f"{sign}{a / 100_000:.2f} L"
    if a >= 1000:
        return f"{sign}{a / 1000:.1f} K"
    return f"{sign}{a:.0f}"


@register.filter
def get_item(d, key):
    try:
        return d.get(key)
    except AttributeError:
        return None


@register.filter
def absval(v):
    d = _to_dec(v)
    return abs(d) if d is not None else v


@register.filter
def pct(part, whole):
    p, w = _to_dec(part) or 0, _to_dec(whole) or 0
    if not w:
        return 0
    return round(float(p) / float(w) * 100, 1)


@register.filter
def add_class(field, css):
    return field.as_widget(attrs={"class": css})


@register.simple_tag(takes_context=True)
def qs(context, **kwargs):
    """Rebuild the current query string with some keys replaced."""
    q = context["request"].GET.copy()
    for k, v in kwargs.items():
        if v is None:
            q.pop(k, None)
        else:
            q[k] = v
    return q.urlencode()


@register.filter
def amount_words(value):
    """Taka amount in words using the lakh/crore system."""
    d = _to_dec(value)
    if d is None:
        return ""
    d = abs(d)
    taka = int(d)
    paisa = int((d - taka) * 100 + Decimal("0.5"))
    ones = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven",
            "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
    tens = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]

    def two(n):
        return ones[n] if n < 20 else (tens[n // 10] + (" " + ones[n % 10] if n % 10 else ""))

    def three(n):
        h, r = divmod(n, 100)
        return ((ones[h] + " Hundred" + (" " if r else "")) if h else "") + (two(r) if r else "")

    def words(n):
        if n == 0:
            return "Zero"
        parts = []
        crore, n = divmod(n, 10_000_000)
        lakh, n = divmod(n, 100_000)
        thousand, n = divmod(n, 1000)
        if crore:
            parts.append(words(crore) + " Crore")
        if lakh:
            parts.append(two(lakh) + " Lakh")
        if thousand:
            parts.append(two(thousand) + " Thousand")
        if n:
            parts.append(three(n))
        return " ".join(parts)

    out = "Taka " + words(taka)
    if paisa:
        out += " and " + two(paisa) + " Paisa"
    return out + " Only"
