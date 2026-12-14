# BBF NGO Accounts — Accounting, Grants & Payroll ERP

Built for **Bright Bangladesh Forum (BBF), Chattogram** with Django (MVT).

## Start (macOS)
```bash
cd ~/Downloads && unzip -oq bbf_ngo_accounts.zip && cd bbf_ngo_accounts && bash run.sh
```
The first run needs internet (installs Django into `.venv`) and takes ~1 minute. Later runs: `cd ~/Downloads/bbf_ngo_accounts && bash run.sh`.
Browser opens at http://127.0.0.1:8000

| User | Password | Role |
|---|---|---|
| admin | admin123 | Full administrator |
| accountant | accountant123 | Accountant |
| dataentry | entry123 | Data entry (needs approval) |
| hr | hr12345 | HR & payroll |
| auditor | audit123 | Read-only reports + audit |

**Change the admin password after the first login (top-right menu → My profile).**

## Going live with real data
1. Settings → *Reset data* (type `DELETE ALL`) to remove demo transactions — or start clean: delete `db.sqlite3` and `.venv/.seeded`, then `bash run.sh --no-demo`.
2. Review the Chart of accounts (add your real bank accounts).
3. Chart of accounts → *Opening balances* (from last audited balance sheet).
4. Add donors, projects, employees; create a login for every staff member.

## What it does
- **Simple entry**: Record income / Record expense / Transfer — vouchers, journal and ledgers are generated automatically (double entry, always balanced). AIT & VDS deduction at source on payments.
- **Maker–checker**: entries by users without approval rights wait in *Approvals*. Posted vouchers are never deleted — only voided with a reason.
- **Fund accounting**: restricted (donor/project) vs unrestricted funds, NGOAB FD-6 mother account flow.
- **Reports** (filter, print/PDF, Excel): Income & Expenditure (with restricted/unrestricted + previous year), Balance Sheet, Receipts & Payments, Trial Balance, Journal/Day Book, General Ledger, Cash Book, Bank Book, Project-wise & Donor-wise statements, Changes in Fund Balances, Budget vs Actual.
- **Payroll**: salary structure (basic/house rent/medical/conveyance), PF (employee + employer), income-tax TDS projection (Income Tax Act 2023, configurable slabs), festival bonus, gratuity provision, leave-without-pay, staff advances with auto recovery, pro-rata for joiners, payslips, salary register, bank advice, PF & TDS reports — posted to accounts by project.
- **Users & roles** created from the UI; **audit trail** of every create/update/delete/approve/void/login with old → new values and IP.
- **Period lock** (year-end closing) and Bangladesh FY (July–June).

Tax slabs and payroll rules are editable under *Payroll & tax rules* — verify them with your tax adviser after each budget.

## Backup
Your data is the single file `db.sqlite3`. Copy it somewhere safe regularly.

## Server deployment (AWS EC2, Ubuntu)
On a fresh Ubuntu server:
```bash
curl -fsSL https://raw.githubusercontent.com/austroboy/bbf_ngo_accounting/main/deploy/setup_server.sh | bash
```
It installs everything (gunicorn + nginx), sets a random admin password, daily backups to `/opt/bbf/backups`.
Later updates after `git push`: `bash /opt/bbf/deploy/update.sh`
