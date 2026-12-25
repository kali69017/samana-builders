# Confirmed findings — live reproduction (2026-09-13)

Reproduced against the local dev server http://127.0.0.1:8000 (DJANGO_DEBUG=True).
"CONFIRMED (live)" = observed over real HTTP via the browser (Playwright MCP `fetch`) or
`requests`. "CODE-CONFIRMED" = unambiguous in source (file:line cited); will be re-confirmed
by the test suite as RED tests.

> **All findings below are RESOLVED (2026-10-10).** See `SECURITY_REMEDIATION.md` and
> `CLAUDE.md` "Work status" for the fix + verification for each (F1–F8 and the notification /
> finance security tests). Several were already fixed in code by the time of the audit and are
> regression-guarded; the rest were closed in the hardening pass. This file is the historical
> record; the live RED-test inventory lives in the E2E suites.

## Priority 1 — Critical

### F1 — Vertical privilege escalation (API): any staff user can self-elevate to super_admin
- **Status: CONFIRMED (live).**
- **Proof:** logged in as `qa_sales` (role `sales`), then
  `PATCH /api/profile/update_profile/ {"role":"super_admin"}` → HTTP 200 →
  `GET /api/auth/me/` returned `role: "super_admin"`.
- **Root cause:** `ProfileViewSet.update_profile` is `IsAuthenticated`
  (`core/api_views.py:121,130-138`); `UserProfileSerializer.fields` includes `role` and no
  `read_only_fields` (`core/serializers.py:9-14`).
- **Severity: Critical.** Any employee with a profile can become super_admin, bypassing all RBAC.

### F2 — Vertical privilege escalation (web): portal customer self-creates a super_admin profile
- **Status: CONFIRMED (live).**
- **Proof:** logged in as `qa_customer` (non-staff portal customer, no profile), then
  `POST /profile/` with `role=super_admin` → `GET /api/auth/me/` returned `role: "super_admin"`.
- **Root cause:** `profile_view` is `@login_required` only (`core/views.py:2003-2032`) and saves
  `UserProfileForm` whose `fields = ['role','theme','is_active']` has no `clean_role` guard
  (`core/forms.py:20-29`).
- **Severity: Critical.** A customer can grant themselves super_admin.

### F3 — Systemic IDOR / PII read-open (API)
- **Status: CONFIRMED (live).**
- **Proof:** as `qa_customer` (role `customer`), all of these returned HTTP 200 with full data:
  - `/api/customers/` — 70 rows incl. `cnic`, `phone`, `email`, `address`
  - `/api/users/` — 24 rows incl. `profile` (role/phone/cnic)
  - `/api/bookings/` — booking `total_amount`/`advance_paid`/`customer_name`
  - `/api/payments/` — `amount`, `cheque_number`, `method_data`, `customer_name`
  - `/api/employees/` — `cnic`, `phone`, `salaries` (Basic Salary 75000.00)
  - `/api/audit-logs/` — 100 rows incl. `ip_address`
  - `/api/leads/` — 105 rows incl. `phone`/`email`
  - `/api/agents/` — 52 rows incl. `cnic`/`phone`/`commission_rate`
  - `/api/receipts/` — 200 (empty)
  - `/api/company-settings/summary/` — `revenue`, `net_profit`
- **Root cause:** every ViewSet permission class returns `True` for `SAFE_METHODS` to *any*
  authenticated user (`IsAdminOrSuperAdmin` customers/properties, `IsStaffOrAbove` bookings,
  `IsStaffReadAdminWrite` payments, `IsHRManagement` hr, `IsFinanceOrAbove` finance,
  `IsAdminOrReadOnly` core). No `is_staff`/role check on reads.
- **Severity: Critical.** A customer can read the entire business roster (PII + financials).

## Priority 2 — High

### F4 — CSRF via GET on expense approve/reject/mark-paid
- **Status: CONFIRMED (live).**
- **Proof:** created a `pending` Expense, then a plain `GET /expenses/<id>/approve/` as a
  finance user → HTTP 200, `expense.status` became `approved`, and the ledger row was posted.
- **Root cause:** `expense_approve_view` / `expense_mark_paid_view` / `expense_reject_view`
  have no `request.method == 'POST'` check (`expenses/views.py:116-178`). GET skips CSRF.
- **Severity: High.** A crafted link/img can approve/pay/reject an expense without CSRF.

### F5 — Booking reopen conflict (two active bookings on one re-sold plot)
- **Status: CODE-CONFIRMED.** `booking_reopen_view` sets the plot to `reserved` with no check
  that it wasn't re-booked (`core/views.py:1307`). To be re-confirmed by test `BOOK-EC-01`.
- **Severity: High.**

### F6 — Money-flow races / missing status guards (payments)
- **Status: CODE-CONFIRMED.** `payment_reverse_view` has no status guard (reversing a
  draft/pending payment corrupts `advance_paid`/installment balances) (`payments/views_workflow.py:127-153`);
  `refund_approve_view` lacks a `status=='pending'` check (double-approve reduces `advance_paid`
  twice) (`payments/views_workflow.py:193-212`); verify has a check-then-act race with no
  `select_for_update` (`payments/views_workflow.py:69`, `api_views.py:99-167`). Re-confirmed by
  tests `PAY-EC-01/02/03`.
- **Severity: High.**

### F7 — Stored XSS in AI insights/history + AI HR chat
- **Status: CODE-CONFIRMED (static sink).** `templates/ai/insights.html:257-261` injects an
  unescaped LLM `result` via `innerHTML`; `templates/ai/hr.html:70` uses `insertAdjacentHTML`
  with a partial escape (only `&lt;`). Live trigger needs a crafted LLM response / stored payload.
  Re-confirmed by tests `AI-SEC-01`, `FE-SEC-01/02`.
- **Severity: High.**

### F8 — HR API read-open + leave status writable
- **Status: CONFIRMED (live read) + CODE-CONFIRMED (status).**
- **Proof (read):** `qa_customer` read `/api/employees/` → 200 with `cnic`, `phone`, `salaries`.
- **Proof (status):** `LeaveSerializer.read_only_fields = ['id','applied_on','approved_by']`
  (`hr/serializers.py:146-151`) — `status` is writable, so a client can PATCH `status='approved'`
  without the `approve` action's `approved_by` stamp.
- **Severity: High.**

---

# Manual run 2026-12-07 — findings (F9 onwards)

> Raised while hand-executing `specs/*.md` against `db.manual-base.sqlite3`
> (see `specs/MANUAL_RUN.md`). Numbering continues the F-series so the two sets never collide.
>
> **All eleven are RESOLVED (2026-12-07)** — each carries a `RESOLVED` line naming the fix and
> its regression cover. Four of them (F13, F14, F16, F17) were defects in the 2026-12 feature
> work itself; F9/F10/F11/F12/F18/F19 are pre-existing, and F15 was a missing decorator on a
> view that predates this batch. Full Django suite green after the fixes.
>
> Fixed, **not** committed or pushed — production still runs `f6243b5`.

## Priority 2 — High

### F19 — 15 bad logins from one IP lock out every account from that IP, permanently under load
- **RESOLVED 2026-12-07.** The per-IP tally counts only failures against **existing** usernames and the ceiling is raised to 50; a request rejected *by* the lockout is no longer recorded, so the window can expire under load. Regression cover: `core/tests_login_lockout.py`.
- **Status: CONFIRMED (live).** Pre-existing (the lockout predates the 2026-12 work).
- **Scenario:** found while executing Phase 9; it is what invalidated that run.
- **Proof:** on a cleared `LoginAttempt` table:
  1. 15 failed logins from `127.0.0.1` against **non-existent** usernames (`nobody0`…`nobody14`)
     — no real account is implicated.
  2. Five subsequent logins with **correct** credentials for the real `qa_management`:
     **`['LOCKED','LOCKED','LOCKED','LOCKED','LOCKED']`**.
  3. The IP's failure count grew **15 → 20** — *each rejection is itself recorded as a
     failure* — and the newest failure row is timestamped at the moment of the latest attempt,
     so the 15-minute window **restarts on every attempt**.
  4. `POST /api/auth/login/` with correct credentials → **HTTP 429**
     `{"detail": "Too many failed attempts. Try again after 15 minutes."}`.
