from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render

from core.fiscal import date_range, fy_list, today
from core.permissions import perm_required, user_can

from . import services as S
from .forms import (AccountForm, BudgetForm, DonorForm, ExpenseForm, IncomeForm, JournalHeaderForm, ProjectForm,
                    TransferForm)
from .models import ZERO, Account, Budget, Donor, JournalLine, Project, Voucher


def _err(request, e):
    for m in (e.messages if hasattr(e, "messages") else [str(e)]):
        messages.error(request, m)


def _done(request, v, again):
    if v.status == Voucher.PENDING:
        messages.warning(request, f"{v.number} saved and sent for approval.")
    else:
        messages.success(request, f"{v.number} saved and posted to the books.")
    if "save_new" in request.POST:
        return redirect(again)
    return redirect("voucher_detail", v.pk)


# ------------------------------------------------------------------ entries

@perm_required("entry")
def income_new(request):
    form = IncomeForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        c = form.cleaned_data
        lines = [{"account": c["received_in"], "debit": c["amount"], "description": "Received"},
                 {"account": c["head"], "credit": c["amount"], "description": c["narration"][:200]}]
        try:
            v = S.create_voucher(vtype=Voucher.RECEIPT, date=c["date"], lines=lines, user=request.user,
                                 narration=c["narration"], party=c["party"], payment_mode=c["payment_mode"],
                                 reference=c["reference"], donor=c["donor"], project=c["project"],
                                 fund_type=c["fund_type"], source="INCOME", attachment=c.get("attachment"))
            return _done(request, v, "income_new")
        except ValidationError as e:
            _err(request, e)
    recent = Voucher.objects.filter(source="INCOME").select_related("project")[:6]
    return render(request, "accounting/entry.html", {"form": form, "kind": "income", "recent": recent})


@perm_required("entry")
def expense_new(request):
    form = ExpenseForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        c = form.cleaned_data
        amt = c["amount"]
        ait = S.q2(amt * (c.get("ait_percent") or 0) / 100)
        vds = S.q2(amt * (c.get("vds_percent") or 0) / 100)
        lines = [{"account": c["head"], "debit": amt, "description": c["narration"][:200]},
                 {"account": c["paid_from"], "credit": amt - ait - vds, "description": "Paid"}]
        if ait:
            lines.append({"account": Account.objects.get(code="2130"), "credit": ait, "description": f"AIT {c['ait_percent']}% deducted"})
        if vds:
            lines.append({"account": Account.objects.get(code="2140"), "credit": vds, "description": f"VDS {c['vds_percent']}% deducted"})
        try:
            v = S.create_voucher(vtype=Voucher.PAYMENT, date=c["date"], lines=lines, user=request.user,
                                 narration=c["narration"], party=c["party"], payment_mode=c["payment_mode"],
                                 reference=c["reference"], donor=c["donor"], project=c["project"],
                                 fund_type=c["fund_type"], source="EXPENSE", attachment=c.get("attachment"))
            return _done(request, v, "expense_new")
        except ValidationError as e:
            _err(request, e)
    recent = Voucher.objects.filter(source="EXPENSE").select_related("project")[:6]
    return render(request, "accounting/entry.html", {"form": form, "kind": "expense", "recent": recent})


@perm_required("journal", "entry")
def transfer_new(request):
    form = TransferForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        c = form.cleaned_data
        try:
            v = S.create_voucher(vtype=Voucher.CONTRA, date=c["date"], user=request.user, source="TRANSFER",
                                 narration=c["narration"] or f"Transfer from {c['from_account'].name} to {c['to_account'].name}",
                                 payment_mode=c["payment_mode"], reference=c["reference"],
                                 lines=[{"account": c["to_account"], "debit": c["amount"]},
                                        {"account": c["from_account"], "credit": c["amount"]}])
            return _done(request, v, "transfer_new")
        except ValidationError as e:
            _err(request, e)
    balances = [(a, a.balance()) for a in S.money_accounts()]
    return render(request, "accounting/transfer.html", {"form": form, "balances": balances})


