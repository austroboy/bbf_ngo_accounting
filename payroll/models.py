from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Sum

from accounting.models import Account, Project, Voucher

ZERO = Decimal("0.00")


class PayrollSettings(models.Model):
    # Salary structure split used by "auto split from gross"
    basic_percent = models.DecimalField("Basic % of gross", max_digits=5, decimal_places=2, default=Decimal("60"))
    house_rent_percent = models.DecimalField("House rent % of gross", max_digits=5, decimal_places=2, default=Decimal("30"))
    medical_percent = models.DecimalField("Medical % of gross", max_digits=5, decimal_places=2, default=Decimal("6"))
    conveyance_percent = models.DecimalField("Conveyance % of gross", max_digits=5, decimal_places=2, default=Decimal("4"))
    # Provident fund
    pf_employee_percent = models.DecimalField("PF – employee contribution % of basic", max_digits=5, decimal_places=2, default=Decimal("10"))
    pf_employer_percent = models.DecimalField("PF – employer contribution % of basic", max_digits=5, decimal_places=2, default=Decimal("10"))
    pf_after_confirmation = models.BooleanField("PF only after confirmation", default=True)
    # Bonus & gratuity
    festival_bonus_percent = models.DecimalField("Festival bonus % of basic (each)", max_digits=6, decimal_places=2, default=Decimal("100"))
    festival_bonuses_per_year = models.PositiveSmallIntegerField(default=2)
    gratuity_enabled = models.BooleanField("Accrue gratuity monthly", default=True)
    gratuity_months_per_year = models.DecimalField("Gratuity: months of basic per year of service", max_digits=4, decimal_places=2, default=Decimal("1"))
    gratuity_min_service_months = models.PositiveSmallIntegerField("Gratuity: minimum service (months)", default=12)
    # Attendance
    days_basis = models.PositiveSmallIntegerField("Days basis for leave-without-pay deduction", default=30)
    casual_leave_days = models.PositiveSmallIntegerField(default=10)
    sick_leave_days = models.PositiveSmallIntegerField(default=14)
    earned_leave_days = models.PositiveSmallIntegerField(default=20)
    # Income tax (Income Tax Act 2023 — verify each budget)
    tax_enabled = models.BooleanField("Deduct income tax at source (TDS)", default=True)
    threshold_general = models.DecimalField("Tax-free limit – general", max_digits=12, decimal_places=2, default=Decimal("375000"))
    threshold_female_senior = models.DecimalField("Tax-free limit – women & 65+", max_digits=12, decimal_places=2, default=Decimal("425000"))
    threshold_disabled = models.DecimalField("Tax-free limit – persons with disability / third gender", max_digits=12, decimal_places=2, default=Decimal("500000"))
    threshold_freedom_fighter = models.DecimalField("Tax-free limit – gazetted freedom fighter", max_digits=12, decimal_places=2, default=Decimal("525000"))
    salary_exempt_fraction = models.DecimalField("Salary exemption fraction (1/3 = 33.33%)", max_digits=5, decimal_places=2, default=Decimal("33.33"))
    salary_exempt_cap = models.DecimalField("Salary exemption cap", max_digits=12, decimal_places=2, default=Decimal("500000"))
    rebate_percent_of_investment = models.DecimalField("Investment rebate % of investment", max_digits=5, decimal_places=2, default=Decimal("15"))
    rebate_percent_of_income = models.DecimalField("Investment rebate cap % of taxable income", max_digits=5, decimal_places=2, default=Decimal("3"))
    rebate_max = models.DecimalField("Investment rebate absolute cap", max_digits=12, decimal_places=2, default=Decimal("1000000"))
    minimum_tax = models.DecimalField("Minimum tax (if taxable)", max_digits=10, decimal_places=2, default=Decimal("5000"))

    class Meta:
        verbose_name = "Payroll settings"
        verbose_name_plural = "Payroll settings"

    def __str__(self):
        return "Payroll settings"

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class TaxSlab(models.Model):
    order = models.PositiveSmallIntegerField()
    slab_amount = models.DecimalField("Slab width (blank = rest of income)", max_digits=14, decimal_places=2, null=True, blank=True)
    rate = models.DecimalField("Rate %", max_digits=5, decimal_places=2)

    class Meta:
        ordering = ["order"]

    def __str__(self):
        return f"{'Next ' + str(self.slab_amount) if self.slab_amount else 'Rest'} @ {self.rate}%"