- **Root cause:** `_login_locked_out` (`api/views.py:23-37`) applies a second threshold of
  `MAX_LOGIN_ATTEMPTS * 3 = 15` failures **per IP address**, counted across *all* usernames.
  Both callers then do `_record_login_attempt(username, ip, False)` **inside** the lockout
  branch (`core/views.py:60-63`, `api/views.py:79-81`), so a rejected attempt extends the
  window it was rejected by. Under sustained traffic the lock never expires. (It *does*
  expire when traffic stops — `AUTH-EC-08` confirms a correct login succeeds once the rows
  age past 15 minutes.)
- **Severity: High.** An unauthenticated attacker needs 15 requests to lock out an entire
  office: most sites egress through one NAT address, so this is a whole-company denial of
  service that **self-sustains** as locked-out staff retry, and nothing in the UI clears it —
  recovery means deleting `core.LoginAttempt` rows in the database. The per-*account* lock
  (5 attempts) is reasonable; the per-IP multiplier plus the self-renewal is not.
- **Fix:** (a) do **not** record an attempt that was rejected by the lockout — that one line
  removes the self-renewal; (b) reconsider the per-IP threshold entirely, or scope it to
  failures against *existing* usernames and raise it well above a shared office's normal
  fumble rate; (c) expose a reset for an administrator.
- **Collateral:** this is why the Phase 9 Playwright run is not a valid measurement — see
  `specs/MANUAL_RESULTS.md` Phase 9.

### F15 — A portal customer can create a booking for someone else and take a plot off the market
- **RESOLVED 2026-12-07.** `booking_create_view` is now `@booking_create_access`
  (`BOOKING_CREATE_ROLES` = super_admin / admin / management / accounts / sales), with a new
  `bookings.create` capability so `core.tests_capability_parity` governs it. **Correction to
  the first attempt:** I initially used `@management_or_above` on the reasoning that it should
  match `bookings_view`. That broke `bookings/tests_maker_checker.py`, which exercises the web
  form for exactly `('management', 'sales', 'accounts', 'admin', 'super_admin')` — so sales and
  accounts opening a booking is **intended**, and creation is deliberately wider than the
  management-tier list and detail pages. The existing test was the authority on intent.
  Regression cover: `core/tests_booking_create_gate.py`.
- **Status: CONFIRMED (live).**
- **Scenario:** `BOOK-SEC-10` (`specs/bookings.md`).
- **Proof:** logged in as `qa_customer` — a **non-staff portal customer with no
  `UserProfile`** — then a single `POST /bookings/create/`:

  | Effect | Observed |
  |---|---|
  | Booking created | **`BKG-00019`**, `status=pending`, `created_by=qa_customer` |
  | For whom | customer **`CUS-00320`** — *not* the portal user's own `CUS-00290` |
  | Plot | `QAF-A-FREE` flipped `available` → **`booked`** |
  | Payment | pending **`PAY-00027`** for `150,000.00` created |
  | AuditLog | one row, `action=create`, `model_name=Booking`, `user=qa_customer` |
  | Response | **302 → `/portal/`** |
  | Can they then read it? | `GET /bookings/499/` → **302** (denied) |

  So the write succeeds, is attributed to them, and is then invisible to them — they cannot
  see or undo what they just created. `GET /bookings/create/` also returns **200** for
  `qa_pm` (project_manager), `qa_contractor`, `qa_staff` and `qa_hr`, all of which are
  correctly **302** on `/bookings/` itself.
- **Root cause:** `core/views.py:1204-1207` decorates `booking_create_view` with only
  `@login_required` (plus `@transaction.atomic` and `@never_cache`) — **no role decorator** —
  while its siblings are gated (`booking_detail_view` is `@management_or_above`). The form's
  `customer` field is a plain `ModelChoiceField` over every `Customer`, so there is no
  ownership check either. The capability registry does not govern this route.
- **Severity: High.** An untrusted principal performs a privileged financial write. Concretely:
  (a) **inventory denial** — any available plot can be flipped to `booked`, removing it from
  every picker and from `/api/plots/list/` (the public feed), repeatable until the whole
  inventory is locked; (b) **data integrity** — bookings and pending payments are created
  against *other people's* customer records; (c) the rows look legitimate to staff, since the
  only hint is `created_by`. No existing test covers the decorator set on this view, which is
  why 1,746 green Django tests miss it.
- **Fix:** add the same gate the rest of the booking module uses — `@management_or_above` or
  the sales-inclusive tuple that `/bookings/` already applies — and give it a
  `CAPABILITY_BY_URL_NAME` entry so `core/tests_capability_parity.py` holds the line. A
  portal customer must additionally be excluded explicitly, since they have no profile and so
  no role at all.

## Priority 3 — Medium

### F9 — A well-formed but impossible date 500s every finance date filter
- **RESOLVED 2026-12-07.** finance/views.py `_safe_parse_date()` wraps `parse_date` and swallows `ValueError`; both the trial-balance helper and the ledger filters use it. Regression cover: `finance/tests_date_filter_guard.py`.
- **Status: CONFIRMED (live).**
- **Scenario:** `FIN-EC-16` (`specs/finance.md`).
- **Proof:** authenticated as `qa_management`, via browser `fetch`:

  | URL | Status |
  |---|---|
  | `/finance/trial-balance/?as_of=notadate` | **200** — handled, falls back to today |
  | `/finance/trial-balance/?as_of=2026-13-45` | **500** |
  | `/finance/trial-balance/?as_of=2026-02-30` | **500** |
  | `/finance/trial-balance/export/excel/?as_of=2026-13-45` | **500** |
  | `/finance/trial-balance/export/pdf/?as_of=2026-13-45` | **500** |
  | `/finance/ledger/?date_to=2026-13-45` | **500** |
  | `/finance/ledger/?date_from=2026-02-30` | **500** |
  | `/reports/receivables/?as_of=2026-13-45` | 200 — unaffected |

  Server traceback: `ValueError: month must be in 1..12` raised from
  `django/utils/dateparse.py:78`, via `finance/views.py:627`.
- **Root cause:** `finance/views.py:627` (`_trial_balance_from_request`) does
  `parsed = parse_date(raw_as_of)` and handles only `parsed is None`. Django's
  `parse_date` returns `None` when the string does not **match** the date regex, but
  **raises `ValueError`** when it matches the shape yet is not a real calendar date — so
  `notadate` is caught and `2026-13-45` / `2026-02-30` are not. The ledger view shares the
  same unguarded `parse_date` pattern on `date_from` / `date_to`. Both exports reach it
  through the same helper, which is why one missing `try` affects six routes.
- **Severity: Medium.** No data loss, no authorization impact, and it needs a
  finance-tier session — but it is an unhandled 500 on ordinary user input, it returns a
  full traceback while `DJANGO_DEBUG=True`, and it is reachable by typing a date by hand
  into the filter. The fix is one `try/except ValueError` around the `parse_date` call,
  folded into the existing `error` branch that already has the right message.
- **Not caught by the Django suite** (1,746 tests green): `finance/tests_trial_balance.py`
  covers the `None` path (`?as_of=notadate`) but never an impossible calendar date.

### F10 — The receivables aging report and the dashboard counter both under-report overdue installments
- **RESOLVED 2026-12-07.** `Installment.objects.overdue()` (new `InstallmentQuerySet`) derives it from `due_date < as_of` and `status != paid`; the aging report, the dashboard counter + defaulters list and the AI context builder all use it. Legacy rows carrying the status are still counted when genuinely past due. Regression cover: `bookings/tests_overdue_derivation.py`.
- **Status: CONFIRMED (live).**
- **Scenario:** `DASH-HP-07` (and corroborated by the dashboard card).
- **Proof:** on `db.manual-base.sqlite3`, **10** installments have `due_date < today` and are
  not `paid`, while **0** carry `status='overdue'`. The dashboard's **Overdue Installments**
  card reads `data-target="0"` and `/reports/receivables/` renders its
  **Overdue (30+ days)** bucket from the same empty set.
- **Root cause:** `'overdue'` is a member of `Installment.STATUS_CHOICES` but **no production
  code path ever assigns it** — it is written only by seed scripts and tests, and every
  `refresh_statuses()` / `recalculate_paid_amount()` pass rewrites a row to
  `pending`/`partial`/`paid`. The aging report, the dashboard counter, the reminder command
  and the AI context builder all key on `status='overdue'`, so all four read a set that
  nothing populates. Related dead code: `LateFeeConfiguration` has no reader,
  `total_late_fee_applied` has no writer, `last_auto_processed` has zero references — there is
  no overdue-marking or late-fee job at all.