def _parse_lines(request):
    accs = request.POST.getlist("l_account")
    drs, crs = request.POST.getlist("l_debit"), request.POST.getlist("l_credit")
    projs, descs = request.POST.getlist("l_project"), request.POST.getlist("l_desc")
    lines, raw = [], []
    acc_map = {str(a.pk): a for a in Account.objects.filter(pk__in=[a for a in accs if a])}
    proj_map = {str(p.pk): p for p in Project.objects.filter(pk__in=[p for p in projs if p])}
    for i, a in enumerate(accs):
        try:
            d = Decimal(drs[i] or 0)
            c = Decimal(crs[i] or 0)
        except (InvalidOperation, IndexError):
            raise ValidationError(f"Row {i + 1}: invalid amount.")
        raw.append({"account": a, "debit": drs[i] if i < len(drs) else "", "credit": crs[i] if i < len(crs) else "",
                    "project": projs[i] if i < len(projs) else "", "desc": descs[i] if i < len(descs) else ""})
        if not a and not d and not c:
            continue
        if not a:
            raise ValidationError(f"Row {i + 1}: choose an account.")
        p = proj_map.get(projs[i]) if i < len(projs) else None
        lines.append({"account": acc_map[a], "debit": d, "credit": c, "project": p,
                      "fund_type": Voucher.RESTRICTED if p else Voucher.UNRESTRICTED,
                      "description": descs[i] if i < len(descs) else ""})
    return lines, raw


@perm_required("journal")
def journal_new(request, pk=None):
    inst = get_object_or_404(Voucher, pk=pk) if pk else None
    if inst and inst.status != Voucher.PENDING:
        messages.error(request, "Only pending vouchers can be edited. Void an approved voucher and enter it again.")
        return redirect("voucher_detail", inst.pk)
    initial = {}
    raw = []
    if inst:
        initial = {"date": inst.date, "narration": inst.narration, "reference": inst.reference, "donor": inst.donor}
        raw = [{"account": str(l.account_id), "debit": l.debit or "", "credit": l.credit or "",
                "project": str(l.project_id or ""), "desc": l.description} for l in inst.lines.all()]
    form = JournalHeaderForm(request.POST or None, request.FILES or None, initial=initial)
    if request.method == "POST":
        try:
            lines, raw = _parse_lines(request)
            if form.is_valid():
                c = form.cleaned_data
                v = S.create_voucher(vtype=inst.type if inst else Voucher.JOURNAL, date=c["date"], lines=lines,
                                     user=request.user, narration=c["narration"], reference=c["reference"],
                                     donor=c["donor"], source=inst.source if inst else "MANUAL",
                                     attachment=c.get("attachment"), instance=inst,
                                     party=inst.party if inst else "", payment_mode=inst.payment_mode if inst else "NA")
                return _done(request, v, "journal_new")
        except ValidationError as e:
            _err(request, e)
    accounts = Account.objects.filter(is_group=False, active=True).select_related("parent").order_by("parent__code", "code")
    return render(request, "accounting/journal.html", {"form": form, "accounts": accounts, "inst": inst,
                                                       "projects": Project.objects.filter(active=True),
                                                       "raw": raw or [{}, {}, {}]})


# ------------------------------------------------------------------ vouchers

