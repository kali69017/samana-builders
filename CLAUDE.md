# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Git identity — personal account only (set 2026-12-30)

**Every git operation on this repo goes through the personal GitHub account
`kali69017`. The work account `alikashif-ai` must never be used here.** The two are
deliberately kept apart: `alikashif-ai` is employer-linked, this is personal client
work. It would fail anyway — that account has only `READ` on
`kali69017/samana-builders`.

The repo is already wired for it. Local config overrides the `gh` credential helper
with the Windows `manager` helper, which resolves the stored credential for
`kali69017`:

```bash
# .git/config — an empty value clears the inherited gh helper, then manager wins
credential.https://github.com.helper =
credential.https://github.com.helper = manager

printf 'protocol=https\nhost=github.com\n\n' | git credential fill   # => username=kali69017
```

Two things that will catch you out:

- **`gh` CLI is NOT covered by this.** The credential override applies to `git`
  only; `gh` still runs as its *active* account, which is `alikashif-ai`. Prefer
  plain `git` here. A `gh pr`/`gh issue`/`gh api` call needs an explicit
  `gh auth switch --user kali69017` first — and a switch back after.
- **Never "fix" an auth failure with `gh auth switch` as a reflex.** It is
  machine-wide and would silently make the user's *work* repos push as personal.

Commit authorship is already correct and needs no action: history is authored as
`Ali Kashif <76120472+kali69017@users.noreply.github.com>`. "Ali Kashif" is only a
display name — GitHub attributes commits by email, and that address is
`kali69017`'s.

Separately and still in force: **do not push or deploy without the user's explicit
say-so.** This section governs *which identity* pushes, not *whether* to push.

## Overview

Real Estate Management ERP + corporate website for Samana Builders & Developers. Django 6.0 + Django REST Framework backend serving two frontends: a server-rendered ERP (Django templates) and a corporate marketing site (also Django templates, with a compiled React build artifact in `frontend/dist/`). SQLite for dev, PostgreSQL for production.

> Current operating guide: `AGENTS.md`.
> Current production release: `a9d854a` on **`main`** (deployed 2026-12-27). The
> old rollback hazard is gone — `git pull origin main` on the server is now correct.
> Production was wiped on 2026-11-22 and has since received live business data.
> `AGENTS.md` remains the authoritative current operating guide.

## Handed over clean (2026-12-27) — empty database, one superadmin

Production was rebuilt from scratch for client delivery. **Full backup taken first and
verified** in `/root/pre-delivery-backup/` (stamp `20261227-192254`): custom-format dump (86
tables), a plain-SQL fallback, both media volumes, and the `.env`. That directory is **not**
touched by the nightly prune, unlike `/root/backups`, whose pre-wipe dumps age out after 14
days — so it is the permanent copy of everything that existed before handover.

**The database was dropped and rebuilt from migrations rather than emptied table by table.**
Across 86 tables with foreign keys, selective deletion leaves orphans and leaves every ID
sequence where it was; `DROP DATABASE` + `migrate` cannot. The client's first customer is
`CUS-00001` again.

What went: 6 users, 5 customers, 5 projects, 5 plots, 5 bookings, 15 payments, 5 receipts,
2 refunds, 19 vouchers / 38 lines, 9 expenses, 3 employees, 12 leads, 274 audit entries, 54
notification logs, and all 25 uploaded files from both media volumes.

What stayed, because the ERP does not function without it:

- **29 account heads**, seeded by `finance/0011`. All **10 system-role accounts** are present
  and all are leaves — verified explicitly, because `VoucherLine.clean` posts to leaves only
  and a non-leaf system account is what produced the payroll 500 in December.
- One fewer head than before the wipe: the stray `Hamza Sharif` account someone had created
  under a system account is gone, and `AccountHead.clean` now refuses to recreate it.
- `CompanySettings` (singleton, recreated by `load()`).

Login: **`superadmin`**, role `super_admin`, with an explicit `UserProfile` — a superuser is
treated as super_admin regardless, but an account with no profile is what
`audit_dashboard_access` exists to flag.

Verified after: 116 migrations applied / 0 pending, 86 tables, every business table at 0,
`finance_integrity_check` passes, 13 ERP pages return 200 including the create forms, all five
containers up, no errors once the startup migrate race settled.

**Outbound providers remain ON and the `.env` holds the client's own accounts and balances**
(owner confirmed, 2026-12-27) — email, SendPK and WhatsApp all live, SendPK reading 4,884 PKR.
The client's first real customer therefore gets a genuine welcome email and SMS.

## Outbound providers switched ON (2026-12-27) — all three delivering

`EMAIL_ENABLED` / `SENDPK_ENABLED` / `WHATSAPP_ENABLED` are all True on production. Verified
before flipping that nothing would flush: the 02:15 `retry_failed_notifications --days=2` cron
selects `status='failed'` only, never `skipped`, and no failed row fell inside its window — the
7 failures date from 1 and 4 December and the 2 skipped rows from 26 December, so none of them
can be resent. Zero notifications were created during the switch.

| Channel | State | Evidence |
|---|---|---|
| Email | **working** | SMTP to `smtp-relay.brevo.com:587` connected and authenticated |
| WhatsApp | **working** | all six templates `APPROVED` on the WABA and wired to `.env` |
| SMS | **working** | SendPK balance **4,900.00 PKR**, account expiry **2027-04-18** |

**The SendPK key was replaced the same day.** The one originally in `.env` was refused with
*"API Disabled! Your API key has expired"*; the owner regenerated it and the new key reads the
balance cleanly. `.env` backup before the swap:
`/root/pre-deploy-backup/env-before-sendpk-key-20261227-180143`.

**Two keys were offered and the first was the one already installed** — byte-identical. That was
only diagnosable because SendPK answers a *recognised* key on a lapsed account differently from
one it has never seen:

| Key | SendPK says |
|---|---|
| unrecognised | `Invalid Username Or Password Or API KEY` |
| real key, lapsed account | `API Disabled! Your API key has expired` |

Keep that distinction in mind before pasting another key: the first error is fixed by the right
key, the second is not fixed by any key. `check_balance` now logs the provider's own wording
for exactly this reason.

Two things found while checking, neither harmful:

- **`.env` carries a stale `DJANGO_DEBUG=True`.** It has no effect — `docker-compose.yml` sets
  `DJANGO_DEBUG: "False"` and that wins, confirmed as `settings.DEBUG = False` in the running
  container. It matters because `settings._provider_enabled` refuses to send when DEBUG is on,
  so a reader checking `.env` alone would wrongly conclude the providers are still blocked.
- **The four `SENDPK_TEMPLATE_*` lines in `.env` are empty**, but the IDs resolve anyway
  (10901-10904) from the defaults in `settings.py`. The account is fixed-sms and rejects free
  text, so those templates are what the automated sends use.

**`SMSService.check_balance` was broken the whole time** (`e73a099`). SendPK capitalises the
field — `{"Package": "1", "Balance": "4900.00 PKR", "Expiry": "2027-04-18"}` — and the code read
`results[0].get('balance')`, so it returned None on a *successful* call. It was found only
because the raw HTTP call succeeded against the same account in the same minute that
`check_balance()` returned None; anyone trusting the helper would have concluded a funded,
working account was dead. The lookup is now case-insensitive rather than renamed, since the
error shape uses lowercase keys. `notifications/tests_sendpk_balance.py` pins all three live
reply shapes.

## Deployed 2026-12-27 — `a9d854a`, four fixes, no migration

Four commits on `main`, built and deployed to production, then verified against it. Backup
before the deploy: `/root/pre-deploy-backup/samana-20261227-115620.sql`.

| Commit | What |
|---|---|
| `9a098c8` | Trial Balance PDF drew debit amounts on top of account numbers |
| `cbfd3c3` | Plot create/import replaced every supplied price with the phase rate |
| `5770597` | Permissions screen listed a dependent row above its prerequisite |
| `a9d854a` | Numeric inputs start empty instead of showing a `0` to type over |

**The PDF bug is not about column widths, which is where anyone will look first.**
`xhtml2pdf/tables.py` sets a column's width from *every* cell in it, last writer wins, and for
a cell with no child nodes it uses only the padding — *"If there are no child nodes, nothing
within the column can change the width."* The totals row's blank `<th>` was therefore
overriding the heading's declared width and pinning the account-number column to **9pt**. No
width on the heading could ever survive it; percentages, a `<colgroup>` and `white-space:
nowrap` were all tried and xhtml2pdf ignores the last two outright. The blank footer cell now
declares a width of its own, and there is a test that fails if someone tidies it away.

**`TrialBalancePdfLayoutTest` compares x positions, not extracted text.** Extraction finds both
strings present and in the right order even while they are drawn on top of each other — the
first version of that test passed against the broken template for exactly that reason. It now
walks the page's text operators and checks each run starts after the previous one ends.

**The blank-numeric change is two halves and the second is what makes it safe.** 58 numeric
columns across 9 apps carry `default=0` so the column can stay NOT NULL. `BlankNumericModelForm`
(`core/forms_base.py`) blanks the *initial* on a create form, and then restores the model
default when the box comes back empty — Django's `construct_instance` skips a field only when
it is **absent** from the POST data, and an empty input arrives as `''`, cleans to `None`, and
would hit the NOT NULL column. Editing an existing row is untouched: a stored `0` is a fact,
not a placeholder. Checked that no zero-defaulted numeric field carries a `MinValueValidator`
above zero, so restoring a default can never fail its own validation.

Verified **on production**, against PostgreSQL, with no rows left behind — a `PlotForm` create
with the three charge columns blank was saved inside a transaction and rolled back:
`dev=0.00 lease=0.00 other=0.00`, and `price=3000000.00 overridden=True`, which proves the
price fix in the same run. 44 forms on the new base, 30 inputs rendered blank and optional.
22 ERP pages and every create form returned 200, both exports and the public site returned 200,
`finance_integrity_check` passed, no errors in the web log, and
`EMAIL_ENABLED` / `SENDPK_ENABLED` / `WHATSAPP_ENABLED` all remain **False** per the owner's
instruction.

Tests: full suite **2,492 OK** before the commits; `finance` 383 OK; the eight apps whose forms
changed 1,690 OK. Suite still runs on SQLite — the production checks above are what cover
PostgreSQL for this batch.