- **Severity: Medium.** Nothing crashes and no money is wrong, but a collections team
  reading the aging report or the dashboard sees **zero** defaulters while ten installments
  are genuinely past due. The report is worse than absent because it looks authoritative.
- **Fix direction (needs a business decision first):** either derive the buckets from
  `due_date < as_of AND status != 'paid'` and drop the `overdue` status entirely, or add the
  job that sets it. The second only makes sense if late fees are actually charged — current
  business guidance in `CLAUDE.md` is that they are not.

### F13 — An approved salary slip has no edit controls but accepts item changes by direct POST
- **RESOLVED 2026-12-07.** `salary_slip_detail.html` now gates its item controls on `status != 'paid'`, matching the views. The views were left alone: their comment states an approved slip is deliberately still correctable. Regression cover: `hr/tests_slip_item_lock.py`.
- **Status: CONFIRMED (live).**
- **Scenario:** `HR-SEC-10` (`specs/hr.md`).
- **Proof:** slip pk=400, `status='approved'`. `GET /hr/slips/400/` renders **no** Add/Update
  control and **no** per-item Remove button. Yet as `qa_hr`:
  - `POST /hr/slips/400/add-item/` with a component not already on the slip → **accepted**,
    items `2 → 3`, no refusal message.
  - `POST /hr/slip-items/<pk>/remove/` on an existing item → **accepted**, row deleted.

  (A first probe looked clean only because it reused a component already present — the
  endpoint is "Add / **Update**", so the row count did not move. Using a fresh component
  exposes it.) State was restored afterwards.
- **Root cause:** the two layers disagree on the lock point.
  `templates/hr/salary_slip_detail.html:42,54` render the controls only when
  `can_manage_hr and slip.status == 'draft'`, while `hr/views.py:593` and `:618` refuse only
  when `slip.status == 'paid'`. An **approved** slip therefore falls in the gap: invisible in
  the UI, mutable by URL.
- **Severity: Medium.** An approved slip is the figure a payroll run was signed off on. Being
  able to add or remove items afterwards — with no UI trace and no refusal — means the
  approved total and the eventual `SalaryPayment` (and its ledger voucher) can diverge
  silently. It needs an HR session, so it is not externally exploitable.
- **Which side should change:** the view, not the template. `HR-SEC-09` proves the `paid`
  guard works, and approval is the point at which the numbers are agreed, so
  `hr/views.py:593,618` should refuse anything other than `draft` and the template is already
  correct.
- **Related, unresolved:** `HR-SEC-08` could not clear employee documents. An anonymous
  `GET /media/employee_documents/2026/12/<file>.pdf` returned **200**. On the dev server that
  proves nothing (it serves `MEDIA_ROOT` unconditionally), but the production Caddy config
  also serves `/media/*` from the shared volume with no auth check, so uploaded CNIC copies
  and contracts are very likely publicly readable to anyone who knows or guesses a path. Worth
  a deliberate decision before this feature is relied on.

### F14 — Six new form templates pass the wrong variable to the error-summary include, so non-field errors are invisible
- **RESOLVED 2026-12-07.** `includes/form_errors_summary.html` now has two branches: the
  original `items` markup (unchanged, wording included) and a new `form.non_field_errors`
  branch for the six templates that pass `form`. **Correction to the analysis above:** the
  include was *not* dead — `core/templatetags/form_errors.py` is an inclusion tag
  (`{% form_error_summary form %}`) that builds `items`, and `templates/expense_form.html`
  uses it. My grep for `with items=` missed it, and rewording the shared block broke
  `expenses/tests_create_form.py`. The defect was narrower than first stated: only the six
  `{% include ... with form=form %}` call sites rendered nothing.
  Regression cover: `core/tests_non_field_errors_visible.py`.
- **Status: CONFIRMED (live).** **This is a defect in the 2026-12 feature work itself**, found by
  executing `INST-EC-17`.
- **Scenario:** `INST-EC-17` (`specs/installments.md`), with knock-on effects on every
  non-field error raised by the five other pages listed below.
- **Proof:** plan pk=248 with `booking.remaining_balance == 0.00`.
  `POST /installment-plans/248/restructure/` with an otherwise valid form →
  **HTTP 200, schedule unchanged (26 rows before and after)** — the refusal works — but the
  response contains **no error text at all**: zero matches for `fully paid`,
  `nothing left to schedule`, `errorlist`, `alert-danger` or `form-error`. From the user's
  side the form simply bounces back and nothing happens, with no explanation.
- **Root cause:** `templates/includes/form_errors_summary.html` (pre-existing, committed in
  `68edf77`) renders `{% if items %}` and iterates `items`. All **six** call sites pass
  `with form=form` instead, and nothing in the codebase ever defines `items`, so the include
  evaluates to **empty on every page that uses it**:

  | Template | Status |
  |---|---|
  | `templates/installment_plan_restructure.html:79` | new this session |
  | `templates/installment_form.html` | new this session |
  | `templates/installment_plan_form.html` | new this session |
  | `templates/installment_plan_template_form.html` | new this session |
  | `templates/payment_edit.html` | new this session |
  | `templates/plot_import_upload.html` | new this session |

  Field-level errors still display, because each of those templates *also* loops
  `{% for error in field.errors %}` — which is why `INST-EC-14/15/16` showed their messages
  correctly. Only errors with **no field** (`form.add_error(None, …)`) vanish, and the
  restructure service raises exactly that kind for "fully paid", so the most important
  refusal on the page is the silent one.
- **Severity: Medium.** No data is harmed — the operation is correctly refused — but a user
  gets no feedback and will reasonably retry or assume success. It also masks any future
  service-level error on five other new pages.
- **Why only these six pages:** the older forms do not use that include for their summary at
  all. `templates/base_form.html:32-35` carries its **own inline** block that renders
  `form.non_field_errors` as a `<ul><li>`, which is why e.g. `customer_form.html` shows
  non-field errors correctly (and why the Playwright `CUS-EC-01` locator hits a *strict-mode
  violation* — the message appears both there and in a `form-error` div). All six affected
  templates `{% extends 'base.html' %}`, **not** `base_form.html`, so they inherit no summary
  and the include they call is inert. Nothing else in the app is affected.
- **Fix:** copy the `form.non_field_errors` block from `base_form.html:32-35` into the six
  templates (or have them extend `base_form.html`). Passing `items=` to the include would
  also work but leaves a second, divergent summary implementation in the codebase. The
  existing regression test
  `core/tests_form_errors.py::test_empty_post_errors_are_visible_on_every_create_form`
  iterates `form.errors.items()` from the **form object**, not the rendered HTML, which is why
  it never caught this.

### F16 — Clearing the Bounce Fee field 500s the bounced-payment edit
- **RESOLVED 2026-12-07.** `clean_bounce_fee` returns `Decimal('0')` for a cleared field instead of `None`, matching `InstallmentForm.clean_late_fee`. Regression cover: `payments/tests_bounced_edit.py (existing) + F16 case`.
- **Status: CONFIRMED (live).** Another defect in the 2026-12 feature work.
- **Scenario:** `PAY-EC-20` (`specs/payments.md`).
- **Proof:** `POST /payments/<pk>/edit/` on `PAY-00025` (bounced, never posted) with
  `bounce_fee=''` and everything else valid →
  **`django.db.utils.IntegrityError: NOT NULL constraint failed:
  payments_payment.bounce_fee`**, i.e. an unhandled **HTTP 500**, and the user's other edits
  on that submit are lost. Isolated at the form layer:

  | `bounce_fee` posted | `form.is_valid()` | `cleaned_data['bounce_fee']` |
  |---|---|---|
  | `''` (cleared) | **True** | **`None`** ← writes NULL |
  | `-100` | False | *"Bounce fee cannot be negative."* |
  | `abc` | False | *"Enter a number."* |
  | `500` | True | `Decimal('500')` |
- **Root cause:** `payments/forms.py:147` sets `self.fields['bounce_fee'].required = False`,
  so an empty value cleans to `None`; `clean_bounce_fee` (`payments/forms.py:175-179`)
  validates the negative case but **returns `fee` unchanged**, so `None` passes straight
  through. `Payment.bounce_fee` is `DecimalField(max_digits=10, decimal_places=2, default=0)`
  — the `default` applies only when the attribute is *absent*, not when it is explicitly
  `None` — and the column is `NOT NULL`.
