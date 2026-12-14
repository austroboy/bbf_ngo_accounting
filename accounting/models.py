from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Sum

ZERO = Decimal("0.00")


class Account(models.Model):
    ASSET, LIABILITY, FUND, INCOME, EXPENSE = "ASSET", "LIABILITY", "FUND", "INCOME", "EXPENSE"
    TYPES = [
        (ASSET, "Asset"), (LIABILITY, "Liability"), (FUND, "Fund / Net Assets"),
        (INCOME, "Income"), (EXPENSE, "Expense"),
    ]
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=150)
    type = models.CharField(max_length=12, choices=TYPES)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="children",
                               limit_choices_to={"is_group": True})
    is_group = models.BooleanField("Group (heading only)", default=False,
                                   help_text="Groups organise ledgers; you cannot post entries to a group.")
    is_cash = models.BooleanField("Cash account", default=False)
    is_bank = models.BooleanField("Bank / mobile-banking account", default=False)
    bank_name = models.CharField(max_length=100, blank=True)
    bank_account_no = models.CharField(max_length=60, blank=True)
    bank_branch = models.CharField(max_length=100, blank=True)
    description = models.CharField(max_length=255, blank=True)
    is_system = models.BooleanField(default=False, help_text="Used by the system (payroll etc.); cannot be deleted.")
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} · {self.name}"

    @property
    def debit_nature(self):
        return self.type in (self.ASSET, self.EXPENSE)

    @property
    def is_money(self):
        return self.is_cash or self.is_bank

    def balance(self, upto=None, start=None):
        qs = self.lines.filter(voucher__status=Voucher.APPROVED)
        if upto:
            qs = qs.filter(voucher__date__lte=upto)
        if start:
            qs = qs.filter(voucher__date__gte=start)
        s = qs.aggregate(d=Sum("debit"), c=Sum("credit"))
        d, c = s["d"] or ZERO, s["c"] or ZERO
        return d - c if self.debit_nature else c - d


class Donor(models.Model):
    TYPES = [("INTL", "International / Foreign"), ("GOVT", "Government"), ("LOCAL", "Local NGO / Foundation"),
             ("CORP", "Corporate / CSR"), ("INDV", "Individual")]
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=150)
    type = models.CharField(max_length=10, choices=TYPES, default="INTL")
    country = models.CharField(max_length=60, blank=True, default="Bangladesh")
    contact_person = models.CharField(max_length=100, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=40, blank=True)
    address = models.TextField(blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Project(models.Model):
    STATUS = [("PIPELINE", "Pipeline"), ("ONGOING", "Ongoing"), ("COMPLETED", "Completed"), ("SUSPENDED", "Suspended")]
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=200)
    donor = models.ForeignKey(Donor, null=True, blank=True, on_delete=models.PROTECT, related_name="projects")
    fd_approval_no = models.CharField("FD-6 / approval no.", max_length=60, blank=True)
    location = models.CharField(max_length=150, blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    total_budget = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    status = models.CharField(max_length=12, choices=STATUS, default="ONGOING")
    manager = models.CharField(max_length=100, blank=True)
    color = models.CharField(max_length=9, default="#C9764F")
    description = models.TextField(blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} · {self.name}"


class Voucher(models.Model):
    RECEIPT, PAYMENT, JOURNAL, CONTRA, OPENING = "RV", "PV", "JV", "CV", "OB"
    TYPES = [(RECEIPT, "Receipt"), (PAYMENT, "Payment"), (JOURNAL, "Journal"), (CONTRA, "Contra / Transfer"),
             (OPENING, "Opening Balance")]
    PENDING, APPROVED, VOID = "PENDING", "APPROVED", "VOID"
    STATUSES = [(PENDING, "Pending approval"), (APPROVED, "Approved"), (VOID, "Void")]
    MODES = [("CASH", "Cash"), ("CHEQUE", "Cheque"), ("BANK", "Bank transfer / EFT"), ("MFS", "bKash / Nagad / Rocket"),
             ("CARD", "Card"), ("NA", "Not applicable")]
    UNRESTRICTED, RESTRICTED = "UNRESTRICTED", "RESTRICTED"
    FUNDS = [(UNRESTRICTED, "Unrestricted (general)"), (RESTRICTED, "Restricted (donor / project)")]
    SOURCES = [("MANUAL", "Manual"), ("INCOME", "Income entry"), ("EXPENSE", "Expense entry"), ("TRANSFER", "Transfer"),
               ("PAYROLL", "Payroll"), ("ADVANCE", "Staff advance"), ("OPENING", "Opening balance")]

    number = models.CharField(max_length=30, unique=True)
    type = models.CharField(max_length=2, choices=TYPES)
    date = models.DateField(db_index=True)
    narration = models.TextField(blank=True)
    party = models.CharField("Received from / Paid to", max_length=150, blank=True)
    payment_mode = models.CharField(max_length=10, choices=MODES, default="NA")
    reference = models.CharField("Cheque / Trx / Ref no.", max_length=80, blank=True)
    donor = models.ForeignKey(Donor, null=True, blank=True, on_delete=models.PROTECT, related_name="vouchers")
    project = models.ForeignKey(Project, null=True, blank=True, on_delete=models.PROTECT, related_name="vouchers")
    fund_type = models.CharField(max_length=12, choices=FUNDS, default=UNRESTRICTED)
    attachment = models.FileField(upload_to="vouchers/%Y/%m/", null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUSES, default=APPROVED, db_index=True)
    source = models.CharField(max_length=10, choices=SOURCES, default="MANUAL")

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    voided_at = models.DateTimeField(null=True, blank=True)
    void_reason = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-date", "-id"]

    def __str__(self):
        return self.number

    @property
    def total(self):
        return self.lines.aggregate(t=Sum("debit"))["t"] or ZERO

    @property
    def money_line(self):
        return self.lines.filter(models.Q(account__is_cash=True) | models.Q(account__is_bank=True)).first()

    @property
    def headline_account(self):
        """The main non-cash account (income/expense head) for list display."""
        line = self.lines.exclude(account__is_cash=True).exclude(account__is_bank=True).order_by("-debit", "-credit").first()
        return line.account if line else None

    @property
    def status_class(self):
        return {"APPROVED": "ok", "PENDING": "warn", "VOID": "bad"}[self.status]


class JournalLine(models.Model):
    voucher = models.ForeignKey(Voucher, on_delete=models.CASCADE, related_name="lines")
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="lines")
    debit = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    credit = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    description = models.CharField(max_length=255, blank=True)
    project = models.ForeignKey(Project, null=True, blank=True, on_delete=models.PROTECT, related_name="lines")
    fund_type = models.CharField(max_length=12, choices=Voucher.FUNDS, default=Voucher.UNRESTRICTED)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.voucher.number}: {self.account.code} Dr {self.debit} Cr {self.credit}"


class Budget(models.Model):
    fy_start_year = models.PositiveIntegerField("Financial year (start year)", help_text="e.g. 2026 for FY 2026-27")
    project = models.ForeignKey(Project, null=True, blank=True, on_delete=models.CASCADE, related_name="budgets",
                                help_text="Leave blank for the organisation's core (unrestricted) budget")
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="budgets",
                                limit_choices_to={"is_group": False, "type__in": ["INCOME", "EXPENSE"]})
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        unique_together = [("fy_start_year", "project", "account")]
        ordering = ["-fy_start_year", "project__code", "account__code"]

    def __str__(self):
        return f"FY{self.fy_start_year} {self.project or 'Core'} {self.account.code}: {self.amount}"
