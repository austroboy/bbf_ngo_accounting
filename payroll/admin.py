from django.contrib import admin

from .models import (Department, Designation, Employee, LeaveRecord, PayrollRun, PayrollSettings, Payslip,
                     StaffAdvance, TaxSlab)

admin.site.register([Department, Designation, Employee, LeaveRecord, PayrollRun, PayrollSettings, Payslip,
                     StaffAdvance, TaxSlab])