- **Severity: Medium.** Admin-tier route only, and no data is corrupted, but clearing a
  numeric field is an entirely ordinary user action and it produces a 500 plus the loss of
  every other change in that submit.
- **Fix:** `return fee or Decimal('0')` — one word, matching the pattern already used by
  `InstallmentForm.clean_late_fee` (`bookings/forms.py:205-209`) and
  `InstallmentPlanForm.clean_down_payment_amount`, which both coerce `None` to `0`. The same
  `required = False` + pass-through-`None` shape is worth grepping for elsewhere.

### F17 — The Finance sidebar is gated on a different capability than the pages it links to
- **RESOLVED 2026-12-07.** Each finance sidebar link gates on the capability that governs its own route (`can_view_installments` / `can_view_refunds` / `can_view_ledger`), and the two section headers gate on the union of what they contain. Regression cover: `core/tests_sidebar_capability_match.py`.
- **Status: CONFIRMED (live).**
- **Scenario:** `DASH-SEC-03` and `PERM-HP-02` (both initially read as failures; the
  authorization itself is correct, the **navigation** is not).
- **Proof:** granted capabilities one at a time to `qa_target` (role `sales`) and recorded, for
  each page, whether the sidebar shows a link and what the route returns:

  | Granted | Installment Plans link | Installment Plans route |
  |---|---|---|
  | *(sales defaults)* | no link | 302 |
  | `installments.view` | **no link** | **200** ← works, but undiscoverable |
  | `payments.view` only | **link** | **302** ← advertised, then refused |
  | both | link | 200 ← correct |

- **Root cause:** the route `/installment-plans/` (and `/installment-plan-templates/`) is
  governed by **`installments.view`** in `CAPABILITY_BY_URL_NAME`, while the entire **Finance**
  sidebar section that contains those links is wrapped in
  `{% if can_view_payments %}` (`templates/includes/sidebar.html:90`), and
  `can_view_payments` is `has('payments.view')` (`core/context_processors.py:46`). Two
  different capabilities for the same screen.
- **Severity: Low-Medium.** **Not a security hole** — the route gate is authoritative and the
  stricter of the two always wins for *access*. But it undermines the point of a fine-grained
  grant system: a super-admin can grant `installments.view`, the user genuinely gains the
  page, and can never find it; or can grant `payments.view` and the user is shown links to
  pages that then bounce them to the dashboard with a permission message.
- **Fix:** gate each sidebar item on the capability its own route uses — add
  `can_view_installments: has('installments.view')` to the context processor and wrap those
  `<li>`s with it — rather than wrapping the whole section in one flag. Worth auditing the
  other sections the same way; `DASH-HP-09` passes today only because the finance roles happen
  to hold both capabilities by default.

## Priority 4 — Low

### F11 — Two stale assertions in the live Playwright dashboard suite
- **RESOLVED 2026-12-07.** `DASH-HP-01` now asserts the **Collected** card against its real source instead of a non-existent "Total Revenue" card, and `NAV_MATRIX` no longer expects a Company Settings sidebar entry. Scenario ids unchanged — they are a contract. Regression cover: `tests/browser/dashboard.browser.spec.ts`.
- **Status: CONFIRMED (live).** Test-suite defect, not an application defect.
- **Scenario:** found while executing `DASH-HP-01` and `DASH-SEC-01`.
- **Proof:**
  1. `tests/browser/dashboard.browser.spec.ts` `DASH-HP-01` locates a `.stat-card`
     containing **"Total Revenue"** and asserts it equals `Σ Booking.advance_paid`. The
     dashboard has **no such card**: it now renders **Collected** (`data-target="1140621"`),
     **Recognized Revenue** (`1500`), **Collected This Month** and **Collection Rate**, per
     the three-number revenue model. `Σ advance_paid` is `1,512,448.08` and
     `metrics.collected` is `1,140,621.12` — the two no longer agree, so the assertion is
     wrong on both the locator and the arithmetic.
  2. The same file's `NAV_MATRIX` lists **"Company Settings"** as a required-visible sidebar
     item for `admin`. It is absent from every role's sidebar (admin's `<nav>` is ~20 KB with
     no match and no `settings/company` href), although `/settings/company/` is still
     reachable (admin → 200, management → 302).
- **Severity: Low** for the product, but it matters for the safety net: a stale green/red
  test is a regression net with a hole in it. The correct expectation is the one now recorded
  in `specs/dashboard.md` — `DASH-HP-01` must assert the **Collected** card against
  `get_financial_metrics(...).collected`, and `DASH-SEC-01` must drop Company Settings from
  the admin visible-set (or the sidebar should gain the link).

### F18 — Three Playwright fixture helpers cannot create a project any more, cascading into mass failures
- **RESOLVED (substantially) 2026-12-07.** The finding was **larger than first scoped**: the
  fixture chain had **three** stale links, each masking the next, so fixing one only revealed
  the following one.

  | Link | Defect | Why it stayed hidden |
  |---|---|---|
  | `createProject` | no `status` → 400 from `properties/serializers.py:280` (a project needs a phase unless Coming Soon) | failed first and loudly, masking the rest |
  | `createPlot` | sends only the legacy `size_marla`; the serializer now requires `size_unit` + `size_value` → 400 | unreachable until projects worked |
  | `createCustomer` | returns `body.id`, but the create serializer **omits `id`** (confirmed: the 201 body carries `customer_id` and no `id`) → `undefined` | **silent** — `expect(201)` passed because the customer *is* created; it surfaced one step later as a booking 400 |

  The third is the gotcha `tests/HEALING.md:9-25` already documents, and which
  `tests/helpers/fixtures.ts` **and** `tests/browser/bookings.browser.spec.ts` both handle
  correctly — only `tests/bookings/bookings.spec.ts` still had the stale pattern.

  Fixed in `tests/helpers/fixtures.ts`, `tests/bookings/bookings.spec.ts`,
  `tests/browser/bookings.browser.spec.ts`, `tests/browser/properties.browser.spec.ts`,
  `tests/properties/properties.spec.ts`.

  **Measured effect on the bookings suite:** `0 passed / 46 failed` (every test dying in
  setup) → **22 passed / 24 failed**, with setup errors down from 70+ to **2**.

  **Not fully closed.** The 24 remaining failures are now *genuine* assertion disagreements
  between the suite and the app (11 exact-equality mismatches, a few locator/timeout issues,
  2 residual `create plot` — possibly a `plot_number` uniqueness race under parallel workers).
  Those need individual triage, which is the work the suite exists for and which was
  impossible while it died in setup. Not attempted here rather than guessed at.
- **Status: CONFIRMED (live).** Test-suite defect, **pre-existing** — not caused by the
  2026-12 work.
- **Scenario:** found while executing Phase 9 (running the suite that owns the 430
  pre-existing scenario IDs).
- **Proof:** `POST /api/projects/ {"name": "...", "location": "Karachi"}` → **HTTP 400**
  `{"phases": ["A project must have at least one phase unless its status is Coming Soon."]}`.
  `tests/bookings/bookings.spec.ts:67-72`'s `createProject()` posts exactly those two fields
  and asserts `201`, so **every** test that calls it fails at setup with `Error: create
  project`, before exercising any behaviour. The same two-field helper is in
  `tests/browser/bookings.browser.spec.ts` and `tests/helpers/fixtures.ts`.
- **Root cause:** `properties/serializers.py:280` requires at least one phase unless
  `status == 'coming_soon'`. That file is **unmodified in the working tree** and the rule
  arrived in committed `75f89f2` ("feat(properties): phase and plot hardening"), so the
  helpers have been broken since that commit. Six other suites already pass a `status` or
  phase in their own `createProject` (`properties`, `finance`, `expenses` and their browser
  counterparts) — only the bookings pair and the shared `tests/helpers/fixtures.ts` were
  never updated, which is why the breakage is concentrated there.
- **Severity: Low** for the product (no application defect) but **High for confidence**: the
  bookings suite is the reference "clean" suite per `tests/HEALING.md`, and it currently cannot
  reach a single assertion. Any booking regression would pass unnoticed.
- **Fix:** add `status: 'coming_soon'` (or a phase payload) to the three two-field
  `createProject()` helpers. `tests/helpers/fixtures.ts` is the one worth fixing first, since
  `tests/HEALING.md:25` already asks the per-file copies to be replaced by it.

