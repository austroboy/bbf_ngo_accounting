import datetime as dt
import json
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.models import User
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render

from accounting import services as S
from accounting.models import ZERO, Account, Donor, JournalLine, Project, Voucher

from .audit import write_log
from .fiscal import current_fy, fy_for_date, fy_list, month_starts, today
from .forms import OrganizationForm, ProfilePasswordForm, RoleForm, UserForm
from .models import PERMISSIONS, AuditLog, Organization, Role, UserProfile
from .permissions import perm_required


def f(v):
    return float(v or 0)


def dashboard(request):
    fy = current_fy()
    if request.GET.get("fy"):
        try:
            fy = fy_for_date(dt.date(int(request.GET["fy"]), Organization.get().fy_start_month, 1))
        except ValueError:
            pass
    end = min(today(), fy.end) if fy.start <= today() else fy.end
    lines = S.approved_lines().filter(voucher__date__gte=fy.start, voucher__date__lte=fy.end)

    def tot(qs, atype):
        s = qs.filter(account__type=atype).aggregate(d=Sum("debit"), c=Sum("credit"))
        return S.natural(atype, s["d"] or ZERO, s["c"] or ZERO)

    income = tot(lines, Account.INCOME)
    expense = tot(lines, Account.EXPENSE)
    payroll_cost = tot(lines.filter(account__parent__code="5200"), Account.EXPENSE)
    cash_bank = S.cash_bank_balance(end)
    unrestricted, restricted = S.fund_balances(end)
    restricted_total = sum((x[1] for x in restricted), ZERO)

    months = month_starts(fy.start, fy.end)
    inc_series = S.monthly_series(months, Account.INCOME)
    exp_series = S.monthly_series(months, Account.EXPENSE)
    cum, run_bal = [], S.cash_bank_balance(fy.start - dt.timedelta(days=1))
    for i, m in enumerate(months):
        run_bal += inc_series[i] - exp_series[i]
        cum.append(f(run_bal) if m <= today() else None)
    # Precise month-end cash balances
    cash_trend = []
    for m in months:
        me = m.replace(year=m.year + (m.month // 12), month=m.month % 12 + 1) - dt.timedelta(days=1)
        cash_trend.append(f(S.cash_bank_balance(me)) if m <= today() else None)

    # expense by group
    by_group = (lines.filter(account__type=Account.EXPENSE).values("account__parent__name")
                .annotate(d=Sum("debit"), c=Sum("credit")).order_by("account__parent__code"))
    exp_groups = [(r["account__parent__name"] or "Other", f((r["d"] or 0) - (r["c"] or 0))) for r in by_group]
    program_exp = sum(v for n, v in exp_groups if n and n.lower().startswith("program"))
    program_ratio = round(program_exp / f(expense) * 100, 1) if expense else 0

    # top expense heads
    top_heads = (lines.filter(account__type=Account.EXPENSE).values("account__name")
                 .annotate(d=Sum("debit"), c=Sum("credit")).order_by("-d")[:7])
    top_heads = [(r["account__name"], f(r["d"] - r["c"])) for r in top_heads]

    # income by donor
    donor_rows = (lines.filter(account__type=Account.INCOME).values("voucher__donor__name")
                  .annotate(d=Sum("debit"), c=Sum("credit")))
    donor_income = sorted([(r["voucher__donor__name"] or "Local / unspecified", f(r["c"] - r["d"])) for r in donor_rows],
                          key=lambda x: -x[1])[:8]

    # project utilisation (life-to-date)
    projects = []
    for p in Project.objects.filter(active=True).exclude(status="PIPELINE").select_related("donor"):
        pl = S.approved_lines().filter(project=p)
        spent = tot(pl, Account.EXPENSE)
        received = tot(pl, Account.INCOME)
        projects.append({"p": p, "spent": spent, "received": received, "budget": p.total_budget,
                         "pct": round(f(spent) / f(p.total_budget) * 100, 1) if p.total_budget else 0,
                         "balance": received - spent})

    accounts = [(a, a.balance(upto=end)) for a in S.money_accounts().filter(active=True)]
    recent = Voucher.objects.exclude(status=Voucher.VOID).select_related("created_by", "project")[:8]

    # previous FY comparison
    pfy = fy_for_date(fy.start - dt.timedelta(days=1))
    plines = S.approved_lines().filter(voucher__date__gte=pfy.start, voucher__date__lte=min(pfy.end, end.replace(year=end.year - 1)))
    p_income, p_expense = tot(plines, Account.INCOME), tot(plines, Account.EXPENSE)

    def chg(a, b):
        return round((f(a) - f(b)) / f(b) * 100, 1) if b else None

    from payroll.models import Employee
    chart = {
        "months": [m.strftime("%b %y") for m in months],
        "income": [f(x) if months[i] <= today() else None for i, x in enumerate(inc_series)],
        "expense": [f(x) if months[i] <= today() else None for i, x in enumerate(exp_series)],
        "cash": cash_trend,
        "exp_groups": exp_groups,
        "top_heads": top_heads,
        "donors": donor_income,
        "projects": [{"name": x["p"].code, "budget": f(x["budget"]), "spent": f(x["spent"]), "color": x["p"].color} for x in projects],
        "funds": [("Unrestricted", f(unrestricted))] + [((p.code if p else "Other"), f(v)) for p, v in restricted],
    }
    ctx = {
        "fy": fy, "fys": fy_list(), "income": income, "expense": expense, "surplus": income - expense,
        "cash_bank": cash_bank, "unrestricted": unrestricted, "restricted_total": restricted_total,
        "payroll_cost": payroll_cost, "program_ratio": program_ratio, "projects": projects, "accounts": accounts,
        "recent": recent, "chart": chart, "income_chg": chg(income, p_income), "expense_chg": chg(expense, p_expense),
        "employees": Employee.objects.filter(status__in=["ACTIVE", "PROBATION"]).count(),
        "active_projects": Project.objects.filter(status="ONGOING").count(),
        "donor_count": Donor.objects.filter(active=True).count(),
        "voucher_count": Voucher.objects.filter(date__gte=fy.start, date__lte=fy.end, status=Voucher.APPROVED).count(),
    }
    return render(request, "core/dashboard.html", ctx)


# ------------------------------------------------------------------ users & roles

@perm_required("users")
def users(request):
    rows = User.objects.select_related("profile__role").order_by("username")
    return render(request, "core/users.html", {"rows": rows, "roles": Role.objects.annotate(n=Count("userprofile"))})


@perm_required("users")
def user_edit(request, pk=None):
    obj = get_object_or_404(User, pk=pk) if pk else None
    form = UserForm(request.POST or None, instance=obj)
    if not request.user.is_superuser:
        form.fields.pop("is_superuser")
    if request.method == "POST" and form.is_valid():
        if obj and obj == request.user and not form.cleaned_data.get("is_active", True):
            messages.error(request, "You cannot deactivate your own account.")
        else:
            u = form.save()
            messages.success(request, f"User '{u.username}' saved.")
            return redirect("users")
    return render(request, "core/form_page.html", {"form": form, "title": f"Edit user · {obj.username}" if obj else "Create user",
                                                   "icon": "bi-person-plus", "back": "users",
                                                   "intro": "Give each person their own login. What they can see and do is controlled by their role."})


@perm_required("users")
def role_edit(request, pk=None):
    obj = get_object_or_404(Role, pk=pk) if pk else None
    form = RoleForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Role saved.")
        return redirect("users")
    return render(request, "core/role_form.html", {"form": form, "obj": obj, "perms": PERMISSIONS})


@perm_required("users")
def role_delete(request, pk):
    r = get_object_or_404(Role, pk=pk)
    if request.method == "POST":
        r.delete()
        messages.success(request, "Role deleted.")
    return redirect("users")


@perm_required("audit")
def audit_log(request):
    qs = AuditLog.objects.select_related("user")
    if request.GET.get("user"):
        qs = qs.filter(username=request.GET["user"])
    if request.GET.get("action"):
        qs = qs.filter(action=request.GET["action"])
    if request.GET.get("q"):
        q = request.GET["q"]
        qs = qs.filter(Q(object_repr__icontains=q) | Q(model_name__icontains=q))
    if request.GET.get("from"):
        qs = qs.filter(timestamp__date__gte=request.GET["from"])
    if request.GET.get("to"):
        qs = qs.filter(timestamp__date__lte=request.GET["to"])
    page = Paginator(qs, 40).get_page(request.GET.get("page"))
    users_list = AuditLog.objects.values_list("username", flat=True).distinct().order_by("username")
    return render(request, "core/audit.html", {"page": page, "users_list": users_list, "actions": AuditLog.ACTIONS})


@perm_required("settings")
def org_settings(request):
    org = Organization.get()
    form = OrganizationForm(request.POST or None, request.FILES or None, instance=org)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Organization settings saved.")
        return redirect("org_settings")
    return render(request, "core/settings.html", {"form": form})


@perm_required("settings")
def reset_data(request):
    """Wipe all transactions (to remove demo data before going live)."""
    if not request.user.is_superuser:
        messages.error(request, "Only a full administrator can reset data.")
        return redirect("org_settings")
    if request.method == "POST" and request.POST.get("confirm") == "DELETE ALL":
        from payroll.models import Employee, LeaveRecord, PayrollRun, StaffAdvance
        from accounting.models import Budget
        with transaction.atomic():
            PayrollRun.objects.all().delete()
            StaffAdvance.objects.all().delete()
            LeaveRecord.objects.all().delete()
            Voucher.objects.all().delete()
            Budget.objects.all().delete()
            if request.POST.get("masters"):
                Employee.objects.all().delete()
                Project.objects.all().delete()
                Donor.objects.all().delete()
        write_log("other", repr_text="All transaction data reset" + (" (incl. masters)" if request.POST.get("masters") else ""))
        messages.success(request, "All transactions were deleted. The chart of accounts and settings are kept. You can now enter opening balances.")
    else:
        messages.error(request, "Type DELETE ALL exactly to confirm.")
    return redirect("org_settings")


def profile(request):
    form = ProfilePasswordForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if not request.user.check_password(form.cleaned_data["old_password"]):
            form.add_error("old_password", "Current password is wrong.")
        else:
            request.user.set_password(form.cleaned_data["new_password"])
            request.user.save()
            update_session_auth_hash(request, request.user)
            messages.success(request, "Password changed.")
            return redirect("profile")
    my_logs = AuditLog.objects.filter(user=request.user)[:15]
    return render(request, "core/profile.html", {"form": form, "my_logs": my_logs})
