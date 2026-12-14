"""Financial-year helpers (Bangladesh: 1 July – 30 June by default)."""
import datetime as dt
from dataclasses import dataclass

from django.utils import timezone


@dataclass
class FY:
    start: dt.date
    end: dt.date

    @property
    def label(self):
        return f"{self.start.year}-{str(self.end.year)[-2:]}"

    @property
    def code(self):
        return f"{str(self.start.year)[-2:]}{str(self.end.year)[-2:]}"


def _start_month():
    from .models import Organization
    try:
        return Organization.get().fy_start_month or 7
    except Exception:
        return 7


def fy_for_date(d, start_month=None):
    m = start_month or _start_month()
    year = d.year if d.month >= m else d.year - 1
    start = dt.date(year, m, 1)
    end = dt.date(year + 1, m, 1) - dt.timedelta(days=1)
    if m == 1:
        end = dt.date(year, 12, 31)
    return FY(start, end)


def today():
    return timezone.localdate()


def current_fy():
    return fy_for_date(today())


def fy_list(n=6):
    cur = current_fy()
    out = []
    for i in range(n):
        s = dt.date(cur.start.year - i, cur.start.month, 1)
        out.append(fy_for_date(s))
    return out


def parse_date(s, default=None):
    if not s:
        return default
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        return default


def date_range(request):
    """Read ?from=&to= (or ?fy=YYYY) from the query string; default = current FY to today."""
    fy = current_fy()
    if request.GET.get("fy"):
        try:
            y = int(request.GET["fy"])
            f = fy_for_date(dt.date(y, _start_month(), 1))
            return f.start, f.end
        except ValueError:
            pass
    d_from = parse_date(request.GET.get("from"), fy.start)
    d_to = parse_date(request.GET.get("to"), min(today(), fy.end) if today() >= fy.start else fy.end)
    return d_from, d_to


def month_starts(start, end):
    out = []
    d = dt.date(start.year, start.month, 1)
    while d <= end:
        out.append(d)
        d = dt.date(d.year + (d.month // 12), d.month % 12 + 1, 1)
    return out
