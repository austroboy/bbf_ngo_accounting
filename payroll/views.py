import datetime as dt
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render

from accounting.models import Account
from accounting.reports import xlsx_response
from core.fiscal import current_fy, fy_for_date, fy_list, today
from core.permissions import perm_required

from . import services as P
from .forms import (AdvanceForm, DepartmentForm, DesignationForm, EmployeeForm, LeaveForm, PaySettingsForm, RunForm,
                    TaxSlabFormSet)
from .models import (ZERO, Department, Designation, Employee, LeaveRecord, PayrollRun, PayrollSettings, Payslip,
                     StaffAdvance, TaxSlab)


def _err(request, e):
    for m in getattr(e, "messages", [str(e)]):
        messages.error(request, m)


@perm_required("payroll")
def home(request):
    fy = current_fy()
    active = Employee.objects.exclude(status__in=["RESIGNED", "TERMINATED", "RETIRED"])
    runs = PayrollRun.objects.all()[:6]
    slips = Payslip.objects.filter(run__status__in=["POSTED", "PAID"])
    months = []
    d = fy.start
    while d <= fy.end:
        agg = slips.filter(run__year=d.year, run__month=d.month).aggregate(g=Sum("gross"), n=Sum("net_pay"),
                                                                            pf=Sum("pf_employer"), t=Sum("tax"))
        months.append({"label": d.strftime("%b %y"), "gross": float(agg["g"] or 0), "net": float(agg["n"] or 0),
                       "pf": float(agg["pf"] or 0), "tax": float(agg["t"] or 0)})
        d = d.replace(year=d.year + (d.month // 12), month=d.month % 12 + 1)
    by_dept = list(active.values("department__name").annotate(n=Count("id"), g=Sum("basic_salary")).order_by("-n"))
    by_proj = []
    for r in active.values("project__code").annotate(n=Count("id")):
        emps = active.filter(project__code=r["project__code"])
        by_proj.append({"name": r["project__code"] or "Core / Admin", "n": r["n"], "cost": float(sum((e.gross for e in emps), ZERO))})
    ytd = slips.filter(run__year__gte=fy.start.year).filter(
        Q(run__year=fy.start.year, run__month__gte=fy.start.month) | Q(run__year=fy.end.year, run__month__lte=fy.end.month)
    ).aggregate(g=Sum("gross"), pf=Sum("pf_employee"), pfe=Sum("pf_employer"), t=Sum("tax"), n=Sum("net_pay"), gr=Sum("gratuity"))
    gender = {r["gender"]: r["n"] for r in active.values("gender").annotate(n=Count("id"))}
    return render(request, "payroll/home.html", {
        "active": active.count(), "monthly_cost": sum((e.gross for e in active), ZERO), "runs": runs, "months": months,
        "by_dept": by_dept, "by_proj": by_proj, "ytd": {k: v or ZERO for k, v in ytd.items()}, "gender": gender,
        "adv_out": sum((a.balance for a in StaffAdvance.objects.filter(status="ACTIVE")), ZERO),
        "on_leave": LeaveRecord.objects.filter(start_date__lte=today(), end_date__gte=today()).select_related("employee"),
        "fy": fy})


@perm_required("payroll")
def employees(request):
    qs = Employee.objects.select_related("department", "designation", "project")
    st = request.GET.get("status", "current")
    if st == "current":
        qs = qs.exclude(status__in=["RESIGNED", "TERMINATED", "RETIRED"])
    elif st == "left":
        qs = qs.filter(status__in=["RESIGNED", "TERMINATED", "RETIRED"])
    if request.GET.get("q"):
        q = request.GET["q"]
        qs = qs.filter(Q(name__icontains=q) | Q(employee_id__icontains=q) | Q(phone__icontains=q))
    if request.GET.get("dept"):
        qs = qs.filter(department_id=request.GET["dept"])
    if request.GET.get("export") == "xlsx":
        rows = [[e.employee_id, e.name, str(e.designation or ""), str(e.department or ""), e.project.code if e.project else "Core",
                 e.joining_date.isoformat(), e.get_status_display(), e.basic_salary, e.house_rent, e.medical_allowance,
                 e.conveyance_allowance, e.other_allowance, e.gross, e.bank_account_no] for e in qs]
        return xlsx_response("Employee list", f"As on {today():%d %B %Y}",
                             ["ID", "Name", "Designation", "Department", "Project", "Joined", "Status", "Basic", "House rent",
                              "Medical", "Conveyance", "Other", "Gross", "Bank A/C"], rows, "employees", (8, 9, 10, 11, 12, 13))
    return render(request, "payroll/employees.html", {"rows": qs, "st": st, "depts": Department.objects.all(),
                                                      "total_gross": sum((e.gross for e in qs), ZERO)})


@perm_required("payroll")
def employee_edit(request, pk=None):
    obj = get_object_or_404(Employee, pk=pk) if pk else None
    initial = {}
    if not obj:
        last = Employee.objects.order_by("-id").first()
        n = (int("".join(ch for ch in last.employee_id if ch.isdigit()) or 0) + 1) if last else 1
        initial = {"employee_id": f"BBF-{n:03d}", "joining_date": today()}
    form = EmployeeForm(request.POST or None, instance=obj, initial=initial)
    if request.method == "POST" and form.is_valid():
        e = form.save()
        messages.success(request, f"{e.name} saved.")
        return redirect("employee_detail", e.pk)
    s = PayrollSettings.get()
    return render(request, "payroll/employee_form.html", {"form": form, "obj": obj, "s": s})


@perm_required("payroll")
def employee_detail(request, pk):
    e = get_object_or_404(Employee.objects.select_related("department", "designation", "project"), pk=pk)
    s = PayrollSettings.get()
    tax = P.annual_tax(e, s, detail=True)
    fy = current_fy()
    leave = []
    for code, label, ent in (("CASUAL", "Casual", s.casual_leave_days), ("SICK", "Sick", s.sick_leave_days),
                             ("EARNED", "Earned", s.earned_leave_days)):
        taken = e.leave_taken(code, dt.date(today().year, 1, 1), dt.date(today().year, 12, 31))
        leave.append({"label": label, "ent": ent, "taken": taken, "left": ent - taken})
    pf_total = e.payslips.filter(run__status__in=["POSTED", "PAID"]).aggregate(a=Sum("pf_employee"), b=Sum("pf_employer"), g=Sum("gratuity"))
    return render(request, "payroll/employee_detail.html", {
        "e": e, "tax": tax, "s": s, "leave": leave,
        "slips": e.payslips.select_related("run").order_by("-run__year", "-run__month")[:12],
        "advances": e.advances.all(), "leaves": e.leaves.all()[:10],
        "pf_own": pf_total["a"] or ZERO, "pf_org": pf_total["b"] or ZERO, "gratuity": pf_total["g"] or ZERO,
        "pf_er_month": e.basic_salary * s.pf_employer_percent / 100 if e.pf_member else ZERO})


@perm_required("payroll")
def advances(request):
    form = AdvanceForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            adv = form.save(commit=False)
            adv.save()
            P.give_advance(adv, request.user)
            messages.success(request, f"Advance of ৳{adv.amount:,.0f} paid to {adv.employee.name} (voucher {adv.voucher.number}).")
            return redirect("advances")
        except ValidationError as e:
            _err(request, e)
    rows = StaffAdvance.objects.select_related("employee", "voucher")
    return render(request, "payroll/advances.html", {"form": form, "rows": rows,
                                                     "outstanding": sum((a.balance for a in rows if a.status == "ACTIVE"), ZERO)})


@perm_required("payroll")
def leaves(request):
    form = LeaveForm(request.POST or None, initial={"start_date": today(), "end_date": today(), "days": 1})
    if request.method == "POST" and form.is_valid():
        lv = form.save(commit=False)
        lv.approved_by = request.user
        lv.save()
        messages.success(request, "Leave recorded.")
        return redirect("leaves")
    form.fields["employee"].queryset = Employee.objects.exclude(status__in=["RESIGNED", "TERMINATED", "RETIRED"])
    return render(request, "payroll/leaves.html", {"form": form, "rows": LeaveRecord.objects.select_related("employee")[:200]})


@perm_required("payroll")
def leave_delete(request, pk):
    if request.method == "POST":
        get_object_or_404(LeaveRecord, pk=pk).delete()
        messages.success(request, "Leave record removed.")
    return redirect("leaves")


@perm_required("payroll")
def runs(request):
    form = RunForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        r = form.save(commit=False)
        if PayrollRun.objects.filter(run_type=r.run_type, year=r.year, month=r.month, title=r.title).exists():
            messages.error(request, "A payroll for this period already exists.")
        else:
            r.created_by = request.user
            r.save()
            n = P.generate_payslips(r)
            messages.success(request, f"Payroll created with {n} payslips. Review, then approve & post.")
            return redirect("run_detail", r.pk)
    rows = PayrollRun.objects.select_related("journal_voucher", "payment_voucher")
    return render(request, "payroll/runs.html", {"form": form, "rows": rows})


@perm_required("payroll")
def run_detail(request, pk):
    run = get_object_or_404(PayrollRun, pk=pk)
    s = PayrollSettings.get()
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "regenerate":
                n = P.generate_payslips(run)
                messages.success(request, f"Payslips regenerated ({n}).")
            elif action == "save":
                if run.status != PayrollRun.DRAFT:
                    raise ValidationError("Posted payroll cannot be changed.")
                for ps in run.payslips.select_related("employee", "run"):
                    def g(name):
                        try:
                            return Decimal(request.POST.get(f"{name}_{ps.pk}") or 0)
                        except InvalidOperation:
                            return ZERO
                    ps.lwp_days, ps.arrear, ps.other_deduction = g("lwp"), g("arrear"), g("other")
                    ps.tax, ps.advance_recovery = g("tax"), g("adv")
                    if run.run_type == PayrollRun.BONUS:
                        ps.bonus = g("bonus")
                    ps.remarks = request.POST.get(f"remarks_{ps.pk}", "")[:200]
                    P.compute_payslip(ps, s)
                    ps.save()
                messages.success(request, "Changes saved and recalculated.")
            elif action == "post":
                d = request.POST.get("post_date")
                v = P.post_run(run, request.user, dt.date.fromisoformat(d) if d else None)
                messages.success(request, f"Payroll approved and posted to accounts ({v.number}).")
            elif action == "pay":
                acc = get_object_or_404(Account, pk=request.POST.get("account"))
                v = P.pay_run(run, request.user, acc, dt.date.fromisoformat(request.POST.get("pay_date")),
                              request.POST.get("reference", ""))
                messages.success(request, f"Salary payment recorded ({v.number}).")
            elif action == "delete" and run.status == PayrollRun.DRAFT:
                run.delete()
                messages.success(request, "Draft payroll deleted.")
                return redirect("runs")
        except (ValidationError, ValueError) as e:
            _err(request, e)
        return redirect("run_detail", pk)
    slips = run.payslips.select_related("employee", "project")
    money = Account.objects.filter(Q(is_cash=True) | Q(is_bank=True), is_group=False, active=True)
    import calendar
    last_day = dt.date(run.year, run.month, calendar.monthrange(run.year, run.month)[1])
    return render(request, "payroll/run_detail.html", {"run": run, "slips": slips, "tot": run.totals(), "money": money,
                                                       "last_day": last_day, "today": today()})


@perm_required("payroll")
def payslip(request, pk):
    ps = get_object_or_404(Payslip.objects.select_related("run", "employee__department", "project"), pk=pk)
    return render(request, "payroll/payslip.html", {"ps": ps, "slips": [ps]})


@perm_required("payroll")
def run_payslips(request, pk):
    run = get_object_or_404(PayrollRun, pk=pk)
    return render(request, "payroll/payslip.html", {"slips": run.payslips.select_related("run", "employee__department", "project"),
                                                    "run": run})


@perm_required("payroll")
def bank_advice(request, pk):
    run = get_object_or_404(PayrollRun, pk=pk)
    slips = run.payslips.select_related("employee")
    groups = {}
    for p in slips:
        groups.setdefault(p.employee.get_payment_method_display(), []).append(p)
    if request.GET.get("export") == "xlsx":
        rows = [[i + 1, p.employee.employee_id, p.employee.name, p.employee.bank_name, p.employee.bank_branch,
                 p.employee.bank_account_no, p.net_pay] for i, p in enumerate(slips) if p.employee.payment_method == "BANK"]
        return xlsx_response("Bank advice", str(run), ["SL", "ID", "Name", "Bank", "Branch", "Account no", "Amount"], rows,
                             f"bank_advice_{run.year}_{run.month}", (7,))
    return render(request, "payroll/bank_advice.html", {"run": run, "groups": groups, "tot": run.totals()})


@perm_required("payroll")
def register(request, pk):
    run = get_object_or_404(PayrollRun, pk=pk)
    slips = run.payslips.select_related("employee", "project")
    if request.GET.get("export") == "xlsx":
        rows = [[p.employee.employee_id, p.employee.name, p.designation, p.project.code if p.project else "Core", p.basic,
                 p.house_rent, p.medical, p.conveyance, p.other_allowance, p.arrear, p.bonus, p.lwp_deduction, p.gross,
                 p.pf_employee, p.tax, p.advance_recovery, p.other_deduction, p.net_pay, p.pf_employer, p.gratuity] for p in slips]
        t = run.totals()
        rows.append({"bold": True, "cells": ["", "TOTAL", "", "", t["basic"], "", "", "", "", "", t["bonus"], t["lwp_deduction"],
                                             t["gross"], t["pf_employee"], t["tax"], t["advance_recovery"], t["other_deduction"],
                                             t["net_pay"], t["pf_employer"], t["gratuity"]]})
        return xlsx_response("Salary register", str(run),
                             ["ID", "Name", "Designation", "Project", "Basic", "House rent", "Medical", "Conveyance", "Other",
                              "Arrear", "Bonus", "LWP ded.", "Gross", "PF (emp)", "Tax", "Advance", "Other ded.", "Net pay",
                              "PF (org)", "Gratuity"], rows, f"salary_register_{run.year}_{run.month}", tuple(range(5, 21)))
    return redirect("run_detail", pk)


@perm_required("payroll")
def pf_statement(request):
    fys = fy_list()
    year = int(request.GET.get("fy") or fys[0].start.year)
    fy = fy_for_date(dt.date(year, fys[0].start.month, 1))
    rows = []
    for e in Employee.objects.filter(pf_member=True):
        q = e.payslips.filter(run__status__in=["POSTED", "PAID"])
        before = q.filter(Q(run__year__lt=fy.start.year) | Q(run__year=fy.start.year, run__month__lt=fy.start.month)) \
            .aggregate(a=Sum("pf_employee"), b=Sum("pf_employer"))
        during = q.filter(Q(run__year=fy.start.year, run__month__gte=fy.start.month) | Q(run__year=fy.end.year, run__month__lte=fy.end.month)) \
            .aggregate(a=Sum("pf_employee"), b=Sum("pf_employer"))
        op = (before["a"] or ZERO) + (before["b"] or ZERO)
        own, org = during["a"] or ZERO, during["b"] or ZERO
        if op or own or org:
            rows.append({"e": e, "opening": op, "own": own, "org": org, "closing": op + own + org})
    tot = {k: sum((r[k] for r in rows), ZERO) for k in ("opening", "own", "org", "closing")}
    if request.GET.get("export") == "xlsx":
        out = [[r["e"].employee_id, r["e"].name, r["opening"], r["own"], r["org"], r["closing"]] for r in rows]
        out.append({"bold": True, "cells": ["", "TOTAL", tot["opening"], tot["own"], tot["org"], tot["closing"]]})
        return xlsx_response("Provident fund statement", f"FY {fy.label}", ["ID", "Name", "Opening", "Own contribution",
                             "Organisation contribution", "Closing"], out, "pf_statement", (3, 4, 5, 6))
    return render(request, "payroll/pf_statement.html", {"rows": rows, "tot": tot, "fy": fy, "fys": fys, "year": year})


@perm_required("payroll")
def tax_report(request):
    fys = fy_list()
    year = int(request.GET.get("fy") or fys[0].start.year)
    fy = fy_for_date(dt.date(year, fys[0].start.month, 1))
    s = PayrollSettings.get()
    rows = []
    for e in Employee.objects.exclude(status__in=["RESIGNED", "TERMINATED", "RETIRED"]):
        q = e.payslips.filter(run__status__in=["POSTED", "PAID"]).filter(
            Q(run__year=fy.start.year, run__month__gte=fy.start.month) | Q(run__year=fy.end.year, run__month__lte=fy.end.month))
        agg = q.aggregate(t=Sum("tax"), g=Sum("gross"))
        proj = P.annual_tax(e, s)
        rows.append({"e": e, "projected": proj, "deducted": agg["t"] or ZERO, "gross": agg["g"] or ZERO,
                     "remaining": proj - (agg["t"] or ZERO)})
    tot = {k: sum((r[k] for r in rows), ZERO) for k in ("projected", "deducted", "gross", "remaining")}
    if request.GET.get("export") == "xlsx":
        out = [[r["e"].employee_id, r["e"].name, r["e"].tin, r["gross"], r["projected"], r["deducted"], r["remaining"]] for r in rows]
        return xlsx_response("Salary TDS report (Section 86)", f"FY {fy.label}", ["ID", "Name", "e-TIN", "Gross paid",
                             "Projected annual tax", "TDS deducted", "Remaining"], out, "tds_report", (4, 5, 6, 7))
    return render(request, "payroll/tax_report.html", {"rows": rows, "tot": tot, "fy": fy, "fys": fys, "year": year,
                                                       "slabs": TaxSlab.objects.all(), "s": s})


@perm_required("payroll")
def pay_settings(request):
    s = PayrollSettings.get()
    form = PaySettingsForm(request.POST or None, instance=s, prefix="s")
    fs = TaxSlabFormSet(request.POST or None, queryset=TaxSlab.objects.all(), prefix="t")
    dform = DepartmentForm(prefix="d")
    gform = DesignationForm(prefix="g")
    if request.method == "POST":
        if "add_dept" in request.POST:
            dform = DepartmentForm(request.POST, prefix="d")
            if dform.is_valid():
                dform.save()
                messages.success(request, "Department added.")
            return redirect("pay_settings")
        if "add_desig" in request.POST:
            gform = DesignationForm(request.POST, prefix="g")
            if gform.is_valid():
                gform.save()
                messages.success(request, "Designation added.")
            return redirect("pay_settings")
        if form.is_valid() and fs.is_valid():
            form.save()
            fs.save()
            messages.success(request, "Payroll settings saved.")
            return redirect("pay_settings")
    return render(request, "payroll/settings.html", {"form": form, "fs": fs, "dform": dform, "gform": gform,
                                                     "depts": Department.objects.annotate(n=Count("employee")),
                                                     "desigs": Designation.objects.annotate(n=Count("employee"))})