> **Shipped, tested and reset for handover (2026-12-25).** The whole uncommitted backlog — the
> client-meeting batch, the security sweep, the API permission parity fix — shipped, was then
> exercised by a headed Playwright pass over live production (59 tests, 13 specs), and the
> database was afterwards **wiped back to the pre-release baseline** so no test data reaches
> the client.
>
> Final production state: **5 users / 4 customers / 4 bookings / 13 payments / 18 vouchers**,
> 116 migrations, `finance_integrity_check` passing, all five containers up, zero errors.
>
> **Outbound providers were switched ON on 2026-12-27** at the owner's instruction — all three
> of `EMAIL_ENABLED` / `SENDPK_ENABLED` / `WHATSAPP_ENABLED` are now True, so the client does
> receive welcome emails, payment confirmations, installment reminders and overdue alerts.
> `.env` backups are in `/root/pre-deploy-backup/`; the state before the switch is
> `env-before-enabling-providers-20261227-172414`. See the section below for what each channel
> can actually deliver — **SMS cannot**, its API key has expired.
>
> **Two bugs the production run found, both now fixed and both one root cause** — someone had
> created `5.1.3.1 Hamza Sharif` under `5.1.3 Salaries Expenses`, which carries
> `system_role='salaries'`:
> 1. The trial balance listed leaf accounts only, so 5.1.3's 1,300,000 of posted debits
>    vanished from the report and it declared itself out of balance — which also blocked the
>    PDF/Excel exports the client asked for (`f213352`).
> 2. `VoucherLine.clean` posts to leaves only, so paying a payroll run raised inside
>    `Voucher.post` and surfaced as a bare **500** (`317608f`).
>
> **The empty `5.1.3.1` account was deleted on production, and the delete must be repeated
> after any restore of a dump taken before 2026-12-25 13:45** — the pre-deploy dump still
> contains it, and restoring brings the payroll 500 back with it. `AccountHead.clean` now
> refuses to create such a child, so this cannot recur going forward.
>
> **Backups** in `/root/pre-deploy-backup/`: `samana-20261224-202129.sql` (the baseline that
> was restored), `pre-wipe-20261225-134517.sql` (the test-data state, 597K), and
> `media-20261224-202129.tar.gz`.
>
> The headed suite lives in `prod-test/` and its artefacts (128 screenshots, 17 PDFs,
> `FINDINGS.md`) in the gitignored `prod-test-artifacts/`.

## Security + full browser sweep — local only, NOT pushed (2026-12-22)

The largest batch in this file. A full Playwright pass over the whole ERP (589 scenarios, all
25 spec files) plus the first-ever run of the Django suite against **PostgreSQL**. Found and
fixed **7 privilege-escalation holes** and ~25 correctness bugs. Nothing committed; production
still runs `f6243b5`.

### The seven security holes — one sentence explains six of them

**The web route was gated and its API twin was not.** Every one of these had a correct
`@management_or_above` / `@admin_or_above` decorator on the HTML view and nothing on the DRF
action. Maker-checker was enforced where users look and bypassable where they don't.

| Hole | Effect | Fix |
|---|---|---|
| `POST /api/save-theme/` | Saving a **colour** minted a role: `get_or_create(UserProfile)` + `role` defaults to `'sales'` → `/api/bookings/` 403 → 200 | `core/views.py` — update only, never create |
| `POST /profile/` | Same escalation via `UserProfileForm(request.POST)` with no `instance=` | `core/views.py` — bind to an existing profile only |
| AI API (12 endpoints) | `IsAuthenticated` only; a portal customer reached 6, incl. `/api/ai/health/` leaking `api_key_configured` | `ai/api_views.py::IsAiUser` + `AiApiView` |
| Portal login overwrite | Re-issuing a customer login orphaned the old `User`, which then escaped portal confinement onto the staff dashboard | `customers/serializers.py`, `customers/forms.py` |
| Office expense / project cost `approve`+`pay` | `accounts` posted **Rs 100,000** out of the bank via API; web returns 302 | `finance/api_views.py::IsApprover` |
| Refund `approve`, `mark_bounced` | `accounts` approved money out / reversed a verified payment | `payments/api_views.py::IsAdminOrAbove` |
| Login user enumeration | Deactivated account answered 403 **regardless of password** — a free account-existence oracle | `api/views.py` — gate the message on the password |

**`UserProfile.role` defaulting to `'sales'` is the root cause of the first two**, and there is
no safe role to create, so the answer is never to create one implicitly.
`core/tests_save_theme_escalation.py` carries an **AST-based** guard over the whole codebase for
both spellings (`get_or_create` and a form bound without `instance=`) — a text-based guard was
tried first and failed on the comments explaining the fix.

```bash
python manage.py audit_dashboard_access     # run this against PRODUCTION
```

`dashboard_view` is gated **deny-by-exception**: `@login_required`, redirect employees, redirect
portal customers, and *everything else falls through* to the full business dashboard — revenue,
booking and customer totals. So any account with no `UserProfile`, no `Employee` and no
`Customer` reads as staff. That is how the orphaned-login escalation above paid off, and the
command lists every account currently in that state. **It reports only; it never deactivates** —
on a live system some may be legitimate accounts mid-setup. On the dev database it found 17, of
which **two were real people with real logins and no role**.

Making `dashboard_view` allow-by-role is the proper fix and is deliberately **not** done here: it
would lock out every profile-less account, and that set cannot be seen from here. Run the audit
against production first, then decide.

### Testing infrastructure (new, and the reason the above was findable)

```powershell
.\deploy\pg_test.ps1                              # whole suite on PostgreSQL
.\deploy\pg_test.ps1 -TestLabels payments,finance # one or more apps
```

**A green suite on SQLite says very little about production.** The suite runs SQLite; production
runs PostgreSQL. `deploy/pg_test.ps1` stands up a throwaway cluster from the installed Postgres
binaries, runs the suite, and deletes it — **no administrator rights**, never touches an existing
service. Four real defects were found this way (see the divergence table under *Commands*).

```bash
python deploy/pw_instances.py create --count 7   # isolated Playwright instances
cd pw/03 && npx playwright test tests/payments/payments.spec.ts
```

**Run Playwright from inside the instance directory.** `use.storageState`, the 21
`test.use({ storageState: 'tests/.auth/<role>.json' })` sites and `auth.setup.ts`'s write path
are all resolved against the **current working directory**, not the config file. Running
`-c pw/NN/playwright.config.ts` from the repo root makes all seven instances share one
`tests/.auth/`, where each overwrites the others' session cookies with ones only valid on its own
server — they de-authenticate each other continuously and the failures look exactly like
application bugs. `cd` into the instance and every relative path resolves inside it.

### Things that will bite the next person

- **`Model.objects.create()` is unvalidated throughout.** Length limits are enforced only on
  form-based paths. Three sweep failures were tests writing over-length data straight to the ORM,
  and one was a real public 500 (`lead_submit_view`). Any view, importer or API action writing
  directly to the ORM is one long input away from a PostgreSQL `DataError`.
- **Don't trust a bug report over the code.** `mark_bounced` was reported as "reverses a verified
  payment with no status guard". A guard was added; **eight committed tests failed**. Bouncing a
  verified cheque is the *feature* — banks return cheques days after clearing. Reverted. Always
  grep for tests asserting the current behaviour before changing it.
- **`booked` / `sold` are flow-managed.** `change_status` refuses them (a sold plot could be
  re-listed as `available`). Fixtures needing those states use
  `tests/fixtures/properties_orm.py set_plot_status`, not the API.
- **`DELETE /api/projects|plots/` now refuse** while children exist, so Playwright cleanup must
  delete booking → plot → project. The old helpers swallowed errors, so this would have leaked
  every fixture row silently.
- **PostgreSQL sequences are not transactional**, so `TestCase`'s rollback does not rewind them
  and pks climb across tests; SQLite's `sqlite_sequence` *is* rolled back. A test asserting
  `args=[1]` passes on SQLite and fails on the backend production runs.

### Still open — two decisions, not effort

1. **May `sales` read price history?** Blocking portal customers was the easy half.
   `ReadOnlyForLowerRoles` still admits `sales`, and `PlotDetailSerializer.price_history` returns
   the same rows, so tightening the dedicated endpoint alone achieves nothing. A parity test
   fails if anyone tightens one side without the other.
2. **Project-cost API `approve`/`pay` was tightened to management**, overriding three committed
   tests that used `accounts`. Pinned by `test_api_accounts_cannot_approve_or_pay`; delete
   `ApproverGatedMixin` from `ProjectCostViewSet` to overrule.

### Operational changes

- **Log rotation** — `docker-compose.yml` `x-logging` (50 MB × 5) on all five services; cron
  output redirected to `/proc/1/fd/1`; a `LOGGING` block in settings. There was none, and
  Django's default routes `django.request` errors to `mail_admins` with no `ADMINS` set — **500
  tracebacks were written nowhere at all** under `DEBUG=False`.
- **`date.today()` → `timezone.localdate()`**, 21 sites. Containers run UTC, the business runs
  Asia/Karachi, so for the first five hours of each local day `date.today()` returned *yesterday*
  — receipts filed into the closed fiscal year, overdue installments under-reported.
  `core/tests_timezone_dates.py` has an AST guard.
- **New cron job**: `expire_reservations` at 01:00 UTC. Nothing ever expired a reservation, so
  lapsed ones held their plots for ever. It only releases a plot still `reserved` with no other
  live reservation — on the dev data every lapsed row was that careful case.
- **Expense receipts** moved to `protected_storage` (`expenses/0007`) + gated
  `expense_receipt_download` view. Like employee documents, **`move_protected_uploads` must be
  run once after deploy** or existing files 404. It now covers both models.

## In progress — local only, NOT pushed (2026-12-06)

Fifteen features across three batches, plus a fourth batch of sixteen bug fixes found by the
test pass, are implemented in the working tree and **have not been committed, pushed or
deployed**. Production still runs `f6243b5`. Do not push without the user's explicit say-so.
Migrations pending: `hr/0004`, `payments/0010`, `core/0012`-`0013`, `bookings/0009`-`0012`.

| Item | Where | Migration |
|---|---|---|
| Numeric inputs no longer change on mouse wheel | `static/js/erp.js` (one delegated `wheel` guard fixes all 55 `NumberInput` fields), `templates/base.html` cache-buster | none |
| `Employee.manager` + employee documents | `hr/models.py`, `hr/forms.py` (`MultiFileField`), `hr/views.py`, `templates/hr/employee_detail.html` | `hr/0004` |
| Plot inventory CSV import (upload → preview → confirm) | `properties/importers.py`, `core/views_plot_import.py`, `templates/plot_import_*.html` | none — `PlotImport` already existed |
| Trial Balance report + Excel/PDF | `finance/reports.py::build_trial_balance`, `finance/views.py`, `templates/finance/trial_balance*.html` | none |
| Super-admin payment amendment (reverse & repost) | `payments/amendments.py`, `payments/models.py::PaymentAmendment`, `finance/accounting.py` | `payments/0010` |
| Per-user granular permissions | `core/capabilities.py`, `core/models.py::UserPermission`, `core/views_permissions.py` | `core/0012` |

A second batch of four changes followed, in the same uncommitted tree:

| Item | Where | Migration |
|---|---|---|
| Salary deductions editable | `hr/views.py::employee_salary_edit_view` + route; Action column added to `templates/hr/salary_components.html` (its edit/delete views existed but were unreachable); slip-item lock moved from `status != 'draft'` to `status == 'paid'` | none |
| Closed projects hidden from booking | `Project.BOOKABLE_STATUSES`; `BookingForm.plot` / `ReservationForm.plot` querysets; `BookingCreateSerializer.validate` | none |
| Bounced/rejected payments editable | `Payment._has_live_ledger_exposure()` replaces `_posted_receipt_exists()` in all five immutability guards; `PaymentBouncedEditForm`; `payment_edit` opened to `admin_or_above` | none |
| Manual installment-plan CRUD | `InstallmentPlan.is_manually_edited` + `refresh_statuses()` / `renumber()` / `assert_deletable()`; seven new routes in `bookings/views_installments.py` | `bookings/0009` |

A third batch — plan templates and restructuring a live plan — in the same uncommitted tree:

| Item | Where | Migration |
|---|---|---|
| Booking picker lost the plan silently | `core/views.py` (the bare `except DoesNotExist: pass` now messages; `is_active` checked on POST as it was on GET; zero-installment template refused), `plan_templates_api_view` given separate `plot_id`/`project_id` resolution + a role gate, `templates/booking_form.html` filters the picker to the plot's project | none |
| Plan template CRUD | `bookings/views_installments.py` (five views on the `ExpenseCategory` shape), `InstallmentPlanTemplateForm` (`is_active` added, balloon-trio validation), `templates/installment_plan_template*.html` | `bookings/0010` (ordering) |
| Restructure a running plan | `bookings/restructure.py`, `PlanRestructureForm`, `installment_plan_restructure` + `installment_plan_apply_template` routes, `templates/installment_plan_restructure.html` | `bookings/0011` |
| Installment API guards | `bookings/api_views.py` `perform_create`/`perform_update`/`perform_destroy` on three ViewSets; `InstallmentSerializer.validate` + `to_internal_value`; `InstallmentPlanSerializer` exposes `template` read-only | none |

A fourth batch — bug fixes from the manual/Playwright test pass, same uncommitted tree:

Eleven findings (F9-F19) were fixed with regression cover during the first fixing pass; a
further seven (F20-F26) came out of triaging the bookings Playwright suite afterwards, which
is now **green at 46 of 46**. All local, nothing pushed.

| Item | Where | Migration |
|---|---|---|
| Booking transfer page rendered **no form fields** (F20) | new `bookings/forms.py::BookingTransferForm`; `core/views.py::booking_transfer_view` rewritten to use it | none |
| `booking_detail.html` read two non-existent fields (F20b) | `completed_date` → `delivery_date`, `cancelled_date` → `cancelled_at` | none |
| `due_day` accepted 0 / >28 and silently applied day 28 (F21) | `MinValueValidator(1)`/`MaxValueValidator(28)` on `InstallmentPlan.due_day`; form's falsy-zero test fixed | `bookings/0012` |
| PATCH could under-sell a booking below plot cost (F22) | `BookingSerializer.validate` re-applies the price + deposit floors | none |
| Zero installment amounts hit a DB constraint as a 500 (F23) | `InstallmentPlanSerializer` amount/count/down-payment validators; `recalculate()` paisa fallback with a one-paisa floor | none |
| `payment_summary` returned money as floats (F24) | `bookings/api_views.py::_money()` on all 15 fields | none |
| A refunded booking could be **delivered** with no unpaid-balance confirmation (F25) | `Booking.amount_paid` now subtracts approved/processed refunds | none |
| Every prefixed ID was **reused** after deleting the highest row (F26) | new `core/models.py::IdSequence`; all five generators (`CUS-`/`BKG-`/`PAY-`/`GRP-`/`RCP-`) allocate through it | `core/0013` |

Notes for whoever picks this up:

- **The bookings Playwright suite went 0 → 46 of 46 passing**, reproducible on consecutive
  runs. **Run it with `--workers=1`** — at the config default of 4 it is flaky because every
  worker authenticates as the same `admin` user and the contexts contend over one server-side
  session. The spec file header records this.
- **Two of the last three reds were tests measuring nothing, and saying so was the fix.**
  `BOOK-EC-03` posited `advance_paid > 0` with no verified payment, which is **unreachable** —
  the field is derived by `recalculate_advance_paid()` and `Payment.save()` refreshes it on
  every verified⇄reversed transition. It now asserts that invariant instead. `BOOK-EC-13` was
  repointed at the **delivery gate**, where `amount_paid` actually has consequences, and that
  immediately surfaced F25.
- **F25 is the one to remember**: `amount_paid` and `advance_paid` both claim to be "money
  collected" but only one subtracted refunds, and `amount_paid`'s only two readers are the web
  and API delivery gates. Collect 100,000, refund 60,000, and the gate read `unpaid = 0`.
- **F26 needed no data migration.** `IdSequence` seeds each prefix from the highest existing
  suffix on first use, so live data is honoured; `allocate` also skips any candidate that
  already exists, so a restored backup cannot make it collide.
- **Most of that suite's failures were harness, not app.** The biggest was that a `page` and
  the `request` fixture share one server-side session under `test.use({ storageState })`, so
  either side could kill the other's auth — presenting as a missing form control or a 403 on
  a read. `tests/helpers/auth.ts::syncSession` now gives the page its own login and
  `authedGet` re-logins once on a 403.
- **`specs/bookings.md` §BOOK-HP-10 contradicted §BOOK-EC-09** on `due_day=31` (clamp vs
  reject). Resolved in favour of EC-09, which labels rejection correct; both the spec and the
  test were updated.
- **`recalculate()`'s fix is deliberately surgical** — the existing quantize spread is kept
  verbatim and the paisa fallback fires only when it would emit a non-positive amount, so no
  existing installment schedule changes.

Key facts for whoever picks this up:

- **`restructure_plan` exists because Regenerate cannot be used once money has arrived** —
  `auto_generate()` deletes every row, so `installment_plan_regenerate_view` calls
  `assert_deletable()` and is refused outright. Restructure keeps settled rows and replaces
  only the unpaid tail. **No money moves**: installments are never posted to the ledger, and
  `advance_paid` / `remaining_balance` derive from `Payment` and `Refund` rows alone.