@perm_required("entry", "journal", "reports", "approve")
def voucher_list(request):
    qs = Voucher.objects.select_related("project", "donor", "created_by").prefetch_related("lines__account")
    d_from, d_to = date_range(request)
    qs = qs.filter(date__gte=d_from, date__lte=d_to)
    g = request.GET
    if g.get("type"):
        qs = qs.filter(type=g["type"])
    if g.get("status"):
        qs = qs.filter(status=g["status"])
    if g.get("project"):
        qs = qs.filter(project_id=g["project"])
    if g.get("account"):
        qs = qs.filter(lines__account_id=g["account"]).distinct()
    if g.get("q"):
        q = g["q"]
        qs = qs.filter(Q(number__icontains=q) | Q(narration__icontains=q) | Q(party__icontains=q) | Q(reference__icontains=q))
    if g.get("user"):
        qs = qs.filter(created_by__username=g["user"])
    total = JournalLine.objects.filter(voucher__in=qs.exclude(status=Voucher.VOID)).aggregate(t=Sum("debit"))["t"] or ZERO
    page = Paginator(qs, 30).get_page(g.get("page"))
    from django.contrib.auth.models import User
    return render(request, "accounting/voucher_list.html", {
        "page": page, "d_from": d_from, "d_to": d_to, "total": total, "types": Voucher.TYPES, "statuses": Voucher.STATUSES,
        "projects": Project.objects.all(), "accounts": Account.objects.filter(is_group=False),
        "users": User.objects.order_by("username")})


@perm_required("approve")
def approvals(request):
    qs = Voucher.objects.filter(status=Voucher.PENDING).select_related("created_by", "project").prefetch_related("lines__account")
    if request.method == "POST":
        ids = request.POST.getlist("ids")
        n = 0
        for v in Voucher.objects.filter(pk__in=ids, status=Voucher.PENDING):
            try:
                S.approve_voucher(v, request.user)
                n += 1
            except ValidationError as e:
                _err(request, e)
        if n:
            messages.success(request, f"{n} voucher(s) approved and posted.")
        return redirect("approvals")
    return render(request, "accounting/approvals.html", {"rows": qs})


def voucher_detail(request, pk):
    v = get_object_or_404(Voucher.objects.select_related("created_by", "approved_by", "voided_by", "project", "donor"), pk=pk)
    lines = v.lines.select_related("account", "project")
    from core.models import AuditLog
    history = AuditLog.objects.filter(model_name__iexact="voucher", object_id=str(v.pk))
    tot_d = sum((l.debit for l in lines), ZERO)
    tot_c = sum((l.credit for l in lines), ZERO)
    return render(request, "accounting/voucher_detail.html", {
        "v": v, "lines": lines, "history": history, "tot_d": tot_d, "tot_c": tot_c,
        "print": request.GET.get("print"),
        "can_edit": v.status == Voucher.PENDING and (user_can(request.user, "approve") or v.created_by == request.user)})


@perm_required("approve")
def voucher_approve(request, pk):
    v = get_object_or_404(Voucher, pk=pk, status=Voucher.PENDING)
    if request.method == "POST":
        try:
            S.approve_voucher(v, request.user)
            messages.success(request, f"{v.number} approved.")
        except ValidationError as e:
            _err(request, e)
    return redirect("voucher_detail", pk)


@perm_required("approve")
def voucher_void(request, pk):
    v = get_object_or_404(Voucher, pk=pk)
    if request.method == "POST":
        if v.source == "PAYROLL":
            messages.error(request, "Payroll vouchers are controlled from the payroll screen.")
            return redirect("voucher_detail", pk)
        try:
            S.void_voucher(v, request.user, request.POST.get("reason", "").strip())
            messages.success(request, f"{v.number} voided. It stays on record but no longer affects the accounts.")
        except ValidationError as e:
            _err(request, e)
    return redirect("voucher_detail", pk)


def voucher_delete(request, pk):
    v = get_object_or_404(Voucher, pk=pk, status=Voucher.PENDING)
    if not (user_can(request.user, "approve") or v.created_by == request.user):
        messages.error(request, "Not allowed.")
        return redirect("voucher_detail", pk)
    if request.method == "POST":
        num = v.number
        v.delete()
        messages.success(request, f"Pending voucher {num} deleted.")
        return redirect("voucher_list")
    return redirect("voucher_detail", pk)


# ------------------------------------------------------------------ masters

