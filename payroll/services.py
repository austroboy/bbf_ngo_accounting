"""Payroll calculations (Bangladesh): PF, income-tax TDS (Income Tax Act 2023),
festival bonus, gratuity provision, leave-without-pay, staff-advance recovery,
and automatic posting to the accounts."""
import calendar
import datetime as dt
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from accounting.models import Account, Voucher
from accounting.services import create_voucher

from .models import ZERO, Employee, LeaveRecord, PayrollRun, PayrollSettings, Payslip, StaffAdvance, TaxSlab

ACC = {
    "salary": "5210", "pf_employer": "5220", "bonus": "5230", "gratuity_exp": "5240",
    "salary_payable": "2110", "pf_payable": "2120", "tds_payable": "2130", "gratuity_prov": "2180",
    "staff_advance": "1140", "misc_income": "4250",
}


def acc(key):
    try:
        return Account.objects.get(code=ACC[key])
    except Account.DoesNotExist:
        raise ValidationError(f"System account {ACC[key]} ({key}) is missing from the chart of accounts.")


def r0(v):
    return Decimal(v).quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def threshold_for(emp, s):
    return {
        "GENERAL": s.threshold_general, "FEMALE_SENIOR": s.threshold_female_senior,
        "DISABLED": s.threshold_disabled, "FREEDOM_FIGHTER": s.threshold_freedom_fighter,
    }.get(emp.tax_category, s.threshold_general)


def annual_tax(emp, s=None, detail=False):
    """Projected annual tax on salary income (12 months + festival bonuses)."""
    s = s or PayrollSettings.get()
    monthly = emp.gross
    bonus = emp.basic_salary * s.festival_bonus_percent / 100 * s.festival_bonuses_per_year if emp.bonus_eligible else ZERO
    pf_er = emp.basic_salary * s.pf_employer_percent / 100 * 12 if emp.pf_member else ZERO
    total_income = monthly * 12 + bonus + pf_er
    exemption = min(total_income * s.salary_exempt_fraction / 100, s.salary_exempt_cap)
    taxable = max(total_income - exemption, ZERO)
    threshold = threshold_for(emp, s)
    steps, tax = [], ZERO
    if emp.tax_category != "EXEMPT" and s.tax_enabled and taxable > threshold:
        remaining = taxable - threshold
        steps.append((f"First {threshold:,.0f}", threshold, Decimal(0), ZERO))
        for slab in TaxSlab.objects.all():
            if remaining <= 0:
                break
            part = remaining if slab.slab_amount is None else min(remaining, slab.slab_amount)
            t = part * slab.rate / 100
            steps.append((f"{'Next ' + format(slab.slab_amount, ',.0f') if slab.slab_amount else 'Rest'}", part, slab.rate, t))
            tax += t
            remaining -= part
    rebate = ZERO
    if tax > 0 and emp.annual_investment:
        rebate = min(emp.annual_investment * s.rebate_percent_of_investment / 100,
                     taxable * s.rebate_percent_of_income / 100, s.rebate_max)
    net = max(tax - rebate, ZERO)
    if tax > 0 and net < s.minimum_tax:
        net = s.minimum_tax
    net = r0(net)
    if detail:
        return {"monthly_gross": monthly, "bonus": bonus, "pf_employer": pf_er, "total_income": total_income,
                "exemption": exemption, "taxable": taxable, "threshold": threshold, "steps": steps,
                "gross_tax": tax, "rebate": rebate, "net_tax": net, "monthly_tds": r0(net / 12)}
    return net


def _month_bounds(year, month):
    start = dt.date(year, month, 1)
    end = dt.date(year, month, calendar.monthrange(year, month)[1])
    return start, end


def _pf_eligible(emp, s, on):
    if not emp.pf_member:
        return False
    if s.pf_after_confirmation:
        return emp.status == "ACTIVE" and (emp.confirmation_date is None or emp.confirmation_date <= on)
    return True


