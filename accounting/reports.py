"""Financial report views. Every report supports ?export=xlsx and a print layout."""
import datetime as dt
from io import BytesIO

from django.db.models import Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render

from core.fiscal import date_range, fy_for_date, fy_list, parse_date, today
from core.models import Organization
from core.permissions import perm_required

from . import services as S
from .models import ZERO, Account, Donor, JournalLine, Project, Voucher


def xlsx_response(title, subtitle, headers, rows, filename, money_cols=()):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    wb = Workbook()
    ws = wb.active
    import re
    ws.title = re.sub(r"[\\/*?:\[\]]", " ", title)[:30]
    org = Organization.get()
    ws.append([org.name])
    ws.append([title])
    ws.append([subtitle])
    ws.append([])
    ws["A1"].font = Font(bold=True, size=14, color="7A3E22")
    ws["A2"].font = Font(bold=True, size=12)
    ws["A3"].font = Font(italic=True, color="7A6A5E")
    ws.append(headers)
    hdr_fill = PatternFill("solid", fgColor="F3E6D8")
    thin = Side(style="thin", color="E2D3C3")
    for c in ws[5]:
        c.font = Font(bold=True)
        c.fill = hdr_fill
        c.border = Border(bottom=thin)
    for r in rows:
        bold = False
        if isinstance(r, dict):
            bold, r = r.get("bold"), r["cells"]
        ws.append([float(x) if hasattr(x, "quantize") else x for x in r])
        if bold:
            for c in ws[ws.max_row]:
                c.font = Font(bold=True)
    for col in money_cols:
        for row in ws.iter_rows(min_row=6, min_col=col, max_col=col):
            for c in row:
                c.number_format = '#,##,##0.00;(#,##,##0.00);"-"'
                c.alignment = Alignment(horizontal="right")
    for i, _ in enumerate(headers, 1):
        letter = ws.cell(row=5, column=i).column_letter
        ws.column_dimensions[letter].width = 16 if i in money_cols else 34 if i == 2 else 18
    buf = BytesIO()
    wb.save(buf)
    resp = HttpResponse(buf.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="{filename}.xlsx"'
    return resp


def _ctx(request, **kw):
    d_from, d_to = date_range(request)
    base = {"d_from": d_from, "d_to": d_to, "fys": fy_list(), "projects": Project.objects.all(),
            "donors": Donor.objects.all(), "sel_project": request.GET.get("project", ""),
            "sel_donor": request.GET.get("donor", ""), "sel_fund": request.GET.get("fund", "")}
    base.update(kw)
    return base


def _proj(request):
    p = request.GET.get("project")
    return Project.objects.filter(pk=p).first() if p else None


def _donor(request):
    d = request.GET.get("donor")
    return Donor.objects.filter(pk=d).first() if d else None


def period(d_from, d_to):
    return f"For the period {d_from:%d %B %Y} to {d_to:%d %B %Y}"


@perm_required("reports")
def index(request):
    return render(request, "reports/index.html")


@perm_required("reports")
def journal(request):
    ctx = _ctx(request)
    vs = (Voucher.objects.filter(status=Voucher.APPROVED, date__gte=ctx["d_from"], date__lte=ctx["d_to"])
          .prefetch_related("lines__account", "lines__project").select_related("created_by").order_by("date", "id"))
    if _proj(request):
        vs = vs.filter(lines__project=_proj(request)).distinct()
    if request.GET.get("type"):
        vs = vs.filter(type=request.GET["type"])
    td = JournalLine.objects.filter(voucher__in=vs).aggregate(d=Sum("debit"), c=Sum("credit"))
    if request.GET.get("export") == "xlsx":
        rows = []
        for v in vs:
            for l in v.lines.all():
                rows.append([v.date.isoformat(), v.number, f"{l.account.code} {l.account.name}", l.description or v.narration,
                             l.project.code if l.project else "", l.debit or None, l.credit or None])
        rows.append({"bold": True, "cells": ["", "", "TOTAL", "", "", td["d"] or 0, td["c"] or 0]})
        return xlsx_response("Journal (Day Book)", period(ctx["d_from"], ctx["d_to"]),
                             ["Date", "Voucher", "Account", "Particulars", "Project", "Debit", "Credit"], rows, "journal", (6, 7))
    ctx.update(vouchers=vs, total_d=td["d"] or ZERO, total_c=td["c"] or ZERO, types=Voucher.TYPES, title="Journal (Day Book)")
    return render(request, "reports/journal.html", ctx)


@perm_required("reports")
def ledger(request, pk=None):
    pk = pk or request.GET.get("account")
    ctx = _ctx(request, accounts=Account.objects.filter(is_group=False).select_related("parent"))
    if pk:
        acc = get_object_or_404(Account, pk=pk)
        data = S.ledger(acc, ctx["d_from"], ctx["d_to"], _proj(request))
        ctx.update(acc=acc, data=data)
        if request.GET.get("export") == "xlsx":
            rows = [["", "", "Opening balance", "", "", "", data["opening"]]]
            for r in data["rows"]:
                l = r["line"]
                rows.append([l.voucher.date.isoformat(), l.voucher.number, l.description or l.voucher.narration, r["contra"],
                             l.debit or None, l.credit or None, r["balance"]])
            rows.append({"bold": True, "cells": ["", "", "Closing balance", "", data["total_dr"], data["total_cr"], data["closing"]]})
            return xlsx_response(f"Ledger: {acc.code} {acc.name}", period(ctx["d_from"], ctx["d_to"]),
                                 ["Date", "Voucher", "Particulars", "Contra account", "Debit", "Credit", "Balance (Dr+/Cr-)"],
                                 rows, f"ledger_{acc.code}", (5, 6, 7))
    ctx["title"] = "General Ledger"
    return render(request, "reports/ledger.html", ctx)


@perm_required("reports")
def cash_book(request, kind="cash"):
    ctx = _ctx(request)
    accs = Account.objects.filter(is_group=False, **({"is_cash": True} if kind == "cash" else {"is_bank": True}))
    books = [(a, S.ledger(a, ctx["d_from"], ctx["d_to"])) for a in accs]
    books = [b for b in books if b[1]["rows"] or b[1]["opening"]]
    if request.GET.get("export") == "xlsx":
        rows = []
        for a, data in books:
            rows.append({"bold": True, "cells": [a.name, "", "Opening balance", "", "", "", data["opening"]]})
            for r in data["rows"]:
                l = r["line"]
                rows.append([l.voucher.date.isoformat(), l.voucher.number, l.voucher.narration or l.description, r["contra"],
                             l.debit or None, l.credit or None, r["balance"]])
            rows.append({"bold": True, "cells": ["", "", "Closing balance", "", data["total_dr"], data["total_cr"], data["closing"]]})
            rows.append([])
        return xlsx_response(f"{kind.title()} Book", period(ctx["d_from"], ctx["d_to"]),
                             ["Date", "Voucher", "Particulars", "Account", "Receipt (Dr)", "Payment (Cr)", "Balance"],
                             rows, f"{kind}_book", (5, 6, 7))
    ctx.update(books=books, kind=kind, title=f"{kind.title()} Book")
    return render(request, "reports/cash_book.html", ctx)


@perm_required("reports")
def trial_balance(request):
    ctx = _ctx(request)
    rows, tot = S.trial_balance(ctx["d_from"], ctx["d_to"])
    if request.GET.get("export") == "xlsx":
        out = [[r["account"].code, r["account"].name, r["account"].get_type_display(), r["op_dr"] or None, r["op_cr"] or None,
                r["dr"] or None, r["cr"] or None, r["cl_dr"] or None, r["cl_cr"] or None] for r in rows]
        out.append({"bold": True, "cells": ["", "TOTAL", "", tot.get("op_dr"), tot.get("op_cr"), tot.get("dr"), tot.get("cr"),
                                            tot.get("cl_dr"), tot.get("cl_cr")]})
        return xlsx_response("Trial Balance", period(ctx["d_from"], ctx["d_to"]),
                             ["Code", "Account", "Type", "Opening Dr", "Opening Cr", "Period Dr", "Period Cr", "Closing Dr", "Closing Cr"],
                             out, "trial_balance", (4, 5, 6, 7, 8, 9))
    ctx.update(rows=rows, tot=tot, balanced=tot.get("cl_dr", 0) == tot.get("cl_cr", 0), title="Trial Balance")
    return render(request, "reports/trial_balance.html", ctx)


@perm_required("reports")
def income_expenditure(request):
    ctx = _ctx(request)
    data = S.income_expenditure(ctx["d_from"], ctx["d_to"], _proj(request), _donor(request))
    # comparative: same period previous year
    try:
        pf, pt = ctx["d_from"].replace(year=ctx["d_from"].year - 1), ctx["d_to"].replace(year=ctx["d_to"].year - 1)
    except ValueError:
        pf, pt = ctx["d_from"] - dt.timedelta(days=365), ctx["d_to"] - dt.timedelta(days=365)
    prev = S.income_expenditure(pf, pt, _proj(request), _donor(request))
    prev_map = {}
    for sec in ("income", "expense"):
        for g in prev[sec].values():
            for r in g["rows"]:
                prev_map[r["account"].id] = r["T"]
    if request.GET.get("export") == "xlsx":
        out = []
        for label, sec, tkey in (("INCOME", "income", "income_total"), ("EXPENDITURE", "expense", "expense_total")):
            out.append({"bold": True, "cells": [label]})
            for g, gd in data[sec].items():
                out.append({"bold": True, "cells": ["", g.name if g else "Other", gd["U"], gd["R"], gd["T"]]})
                for r in gd["rows"]:
                    out.append([r["account"].code, "    " + r["account"].name, r["U"], r["R"], r["T"], prev_map.get(r["account"].id)])
            t = data[tkey]
            out.append({"bold": True, "cells": ["", f"Total {label.lower()}", t["U"], t["R"], t["T"]]})
            out.append([])
        s = data["surplus"]
        out.append({"bold": True, "cells": ["", "Surplus / (Deficit) for the period", s["U"], s["R"], s["T"], prev["surplus"]["T"]]})
        return xlsx_response("Statement of Income & Expenditure", period(ctx["d_from"], ctx["d_to"]),
                             ["Code", "Particulars", "Unrestricted", "Restricted", "Total", "Previous year"], out,
                             "income_expenditure", (3, 4, 5, 6))
    ctx.update(data=data, prev=prev, prev_map=prev_map, title="Statement of Income & Expenditure")
    return render(request, "reports/income_expenditure.html", ctx)


@perm_required("reports")
def balance_sheet(request):
    as_of = parse_date(request.GET.get("to"), today())
    data = S.balance_sheet(as_of)
    prev_date = fy_for_date(as_of).start - dt.timedelta(days=1)
    prev = S.balance_sheet(prev_date)
    if request.GET.get("export") == "xlsx":
        out = [{"bold": True, "cells": ["ASSETS"]}]
        for g, gd in data["assets"].items():
            out.append({"bold": True, "cells": ["", g.name if g else "Other", "", gd["total"]]})
            for a, amt in gd["rows"]:
                out.append([a.code, "    " + a.name, amt, ""])
        out.append({"bold": True, "cells": ["", "TOTAL ASSETS", "", data["total_assets"]]})
        out.append([])
        out.append({"bold": True, "cells": ["LIABILITIES"]})
        for g, gd in data["liabilities"].items():
            out.append({"bold": True, "cells": ["", g.name if g else "Other", "", gd["total"]]})
            for a, amt in gd["rows"]:
                out.append([a.code, "    " + a.name, amt, ""])
        out.append({"bold": True, "cells": ["", "Total liabilities", "", data["total_liabilities"]]})
        out.append({"bold": True, "cells": ["FUND BALANCES"]})
        for a, amt in data["capital_funds"]:
            out.append([a.code, "    " + a.name, amt, ""])
        out.append(["", "    Unrestricted fund – accumulated surplus", data["unrestricted_surplus"], ""])
        for p, amt in data["restricted"]:
            out.append(["", "    Restricted fund – " + (p.name if p else "other"), amt, ""])
        out.append({"bold": True, "cells": ["", "Total fund balances", "", data["total_funds"]]})
        out.append({"bold": True, "cells": ["", "TOTAL LIABILITIES & FUNDS", "", data["total_liab_funds"]]})
        return xlsx_response("Statement of Financial Position (Balance Sheet)", f"As at {as_of:%d %B %Y}",
                             ["Code", "Particulars", "Amount", "Total"], out, "balance_sheet", (3, 4))
    return render(request, "reports/balance_sheet.html", {"data": data, "prev": prev, "as_of": as_of, "prev_date": prev_date,
                                                           "title": "Statement of Financial Position", "d_to": as_of, "fys": fy_list()})


@perm_required("reports")
def receipts_payments(request):
    ctx = _ctx(request)
    data = S.receipts_payments(ctx["d_from"], ctx["d_to"])
    if request.GET.get("export") == "xlsx":
        out = [{"bold": True, "cells": ["RECEIPTS"]}, {"bold": True, "cells": ["", "Opening balance"]}]
        for a, b in data["opening"]:
            out.append(["", "    " + a.name, b])
        for g, gd in data["receipts"].items():
            out.append({"bold": True, "cells": ["", g.name if g else "Other", gd["total"]]})
            for a, amt in gd["rows"]:
                out.append([a.code, "    " + a.name, amt])
        out.append({"bold": True, "cells": ["", "TOTAL", data["left_total"]]})
        out.append([])
        out.append({"bold": True, "cells": ["PAYMENTS"]})
        for g, gd in data["payments"].items():
            out.append({"bold": True, "cells": ["", g.name if g else "Other", gd["total"]]})
            for a, amt in gd["rows"]:
                out.append([a.code, "    " + a.name, amt])
        out.append({"bold": True, "cells": ["", "Closing balance"]})
        for a, b in data["closing"]:
            out.append(["", "    " + a.name, b])
        out.append({"bold": True, "cells": ["", "TOTAL", data["right_total"]]})
        return xlsx_response("Receipts & Payments Account", period(ctx["d_from"], ctx["d_to"]),
                             ["Code", "Particulars", "Amount"], out, "receipts_payments", (3,))
    ctx.update(data=data, title="Receipts & Payments Account")
    return render(request, "reports/receipts_payments.html", ctx)


@perm_required("reports")
def project_statement(request):
    ctx = _ctx(request)
    rows = []
    for p in Project.objects.select_related("donor"):
        base = S.approved_lines().filter(project=p)
        def agg(qs, t):
            s = qs.filter(account__type=t).aggregate(d=Sum("debit"), c=Sum("credit"))
            return S.natural(t, s["d"] or ZERO, s["c"] or ZERO)
        op_inc = agg(base.filter(voucher__date__lt=ctx["d_from"]), Account.INCOME)
        op_exp = agg(base.filter(voucher__date__lt=ctx["d_from"]), Account.EXPENSE)
        per = base.filter(voucher__date__gte=ctx["d_from"], voucher__date__lte=ctx["d_to"])
        inc, exp = agg(per, Account.INCOME), agg(per, Account.EXPENSE)
        if not (op_inc or op_exp or inc or exp):
            continue
        opening = op_inc - op_exp
        rows.append({"p": p, "opening": opening, "income": inc, "expense": exp, "closing": opening + inc - exp,
                     "ltd_exp": op_exp + exp, "util": round(float(op_exp + exp) / float(p.total_budget) * 100, 1) if p.total_budget else 0})
    tot = {k: sum((r[k] for r in rows), ZERO) for k in ("opening", "income", "expense", "closing")}
    detail = None
    if _proj(request):
        detail = S.income_expenditure(ctx["d_from"], ctx["d_to"], _proj(request))
    if request.GET.get("export") == "xlsx":
        out = [[r["p"].code, r["p"].name, r["p"].donor.name if r["p"].donor else "", r["p"].total_budget, r["opening"],
                r["income"], r["expense"], r["closing"], r["util"]] for r in rows]
        out.append({"bold": True, "cells": ["", "TOTAL", "", "", tot["opening"], tot["income"], tot["expense"], tot["closing"]]})
        return xlsx_response("Project-wise Fund Statement", period(ctx["d_from"], ctx["d_to"]),
                             ["Code", "Project", "Donor", "Budget", "Opening fund", "Received", "Spent", "Closing fund", "Utilisation %"],
                             out, "project_statement", (4, 5, 6, 7, 8))
    ctx.update(rows=rows, tot=tot, detail=detail, title="Project-wise Fund Statement")
    return render(request, "reports/project_statement.html", ctx)


@perm_required("reports")
def donor_statement(request):
    ctx = _ctx(request)
    rows = []
    for d in Donor.objects.all():
        per = S.approved_lines().filter(voucher__date__gte=ctx["d_from"], voucher__date__lte=ctx["d_to"])
        per = per.filter(Q(voucher__donor=d) | Q(project__donor=d))
        inc = per.filter(account__type=Account.INCOME).aggregate(x=Sum("credit"), y=Sum("debit"))
        exp = per.filter(account__type=Account.EXPENSE).aggregate(x=Sum("debit"), y=Sum("credit"))
        i = (inc["x"] or ZERO) - (inc["y"] or ZERO)
        e = (exp["x"] or ZERO) - (exp["y"] or ZERO)
        if i or e:
            rows.append({"d": d, "income": i, "expense": e, "balance": i - e, "projects": d.projects.count()})
    rows.sort(key=lambda r: -r["income"])
    tot = {k: sum((r[k] for r in rows), ZERO) for k in ("income", "expense", "balance")}
    receipts = None
    if _donor(request):
        receipts = (Voucher.objects.filter(status=Voucher.APPROVED, date__gte=ctx["d_from"], date__lte=ctx["d_to"],
                                           lines__account__type=Account.INCOME)
                    .filter(Q(donor=_donor(request)) | Q(project__donor=_donor(request))).distinct().select_related("project"))
    if request.GET.get("export") == "xlsx":
        out = [[r["d"].name, r["d"].get_type_display(), r["projects"], r["income"], r["expense"], r["balance"]] for r in rows]
        out.append({"bold": True, "cells": ["TOTAL", "", "", tot["income"], tot["expense"], tot["balance"]]})
        return xlsx_response("Donor-wise Statement", period(ctx["d_from"], ctx["d_to"]),
                             ["Donor", "Type", "Projects", "Grant received", "Utilised", "Unspent"], out, "donor_statement", (4, 5, 6))
    ctx.update(rows=rows, tot=tot, receipts=receipts, title="Donor-wise Statement")
    return render(request, "reports/donor_statement.html", ctx)


@perm_required("reports")
def fund_statement(request):
    ctx = _ctx(request)
    d_from, d_to = ctx["d_from"], ctx["d_to"]
    u_open, r_open = S.fund_balances(d_from - dt.timedelta(days=1))
    u_close, r_close = S.fund_balances(d_to)
    ie = S.income_expenditure(d_from, d_to)
    cap = sum((a.balance(upto=d_to) for a in Account.objects.filter(type=Account.FUND, is_group=False)), ZERO)
    ro = {p.id if p else None: v for p, v in r_open}
    rows = []
    for p, v in r_close:
        op = ro.get(p.id if p else None, ZERO)
        per = S.income_expenditure(d_from, d_to, p) if p else None
        rows.append({"p": p, "opening": op, "income": per["income_total"]["R"] if per else ZERO,
                     "expense": per["expense_total"]["R"] if per else ZERO, "closing": v})
    ctx.update(u_open=u_open, u_close=u_close, ie=ie, rows=rows, cap=cap, title="Statement of Changes in Fund Balances",
               r_open_total=sum((x[1] for x in r_open), ZERO), r_close_total=sum((x[1] for x in r_close), ZERO))
    return render(request, "reports/fund_statement.html", ctx)


@perm_required("reports")
def budget_report(request):
    from .views import budgets
    return budgets(request)
