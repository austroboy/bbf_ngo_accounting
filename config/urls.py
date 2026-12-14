from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path

from accounting import reports as R
from accounting import views as A
from core import views as C
from payroll import views as P

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("login/", auth_views.LoginView.as_view(template_name="core/login.html", redirect_authenticated_user=True), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("", C.dashboard, name="dashboard"),
    path("profile/", C.profile, name="profile"),
    # administration
    path("admin-panel/users/", C.users, name="users"),
    path("admin-panel/users/new/", C.user_edit, name="user_new"),
    path("admin-panel/users/<int:pk>/", C.user_edit, name="user_edit"),
    path("admin-panel/roles/new/", C.role_edit, name="role_new"),
    path("admin-panel/roles/<int:pk>/", C.role_edit, name="role_edit"),
    path("admin-panel/roles/<int:pk>/delete/", C.role_delete, name="role_delete"),
    path("admin-panel/audit/", C.audit_log, name="audit"),
    path("admin-panel/settings/", C.org_settings, name="org_settings"),
    path("admin-panel/reset/", C.reset_data, name="reset_data"),
    # entries
    path("income/new/", A.income_new, name="income_new"),
    path("expense/new/", A.expense_new, name="expense_new"),
    path("transfer/new/", A.transfer_new, name="transfer_new"),
    path("journal/new/", A.journal_new, name="journal_new"),
    path("vouchers/", A.voucher_list, name="voucher_list"),
    path("vouchers/approvals/", A.approvals, name="approvals"),
    path("vouchers/<int:pk>/", A.voucher_detail, name="voucher_detail"),
    path("vouchers/<int:pk>/edit/", A.journal_new, name="voucher_edit"),
    path("vouchers/<int:pk>/approve/", A.voucher_approve, name="voucher_approve"),
    path("vouchers/<int:pk>/void/", A.voucher_void, name="voucher_void"),
    path("vouchers/<int:pk>/delete/", A.voucher_delete, name="voucher_delete"),
    # masters
    path("accounts/", A.accounts, name="accounts"),
    path("accounts/new/", A.account_edit, name="account_new"),
    path("accounts/<int:pk>/", A.account_edit, name="account_edit"),
    path("accounts/opening/", A.opening_balances, name="opening_balances"),
    path("donors/", A.donors, name="donors"),
    path("donors/new/", A.donor_edit, name="donor_new"),
    path("donors/<int:pk>/", A.donor_edit, name="donor_edit"),
    path("projects/", A.projects, name="projects"),
    path("projects/new/", A.project_edit, name="project_new"),
    path("projects/<int:pk>/", A.project_edit, name="project_edit"),
    path("budgets/", A.budgets, name="budgets"),
    path("budgets/new/", A.budget_edit, name="budget_new"),
    path("budgets/<int:pk>/", A.budget_edit, name="budget_edit"),
    # reports
    path("reports/", R.index, name="reports"),
    path("reports/journal/", R.journal, name="rpt_journal"),
    path("reports/ledger/", R.ledger, name="rpt_ledger"),
    path("reports/ledger/<int:pk>/", R.ledger, name="rpt_ledger_acc"),
    path("reports/cash-book/", R.cash_book, {"kind": "cash"}, name="rpt_cash"),
    path("reports/bank-book/", R.cash_book, {"kind": "bank"}, name="rpt_bank"),
    path("reports/trial-balance/", R.trial_balance, name="rpt_tb"),
    path("reports/income-expenditure/", R.income_expenditure, name="rpt_ie"),
    path("reports/balance-sheet/", R.balance_sheet, name="rpt_bs"),
    path("reports/receipts-payments/", R.receipts_payments, name="rpt_rp"),
    path("reports/projects/", R.project_statement, name="rpt_projects"),
    path("reports/donors/", R.donor_statement, name="rpt_donors"),
    path("reports/funds/", R.fund_statement, name="rpt_funds"),
    # payroll
    path("payroll/", P.home, name="payroll"),
    path("payroll/employees/", P.employees, name="employees"),
    path("payroll/employees/new/", P.employee_edit, name="employee_new"),
    path("payroll/employees/<int:pk>/", P.employee_detail, name="employee_detail"),
    path("payroll/employees/<int:pk>/edit/", P.employee_edit, name="employee_edit"),
    path("payroll/advances/", P.advances, name="advances"),
    path("payroll/leaves/", P.leaves, name="leaves"),
    path("payroll/leaves/<int:pk>/delete/", P.leave_delete, name="leave_delete"),
    path("payroll/runs/", P.runs, name="runs"),
    path("payroll/runs/<int:pk>/", P.run_detail, name="run_detail"),
    path("payroll/runs/<int:pk>/payslips/", P.run_payslips, name="run_payslips"),
    path("payroll/runs/<int:pk>/bank-advice/", P.bank_advice, name="bank_advice"),
    path("payroll/runs/<int:pk>/register/", P.register, name="register"),
    path("payroll/payslip/<int:pk>/", P.payslip, name="payslip"),
    path("payroll/pf/", P.pf_statement, name="pf_statement"),
    path("payroll/tax/", P.tax_report, name="tax_report"),
    path("payroll/settings/", P.pay_settings, name="pay_settings"),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

admin.site.site_header = "NGO Accounts — technical admin"