- **A partly-paid row is reduced to `verified_paid_total`, not frozen.** The new tail sums to
  exactly `remaining_balance`, so the rows left behind must sum to exactly what was paid —
  otherwise the schedule totals more than the booking. The resulting invariant is
  `auto_generate`'s own: `Σ amounts == total_amount − (verified money not allocated to an
  installment)`, i.e. less the down payment.
- **`count` is capped at 480.** An absurd count keeps the per-row amount above zero
  (Rs. 120,000 over two million rows is still 0.06 each) and then `relativedelta` walks the
  due dates past year 9999 and raises inside dateutil. Found by a test, not by reasoning.
- **Rounding deliberately reuses `recalculate()`'s rule** — `base = (total/n).quantize('0.01')`
  with the last row absorbing the remainder — so the `{2083.33, 2083.37}` pin in
  `api/tests_flaw_fixes.py` keeps meaning something.
- **`POST /api/installments/` could never work**: `plan` was absent from the serializer, so
  every create died on a NOT NULL constraint. `installment_number` is now optional and the
  plan assigns it, which needs `to_internal_value` rather than `validate` because DRF's
  `UniqueTogetherValidator` demands both halves of the pair *before* `validate` runs.
- **`InstallmentReschedule` was reused, not replaced** — its `installment` FK was already
  nullable and `new_installment_count` / `new_installment_amount` had no writer anywhere. A
  null `installment` now means a plan-level restructure. Added `notes` and
  `replaced_snapshot`; `delete()` refuses, like `PaymentAmendment`.

- **Three dormant models were wired up rather than rebuilt**: `EmployeeDocument`
  (`hr/models.py`), `PlotImport` (`properties/models.py`) — both already migrated with no
  business logic. `PlotBulkCreateForm` is a *range* generator and was deliberately left alone.
- **Permissions**: roles are now defaults; `UserPermission` rows are per-user grants/revokes.
  `ROLE_DEFAULTS` is **derived** from the role tuples each capability carries, so a user with
  no rows behaves exactly as before and **no data migration was needed**. The web layer
  resolves the capability from `request.resolver_match.url_name`, so **zero of ~165 decorator
  call sites changed**. `core/tests_capability_parity.py` walks the real URLconf and fails the
  build if the registry stops matching a decorator, or if a guarded view ships unmapped.
  `user_permissions` and `payment_edit` are deliberately outside the system
  (`UNGOVERNED_URL_NAMES`). See `docs/ROLES_AND_PERMISSIONS.md` §12.
- **Payment amendment** works around `voucher_source_unique` by keying the two correction
  vouchers on the `PaymentAmendment` row's own pk (`PaymentAmendmentReversal` /
  `PaymentAmendmentRepost`), so a payment can be amended repeatedly. `Payment.save()` takes a
  keyword-only `amendment=` token that is only honoured once the reversing voucher is posted;
  the `PaymentQuerySet.update` and `PaymentSerializer.validate` guards were **not** relaxed.
- **Trial Balance splits the net by its own sign, not by `AccountHead.nature`** — the
  nature-signed net used by `build_ledger_report` does not tie across mixed-nature accounts.
- **Three pre-existing bugs fixed in passing**: `post_payment_reversal` reversed the original
  rather than the live voucher amount; `finance_integrity_check` omitted the amendment
  reference types; `hr` employee create/edit omitted `request.FILES`, silently dropping any
  upload. Also noted but not changed: `PlotForm`'s phase-rate price auto-fill is unreachable
  from the web form because `price` is required — the importer relaxes it locally.
- **`_posted_receipt_exists()` vs `_has_live_ledger_exposure()`** — the distinction the
  bounced-payment work turns on. The ledger is append-only, so a reversal is a *separate*
  voucher and the first predicate stays true forever once a payment has been verified. Only
  the second ("posted and not reversed") means the payment still moves the books, and that is
  what the five immutability guards now test. A bounced payment's receipt voucher and its
  reversal cancel out, so correcting it is ledger-safe.
- **"Return to pending" is offered only for a payment that never posted.** Re-verifying a
  previously-posted one would not re-post — `post_source_voucher` early-returns the existing
  `('Payment', pk)` voucher — while `booking_net_advances` excludes any payment carrying a
  posted reversal, so it would read `verified` while adding nothing to the booking.
- **`InstallmentPlan.is_manually_edited`** mirrors `Plot.price_overridden`: once set,
  `recalculate()` refreshes each row's status but stops respreading the amounts, so a
  hand-built schedule survives the next payment. `renumber()` parks numbers in a high range
  between passes because `installment_number` is a `PositiveIntegerField` and the unique
  `(plan, installment_number)` constraint rules out a single pass.
- Migrations rehearsed forward, rolled back and re-applied on a **copy** of `db.sqlite3`
  (76 users / 19 payments / 67 vouchers intact, fully reversible).
- `finance_integrity_check` on that copy reports 4 pre-existing data issues (pending payments
  with no reversal, a Customer Advances mismatch, `BKG-00012` debit balance). Verified
  byte-identical against the committed logic on the same data — **not** caused by this batch.

## Review fixes to the rate, payroll and PDF work (2027-01-02)

- **Assert on `form['x'].value()`, not `form.fields['x'].initial`.** For a saved instance
  `self.initial` (from `model_to_dict`) wins, so setting the field's `initial` did nothing and
  every phase with a null `rate_value` opened with a blank rate and could not be saved.
- Phase API: an edit is compared with the stored phase, so sending back a whole object applies
  only what changed. A lone `rate_unit`, or figures that disagree, are refused. Nested phases
  have no `self.instance` in DRF; `_stored_phase` finds them by id within the project.
- Plot auto-price goes through `ProjectPhase.price_for_size` (form, API, mirrored in
  `plot_form.html`): square-yard size in a square-yard phase never passes through rounded marla.
  Earlier notes giving 23,988,250 for 240 sq yd at 100,000 record the bug; it is 24,000,000.
- `SalarySlip.notes` is internal to HR: never print it on the payslip employees download.
- Payroll: Mark Paid refuses while a `draft` slip has pay due; Process works on a Paid run for
  exactly that case; a Paid run is never reopened by a zero slip.
- PDF footer: the address is joined onto one line (`company_address`). xhtml2pdf silently drops
  a footer that overflows its frame.
- Sortable cells holding more than one number need `data-sort`.
- Playwright: searchable selects are hidden, so use `selectOption(..., { force: true })`.

## Payroll runs no longer close over an unpayable slip (2027-01-01)

`hr/payroll.py` holds approve/pay for both the web views and the API. An employee with no
`EmployeeSalary` gets a slip at net 0; it used to be approved unseen, skipped by Pay, and
stranded in a run marked Paid. Now:

- Process refuses and names zero-net employees unless `leave_unpaid` is sent; those slips stay
  `draft`. Negative net is always refused. A paid run cannot be processed again.
- A run becomes Paid only when no `approved` slip is left. A run already marked Paid with a
  stranded approved slip can be paid again, which settles only that slip.
- A slip edit may not push net below zero, but may improve an already negative slip.
- Creating a run for a future month warns; it is not blocked.

Tests: `hr/tests_payroll_guards.py`. Also: `letter-spacing` on right-aligned PDF text overhangs
the margin (xhtml2pdf does not count it when aligning), so `.pdf-title` no longer uses it.

## All seven PDFs rebuilt on a shared base (2027-01-01, deployed `d079c9b`)

`templates/pdf_base.html` now carries the letterhead, footer, page rules, page
numbers, table styling and money formatting for every PDF in the ERP. The seven
documents each had their own copy of all of that and had drifted apart.

**Find the defects by rendering and looking, not by reading the template.** Every
one of these produced a valid PDF, returned 200, and raised nothing — they are
invisible to a status-code test. Render to PNG with PyMuPDF (already installed;
there is no poppler on this machine) and read the image.

| Was wrong | Why it mattered |
|---|---|
| `money` used in **0 of 7** templates | receipts printed `Rs. 1500` |
| `financial_reports_pdf` used `intcomma` in its KPI tiles only | one page contradicted itself: `Rs. 225,533` above `Rs. 224033.24` |
| No page numbers anywhere | the ledger runs to 43 pages |
| Ledger headings did not repeat | 59 unlabelled pages |
| Signature rules drew nothing | captions floated under blank space |
| Company details hardcoded in all seven | editing Company Settings changed no document the client sends |
| `customer_profile_pdf` had **no title** | a printed copy never said what it was |
| `payments` + `nominee`, `installment_plan` passed in and never rendered | most of why those two pages were two-thirds empty |

**Three xhtml2pdf behaviours are load-bearing here**, beyond the column-width trap
already documented under the Trial Balance PDF:

- **`repeat="1"` goes on `<table>`, never on `<thead>`.** The ledger had a
  `<thead>` and still printed 59 unlabelled pages. `xhtml2pdf/tables.py` reads
  `attrs.repeat` off the table element and passes it as `repeatRows`.
- **An element with no content has no height, so its border never paints.**
  `<div class="sig-line"></div>` with a `border-top` drew nothing at all. Same
  family as the blank `<th>` that collapsed a column. Signature rules are now a
  `<td>` border with a spacer row above.
- **Page numbers are `<pdf:pagenumber>` / `<pdf:pagecount>`**, inside the
  `-pdf-frame-content` footer frame.

**`render_to_pdf` now supplies `company` itself** (`payments/pdf_utils.py`). These
templates render from an explicit context dict — often from a command or a
background job with no request — so `erp_context` never ran and the company name,
address and phone came from whatever was pasted into each template.

**A pre-existing receipt bug was found and fixed in passing.** `receipt_pdf.html`
resolved `payment.created_by.username` as a **filter argument**
(`…get_full_name|default:payment.created_by.username`), and Django resolves filter
arguments *without* ignoring failures. `Payment.created_by` is nullable, so a cash
payment created by the ORM, an import or a data fix raised `VariableDoesNotExist`,
`render_to_pdf` returned `None`, and the user got "Could not generate the receipt
PDF" with nothing to go on. No dev row has a null `created_by`, which is why it had
never surfaced. Now guarded with `{% elif %}`.

**"Bank Invoice" is now "Booking Invoice"** (owner, 2027-01-01). The old title
promised payee bank details the document has never carried and `CompanySettings`
has nowhere to store; retitling stops it claiming to be something it is not. Add
the bank fields if a real remittance slip is wanted.

`payments/tests_pdf_documents.py` (14 tests) pins each of the above.
**Its first version failed on its own documentation** — the repeating-header guard
matched `<table>` inside the comment explaining that `repeat` goes on `<table>`.
It strips `{% comment %}` and `{# #}` before scanning, the same lesson as
`core/tests_save_theme_escalation.py`.

Two trial-balance tests needed updating for deliberate changes, and one caught a
**real regression**: the shared heading style is slightly larger than the old local
one, so `Account #` wrapped at 76px and the column is now 96px
(243 + 96 + 140 + 140 = 619, inside the 680px frame).

**`text-transform` is not implemented anywhere in xhtml2pdf.** Every heading that
looked uppercase was typed that way; the CSS declaring it was doing nothing. The
dead declarations have been removed and the document titles are title case
throughout. `letter-spacing` *is* honoured, which is why the titles still look
spaced.

### Unrelated: two leave tests were date bombs, and they went off

`hr/tests_leave_balance.py` failed on the same run — **nothing to do with the
PDFs**. Verified by running them in a `git worktree` at `HEAD`, where they fail
identically.

`LeaveBalanceTestCase.take()` created leave hardcoded to **2026**, while
`leave_balance()` defaults to `timezone.localdate().year` — which is also what
`hr_my_leave` and the employee detail page pass. So at midnight on 1 January 2027
every fixture landed in a year the view no longer counted, each employee read the
full 18 days, and tests that had passed all year broke on a tree nobody had
touched. Both helpers now default to the current year; the tests that exercise the
year *boundary* still name two explicit years, which is correct — they compare one
year against another and any two distinct years will do.

Worth grepping for the same shape elsewhere: a fixture pinned to a literal year
plus a view that asks the clock is a test that works until it suddenly does not.

## Square yards as well as marla (2026-12-30, deployed `4e6ebad`)

The owner asked for both units. **Half of it already existed and the half that mattered did
not**: `PlotForm`, `PlotCreateSerializer` and the plot importer have always taken a `size_unit`
of `marla` or `sqyards`, but the *rate* was marla-only (`ProjectPhase.price_per_marla`, labelled
"Price / Marla") and square yards were **never displayed anywhere**, despite `size_sqft` holding
everything needed to derive them.

| Change | Where | Migration |
|---|---|---|
| Phase rate quotable per square yard | `ProjectPhase.rate_unit` + `rate_value`, `ProjectPhaseForm`, `ProjectPhaseSerializer` | `properties/0015` |
| Both units on every size readout | `Plot.size_display`, used by 6 surfaces | none |
| Square-yard box on the plot form | `templates/plot_form.html` | none |

**`price_per_marla` is still the single authoritative rate and nothing that calculates a price
changed.** `rate_unit` / `rate_value` only record how the rate was *entered*. That is what makes
a square-yard phase price its plots correctly without one line of pricing code knowing square
yards exist — and why there is no data migration: a null `rate_value` reads exactly as before.

**1 marla = 30.25 sq yards exactly** (272.25 ÷ 9), so sq yd → marla is lossless. **The reverse
is not** — 3,000,000 ÷ 30.25 recurs — which is the entire reason `rate_value` is stored rather
than re-derived. Without it, editing a phase entered at Rs. 100,000/sq yd would redisplay
Rs. 99,173.55 and saving would drift the rate a little further every time.

**`price_per_marla` is deliberately still accepted on its own.** Roughly sixty existing callers
— tests, fixtures, both seed commands — post it with no rate fields, and `ProjectPhaseForm`
falls back to it rather than making a UI change into a sixty-file edit. A posted `rate_value`
wins, because it is the control the user can actually see.

Two things that will bite otherwise:

- **The rate error must land on `rate_value`, not `price_per_marla`.** The latter is now a
  `HiddenInput`, and Django renders a hidden field's errors nowhere at all — the save would be
  refused with no visible explanation. There is a test asserting the error field.
- **`Plot.size_sqyards` prefers `size_sqft` and only falls back to marla.** `size_sqft` is the
  unrounded original: 240 sq yd stores 2160 sq ft exactly but just 7.93 marla, and converting
  back from the rounded marla yields 239.88 — the buyer's own number failing to survive a round
  trip. The fallback exists because `size_sqft` is nullable and 12 of 82 dev plots lack it.

Verified in the browser end to end: a phase at Rs. 100,000/sq yd stored 3,025,000/marla (live
hint "= Rs. 3,025,000 / marla (stored)"), a 240 sq yd plot auto-priced to Rs. 23,988,250 with
the hint quoting the rate back as "/ sq yd", the list showing `7.93 Marla · 240 sq yd`, and the
edit form round-tripping `100,000.00` rather than `99,173.55`.

Tests: `properties/tests_size_units.py`, 32 cases. Three mutants (dropped conversion, trusting
a stale `rate_value`, dropping the `:f` that stops `Decimal.normalize()` printing `3E+3`) were
each confirmed to turn the suite red.

## Current release status (2026-12-04)

- Production runs commit `f6243b5`.
- Commit `b797625` fixed a PostgreSQL-only 500 on account-head edit by wrapping `AccountHead.save` updates in `transaction.atomic()`.
- Commit `f6243b5` added the ledger `Contra Account` column to the ERP page, PDF export and Excel export.
- No migration is required for either change.
- Finance suite after the ledger change: 284 tests, OK.
- See `AGENTS.md` for current production counts, deployment backups and known transaction gaps.

## Historical work status (last updated 2026-10-11)

### Shipped - production-ready finalization (cron scheduler + Docker deploy, 2026-10-11)

- **Notification scheduler**: `send_installment_reminders` now fires both installment
  reminders (due within N days) and overdue alerts, with a per-booking cooldown dedupe via
  `NotificationLog`. Docker ships a `scheduler` service running `deploy/crontab` daily at
  08:00 (no host cron needed) — see `RUNBOOK.md` §3b. Tests: 100 OK.
- **Deploy (Docker/Caddy)**: `DEPLOY.md` step-by-step guide; Caddy now serves `/media/*` from
  the shared volume; `docker-compose` wires WhatsApp + SMS template env through `x-app-env`;
  `settings.py` adds HSTS/nosniff/X-Frame-Options in prod; `.env.example` is a complete prod
  template. `manage.py check --deploy` clean except optional HSTS subdomain/preload.
- Pushed as `77fcf0a`, `88b485a` (this sits on top of the 2026-10-10 hardening batch).

### Shipped — production-readiness security hardening (2026-10-10)

All documented Critical/High confirmed findings closed; full Django suite 935+ green; pushed.

- **F1/F2 privesc** (already fixed in code): role not self-assignable via API profile update
  or the web `/profile/` form (serializer `read_only_fields`, form `fields=['theme']`).
  Regression-guarded in `api/tests_permissions.py`.
- **F3 least-privilege API reads**: every ViewSet now gates SAFE_METHODS by function role
  (`core/permissions.user_role_allows`): customers/users → admin+; agents → admin+management;
  leads → CRM roles; bookings → admin+management+sales+accounts; payments/office-expenses/
  account-transactions/project-costs → finance roles; hr/employees → hr roles; audit-logs →
  management+. Sales/hr no longer read other modules' PII. Flips FIN-SEC-01, CUS-SEC-06 green.
- **Portal isolation**: `dashboard_view` redirects portal customers to `/portal/` (was: portal
  could open the full business dashboard). Portal also blocked from customers/others via the
  existing read gates. Fixes CUS-SEC-05.
- **F6 payment workflow**: verify (API + web) now accepts *pending* only and runs inside
  `transaction.atomic` with `select_for_update` on the payment + booking; payment reverse and
  refund approve take row locks. No double-count races.
- **FIN-SEC-03**: expense/`ProjectCost` `pay` (API + web views) requires `approved` source —
  a draft/pending can no longer post money to the ledger.
- **F7 XSS / F4 CSRF / F8 leave-writable / N-SEC-04**: verified already fixed in current code
  (templates use `textContent`+escaping; `@require_POST` on expense mutations; Leave
  `status` read_only) and regression-guarded.
- **Notifications (N-SEC-01/03/05)**: manual sending was removed; notifications are automatic
  only. Notification Center masks PII contacts for non-admin via `mask_contact`; the log is
  scoped to `created_by` for management.
- **EmailService.send** disabled-default inverted (`getattr(..., False)`).

E2E notes: notifications 22 passed / 3 pre-existing confirmed-bug RED (HP-03 welcome-SMS,
EC-08 dropdown, EC-05 name overflow). Payments/customers share sec-flips above (PAY-HP-05,
CUS-SEC-02/03/04/06, CUS-HP-07). Finance suite's residual 20ish failures are the documented
stale assertions against the deprecated single-entry `AccountTransaction` (the double-entry
Voucher ledger is verified healthy; see `report_final.md` §5.4).

### Shipped — WhatsApp transactional notifications on approved templates (`6e0a505`, pushed)

The WhatsApp channel could not actually deliver a transactional notification. All five
`services.py` triggers plus `booking_confirm_view` called `WhatsAppService.send()`, which
posts `type: 'text'`. Meta only permits free-form text inside the 24-hour customer service
window, and every one of those triggers fires outside it, so each send failed with 131047.
Three further defects made the failure invisible: `raise_for_status()` discarded the Graph
error body (the actionable code and `error_data.details` never reached
`NotificationLog.error_message`), no `provider_message_id` was extracted for WhatsApp (so
delivery could not be tracked), and an unconfigured channel still reported `sent`.

1. **Templates** — `WhatsAppService.send_typed()` sends a Meta-approved utility template with
   named body parameters, resolved per notification type through
   `TEMPLATE_SETTING_BY_TYPE`. `NotificationService.send_notification()` gained an optional
   `template_params` kwarg; when present on the `whatsapp` channel it routes to the template
   path, when absent it keeps the existing free-form behaviour, so all existing callers are
   unaffected. Empty-string params are dropped so a customer with no next installment does not
   get a blank phrase.
2. **Six templates, one per type** — `payment_confirmation`, `booking_notification`,
   `booking_approval`, `installment_reminder`, `overdue_payment`, `receipt_notification`,
   specified in the new `notifications/wa_templates.json` (create them in WhatsApp Manager,
   category UTILITY, named parameters). Each is enabled by its own `WHATSAPP_TEMPLATE_*`
   setting; **blank means that notification fails with a message naming the setting** rather
   than failing opaquely against Meta.
3. **Errors are now readable** — Graph error bodies are parsed into
   `code/subcode + message + details + hint`, with actionable hints for 131047, 130429,
   131056, 132000, 132001, 131049 and 131050. Network failures and non-JSON responses return
   `(False, detail)` instead of raising, so a broken WhatsApp send still cannot fail a
   payment. The send logic is shared by both paths via `WhatsAppService._post()`.
4. **Delivery tracking** — the `wamid` is parsed out and stored in `provider_message_id`,
   giving Phase 2's webhook a row to update.
5. **Late-fee wording removed** from both the WhatsApp templates and the email bodies
   (`send_installment_reminder`, `send_overdue_payment_alert`) per business decision that no
   late fees are charged; the overdue template no longer sends a `late_fee` parameter.
6. **UI** - the Notification Center is read-only; automatic triggers prefer approved
   WhatsApp templates, so free-form 24h-window limits do not apply to them.

New file: `notifications/wa_templates.json`. Settings: 7 new `WHATSAPP_TEMPLATE_*` entries.
No migration — `NotificationLog` already carried `provider_message_id` and `error_message`.

#### Provisioned live; parameter format is POSITIONAL by Meta's constraint, not preference

All six templates now exist on WABA `1384537200534046` and are wired into `.env`. Creating
them surfaced three platform constraints that the published docs do not describe — all found
empirically against the live WABA, all now enforced in `wa_templates.py`:

1. **NAMED templates with variables cannot be created via the Graph API.** Supplying
   `example` fails with subcode `2388043` ("component of type BODY is missing expected
   field(s) (example)") in *every* shape tried — nested, flat, and keyed-by-name. Omitting
   `example` creates the template only for Meta to reject it as `INVALID_FORMAT`.
   POSITIONAL works. So bodies use `{{1}}..{{N}}`, and `parameters` in the spec is the
   ordered contract mapping index → `param_name`.
   **This changes the send path:** `send_typed()` now emits positional parameters (no
   `parameter_name`) ordered by `wa_templates.parameter_order()`, never by Python dict
   order — otherwise a reordered dict literal would silently post a customer's name into
   their balance field. Unknown parameter names are rejected outright rather than dropped.
2. **`sub_category` is narrower than documented, and `ORDER_STATUS` is unusable.**
   This account accepts only `{ORDER_DETAILS, ORDER_STATUS, RICH_ORDER_STATUS}`;
   `BOOKING_STATUS` is refused outright. But `ORDER_STATUS` itself fails with `2388210`
   ("There should not be title or button(s) in an order status template"). All six
   therefore use `ORDER_DETAILS`.
3. **Variables cannot lead or trail a template** — `2388299`. Every body needs literal text
   before its first and after its last placeholder.

Also worth knowing: subcode `2388023` means *"content for this name+language is still being
deleted"* — recreating a template within ~a minute of deleting it fails even though the name
is absent from the list API. Three templates carry a `_v2` suffix purely because my own
cleanup tombstoned the originals; the names are otherwise arbitrary.

#### Provisioning: templates are created from code, not clicked through the UI

The six templates cannot be created by Django — they need `POST /{waba}/message_templates`.
`notifications/wa_templates.py` reads `wa_templates.json`, validates it against the Graph
enums, and compiles it into create-payloads; two commands do the rest:

```powershell
python manage.py create_wa_templates --dry-run   # print the exact bodies, call nothing
python manage.py create_wa_templates             # create all six (PENDING until review)
python manage.py check_wa_templates              # status + quality + why it failed
```

`WhatsAppService.create_template()` / `list_templates()` are the WABA-level API calls, sharing
the HTTP + error-describing layer with the send path via `WhatsAppService._graph()`. Both
deliberately ignore `WHATSAPP_ENABLED` — provisioning while the live channel is off is the
intended workflow. They need `WHATSAPP_WABA_ID` (**not** the phone number ID; it is not
discoverable through the API — every edge is refused, so read it off App Dashboard >
WhatsApp > API Setup).

`check_wa_templates` exists because a template that never approves is otherwise invisible:
it maps `rejected_reason` (`INCORRECT_CATEGORY`, `TAG_CONTENT_MISMATCH`, `PROMOTIONAL`, …) to
specific copy advice, and cross-checks the WABA against `.env` so a created-but-unwired
template is flagged. `allow_category_change` is **false** throughout — a template Meta thinks
is promotional should come back REJECTED so we can see and fix it, not get silently
reclassified to MARKETING with different pricing and an opt-in we never collected.
Each entry carries a `sub_category` (`ORDER_STATUS` / `BOOKING_STATUS` / `ORDER_DETAILS`),
which materially improves approval odds and classification accuracy.

### Shipped — finance ledger remediation (`7fcf9a2`, committed + pushed this session)

Found by a full manual pass over the double-entry ledger (headed Playwright against
a seeded DB), then fixed and regression-tested. 786 tests green at time of writing.

1. **`ProjectCost` could never reach the ledger** (HIGH) — `status` defaulted to
   `'pending'`, which was not a member of `STATUS_CHOICES` (draft/approved/paid), so
   the UI rendered the raw string; the list had no actions column, edit/delete URLs
   were unreachable, `status` was read-only in the API, and `post_to_ledger()` is
   gated on `status == 'paid'` — so no user-facing path could ever post one. Fixed:
   `('pending', 'Pending Approval')` added to the choices (migration
   `finance/0009`), `project_cost_approve_view` / `project_cost_pay_view` +
   routes, an actions column mirroring `office_expenses.html`, and `approve` / `pay`
   actions on `ProjectCostViewSet`.
2. **Rs. 35,000 paid-but-unposted** (MEDIUM) — `post_to_ledger()` only fires on the
   write path, so rows that were `paid` before the writers shipped had no voucher and
   the ledger silently under-reported. Added
   `manage.py backfill_ledger_vouchers` (`--dry-run`, idempotent, prints a trial-balance
   check). It recovered 25,000 (office expense) + 10,000 (project cost).
3. **Edit-after-post desync was invisible** (MEDIUM) — FIN-EC-03 means editing a paid
   source never rewrites its immutable voucher, so the two can disagree forever.
   Added `Voucher.total_debit/total_credit/is_balanced`, plus
   `posted_voucher` / `ledger_out_of_sync` on `OfficeExpense` and `ProjectCost`.
   Surfaced as a `⚠ Ledger mismatch` badge in both lists and an escalation banner in
   the edit forms (the mismatch banner supersedes the generic immutability note).
4. **Meaningless balance column in the all-accounts ledger** (LOW) — one running
   balance across mixed-nature accounts; the closing `0.00` was just the dr==cr
   identity. The balance column, the opening-balance card and the closing-balance card
   are now shown only when a single account (or roll-up) is selected; the all-accounts
   view shows posting-line count and a debits-vs-credits `Balanced` check instead.
   Applied to `ledger.html`, `ledger_pdf.html` and the Excel export.
5. **`test_ledger_full.py` deleted** (LOW) — lived at the repo root and ran
   `asyncio.run(test_ledger())` at import time, so `manage.py test` discovery spawned
   a server and a headed browser and blocked for 5 minutes. It also had 4 wrong URLs
   and a broken `'OfficeExpense' in content` assertion. Its coverage was replaced by
   `finance/tests_project_cost_flow.py` and `finance/tests_backfill_ledger.py`.
6. **A paid source could be silently reopened** (MEDIUM, found while fixing #1) — both
   `office_expense_approve_view` and `OfficeExpenseViewSet.approve` accepted a direct
   POST on a `paid` expense and reverted it to `approved` while its locked voucher
   stayed posted. The UI hid the button, but the URL was reachable. Both now refuse
   (web: error toast; API: `409 Conflict`), matching the guard already added to
   `project_cost_approve_view`.

New files: `finance/management/commands/backfill_ledger_vouchers.py`,
`finance/tests_backfill_ledger.py`, `finance/tests_project_cost_flow.py`,
`finance/migrations/0009_alter_projectcost_status.py`.

### Shipped — SendPK review remediation (this session)

Review findings on the fixed-sms integration shipped in `6faf054`, all fixed and
verified (913 tests green, transport re-verified live against SendPK):

- `SMSService.send_typed()` now enforces the template's expected variables:
  a missing required slot refuses to send and names the variable; the one slot
  the caller builds conditionally (`next_installment`) falls back to `none due`
  instead of shipping a raw `#placeholder#`; an unconfigured template names the
  exact `SENDPK_TEMPLATE_*` key to fill in.
- Transport unified on POST (api_key kept out of the request URL) and the
  JSON/plain-text reply parsing is shared with `send()`; confirmed live with
  `OK ID:655087f4-...`.
- A switched-off provider is recorded `skipped`, not `sent` (docs/qa finding #2):
  new `skipped` status (`notifications/0004` migration), Notification Center
  stat + filter option. The Notification Center is read-only; automatic triggers queue
  work for the outbox worker.
- Notification Center filters no longer 500 — Django raises
  `TypeError: Cannot filter a query once a slice has been taken`; the log list
  filters before slicing.
- `settings.py`: every provider is forced off under `manage.py test` (the
  `TESTING` guard), so a key-carrying `.env` can never make the suite a real
  sender. Tests that need a channel live declare it with `override_settings`.

### Shipped (committed + pushed to origin/main)

Two commits landed since 2026-09-08, both on `main` and pushed. Working tree is clean.

- **`aeead4d` — "Client feedback round"** — the client-feedback batch below (booking pricing guards, cancel/reopen, refund + expense workflows, ledger dedup, nominee, welcome email, milestones, UI polish), plus the CLAUDE.md refresh and the SendPK API 3.0 doc. 663 tests green at commit time.
- **`d2e6d34` — "QA remediation"** — permission tightening, read-only expense status, office-delete guard, self-service profile, XSS/ledger fixes (details below). 663 tests green at commit time.

What shipped (client-feedback round):

1. **Booking pricing guardrails** — `Plot` gained `development_charge`, `lease_charge`, `other_charges`; `Plot.total_charges` and `Plot.total_cost` (price + charges) are the single source of truth. Booking create/edit forms and the API serializer reject a `total_amount` below `plot.total_cost` and an `advance_paid` below `plot.holding_deposit`. `Booking` also gained `payment_plan` / `amount_paid` / `total_charges` display helpers.
2. **Confirm requires an advance** — `booking_confirm_view` and the API `confirm` action refuse to confirm when `advance_paid <= 0`.
3. **Cancel / reopen bookings** — new `booking_cancel_view` / `booking_reopen_view` (+ `booking_cancel.html`, `booking_reopen.html`, URL routes). Cancel is blocked while verified payments exist (refund first); it releases the plot to `available` and records `cancelled_at` / `cancelled_by` / `cancelled_reason`. Reopen returns the booking to `pending`, stamps `reopened_at`, and re-reserves the plot. Both write AuditLog entries.
4. **Refund workflow upgrade** — `Refund` gained `refund_method`, `refund_date`, `supporting_document`, `processed_by`, `updated_at`, an `amount > 0` constraint, and `-created_at` ordering. Computed helpers: `total_paid`, `total_refunded`, `refundable_amount` (verified payments − non-rejected refunds), `refund_percentage`. Lifecycle: `pending → approved → processed | rejected`; `process()` marks it processed and posts exactly one ledger row (idempotent, skips if already posted). Validation enforced on model + form + serializer. UI: process button on `refunds.html`; API: `approve` / `reject` / `process` actions with audit logging.
5. **Expense approval workflow** — `Expense` gained `status` (`pending → approved → paid | rejected`), `approved_by` / `approved_at`, `payment_reference`, `receipt_attachment`. New approve / reject / mark-paid views + URLs; approve and mark-paid post the expense to the ledger exactly once; approved/paid expenses are locked from editing.
6. **Ledger de-duplication** — unique constraint on `AccountTransaction` (`reference_type`, `reference_id`); refunds, expenses, and salary payments post via idempotent `update_or_create` keyed on that pair.
7. **Deletion guards** — a project with plots cannot be deleted; an office with expenses or ledger transactions cannot be deleted (enforced in both the web view and `OfficeViewSet.destroy`).
8. **Nominee management** — `customer_nominee_manage_view` + `customer_nominee_form.html` lets staff add/edit/remove a customer's nominee (also shown on customer detail + the portal).
9. **Customer welcome email** — `NotificationService.send_customer_welcome()` fires on customer create (UI + API) and lead conversion; failure-safe and skipped when no email. New `customer_welcome` notification type.
10. **Milestones** — `ProjectMilestone` gained `start_date`, `milestone_type`, `completion_percent`, `progress_date`; form, list (progress bar), and detail updated.
11. **UI polish** — `money` template filter; print stylesheet (hides chrome) + Print button on the sales report; refreshed properties / expenses / refunds / offices / milestones tables.

New files from both commits: `api/tests_booking_pricing.py`; migrations `bookings/0005`, `expenses/0003` + `expenses/0004`, `finance/0004` + `finance/0005`, `notifications/0003`, `payments/0007`, `properties/0006` + `properties/0007`, `customers/0005`; templates `booking_cancel.html`, `booking_reopen.html`, `customer_nominee_form.html`; `Business_SMS_API_3.0.pdf`.

### QA remediation (commit `d2e6d34`)

Permissions and API-contract tightening applied as part of the QA pass:

- **`project_create_view` / `plot_create_view` / plot_edit now require `management_or_above`** (were `login_required` only). Tests updated to give the view-test user an admin profile.
- **Portal customers blocked from staff/financial API reads** — new `core.permissions.is_portal_customer()`; finance `IsFinanceOrAbove` returns `not is_portal_customer(...)`.
- **Office/project-cost `status` is now read-only on the API** (removed from the form; serializer `read_only_fields`). Create always lands `pending` and never auto-posts to the ledger. `OfficeExpense` is moved to `paid` via the `pay` action (posts ledger); `ProjectCost` has no pay action. `ProjectCost.status` default changed from `paid` → `pending` (migration `finance/0005`).
- **`OfficeViewSet.destroy`** refuses deletion while the office has expenses/ledger transactions (was view-only guard).
- **Self-service profile form is `theme`-only** — `role` / `is_active` are no longer user-editable; `UserCreateSerializer` write_only. `CustomerNominee.nominee_name` `blank=True`; expense receipt attachment wired.

**Verification:** full Django suite green — 663/663, `OK` — with `DJANGO_DEBUG=True` + shared venv, run before both commits.

### SMS (SendPK) status

The SMS channel is wired to the SendPK HTTP API (`SMSService`) and **enabled in the local `.env`** (`SENDPK_ENABLED=True`, real `SENDPK_API_KEY`, sender `TEXT SMS`). This account is **fixed-sms**: it rejects free text, so automated sends go through four approved templates via `SMSService.send_typed()` — `SENDPK_TEMPLATE_CUSTOMER_WELCOME=10904`, `_PAYMENT_CONFIRMATION=10901`, `_INSTALLMENT_REMINDER=10902`, `_OVERDUE_PAYMENT=10903` (ids are account-specific; override in `.env`). The free-text `SMSService.send()` remains only for one-off staff messages and will be rejected by the provider. Reference docs: `sendpk_documentation.md` (gitignored) and `Business_SMS_API_3.0.pdf`. Live account findings (2026-09):

- Sends work and are billed (~3.9 PKR/SMS). "Accepted for delivery" only means queued; the delivery report is where real per-number status shows.
- On the shared sender route the message arrived on Telenor showing a generic "TEXT SMS" sender — shared sender names are not carried reliably, and the brand only appears in the auto-appended footer.
- Showing **SAMANA** as the sender requires a branded sender mask approval (one-time; account verification documents needed). After approval set `SENDPK_SENDER_ID=SAMANA` (see the comment in `settings.py`).
- A ported number (Ufone → Jazz) did not receive the shared-route message (routing follows the original operator). For ported numbers pass the `network` parameter (Jazz/Zong/Ufone/Telenor), or verify the branded route resolves MNP automatically.

### Production deploy notes

Production runs commit `f6243b5` as of 2026-11-23. The stack is docker compose on the VPS. Env vars (`DJANGO_SECRET_KEY`, `DB_*`, `EMAIL_*`, `SENDPK_*`, `OPENROUTER_API_KEY`) must be supplied there. The update sequence is `git pull origin main`, `docker compose build web worker scheduler`, then `docker compose up -d web worker scheduler`. The account-head transaction fix and the ledger contra-account column need no migration. The earlier note about `d2e6d34` is historical.

## Client meeting notes batch — local only, NOT pushed (2026-12-19)

Nine items from the 2026-12 client meeting, built after an audit of all 20 requirements found
6 already done, 6 partial and 5 missing. Four items were **deliberately deferred** (see the end
of this section) because they need a product decision rather than effort.

| # | Item | Where | Migration |
|---|---|---|---|
| 1 | Expenses search (both lists) | `expenses/views.py`, `finance/views.py::office_expenses_view` + templates | none |
| 2 | Closed projects: 3 API holes closed | `BookingSerializer.validate` (PATCH), `ReservationSerializer.validate`, `ReservationViewSet.convert` | none |
| 3 | 3 ID generators missed by F26 | `Voucher`, `Employee`, `Agent` now use `IdSequence` | none |
| 4 | Project-grouped plot picker | `bookings/forms.py::GroupedPlotChoiceField` (booking + reservation) | none |
| 5 | Plot import accepts `.xlsx` | `properties/forms.py`, via the shared reader | none |
| 5b | **Shared spreadsheet reader** | new `core/spreadsheets.py` | none |
| 6 | Attendance import (CSV + Excel) | new `hr/importers.py`, `hr/views_attendance_import.py`, `AttendanceImport` | `hr/0005` |
| 7 | Employee self-service payslips | `hr/views.py` (3 routes) + `templates/hr/payslip_pdf.html`; HR gets the same PDF | none |
| 8 | HR-visible leave balance | `hr/models.py::leave_balance`, HR leaves list + employee detail | none |
| 9 | Print rule that blanked pages | `static/css/erp.css` `@media print` | none |

**254 new tests.** Notes for whoever picks this up:

- **`core/spreadsheets.py` is the piece to understand.** One reader for CSV and `.xlsx`, shared
  by the plot and attendance importers so Excel support exists once. It sniffs format by **magic
  bytes, not extension** (users rename files both ways), closes the workbook in a `finally`
  (`read_only` leaves the zip handle open and locks the file on Windows), and does **not**
  consult `ws.max_row` for the row cap — in read-only mode that comes from an optional
  `<dimension>` record that non-Excel writers omit or get wrong.
- **Cell stringification is most of that module.** openpyxl returns real objects, so without it
  `5.0` reaches a field expecting `5`, `str(Decimal('1000').normalize())` is `'1E+3'`, a date
  cell is a `datetime` whose `str()` is `'2026-01-05 00:00:00'`, and `bool` — a subclass of
  `int` — renders as `'1'` unless tested first. The plot-import tests deliberately write **real
  types** into the workbook; a test that pre-stringified would pass with this wholly broken.
- **The attendance importer validates against the model, not `AttendanceForm`.** That is the one
  place it departs from the plot-import pattern it otherwise copies. `AttendanceForm` is a
  `ModelForm`, so `_post_clean` runs `validate_unique` against
  `unique_together('employee','date')` — which would mark **every row invalid on re-import**,
  the exact case the feature exists for. Rows go through
  `full_clean(exclude=['employee'], validate_unique=False)`.
- **Attendance dates are ISO-only, rejected rather than guessed.** `03/04/2026` is two different
  days depending on who wrote the sheet, and a file silently shifted by nine months is the worst
  failure available here.
- **Payslip ownership lives inside the queryset.** `_own_slip_or_404` filters on
  `employee=` and `status__in=`, so "not yours", "not visible yet" and "doesn't exist" are one
  path returning **404** — a 403 would confirm a colleague's slip exists. The PDF route uses the
  same guard rather than its own lookup. `draft` slips are hidden; an `approved`-but-unpaid slip
  carries a "PROVISIONAL — not proof of payment" banner.
- **The self-service routes are deliberately absent from the capability registry.** Not an
  oversight: `core/tests_capability_parity.py` only collects views stamped with `_erp_roles` by
  `_web_gate`, and adding them to `UNGOVERNED_URL_NAMES` would *break* the build, since that
  test asserts every ungoverned name is role-gated. `hr_my_leave` has worked this way since it
  shipped. There is a comment in `hr/urls.py` saying so.
- **The leave-balance bugs were worse than the brief.** The entitlement and arithmetic existed,
  but `used` was summed over the employee's **entire history** against an *annual* allowance, so
  everyone read 0 remaining after ~2 years; and approval checked nothing at all. Over-approval
  is still possible (carried-over and compassionate leave are real) but now needs an explicit
  "Approve beyond balance" tick.
- **`IdSequence._highest_existing` is now prefix-scoped.** `Voucher.voucher_number` is
  `<voucher_type>-00001`, so one column carries several independent sequences; without the
  filter a brand-new `JV` would seed from the highest `BP`. No-op for the single-prefix models.
- **Corrected while implementing:** the plan called voucher-number reuse "the serious one". It
  is **unreachable** — `Voucher.delete()` and `VoucherQuerySet.delete()` both raise. The real
  benefit is narrower (highest-*id* vs highest-*suffix*). The plan also said to replace five
  `exclude(status='inactive')` idioms; four of those are correct as they stand, and changing the
  payment form's would have **hidden bookings in completed projects**, making it impossible to
  record an installment against one.

**Since resolved (2026-12-22), and this list was stale:** ledger PDF **column selection** is
built (`templates/finance/ledger.html`, honoured by both exports); the consolidated **Assets**
total is built as the balance-sheet GL figure (`finance/reporting.py::assets_as_at`) — there is
still no fixed-asset register, and that limit is deliberate; `coming_soon` **stays bookable**
(owner, 2026-12-22 — the client was explicit only about hiding Completed and Inactive, and
removing it would silently block pre-launch sales).

**Still deferred:** the open-ended "make the ERP user-friendly"; a fixed-asset register; and
**`/media/` is served unauthenticated**, so employee CNIC scans download by URL without a
login — the fix interacts with how Caddy serves `/media/*`, so it is a deployment decision.

**Not deferred — reinterpreted.** The "five-level Add/Modify/Delete/Report/Read-Only taxonomy"
framing came from the 12/10 written summary, not from the client's own words, and chasing it
literally was a mistake. The owner's reading (2026-12-22): *"we already have roles with
different permissions; the only request is that a super-admin can restrict or allow a
particular user's access."* That is `core/views_permissions.py`, which already shipped. See the
API-override section below for the one half of it that was genuinely missing.

## Per-user permission revokes now bind on the API too — local only (2026-12-22)

A super-admin could already grant or revoke any of the 61 capabilities per user
(`core/views_permissions.py`). **The revoke only ever closed the web page.** Revoke "Record a
payment" from an `accounts` user and the form redirected, while `POST /api/payments/` kept
returning 201.

**Why.** `request_allows` is the single gate for web and API, and it consults a user's
capabilities only when the role tuple it was handed is *identical* to the capability's.
Every DRF permission class passes a **different tuple for writes than for reads** —
`IsPaymentsRead` reads on `PAYMENTS_ACCESS_ROLES`, writes on `ADMIN_ROLES` — so on a write the
tuples never matched, the capability branch was skipped, and the gate degraded to the plain
role test. Same shape as the six web-gated/API-not holes found in the December sweep.

**The fix** is `core/permissions.py::api_write_allows`, called from the write branch of every
DRF permission class, plus `API_WRITE_CAPABILITY_BY_BASENAME` in `core/capabilities.py`
mirroring each endpoint onto the capability its web twin already uses.

**The rule is deliberately narrow: an explicit revoke denies; nothing else changes.** Both
halves matter, and the second was got wrong first:

- **A grant must not widen.** Several API write tuples diverge from the capability naming the
  same action — `booking` writes exclude `accounts` while `bookings.create` includes it — so
  honouring grants would move default access under cover of a wiring fix.
- **A non-default must not deny.** The obvious rule, `role_floor and code in
  effective_capabilities(user)`, still subtracts: `sales` may POST a reservation by role, but
  `properties.manage` is not a sales default, so that version silently took six endpoints away.

That second mistake was caught by **`api/tests_api_permission_matrix.py`**, which is the piece
worth knowing about. It drives all 43 router endpoints as all 9 roles and pins the resulting
765 status codes against a recorded baseline. Re-record only when a change of default access is
intended:

```bash
RECORD_API_MATRIX=1 DJANGO_DEBUG=True python manage.py test api.tests_api_permission_matrix
```

Other things worth knowing:

- **Keyed on `view.action`, not the URL.** `/api/payments/` and `/api/payments/<pk>/verify/`
  both strip to the basename `payment`, so resolving from the URL alone would have applied the
  *create* capability to a verification.
- **`permission_overrides()` / `is_revoked()`** were split out of `effective_capabilities()`
  because the API must distinguish "revoked by a super-admin" from "never a default of this
  role". Both are absent from the effective set; only the first may close an endpoint. They
  share the same single per-request query, and `invalidate_capabilities` now clears both memos.
- **`core/api_views.py::IsSuperAdmin` and `IsStaffOrAbove` are dead code** — `bookings` defines
  its own `IsStaffOrAbove`. Left alone, but do not assume they guard anything.
- **Pre-existing bug noticed, not fixed:** `POST /api/payments/<bad pk>/verify/` raises
  `Payment.DoesNotExist` and 500s, because the action uses `.get()` rather than
  `get_object_or_404`. Out of scope here; worth a one-line fix.
- The build gate is `core/tests_capability_parity.py::ApiWriteCapabilityTests` — a new writable
  viewset must declare a write capability or be named in `UNGOVERNED_API_BASENAMES`. It caught
  a stale `companysettings` entry during this change (a `GenericViewSet` with no CRUD write).

## `{# #}` is a SINGLE-LINE comment in Django — this shipped to production (2026-12-25)

Django's lexer matches `{#...#}` **only when no newline falls between the delimiters**. A
comment written across several lines is not a comment: it is rendered verbatim into the page.

Seven of them reached production in the `c569aa2` release. The worst was in
`templates/base.html`, inside the top bar — so a paragraph about `aria-expanded` appeared on
**every authenticated page**, including the dashboard and the ledger. Two more were in
`templates/hr/payslip_pdf.html`, which printed commentary into an employee's payslip.

```django
{# fine on one line #}

{% comment %}
   Anything longer than one line must use this form.
{% endcomment %}
```

**Why nothing caught it.** Every individual failure mode was absent: the template still
compiles, no exception is raised, no view changes behaviour, and the status code stays 200. It
is visible only by *looking at the rendered page* — which is precisely what a test suite does
not do, and what a browser sweep would have caught. The Playwright suites assert on roles and
locators, not on stray text.

`core/tests_template_comments.py` now scans every template under the configured `DIRS` and
fails the build on a multi-line or unclosed `{# #}`. It also renders `/dashboard/` and asserts
no `{#`, `#}`, `{% comment %}` or `{% endcomment %}` reaches the browser, plus a
can-this-guard-actually-fire test — a previous guard in this codebase passed only because it
was matching the prose of the comment explaining the fix.

## Outbound providers are blocked on a DEBUG server (2026-12-17)

`settings._provider_enabled` refuses to send when `DEBUG` is on. It gates **all four**
providers — email, SendPK SMS, WhatsApp and the AI/OpenRouter calls — because they all route
through that one helper.

```powershell
# Normal local work and all browser-driven testing: nothing leaves the machine.
python manage.py runserver

# Deliberately reach a real provider (verifying a WhatsApp template, confirming
# SendPK delivery to your own handset). One visible act, not four quiet ones.
$env:ALLOW_OUTBOUND_IN_DEBUG='True'; python manage.py runserver
```

**Why it exists.** The pre-existing guard was `TESTING = sys.argv[1:2] == ['test']`, which keeps
`manage.py test` safe but says nothing about `runserver` — and every Playwright suite drives a
real dev server. Running them against a `.env` holding production credentials put **278 WhatsApp
messages** through the Graph API in one afternoon, each with a real `wamid`, to 138 numbers of
which 37 belong to live `Customer` rows. SendPK attempted 351 and was saved only by an expired
key and an unwhitelisted IP; the mail relay accepted 566. No application code was wrong —
sending a booking notification on booking creation is what that code is *for*. The problem was
that a dev box could do it. See finding **F29**.

Production is unaffected (it runs `DEBUG=False`), and the guard only ever subtracts permission,
so a disabled `.env` flag still wins. Tests that need a channel live keep using
`override_settings(SENDPK_ENABLED=True)`, which sets the attribute directly and bypasses the
helper.

**Open question for the owner:** whether the dev `.env` should carry live WhatsApp/SendPK/SMTP
keys at all. The guard makes an accident hard; removing the keys makes it impossible.

## Commands

The working virtualenv is **`D:\samana\.venv312`** (Python 3.12) — activate it as below, or call its `Scripts\python.exe` directly. Always run with `PYTHONPATH` unset (`env -u PYTHONPATH` in bash): a stray `PYTHONPATH` from the surrounding tooling can shadow the venv packages and break imports. Note: the `.venv312` inside this checkout is an incomplete copy (no pydantic / langchain, so the AI-backed tests fail under it) — use the shared venv for the full run. The README's `venv` is stale.

```powershell
# Activate (PowerShell)
D:\samana\.venv312\Scripts\Activate.ps1
# or Bash
source /d/samana/.venv312/Scripts/activate

# Run dev server
python manage.py runserver

# Migrations
python manage.py makemigrations
python manage.py migrate

# Tests — full suite, one app, or a single test.
# IMPORTANT: prefix DJANGO_DEBUG=True (bash) or set $env:DJANGO_DEBUG='True'
# (PowerShell) — see the note below the commands. Without it the suite
# mass-fails with 301 redirects (SECURE_SSL_REDIRECT is `not DEBUG`).
DJANGO_DEBUG=True python manage.py test
DJANGO_DEBUG=True python manage.py test payments
DJANGO_DEBUG=True python manage.py test payments.tests.PaymentModelTest.test_payment_id_generation

# Django shell / superuser / migrations check
python manage.py shell
python manage.py createsuperuser
python manage.py showmigrations
```

**Set `DJANGO_DEBUG=True` when running tests.** With the `.env` default (`DJANGO_DEBUG=False`), `SECURE_SSL_REDIRECT` redirects every test-client request (301), so the suite mass-fails with hundreds of bogus failures.

**Suite size: 2,429 tests, roughly 27–32 minutes** on SQLite (2,164 before the 2026-12-22
security batch). PostgreSQL via `deploy/pg_test.ps1` takes a little longer. Single apps are far
quicker — `finance` ~370, `hr` ~195, `payments` ~160.

**Do not start a full run while you are still editing.** Three runs were wasted this way in one
session: Python binds modules at start, so a tree edited mid-run reports a mixture of old and new
code, and the failures are impossible to attribute. Run `manage.py check` and
`makemigrations --check --dry-run` first — a model changed without its migration shows up as a
baffling unrelated error in `api.tests_password_reset.test_no_pending_migrations`.

### A green suite on SQLite does not mean production works

Tests run on SQLite; **production runs PostgreSQL**. SQLite silently tolerates
things PostgreSQL rejects, so the suite is blind to an entire class of bug:

| SQLite | PostgreSQL |
|---|---|
| Ignores `VARCHAR(n)` limits | `DataError: value too long` |
| `cursor.execute()` returns the cursor, so `.fetchone()` can be chained | psycopg2 returns `None` → `AttributeError` |
| `has_select_for_update = False`, so the "outside of a transaction" check never fires and row locking is a silent no-op | Raises `TransactionManagementError` |
| A failed statement leaves the transaction usable | Poisons it: *"current transaction is aborted"* |
| `sqlite_sequence` is rolled back, so the first row of every test is `pk=1` | Sequences are non-transactional; pks climb across tests |

Four real defects were found this way, all of which passed 2,000+ SQLite tests:
restore silently skipping every sequence reset, a public unauthenticated 500 on
the corporate lead form, and a test asserting `args=[1]`. Run the suite against
a throwaway PostgreSQL cluster before any release:

```powershell
.\deploy\pg_test.ps1                              # whole suite
.\deploy\pg_test.ps1 -TestLabels payments,finance # one or more apps
```

It builds its own cluster on port 55433 from the installed PostgreSQL binaries,
runs the suite, and deletes it. It needs **no administrator rights** and never
touches an existing PostgreSQL service, data directory or config.

Default login: `admin` / `admin123`. Login URL `/login/`, post-login staff land on `/dashboard/`, customers on `/portal/`.

Useful scripts: `populate_dummy_data.py` (seed data), `debug_revenue.py` (ad-hoc revenue debugging).

## Architecture

### `core/` is the hub — most HTML views live there

Despite each module having its own `views.py`, **`samana_erp/urls.py` routes nearly every ERP page to functions in `core/views.py`** (~2000 lines): customers, properties, bookings, payments, receipts, PDFs, users, audit logs, backup, the corporate home page, and the customer portal. When working on an ERP page, the view logic is almost always in `core/views.py`, not the app's `views.py`.

The domain apps split responsibilities like this:

- **`core/`** — the monolith view layer, plus `UserProfile` (role + theme), `AuditLog`, `Lead`, approval-chain models, permission decorators (`permissions.py`), template context processors, and backup.
- **`customers/`, `properties/`, `bookings/`, `payments/`** — models, forms, serializers, and DRF `api_views.py` (ViewSets). Their own `views.py` are largely unused for the ERP.
- **`finance/`, `hr/`, `expenses/`, `notifications/`** — active template views with their own `urls.py`.
- **`api/`** — a single DRF `DefaultRouter` (`api/urls.py`) that registers every app's ViewSet; auth/session endpoints live in `api/views.py`.

### Data model (core business relationships)

```
Project ──< ProjectPhase ──< Plot ──< Booking ──< Payment
                                  │
                                  ├──< InstallmentPlan (1:1) ──< Installment
                                  └──< BookingTransfer / Refund / EarlySettlement
Customer ──< Booking / CustomerLedgerEntry / CustomerNominee / ReceivableAging
```

- **Booking.installment_plan** is a `OneToOneField`; `InstallmentPlan.auto_generate()` creates `Installment` rows on demand.
- **Payments** have a status workflow (`draft → pending → verified / rejected / bounced / reversed`) and `PaymentAllocation` joins payments to installments.
- **Expenses** are project-scoped and standalone (no customer/booking linkage).
- **Booking lifecycle**: `pending → confirmed → ...`, plus `cancelled` (cancel releases the plot to `available`; reopen returns it to `pending` and re-reserves it). Confirming requires `advance_paid > 0`; cancelling is blocked while verified payments exist (refund first). Booking amounts are validated against `Plot.total_cost` (price + development/lease/other charges) and `plot.holding_deposit`.
- **Refunds**: `pending → approved → processed | rejected`; `refundable_amount` = verified payments − non-rejected refunds. Processing posts exactly one ledger row (idempotent).
- **Account ledger**: double-entry `Voucher` and `VoucherLine` are the book of record. `AccountTransaction` is deprecated and has no writers. Source vouchers are unique on (`reference_type`, `reference_id`). Payment, Refund, Expense, ProjectCost, OfficeExpense, SalaryPayment and BookingDelivery post through `finance/accounting.py`.

### Auto-generated IDs

IDs are generated in `Model.save()` by parsing the last record's numeric suffix (not DB sequences). Prefixed formats: `CUS-00001` (Customer), `BKG-00001` (Booking), `PAY-00001` (Payment), `GRP-00001` (BookingGroup), `RCP-00001` (Receipt). Receipts also get a fiscal-year `receipt_number` like `RCP-FY25-26/00001` (July–June fiscal year).

### Role-based access control

Roles: `super_admin`, `admin`, `management`, `accounts`, `sales`, `hr`, `project_manager`, `contractor`, `staff` (defined in `core/models.py` `UserProfile.ROLE_CHOICES`).

- Decorators in `core/permissions.py`: `role_required`, `super_admin_required`, `admin_or_above`, `management_or_above`, `finance_or_above`, `payments_access`. They redirect to `/dashboard/` with a message on denial.
- `core/context_processors.py` (`erp_context`) injects per-role flags (`can_view_payments`, `can_manage_users`, `can_delete`, etc.) into every template for role-aware UI.
- DRF equivalents (`IsAdminOrReadOnly`, `IsSuperAdmin`, `IsStaffOrAbove`) live in `core/api_views.py`.
- A superuser is always treated as `super_admin` regardless of profile.

### Revenue semantics

The current reporting model separates three numbers:

- **Collected** is the total of verified payments.
- **Recognized revenue** comes from posted revenue account lines after delivery.
- **Customer advances** remain a liability until the booking is delivered.

`finance/reporting.py` supplies the collected, customer advances, recognized revenue, expenses and profit figures used by the dashboard and financial reports. Do not use `Booking.advance_paid` as headline revenue.

### PDFs

Generated from Django templates via **xhtml2pdf** (`pisa`) in `payments/pdf_utils.py` (`render_to_pdf`, `generate_receipt_pdf`, `generate_invoice_pdf`, `generate_customer_profile_pdf`). `payments/utils.py` has `amount_in_words()` using Pakistani numbering (Crore/Lakh). Receipts/invoices/customer profiles each have dedicated `*.pdf.html` templates.

### Notifications

`notifications/services.py` provides `EmailService`, `SMSService`, `WhatsAppService`, and a `NotificationService` facade that logs every send to `NotificationLog` (with `provider_message_id` for SMS).

`notifications/wa_templates.py` + `notifications/wa_templates.json` are the spec and compiler
for the six WhatsApp templates; `manage.py create_wa_templates` / `check_wa_templates` provision
and audit them. See Work status above.

- **Email** — uses SMTP (Brevo relay) when `EMAIL_HOST` / `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` are set, otherwise Django's console backend. Gated by `EMAIL_ENABLED`.
- **SMS** - real SendPK HTTP API integration (not a stub): `send()` posts the legacy free-text form, while `send_typed()` posts an approved fixed-sms template (`template_id` + a JSON message mapping `#slots#` to caller params) with strict variable validation. Both normalize Pakistani numbers to `92XXXXXXXXXX`, store the returned message id, and expose `check_delivery()` / `check_balance()`. Env: `SENDPK_ENABLED`, `SENDPK_API_KEY`, `SENDPK_SENDER_ID`, `SENDPK_BASE_URL`, `SENDPK_TEMPLATE_*` (10901-10904). Enabled in the local `.env`; forced off under `manage.py test` by the `TESTING` guard in `settings.py`.
- **WhatsApp** — real WhatsApp Business Cloud API integration (not a stub): posts to `graph.facebook.com/v25.0/{phone_id}/messages`, gated by `WHATSAPP_ENABLED`. Env: `WHATSAPP_API_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_API_VERSION`. Falls back to a `wa.me` click-to-chat URL when disabled. Verified live 2026-10: HTTP 200 `accepted`, template delivered from `+92 320 6229330`.
  Transactional notifications go out as **Meta-approved templates** via `WhatsAppService.send_typed()` — free-form text is rejected outside the 24h customer service window (error 131047), so all five `services.py` triggers plus `booking_confirm_view` pass `template_params` to `NotificationService.send_notification()`. The six template bodies are specified in `notifications/wa_templates.json`; each is enabled by its own `WHATSAPP_TEMPLATE_*` setting, and a blank value fails that notification with a log message naming the setting. Staff free-form sends (the notifications view) stay on `WhatsAppService.send()` and are warned about the 24h rule in the UI. Graph error bodies are parsed and translated (`WhatsAppService.ERROR_HINTS`) instead of collapsing into a bare HTTP status, and the returned `wamid` is stored in `provider_message_id` for delivery tracking.
- Triggers: payment confirmation, booking notification, installment reminder, overdue alert, receipt notification, and customer welcome (fires on customer create via UI + API and on lead conversion; failure-safe so a broken email can never break the customer transaction).

### Backup / restore

`core/backup.py` serializes each DB table to CSV and bundles media into a zip. Restore is exposed via `core/views.py` (`backup_restore_latest_view`, `backup_restore_upload_view`) and gated by `admin_or_above`.

### Corporate website & React

The public site is a Django template (`templates/corporate/home.html` extending `corporate_base.html`); its forms POST to `lead_submit` which creates `core.Lead` rows. `frontend/dist/` is a compiled Vite React build (`index.html` + hashed assets) with **no `src/` or `package.json` in the repo** — the React source lives outside this checkout, so treat `frontend/dist/` as a generated artifact. `docs/superpowers/specs/2026-07-24-react-frontend-design.md` documents the intended SPA design.

## Notes & gotchas

- `requirements.txt` is **UTF-16 encoded** (a BOM + wide chars); open it carefully — normal UTF-8 tooling may garble it. Key deps: `Django==6.0.7`, `djangorestframework`, `psycopg2-binary`, `django-cors-headers`, `xhtml2pdf`, `requests`.
- `AGENTS.md` and `docs/superpowers/` hold planning/spec artifacts (spec-driven development); `README.md` has module and API-endpoint tables. `opencode.json` enables the `superpowers` plugin.
- Templates live in `templates/` with the ERP base as `base.html` / `base_form.html` and the corporate base as `corporate_base.html`. Theme CSS files (`theme-*.css`) correspond to `UserProfile.THEME_CHOICES`.
- Static files (hand-written) live in `static/` (`css/`, `js/`); the React build outputs to `static/assets/`.
