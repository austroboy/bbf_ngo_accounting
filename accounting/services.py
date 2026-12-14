"""Double-entry engine and report calculations.

Every income / expense / transfer / payroll entry becomes a Voucher with balanced
JournalLines (total debit == total credit). Reports only read APPROVED vouchers.
"""
from collections import OrderedDict, defaultdict
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from core.fiscal import fy_for_date
from core.models import Organization
from core.permissions import user_can

from .models import ZERO, Account, JournalLine, Project, Voucher

D2 = Decimal("0.01")


def q2(v):
    return Decimal(v or 0).quantize(D2, rounding=ROUND_HALF_UP)


# --------------------------------------------------------------------------- vouchers

def next_number(vtype, date):
    prefix = f"{vtype}-{fy_for_date(date).code}-"
    last = (Voucher.objects.filter(number__startswith=prefix).order_by("-number")
            .values_list("number", flat=True).first())
    seq = int(last.rsplit("-", 1)[-1]) + 1 if last else 1
    return f"{prefix}{seq:05d}"


def check_lock(date):
    org = Organization.get()
    if org.lock_date and date <= org.lock_date:
        raise ValidationError(f"Books are locked up to {org.lock_date:%d %b %Y}. Choose a later date or ask the administrator.")


def validate_lines(lines):
    if len(lines) < 2:
        raise ValidationError("A voucher needs at least two lines (one debit and one credit).")
    dr = sum(q2(l.get("debit")) for l in lines)
    cr = sum(q2(l.get("credit")) for l in lines)
    for l in lines:
        d, c = q2(l.get("debit")), q2(l.get("credit"))
        if d < 0 or c < 0:
            raise ValidationError("Amounts cannot be negative.")
        if d and c:
            raise ValidationError("A line cannot have both debit and credit.")
        if l["account"].is_group:
            raise ValidationError(f"'{l['account']}' is a group heading — choose a ledger account under it.")
    if dr != cr:
        raise ValidationError(f"Debit ({dr}) and credit ({cr}) are not equal — difference {dr - cr}.")
    if dr == 0:
        raise ValidationError("Voucher total cannot be zero.")


@transaction.atomic
def create_voucher(*, vtype, date, lines, user, narration="", party="", payment_mode="NA", reference="",
                   donor=None, project=None, fund_type=None, source="MANUAL", attachment=None, auto_approve=None,
                   instance=None):
    """Create (or rewrite a pending) voucher. lines = [{'account','debit','credit','description','project','fund_type'}]"""
    check_lock(date)
    lines = [l for l in lines if q2(l.get("debit")) or q2(l.get("credit"))]
    validate_lines(lines)
    if fund_type is None:
        fund_type = Voucher.RESTRICTED if project else Voucher.UNRESTRICTED
    org = Organization.get()
    approve = auto_approve if auto_approve is not None else (not org.require_approval or user_can(user, "approve"))
    now = timezone.now()
    if instance is None:
        v = Voucher(number=next_number(vtype, date), type=vtype, created_by=user, source=source)
    else:
        v = instance
        if v.status != Voucher.PENDING:
            raise ValidationError("Only pending vouchers can be edited. Approved vouchers must be voided and re-entered.")
        if fy_for_date(v.date).code != fy_for_date(date).code:
            v.number = next_number(vtype, date)
        v.updated_by = user
        v.lines.all().delete()
    v.date, v.narration, v.party, v.payment_mode, v.reference = date, narration, party, payment_mode or "NA", reference
    v.donor, v.project, v.fund_type = donor, project, fund_type
    if attachment:
        v.attachment = attachment
    v.status = Voucher.APPROVED if approve else Voucher.PENDING
    if approve:
        v.approved_by, v.approved_at = user, now
    v.save()
    JournalLine.objects.bulk_create([
        JournalLine(voucher=v, account=l["account"], debit=q2(l.get("debit")), credit=q2(l.get("credit")),
                    description=l.get("description", "")[:255], project=l.get("project", project),
                    fund_type=l.get("fund_type") or (Voucher.RESTRICTED if l.get("project", project) else fund_type))
        for l in lines
    ])
    return v


def approve_voucher(v, user):
    from core.audit import write_log
    check_lock(v.date)
    v.status, v.approved_by, v.approved_at = Voucher.APPROVED, user, timezone.now()
    v._skip_audit = True
    v.save()
    write_log("approve", v)


def void_voucher(v, user, reason):
    from core.audit import write_log
    check_lock(v.date)
    if not reason:
        raise ValidationError("Please give a reason for voiding.")
    v.status, v.voided_by, v.voided_at, v.void_reason = Voucher.VOID, user, timezone.now(), reason
    v._skip_audit = True
    v.save()
    write_log("void", v, {"reason": [None, reason]})


