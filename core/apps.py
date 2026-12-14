from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"

    def ready(self):
        from django.contrib.auth.models import User
        from django.db.models.signals import post_save

        from accounting.models import Account, Budget, Donor, Project, Voucher
        from payroll.models import (Department, Designation, Employee, LeaveRecord, PayrollRun, PayrollSettings,
                                    StaffAdvance, TaxSlab)

        from . import audit
        from .models import Organization, Role, UserProfile

        audit.register(Organization, Role, UserProfile, User, Account, Donor, Project, Voucher, Budget, Employee,
                       StaffAdvance, LeaveRecord, PayrollRun, PayrollSettings, TaxSlab, Department, Designation)

        def ensure_profile(sender, instance, created, **kw):
            if created:
                UserProfile.objects.get_or_create(user=instance)
        post_save.connect(ensure_profile, sender=User, dispatch_uid="ensure_profile")