### F12 — The "account deactivated" login message is unreachable dead code
- **RESOLVED 2026-12-07.** The unreachable `is_active` branch is removed from `login_view`, with a comment recording why the generic message is also the better answer. Regression cover: `core/tests_login_lockout.py`.
- **Status: CONFIRMED (live).**
- **Scenario:** `AUTH-EC-03`.
- **Proof:** `qa_tw_dead` with `is_active=False` → login refused, but the page shows the
  *generic* "Invalid username or password" message. Directly:
  `AuthenticationForm(None, data={'username':'qa_tw_dead','password':'admin123'}).is_valid()`
  → **False**, with the error on `__all__`.
- **Root cause:** `core/views.py:67` only reaches `user = form.get_user()` when the form
  validates. Django's `ModelBackend` returns `None` for an inactive user, so the form never
  validates and the `if not user.is_active:` branch at `core/views.py:69-71`
  (*"Your account has been deactivated. Contact an administrator."*) can never execute.
- **Severity: Low.** The security outcome is right, and the generic message is arguably
  *preferable* because it does not disclose that the account exists. The defect is that the
  code implies a behaviour the app does not have — a maintainer reading it will believe
  deactivated users are told why. Either delete the branch or move the check ahead of
  `form.is_valid()` using an explicit `User` lookup, and make that choice deliberately
  (telling users their account is deactivated is an enumeration trade-off).

### Operational note for future manual runs — the login lockout is DB-backed and IP-wide
Not a defect, but it bit this run and will bite the next one. `_login_locked_out`
(`api/views.py:23-37`) counts rows in `core.LoginAttempt`, **not** a cache entry, so
`cache.clear()` does not reset it. It also applies a second threshold of
`MAX_LOGIN_ATTEMPTS * 3 = 15` failures **per IP** in 15 minutes. Every scenario in a manual
run shares one source IP, so a phase that deliberately fails logins can lock out *every*
identity. Clear or backdate `LoginAttempt` rows between such scenarios:
`LoginAttempt.objects.filter(username=...).delete()`.

## Findings from the bookings Playwright triage (F20-F23)

Four pre-existing defects surfaced once the bookings suite's fixture chain was repaired and its
assertions could actually be reached. None is in the fifteen features this session built — they
live in files unmodified by this batch — and each was confirmed against live code before fixing.

### F20 - The booking transfer page renders no form fields at all
- **RESOLVED 2026-12-07.** New `bookings.forms.BookingTransferForm`; `booking_transfer_view`
  rewritten to use it. Regression cover: `bookings/tests_transfer_and_guards.py`
  (`BookingTransferFormRendersTests`, 8 tests).
- **Status: CONFIRMED (live).**
- **Scenario:** `BOOK-EC-06`, `BOOK-EC-07`, `BOOK-EC-11`.
- **Proof:** `templates/booking_transfer.html` is 92 lines and contains **zero** `<input` and
  `<select` elements. Line 64 is `{% for field in form %}`, but
  `core/views.py::booking_transfer_view` passed only `booking` and `customers`. Django resolves
  the missing `form` to `string_if_invalid` (`''`), and iterating `''` yields nothing.
- **Root cause:** the view and the template were written against different contracts. The view
  read the four values straight off `request.POST`; the template expected a Django form object
  that was never supplied. The page therefore showed the booking summary, a warning and a
  "Transfer Booking" submit button that posted an **empty** form — `to_customer=None` →
  `Customer.DoesNotExist` → "Customer not found." every time.
- **Severity: High.** The booking-transfer feature was completely unusable from the UI. Three
  further holes sat behind it, all now closed by the form:
  - `Decimal(request.POST.get('transfer_fee', '0'))` raises `InvalidOperation` on any
    non-numeric input — an unhandled **500** (`BOOK-EC-06`);
  - the current owner was excluded from the dropdown but never checked on POST, so a forged
    post could transfer a booking to its own customer and write a meaningless `from == to`
    audit row (`BOOK-EC-11`);
  - `transfer_fee` had no lower bound, so a negative fee was accepted.
  - the view also read `payment_handling` while the model field is
    `previous_payments_handling`, so the handling choice was silently always the default.

### F20b - `booking_detail.html` reads two fields that do not exist
- **RESOLVED 2026-12-07.** `completed_date` → `delivery_date`, `cancelled_date` →
  `cancelled_at`, both with a `|default:"—"`. Cover: `BookingDetailTimelineTests`.
- **Status: CONFIRMED (live).**
- **Scenario:** `BOOK-EC-08`.
- **Proof:** `Booking` has no `completed_date` and no `cancelled_date` (the real fields are
  `delivery_date` and `cancelled_at`, `bookings/models.py:117-130`).
- **Root cause:** silent attribute miss. Both timeline rows rendered an **empty** date.
- **Severity: Low** (display only), but it had been invisible precisely because Django swallows
  missing template attributes. `milestone.completed_date` on `milestone_detail.html` is a
  different, real field and was left alone.

### F21 - `InstallmentPlan.due_day` accepted out-of-range values and silently changed them
- **RESOLVED 2026-12-07.** `MinValueValidator(1)` / `MaxValueValidator(28)` on the model field
  (migration `bookings/0012`), so the form and DRF serializer both inherit it; the form's
  falsy-zero test fixed. Cover: `DueDayBoundsTests`.
- **Status: CONFIRMED (live).**
- **Scenario:** `BOOK-EC-09`.
- **Root cause:** three independent gaps. `InstallmentPlanForm.clean_due_day` guarded
  `if day and (day < 1 or day > 28)` — **zero is falsy**, and `PositiveIntegerField` permits 0,
  so `due_day=0` passed. `InstallmentPlanSerializer` had no check at all, so the API accepted
  any value. `auto_generate` then does `due.replace(day=min(self.due_day, 28))` inside a
  `try/except ValueError` that falls back to **day 28**.
- **Severity: Medium.** Not the 500 the scenario predicted — the `except` catches it — which is
  worse in one respect: an out-of-range `due_day` was accepted and then applied as a
  *different day*, so a plan's stored due day and its actual installment dates disagreed with
  no error anywhere.

### F22 - PATCH /api/bookings/{id}/ could under-sell a plot below its total cost
- **RESOLVED 2026-12-07.** `BookingSerializer.validate` now re-applies the price floor and the
  deposit floor. Cover: `BookingUpdateUnderSellTests`.
- **Status: CONFIRMED (live).**
- **Scenario:** `BOOK-SEC-07`, `BOOK-API-07`.
- **Proof:** `PATCH {"total_amount": "100000.00"}` on a booking against a plot costing
  1,000,000 returned **200** and persisted the new figure.
- **Root cause:** `BookingCreateSerializer.validate` enforces
  `total_amount >= plot.total_cost` (price + development/lease/other charges), but the ViewSet
  uses the plain `BookingSerializer` for update, and that one only checked `> 0`. The pricing
  guard added for the client-feedback round was therefore create-only.
- **Severity: High.** It is a money guard, and the bypass needs nothing but an ordinary PATCH
  on an existing booking. `advance_paid` is already `read_only` on this serializer, so the
  deposit floor is only re-checked when the booking is repointed at another plot.

### F23 - Zero installment amounts reached a DB check constraint as a 500
- **RESOLVED 2026-12-07.** `validate_installment_amount` / `validate_total_installments` /
  `validate_down_payment_amount` on `InstallmentPlanSerializer`; `recalculate()` falls back to
  paisa spreading with a one-paisa floor when the even spread would emit a non-positive row.
  Cover: `ZeroInstallmentAmountTests`, `RecalculateRoundingTests`.
- **Status: CONFIRMED (live).**
- **Scenario:** `BOOK-EC-04`, `BOOK-EC-10`.
- **Root cause:** two paths to the same `Installment` `amount__gt=0` check constraint.
  `POST /api/installment-plans/` with `installment_amount: 0` was unvalidated and reached
  `auto_generate`, which built `Installment(amount=0)`. Separately
  `recalculate()` computes `base = (target_total / n).quantize('0.01')` and gives the last row
  the remainder: a 0.10 balance over 30 rows quantizes `base` to **0.00**, and a 0.29 balance
  over 30 rows rounds `base` *up* so the last row lands on **0.00**. Either way `inst.save()`
  raised `IntegrityError`.
- **Severity: Medium (API) / Medium-High (recalculate).** The serializer gap is only a 500
  where a 400 belongs. The `recalculate()` path is worse: it is called on the **payment** save
  path, so a customer settling a plan down to a few paisa could make subsequent payments throw.
  The fix is deliberately surgical — the existing quantize spread is kept verbatim and the
  paisa fallback fires only when it would produce a non-positive amount, so no existing
  installment schedule changes.

