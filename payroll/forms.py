import datetime as dt

from django import forms
from django.db.models import Q

from accounting.forms import AccountChoice
from accounting.models import Account
from core.fiscal import today
from core.forms import StyledMixin

from .models import (Department, Designation, Employee, LeaveRecord, PayrollRun, PayrollSettings, StaffAdvance,
                     TaxSlab)


class EmployeeForm(StyledMixin, forms.ModelForm):
    gross_helper = forms.DecimalField(label="Quick: monthly gross (auto-split)", required=False,
                                      help_text="Type a gross salary and press 'Split' to fill basic & allowances from payroll settings.")

    class Meta:
        model = Employee
        exclude = ["created_at"]
        widgets = {"date_of_birth": forms.DateInput(), "joining_date": forms.DateInput(),
                   "confirmation_date": forms.DateInput(), "exit_date": forms.DateInput(),
                   "photo_color": forms.TextInput(attrs={"type": "color", "class": "inp color"})}


class AdvanceForm(StyledMixin, forms.ModelForm):
    paid_from = AccountChoice(Account.objects.filter(Q(is_cash=True) | Q(is_bank=True), is_group=False))

    class Meta:
        model = StaffAdvance
        fields = ["employee", "date", "amount", "purpose", "monthly_installment", "paid_from"]
        widgets = {"date": forms.DateInput()}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["employee"].queryset = Employee.objects.exclude(status__in=["RESIGNED", "TERMINATED", "RETIRED"])
        self.fields["date"].initial = today()

    def clean(self):
        c = super().clean()
        if c.get("monthly_installment") and c.get("amount") and c["monthly_installment"] > c["amount"]:
            raise forms.ValidationError("Installment cannot be more than the advance.")
        return c


class LeaveForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = LeaveRecord
        fields = ["employee", "leave_type", "start_date", "end_date", "days", "reason"]
        widgets = {"start_date": forms.DateInput(), "end_date": forms.DateInput()}

    def clean(self):
        c = super().clean()
        if c.get("start_date") and c.get("end_date") and c["end_date"] < c["start_date"]:
            raise forms.ValidationError("End date is before start date.")
        return c


class RunForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = PayrollRun
        fields = ["run_type", "year", "month", "title", "notes"]
        widgets = {"month": forms.Select(choices=[(i, dt.date(2000, i, 1).strftime("%B")) for i in range(1, 13)])}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        t = today()
        self.fields["year"].initial = t.year
        self.fields["month"].initial = t.month


class PaySettingsForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = PayrollSettings
        fields = "__all__"


class TaxSlabForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = TaxSlab
        fields = ["order", "slab_amount", "rate"]


TaxSlabFormSet = forms.modelformset_factory(TaxSlab, form=TaxSlabForm, extra=1, can_delete=True)


class DepartmentForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Department
        fields = "__all__"


class DesignationForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Designation
        fields = "__all__"
