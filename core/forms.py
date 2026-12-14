from django import forms
from django.contrib.auth.models import User

from .models import Organization, Role, UserProfile


class StyledMixin:
    """Adds the app's input classes to every widget."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        for name, f in self.fields.items():
            w = f.widget
            if isinstance(w, forms.CheckboxInput):
                w.attrs.setdefault("class", "chk")
            elif isinstance(w, (forms.Select, forms.SelectMultiple)):
                w.attrs.setdefault("class", "inp sel")
            else:
                w.attrs.setdefault("class", "inp")
            if isinstance(w, forms.DateInput):
                w.input_type = "date"
                w.format = "%Y-%m-%d"
            if isinstance(w, forms.Textarea):
                w.attrs["rows"] = 2


class OrganizationForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Organization
        exclude = ["updated_at"]
        widgets = {"lock_date": forms.DateInput()}


class RoleForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Role
        fields = "__all__"


class UserForm(StyledMixin, forms.ModelForm):
    role = forms.ModelChoiceField(queryset=Role.objects.all(), required=False)
    designation = forms.CharField(required=False)
    phone = forms.CharField(required=False)
    password = forms.CharField(widget=forms.PasswordInput(render_value=False), required=False,
                               help_text="Leave blank to keep the current password.")
    is_superuser = forms.BooleanField(label="Full administrator (all access)", required=False)

    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email", "is_active", "is_superuser"]

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        if self.instance.pk:
            prof = getattr(self.instance, "profile", None)
            if prof:
                self.fields["role"].initial = prof.role_id
                self.fields["designation"].initial = prof.designation
                self.fields["phone"].initial = prof.phone
        else:
            self.fields["password"].required = True
            self.fields["password"].help_text = "At least 6 characters."

    def save(self, commit=True):
        user = super().save(commit=False)
        if self.cleaned_data.get("password"):
            user.set_password(self.cleaned_data["password"])
        user.is_staff = user.is_superuser
        user.save()
        prof, _ = UserProfile.objects.get_or_create(user=user)
        prof.role = self.cleaned_data.get("role")
        prof.designation = self.cleaned_data.get("designation", "")
        prof.phone = self.cleaned_data.get("phone", "")
        prof.save()
        return user


class ProfilePasswordForm(StyledMixin, forms.Form):
    old_password = forms.CharField(widget=forms.PasswordInput)
    new_password = forms.CharField(widget=forms.PasswordInput, min_length=6)
    confirm = forms.CharField(widget=forms.PasswordInput)

    def clean(self):
        c = super().clean()
        if c.get("new_password") != c.get("confirm"):
            raise forms.ValidationError("New passwords do not match.")
        return c