### F24 - `payment_summary` returned money as floats, not Decimal strings
- **RESOLVED 2026-12-07.** All 15 money fields in the action now go through a `_money()`
  helper returning the quantized Decimal string. Verified live: `property_price` is
  `'15000000.00'`, not `15000000`.
- **Status: CONFIRMED (live).**
- **Scenario:** `BOOK-API-08`.
- **Root cause:** `BookingViewSet.payment_summary` is hand-built rather than serializer-driven
  and wrapped every money value in `float()`. Every other endpoint returns DRF
  `DecimalField` output, i.e. a string like `"108000.00"`.
- **Severity: Medium.** Two problems, not one. The *type* is inconsistent with the rest of the
  API, so a client that formats `"108000.00"` elsewhere gets a bare `108000` here. And binary
  floats cannot represent most two-decimal values exactly, so the figures are lossy — the wrong
  property for money in a summary a customer may be shown.

### Test-harness findings from the same triage (no application defect)
These cost more time than any of the application bugs, and all three are in committed test
infrastructure. Recording them so the next run does not re-derive them.

1. **A `page` and the `request` fixture share one server-side session.**
   `test.use({ storageState })` gives each a *copy* of the same `sessionid`, but there is only
   one session row. Anything either side does to it is visible to the other, and the symptoms
   are indistinguishable from application defects: a `page.goto()` that lands on
   `/login/?next=...` (so a form control "does not exist"), or a later `request.get()` that
   returns 403 "Authentication credentials were not provided" (so a payment "is not verified").
   Nine of the suite's eleven UI scenarios failed this way. Fixed by giving the page its own
   login (`syncSession` in `tests/helpers/auth.ts` clears the inherited cookies and logs in
   through the form) and by making the data-plane readers re-login once on a 403 (`authedGet`).
   Worth knowing: a *second* login in a separate context does **not** invalidate the first —
   that was measured directly and is not the mechanism.
2. **`holdingDeposit: '0'` is refused, by design.** Five `createPlot` fixture calls passed a
   zero holding deposit. Both `properties/forms.py:330-334` and
   `properties/serializers.py:122-128` require `0 < deposit <= price`; the model's `default=0`
   is only a column default for legacy rows. The fixtures predate that rule. The app is right.
3. **Assertion messages must carry the response body.** `expect(res.status(), 'create plot')
   .toBe(201)` reported only "Expected 201, Received 400" and cost two debugging rounds; with
   the body interpolated, the same failure read
   `{"holding_deposit":["Holding deposit must be greater than 0."]}` and was understood
   immediately. The fixture helpers now include it.

### Spec contradiction resolved - `BOOK-HP-10` vs `BOOK-EC-09`
The two scenarios specified **opposite** outcomes for the same request
(`POST /api/installment-plans/` with `due_day=31`): `HP-10` expected 201 and a silent clamp to
the 28th, `EC-09` expected 400 and called the clamp an "inconsistent validation surface".
`EC-09` wins — it is the deliberate ruling, and accepting a value that is then applied as a
*different* day leaves the stored `due_day` disagreeing with the generated dates with no error
anywhere (F21). `specs/bookings.md` §BOOK-HP-10 and its Playwright test now assert rejection,
plus that `due_day=28` is accepted and does produce day-28 dates. The `try/except ValueError`
clamp inside `auto_generate` is retained as the fallback for rows written outside the
validated surfaces.

### F25 - `amount_paid` ignored refunds, so a refunded booking could be delivered unconfirmed
- **RESOLVED 2026-12-08.** `Booking.amount_paid` now subtracts approved/processed refunds,
  matching `recalculate_advance_paid`. Cover: `bookings/tests_id_sequence_and_amount_paid.py`
  (`AmountPaidNetsRefundsTests`, `DeliveryGateUsesNetPaidTests`) and the rewritten
  `BOOK-EC-13`.
- **Status: CONFIRMED (live).**
- **Scenario:** `BOOK-EC-13` — though the spec had the **direction wrong**. It predicted
  `amount_paid` *understates*; in fact it **overstates**, and that is the dangerous direction.
- **Root cause:** `amount_paid` summed `Payment` rows with `status='verified'` and stopped
  there. `recalculate_advance_paid` has always computed
  `max(verified - refunds[approved|processed], 0)`. Two properties both claiming "money
  collected", disagreeing by exactly the refunded amount.
- **Why it matters:** `amount_paid` has exactly two readers, and both are **delivery** gates —
  `core/views.py::booking_deliver_view` and `BookingViewSet.deliver`. Each computes
  `unpaid = total_amount - amount_paid` and requires an explicit `confirm_unpaid` when that is
  positive. Overstating collections understates the debt, so a booking whose payments had been
  refunded could be handed over with **no confirmation at all**: collect 100,000 of 100,000,
  refund 60,000, and the gate still read `unpaid = 0`.
- **Severity: High.** It is the last check before a property is delivered, and it silently
  passed.
- **Note:** the `advance_paid` fallback is kept for rows that carry an advance with no Payment
  rows (legacy/imported data), so those keep reporting rather than reading zero.

### F26 - Every prefixed identifier was reused after deleting the highest row
- **RESOLVED 2026-12-08.** New `core.models.IdSequence` — a per-prefix high-water mark —
  replaces the five hand-rolled generators (migration `core/0013`). Cover:
  `IdSequenceTests`, `IdSequenceConcurrencyTests`, and `BOOK-EC-12`.
- **Status: CONFIRMED (live).** Proven against the running app: created `CUS-00314`, deleted
  it, and the next customer took `CUS-00315` rather than reusing it.
- **Scenario:** `BOOK-EC-12`.
- **Root cause:** `Customer`, `Booking`, `BookingGroup`, `Payment` and `Receipt` each built
  their id in `save()` by taking `objects.order_by('-id').first()`, parsing the numeric suffix
  and adding one. Delete the highest row and the next insert reuses its identifier. The same
  code also read the *last* row rather than the *highest suffix*, so a row inserted out of id
  order could hand out a duplicate with no deletion involved.
- **Severity: Medium-High**, and worse than a cosmetic clash:
  - `AuditLog.object_id` stores these strings, so a reused id **merges two different objects'
    histories** and there is no way to tell them apart afterwards;
  - `Receipt` is a **fiscal document sequence** — reissuing a number is exactly what such a
    sequence must never do, and the codebase already knew this (`supersede_receipt` is careful
    to retire a number rather than reuse it);
  - the `unique=True` constraint turns the collision into a hard `IntegrityError` only when the
    original row still exists, which is precisely the case deletion removes.
- **Design:** the counter is seeded from the highest existing suffix on first use, so live data
  is honoured and **no data migration is needed**. Parsing is done in Python, not a SQL
  `CAST`, because one legacy or hand-edited value that is not `<prefix>-<digits>` makes the
  cast fail outright on PostgreSQL — and the scan runs once per prefix, not per insert.
  `allocate` additionally skips any candidate that already exists, so a restored backup or a
  direct SQL insert cannot make it collide. The row lock (`select_for_update`) is what
  serialises concurrent inserts.

### Two more test-harness lessons from this pass
Both were mine, both cost a full-suite run, and both are the kind of thing that fails
*intermittently* and so gets blamed on the app.

1. **A `TransactionTestCase` truncates every table when it finishes**, and does not restore
   migration-seeded data unless `serialized_rollback = True`. A new one added for the
   `IdSequence` work wiped the `AccountHead` rows that `finance/tests_ui.py` looks up in
   `setUp`, so a finance suite a thousand tests later failed with
   `AccountHead.DoesNotExist` — nowhere near the actual cause. It did not need to be a
   `TransactionTestCase` at all: `select_for_update` is satisfied by the transaction
   `TestCase` already wraps each test in. **Prefer `TestCase` unless real concurrent
   transactions are genuinely required**, and when they are, set `serialized_rollback`.
2. **Comparing a naive `strftime` against a template-rendered datetime is a time bomb.**
   `cancelled_at` is stored in UTC and the template renders it in the project's local zone, so
   `self.booking.cancelled_at.strftime('%d %b %Y')` matched the page for most of the day and
   stopped matching during the hours when the two dates differ — which is exactly when the
   suite happened to run. Localise with `timezone.localtime()` before formatting.

