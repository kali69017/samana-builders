# Samana Builders - Real Estate Management ERP

Django 6.0.7 ERP plus corporate website. SQLite for development, PostgreSQL 16 for production. `CLAUDE.md` remains the long-form project context. This file is the current operating guide for agents and operators.

Last updated: 2026-12-04.

## Production status

The production release is live.

- Production host app directory: `/opt/samana`
- Remote: `https://github.com/kali69017/samana-builders.git`
- Branch: `main`
- Current production release commit: `f6243b5`
- Previous release commit with the account-head transaction fix: `b797625`
- Earlier release commit with maker-checker: `58408d9`
- Earlier release commit with the legacy finance conversion fix: `7149a83`
- Postgres container: `samana-db-1`
- Database name and user: both `samana`
- Services: `db`, `web`, `worker`, `scheduler`, `caddy`
- Public site: `https://samanabuilders.com/`
- Production was wiped on 2026-11-22 and has since received live business data.
- Current production state on 2026-12-04: 5 users, 4 customers, 4 bookings, 13 payments, 18 vouchers, 31 account heads, 104 migrations and 0 expense categories.
- Production superuser username: `superadmin`. The password is not recorded here.
- Finance integrity check passed after the latest deploy with posted debit equal to posted credit and Customer Advances 0.00.
- Expense categories are still empty. Create the real categories in the ERP.
- Pre-deploy backups for the latest releases:
  - `/root/backups/samana-before-account-head-fix-2026-11-23-104349.dump`, 330K.
  - `/root/backups/samana-before-ledger-contra-2026-11-23-113343.dump`, 331K.
- The 2026-11-22 wipe backup remains at `/root/backups/samana-before-wipe-2026-11-22-134148.dump`, 344K.
- The host cron backup is installed and was manually tested.

## Environment (Windows development)

- Working venv: `D:\samana\.venv312\Scripts\python.exe`, Python 3.12.
- The in-repo `.venv312` is incomplete. Do not use it for AI-backed tests.
- Always clear `PYTHONPATH` before running Django commands.
- Set `DJANGO_DEBUG=True` for local server and test runs, otherwise HTTPS redirects break the suite.
- `.env` is ignored and contains live provider credentials. Never print it, commit it or copy values into reports, tests or chat.
- `.env.example` contains placeholders only.
- Development uses `db.sqlite3`; production uses PostgreSQL selected by `DB_ENGINE=postgres`.
- SQLite is configured with `timeout=20`, `PRAGMA journal_mode=WAL` and `transaction_mode=IMMEDIATE`.
- WAL creates `db.sqlite3-wal` and `db.sqlite3-shm`. These are ignored.
- Test database is in memory by default.

## Commands

```powershell
$env:PYTHONPATH=$null
$env:DJANGO_DEBUG='True'
$env:EMAIL_ENABLED='False'
$env:SENDPK_ENABLED='False'
$env:WHATSAPP_ENABLED='False'

D:\samana\.venv312\Scripts\python.exe manage.py test
D:\samana\.venv312\Scripts\python.exe manage.py test finance.tests_customer_liability
D:\samana\.venv312\Scripts\python.exe manage.py makemigrations --check --dry-run
D:\samana\.venv312\Scripts\python.exe manage.py migrate
D:\samana\.venv312\Scripts\python.exe manage.py finance_integrity_check
D:\samana\.venv312\Scripts\python.exe manage.py convert_to_customer_liability --dry-run
D:\samana\.venv312\Scripts\python.exe manage.py process_notification_queue --dry-run
D:\samana\.venv312\Scripts\python.exe manage.py retry_failed_notifications --dry-run
```

Last full suite before the ledger contra-account change: 1,298 tests, OK. Finance suite after the change: 284 tests, OK. The full suite has not been rerun after the contra-account change. Full runtime is roughly 15 to 25 minutes depending on disk and WAL state.

Default local login: `admin` / `admin123`. Staff land on `/dashboard/`, customers on `/portal/`.