def compute_payslip(ps, s=None):
    """Recalculate a payslip's derived figures from its inputs."""
    s = s or PayrollSettings.get()
    emp, run = ps.employee, ps.run
    _, end = _month_bounds(run.year, run.month)
    if run.run_type == PayrollRun.BONUS:
        ps.lwp_deduction = ps.pf_employee = ps.pf_employer = ps.gratuity = ZERO
        ps.gross = r0(ps.bonus + ps.arrear)
        ps.tax = ps.tax or ZERO
    else:
        earnings = ps.basic + ps.house_rent + ps.medical + ps.conveyance + ps.other_allowance
        ps.lwp_deduction = r0(earnings / s.days_basis * ps.lwp_days) if ps.lwp_days else ZERO
        ps.gross = r0(earnings + ps.arrear - ps.lwp_deduction)
        if _pf_eligible(emp, s, end):
            ps.pf_employee = r0(ps.basic * s.pf_employee_percent / 100)
            ps.pf_employer = r0(ps.basic * s.pf_employer_percent / 100)
        else:
            ps.pf_employee = ps.pf_employer = ZERO
        if s.gratuity_enabled and emp.employment_type == "PERMANENT" and emp.service_months(end) >= s.gratuity_min_service_months:
            ps.gratuity = r0(ps.basic * s.gratuity_months_per_year / 12)
        else:
            ps.gratuity = ZERO
    ps.total_deduction = ps.pf_employee + ps.tax + ps.advance_recovery + ps.other_deduction
    ps.net_pay = ps.gross - ps.total_deduction
    if ps.net_pay < 0:
        raise ValidationError(f"Net pay for {emp.name} would be negative. Reduce deductions.")
    return ps


@transaction.atomic
def generate_payslips(run):
    if run.status != PayrollRun.DRAFT:
        raise ValidationError("Payslips can only be regenerated while the run is a draft.")
    s = PayrollSettings.get()
    start, end = _month_bounds(run.year, run.month)
    run.payslips.all().delete()
    emps = Employee.objects.filter(joining_date__lte=end).exclude(status__in=["RESIGNED", "TERMINATED", "RETIRED"])
    count = 0
    for emp in emps.select_related("designation", "project"):
        ps = Payslip(run=run, employee=emp, project=emp.project, designation=str(emp.designation or ""))
        if run.run_type == PayrollRun.BONUS:
            if not emp.bonus_eligible:
                continue
            ps.basic = emp.basic_salary
            ps.bonus = r0(emp.basic_salary * s.festival_bonus_percent / 100)
            # pro-rate for staff with less than a year of service
            months = emp.service_months(end)
            if months < 12:
                ps.bonus = r0(ps.bonus * max(months, 0) / 12)
                ps.remarks = f"Pro-rated: {max(months, 0)} months of service"
            if ps.bonus <= 0:
                continue
        else:
            ps.basic, ps.house_rent = emp.basic_salary, emp.house_rent
            ps.medical, ps.conveyance, ps.other_allowance = emp.medical_allowance, emp.conveyance_allowance, emp.other_allowance
            # pro-rate for joiners within the month
            if emp.joining_date > start:
                days = (end - emp.joining_date).days + 1
                f = Decimal(days) / Decimal(end.day)
                for fld in ("basic", "house_rent", "medical", "conveyance", "other_allowance"):
                    setattr(ps, fld, r0(getattr(ps, fld) * f))
                ps.remarks = f"Joined {emp.joining_date:%d %b} — {days} days pro-rated"
            lwp = LeaveRecord.objects.filter(employee=emp, leave_type="LWP", start_date__gte=start,
                                             start_date__lte=end).aggregate(d=Sum("days"))["d"] or ZERO
            ps.lwp_days = lwp
            ps.tax = Decimal(annual_tax(emp, s)) / 12
            ps.tax = r0(ps.tax)
            ps.advance_recovery = sum((min(a.monthly_installment, a.balance) for a in
                                       emp.advances.filter(status="ACTIVE", date__lte=end)), ZERO)
        compute_payslip(ps, s)
        ps.save()
        count += 1
    return count