### Resolved - the two scenarios that could not establish their own preconditions
`BOOK-EC-03` and `BOOK-EC-13` both built their setup with
`PATCH /api/bookings/{id}/ {"advance_paid": ...}`, which is a no-op: `advance_paid` is in
`BookingSerializer.Meta.read_only_fields`. Both have been **rewritten** (2026-12-08) and now
pass:

- **`BOOK-EC-03`'s premise was unreachable, and that is the point worth testing.**
  `advance_paid > 0` with no verified payment cannot occur: the field is derived by
  `recalculate_advance_paid()` (verified payments less approved/processed refunds), and
  `Payment.save()` calls it on every verified⇄reversed transition — so reversing the advance
  takes `advance_paid` down with it. The scenario now asserts that invariant directly, that
  the forcing route (the PATCH) is closed, and that cancelling a booking whose money has
  genuinely been returned correctly releases the plot. The app was right; the test was
  measuring nothing.
- **`BOOK-EC-13` now goes through the delivery gate**, which is where `amount_paid` has
  consequences and where the figure is observable (`deliver` reports `unpaid` in its 400 body).
  It collects 10,000, refunds 6,000, and asserts delivery is refused with a non-zero `unpaid`.
  That is finding F25 above, end to end.

## Findings from the Phase 9 sweep of the remaining modules

### F27 - Three API surfaces admitted a role their web equivalent refuses
- **RESOLVED 2026-12-17.** `BookingViewSet.confirm` and `.cancel` now check the same
  `bookings.manage` capability the web views use; `RefundViewSet` declares its own
  `create_roles` matching `@finance_or_above`. Cover:
  `api/tests_api_web_gate_parity.py` (13 tests, each asserting the API and the web route agree
  for the *same* role).
- **Status: CONFIRMED (live).**
- **Scenarios:** `API-SEC-14`, `API-API-06` (and `API-API-04`, which turned out to be correct —
  see below).
- **Root causes — three instances of one shape, a viewset permission falling through to a
  broader default:**
  1. `POST /api/bookings/<pk>/confirm/` and `.../cancel/` had **no action-level gate**, so they
     fell through to `IsStaffOrAbove`, whose write tuple includes **sales**. The web
     `booking_confirm_view` / `booking_cancel_view` are `management_or_above`. The `deliver`
     action on the same viewset already checked `has_capability(request, 'bookings.manage')` —
     these two had simply never been given it.
  2. `POST /api/refunds/` allowed **sales**. `IsStaffReadAdminWrite` is shared by
     `PaymentViewSet`, `ReceiptViewSet`, `RefundViewSet` and `PaymentAllocationViewSet`, and
     its create allowance exists because sales may record an incoming payment
     (`PAYMENT_CREATE_ROLES`). That allowance leaked into refunds, which the web gates to
     `@finance_or_above`. The allowance is now per-viewset (`create_roles`), defaulting to the
     payment set so nothing else changes.
- **Severity: Medium.** No money moves directly — a refund lands `pending` and still needs
  approve (`admin_or_above`) then process (`management_or_above`). But it let the **sales** role
  be the *maker* on an outbound-money workflow it is deliberately excluded from, and it let a
  role that cannot confirm or cancel a booking in the UI do both through the API. The UI was
  not hiding a capability the user had; the API was granting one they did not.
- **The symptom hid the cause.** `API-API-06` failed as `expected 403, received 400`, which
  reads like a refusal — it was validation failing on the test's deliberately empty body
  *after* the permission check had already passed. The regression test posts a **valid**
  refund body so it proves the gate, not the serializer.
- **Not a defect: `API-API-04`.** Same 400-not-403 shape for `POST /api/payments/` as sales, but
  there the permission is **correct** — `core.permissions.PAYMENT_CREATE_ROLES` includes sales
  by design, and the web `payment_create_access` agrees. The scenario's expectation is wrong,
  not the app.
- **Left open, deliberately: `PaymentAllocationViewSet`.** It shares the same permission class
  and so also admits sales on create, but it has **no web counterpart** to compare against, so
  there is no documented intent to align to. Flagged rather than guessed at.

### F27b - `POST /api/users/` did not say which user it created
- **RESOLVED 2026-12-17.** `UserCreateSerializer` gained a read-only `id`. Cover:
  `UserCreateResponseTests`.
- **Status: CONFIRMED (live).**
- **Scenario:** `API-SEC-10` (as its setup step).
- **Root cause:** `UserCreateSerializer` is a plain `serializers.Serializer`, so only declared
  fields render — and `id` was not declared. The 201 therefore identified the new user by
  nothing at all.
- **Why it is worth fixing rather than working around:** the symptom points at the wrong place.
  The test read `(await create.json()).id`, got `undefined`, and requested
  `/api/users/undefined/toggle_active/` — which returns **404**, reading as "that action does
  not exist". `toggle_active` existed and was correctly registered the whole time. Same shape as
  the customer create serializer in F18.
- **Severity: Low** for security, **Medium** for the API contract: any client that creates a
  user and then acts on it has to re-look it up by username.

### Fixture rot - `holding_deposit = 0` is no longer creatable
Three suites build or select plots with a zero holding deposit, which
`properties/serializers.py` and `properties/forms.py` both now forbid (`0 < deposit <= price`):
`tests/browser/bookings.browser.spec.ts:497` creates one to allow a zero-advance booking, and
`tests/browser/customers.browser.spec.ts:153` / `tests/customers/customers.spec.ts:133` *search*
for one and fail with "No available plot could be booked" when none exists. Same shape as F18:
fixtures written before a validation rule shipped. The app is right.

### F28 - The plot form's labels are not associated with their inputs
- **RESOLVED 2026-12-17.** `templates/plot_form.html` now renders
  `for="{{ form.<field>.id_for_label }}"` on all 14 hand-written labels, matching what
  `base_form.html` already did. Verified live: 17 of 19 labels associated (the two without are
  the derived read-only Size displays).
- **Status: CONFIRMED (live).**
- **Scenarios:** surfaced by `PROP-HP-02` and a dozen others; belongs with the `FE-A11Y-*`
  family.
- **Proof:** on `/properties/plot/create/` only **3 of 19** `<label>` elements carried a `for`
  attribute; `plot_number`, `price`, `holding_deposit` and `size_value` had none. The project
  form on the same site had all of its associated.
- **Root cause:** `plot_form.html` hand-writes `<label>Plot Number *</label>` instead of using
  the `base_form.html` pattern. Not a deliberate choice — the codebase's own shared template
  shows the correct one.
- **Severity: Medium (accessibility).** A label with no `for` and no wrapping is announced by a
  screen reader as unlabelled: someone using one cannot tell which box is the price and which
  is the deposit on the form that creates sellable inventory. It also broke every
  `getByLabel()` in the properties suites, and the failure mode was pathological — the locator
  simply waits, so the test burns its whole 30s timeout and the reported error is whatever the
  `finally` cleanup throws, pointing at an unrelated line.

### Test-harness findings from the Phase 9 sweep
The baseline was 264 failed / 236 passed across 545 scenarios. The great majority were not
defects — they were fixtures written before validation rules shipped, which is the same
F18 shape, at scale. Recorded so the next sweep does not re-derive them.

1. **A `finally` block that does network I/O destroys every timeout diagnosis in its file.**
   When a test times out, the cleanup's own "Target page, context or browser has been closed"
   error *replaces* the real one, so ten distinct hangs in `properties.spec.ts` were all
   reported on the same `request.delete` line. Cleanup helpers must swallow their own errors.
   This single change is what made the rest of the properties triage possible.
2. **A project needs at least one phase unless it is `coming_soon`**, and a plot must then
   name that phase ("Select a phase: this project has phases defined"). Eight fixture helpers
   across properties / finance / expenses / payments created phase-less `booking_open`
   projects and so got a 400 on every project, which cascaded into every plot, expense and
   booking built on one. A phase also needs a positive `price_per_marla`, and its
   `total_plots` caps how many plots the project can hold.
3. **`ExpenseForm` requires `expense_account`, `paid_from` and `payment_method`**; the expense
   fixtures set none of them. The rejection is a *non-field* error, so the only symptom was a
   200 where a 302 was expected.
4. **`size_marla` is now a hidden, derived input** on the plot form — the visible pair is
   `size_unit` + `size_value` — so `getByLabel('Size Marla')` matched nothing.