class Department(models.Model):
    name = models.CharField(max_length=100, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Designation(models.Model):
    name = models.CharField(max_length=100, unique=True)
    grade = models.CharField(max_length=20, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Employee(models.Model):
    STATUS = [("PROBATION", "Probation"), ("ACTIVE", "Confirmed / Active"), ("RESIGNED", "Resigned"),
              ("TERMINATED", "Terminated"), ("RETIRED", "Retired")]
    TYPES = [("PERMANENT", "Permanent (core)"), ("PROJECT", "Project-based"), ("CONTRACT", "Contractual"),
             ("VOLUNTEER", "Volunteer (stipend)")]
    GENDERS = [("M", "Male"), ("F", "Female"), ("O", "Third gender")]
    TAX_CATS = [("GENERAL", "General"), ("FEMALE_SENIOR", "Woman / aged 65+"), ("DISABLED", "Person with disability / third gender"),
                ("FREEDOM_FIGHTER", "Gazetted freedom fighter"), ("EXEMPT", "Not taxable / no TIN")]
    PAY_METHODS = [("BANK", "Bank transfer"), ("CASH", "Cash"), ("MFS", "bKash / Nagad")]

    employee_id = models.CharField("Employee ID", max_length=20, unique=True)
    name = models.CharField(max_length=120)
    name_bn = models.CharField("Name (Bangla)", max_length=120, blank=True)
    gender = models.CharField(max_length=1, choices=GENDERS, default="M")
    date_of_birth = models.DateField(null=True, blank=True)
    father_name = models.CharField(max_length=120, blank=True)
    nid = models.CharField("NID", max_length=30, blank=True)
    tin = models.CharField("e-TIN", max_length=30, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    photo_color = models.CharField(max_length=9, default="#C9764F")

    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.SET_NULL)
    designation = models.ForeignKey(Designation, null=True, blank=True, on_delete=models.SET_NULL)
    project = models.ForeignKey(Project, null=True, blank=True, on_delete=models.SET_NULL,
                                help_text="Salary is charged to this project (restricted fund). Blank = core/admin cost.")
    employment_type = models.CharField(max_length=10, choices=TYPES, default="PERMANENT")
    status = models.CharField(max_length=12, choices=STATUS, default="ACTIVE")
    joining_date = models.DateField()
    confirmation_date = models.DateField(null=True, blank=True)
    exit_date = models.DateField(null=True, blank=True)

    basic_salary = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    house_rent = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    medical_allowance = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    conveyance_allowance = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    other_allowance = models.DecimalField("Other allowance (mobile, field etc.)", max_digits=12, decimal_places=2, default=ZERO)

    pf_member = models.BooleanField("Provident fund member", default=True)
    bonus_eligible = models.BooleanField("Festival bonus eligible", default=True)
    tax_category = models.CharField(max_length=16, choices=TAX_CATS, default="GENERAL")
    annual_investment = models.DecimalField("Annual eligible investment (for tax rebate)", max_digits=12, decimal_places=2, default=ZERO,
                                            help_text="DPS, savings certificates, life insurance etc.")

    payment_method = models.CharField(max_length=5, choices=PAY_METHODS, default="BANK")
    bank_name = models.CharField(max_length=100, blank=True)
    bank_branch = models.CharField(max_length=100, blank=True)
    bank_account_no = models.CharField(max_length=40, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["employee_id"]

    def __str__(self):
        return f"{self.employee_id} · {self.name}"

    @property
    def gross(self):
        return self.basic_salary + self.house_rent + self.medical_allowance + self.conveyance_allowance + self.other_allowance

    @property
    def is_active(self):
        return self.status in ("ACTIVE", "PROBATION")

    @property
    def initials(self):
        parts = [p for p in self.name.replace(".", " ").split() if p[:1].isalpha()]
        return "".join(p[0] for p in parts[:2]).upper()

    def service_months(self, on):
        return (on.year - self.joining_date.year) * 12 + (on.month - self.joining_date.month)

    def advance_balance(self):
        return sum((a.balance for a in self.advances.filter(status="ACTIVE")), ZERO)

    def leave_taken(self, leave_type, start, end):
        return self.leaves.filter(leave_type=leave_type, start_date__gte=start, start_date__lte=end).aggregate(
            d=Sum("days"))["d"] or 0


class StaffAdvance(models.Model):
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="advances")
    date = models.DateField()
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    purpose = models.CharField(max_length=200)
    monthly_installment = models.DecimalField(max_digits=12, decimal_places=2)
    recovered = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    paid_from = models.ForeignKey(Account, on_delete=models.PROTECT, limit_choices_to={"is_group": False}, related_name="+")
    voucher = models.ForeignKey(Voucher, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    status = models.CharField(max_length=10, choices=[("ACTIVE", "Active"), ("CLOSED", "Fully recovered")], default="ACTIVE")

    class Meta:
        ordering = ["-date"]

    def __str__(self):
        return f"Advance {self.employee.name} {self.amount}"

    @property
    def balance(self):
        return self.amount - self.recovered


class LeaveRecord(models.Model):
    TYPES = [("CASUAL", "Casual leave"), ("SICK", "Sick leave"), ("EARNED", "Earned / annual leave"),
             ("MATERNITY", "Maternity leave"), ("LWP", "Leave without pay")]
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="leaves")
    leave_type = models.CharField(max_length=10, choices=TYPES)
    start_date = models.DateField()
    end_date = models.DateField()
    days = models.DecimalField(max_digits=5, decimal_places=1)
    reason = models.CharField(max_length=200, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-start_date"]

    def __str__(self):
        return f"{self.employee.name} {self.get_leave_type_display()} {self.days}d"


class PayrollRun(models.Model):
    SALARY, BONUS = "SALARY", "BONUS"
    TYPES = [(SALARY, "Monthly salary"), (BONUS, "Festival bonus")]
    DRAFT, POSTED, PAID = "DRAFT", "POSTED", "PAID"
    STATUSES = [(DRAFT, "Draft"), (POSTED, "Approved & posted"), (PAID, "Paid")]

    run_type = models.CharField(max_length=6, choices=TYPES, default=SALARY)
    year = models.PositiveIntegerField()
    month = models.PositiveSmallIntegerField()
    title = models.CharField(max_length=100, blank=True, help_text="e.g. Eid-ul-Fitr bonus")
    status = models.CharField(max_length=6, choices=STATUSES, default=DRAFT)
    notes = models.TextField(blank=True)
    journal_voucher = models.ForeignKey(Voucher, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    payment_voucher = models.ForeignKey(Voucher, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    paid_from = models.ForeignKey(Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    payment_date = models.DateField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    posted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-year", "-month", "-id"]

    def __str__(self):
        return f"{self.get_run_type_display()} — {self.period_label}" + (f" ({self.title})" if self.title else "")

    @property
    def period_label(self):
        import calendar
        return f"{calendar.month_name[self.month]} {self.year}"

    def totals(self):
        fields = ["gross", "pf_employee", "pf_employer", "tax", "advance_recovery", "other_deduction", "lwp_deduction",
                  "total_deduction", "net_pay", "gratuity", "bonus", "basic"]
        agg = self.payslips.aggregate(**{f: Sum(f) for f in fields})
        return {k: (v or ZERO) for k, v in agg.items()}


class Payslip(models.Model):
    run = models.ForeignKey(PayrollRun, on_delete=models.CASCADE, related_name="payslips")
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="payslips")
    project = models.ForeignKey(Project, null=True, blank=True, on_delete=models.SET_NULL)
    designation = models.CharField(max_length=100, blank=True)
    basic = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    house_rent = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    medical = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    conveyance = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    other_allowance = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    arrear = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    bonus = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    lwp_days = models.DecimalField("LWP days", max_digits=5, decimal_places=1, default=ZERO)
    lwp_deduction = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    gross = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    pf_employee = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    pf_employer = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    tax = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    advance_recovery = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    other_deduction = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    total_deduction = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    net_pay = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    gratuity = models.DecimalField("Gratuity provision", max_digits=12, decimal_places=2, default=ZERO)
    remarks = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["employee__employee_id"]
        unique_together = [("run", "employee")]

    def __str__(self):
        return f"Payslip {self.employee.name} {self.run.period_label}"