## Repository rules

- Do not commit databases, backups, WAL files, reports, screenshots, `.env` or probe scripts.
- `.gitignore` covers `db.sqlite3`, `db.*.sqlite3`, `db.sqlite3.*`, `*.sqlite3-wal`, `*.sqlite3-shm`, `*.dump`, `e2e-report/`, `e2e2-report/`, `release-report/`, `*probe*.py`, `.playwright-mcp/` and `.env`.
- No generated database file was tracked when this was last audited.
- `release-report/` holds release evidence and is intentionally ignored.
- Do not print secrets, tokens, passwords, phone numbers or CNIC values in reports.
- Test fixtures use synthetic phone and CNIC values.
- No em dashes in newly written code, templates, docs or messages.
- Do not push without explicit instruction from the user.

## Architecture

- `core/views.py` is the ERP page hub. Check it first when customer, booking, payment, delivery, voucher or portal pages misbehave.
- `samana_erp/urls.py` routes the main ERP pages. `finance/urls.py`, `notifications/urls.py`, `expenses/urls.py` and `hr/urls.py` hold their own routes.
- Domain models live in `customers/`, `properties/`, `bookings/`, `payments/`, `finance/`, `expenses/`, `notifications/` and `hr/`.
- DRF ViewSets are registered through `api/urls.py`.
- Roles come from `core/permissions.py` and `core/models.py::UserProfile`. A Django superuser always counts as `super_admin`.
- `frontend/dist/` is a compiled artifact with no React source in this repository.
- The corporate site is server-rendered Django templates.

## Finance and accounting

Customer-liability accounting replaced cash basis.

Final posting map:

| Entity | Event | Debit | Credit |
|---|---|---|---|
| Payment | Received before delivery, any booking status | Selected cash or bank | 2.1.1 Customer Advances & Bookings |
| Payment | Received on or after delivery date | Selected cash or bank | 4.1.1 Plot Sales Revenue |
| Refund | Paid before delivery | 2.1.1 Customer Advances & Bookings | Selected cash or bank |
| Refund | Paid on or after delivery date | 4.1.1 Plot Sales Revenue | Selected cash or bank |
| Booking delivery | Marked delivered | 2.1.1 Customer Advances & Bookings | 4.1.1 Plot Sales Revenue |
| Booking | Created, confirmed, cancelled or reopened | No voucher | No voucher |
| Installment | Raised or paid | No voucher | No voucher |
| Expense | Paid | Selected expense account | Selected cash or bank |
| Expense | Approved unpaid | Selected expense account | 2.1.3 Accounts Payable |
| Project Cost | Paid | Selected expense account | Selected cash or bank |
| Office Expense | Paid | Selected expense account | Selected cash or bank |
| Salary Payment | Paid | 5.1.3 Salaries | Selected cash or bank |

Chart of accounts:

- Five roots: Assets, Liabilities, Capital, Revenue, Expenses.
- Cash: `1.1.1.1`, role `cash_default`.
- Bank: `1.1.1.2`, role `bank_default`.
- Accounts Receivable: `1.1.2.1`, role `receivable`.
- Customer Advances & Bookings: `2.1.1`, role `customer_advances`.
- Refunds Payable: `2.1.2`, role `refunds`.
- Accounts Payable: `2.1.3`, role `payable`.
- Revenue: `4.1.1`, role `revenue`.
- The old Fixed Assets head `1.2.5 Advances & Bookings` is removed by data migration.
- Production currently has 31 account heads.

### Ledger contra account column

- The ledger report shows a dedicated `Contra Account` column after `Account`.
- The column is present in the ERP page, the PDF export and the Excel export.
- For each ledger row, it lists the other account or accounts on the same voucher, excluding the row's own account.
- Multi-line vouchers show every other account, de-duplicated and sorted by account code.
- The existing `Account` column and every debit, credit, opening, running and closing balance calculation are unchanged.
- No schema or migration change.
- Core logic: `finance/reports.py::build_ledger_report` and `_contra_accounts_by_voucher`.
- UI: `templates/finance/ledger.html`.
- PDF: `templates/finance/ledger_pdf.html`.
- Excel: `finance/views.py::ledger_export_excel_view`.
- Tests: `finance.tests_reports` and `finance.tests_ui`.

