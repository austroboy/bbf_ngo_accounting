from django.conf import settings
from django.db import models


class Organization(models.Model):
    """Single row holding the organisation's profile and accounting policies."""
    name = models.CharField(max_length=200, default="Bright Bangladesh Forum")
    short_name = models.CharField(max_length=30, default="BBF")
    tagline = models.CharField(max_length=200, blank=True, default="A society free from discrimination, violence and poverty")
    address = models.TextField(blank=True, default="154/F, A. S. M Jeddah Complex (3rd Floor), Hafez Nogor, East Bakalia, Chattogram 4000")
    phone = models.CharField(max_length=100, blank=True, default="+88-031-2555901, +88-031-2555902")
    email = models.CharField(max_length=100, blank=True, default="bbf_bd@yahoo.com")
    website = models.CharField(max_length=100, blank=True, default="brightbangladeshforum.org")
    ngoab_reg_no = models.CharField("NGOAB registration no.", max_length=60, blank=True)
    social_welfare_reg_no = models.CharField("Social Welfare registration no.", max_length=60, blank=True)
    tin = models.CharField("e-TIN", max_length=40, blank=True)
    bin = models.CharField("VAT BIN", max_length=40, blank=True)
    logo = models.FileField(upload_to="org/", blank=True, null=True)
    currency_symbol = models.CharField(max_length=5, default="৳")
    fy_start_month = models.PositiveSmallIntegerField(
        "Financial year starts in month", default=7,
        help_text="Bangladesh financial year starts in July (7).")
    lock_date = models.DateField(
        "Books locked up to", null=True, blank=True,
        help_text="No voucher can be created, edited or voided on or before this date (period closing).")
    require_approval = models.BooleanField(
        "Maker–checker approval", default=True,
        help_text="Entries by users without approval right stay 'Pending' until an approver checks them.")
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


PERMISSIONS = [
    ("entry", "Income & expense entry", "bi-pencil-square"),
    ("journal", "Journal & contra vouchers", "bi-journal-text"),
    ("approve", "Approve / void vouchers", "bi-patch-check"),
    ("reports", "View financial reports", "bi-graph-up"),
    ("masters", "Accounts, donors, projects & budgets", "bi-diagram-3"),
    ("payroll", "Payroll & HR", "bi-people"),
    ("users", "Manage users & roles", "bi-person-gear"),
    ("audit", "View audit trail", "bi-shield-check"),
    ("settings", "Organization settings & period lock", "bi-gear"),
]


class Role(models.Model):
    name = models.CharField(max_length=60, unique=True)
    description = models.CharField(max_length=200, blank=True)
    can_entry = models.BooleanField(default=False)
    can_journal = models.BooleanField(default=False)
    can_approve = models.BooleanField(default=False)
    can_reports = models.BooleanField(default=False)
    can_masters = models.BooleanField(default=False)
    can_payroll = models.BooleanField(default=False)
    can_users = models.BooleanField(default=False)
    can_audit = models.BooleanField(default=False)
    can_settings = models.BooleanField(default=False)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def granted(self):
        return [(c, label, icon) for c, label, icon in PERMISSIONS if getattr(self, f"can_{c}")]


class UserProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    role = models.ForeignKey(Role, null=True, blank=True, on_delete=models.SET_NULL)
    designation = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=30, blank=True)

    def __str__(self):
        return f"{self.user.username} ({self.role or 'No role'})"


class AuditLog(models.Model):
    ACTIONS = [
        ("create", "Created"), ("update", "Updated"), ("delete", "Deleted"),
        ("approve", "Approved"), ("void", "Voided"), ("post", "Posted"),
        ("login", "Logged in"), ("logout", "Logged out"), ("login_failed", "Login failed"),
        ("other", "Other"),
    ]
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    username = models.CharField(max_length=150, blank=True)
    action = models.CharField(max_length=20, choices=ACTIONS)
    model_name = models.CharField(max_length=80, blank=True)
    object_id = models.CharField(max_length=40, blank=True)
    object_repr = models.CharField(max_length=255, blank=True)
    changes = models.JSONField(default=dict, blank=True)
    ip_address = models.CharField(max_length=60, blank=True)

    class Meta:
        ordering = ["-timestamp"]

    def __str__(self):
        return f"{self.timestamp:%Y-%m-%d %H:%M} {self.username} {self.action} {self.object_repr}"