@perm_required("masters", "reports")
def accounts(request):
    rows = Account.objects.select_related("parent")
    bal = S.sums(S.approved_lines(), "account")
    tree = []
    for t, label in Account.TYPES:
        groups = []
        for g in rows.filter(type=t, is_group=True, parent__isnull=True):
            children = []
            for a in rows.filter(parent=g).order_by("code"):
                if a.is_group:
                    subs = [(s, S.natural(s.type, *bal.get(s.id, (ZERO, ZERO)))) for s in rows.filter(parent=a)]
                    children.append((a, sum((x[1] for x in subs), ZERO), subs))
                else:
                    children.append((a, S.natural(a.type, *bal.get(a.id, (ZERO, ZERO))), None))
            groups.append((g, sum((c[1] for c in children), ZERO), children))
        orphan = [(a, S.natural(a.type, *bal.get(a.id, (ZERO, ZERO))), None)
                  for a in rows.filter(type=t, is_group=False, parent__isnull=True)]
        tree.append((t, label, groups, orphan))
    return render(request, "accounting/accounts.html", {"tree": tree})


@perm_required("masters")
def account_edit(request, pk=None):
    obj = get_object_or_404(Account, pk=pk) if pk else None
    form = AccountForm(request.POST or None, instance=obj, initial={"parent": request.GET.get("parent"),
                                                                     "type": request.GET.get("type")})
    if request.method == "POST":
        if "delete" in request.POST and obj:
            if obj.is_system or obj.lines.exists() or obj.children.exists():
                messages.error(request, "This account is in use (entries, sub-accounts or system) — deactivate it instead.")
            else:
                obj.delete()
                messages.success(request, "Account deleted.")
                return redirect("accounts")
        elif form.is_valid():
            form.save()
            messages.success(request, "Account saved.")
            return redirect("accounts")
    return render(request, "core/form_page.html", {"form": form, "title": f"Edit · {obj}" if obj else "New ledger / group",
                                                   "icon": "bi-diagram-3", "back": "accounts", "deletable": obj and not obj.is_system})


def _simple_crud(request, model, form_cls, pk, title, back, icon):
    obj = get_object_or_404(model, pk=pk) if pk else None
    form = form_cls(request.POST or None, instance=obj)
    if request.method == "POST":
        if "delete" in request.POST and obj:
            try:
                obj.delete()
                messages.success(request, "Deleted.")
                return redirect(back)
            except Exception:
                messages.error(request, "This record is used in entries — mark it inactive instead.")
        elif form.is_valid():
            form.save()
            messages.success(request, f"{title} saved.")
            return redirect(back)
    return render(request, "core/form_page.html", {"form": form, "title": f"{title} · {obj}" if obj else f"New {title.lower()}",
                                                   "icon": icon, "back": back, "deletable": bool(obj)})


@perm_required("masters", "reports")
def donors(request):
    rows = []
    for d in Donor.objects.all():
        s = S.approved_lines().filter(Q(voucher__donor=d) | Q(project__donor=d), account__type=Account.INCOME)\
            .aggregate(dd=Sum("debit"), cc=Sum("credit"))
        rows.append((d, (s["cc"] or ZERO) - (s["dd"] or ZERO), d.projects.count()))
    return render(request, "accounting/donors.html", {"rows": rows})


@perm_required("masters")
def donor_edit(request, pk=None):
    return _simple_crud(request, Donor, DonorForm, pk, "Donor", "donors", "bi-heart")


@perm_required("masters", "reports")
def projects(request):
    rows = []
    for p in Project.objects.select_related("donor"):
        pl = S.approved_lines().filter(project=p)
        inc = pl.filter(account__type=Account.INCOME).aggregate(d=Sum("debit"), c=Sum("credit"))
        exp = pl.filter(account__type=Account.EXPENSE).aggregate(d=Sum("debit"), c=Sum("credit"))
        received = (inc["c"] or ZERO) - (inc["d"] or ZERO)
        spent = (exp["d"] or ZERO) - (exp["c"] or ZERO)
        rows.append({"p": p, "received": received, "spent": spent, "balance": received - spent,
                     "pct": round(float(spent) / float(p.total_budget) * 100, 1) if p.total_budget else 0})
    return render(request, "accounting/projects.html", {"rows": rows})