5. **Submit-button wording differs per form**: the project form's reads exactly "Create", the
   plot form's reads "Create Plot", so `{ name: 'Create', exact: true }` never matched the
   latter.
6. **`selectOption({ label: /regex/ })` is invalid** — `label` must be a string
   ("expected string, got object"). Resolve the option by value instead.

Throughout, the fix that paid for itself repeatedly was putting the **response body or the
form's own error text into the assertion message**. "Expected 201, received 400" cost multiple
debugging rounds each time; `{"phase":["Select a phase: this project has phases defined."]}`
and `form errors: Price per marla must be greater than 0` were each diagnosed on sight.

### F29 - A development server could send to real customers
- **RESOLVED 2026-12-17.** `settings._provider_enabled` now refuses when `DEBUG` is on unless
  `ALLOW_OUTBOUND_IN_DEBUG` is set explicitly. One change covers all four providers, since
  email, SMS, WhatsApp and AI all route through that helper. Cover:
  `notifications/tests_debug_send_guard.py` (6 tests).
- **Status: CONFIRMED — and it fired. This is a record of real sends, not a hypothetical.**
- **What happened:** running the Playwright suites against a dev server whose `.env` carries
  production credentials put **278 WhatsApp messages** through the Graph API in one afternoon,
  each returning a real `wamid` — 169 booking notifications, 108 receipt notifications, 3
  booking approvals — across **138 distinct numbers, 37 of which belong to actual `Customer`
  rows**. SendPK attempted **351** and was saved only by luck: every one came back
  *"API Disabled! Please Whitelist Your IP"* (268) or *"API key has expired"* (86), so none was
  billed. The email relay accepted **566**.
- **Root cause:** the existing guard was
  `TESTING = sys.argv[1:2] == ['test']`, which makes a key-carrying `.env` safe for
  `manage.py test` — and says nothing whatsoever about `runserver`. Every browser-driven suite
  in `tests/` drives a real dev server, so the guard never applied to the way most of this
  repo's end-to-end testing actually runs.
- **Severity: High**, and worth being precise about why: **no application code was wrong.**
  Sending a booking notification when a booking is created is exactly what that code is for,
  and it worked. The defect was that a development box was *able* to do it. A bug that only
  manifests as correct behaviour aimed at the wrong audience will not be caught by any test of
  the behaviour itself — only by a guard on the environment.
- **Design:** the guard only ever *subtracts* permission, never grants it, so a disabled `.env`
  flag still wins. Production is untouched because production runs `DEBUG=False`. The escape
  hatch is deliberately a separate, explicitly-named variable rather than a per-provider flag,
  so turning real sending on locally is one visible act rather than four quiet ones.
- **Still open, for the owner to decide:** whether the dev `.env` should hold live
  WhatsApp/SendPK/SMTP credentials at all. The guard makes an accident much harder; removing
  the keys from the dev environment would make it impossible.

### Operational note - the AI Playwright suite bills real money as currently configured
Not a defect, but it stops a full-suite run dead and should be read before the next one.

`tests/ai/ai.spec.ts` states in its own header that `AI_ENABLED` and `OPENROUTER_API_KEY` are
**off** locally, and 61 of its assertions expect the graceful disabled contract
(`503 {"ok": false, "error": "AI is not configured..."}`). The local `.env` now has
`AI_ENABLED=True` with a live `sk-or-...` key. Two consequences:

1. **Every LLM-backed scenario makes a real, billed OpenRouter call.** A full-suite run was
   stopped after 17 tests (about ten live calls) once this was spotted — it was also by far the
   slowest part of the run.
2. **Those 61 assertions are invalid while AI is on**, so the suite would report a wall of red
   that says nothing about the application.

Run it the way its header specifies — with the provider off — which is free and makes the
assertions mean something:

```powershell
$env:AI_ENABLED='False'; python manage.py runserver 127.0.0.1:8000 --noreload
npx playwright test tests/ai --workers=1
```

Note `specs/ai.md` §AI-HP-01 assumes a **mocked `_llm`**, which a browser test cannot arrange;
that coverage belongs in the Django suite. If the AI happy paths are ever to be exercised
end to end, the suite needs a route interception or a server-side stub rather than a live key.

## RBAC remediation (2026-12-19)

### F30 - Eleven `.view` capabilities were gating writes, including approval of spending
- **RESOLVED 2026-12-19.** Thirteen write capabilities added and 36 URL names remapped;
  `expenses.approve` renamed to `office_expenses.approve` to match what it actually guards.
  Cover: `core/tests_rbac_write_split.py` (21 tests) plus the existing parity suite.
- **Status: CONFIRMED (live).**
- **Proof:** `CAPABILITY_BY_URL_NAME` mapped `expense_approve`, `expense_reject` and
  `expense_mark_paid` to **`expenses.view`**. Granting a user "view expenses" therefore granted
  them **authorisation of company spending**. Ten other capabilities had the same shape:
  `installments.view` carried 6 write routes, `leads.view` 5, `expense_categories.view` 3, and
  `account_heads.view` / `offices.view` / `office_expenses.view` / `project_costs.view` /
  `vouchers.view` / `refunds.view` / `customers.view` two or one each. `hr.view` carried
  `hr_payroll_run_pay` — paying a payroll run.
- **Severity: High.** Not a privilege *escalation* (role defaults were unchanged), but the
  permission system could not express the restriction it appeared to offer: a super-admin
  wanting to give somebody read access to expenses had no way to withhold approval.
- **Why the fix is a split and not a five-level grid.** The client asked for Add / Modify /
  Delete / Report / Read-Only per module. Measured against the URLconf, that grid would be
  **54% empty — 84 of 155 cells have no route behind them**: 23 of 31 modules have no delete
  route, 27 have no report, and `reports.view` is the only report capability in the registry.
  A checkbox that gates nothing is worse than no checkbox, because it tells an administrator
  they have restricted something they have not. The codebase already used
  `.view` / `.manage` / `.approve` / `.create` / `.delete` — this finishes that taxonomy
  instead of inventing a parallel one.
- **The safety property:** each new capability declares the role tuple its views **already
  carried**, so `ROLE_DEFAULTS` is unchanged and no user's access moved. What changed is that
  the write half can now be revoked independently of the read half.
  `DefaultsAreUnchangedTests` pins this directly.
- **"Read-only" is derived, never granted.** It is the *absence* of the write levels. Offering
  it as a grantable checkbox alongside "Create / edit" would let an administrator tick a
  contradiction, and whichever way the code resolved it one of the two boxes would misreport
  what it did. The permissions screen computes and displays it as a badge.

### F31 - `customer_create_view` was `@login_required` only
- **RESOLVED 2026-12-19.** Gated `@management_or_above`, matching `customers_view`, and mapped
  to `customers.manage`. Cover: `CustomerCreateGateTests`.
- **Status: CONFIRMED (live).**
- **Proof:** `core/views.py::customer_create_view` carried `@login_required @transaction.atomic`
  and no role gate, while the customer **list** two functions above is `@management_or_above`.
  Create was therefore *wider* than read: any authenticated user — including a **portal
  customer**, who has no `UserProfile` at all — could create customer records.
- **Root cause:** exactly the F15 shape (`booking_create_view`, same omission). Found by
  walking the URLconf for routes carrying no `_erp_roles`, which is also how it was confirmed
  that the other 39 apparently-ungated mutation routes are DRF endpoints gated by permission
  *classes* rather than by `_web_gate` — a different mechanism, not a hole.
- **Severity: High.** Customer records carry CNIC and phone numbers.
- **Note:** sales is not locked out of customer creation — `lead_convert` remains open to
  `LEAD_VIEW_ROLES` and is the intended funnel for them.

### Inconsistency surfaced, not created: two expense-approval surfaces differ
Approving a **company/office** expense is management-tier; approving a **project** expense is
open to `accounts` as well. The two decorators have always differed — splitting the
capabilities merely gave the two surfaces separate names so the difference can be stated.
Pinned by `test_the_two_expense_approval_surfaces_differ_by_design_of_the_code` rather than
normalised, because which one is right is a product decision and not one to make silently
inside a refactor.

## Evidence artifacts
- `tests/repro/evidence-R1-privesc-sales-to-superadmin.png` — screenshot (R1 dashboard context).
- `tests/repro/reproduce_findings.py` — standalone repro script (R6 CSRF-via-GET).
- Browser `fetch` transcripts captured in the session for R1/R2/R3.