# --------------------------------------------------------------------------- queries

def approved_lines():
    return JournalLine.objects.filter(voucher__status=Voucher.APPROVED)


def sums(qs, *keys):
    """Return {key-tuple: (debit, credit)} for an aggregated JournalLine queryset."""
    out = {}
    for r in qs.values(*keys).annotate(d=Sum("debit"), c=Sum("credit")):
        k = r[keys[0]] if len(keys) == 1 else tuple(r[x] for x in keys)
        out[k] = (r["d"] or ZERO, r["c"] or ZERO)
    return out


def natural(account_type, d, c):
    return d - c if account_type in (Account.ASSET, Account.EXPENSE) else c - d


def money_accounts():
    return Account.objects.filter(Q(is_cash=True) | Q(is_bank=True), is_group=False)


def cash_bank_balance(upto=None):
    qs = approved_lines().filter(Q(account__is_cash=True) | Q(account__is_bank=True))
    if upto:
        qs = qs.filter(voucher__date__lte=upto)
    s = qs.aggregate(d=Sum("debit"), c=Sum("credit"))
    return (s["d"] or ZERO) - (s["c"] or ZERO)


def filter_lines(qs, project=None, fund=None, donor=None):
    if project:
        qs = qs.filter(project=project)
    if fund:
        qs = qs.filter(fund_type=fund)
    if donor:
        qs = qs.filter(Q(voucher__donor=donor) | Q(project__donor=donor))
    return qs


# --------------------------------------------------------------------------- reports

def trial_balance(d_from, d_to, project=None, fund=None):
    """Opening, period movement and closing for every ledger. Income/expense opening
    is rolled into the accumulated fund at the start of the financial year."""
    fy_start = fy_for_date(d_from).start
    base = filter_lines(approved_lines(), project, fund)
    before = sums(base.filter(voucher__date__lt=d_from), "account")
    period = sums(base.filter(voucher__date__gte=d_from, voucher__date__lte=d_to), "account")
    # Income/expense before FY start are closed to accumulated fund
    prior_ie = sums(base.filter(voucher__date__lt=fy_start, account__type__in=[Account.INCOME, Account.EXPENSE]), "account")
    rows, tot = [], defaultdict(lambda: ZERO)
    retained = ZERO
    for acc_id, (d, c) in prior_ie.items():
        retained += c - d
    for acc in Account.objects.filter(is_group=False).select_related("parent"):
        od, oc = before.get(acc.id, (ZERO, ZERO))
        if acc.type in (Account.INCOME, Account.EXPENSE):
            pd, pc = prior_ie.get(acc.id, (ZERO, ZERO))
            od, oc = od - pd, oc - pc
        md, mc = period.get(acc.id, (ZERO, ZERO))
        opening = od - oc
        closing = opening + md - mc
        if not (opening or md or mc):
            continue
        row = {"account": acc, "op_dr": max(opening, ZERO), "op_cr": max(-opening, ZERO), "dr": md, "cr": mc,
               "cl_dr": max(closing, ZERO), "cl_cr": max(-closing, ZERO)}
        rows.append(row)
        for k in ("op_dr", "op_cr", "dr", "cr", "cl_dr", "cl_cr"):
            tot[k] += row[k]
    if retained:
        acc = Account(code="—", name="Surplus of previous years (closed to accumulated fund)", type=Account.FUND)
        row = {"account": acc, "op_dr": max(-retained, ZERO), "op_cr": max(retained, ZERO), "dr": ZERO, "cr": ZERO,
               "cl_dr": max(-retained, ZERO), "cl_cr": max(retained, ZERO), "virtual": True}
        rows.append(row)
        for k in ("op_dr", "op_cr", "cl_dr", "cl_cr"):
            tot[k] += row[k]
    order = {Account.ASSET: 1, Account.LIABILITY: 2, Account.FUND: 3, Account.INCOME: 4, Account.EXPENSE: 5}
    rows.sort(key=lambda r: (order[r["account"].type], r["account"].code))
    return rows, dict(tot)


def grouped(accounts_amounts):
    """[(account, amount)] -> OrderedDict(group_account_or_None -> {'rows': [...], 'total': x})"""
    groups = OrderedDict()
    for acc, amt in sorted(accounts_amounts, key=lambda x: x[0].code):
        g = acc.parent
        groups.setdefault(g, {"rows": [], "total": ZERO})
        groups[g]["rows"].append((acc, amt))
        groups[g]["total"] += amt
    return groups