@perm_required("masters")
def project_edit(request, pk=None):
    return _simple_crud(request, Project, ProjectForm, pk, "Project", "projects", "bi-kanban")


@perm_required("masters", "reports")
def budgets(request):
    fys = fy_list()
    year = int(request.GET.get("fy") or fys[0].start.year)
    project = request.GET.get("project")
    proj = Project.objects.filter(pk=project).first() if project else None
    fy, rows = S.budget_vs_actual(year, proj)
    tb = sum((r["budget"].amount for r in rows), ZERO)
    ta = sum((r["actual"] for r in rows), ZERO)
    return render(request, "accounting/budgets.html", {"rows": rows, "fy": fy, "fys": fys, "year": year,
                                                       "projects": Project.objects.all(), "proj": proj,
                                                       "tb": tb, "ta": ta, "rem": tb - ta})


@perm_required("masters")
def budget_edit(request, pk=None):
    obj = get_object_or_404(Budget, pk=pk) if pk else None
    form = BudgetForm(request.POST or None, instance=obj, initial={"fy_start_year": fy_list()[0].start.year})
    if request.method == "POST":
        if "delete" in request.POST and obj:
            obj.delete()
            return redirect("budgets")
        if form.is_valid():
            form.save()
            messages.success(request, "Budget line saved.")
            if "save_new" in request.POST:
                return redirect("budget_new")
            return redirect("budgets")
    return render(request, "core/form_page.html", {"form": form, "title": "Budget line", "icon": "bi-bullseye",
                                                   "back": "budgets", "deletable": bool(obj), "save_new": True})


@perm_required("masters")
def opening_balances(request):
    """Enter opening balances for assets & liabilities; the difference goes to the accumulated fund."""
    accs = Account.objects.filter(is_group=False, type__in=[Account.ASSET, Account.LIABILITY]).select_related("parent")
    existing = Voucher.objects.filter(type=Voucher.OPENING).exclude(status=Voucher.VOID).first()
    current = {}
    if existing:
        for l in existing.lines.all():
            current[l.account_id] = l.debit or l.credit
    if request.method == "POST":
        date = request.POST.get("date")
        import datetime as dt
        try:
            d = dt.date.fromisoformat(date)
        except (TypeError, ValueError):
            messages.error(request, "Choose a valid date.")
            return redirect("opening_balances")
        lines, net = [], ZERO
        for a in accs:
            raw = request.POST.get(f"a_{a.pk}", "").replace(",", "").strip()
            if not raw:
                continue
            try:
                amt = S.q2(Decimal(raw))
            except InvalidOperation:
                continue
            if not amt:
                continue
            if a.debit_nature:
                lines.append({"account": a, "debit": amt if amt > 0 else ZERO, "credit": -amt if amt < 0 else ZERO})
                net += amt
            else:
                lines.append({"account": a, "credit": amt if amt > 0 else ZERO, "debit": -amt if amt < 0 else ZERO})
                net -= amt
        fund = Account.objects.get(code="3110")
        if net > 0:
            lines.append({"account": fund, "credit": net, "description": "Accumulated fund (balancing)"})
        elif net < 0:
            lines.append({"account": fund, "debit": -net, "description": "Accumulated fund (balancing)"})
        try:
            if existing:
                S.void_voucher(existing, request.user, "Replaced by new opening balances")
            v = S.create_voucher(vtype=Voucher.OPENING, date=d, lines=lines, user=request.user, source="OPENING",
                                 narration="Opening balances", auto_approve=True, project=None)
            messages.success(request, f"Opening balances saved as {v.number}.")
            return redirect("opening_balances")
        except ValidationError as e:
            _err(request, e)
    rows = [(a, current.get(a.pk, "")) for a in accs]
    return render(request, "accounting/opening.html", {"rows": rows, "existing": existing})
