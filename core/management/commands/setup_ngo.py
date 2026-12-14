"""One-time setup: roles, admin user, NGO chart of accounts, payroll & tax settings.
With --demo it also loads realistic sample data (donors, projects, staff, ~18 months of entries).

    python manage.py setup_ngo            # base setup + demo data
    python manage.py setup_ngo --no-demo  # base setup only (for going live)
"""
import datetime as dt
import random
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.db import transaction

from accounting.models import Account, Budget, Donor, Project, Voucher
from accounting.services import create_voucher
from core.fiscal import fy_for_date, today
from core.models import Organization, Role, UserProfile
from payroll import services as P
from payroll.models import (Department, Designation, Employee, LeaveRecord, PayrollRun, PayrollSettings, StaffAdvance,
                            TaxSlab)

# code, name, type, parent, flags
COA = [
    ("1000", "Assets", "ASSET", None, "g"),
    ("1100", "Current Assets", "ASSET", "1000", "g"),
    ("1110", "Cash in Hand", "ASSET", "1100", "cash"),
    ("1120", "Petty Cash – Field Office", "ASSET", "1100", "cash"),
    ("1130", "Bank Accounts", "ASSET", "1100", "g"),
    ("1131", "Mother Account (FD-6) – Sonali Bank, Agrabad", "ASSET", "1130", "bank"),
    ("1132", "Project Operational A/C – Dutch-Bangla Bank", "ASSET", "1130", "bank"),
    ("1133", "Core / Local Fund A/C – Islami Bank", "ASSET", "1130", "bank"),
    ("1134", "bKash Merchant Account", "ASSET", "1130", "bank"),
    ("1140", "Advance to Staff", "ASSET", "1100", "sys"),
    ("1150", "Advance & Prepayments", "ASSET", "1100", ""),
    ("1160", "Grant Receivable from Donors", "ASSET", "1100", ""),
    ("1170", "Security Deposits", "ASSET", "1100", ""),
    ("1180", "Fixed Deposit (FDR)", "ASSET", "1100", ""),
    ("1200", "Fixed Assets", "ASSET", "1000", "g"),
    ("1210", "Land & Building", "ASSET", "1200", ""),
    ("1220", "Furniture & Fixtures", "ASSET", "1200", ""),
    ("1230", "Office Equipment", "ASSET", "1200", ""),
    ("1240", "Computer & IT Equipment", "ASSET", "1200", ""),
    ("1250", "Vehicles & Motorcycles", "ASSET", "1200", ""),
    ("1290", "Accumulated Depreciation", "ASSET", "1200", ""),
    ("2000", "Liabilities", "LIABILITY", None, "g"),
    ("2100", "Current Liabilities", "LIABILITY", "2000", "g"),
    ("2110", "Salary Payable", "LIABILITY", "2100", "sys"),
    ("2120", "Provident Fund Payable", "LIABILITY", "2100", "sys"),
    ("2130", "Income Tax Deducted at Source (AIT/TDS) Payable", "LIABILITY", "2100", "sys"),
    ("2140", "VAT Deducted at Source (VDS) Payable", "LIABILITY", "2100", "sys"),
    ("2150", "Accounts Payable – Suppliers", "LIABILITY", "2100", ""),
    ("2160", "Accrued Expenses", "LIABILITY", "2100", ""),
    ("2170", "Security Deposit Received", "LIABILITY", "2100", ""),
    ("2180", "Gratuity Provision", "LIABILITY", "2100", "sys"),
    ("2190", "Refundable Grant to Donor", "LIABILITY", "2100", ""),
    ("3000", "Fund Balances", "FUND", None, "g"),
    ("3100", "Capital Funds", "FUND", "3000", "g"),
    ("3110", "Accumulated (General) Fund", "FUND", "3100", "sys"),
    ("3120", "Endowment / Reserve Fund", "FUND", "3100", ""),
    ("4000", "Income", "INCOME", None, "g"),
    ("4100", "Grants & Donations", "INCOME", "4000", "g"),
    ("4110", "Foreign Grant (FD-6 approved)", "INCOME", "4100", ""),
    ("4120", "Local Grant (Foundations / NGOs)", "INCOME", "4100", ""),
    ("4130", "Government Grant", "INCOME", "4100", ""),
    ("4140", "Individual Donations", "INCOME", "4100", ""),
    ("4150", "Corporate Donations / CSR", "INCOME", "4100", ""),
    ("4160", "Zakat & Sadaqah", "INCOME", "4100", ""),
    ("4200", "Other Income", "INCOME", "4000", "g"),
    ("4210", "Bank Interest", "INCOME", "4200", ""),
    ("4220", "Membership & Subscription Fees", "INCOME", "4200", ""),
    ("4230", "Training & Service Fees", "INCOME", "4200", ""),
    ("4240", "Sale of Scrap / Old Assets", "INCOME", "4200", ""),
    ("4250", "Miscellaneous Income", "INCOME", "4200", "sys"),
    ("5000", "Expenditure", "EXPENSE", None, "g"),
    ("5100", "Programme Expenses", "EXPENSE", "5000", "g"),
    ("5110", "Programme Activities", "EXPENSE", "5100", ""),
    ("5120", "Training & Workshops", "EXPENSE", "5100", ""),
    ("5130", "Beneficiary Support & Relief", "EXPENSE", "5100", ""),
    ("5140", "Education Materials", "EXPENSE", "5100", ""),
    ("5150", "Health & Nutrition Support", "EXPENSE", "5100", ""),
    ("5160", "Livelihood & IGA Support", "EXPENSE", "5100", ""),
    ("5170", "Advocacy, Awareness & Campaigns", "EXPENSE", "5100", ""),
    ("5180", "Monitoring, Evaluation & Learning", "EXPENSE", "5100", ""),
    ("5200", "Personnel Costs", "EXPENSE", "5000", "g"),
    ("5210", "Salaries & Allowances", "EXPENSE", "5200", "sys"),
    ("5220", "Employer PF Contribution", "EXPENSE", "5200", "sys"),
    ("5230", "Festival Bonus", "EXPENSE", "5200", "sys"),
    ("5240", "Gratuity Expense", "EXPENSE", "5200", "sys"),
    ("5250", "Staff Welfare & Medical", "EXPENSE", "5200", ""),
    ("5300", "Administrative Expenses", "EXPENSE", "5000", "g"),
    ("5310", "Office Rent", "EXPENSE", "5300", ""),
    ("5320", "Utilities (Electricity, Water, Gas)", "EXPENSE", "5300", ""),
    ("5330", "Telephone & Internet", "EXPENSE", "5300", ""),
    ("5340", "Printing & Stationery", "EXPENSE", "5300", ""),
    ("5350", "Travel & Conveyance", "EXPENSE", "5300", ""),
    ("5360", "Vehicle Fuel & Maintenance", "EXPENSE", "5300", ""),
    ("5370", "Repairs & Maintenance", "EXPENSE", "5300", ""),
    ("5380", "Audit & Professional Fees", "EXPENSE", "5300", ""),
    ("5390", "Bank Charges", "EXPENSE", "5300", ""),
    ("5391", "Meeting & Entertainment", "EXPENSE", "5300", ""),
    ("5392", "Registration & Renewal (NGOAB etc.)", "EXPENSE", "5300", ""),
    ("5393", "Depreciation", "EXPENSE", "5300", ""),
    ("5394", "Postage & Courier", "EXPENSE", "5300", ""),
    ("5399", "Miscellaneous Expenses", "EXPENSE", "5300", ""),
]