@transaction.atomic
def post_run(run, user, post_date=None):
    """Approve the payroll: create the salary journal voucher (accrual) and recover advances."""
    if run.status != PayrollRun.DRAFT:
        raise ValidationError("This payroll has already been posted.")
    slips = list(run.payslips.select_related("employee", "project"))
    if not slips:
        raise ValidationError("No payslips to post. Generate payslips first.")
    _, end = _month_bounds(run.year, run.month)
    post_date = post_date or end
    by_proj = defaultdict(lambda: defaultdict(lambda: ZERO))
    tot = defaultdict(lambda: ZERO)
    for p in slips:
        k = p.project
        by_proj[k]["gross"] += p.gross
        by_proj[k]["pf_er"] += p.pf_employer
        by_proj[k]["grat"] += p.gratuity
        for f in ("pf_employee", "pf_employer", "tax", "advance_recovery", "other_deduction", "net_pay", "gratuity"):
            tot[f] += getattr(p, f)
    lines = []
    exp_acc = acc("bonus") if run.run_type == PayrollRun.BONUS else acc("salary")
    for proj, v in by_proj.items():
        fund = Voucher.RESTRICTED if proj else Voucher.UNRESTRICTED
        label = proj.code if proj else "Core"
        lines.append({"account": exp_acc, "debit": v["gross"], "project": proj, "fund_type": fund, "description": f"{run.get_run_type_display()} – {label}"})
        if v["pf_er"]:
            lines.append({"account": acc("pf_employer"), "debit": v["pf_er"], "project": proj, "fund_type": fund, "description": f"Employer PF – {label}"})
        if v["grat"]:
            lines.append({"account": acc("gratuity_exp"), "debit": v["grat"], "project": proj, "fund_type": fund, "description": f"Gratuity provision – {label}"})
    if tot["pf_employee"] + tot["pf_employer"]:
        lines.append({"account": acc("pf_payable"), "credit": tot["pf_employee"] + tot["pf_employer"], "project": None, "description": "PF (employee + employer)"})
    if tot["tax"]:
        lines.append({"account": acc("tds_payable"), "credit": tot["tax"], "project": None, "description": "Income tax deducted at source"})
    if tot["advance_recovery"]:
        lines.append({"account": acc("staff_advance"), "credit": tot["advance_recovery"], "project": None, "description": "Advance recovery"})
    if tot["other_deduction"]:
        lines.append({"account": acc("misc_income"), "credit": tot["other_deduction"], "project": None, "description": "Other salary deductions"})
    if tot["gratuity"]:
        lines.append({"account": acc("gratuity_prov"), "credit": tot["gratuity"], "project": None, "description": "Gratuity provision"})
    lines.append({"account": acc("salary_payable"), "credit": tot["net_pay"], "project": None, "description": "Net pay payable"})
    for l in lines:
        l.setdefault("fund_type", Voucher.UNRESTRICTED)
    v = create_voucher(vtype=Voucher.JOURNAL, date=post_date, lines=lines, user=user, source="PAYROLL",
                       narration=f"{run} — payroll accrual for {len(slips)} staff", auto_approve=True)
    # advance recovery bookkeeping
    for p in slips:
        remaining = p.advance_recovery
        for a in p.employee.advances.filter(status="ACTIVE").order_by("date"):
            if remaining <= 0:
                break
            take = min(remaining, a.balance)
            a.recovered += take
            remaining -= take
            if a.balance <= 0:
                a.status = "CLOSED"
            a.save()
    run.journal_voucher, run.status = v, PayrollRun.POSTED
    run.posted_by, run.posted_at = user, timezone.now()
    run.save()
    return v


@transaction.atomic
def pay_run(run, user, account, pay_date, reference=""):
    if run.status != PayrollRun.POSTED:
        raise ValidationError("Post (approve) the payroll before paying it.")
    total = run.totals()["net_pay"]
    v = create_voucher(vtype=Voucher.PAYMENT, date=pay_date, user=user, source="PAYROLL", auto_approve=True,
                       payment_mode="CASH" if account.is_cash else "BANK", reference=reference,
                       party="Staff (salary disbursement)", narration=f"Salary disbursement — {run}",
                       lines=[{"account": acc("salary_payable"), "debit": total, "project": None, "fund_type": Voucher.UNRESTRICTED},
                              {"account": account, "credit": total, "project": None, "fund_type": Voucher.UNRESTRICTED}])
    run.payment_voucher, run.paid_from, run.payment_date, run.status = v, account, pay_date, PayrollRun.PAID
    run.save()
    return v


@transaction.atomic
def give_advance(adv, user):
    v = create_voucher(vtype=Voucher.PAYMENT, date=adv.date, user=user, source="ADVANCE", auto_approve=True,
                       payment_mode="CASH" if adv.paid_from.is_cash else "BANK", party=adv.employee.name,
                       narration=f"Staff advance to {adv.employee.name}: {adv.purpose}",
                       lines=[{"account": acc("staff_advance"), "debit": adv.amount, "project": None, "fund_type": Voucher.UNRESTRICTED},
                              {"account": adv.paid_from, "credit": adv.amount, "project": None, "fund_type": Voucher.UNRESTRICTED}])
    adv.voucher = v
    adv.save()
    return v