### Account head edits

- `finance/models.py::AccountHead.save` wraps the update path in `transaction.atomic()`.
- This fixes a PostgreSQL-only 500 from `select_for_update()` running outside a transaction.
- The failure was reproducible on `/finance/account-heads/<id>/edit/` when saving a normal name change.
- Regression test: `finance.tests_ui.AccountHeadEditTransactionTests.test_edit_head_name_uses_a_transaction`.

`finance_integrity_check` checks:

- Posted debits equal posted credits.
- No posted lines on level 1 roots.
- No unbalanced posted vouchers.
- Customer Advances equals posted payments minus posted refunds for undelivered bookings.

## Booking delivery

- `Booking.delivery_date` and `Booking.delivered_by` are nullable schema fields.
- Delivery is allowed for confirmed, active or completed bookings, by super_admin, admin or management.
- Delivery date defaults to today and cannot be in the future.
- An unpaid balance shows a warning and requires the explicit confirmation checkbox. Delivery is still allowed.
- Delivery sets status to completed, records the delivery date and poster, and posts net advances to revenue in one transaction.
- Delivery is idempotent on `('BookingDelivery', booking id)` and cannot run twice.
- No undo exists.
- `templates/booking_deliver.html` and `core/views.py::booking_deliver_view` implement the page.
- API action: `POST /api/bookings/<id>/deliver/`.
- Delivery state on production after the 2026-11-22 wipe: no bookings exist.

## Employee deletion

- Employees with salary slips cannot be deleted.
- `hr/models.py::Employee.delete` raises `ValidationError` when `salary_slips` exist.
- `hr/views.py::employee_delete_view` blocks the action and shows a clear message.
- Set the employee status to Resigned or Terminated instead.
- This prevents cascade removal of `SalaryPayment` and `SalarySlip` while a posted salary voucher remains.
- Regression tests: `hr.tests.EmployeeModelTest.test_employee_with_salary_slip_cannot_be_deleted`, `hr.tests.PayrollWorkflowTest.test_employee_delete_view_blocks_payroll_history` and `hr.tests.PayrollWorkflowTest.test_employee_without_payroll_still_deletes`.

The pre-release delivery state below is historical and no longer applies after the 2026-11-22 wipe.

Production pre-release delivery state was recorded in `release-report/booking-delivery-state.txt`:

- BKG-00006 active, 0 advances.
- BKG-00007 active, 94,444.45 advances.
- BKG-00008 active, 46,484.40 advances.
- BKG-00009 active, 20,000.00 advances.
- BKG-00010 completed, 65,179.05 advances, no delivery date. This was the only completed booking without delivery.
- BKG-00011 pending, 50,000.00 advances.
- BKG-00012 pending, 1,500.00 advances.
- No booking had possession date or possession taken set without a delivery date.

`release-report/deliver_existing_bookings.py` is historical and no longer applicable after the 2026-11-22 wipe. Its mapping is empty and it was not run.

## Voucher deletion

- Only manual vouchers, meaning no `reference_type` and no `reference_id`, can be deleted.
- Only super_admin and admin can delete from the ERP.
- Django admin deletion is superuser only.
- API DELETE remains 405 for every role.
- The only allowed path is `Voucher.delete_manual_voucher(user, reason)`.
- Reason is required and must be at least 5 characters.
- The flow is POST only, CSRF protected and atomic.
- `VoucherDeletionLog` stores the number, type, date, narration, status, total, full lines, copied audit history, creator, deleter, timestamp and reason.
- The deletion log has no foreign key to the voucher and is immutable.
- System vouchers from Payment, Refund, Expense, Project Cost, Office Expense, Salary, Booking delivery and conversions cannot be deleted. Correct the source record instead.
- A deleted voucher number is never reused, so a gap remains.
- Deleted Vouchers page is visible to super_admin and admin only.