ROLES = [
    ("Administrator", "Everything, including users and settings", "entry journal approve reports masters payroll users audit settings"),
    ("Executive Director", "Approves vouchers & payroll, sees all reports", "approve reports payroll audit"),
    ("Accountant", "Enters, approves and reports", "entry journal approve reports masters"),
    ("Data Entry Officer", "Records income & expenses (needs approval)", "entry"),
    ("HR & Payroll Officer", "Employees, leave, advances & payroll", "payroll"),
    ("Auditor / Viewer", "Read-only reports and audit trail", "reports audit"),
]


class Command(BaseCommand):
    help = "Set up the NGO accounting system (and optionally load demo data)."

    def add_arguments(self, parser):
        parser.add_argument("--no-demo", action="store_true")
        parser.add_argument("--force-demo", action="store_true", help="Load demo even if data exists")

    @transaction.atomic
    def handle(self, *args, **opts):
        Organization.get()
        for name, desc, perms in ROLES:
            r, _ = Role.objects.get_or_create(name=name, defaults={"description": desc})
            for p in perms.split():
                setattr(r, f"can_{p}", True)
            r.save()
        by_code = {}
        for code, name, typ, parent, flags in COA:
            a, _ = Account.objects.get_or_create(code=code, defaults={
                "name": name, "type": typ, "parent": by_code.get(parent), "is_group": flags == "g",
                "is_cash": flags == "cash", "is_bank": flags == "bank", "is_system": flags in ("sys", "g")})
            by_code[code] = a
        PayrollSettings.get()
        if not TaxSlab.objects.exists():
            # Income-tax slabs for individuals, income year 2025-26 onward (Finance Ordinance 2025)
            for i, (w, r) in enumerate([(300000, 10), (400000, 15), (500000, 20), (2000000, 25), (None, 30)], 1):
                TaxSlab.objects.create(order=i, slab_amount=w, rate=r)
        for d in ["Programme", "Finance & Accounts", "Administration & HR", "Monitoring & Evaluation"]:
            Department.objects.get_or_create(name=d)
        for d, g in [("Executive Director", "G-1"), ("Programme Manager", "G-2"), ("Finance Manager", "G-2"),
                     ("Project Coordinator", "G-3"), ("Accounts Officer", "G-4"), ("M&E Officer", "G-4"),
                     ("Field Officer", "G-5"), ("Community Facilitator", "G-6"), ("Office Assistant", "G-7"),
                     ("Driver", "G-7"), ("HR & Admin Officer", "G-4")]:
            Designation.objects.get_or_create(name=d, defaults={"grade": g})
        admin_role = Role.objects.get(name="Administrator")
        import os
        if not User.objects.filter(username="admin").exists():
            u = User.objects.create_superuser("admin", "admin@brightbangladeshforum.org",
                                              os.environ.get("BBF_ADMIN_PASSWORD") or "admin123",
                                              first_name="System", last_name="Administrator")
            UserProfile.objects.update_or_create(user=u, defaults={"role": admin_role, "designation": "Administrator"})
        self.stdout.write(self.style.SUCCESS("Base setup complete."))
        if opts["no_demo"]:
            return
        if Voucher.objects.exists() and not opts["force_demo"]:
            self.stdout.write("Data already exists — demo not loaded again.")
            return
        self.demo(by_code)
        self.stdout.write(self.style.SUCCESS("Demo data loaded."))

    # ------------------------------------------------------------------ demo
    def demo(self, A):
        rnd = random.Random(2001)
        admin = User.objects.get(username="admin")
        for uname, first, role, pw in [("accountant", "Nusrat Jahan", "Accountant", "accountant123"),
                                       ("dataentry", "Rafiq Hossain", "Data Entry Officer", "entry123"),
                                       ("hr", "Tahmina Akter", "HR & Payroll Officer", "hr12345"),
                                       ("auditor", "External Auditor", "Auditor / Viewer", "audit123")]:
            if not User.objects.filter(username=uname).exists():
                u = User.objects.create_user(uname, f"{uname}@brightbangladeshforum.org", pw, first_name=first)
                UserProfile.objects.update_or_create(user=u, defaults={"role": Role.objects.get(name=role), "designation": role})
        import os
        if os.environ.get("BBF_DEMO_USERS") == "0":
            # On a public server: keep demo logins disabled (only admin can sign in)
            User.objects.filter(username__in=["accountant", "dataentry", "hr", "auditor"]).update(is_active=False)
        entry_user = User.objects.get(username="dataentry")

        donors = {}
        for code, name, typ, country in [
            ("UNICEF", "UNICEF Bangladesh", "INTL", "USA"), ("SCI", "Save the Children", "INTL", "UK"),
            ("MJF", "Manusher Jonno Foundation", "LOCAL", "Bangladesh"), ("AAB", "ActionAid Bangladesh", "INTL", "Bangladesh"),
            ("EU", "European Union", "INTL", "Belgium"), ("BNFE", "Bureau of Non-Formal Education", "GOVT", "Bangladesh"),
            ("LOCAL", "Local Well-wishers", "INDV", "Bangladesh")]:
            donors[code], _ = Donor.objects.get_or_create(code=code, defaults={"name": name, "type": typ, "country": country})
        projects = {}
        for code, name, donor, budget, color, loc in [
            ("DIPASI", "Disabled People's Self-help Groups (DIPASI)", "AAB", 4800000, "#C9764F", "Patiya, Chattogram"),
            ("OOSC", "Out of School Children Programme", "BNFE", 7200000, "#6F9A7B", "Chattogram City"),
            ("EFCCC", "Empowerment of Fisherwomen in Coastal Chattogram & Cox's Bazar", "EU", 12500000, "#5B84A8", "Cox's Bazar"),
            ("APILUP", "Urban Poor Lifestyle Improvement (APILUP)", "MJF", 3600000, "#D9A441", "Bakalia, Chattogram"),
            ("CARD2", "Child Access to Rights through Development – Phase II", "SCI", 5400000, "#B5677D", "Hathazari"),
        ]:
            projects[code], _ = Project.objects.get_or_create(code=code, defaults={
                "name": name, "donor": donors[donor], "total_budget": budget, "color": color, "location": loc,
                "start_date": dt.date(2025, 1, 1), "end_date": dt.date(2027, 12, 31), "status": "ONGOING",
                "fd_approval_no": f"FD-6/{rnd.randint(1000, 9999)}/2025"})
            projects[code].refresh_from_db()

        t = today()
        prev_fy = fy_for_date(fy_for_date(t).start - dt.timedelta(days=1))
        start = prev_fy.start
        # Opening balances
        create_voucher(vtype=Voucher.OPENING, date=start, user=admin, source="OPENING", narration="Opening balances",
                       auto_approve=True, lines=[
                           {"account": A["1110"], "debit": 85000}, {"account": A["1131"], "debit": 1450000},
                           {"account": A["1132"], "debit": 640000}, {"account": A["1133"], "debit": 920000},
                           {"account": A["1170"], "debit": 120000}, {"account": A["1220"], "debit": 380000},
                           {"account": A["1240"], "debit": 560000}, {"account": A["1250"], "debit": 1250000},
                           {"account": A["1180"], "debit": 1000000},
                           {"account": A["1290"], "credit": 640000}, {"account": A["2180"], "credit": 410000},
                           {"account": A["3110"], "credit": 5355000}])

        # Staff
        people = [
            ("Md. Abdul Karim", "M", "Executive Director", "Administration & HR", None, 62000, 2012, "PERMANENT"),
            ("Shahnaz Parvin", "F", "Finance Manager", "Finance & Accounts", None, 45000, 2015, "PERMANENT"),
            ("Tanvir Ahmed", "M", "Programme Manager", "Programme", "EFCCC", 42000, 2016, "PERMANENT"),
            ("Farzana Yasmin", "F", "Project Coordinator", "Programme", "OOSC", 32000, 2019, "PROJECT"),
            ("Sujon Barua", "M", "Project Coordinator", "Programme", "DIPASI", 30000, 2020, "PROJECT"),
            ("Nasrin Sultana", "F", "Accounts Officer", "Finance & Accounts", None, 24000, 2018, "PERMANENT"),
            ("Mizanur Rahman", "M", "M&E Officer", "Monitoring & Evaluation", "EFCCC", 26000, 2021, "PROJECT"),
            ("Rokeya Begum", "F", "Field Officer", "Programme", "APILUP", 19000, 2022, "PROJECT"),
            ("Jahangir Alam", "M", "Field Officer", "Programme", "CARD2", 18500, 2023, "PROJECT"),
            ("Shilpi Chakma", "F", "Community Facilitator", "Programme", "OOSC", 14000, 2024, "PROJECT"),
            ("Tahmina Akter", "F", "HR & Admin Officer", "Administration & HR", None, 23000, 2019, "PERMANENT"),
            ("Abul Kashem", "M", "Driver", "Administration & HR", None, 13500, 2014, "PERMANENT"),
            ("Liton Das", "M", "Office Assistant", "Administration & HR", None, 11000, 2017, "PERMANENT"),
        ]
        s = PayrollSettings.get()
        colors = ["#C9764F", "#6F9A7B", "#5B84A8", "#D9A441", "#B5677D", "#8C7B6B"]
        banks = ["Dutch-Bangla Bank", "Islami Bank Bangladesh", "Sonali Bank"]
        for i, (name, g, desig, dept, proj, gross, year, etype) in enumerate(people, 1):
            gross = Decimal(gross)
            Employee.objects.get_or_create(employee_id=f"BBF-{i:03d}", defaults=dict(
                name=name, gender=g, designation=Designation.objects.get(name=desig),
                department=Department.objects.get(name=dept), project=projects.get(proj), employment_type=etype,
                joining_date=dt.date(year, rnd.randint(1, 12), 1), confirmation_date=dt.date(year, 12, 31) if year < 2024 else None,
                status="ACTIVE" if year < 2024 else "PROBATION",
                basic_salary=(gross * s.basic_percent / 100).quantize(Decimal("1")),
                house_rent=(gross * s.house_rent_percent / 100).quantize(Decimal("1")),
                medical_allowance=(gross * s.medical_percent / 100).quantize(Decimal("1")),
                conveyance_allowance=(gross * s.conveyance_percent / 100).quantize(Decimal("1")),
                other_allowance=Decimal(1000 if proj in ("EFCCC", "APILUP") else 0),
                tax_category="FEMALE_SENIOR" if g == "F" else "GENERAL", phone=f"01{rnd.randint(3, 9)}{rnd.randint(10000000, 99999999)}",
                payment_method="CASH" if gross < 12000 else "BANK", bank_name=rnd.choice(banks), bank_branch="Agrabad, Chattogram",
                bank_account_no=f"{rnd.randint(100, 999)}.{rnd.randint(100, 999)}.{rnd.randint(10000, 99999)}",
                annual_investment=Decimal(120000) if gross > 40000 else Decimal(0), photo_color=colors[i % len(colors)],
                tin=f"{rnd.randint(100000000000, 999999999999)}" if gross > 25000 else ""))

        # Budgets for current FY
        cur_fy = fy_for_date(t)
        for p in projects.values():
            for code, share in [("5110", .22), ("5120", .12), ("5130", .18), ("5140", .06), ("5160", .08), ("5170", .06),
                                ("5180", .04), ("5210", .20), ("5350", .04)]:
                Budget.objects.get_or_create(fy_start_year=cur_fy.start.year, project=p, account=A[code],
                                             defaults={"amount": Decimal(int(p.total_budget / 3 * Decimal(str(share)) / 1000) * 1000)})
        for code, amt in [("5310", 600000), ("5320", 150000), ("5330", 90000), ("5340", 80000), ("5380", 120000),
                          ("5360", 180000), ("5391", 60000), ("4140", 400000), ("4210", 90000)]:
            Budget.objects.get_or_create(fy_start_year=cur_fy.start.year, project=None, account=A[code], defaults={"amount": amt})

        def V(vtype, date, lines, **kw):
            kw.setdefault("auto_approve", True)
            kw.setdefault("user", admin)
            return create_voucher(vtype=vtype, date=date, lines=lines, **kw)

        prog_heads = ["5110", "5120", "5130", "5140", "5150", "5160", "5170", "5180"]
        suppliers = ["Rahman Printers", "Chattogram Stationery House", "Hotel Agrabad (venue)", "Shapla Traders",
                     "Green Line Transport", "Meghna Food Suppliers", "Popular Diagnostic", "Bay Tech Solutions"]
        m = dt.date(start.year, start.month, 1)
        last_month = dt.date(t.year, t.month, 1)
        grant_months = {1: "UNICEF"}
        while m <= last_month:
            nm = m.replace(year=m.year + (m.month // 12), month=m.month % 12 + 1)
            mend = min(nm - dt.timedelta(days=1), t)

            def day(d):
                return min(m.replace(day=min(d, 28)), mend)
            # Quarterly grant receipts into mother account, then transfer to project account
            if m.month in (7, 10, 1, 4):
                for p in projects.values():
                    amt = Decimal(int(p.total_budget / 8 * Decimal(str(round(rnd.uniform(0.9, 1.1), 3))) / 1000) * 1000)
                    inc = A["4130"] if p.donor.type == "GOVT" else A["4120"] if p.donor.type == "LOCAL" else A["4110"]
                    V("RV", day(5), [{"account": A["1131"], "debit": amt}, {"account": inc, "credit": amt}],
                      project=p, donor=p.donor, party=p.donor.name, payment_mode="BANK", reference=f"SWIFT/{rnd.randint(10000, 99999)}",
                      narration=f"Quarterly grant instalment – {p.code}", source="INCOME")
                    V("CV", day(7), [{"account": A["1132"], "debit": amt * Decimal("0.9")}, {"account": A["1131"], "credit": amt * Decimal("0.9")}],
                      narration=f"Fund transfer to project account for {p.code}", payment_mode="CHEQUE",
                      reference=f"CHQ-{rnd.randint(100000, 999999)}", source="TRANSFER")
            # Core (unrestricted) support grant + indirect cost recovery, quarterly
            if m.month in (7, 10, 1, 4):
                V("RV", day(6), [{"account": A["1133"], "debit": 1150000}, {"account": A["4120"], "credit": 1150000}],
                  donor=donors["MJF"], party="Manusher Jonno Foundation", payment_mode="BANK", reference=f"MJF/CORE/{m:%y%m}",
                  narration="Institutional core-support grant (unrestricted)", source="INCOME")
            # Unrestricted income
            amt = rnd.randint(60, 140) * 1000
            V("RV", day(10), [{"account": A["1133"], "debit": amt}, {"account": A["4140"], "credit": amt}],
              party="Individual donors", payment_mode="MFS", narration="Monthly individual donations (bKash & cash)", source="INCOME",
              donor=donors["LOCAL"])
            if m.month in (6, 12):
                amt = rnd.randint(35, 55) * 1000
                V("RV", day(28), [{"account": A["1133"], "debit": amt}, {"account": A["4210"], "credit": amt}],
                  party="Islami Bank", payment_mode="BANK", narration="Half-yearly interest on FDR & SND", source="INCOME")
            if m.month % 2 == 0:
                amt = rnd.randint(30, 80) * 1000
                V("RV", day(18), [{"account": A["1133"], "debit": amt}, {"account": A["4230"], "credit": amt}],
                  party="Partner NGOs", payment_mode="BANK", narration="Training & facilitation fees", source="INCOME")
            if m.month == 3:
                amt = 250000
                V("RV", day(15), [{"account": A["1133"], "debit": amt}, {"account": A["4150"], "credit": amt}],
                  party="KDS Group (CSR)", payment_mode="CHEQUE", narration="CSR donation for winter relief", source="INCOME")
            # Programme expenses per project
            for p in projects.values():
                for _ in range(rnd.randint(2, 4)):
                    head = A[rnd.choice(prog_heads)]
                    amt = Decimal(rnd.randint(18, 140) * 500)
                    ait = (amt * Decimal("0.05")).quantize(Decimal("1")) if amt > 50000 else Decimal(0)
                    lines = [{"account": head, "debit": amt}, {"account": A["1132"], "credit": amt - ait}]
                    if ait:
                        lines.append({"account": A["2130"], "credit": ait})
                    V("PV", day(rnd.randint(8, 27)), lines, project=p, donor=p.donor, party=rnd.choice(suppliers),
                      payment_mode="CHEQUE", reference=f"CHQ-{rnd.randint(100000, 999999)}",
                      narration=f"{head.name} – {p.code}", source="EXPENSE")
                # field travel
                amt = Decimal(rnd.randint(6, 20) * 500)
                V("PV", day(20), [{"account": A["5350"], "debit": amt}, {"account": A["1110"], "credit": amt}], project=p,
                  donor=p.donor, party="Field staff", payment_mode="CASH", narration=f"Field travel – {p.code}", source="EXPENSE")
            # Admin / core expenses
            for code, lo, hi, party, mode, acc in [("5310", 48000, 50000, "Jeddah Complex (landlord)", "CHEQUE", "1133"),
                                                   ("5320", 9000, 16000, "BPDB / WASA", "BANK", "1133"),
                                                   ("5330", 6500, 8000, "Grameenphone / ISP", "BANK", "1133"),
                                                   ("5340", 3000, 9000, "Chattogram Stationery House", "CASH", "1110"),
                                                   ("5360", 9000, 18000, "Padma Oil / garage", "CASH", "1110"),
                                                   ("5390", 400, 1500, "Bank", "BANK", "1133"),
                                                   ("5391", 2000, 6000, "Board meeting", "CASH", "1110")]:
                amt = Decimal(rnd.randint(lo, hi) // 10 * 10)
                lines = [{"account": A[code], "debit": amt}, {"account": A[acc], "credit": amt}]
                if code == "5310":
                    ait, vds = amt * Decimal("0.05"), amt * Decimal("0.15")
                    lines = [{"account": A[code], "debit": amt}, {"account": A[acc], "credit": amt - ait - vds},
                             {"account": A["2130"], "credit": ait}, {"account": A["2140"], "credit": vds}]
                V("PV", day(rnd.randint(3, 26)), lines, party=party, payment_mode=mode, narration=A[code].name, source="EXPENSE")
            # Cash replenishment
            V("CV", day(2), [{"account": A["1110"], "debit": 40000}, {"account": A["1133"], "credit": 40000}],
              narration="Cash withdrawal for petty expenses", payment_mode="CHEQUE", source="TRANSFER")
            V("CV", day(3), [{"account": A["1110"], "debit": 50000}, {"account": A["1132"], "credit": 50000}],
              narration="Cash withdrawal – project field expenses", payment_mode="CHEQUE", source="TRANSFER")
            if m.month == 9:
                V("PV", day(18), [{"account": A["1240"], "debit": 285000}, {"account": A["1133"], "credit": 285000}],
                  party="Bay Tech Solutions", payment_mode="CHEQUE", narration="Purchase of 5 laptops & a printer", source="EXPENSE")
            if m.month == 11:
                V("PV", day(25), [{"account": A["5380"], "debit": 115000}, {"account": A["1133"], "credit": 103500},
                                  {"account": A["2130"], "credit": 11500}], party="Hoda Vasi Chowdhury & Co.",
                  payment_mode="CHEQUE", narration="Annual statutory audit fee", source="EXPENSE")
            if m.month == 6:
                V("JV", mend, [{"account": A["5393"], "debit": 310000}, {"account": A["1290"], "credit": 310000}],
                  narration="Depreciation for the year (straight-line)")

            # Payroll for months fully passed
            if nm <= last_month or (m == last_month and t.day >= 28):
                if m.month in (3, 6):
                    title = "Eid-ul-Fitr bonus" if m.month == 3 else "Eid-ul-Adha bonus"
                    br = PayrollRun.objects.create(run_type="BONUS", year=m.year, month=m.month, title=title, created_by=admin)
                    P.generate_payslips(br)
                    P.post_run(br, admin, day(15))
                    P.pay_run(br, admin, A["1133"], day(16), "Bonus transfer")
                if m == dt.date(start.year, start.month + 4, 1):
                    for emp_id, amt, inst in (("BBF-009", 30000, 5000), ("BBF-012", 15000, 2500)):
                        adv = StaffAdvance.objects.create(employee=Employee.objects.get(employee_id=emp_id), date=day(5),
                                                          amount=amt, purpose="Family emergency", monthly_installment=inst,
                                                          paid_from=A["1110"])
                        P.give_advance(adv, admin)
                emps = list(Employee.objects.all())
                for _ in range(2):
                    e = rnd.choice(emps)
                    d0 = day(rnd.randint(3, 20))
                    LeaveRecord.objects.create(employee=e, leave_type=rnd.choice(["CASUAL", "SICK", "CASUAL", "EARNED"]),
                                               start_date=d0, end_date=d0 + dt.timedelta(days=1), days=2, approved_by=admin)
                if m.month == 2:
                    e = emps[9]
                    d0 = day(10)
                    LeaveRecord.objects.create(employee=e, leave_type="LWP", start_date=d0, end_date=d0 + dt.timedelta(days=2),
                                               days=3, reason="Personal", approved_by=admin)
                run = PayrollRun.objects.create(run_type="SALARY", year=m.year, month=m.month, created_by=admin)
                P.generate_payslips(run)
                P.post_run(run, admin, mend)
                P.pay_run(run, admin, A["1132"], min(nm + dt.timedelta(days=2), t), f"Salary-{m:%b%y}")
                # quarterly PF and TDS remittance
                if m.month in (9, 12, 3, 6):
                    pf = A["2120"].balance(upto=mend)
                    tds = A["2130"].balance(upto=mend)
                    vds = A["2140"].balance(upto=mend)
                    if pf > 0:
                        V("PV", min(nm + dt.timedelta(days=5), t), [{"account": A["2120"], "debit": pf}, {"account": A["1132"], "credit": pf}],
                          party="BBF Employees' Provident Fund Trust", payment_mode="CHEQUE", narration="PF contribution deposited to PF Trust", source="EXPENSE")
                    if tds + vds > 0:
                        lines = [{"account": A["1132"], "credit": tds + vds}]
                        if tds:
                            lines.insert(0, {"account": A["2130"], "debit": tds})
                        if vds:
                            lines.insert(0, {"account": A["2140"], "debit": vds})
                        V("PV", min(nm + dt.timedelta(days=6), t), lines, party="Bangladesh Bank (A-Challan)", payment_mode="BANK",
                          narration="AIT & VDS deposited to government treasury", source="EXPENSE")
            m = nm

        # A few entries waiting for approval (maker–checker demo)
        for i, (code, amt, desc) in enumerate([("5340", 4350, "Photocopy & binding of training modules"),
                                               ("5350", 2800, "CNG fare – field visit Bakalia"),
                                               ("5391", 3600, "Snacks for community meeting")]):
            create_voucher(vtype="PV", date=t - dt.timedelta(days=i), user=entry_user, auto_approve=False, source="EXPENSE",
                           lines=[{"account": A[code], "debit": amt}, {"account": A["1110"], "credit": amt}],
                           party="Various", payment_mode="CASH", narration=desc,
                           project=projects["APILUP"] if i == 2 else None)