def income_expenditure(d_from, d_to, project=None, donor=None):
    """Statement of income & expenditure with unrestricted / restricted / total columns."""
    base = filter_lines(approved_lines().filter(voucher__date__gte=d_from, voucher__date__lte=d_to), project, None, donor)
    data = sums(base.filter(account__type__in=[Account.INCOME, Account.EXPENSE]), "account", "fund_type")
    accs = {a.id: a for a in Account.objects.filter(type__in=[Account.INCOME, Account.EXPENSE]).select_related("parent")}
    table = {}
    for (acc_id, fund), (d, c) in data.items():
        acc = accs[acc_id]
        amt = natural(acc.type, d, c)
        row = table.setdefault(acc_id, {"account": acc, "U": ZERO, "R": ZERO, "T": ZERO})
        row["U" if fund == Voucher.UNRESTRICTED else "R"] += amt
        row["T"] += amt

    def build(t):
        groups = OrderedDict()
        tot = {"U": ZERO, "R": ZERO, "T": ZERO}
        for row in sorted([r for r in table.values() if r["account"].type == t], key=lambda r: r["account"].code):
            g = groups.setdefault(row["account"].parent, {"rows": [], "U": ZERO, "R": ZERO, "T": ZERO})
            g["rows"].append(row)
            for k in "URT":
                g[k] += row[k]
                tot[k] += row[k]
        return groups, tot

    inc, inc_t = build(Account.INCOME)
    exp, exp_t = build(Account.EXPENSE)
    surplus = {k: inc_t[k] - exp_t[k] for k in "URT"}
    return {"income": inc, "income_total": inc_t, "expense": exp, "expense_total": exp_t, "surplus": surplus}


def fund_balances(as_of):
    """Restricted fund balance per project + unrestricted fund (cumulative)."""
    base = approved_lines().filter(voucher__date__lte=as_of, account__type__in=[Account.INCOME, Account.EXPENSE])
    data = sums(base, "project", "fund_type", "account__type")
    proj_bal, unrestricted, other_restricted = defaultdict(lambda: ZERO), ZERO, ZERO
    for (proj, fund, atype), (d, c) in data.items():
        amt = c - d  # income positive, expense negative
        if fund == Voucher.RESTRICTED and proj:
            proj_bal[proj] += amt
        elif fund == Voucher.RESTRICTED:
            other_restricted += amt
        else:
            unrestricted += amt
    projects = {p.id: p for p in Project.objects.filter(id__in=proj_bal.keys())}
    restricted = [(projects[pid], amt) for pid, amt in sorted(proj_bal.items(), key=lambda x: projects[x[0]].code)]
    if other_restricted:
        restricted.append((None, other_restricted))
    return unrestricted, restricted


def balance_sheet(as_of):
    base = approved_lines().filter(voucher__date__lte=as_of)
    data = sums(base.filter(account__type__in=[Account.ASSET, Account.LIABILITY, Account.FUND]), "account")
    accs = Account.objects.filter(id__in=data.keys()).select_related("parent")
    assets, liabilities, funds = [], [], []
    for a in accs:
        d, c = data[a.id]
        amt = natural(a.type, d, c)
        if not amt:
            continue
        {Account.ASSET: assets, Account.LIABILITY: liabilities, Account.FUND: funds}[a.type].append((a, amt))
    unrestricted_surplus, restricted = fund_balances(as_of)
    fy = fy_for_date(as_of)
    cur = income_expenditure(fy.start, as_of)["surplus"]["T"]
    ta = sum((x[1] for x in assets), ZERO)
    tl = sum((x[1] for x in liabilities), ZERO)
    tf_cap = sum((x[1] for x in funds), ZERO)
    tr = sum((x[1] for x in restricted), ZERO)
    tf = tf_cap + unrestricted_surplus + tr
    return {
        "assets": grouped(assets), "total_assets": ta,
        "liabilities": grouped(liabilities), "total_liabilities": tl,
        "capital_funds": funds, "unrestricted_surplus": unrestricted_surplus, "restricted": restricted,
        "total_restricted": tr, "total_funds": tf, "total_unrestricted": tf_cap + unrestricted_surplus, "current_year_surplus": cur,
        "total_liab_funds": tl + tf, "difference": ta - (tl + tf),
    }