## Notifications and customer messaging

- Notification delivery is outbox based.
- `process_notification_queue` is drained by the long-running `worker` service.
- `retry_failed_notifications` runs from the scheduler crontab.
- `Customer.do_not_contact` blocks every channel and every notification type.
- `do_not_contact_reason`, `do_not_contact_set_by` and `do_not_contact_at` record the change.
- The check runs before queueing and again before sending.
- Queue and retry workers also skip opted-out customers.
- Log status is `skipped` with reason `Skipped: customer opted out of all messages`.
- Customer list has a badge and messaging state filter.
- Django admin has a list filter and bulk Stop all messages and Allow messages actions.
- API customer fields are read only.
- Existing user channel and event preferences still apply.
- Providers are disabled in test runs by the `TESTING` guard.

Production notification worker command:

```bash
python manage.py process_notification_queue --loop --interval 10 --limit 50
```

Scheduler crontab:

```cron
0 8 * * * cd /app && python manage.py send_installment_reminders --days=7 --cooldown=6 >> /var/log/samana-reminders.log 2>&1
15 2 * * * cd /app && python manage.py retry_failed_notifications --days=2 >> /var/log/samana-retry.log 2>&1
```

The worker logs `Processed 0 queued rows` every 10 seconds. This is harmless but noisy.

## Legacy finance conversion

`convert_to_customer_liability` converts existing data without editing old vouchers. It is idempotent on `('LiabilityConversion', source voucher id)`.

It handles:

- Payment vouchers that credit Revenue and should credit Customer Advances.
- Payment vouchers that credit Accounts Receivable and should credit Customer Advances for undelivered bookings.
- Payment vouchers that credit Accounts Receivable for delivered bookings and should credit Revenue.
- Refund vouchers that debit Accounts Receivable and should debit Customer Advances before delivery.
- Refund vouchers that debit Revenue before delivery and should debit Customer Advances.
- Refund vouchers after delivery remain in Revenue.
- Payment vouchers with a paired CashBasisConversion voucher are not corrected twice. The CashBasisConversion voucher is the correction point.

Production scratch rehearsal result:

- Restored production snapshot: 5 payment vouchers crediting Accounts Receivable, 3 refund vouchers debiting Accounts Receivable.
- Dry run: 8 corrections totalling 205,000.00.
- Real run: 8 corrections.
- Revenue remained 0.00.
- Customer Advances became 151,000.00.
- Customer Advances expected was 151,000.00.
- Finance integrity check passed on scratch.
- Empty database integrity check passed.
- Both scratch databases were dropped after validation.

`convert_to_cash_basis` is deprecated. Keep it for history only. Do not run it.

## SQLite concurrency

- `OPTIONS.timeout` is 20 seconds.
- `init_command` sets `PRAGMA journal_mode=WAL`.
- `transaction_mode` is `IMMEDIATE`.
- Verified on Django 6.0.7.
- Test: `core/tests_sqlite_hardening.py`.
- Concurrent payment probe on a copy: one row, zero 500 responses, zero `database is locked`.
- Concurrent booking probe on a copy: one row, zero 500 responses, zero `database is locked`.
- The old failure was a 500 with `database is locked`.
- Notification provider calls run outside transactions. Tests: `notifications/tests_transactions.py`.

## Migrations

Current migration chain includes:

- `properties/0008` to `0014`: plot uniqueness, phase number, phase parsing, phase status, block move, phase required, feature dedupe.
- `finance/0010`: account roles and kind.
- `finance/0011`: chart of accounts seed.
- `finance/0012`: voucher cash or bank account.
- `finance/0013`: finance account links.
- `finance/0014`: expense category actions.
- `finance/0015`: customer advances liability data migration.
- `finance/0016`: `VoucherDeletionLog`.
- `bookings/0006`: booking installment accounts.
- `bookings/0007`: idempotency keys.
- `bookings/0008`: delivery fields.
- `customers/0008`: customer name length.
- `customers/0009`: do-not-contact fields.
- `expenses/0006`: finance account links.
- `notifications/0005`: retry tracking.
- `notifications/0006`: outbox statuses.
- `notifications/0007`: WhatsApp provider message ID width.
- `payments/0008`: finance account links.
- `payments/0009`: idempotency keys.

`makemigrations --check --dry-run` reports no changes as of 2026-12-04.

## Data cleanup and wipe scripts

`release-report/wipe_business_data.py` is a SQLite-only wipe utility. It was dry-run only and was not run with `--confirm`.

It keeps:

- Users, auth users, groups, permissions, group permissions, user groups and user permissions.
- `UserProfile` roles.
- `NotificationPreference`.
- `django_migrations` and `django_content_type`.
- The seeded account heads present at the time of the wipe.
- The default expense categories, if present.
- System role accounts.

It wipes all business data, vouchers, voucher audit logs, `VoucherDeletionLog`, notification logs, sessions, audits and delivery booking rows. It resets `sqlite_sequence` only for wiped tables and runs `PRAGMA foreign_key_check`.

Document numbers restart after a wipe:

- CUS-00001
- BKG-00001
- PAY-00001
- GRP-00001
- RCP-00001
- Per-type vouchers such as CR-00001
- Receipt fiscal numbers at RCP-FYxx/00001 for the new fiscal year

User IDs and account codes do not restart.

## Production deployment

Production stack:

- `db`: `postgres:16-alpine`, container `samana-db-1`, database and user `samana`.
- `web`: Gunicorn, runs `migrate --noinput` and `collectstatic --noinput` on start.
- `worker`: `python manage.py process_notification_queue --loop --interval 10 --limit 50`.
- `scheduler`: installs `deploy/crontab` and runs cron.
- `caddy`: TLS and reverse proxy.

`web`, `worker` and `scheduler` build the same repository image and use the same `x-app-env` environment.

Latest release history on 2026-11-23:

- Release commit: `f6243b5`.
- Previous commit `b797625` fixed a PostgreSQL-only 500 on account-head edit by wrapping `AccountHead.save` updates in `transaction.atomic()`.
- `f6243b5` added the ledger `Contra Account` column to the ERP page, PDF export and Excel export. No migration.
- Pre-deploy backups:
  - `/root/backups/samana-before-account-head-fix-2026-11-23-104349.dump`, 330K.
  - `/root/backups/samana-before-ledger-contra-2026-11-23-113343.dump`, 331K.
- Images rebuilt for `web`, `worker` and `scheduler`; services restarted.
- `migrate --check` reported no pending migrations.
- Finance integrity check passed with posted debit equal to posted credit and Customer Advances 0.00.
- Home page and login page returned HTTP 200.

Earlier release history on 2026-11-23:

- Release commit: `58408d9`.
- Payment vouchers post only on the transition to verified.
- Verified payments that are bounced, reversed or rejected get an idempotent `PaymentReversal` voucher.
- Posted payment amount, booking and cash/bank account are immutable.
- Payment and receipt notifications queue only on the verified transition, with an idempotency key per payment, type and channel.
- Payment verification is maker-checker. Accounts, admin and super_admin can verify. The creator cannot self-verify unless super_admin.
- `finance/reporting.py` supplies collected, customer advances, recognized revenue, expenses and profit from the ledger.
- Deprecated `AccountTransaction` API route and admin registration are removed. The model and table remain.
- Project Manager and Contractor are explicit view-only roles.
- Full suite: 1,267 tests, OK.
- Fresh migrated database integrity check passed.
- Production test data was wiped after verification. Only `superadmin` remains.

Release history on 2026-11-22:

- Release commit: `40446b4`.
- Fixes: confirmed bookings can be delivered; employees with payroll history cannot be deleted.
- Pre-deploy backup: `/root/backups/samana-before-fix-2026-11-22-131634.dump`, 344K.
- Images rebuilt for `web`, `worker` and `scheduler`; all services started.
- `migrate --check` reported no pending migrations.
- Finance integrity check passed before the wipe.
- Pre-wipe backup: `/root/backups/samana-before-wipe-2026-11-22-134148.dump`, 344K.
- Production wipe removed 441 business rows across 73 tables and deleted 3 extra users.
- Only `superadmin` remains. Its profile role is `super_admin`.
- 29 account heads, 103 migrations, 308 auth permissions and 77 content types remain.
- Expense categories are empty.
- Finance integrity check passed after the wipe with debit 0.00, credit 0.00 and Customer Advances 0.00.
- All 37 menu pages returned HTTP 200 after the wipe, with no console errors.

Historical release history on 2026-11-18:

- Pre-release dump: `/root/backups/samana-pre-release-2026-11-16.dump`.
- Final pre-clean dump: `/root/backups/samana-before-clean-start-2026-11-18-082634.dump`.
- Post-release manual dump: `/root/backups/samana-2026-11-18.dump`, about 326K.
- Empty production database was migrated.
- Superuser `superadmin` was created interactively.
- `collectstatic` copied 278 files.
- All services started.
- HTTPS returned HTTP 200 through Caddy.
- Queue and retry dry runs returned zero pending work.
- Scheduler crontab contained both the 08:00 reminder and 02:15 retry lines.
- Host backup cron installed at 02:00 with 14 day retention.

See `DEPLOY.md` for the full command sequence, rollback commands and server validation steps.

## Testing and E2E

- Last full suite before the ledger contra-account change: 1,298 tests, OK.
- Finance suite after the ledger contra-account change: 284 tests, OK.
- The full suite has not been rerun after the contra-account change.
- Python 3.12 shared venv: `D:\samana\.venv312\Scripts\python.exe`.
- Playwright uses system Chrome. Do not run `npx playwright install`, the CDN is blocked.
- Playwright runbook: `RUNBOOK.md`.
- Conventions: `tests/CONVENTIONS.md`.
- Healing patterns: `tests/HEALING.md`.
- E2E reports and screenshots are ignored.
- Release screenshots were stored in `e2e2-report/screenshots` and are not committed.
- Confirmed bug tests must not be weakened.

## Known transaction gaps

These are concurrency and atomicity risks found in the 2026-12-04 audit. They are not schema issues.

- Refund approval and processing are not fully atomic or locked on every path. Repeated or concurrent approval can change the booking balance more than once, and a refund can be marked processed before its voucher is posted.
- Expense, office expense and project cost payment save the status before posting the voucher. A failure can leave the source approved or paid without a matching ledger entry.
- Voucher API create and update are not atomic. A voucher header can be saved without all of its lines.
- Payment bounce API saves the payment status before updating its receipts.
- Web booking create does not lock the plot. The API path does. Concurrent web creates can double-book a plot.
- Booking cancel, confirm, transfer and reopen update the plot and booking in separate steps.
- ID number generators hold the row lock only while reading the last number. If the caller has no outer transaction, two concurrent creates can collide.
- `post_source_voucher` checks for an existing voucher outside its atomic block. The unique constraint prevents duplicates, but the losing request can get an error.

## Known open items

- Delivery has no undo.
- Cancellation has no forfeiture rule. Advances remain in Customer Advances until refunded.
- System vouchers cannot be deleted.
- Per-customer receivable balances are not tracked in the ledger.
- Manual journals posted directly to Customer Advances can make the integrity check fail by design.
- SQLite concurrent writes are hardened, but production uses PostgreSQL.
- Worker logs zero-row polling every 10 seconds.
- Expense categories are still empty. Create the categories used by the business.
- The pre-wipe production data is preserved in `/root/backups/samana-before-wipe-2026-11-22-134148.dump`.
