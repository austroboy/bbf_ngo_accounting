from decimal import Decimal

from django import forms
from django.db.models import Q

from core.fiscal import today
from core.forms import StyledMixin

from .models import Account, Budget, Donor, Project, Voucher


def money_qs():
    return Account.objects.filter(Q(is_cash=True) | Q(is_bank=True), is_group=False, active=True)


class AccountChoice(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.code} — {obj.name}"


class GroupedAccountChoice(AccountChoice):
    """Select rendered with <optgroup> per account group (choices set per form instance)."""


def group_choices(field):
    groups = {}
    for a in field.queryset.select_related("parent"):
        key = a.parent.name if a.parent else a.get_type_display()
        groups.setdefault(key, []).append((a.pk, f"{a.code} — {a.name}"))
    field.widget.choices = [("", "— select —")] + [(g, items) for g, items in groups.items()]


class _EntryBase(StyledMixin, forms.Form):
    date = forms.DateField(initial=today, widget=forms.DateInput())
    amount = forms.DecimalField(min_value=Decimal("0.01"), max_digits=16, decimal_places=2,
                                widget=forms.NumberInput(attrs={"step": "0.01", "placeholder": "0.00", "class": "inp amt"}))
    project = forms.ModelChoiceField(Project.objects.filter(active=True), required=False, empty_label="— No project (core / general) —")
    donor = forms.ModelChoiceField(Donor.objects.filter(active=True), required=False, empty_label="— None —")
    fund_type = forms.ChoiceField(choices=Voucher.FUNDS, initial=Voucher.UNRESTRICTED,
                                  help_text="Restricted = can only be used for the donor's / project's purpose.")
    party = forms.CharField(required=False, max_length=150)
    payment_mode = forms.ChoiceField(choices=Voucher.MODES, initial="CASH")
    reference = forms.CharField(required=False, max_length=80, label="Cheque / Trx / Money-receipt no.")
    narration = forms.CharField(required=False, widget=forms.Textarea, label="Description / narration")
    attachment = forms.FileField(required=False, help_text="Scan of bill, money receipt, invoice (PDF / image)")

    def clean(self):
        c = super().clean()
        if c.get("project") and c.get("fund_type") == Voucher.UNRESTRICTED and not self.errors:
            # a project entry is restricted by default unless the user insists
            pass
        if c.get("project") and not c.get("donor"):
            c["donor"] = c["project"].donor
        return c


class IncomeForm(_EntryBase):
    received_in = AccountChoice(money_qs(), label="Received in (cash / bank)", empty_label="— select cash / bank —")
    head = GroupedAccountChoice(
        Account.objects.filter(is_group=False, active=True, type__in=[Account.INCOME, Account.LIABILITY, Account.FUND])
        .exclude(is_cash=True).exclude(is_bank=True), label="Income head")

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["party"].label = "Received from"
        group_choices(self.fields["head"])
        self.order_fields(["date", "head", "amount", "received_in", "payment_mode", "reference", "donor", "project",
                           "fund_type", "party", "narration", "attachment"])


class ExpenseForm(_EntryBase):
    paid_from = AccountChoice(money_qs(), label="Paid from (cash / bank)", empty_label="— select cash / bank —")
    head = GroupedAccountChoice(
        Account.objects.filter(is_group=False, active=True, type__in=[Account.EXPENSE, Account.ASSET, Account.LIABILITY])
        .exclude(is_cash=True).exclude(is_bank=True), label="Expense head")
    ait_percent = forms.DecimalField(label="Tax deducted at source (AIT) %", required=False, min_value=0, max_value=100,
                                     initial=0, widget=forms.NumberInput(attrs={"step": "0.01"}))
    vds_percent = forms.DecimalField(label="VAT deducted at source (VDS) %", required=False, min_value=0, max_value=100,
                                     initial=0, widget=forms.NumberInput(attrs={"step": "0.01"}))

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["party"].label = "Paid to (payee / supplier)"
        group_choices(self.fields["head"])
        self.order_fields(["date", "head", "amount", "paid_from", "payment_mode", "reference", "project", "donor",
                           "fund_type", "party", "ait_percent", "vds_percent", "narration", "attachment"])


class TransferForm(StyledMixin, forms.Form):
    date = forms.DateField(initial=today, widget=forms.DateInput())
    from_account = AccountChoice(money_qs(), label="From (cash / bank)")
    to_account = AccountChoice(money_qs(), label="To (cash / bank)")
    amount = forms.DecimalField(min_value=Decimal("0.01"), max_digits=16, decimal_places=2,
                                widget=forms.NumberInput(attrs={"step": "0.01", "class": "inp amt"}))
    payment_mode = forms.ChoiceField(choices=Voucher.MODES, initial="CHEQUE")
    reference = forms.CharField(required=False, label="Cheque / Trx no.")
    narration = forms.CharField(required=False, widget=forms.Textarea)

    def clean(self):
        c = super().clean()
        if c.get("from_account") and c.get("from_account") == c.get("to_account"):
            raise forms.ValidationError("From and To accounts must be different.")
        return c


class JournalHeaderForm(StyledMixin, forms.Form):
    date = forms.DateField(initial=today, widget=forms.DateInput())
    narration = forms.CharField(widget=forms.Textarea, required=True)
    reference = forms.CharField(required=False)
    donor = forms.ModelChoiceField(Donor.objects.filter(active=True), required=False, empty_label="— None —")
    attachment = forms.FileField(required=False)


class AccountForm(StyledMixin, forms.ModelForm):
    parent = AccountChoice(Account.objects.filter(is_group=True), required=False, label="Under group")

    class Meta:
        model = Account
        fields = ["code", "name", "type", "parent", "is_group", "is_cash", "is_bank", "bank_name", "bank_account_no",
                  "bank_branch", "description", "active"]

    def clean(self):
        c = super().clean()
        p = c.get("parent")
        if p and c.get("type") and p.type != c["type"]:
            raise forms.ValidationError(f"The group '{p.name}' is of type {p.get_type_display()} — the account must be the same type.")
        if self.instance.pk and self.instance.is_system and c.get("code") != self.instance.code:
            raise forms.ValidationError("System account codes cannot be changed (they are used by payroll).")
        if self.instance.pk and c.get("is_group") and self.instance.lines.exists():
            raise forms.ValidationError("This account has entries; it cannot be turned into a group.")
        if (c.get("is_cash") or c.get("is_bank")) and c.get("type") != Account.ASSET:
            raise forms.ValidationError("Cash and bank accounts must be of type Asset.")
        return c


class DonorForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Donor
        fields = "__all__"


class ProjectForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Project
        fields = "__all__"
        widgets = {"start_date": forms.DateInput(), "end_date": forms.DateInput(),
                   "color": forms.TextInput(attrs={"type": "color", "class": "inp color"})}


class BudgetForm(StyledMixin, forms.ModelForm):
    account = AccountChoice(Account.objects.filter(is_group=False, type__in=[Account.INCOME, Account.EXPENSE]))

    class Meta:
        model = Budget
        fields = ["fy_start_year", "project", "account", "amount", "note"]