def receipts_payments(d_from, d_to, project=None):
    """Cash-basis Receipts & Payments account (NGO Affairs Bureau format)."""
    money_ids = set(money_accounts().values_list("id", flat=True))
    vouchers = (Voucher.objects.filter(status=Voucher.APPROVED, date__gte=d_from, date__lte=d_to)
                .filter(lines__account_id__in=money_ids).distinct().prefetch_related("lines__account__parent"))
    if project:
        vouchers = vouchers.filter(lines__project=project)
    receipts, payments = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
    for v in vouchers:
        lines = list(v.lines.all())
        cash_net = sum((l.debit - l.credit for l in lines if l.account_id in money_ids), ZERO)
        others = [l for l in lines if l.account_id not in money_ids]
        if not cash_net or not others:
            continue  # pure contra between cash & bank
        if cash_net > 0:
            side = [(l.account, l.credit - l.debit) for l in others if l.credit > l.debit]
            target = receipts
        else:
            side = [(l.account, l.debit - l.credit) for l in others if l.debit > l.credit]
            target = payments
        total = sum((x[1] for x in side), ZERO)
        remaining = abs(cash_net)
        for i, (acc, amt) in enumerate(side):
            share = remaining if i == len(side) - 1 else q2(abs(cash_net) * amt / total)
            remaining -= share
            target[acc] += share
    opening = []
    closing = []
    for acc in money_accounts():
        ob = acc.balance(upto=d_from - __import__("datetime").timedelta(days=1))
        cb = acc.balance(upto=d_to)
        if ob or cb:
            opening.append((acc, ob))
            closing.append((acc, cb))
    tr, tp = sum(receipts.values(), ZERO), sum(payments.values(), ZERO)
    to, tc = sum((x[1] for x in opening), ZERO), sum((x[1] for x in closing), ZERO)
    return {
        "receipts": grouped(list(receipts.items())), "payments": grouped(list(payments.items())),
        "opening": opening, "closing": closing, "total_receipts": tr, "total_payments": tp,
        "total_opening": to, "total_closing": tc, "left_total": to + tr, "right_total": tp + tc,
    }


def ledger(account, d_from, d_to, project=None):
    base = filter_lines(approved_lines().filter(account=account), project)
    o = base.filter(voucher__date__lt=d_from).aggregate(d=Sum("debit"), c=Sum("credit"))
    opening = (o["d"] or ZERO) - (o["c"] or ZERO)
    if account.type in (Account.INCOME, Account.EXPENSE):
        fy_start = fy_for_date(d_from).start
        o2 = base.filter(voucher__date__lt=fy_start).aggregate(d=Sum("debit"), c=Sum("credit"))
        opening -= (o2["d"] or ZERO) - (o2["c"] or ZERO)
    rows, bal = [], opening
    lines = (base.filter(voucher__date__gte=d_from, voucher__date__lte=d_to)
             .select_related("voucher", "project").order_by("voucher__date", "voucher__id", "id"))
    td = tc = ZERO
    for l in lines:
        bal += l.debit - l.credit
        td += l.debit
        tc += l.credit
        contra = [x.account.name for x in l.voucher.lines.all() if x.id != l.id][:2]
        rows.append({"line": l, "balance": bal, "contra": ", ".join(contra)})
    return {"opening": opening, "rows": rows, "closing": bal, "total_dr": td, "total_cr": tc}


def monthly_series(months, account_type, project=None):
    from core.fiscal import month_starts  # noqa
    out = []
    for m in months:
        nxt = m.replace(year=m.year + (m.month // 12), month=m.month % 12 + 1)
        qs = filter_lines(approved_lines().filter(account__type=account_type, voucher__date__gte=m, voucher__date__lt=nxt), project)
        s = qs.aggregate(d=Sum("debit"), c=Sum("credit"))
        out.append(natural(account_type, s["d"] or ZERO, s["c"] or ZERO))
    return out


def budget_vs_actual(fy_start_year, project=None):
    from .models import Budget
    import datetime as dt
    fy = fy_for_date(dt.date(fy_start_year, Organization.get().fy_start_month, 1))
    budgets = Budget.objects.filter(fy_start_year=fy_start_year).select_related("account", "project")
    if project:
        budgets = budgets.filter(project=project)
    rows = []
    for b in budgets:
        qs = approved_lines().filter(account=b.account, voucher__date__gte=fy.start, voucher__date__lte=fy.end)
        qs = qs.filter(project=b.project) if b.project else qs.filter(project__isnull=True)
        s = qs.aggregate(d=Sum("debit"), c=Sum("credit"))
        actual = natural(b.account.type, s["d"] or ZERO, s["c"] or ZERO)
        rows.append({"budget": b, "actual": actual, "variance": b.amount - actual,
                     "pct": float(actual / b.amount * 100) if b.amount else 0})
    return fy, rows
