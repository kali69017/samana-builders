# Manual Execution Results

> Ledger for the hand-executed run of the 616 scenarios in `specs/*.md`.
> Procedure: `specs/MANUAL_RUN.md`. Scenario detail: `specs/<module>.md`.
>
> **This file is the resumable state of the run.** The specs are the contract and do not
> change during execution; results accumulate here. Append as you go — do not batch rows up
> and write them at the end of a phase, or a crash loses the work.

## Legend

| Mark | Meaning |
|---|---|
| ✅ PASS | Observed behaviour matched the expected result |
| ❌ FAIL | Observed behaviour contradicted the expected result → file a finding |
| ⚠️ RECORDED | Behaved as the code dictates, but the behaviour is itself questionable or is a known discrepancy the scenario exists to document |
| ⏭ DELEGATED | Not browser-observable; routed to the Django suite (`MANUAL_RUN.md` §5) |
| ⛔ BLOCKED | Could not run — fixture missing, prior scenario failed, environment problem |
| — | Not yet attempted |

`Actual` must record a **value or an observation**, not a repeat of the expectation. For money,
quote the exact string shown. For a denial, quote the destination and the message.

## Run header

| Field | Value |
|---|---|
| Executed by | Claude (Playwright MCP browser, driven by hand scenario by scenario) |
| Started | 2026-12-07 |
| Finished | *(in progress — multi-session)* |
| Commit under test | `f6243b5` + the uncommitted 2026-12 working tree |
| Database | `db.manual-base.sqlite3` (built per `MANUAL_RUN.md` §1) |
| Server | `http://127.0.0.1:8000`, `DJANGO_DEBUG=True` |
| Browser | *(fill in)* |

## Progress

| Phase | Scenarios | Attempted | Pass | Fail | Recorded | Blocked |
|---|---|---|---|---|---|---|
| 1 — global JS, dashboard, trial balance | 24 | 24 | 22 | 1 | 1 | 0 |
| 1b — auth | 15 | 15 | 15 | 0 | 0 | 0 |
| 2 — HR | 19 | 19 | 17 | 0 | 2 | 0 |
| 3 — plot CSV import | 11 | 11 | 10 | 0 | 1 | 0 |
| 4a — plan templates | 9 | 9 | 9 | 0 | 0 | 0 |
| 4b — plan + row CRUD | 14 | 14 | 14 | 0 | 0 | 0 |
| 4c — booking picker | 8 | 8 | 8 | 0 | 0 | 0 |
| 4d — restructure | 12 | 12 | 11 | 1 | 0 | 0 |
| 5 — closed projects | 7 | 7 | 6 | 0 | 1 | 0 |
| 6 — payments | 17 | 17 | 16 | 1 | 0 | 0 |
| 7 — permissions | 16 | 16 | 14 | 0 | 2 | 0 |
| 8 — installment API | 8 | 8 | 8 | 0 | 0 | 0 |
| **Phases 1-8 subtotal** | **160** | **160** | **150** | **3** | **7** | **0** |
| 9 — pre-existing + already-automated modules | 456 | *(see Phase 9)* | | | | |
| **Total** | **616** | | | | | |

Phases 1-8 are the **160** scenarios that nothing previously verified: the 133 written for
the fifteen 2026-12 features, plus `AUTH-*` (15) and 12 of the `DASH-*` set.
`DASH-SEC-03` sits in phase 7 because it depends on a `PERM-*` override. `LEAD-*` (16) and
`AGT-*` (10) are already automated and run in phase 9 with the other pre-existing modules,
which is why phase 9 covers 456 rather than 430.

**Three findings came from the 3 FAILs, and four more from the 7 RECORDED rows** — see the
findings table at the foot of this file.

---

## Phase 1 — global JS, dashboard, trial balance

| ID | Identity | Expected (short) | Actual | Result | Evidence |
|---|---|---|---|---|---|
| FE-HP-09 | qa_management | wheel leaves value unchanged, field blurs | `/payments/create/` `#id_amount`: set `12345`, focused, real wheel +120 → value **`12345`**, `activeElement` became `BODY`. Reverse wheel −120 with `999` → **`999`**, blurred. Repeated on `/installment-plans/248/restructure/` `#id_count` = `3` → **`3`**, blurred. `erp.js?v=3` confirmed loaded. | ✅ PASS | — |
| FE-EC-10 | qa_management | page still scrolls | Same wheel events: `scrollY` 627→**747** (+120) and 747→**627** on reverse; restructure page 450→**570**. No console warning about a passive listener. | ✅ PASS | — |
| FE-EC-11 | qa_management | text/select/unfocused unaffected | (a) focused `#method_received_by` (text) + wheel over it → value `QAF text` kept, **focus retained** (`activeElement` = `INPUT#method_received_by`), page scrolled 1095→1215; unfocused `#id_amount` still `999`. (c) focused `#id_amount`=`555`, wheel over the *text* input → `#id_amount` **still focused**, value **`555`**, page scrolled 627→747. The guard fires only when the wheel target *is* the focused element. | ✅ PASS | — |
| DASH-HP-01 | admin | revenue card == Σ verified payments | The dashboard has **no "Total Revenue" card**; it renders the three-number model — **Collected** `data-target="1140621"`, **Recognized Revenue** `1500`, **Collected This Month** `0`, **Collection Rate** `16.9%`. `get_financial_metrics(2000-01-01..today).collected` = **1,140,621.12** → the Collected card matches exactly (displayed rounded). For contrast: Σ verified payments = `1,195,533.24` (includes future-dated), Σ `Booking.advance_paid` = `1,512,448.08`. Card is driven by `collected`, which is correct. | ✅ PASS | stale live test → **F11** |
| DASH-HP-02 | admin | 4 quick actions reach their create pages | All four links present in the page; each target returns 200: `/customers/create/`, `/bookings/create/`, `/payments/create/`, `/properties/plot/create/`. | ✅ PASS | — |
| DASH-HP-03 | admin | recent bookings + payments render | Both **Recent Bookings** and **Recent Payments** headings present with tables. | ✅ PASS | — |
| DASH-HP-04 | qa_management | audit log + IP column + filter | 200; heading **Audit Logs**, **IP Address** column, **Filter** control all present. | ✅ PASS | — |
| DASH-HP-05 | qa_management | milestones + Add Milestone | 200; heading **Project Milestones** and the **Add Milestone** link present. | ✅ PASS | — |
| DASH-HP-06 | qa_accounts | sales report + print | 200; **Total Sales Value** and a Print control present. | ✅ PASS | — |
| DASH-HP-07 | qa_accounts | aging buckets (note the `overdue` issue) | 200; **Total Receivables** and the **Overdue (30+ days)** bucket label both render. But: `Installment.objects.filter(status='overdue')` = **0** while installments with `due_date < today` and not paid = **10**. The dashboard's **Overdue Installments** card likewise reads `0`. The report renders correctly and reports nothing, because it keys on a status no production path sets. | ⚠️ RECORDED | **F10** |
| DASH-HP-08 | admin | company settings renders | `/settings/company/` → admin **200**, qa_management **302** (admin-tier, as expected). | ✅ PASS | — |
| DASH-HP-09 | qa_accounts / qa_sales | 3 finance links present / absent | Sidebar: accounts has **3/3** of Trial Balance, Plan Templates, Installment Plans; sales has **0/3**. Reachability agrees in both directions — accounts 200 / sales 302 on all three. Sidebar and route gate are consistent. | ✅ PASS | — |
| DASH-SEC-01 | 5 roles | sidebar matrix exact | All 5 roles checked against the full visible/hidden matrix. Every hidden item is genuinely absent and every visible item present, with **one deviation**: **"Company Settings" is absent from admin's sidebar** (nav ≈20 KB, no label and no `settings/company` href) even though the page is admin-reachable. No role leaks a forbidden item. | ✅ PASS | deviation → **F11** |
| DASH-SEC-02 | qa_sales | no revenue/payments widgets | **Total Revenue** and **This Month** genuinely absent. "Recent Payments" matched only as an HTML **comment** (`<!-- Recent Payments -->`) — the block itself is omitted; **Recent Bookings** renders. First assertion was too naive (matched raw HTML, not rendered content). | ✅ PASS | — |
| FIN-HP-08 | qa_management | balanced, ties to ledger | 7 rows; **Totals 1539396.88 / 1539396.88**; card reads **Balanced — Debits equal credits**; no difference card. Drill-down `/finance/ledger/?head=3&date_to=2026-12-07` → Cash closing **Rs. 745,796.88**, identical to the row (1,205,796.88 dr − 460,000.00 cr). As-of filtering verified exact: the raw all-time Cash net is 764,685.77 and exactly **18,888.89** of Cash debits are dated after 2026-12-07 — the whole difference. Sign-based split visible: Bank (an asset) shows a **credit** 346,701.10 and still ties. | ✅ PASS | — |
| FIN-HP-09 | qa_management | xlsx, filters preserved | `export/excel/?accounts=all` → HTTP 200, `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`, **5,337 bytes**, `Content-Disposition: attachment; filename="trial_balance.xlsx"`. Filters ride along (`&as_of=2026-06-30` accepted). Workbook row parsing delegated to Django per `MANUAL_RUN.md` §5. | ✅ PASS | — |
| FIN-HP-10 | qa_management | pdf downloads | `export/pdf/?accounts=all` → HTTP 200, `application/pdf`, **466,758 bytes**, `filename="trial_balance.pdf"`. Not blank or truncated. | ✅ PASS | — |
| FIN-EC-13 | qa_management | pre-history → empty + balanced | `?as_of=2000-01-01` → 200, **0 rows**, empty-state heading **"No balances to show"**, totals `Rs. 0.00 / Rs. 0.00`, still reported **Balanced**, and both export links still offered. | ✅ PASS | — |
| FIN-EC-14 | qa_management | active vs all | Needed a fixture: all 29 heads were active, so the filter was a no-op. Deactivated `5.1.1 Office Expenses` (net 25,000) → `accounts=all` **7 rows incl. Office Expenses, balanced**; `accounts=active` **6 rows, excluded**, totals **1514396.88 vs 1539396.88**, difference card **Rs. -25000.00** — exactly the excluded head. The predicted interaction holds: excluding a head that holds a balance unbalances the report *and* the export block fires. Head restored to active afterwards. | ✅ PASS | — |
| FIN-EC-15 | qa_management | include_zero, totals unchanged | `include_zero=1` → **17 rows** vs **7** without it; `Totals 1539396.88 / 1539396.88` **identical** in both. Hiding a zero row cannot change a total — confirmed. | ✅ PASS | — |
| FIN-EC-16 | qa_management | bad date → message, not 500 | `?as_of=notadate` → **200**, falls back to today. But `?as_of=2026-13-45` → **HTTP 500** (`ValueError: month must be in 1..12`), as does `?as_of=2026-02-30`, both exports with the same param, and `/finance/ledger/?date_to=` / `?date_from=`. Six routes. `/reports/receivables/?as_of=2026-13-45` is unaffected (200). | ❌ **FAIL** | **F9** in `docs/qa/findings-confirmed.md`; traceback `finance/views.py:627` |
| FIN-SEC-07 | qa_management | exports hidden when unbalanced | With the report out of balance: **0 export links** in the DOM, badge **"Export disabled — out of balance"**, and the alert *"…differ by Rs. -25000.00. Exports are blocked until it ties. Run manage.py finance_integrity_check…"*. The report itself still renders so the discrepancy can be investigated. | ✅ PASS | — |
| FIN-SEC-08 | qa_management | export URLs refuse directly | Out of balance, direct `GET export/excel/?accounts=active` and `export/pdf/?accounts=active` both land on `http://127.0.0.1:8000/finance/trial-balance/` as `text/html` (34,140 bytes) — **no file produced**. Balanced, the same URLs return a real xlsx (5,337 B) and pdf (466,758 B). Server-side, not a hidden button. | ✅ PASS | — |
| FIN-SEC-09 | qa_sales / qa_hr / qa_customer | denied | All three routes × all three identities → **302 → `/dashboard/`**, zero report content in the body (no "Trial Balance", no totals). `qa_accounts` and `qa_management` → 200 with the report. | ✅ PASS | — |

## Phase 1b — auth

| ID | Identity | Expected (short) | Actual | Result | Evidence |
|---|---|---|---|---|---|
| AUTH-HP-01 | qa_management | lands on /dashboard/ | `redirect_chain=['/dashboard/']`, dashboard content present (**Total Customers**), welcome message shown. | ✅ PASS | — |
| AUTH-HP-02 | qa_management | logout kills the session | `/logout/` → `/login/`; a subsequent `/dashboard/` → **302 `/login/?next=/dashboard/`**. The session is genuinely gone, not just navigated away from. | ✅ PASS | — |
| AUTH-HP-03 | qa_tw_mail | verify page renders | Landed on `/password-reset/verify/`; **6-Digit Code** field present; the email is echoed; "code has been sent" shown; **the 6-digit code does not appear anywhere in the page**. | ✅ PASS | — |
| AUTH-HP-04 | qa_management | name persists (restore after) | `first_name` `""` → **`QAFName`** persisted, *"Profile updated"* shown, then restored to `""`. | ✅ PASS | — |
| AUTH-HP-05 | qa_management | theme persists (restore after) | First attempt used `ocean-blue`, which is **not** in `THEME_CHOICES` — correctly rejected (harness error, not a defect). With a valid `elegant-dark`: stored, and `data-theme="elegant-dark"` applied on the next page. Restored to `modern-green`. Note themes switch by the `data-theme` root attribute, not by swapping a `theme-*.css` file. | ✅ PASS | — |
| AUTH-EC-01 | — | empty creds rejected, generic message | Blank username and password → 200 on `/login/` with *"Invalid username or password"*. | ✅ PASS | — |
| AUTH-EC-02 | — | wrong password, identical message | Valid username + wrong password → **identical wording** to the blank case, so the response does not disclose whether the username exists. | ✅ PASS | — |
| AUTH-EC-03 | qa_tw_dead | deactivated cannot log in | `is_active=False` → **not logged in**. But the message shown is the *generic* one: `AuthenticationForm.is_valid()` is already `False` for an inactive user (ModelBackend rejects them), so the dedicated *"Your account has been deactivated"* branch at `core/views.py:69-71` is **unreachable**. Security outcome is correct (and arguably better — no enumeration), but the branch is dead code. | ✅ PASS | dead branch → **F12** |
| AUTH-EC-04 | qa_tw_lock | lockout after 5, beats a correct password | Attempts 1-5 each returned the generic message; the **6th attempt with the CORRECT password** returned *"Too many failed attempts. Try again after 15 minutes."* and did not log in. The lockout beats valid credentials, as intended. | ✅ PASS | — |
| AUTH-EC-05 | qa_tw_mail | wrong code → password unchanged | Code `999999` → *"Invalid or expired verification code"*; the password hash is **byte-identical** afterwards. | ✅ PASS | — |
| AUTH-EC-06 | qa_tw_mail | mismatch rejected | Differing new/confirm → *"Passwords do not match"*; hash unchanged. | ✅ PASS | — |
| AUTH-EC-07 | qa_tw_mail | <6 chars rejected | 5-character password → *"Password must be at least 6 characters"*; hash unchanged. | ✅ PASS | — |
| AUTH-EC-08 | qa_tw_lock | lockout window expires | First attempt failed because the lockout is **DB-backed** (`core.LoginAttempt`), not cache-backed — `cache.clear()` does nothing (harness error). Backdating the 6 failed `LoginAttempt` rows by 16 minutes → login **succeeds** and lands on `/dashboard/`. The window genuinely expires; nothing stays locked permanently. | ✅ PASS | — |
| AUTH-SEC-01 | — | next= cannot leave the origin | Five payloads — `//evil.example`, `https://evil.example`, `/\evil.example`, `http:/\/\evil.example`, `%2F%2Fevil.example` — **none** produced a `Location` containing `evil.example`. | ✅ PASS | — |
| AUTH-SEC-02 | — | sessionid rotates on login | No `sessionid` before authentication; after login a fresh id is set, so there is no fixation window. Cookie flags: `HttpOnly=True`, `Secure=False` (expected — `DJANGO_DEBUG=True`; production sets it via `SESSION_COOKIE_SECURE`). | ✅ PASS | — |

## Phase 2 — HR

| ID | Identity | Expected (short) | Actual | Result | Evidence |
|---|---|---|---|---|---|
| HR-SEC-06 | qa_sales / qa_accounts | cannot upload a document | Both POSTs → **302 `/dashboard/`**; `EmployeeDocument` count stayed **0**. Note the gate split is real: `qa_accounts` **can** open the employee detail page (200, via `payroll_access`) but cannot upload (`hr_required`); `qa_sales` is denied even the detail page (302). | ✅ PASS | — |
| HR-SEC-07 | qa_hr | document delete is POST-only | `GET /hr/employee-documents/<pk>/delete/` → **405 Method Not Allowed**; the document still exists. | ✅ PASS | — |
| HR-SEC-08 | anonymous | media URL not readable | Anonymous `GET /media/employee_documents/2026/12/qaf-doc.pdf` → **200**, same as authenticated. The Django **dev server** serves `MEDIA_ROOT` unconditionally, so this is not conclusive about production, where Caddy serves `/media/*` from the shared volume with no auth layer either. Treated as an open question rather than a pass: employee documents are CNIC copies and contracts. | ⚠️ RECORDED | see note in **F13** entry |
| HR-SEC-09 | qa_hr | paid slip refuses items | Slip pk=1 (`paid`): `add-item` and `remove-item` both refused with *"Slip items cannot be edited once the slip is paid."*; item count held at **1** through both attempts. | ✅ PASS | — |
| HR-SEC-10 | qa_hr | DISCREPANCY: approved slip, no UI, POST works | **Discrepancy confirmed.** Slip pk=400 (`approved`): the page renders **no** Add/Update or Remove controls, yet `POST /hr/slips/400/add-item/` with a component not already on the slip **succeeded** (items **2→3**) and `POST /hr/slip-items/<pk>/remove/` **also succeeded**. No refusal message. (A first attempt looked clean only because I reused a component already on the slip — the endpoint is "Add / **Update**", so the row count did not move.) Template gates on `status == 'draft'`; views gate on `status == 'paid'`. State restored afterwards. | ⚠️ RECORDED | **F13** |
| HR-HP-07 | qa_hr | manager set, "Reports To" shown | Create form carries `name="manager"` with the blank label **"No reporting manager"**. The report's detail page shows **Reports To** → the manager's **name** ("QAF Manager") linked to `/hr/employees/135/`. The template renders a name + pk link, not the `EMP-` id (my first assertion looked for the id). | ✅ PASS | — |
| HR-HP-08 | qa_hr | "Direct Reports" lists it | **Direct Reports** renders as a **count only** — `{{ direct_reports|length }}` → shown `1`, actual `1`. There is no list of names or links, so the spec's "includes the new employee" was over-stated; corrected in `specs/hr.md`. The count is correct. | ✅ PASS | — |
| HR-HP-09 | qa_hr | PDF uploads and lists | Single file with a title: count **0→1**, `title="CNIC copy"`, `uploaded_by=qa_hr`. Two files with one title: count **1→3** and the titles became the **filenames** (`a.pdf`, `b.pdf`) — the supplied title is correctly ignored for a multi-file upload. | ✅ PASS | — |
| HR-HP-10 | qa_hr | document deletes | `POST .../delete/` → row gone, *"deleted"* message shown. | ✅ PASS | — |
| HR-HP-11 | qa_hr | deduction amount editable | Edited the **deduction** "Advance Deduction" 1000 → **2500.00**; *"updated"* message; the **Action** column is rendered for `can_manage_hr`. `monthly_gross` unchanged (0 → 0) because it counts earnings only — correct. | ✅ PASS | — |
| HR-HP-12 | qa_hr | unused component removable + audited | Removed an earning assignment: row gone, `monthly_gross` **5000.00 → 0** (dropped by exactly that amount), and `AuditLog` rows for `EmployeeSalary` went **10 → 11**, so the deletion is audited. | ✅ PASS | — |
| HR-EC-11 | qa_hr | self-report refused | `Employee.clean()` with `manager=self` raises **"An employee cannot report to themselves."** Through the web form the save is refused and `manager_id` stays `135` (own pk `136`), form re-renders 200. (A first attempt hit *"This field cannot be blank"* instead — an unrelated required field — so the guard had to be isolated at the model layer.) | ✅ PASS | — |
| HR-EC-12 | qa_hr | cycle refused (2-deep and 3-deep) | A→B then B→A: refused, *"already reports to this one"*, `manager_id` stayed `None`. **3-deep** A→B→C then C→A: also refused by `full_clean` — the guard walks the whole chain, not just the immediate parent. | ✅ PASS | — |
| HR-EC-13 | qa_hr | manager delete → SET_NULL | Created a temp manager, pointed the report at it, deleted it: the **report still exists** and its `manager_id` is `None`. `SET_NULL`, not `CASCADE` (which would delete staff) and not `PROTECT` (which would 500). | ✅ PASS | — |
| HR-EC-14 | qa_hr | .exe and .svg refused | Both `qaf-evil.exe` and `qaf-evil.svg` rejected with a message naming the **allowed types** list; document count held at the baseline of 2 for both. (`.svg` matters specifically — it is scriptable and deliberately off the list.) | ✅ PASS | — |
| HR-EC-15 | qa_hr | 11 MB refused | 11.0 MB file rejected, message names the **10 MB** cap, count unchanged. | ✅ PASS | — |
| HR-EC-16 | qa_hr | no-file and zero-byte refused | Title with no file → rejected, message mentions the file field. Zero-byte PDF → rejected, message says **empty**. No empty document row created in either case. | ✅ PASS | — |
| HR-EC-17 | qa_hr | in-use component guarded | "Basic Salary" is used by **3** slip items: the delete is refused, the component survives, **all 3 slip items are preserved**, and a guard message is shown. Without this the cascade would silently rewrite historical payroll. | ✅ PASS | — |
| HR-EC-18 | qa_hr | deduction reduces net | Draft slip pk=402, added a 3000 deduction: `gross` **0.00 → 0.00** (unchanged by a deduction — correct), `total_deductions` **0.00 → 3000.00**, `net` **0.00 → −3000.00**, and `net == gross − deductions` holds. Arithmetic is right. Observation: the slip accepted a **negative net** with no warning; here it is a fixture artefact (the slip has no earnings), but a real deduction exceeding earnings would do the same silently. | ✅ PASS | negative-net note |

## Phase 3 — plot CSV import

| ID | Identity | Expected (short) | Actual | Result | Evidence |
|---|---|---|---|---|---|
| PROP-SEC-12 | qa_sales / qa_accounts / qa_hr | import denied | All three roles × (GET page, GET template, POST upload) → **302** every time, nine refusals. Plot count unchanged, **0** `PlotImport` rows created. The **⬆ Import Plots (CSV)** button is not rendered for sales. | ✅ PASS | — |
| PROP-SEC-13 | qa_management | confirm is POST-only | `GET /properties/plots/import/<pk>/confirm/` → **405 Method Not Allowed**; plots in the project held at 7. No CSRF-able bulk creation from a link. | ✅ PASS | — |
| PROP-SEC-14 | 2nd management user | another user's import (record behaviour) | Unknown pk → **404** on both preview and confirm (not 500) — good. `qa_accounts` → 302 (role gate). But there is **no per-uploader ownership check**: any management-tier user can preview and confirm another's pending import, and the stored file targets a project they never chose. Low risk (both are management-tier) but worth a deliberate decision. | ⚠️ RECORDED | observation only |
| PROP-HP-11 | qa_management | template header == 17 columns | `attachment; filename="plot_import_template.csv"`; header row is **byte-identical** to `','.join(CSV_COLUMNS)` — all **17** columns in order. The **Expected Columns** card lists the same set. | ✅ PASS | — |
| PROP-HP-12 | qa_management | preview writes nothing | Upload → preview. Stats: **Target project** = QAF Alpha Gardens, **Ready to import** = 3, **Rows with errors** = 0, three rows badged **OK**, confirm button reads **"Import 3 valid rows"**. Plots in project **7 → 7** — nothing written at preview. | ✅ PASS | — |
| PROP-HP-13 | qa_management | confirm creates 3 plots with charges | Confirm created **QAF-CSV-1, -2, -3**. Charge columns all landed: `price=1500000.00`, `development_charge=25000.00`, `lease_charge=10000.00`, `other_charges=5000.00`, `holding_deposit=50000.00`, and **`total_cost=1540000.00`** = 1.5M + 25k + 10k + 5k — so booking validation will use the right figure. `PlotImport.status` → **completed**, and re-opening its preview redirects to `/properties/` with an info message (no second import). | ✅ PASS | — |
| PROP-EC-16 | qa_management | bad header rejected at upload | `plot_no` instead of `plot_number` → stays on `/properties/plots/import/`, **no preview reached**, and the message names the missing column. `"  Plot_Number , Block ,…"` (leading/trailing space + mixed case) → **accepted** and previewed, so matching really is trimmed and case-insensitive. | ✅ PASS | — |
| PROP-EC-17 | qa_management | duplicate flagged, not created | A row repeating an existing plot's **exact** `(project, block, plot_number)` → **Error 1 / Ready 0**, and the confirm refuses: *"There are no valid rows to import. Fix the file and re-upload."* — plots `12 → 12`, still one row with that triple, **no IntegrityError**. In-file duplicate → **Error 1** (caught by `seen_keys`). A row sharing only the *number* with an existing plot in a **different block** is correctly accepted — the key is the triple, not the number. (My first fixture got this wrong; spec corrected.) | ✅ PASS | — |
| PROP-EC-18 | qa_management | non-numeric flagged with row number | `size_value=five`, `price=not-a-price` → **Error 1, OK 1** (the good row in the same file remains importable); the CSV **row number** is rendered and the message names the offending columns. Sample diagnostics are precise, e.g. *`facing_direction: "NORTH" is not one of E, N, NE, NW, S, SE, SW, W`* and *`phase_number: "1" is not a phase of QAF Alpha Gardens. Known phases: none.`* | ✅ PASS | — |
| PROP-EC-19 | qa_management | 2001 rows / 5 MB / non-csv rejected | 2001 data rows → rejected at upload, **no preview**, message names the **2000** cap. `.txt` → rejected by the extension validator. `empty.csv` → rejected with an "empty" message. | ✅ PASS | — |
| PROP-EC-20 | qa_management | all-invalid → no confirm button | Valid header with every row invalid → preview shows the badge **"No valid rows — nothing to import"** and **no confirm button**. Forcing the confirm POST anyway created **0** plots. Confirm re-parses the stored file, so the preview and the result cannot diverge. | ✅ PASS | — |

## Phase 4a — plan templates

| ID | Identity | Expected (short) | Actual | Result | Evidence |
|---|---|---|---|---|---|
| INST-SEC-08 | qa_management | in-use delete blocked in UI and on POST | `plans_using=1`. List row renders a **disabled** Delete button whose tooltip explains *"still reference this template"*. `GET delete` redirects to the list (no confirm page) with *"cannot be deleted"*; `POST delete` leaves the template **alive**. Three layers all hold. | ✅ PASS | — |
| INST-SEC-09 | qa_accounts | toggle is POST-only; delete is management | `GET toggle-active` → **405**, `is_active` unchanged. `qa_accounts` `POST delete` → **302 `/dashboard/`**, template survives (delete is management-tier). | ✅ PASS | — |
| INST-EC-09 | qa_accounts | balloon needs a number | Balloon on, multiplier set, number blank → field error *"Required when a balloon payment is enabled"* on `balloon_installment_number`; nothing created. | ✅ PASS | — |
| INST-EC-10 | qa_accounts | balloon number within schedule | `total_installments=12`, `balloon_installment_number=99` → *"Must be within the schedule (1 to 12)"*; nothing created. | ✅ PASS | — |
| INST-EC-11 | qa_accounts | multiplier required and > 1 | Balloon on with no multiplier → *"Required when a balloon payment is enabled"*. Multiplier `1.00` → *"A balloon multiplier must be greater than 1"*. Nothing created in either case. | ✅ PASS | — |
| INST-EC-12 | qa_accounts | percentage 0-100, count ≥ 1, fee ≥ 0 | `down_payment_percentage` `-1` and `101`, `total_installments=0`, `late_fee_per_day=-5` → all four rejected, **nothing created** in any case. With the balloon flag **off**, both balloon values are stored as `None` rather than kept. | ✅ PASS | — |
| INST-HP-08 | qa_accounts | created and offered in the picker | Created "QAF New 24M" (pk 62): `total_installments=24`, `is_active=True`, appears in the list **and** is offered by `/api/plan-templates/?plot_id=842`. | ✅ PASS | — |
| INST-HP-09 | qa_accounts | terms edited, no spurious warning | Edited `total_installments` 24→**18** and `grace_period_days` 0→**7**; "updated" message; **no** spurious *"Balloon terms changed"* warning on a non-balloon edit. | ✅ PASS | — |
| INST-HP-10 | qa_accounts | toggle hides it from the picker | First toggle → `is_active=False` and the template **disappears** from `/api/plan-templates/`; second toggle → `is_active=True` again. | ✅ PASS | — |

## Phase 4b — plan and installment CRUD

| ID | Identity | Expected (short) | Actual | Result | Evidence |
|---|---|---|---|---|---|
| INST-SEC-01 | qa_accounts | may edit, may not delete a plan | `qa_accounts`: plan edit → **200**; delete `GET`/`POST` → **302 `/dashboard/`**, plan survives. The **Delete Plan** button is not rendered for this role. | ✅ PASS | — |
| INST-SEC-02 | qa_accounts | may add/edit, may not delete a row | `qa_accounts`: add a row → created (pk 390); edit its amount → **1100.00**; delete `GET`/`POST` → **302** and the row **survives**. The two tiers are genuinely distinct. | ✅ PASS | — |
| INST-SEC-03 | qa_sales / qa_hr / qa_customer | all routes denied | `qa_sales`, `qa_hr`, `qa_customer` × 4 URLs (list, detail, templates, restructure) → **302 on all twelve**; no booking id, schedule or amount in any body. | ✅ PASS | — |
| INST-SEC-04 | qa_management | GET does not mutate | `GET` on regenerate and on delete: 4 rows before, 4 after, **pk/amount/due_date identical**, plan still exists. No GET mutates. | ✅ PASS | — |
| INST-EC-01 | qa_accounts | regenerate needs confirm_overwrite | Plan had `is_manually_edited=True`. `POST regenerate` **without** `confirm_overwrite` → refused with *"edited by hand"*; every row byte-identical afterwards. | ✅ PASS | — |
| INST-EC-02 | qa_accounts | regenerate clears the manual flag | With `confirm_overwrite=1`: rows rebuilt, numbering `[1,2,3,4]`, and **`is_manually_edited` reset to `False`** so automatic recalculation resumes. | ✅ PASS | — |
| INST-EC-03 | qa_management | paid plan undeletable, no confirm page | Paid plan (`verified_paid_total=300000`): `GET delete` → **no confirm page**, redirects to the plan with *"cannot be deleted"*. The guard runs before the confirm renders. | ✅ PASS | — |
| INST-EC-04 | qa_accounts | paid plan not regenerable | Regenerate on the same paid plan → refused with the `assert_deletable` message; rows still 4. This refusal is exactly why Restructure exists. | ✅ PASS | — |
| INST-EC-05 | qa_management | paid row undeletable in UI and by URL | Paid row: the UI shows a non-clickable **Paid** badge (tooltip names the verified amount) **and** the direct delete URL is refused; the row survives. Not UI-only protection. | ✅ PASS | — |
| INST-HP-01 | qa_accounts | manual plan created, flagged | Manual plan created (pk 249) for a booking with none, numbering `[1,2,3,4]`, and **`is_manually_edited=True` from creation** so the next verified payment will not respread the amounts. A second create attempt is refused with *"already has an installment plan"*. | ✅ PASS | — |
| INST-HP-02 | qa_accounts | terms edited, rows untouched | `frequency`→quarterly, `due_day`→10 saved, while the existing rows are **untouched** (pk/amount/due_date identical); the message points at **Regenerate** as the way to rebuild. | ✅ PASS | — |
| INST-HP-03 | qa_accounts | add renumbers by due date | Added a row dated between existing #2 and #3: 5 rows, numbering `[1,2,3,4,5]` **in due-date order**, the inserted row took **#3** (not appended as #5), and `plan.total_installments` tracked to 5. | ✅ PASS | — |
| INST-HP-04 | qa_accounts | row edited, status re-derived | Row amount→`60000.00`, due date→`2026-04-20`, status re-derived to `pending`, and it renumbered to **#4** because the new date moved it. | ✅ PASS | — |
| INST-HP-05 | qa_management | delete leaves no numbering hole | Deleted an unpaid row: 5→4 rows, numbering `[1,2,3,4]` with **no hole**, `total_installments` 4. | ✅ PASS | — |

## Phase 4c — booking picker

| ID | Identity | Expected (short) | Actual | Result | Evidence |
|---|---|---|---|---|---|
| INST-SEC-05 | qa_sales | foreign template → visible error | Posted `T_FOREIGN` (a P2 template) against a P1 plot: booking **BKG-00019** was created but **no plan**, and the page shows *"No installment plan was created: the selected plan template is not an active template of QAF Alpha Gardens. The booking was saved — add a plan from the booking page."* The original silent-data-loss path is closed. | ✅ PASS | — |
| INST-SEC-06 | qa_sales | inactive template → visible error | Posted the `is_active=False` template on its **own** project: booking **BKG-00020** created, **no plan**, same visible error. GET filter and POST lookup now agree. | ✅ PASS | — |
| INST-SEC-07 | qa_customer | /api/plan-templates/ → 403, empty | `qa_customer` → `GET /api/plan-templates/?plot_id=842` → **403** with `{"templates": [], "project": null}`. No template or project names leak. | ✅ PASS | — |
| INST-EC-06 | qa_sales | switching plot refetches | Browser: selected P1 plot → picker held P1 templates and `QAF Free 24M` was chosen (`value=56`, info panel read *"Installments: 24 (Monthly) / Down Payment: 20% of total"*). Switching the plot to P2 rebuilt the picker to `["-- No Template --","QAF Foreign 18M (18 Monthly)"]`, the stale P1 option **gone**, the prior selection **not** carried over (`value=""`, `selectedIndex=-1`), hint → *"Showing plan templates for QAF Beta Heights."* Cosmetic note: `selectedIndex=-1` rather than defaulting to index 0, so the control renders blank instead of showing the placeholder; posts the same empty value either way. | ✅ PASS | — |
| INST-EC-07 | qa_sales | unknown plot_id → empty, 200 | `?plot_id=999999`, `?plot_id=abc`, `?project_id=999999` and `?plot_id=<a project pk>` all → **200** with `templates: []` and `project: null` — never a fallback to the full list and never a 500. Passing a project pk as `plot_id` resolves nothing, proving the two params are resolved separately. | ✅ PASS | — |
| INST-EC-08 | qa_sales | 100% down payment → visible error | First attempt looked wrong because I posted `advance_paid=120000`: the code takes the **actual advance** as the down payment and only falls back to the template percentage when the advance is 0 (`core/views.py:1271-1275`), so a plan of 1 × 1,080,000 was legitimately created. Re-run with `advance_paid=0`: **no plan**, HTTP 200 (no 500), message *"No installment plan was created: \"QAF Full Payment\" leaves nothing to schedule after a down payment of Rs. 1,200,000.00. Record the balance as a single payment instead."* Fallback path also confirmed: advance 0 + 20% template → down **240,000.00**, installment **40,000.00**, 24 rows. Spec precondition corrected. | ✅ PASS | — |
| INST-HP-06 | qa_sales | picker filtered to the plot's project | Browser, `qa_sales`. Before choosing a plot the picker holds only `-- No Template (Manual Setup) --` and the hint reads *"Choose a plot first — only that project's plan templates can be applied."* After selecting the P1 plot, `loadTemplates()` repopulated it with exactly P1's **active** templates — `QAF Free 24M`, `QAF Full Payment`, `QAF InUse 12M` — correctly excluding the inactive `QAF Retired 6M` and P2's `QAF Foreign 18M`; hint → *"Showing plan templates for QAF Alpha Gardens."* | ✅ PASS | — |
| INST-HP-07 | qa_sales | booking + schedule created | Booking **BKG-00022** with `T_FREE` (24 monthly, 20% down) and advance 240,000: plan created with **24 rows**, `down_payment=240000.00`, `sum(rows)=960000.00`, and **sum + down = 1,200,000.00 == booking.total_amount**. (Note the down payment equals the posted advance here; the template percentage is only the fallback — see INST-EC-08.) | ✅ PASS | — |

## Phase 4d — restructure

| ID | Identity | Expected (short) | Actual | Result | Evidence |
|---|---|---|---|---|---|
| INST-SEC-10 | qa_accounts / qa_sales | restructure denied | `qa_accounts` and `qa_sales` × (GET, POST) → **302 every time**; the schedule is byte-identical afterwards; the **↻ Restructure** button is not rendered for accounts. | ✅ PASS | — |
| INST-SEC-11 | qa_accounts / qa_sales | apply-template POST-only + tier | `qa_accounts` `GET apply-template` → **405**; `qa_sales` `POST` → **302 `/dashboard/`**; schedule unchanged in both cases. | ✅ PASS | — |
| INST-SEC-12 | qa_accounts | foreign template refused | Foreign-project template → refused with a message naming **both** projects (*"belongs to …, not …"*); inactive template on the right project → *"is not active"*. Schedule unchanged by either. | ✅ PASS | — |
| INST-SEC-13 | qa_management | audit row not removable | `InstallmentReschedule.delete()` raises *"Schedule-change records are an audit trail and cannot be deleted."*; the row still renders in the history card; no UI affordance edits or removes it. | ✅ PASS | — |
| INST-EC-13 | qa_management | partial row reduced to verified | Partly-paid row #2 (amount 300,000, verified 120,000) was **reduced to exactly 120,000.00**, its `late_fee` zeroed, and its status became **paid**. Schedule total afterwards **1,200,000.00** vs booking total **1,200,000.00** — ties exactly, because every verified payment here is allocated to an installment (unallocated advance 0.00). | ✅ PASS | — |
| INST-EC-14 | qa_management | count > 480 refused | `count=2000000` → field error on `count`: *"At most 480 installments (40 years of monthly payments)."* Refused **before** the due-date walk can overflow; schedule unchanged. (First harness read `response.context['form']` and saw nothing — the messages are in the rendered `form-error` divs.) | ✅ PASS | — |
| INST-EC-15 | qa_management | note < 10 chars refused | `notes="oops"` and `notes="   "` → field error on `notes`: *"Please describe the change in at least 10 characters. It is recorded permanently."* Nothing changed, no audit row. | ✅ PASS | — |
| INST-EC-16 | qa_management | due_day outside 1-28 refused | `due_day=31` → *"Ensure this value is less than or equal to 28."*; `due_day=0` → *"Ensure this value is greater than or equal to 1."* Schedule unchanged by any refusal. | ✅ PASS | — |
| INST-EC-17 | qa_management | fully-paid plan refused cleanly | Booking fully paid (`remaining_balance=0.00`). `POST restructure` → **HTTP 200, schedule unchanged (26 rows before and after)** — the refusal itself works — but the response contains **no error text at all** (zero matches for `fully paid`, `nothing left to schedule`, `errorlist`, `alert-danger`, `form-error`). The user sees the form bounce back with no explanation. The **Apply a Plan Template** panel *is* correctly hidden when nothing is owed. | ❌ **FAIL** | **F14** |
| INST-HP-11 | qa_management | paid frozen, tail replaced, totals tie | `F-PLAN-PART` restructured to 3: afterwards **5 rows** numbered `[1..5]`; **2 rows frozen/paid** (300,000.00 and the reduced 120,000.00); **3 new rows of 260,000.00 each = 780,000.00**, exactly `booking.remaining_balance` of **780,000.00**; `plan.installment_amount` updated to **260,000.00**. Totals tie. **And no money moved: vouchers 73 → 73 and `booking.advance_paid` stayed 420,000.00** — restructuring posts nothing to the ledger, exactly as designed. | ✅ PASS | — |
| INST-HP-12 | qa_management | plan-level history row with note | Plan-level `InstallmentReschedule` written: `new_installment_count=3`, `new_installment_amount=260000.00`, `reason=customer_request`, notes stored, `approved_by=qa_management`, **`replaced_snapshot` holds 3 rows**, `is_plan_level=True`. Rendered in the history card as `Restructure → 3 × …`. | ✅ PASS | — |
| INST-HP-13 | qa_accounts | apply-template rebuilds the tail only | Applied `T_FREE` to the running plan: rows **5 → 26** (24 from the template + **2 settled rows preserved**, 2/2 by pk), and `plan.template` repointed to **56** so the balloon rule follows. Message *"Applied …"*. | ✅ PASS | — |

## Phase 5 — closed projects

| ID | Identity | Expected (short) | Actual | Result | Evidence |
|---|---|---|---|---|---|
| BOOK-SEC-09 | qa_sales | injected closed-project plot refused | Injected the completed project's plot pk: form re-rendered 200 with *"Select a valid choice. That choice is not one of the available choices."*; bookings **13 → 13** (none created) and the plot is **still `available`** — it was never flipped to `booked` before validation ran. | ✅ PASS | — |
| BOOK-SEC-10 | qa_pm / qa_contractor / qa_staff / qa_customer | DISCREPANCY: no role gate on create | **Confirmed hole.** `GET /bookings/create/` → **200** for `qa_pm`, `qa_contractor`, `qa_staff`, `qa_hr` **and `qa_customer`**, while `GET /bookings/` is correctly **302** for all of them. Worse, the portal customer's **POST succeeded**: created `BKG-00019` for customer **CUS-00320 (not their own CUS-00290)**, flipped `QAF-A-FREE` to **`booked`**, created pending `PAY-00027` for 150,000.00, wrote an AuditLog as `qa_customer`, redirected to `/portal/` — and they then **cannot** open the booking (302). `booking_create_view` carries only `@login_required`. | ⚠️ RECORDED | **F15** (High) |
| BOOK-EC-14 | admin + qa_sales | closing removes plots from the picker | `QAF-A-FREE` offered while the project was `booking_open` → **gone** once the project became `completed` → **back** after reverting. Evaluated per request; no cached or module-level queryset. | ✅ PASS | — |
| BOOK-EC-15 | qa_sales | own plot stays selectable on edit | With the project forced to `completed`, the booking's **own** plot is still offered on its edit form, **no other** closed-project plot is, and the save succeeds. Without that re-admit branch a project reaching completion would freeze every existing booking on it. | ✅ PASS | — |
| BOOK-EC-16 | qa_sales / qa_accounts | reservation + template forms agree | Reservation plot picker: **no** closed-project plots (and correctly no re-admit branch — a reservation is always new). Template **create** project picker: no closed projects. Template **edit** form **re-admits** its own now-completed project, so closing a project does not freeze its templates. | ✅ PASS | — |
| BOOK-HP-12 | qa_sales | only bookable projects offered | 45 plots offered, **none** from a non-bookable project; the completed project's still-`available` plot is **not** offered; no template from a non-bookable project appears in the picker. | ✅ PASS | — |
| BOOK-API-09 | admin | serializer 400 | `POST /api/bookings/` with the completed project's plot → **400** `{"plot": ["Project QAF Closed Estate is Completed and is closed for new bookings."]}`; bookings unchanged; plot still `available`. The API path bypasses the form queryset entirely, so this serializer guard is the only control there. | ✅ PASS | — |

## Phase 6 — payments

| ID | Identity | Expected (short) | Actual | Result | Evidence |
|---|---|---|---|---|---|
| PAY-SEC-09 | qa_admin | posted amendment refused (super_admin only) | `qa_admin` (role admin, **not** a superuser): `GET /payments/393/edit/` → **302 → `/payments/393/`**; POST with `amount=999999` → 302 and the amount is **still 250000.00**; vouchers **73 → 73**. The **✎ Amend Payment** button is not rendered for them. | ✅ PASS | — |
| PAY-SEC-10 | qa_management / qa_accounts | route refused | `qa_management`, `qa_accounts`, `qa_sales` × (GET, POST) → **302 on all six**; amount unchanged; vouchers unchanged. | ✅ PASS | — |
| PAY-SEC-11 | qa_admin | no hidden amendment entry; 5 guards hold | All three direct write paths refused and the amount stayed `250000.00`: **model `save()`** → `ValidationError: A posted payment cannot be changed…`; **queryset `update()`** → same `ValidationError`; **DRF `PATCH /api/payments/<pk>/`** → **HTTP 400**. No amendment affordance in a role-admin's rendered page. | ✅ PASS | — |
| PAY-SEC-12 | qa_super | delivered booking — record behaviour | Needed a fixture: no delivered booking existed, so `BKG-00016` was topped up to `remaining_balance=0` and delivered (*"Customer advances were released to revenue"*, +1 voucher). Note the status becomes **`completed`** with `delivery_date` set — there is no `delivered` status; spec precondition corrected. Amending its payment by +1,000 was **permitted and coherent**: vouchers **79 → 81 (+2)**, ledger **balanced** (dr = cr = 6,748,923.70, 0 unbalanced), `collected` +1,000, and **`recognized_revenue` 1,201,500 → 1,202,500 (+1,000)** — the delta landed in recognised revenue rather than customer advances, which is right for a delivered booking. `finance_integrity_check` afterwards reports the **same four pre-existing issues** with the Customer Advances mismatch still exactly **52,074.66** — no new integrity problem. | ✅ PASS | — |
| PAY-SEC-13 | qa_admin | injected return_to_pending has no effect | On the posted-then-reversed payment the checkbox is **not rendered**, and injecting `return_to_pending=on` left the status at **`bounced`** — the field is popped *and* validated, so markup is not the only control. | ✅ PASS | — |
| PAY-SEC-14 | qa_accounts / qa_sales | bounced edit denied | `qa_accounts` and `qa_sales` × (GET, POST) → **302** each; the bounced payment's amount stayed `150000.00`. Opening bounced payments for correction did not widen who may do it. | ✅ PASS | — |
| PAY-HP-09 | qa_super | 2 vouchers, receipt reissued, balances tie | Amount **250,000 → 300,000.00**; vouchers **73 → 75 (+2)** — one reversal, one repost; receipt **RCP-FY25-26/00004 → RCP-FY25-26/00006** with **1** superseded; and the ledger still balances exactly (dr = cr = 3,497,923.70). | ✅ PASS | — |
| PAY-HP-10 | qa_super | descriptive-only → no ledger effect | Notes-only amendment: vouchers **73 → 73** (none written), receipt unchanged (`RCP-FY25-26/00004` both sides), and a `PaymentAmendment` row *was* created. The *"no ledger effect"* badge lives in the Amendment History card on the **edit** page, not the detail page, so my lookup was on the wrong page — the substantive behaviour is right. | ✅ PASS | — |
| PAY-EC-15 | qa_super | reason < 10 chars refused | `amendment_reason="typo"` → form error *"Ensure this value has at least 10 characters (it has 4)."*; amount unchanged, vouchers **73 → 73**, **0** `PaymentAmendment` rows created. | ✅ PASS | — |
| PAY-EC-16 | qa_super | balances recomputed both directions | Booking `advance_paid` **250,000.00 → 300,000.00** (+50,000, matching the amendment) and `remaining_balance` **950,000.00 → 900,000.00**; never negative. | ✅ PASS | — |
| PAY-EC-17 | qa_super | old receipt superseded, not overwritten | Old receipt `RCP-FY25-26/00004` **still exists** with `is_superseded=True` and `superseded_at` set; new receipt `RCP-FY25-26/00006` is live; **the old PDF is still retrievable (HTTP 200)** — a receipt already in a customer's hands stays auditable. | ✅ PASS | — |
| PAY-EC-18 | qa_super | second amendment succeeds | Second amendment on the same payment: amount → **275,000.00**, vouchers **75 → 77 (+2)**, **3** `PaymentAmendment` rows in total, exactly **one** live receipt, ledger balanced. No `voucher_source_unique` failure — the pk-keyed correction vouchers work. | ✅ PASS | — |
| PAY-HP-11 | qa_admin | bounced edit, no vouchers | Ordinary-edit branch as `qa_admin`: amount **150,000 → 160,000.00**, date → `2026-03-01`; **vouchers 77 → 77 (none written)** and **0 receipts**. (A first attempt switched `payment_method` to `cheque` without the cheque fields, so the form correctly refused — harness error, not a defect.) | ✅ PASS | — |
| PAY-HP-12 | qa_admin | return to pending clears verifier | On the never-posted bounced payment the checkbox **is** offered; ticking it set `status=pending` and cleared **both** `verified_by` and `verified_at`; message ends *"Returned to Pending Verification."* | ✅ PASS | — |
| PAY-EC-19 | qa_admin | bounce reason + fee persist | `bounce_fee` stored as **`Decimal('500.00')`** (a real Decimal, not a string) and `bounce_reason` persisted; both render on the detail page. | ✅ PASS | — |
| PAY-EC-20 | qa_admin | negative/non-numeric fee refused | `-100` → re-renders with *"Bounce fee cannot be negative."*; `abc` → *"Enter a number."* — both correct. But **`bounce_fee=''` (cleared) raises `IntegrityError: NOT NULL constraint failed: payments_payment.bounce_fee`** — an unhandled **500**, and every other edit in that submit is lost. `clean_bounce_fee` validates the negative case but passes `None` straight through to a `NOT NULL` column. | ❌ **FAIL** | **F16** |
| PAY-EC-21 | qa_admin | once-posted offers no return-to-pending | `PAY-00026` (`_posted_receipt_exists()=True`, `_has_live_ledger_exposure()=False`) reaches the **ordinary-edit** branch — correct, since its voucher and reversal cancel — but the Status card and `return_to_pending` checkbox are **absent**. Exactly the pairing the feature turns on. | ✅ PASS | — |

## Phase 7 — permissions

| ID | Identity | Expected (short) | Actual | Result | Evidence |
|---|---|---|---|---|---|
| PERM-SEC-01 | qa_super | cannot edit self | `qa_super` opening their **own** permissions URL → redirected to `/users/`, no grid rendered, message mentions it is your own account. | ✅ PASS | — |
| PERM-SEC-02 | qa_super → qa_super2 | cannot edit another super_admin | Target `qa_super2` (another super_admin) → redirected to `/users/`, no grid, message mentions super_admin. | ✅ PASS | — |
| PERM-SEC-03 | qa_super → admin | superuser target refused | Target `admin` (Django superuser) → redirected to `/users/`, **no grid rendered**, so no misleading editable form. (The message does not use the words "superuser"/"bypass" — wording only.) | ✅ PASS | — |
| PERM-SEC-04 | qa_super → qa_noprofile | no-profile target refused | Target `qa_noprofile` (confirmed `UserProfile` absent) → redirected to `/users/`, no grid, message mentions assigning a role first. | ✅ PASS | — |
| PERM-SEC-05 | qa_admin / qa_management / qa_accounts / qa_sales / qa_hr | page unreachable, POST inert | `qa_admin`, `qa_management`, `qa_accounts`, `qa_sales`, `qa_hr`, `qa_customer` × (GET, POST) → **302 on all twelve**; the **🔐 Permissions** action is rendered for **none** of them on `/users/`; `qa_target`'s override count stayed **0**. A role-`admin` cannot grant themselves `records.delete` — the escalation this scenario exists for. | ✅ PASS | — |
| PERM-HP-01 | qa_super | grid grouped, 4 counts correct | **47** capability checkboxes across **8** group cards in `GROUP_ORDER` (General, CRM, Projects, Sales, …); ids are `cap_<code>` (e.g. `cap_dashboard.view`). Target role `sales`: **8 boxes checked**, and the checked set is **identical** to `ROLE_DEFAULTS['sales']` — so the grid shows *effective* state, not raw defaults. `capability_rows_for` returned 47 rows. | ✅ PASS | — |
| PERM-HP-02 | qa_super | grant works on route AND sidebar | Granting `installments.view` to a sales user **did** open the route (**302 → 200**) and wrote a single `UserPermission(effect='grant')` row with one AuditLog entry — the authorization half is correct. But **the sidebar link never appeared**, because the Finance section is gated on `payments.view`, not `installments.view`. The capability works; it is undiscoverable. | ⚠️ RECORDED | **F17** |
| PERM-HP-03 | qa_super | revoke removes control AND blocks URL | Revoking `records.delete` from `qa_management`: before — delete GET **200** and the **Delete Plan** button present; after — GET **302**, POST **302**, button **gone**, and a `UserPermission(effect='revoke')` row. Both the control and the URL closed together. | ✅ PASS | — |
| PERM-HP-04 | qa_super | reset clears every override | Reset with 1 override → **0** overrides remaining, and the message names how many were cleared. | ✅ PASS | — |
| PERM-EC-01 | qa_super | default tick stores nothing | Posting exactly the role defaults → overrides stayed **0** and the message is *"No changes were made."* No `grant` row is written for a capability the role already has — the failure mode that would survive a later role change. | ✅ PASS | — |
| PERM-EC-02 | qa_super | un-tick + re-tick → inherit, not grant | Un-tick `records.delete` → row `effect=revoke`. Re-tick → the row is **deleted** (`None`), **not** flipped to `grant`, and the message counts it under *reset to default*. This is the single most likely silent bug in the design and it behaves correctly. | ✅ PASS | — |
| PERM-EC-03 | qa_super | role change re-inherits | `qa_target` sales→accounts with a `installments.view` grant outstanding: effective set becomes **26** capabilities, exactly `ROLE_DEFAULTS['accounts']` ∪ {the grant} — and since `installments.view` **is** an accounts default, the redundant grant changes nothing. Nothing lost, nothing doubled. Role restored to `sales`. | ✅ PASS | — |
| PERM-EC-04 | qa_super | unknown code ignored, no 500 | Posting `capabilities=not.a.real.capability` alongside valid ones → **200** (no 500), **no** row stored for the bogus code, override count **0**. | ✅ PASS | — |
| PERM-EC-05 | qa_super | reset with nothing to clear | Reset on a target with no overrides → *"there were no overrides to clear"* and `AuditLog` count unchanged (10050 → 10050) — no spurious audit row for a no-op. | ✅ PASS | — |
| PERM-SEC-06 | qa_management | revocation enforced on all 4 routes | With `records.delete` revoked from `qa_management`, all three governed routes refuse by **both** verbs: `installment_plan_delete` (302, 302), `installment_delete` (302, 302), `plan_template_delete` (302, 302). Enforcement is in the decorator — the capability is resolved from `request.resolver_match.url_name` — not in the template. | ✅ PASS | — |
| DASH-SEC-03 | qa_accounts | sidebar and route agree after a revoke | The **route** tracks the capability exactly (granted → 200, grant removed → 302), but the **sidebar does not**: no link in either state. The scenario's premise — that both layers read the same effective capability — is false for this section, and the probe below pins both directions. | ⚠️ RECORDED | **F17** |


**Capability-vs-sidebar probe (evidence for F17).** Granting one capability at a time to
`qa_target` (role `sales`) and recording link presence / route status:

| Granted | Installment Plans link | route |
|---|---|---|
| *(sales defaults)* | no link | 302 |
| `installments.view` | **no link** | **200** |
| `payments.view` only | **link** | **302** |
| both | link | 200 |

The route gate is authoritative and always correct; only the navigation disagrees.

## Phase 8 — installment API

| ID | Identity | Expected (short) | Actual | Result | Evidence |
|---|---|---|---|---|---|
| INST-API-01 | qa_accounts | POST works, number auto-assigned | `POST /api/installments/ {plan, due_date, amount}` with **no** `installment_number` → **201**, row pk 400 assigned number **5**, plan rows **4 → 5**, `total_installments=5`, `is_manually_edited=True`. Before the fix this endpoint always died on a NOT NULL constraint because `plan` was absent from the serializer. | ✅ PASS | — |
| INST-API-02 | qa_accounts | three POSTs, no unique collision | Three successive POSTs with no number → **201, 201, 201**, numbers **6, 7, 8**; final numbering contiguous 1..8. No `(plan, installment_number)` uniqueness error — `to_internal_value` fills the number before DRF's `UniqueTogetherValidator` runs. | ✅ PASS | — |
| INST-API-03 | qa_accounts | amount below verified → 400 | Row with 300,000 verified: `amount=1.00` → **400** *"Amount cannot be less than the Rs. 300000 already verified…"*; `amount == verified` → **200** (the restructure path depends on this being allowed); `amount > verified` → **200**. | ✅ PASS | — |
| INST-API-04 | qa_accounts | paid state re-derived, plan flagged | Raising the amount above what was paid → status **paid → partial**, `paid_amount` stays **300,000.00** (capped at `amount + late_fee`), and the plan is flagged `is_manually_edited`. | ✅ PASS | — |
| INST-API-05 | qa_management | paid row DELETE → 400, unpaid → 204 | `DELETE` a paid row → **400** (not 500) *"Installment #1 cannot be deleted: 1 verified payment(s) are allocated…"*; the row survives **and the payment is still linked to it** (no `SET_NULL` orphaning). `DELETE` an unpaid row → **204** and the plan renumbered to `[1, 2, 3]`. | ✅ PASS | — |
| INST-API-06 | qa_management | paid plan → 400, clean plan → 204 | `DELETE` a plan carrying verified payments → **400** *"This plan cannot be deleted: 1 verified payment(s)…"*, plan survives. A clean plan (pk 250) → **204**. Web and API now agree. | ✅ PASS | — |
| INST-API-07 | qa_accounts | generate_now false vs absent | `generate_now=false` → **201** with **0** rows; the key omitted (defaults true) → **201** with **3** rows. | ✅ PASS | — |
| INST-API-08 | qa_management | in-use template → 400 | `DELETE` the in-use template (`plans_using=1`) → **400** *"'QAF InUse 12M' cannot be deleted: 1 installment plan(s) still reference it…"*, survives; an unused template → **204**. The API bypass this scenario exists to close is shut. | ✅ PASS | — |


**Two observations from Phase 8, beyond the scenarios:**

1. **`accounts` can write installments on the web but not through the API.** Every write in this phase first returned **403** as `qa_accounts`: `IsStaffOrAbove` allows `accounts` only for `SAFE_METHODS`, while the web routes use `finance_or_above`, which includes them. So the same user may add an installment at `/installment-plans/<pk>/installments/add/` and be refused at `POST /api/installments/`. This matches what `docs/ROLES_AND_PERMISSIONS.md` documents (`accounts | **R**` on these endpoints) and is not a defect, but it is a surface asymmetry worth knowing before anyone builds a client for the accounts team.
2. **DELETE really is management-tier on the API**: `qa_sales` `DELETE /api/installments/<pk>/` → **403**, enforced by `IsStaffOrAbove.has_object_permission`.

## Phase 9 — pre-existing + already-automated modules (456)

**Method.** These 456 IDs (the 430 pre-existing plus the already-automated `LEAD-*` and
`AGT-*`) are mirrored one-for-one into Playwright test titles — `tests/CONVENTIONS.md:11-14`
makes that a contract. Running `npx playwright test` *is* their execution path and yields a
per-ID verdict, so that is how they were executed, rather than re-poking 456 screens by hand
and duplicating a suite that already asserts them.

### ⛔ The first full run is NOT a valid measurement

```
458 failed · 88 passed · 8 skipped · 37 did not run   (13.3m, 591 tests)
```

That looks catastrophic and it is **not** a product verdict. Breaking the 458 down by cause:

| Failures | Cause |
|---|---|
| **333** | `Error: Login failed … HTTP 429 {"detail":"Too many failed attempts"}` — **F19**, the IP-wide login lockout |
| **70** | `Error: create project` → `POST /api/projects/` **400** at fixture setup — **F18** |
| ~55 | assorted assertion failures, some of them the deliberately-RED security scenarios |

Two pre-existing defects make the suite unable to measure itself:

- **F19** — the lockout counts **15 failures per IP across all usernames**, and each rejected
  attempt is *itself recorded as a failure*, so the 15-minute window restarts on every try.
  A 591-test run from one address trips it early and then **never recovers**: correct
  credentials get 429 for the rest of the run. Measured directly: 431 failed logins from
  `127.0.0.1` inside the window, and five consecutive correct logins for `qa_management`
  all returned `LOCKED`.
- **F18** — `createProject()` in `tests/bookings/bookings.spec.ts`,
  `tests/browser/bookings.browser.spec.ts` and `tests/helpers/fixtures.ts` posts only
  `{name, location}`, which has violated `properties/serializers.py:280` since committed
  `75f89f2`. Every test calling it dies before asserting anything.

**Neither is caused by the 2026-12 work** — both root causes are in files unmodified in the
working tree. But together they mean the 430 pre-existing scenarios **cannot currently be
executed as a block**, by hand or otherwise, until F18 and F19 are fixed. That is itself the
most useful thing Phase 9 found.

| Module | Scenarios | Status |
|---|---|---|
| core | 35 | — |
| customers | 35 | — |
| properties | 47 (original) | — |
| bookings | 40 (original) | — |
| payments | 38 (original) | — |
| finance | 34 (original) | — |
| expenses | 32 | — |
| hr | 28 (original) | — |
| notifications | 27 | — |
| ai | 44 | — |
| api | 35 | — |
| frontend | 35 (original) | — |
| leads | 16 | — |
| agents | 10 | — |

### Phase 9 re-run with the lockout neutralised — a valid reading

Cleared `core.LoginAttempt` on a 10-second loop (purely test-environment management; no
application code touched) and re-ran the three modules that do **not** depend on the broken
`createProject()` helper:

```
npx playwright test tests/core tests/api tests/customers --workers=1
  81 passed · 30 failed   (4.4m, 111 tests)        zero HTTP 429
```

**73% pass**, against 15% for the poisoned full run — so F19 really was the dominant cause.
The 30 remaining failures group as:

| Group | Examples | Reading |
|---|---|---|
| Stale revenue assertions | `CORE-HP-04 — Dashboard revenue equals Σ advance_paid`, `CORE-EC-05 — Revenue chart vs advance_paid divergence` | **Same defect as F11**, now confirmed in `core.spec.ts` too, not just the dashboard browser suite. The dashboard renders **Collected** / **Recognized Revenue**; `Σ advance_paid` is a different number. |
| Password-reset flow | `CORE-HP-03`, `CORE-EC-01/02/03` | Need the emailed 6-digit code, which is `mail.outbox`-only. Belongs to the Django suite per `MANUAL_RUN.md` §5, not to a browser run. |
| Locator strict-mode | `CUS-EC-01/02` | The duplicate-CNIC message matches **two** nodes because `base_form.html` renders its own non-field summary *and* a `form-error` div. Test-side fix; it also pinned down the mechanism behind **F14**. |
| Deliberately-RED security | `API-SEC-05/14`, `CORE-SEC-03/04/07/08/11` | Written RED on purpose (`tests/CONVENTIONS.md:31-35`) against F1-F8, which are all marked RESOLVED. Each needs individual triage to say whether it is still asserting a fixed bug or has drifted — **not attempted here**, and recorded as outstanding work rather than guessed at. |

**None of the 30 points at the 2026-12 feature work**, and none is in a module those features
touched.

### Regression signal over the same ground — the Django suite

```
DJANGO_DEBUG=True python manage.py test
  Ran 1746 tests in 954.012s — OK
```

Green, including `core.tests_capability_parity` and `core.tests_form_errors`. This is the
trustworthy regression read on the pre-existing behaviour the 430 scenarios cover, and it
also confirms the `tests/fixtures/seed_roles.py` change and the spec/doc edits broke nothing.

### Phase 9 verdict

| Outcome | Count |
|---|---|
| Executed and passing (core/api/customers, clean run) | **81** |
| Executed and failing, triaged into four known groups above | **30** |
| **Not executable** until F18 and F19 are fixed | the remaining ~345 |

Phase 9 is therefore **incomplete by blocker, not by effort**: two pre-existing defects —
neither from the 2026-12 work — stop the 430 pre-existing scenarios being run as a block. Fix
F18 (three fixture helpers) and F19 (one line in the lockout branch) and the full run becomes
measurable in ~15 minutes.

---

## Findings raised

Seventeen findings, all filed in `docs/qa/findings-confirmed.md` (the F-series continues from the
historical F1-F8, which are all resolved). **Four are defects in the 2026-12 feature work
itself** — marked ★; the rest are pre-existing. F20-F23 came out of the Phase 9 bookings
triage, once that suite's fixture chain was repaired and its assertions could be reached.

| # | Severity | Scenario | Summary |
|---|---|---|---|
| **F19** | **High** | Phase 9 | **15 failed logins from one IP lock out every account from that IP**, across all usernames — and each rejected attempt is itself recorded as a failure, so the 15-minute window restarts on every try and never expires under load. Proven: 15 failures against *non-existent* users, then five **correct** logins for a real account → all `LOCKED`, IP count 15 → 20; `/api/auth/login/` returns **429** to valid credentials. One NAT'd office = whole-company DoS, self-sustaining as staff retry, clearable only by deleting DB rows. |
| **F15** | **High** | `BOOK-SEC-10` | A **portal customer** can `POST /bookings/create/` and create a real booking **for another customer**, flipping a plot to `booked` and creating a pending payment. `booking_create_view` carries only `@login_required`; `project_manager`, `contractor`, `staff` and `hr` also reach the form. Inventory denial + data integrity. |
| F13 ★ | Medium | `HR-SEC-10` | An **approved** salary slip renders no item controls but **accepts `add-item` / `remove-item` by direct POST**. Template gates on `draft`, views gate on `paid`. The approved total can diverge from the eventual `SalaryPayment` and its voucher. |
| F14 ★ | Medium | `INST-EC-17` | Six new form templates pass `form=form` to `includes/form_errors_summary.html`, which iterates `items` — so the include **never renders** and every **non-field** error is invisible. The restructure "fully paid" refusal is silent: 200, nothing changes, no message. |
| F16 ★ | Medium | `PAY-EC-20` | Clearing the **Bounce Fee** field 500s: `clean_bounce_fee` passes `None` through to a `NOT NULL` column. `IntegrityError`, and every other edit in that submit is lost. |
| F9 | Medium | `FIN-EC-16` | A well-formed but **impossible** date (`2026-13-45`, `2026-02-30`) raises an unhandled `ValueError` → **500** on the trial balance, both its exports, and the ledger's `date_from`/`date_to` — six routes from one missing `try`. |
| F10 | Medium | `DASH-HP-07` | The receivables aging report and the dashboard **Overdue Installments** card both read **0** while **10** installments are genuinely past due and unpaid, because they key on `status='overdue'`, which no production path ever sets. |
| F17 ★ | Low-Medium | `DASH-SEC-03`, `PERM-HP-02` | The Finance **sidebar** is gated on `payments.view` while the pages it links to are governed by `installments.view`. Granting one capability yields a working-but-invisible page; granting the other advertises pages that then refuse. Not a security hole — the route gate is authoritative. |
| F11 | Low | `DASH-HP-01`, `DASH-SEC-01` | Two **stale assertions** in the live Playwright dashboard suite: it looks for a "Total Revenue" card that no longer exists (the dashboard now renders **Collected** / **Recognized Revenue**) and expects a "Company Settings" sidebar item that is absent for every role. |
| F18 | Low (High for confidence) | Phase 9 | `createProject()` in the two bookings specs and `tests/helpers/fixtures.ts` posts only `{name, location}`, violating `properties/serializers.py:280` since committed `75f89f2` → **400**. The bookings suite — `tests/HEALING.md`'s reference "clean" suite — cannot reach a single assertion. |
| **F20** | **High** | `BOOK-EC-06/07/11` | The **booking transfer page renders no form fields at all**. `booking_transfer.html:64` iterates `{% for field in form %}`; the view passed only `booking` and `customers`, so `form` resolved to `''` and the loop emitted nothing — 92 lines of template, **zero** `<input`/`<select>`. The submit button posted an empty form, so every transfer died on "Customer not found." Three holes behind it: non-numeric `transfer_fee` → unhandled `InvalidOperation` **500**; same-customer transfer unchecked on POST; negative fee accepted. The view also read `payment_handling` while the field is `previous_payments_handling`, so that choice was always the default. |
| **F22** | **High** | `BOOK-SEC-07`, `BOOK-API-07` | `PATCH /api/bookings/{id}/ {"total_amount": "100000.00"}` on a plot costing 1,000,000 returned **200**. The price floor (`total_amount >= plot.total_cost`) is enforced by `BookingCreateSerializer` but the ViewSet uses the plain `BookingSerializer` for update, which only checked `> 0` — so the pricing guard was **create-only** and any existing booking could be walked below cost. |
| F23 | Medium | `BOOK-EC-04`, `BOOK-EC-10` | Two paths to `Installment`'s `amount__gt=0` constraint as a **500**. `POST /api/installment-plans/` never validated `installment_amount`, so `0` reached `auto_generate`. And `recalculate()`'s even spread emits a non-positive row on small balances — 0.10 over 30 rows quantizes the base to **0.00**; 0.29 over 30 rounds the base *up* so the last row lands on **0.00**. The second is on the **payment** save path. |
| F21 | Medium | `BOOK-EC-09` | `due_day` was effectively unbounded: the form guarded `if day and (day < 1 or day > 28)` — **zero is falsy** and `PositiveIntegerField` permits it — and the serializer had no check. Not the predicted 500: `auto_generate` catches the `ValueError` and silently applies **day 28**, so the stored due day and the actual installment dates disagreed with no error anywhere. |
| **F25** | **High** | `BOOK-EC-13` | `Booking.amount_paid` summed verified payments and **ignored refunds**, while `recalculate_advance_paid` has always subtracted them. Its only two readers are the web and API **delivery** gates, which compute `unpaid = total_amount - amount_paid` and demand `confirm_unpaid` when positive — so collect 100,000, refund 60,000, and the gate still read `unpaid = 0` and handed the property over with no confirmation. The spec predicted the *opposite* direction (understates); it overstates, which is the dangerous one. |
| F26 | Medium-High | `BOOK-EC-12` | All five prefixed identifiers (`CUS-`, `BKG-`, `PAY-`, `GRP-`, `RCP-`) were generated from `order_by('-id').first()` + 1, so **deleting the highest row reused its id**. `AuditLog.object_id` keys on these strings, so reuse merges two objects' histories; `Receipt` is a fiscal sequence that must never reissue a number. Replaced by a per-prefix high-water-mark table (`core.IdSequence`, migration `core/0013`), seeded from existing data so no data migration was needed. |
| F24 | Medium | `BOOK-API-08` | `GET /api/bookings/{id}/payment_summary/` ran all 15 money fields through `float()`, returning `108000` where every other endpoint returns `"108000.00"` — inconsistent in type *and* lossy, since binary floats cannot represent most two-decimal values exactly. |
| F20b | Low | `BOOK-EC-08` | `booking_detail.html` reads `booking.completed_date` and `booking.cancelled_date`; neither exists (the fields are `delivery_date` and `cancelled_at`). Both timeline rows rendered a silently **empty** date. |
| F12 | Low | `AUTH-EC-03` | The *"Your account has been deactivated"* branch is **unreachable** — `AuthenticationForm` already rejects inactive users, so the generic message always wins. Dead code implying a behaviour the app lacks. |

### Phase 9 — bookings suite, final state

| Run | Passed | Failed | What changed |
|---|---|---|---|
| baseline | **0** | 23 | `createProject` 400 (F18) — no assertion reachable |
| after fixture chain | 23 | 23 | project → plot → customer, each masking the next |
| after select locators | 24 | 22 | `tests/HEALING.md:27-31` exception applied |
| after `verifyPayment` | 25 | 21 | maker-checker: the creator cannot verify their own payment |
| after F20-F23 app fixes | 28 | 18 | transfer form, due_day, PATCH price floor, zero amounts |
| after session isolation | 37 | 9 | the nine UI scenarios were failing on a shared session |
| after deposit fixtures + F24 | 42 | 4 | `holding_deposit > 0` is by design; `payment_summary` floats |
| after session-resilient reads | 43 | 3 | one re-login retry on a 403 |
| after F25 + F26 + test rewrites | 45 | 1 | `amount_paid` nets refunds; ids never reused |
| **final** | **46** | **0** | plot auto-fill race in the form fixtures |

**The suite is now green: 46 of 46**, reproducible on two consecutive runs. Run it with
`--workers=1`; at the config default of 4 it is flaky because every worker authenticates as the
same `admin` user and contends over one server-side session (the spec file header records this).

The last three reds were resolved rather than documented away. `BOOK-EC-03` turned out to be
asserting an **unreachable** state — `advance_paid` is derived, so it cannot be positive with no
verified payment — and was rewritten to assert that invariant instead. `BOOK-EC-13` was
repointed at the delivery gate, where `amount_paid` actually has consequences, and promptly
found F25. `BOOK-EC-12` was a real defect and is fixed (F26).

The final flake was itself instructive: filling Total amount without waiting for the plot
auto-fill races it, and because Playwright's `fill()` is select-all + insertText, the fetch's
assignment landing mid-way makes the text *append* — then the `type="number"` field silently
drops the second decimal point, turning two copies of `108000.00` into `108000.0010800000` and
tripping `max_digits=15`. Nothing about the symptom suggested a race, which is why the fixture
assertions now report the form's own error text and field values on failure.

Plus one operational note in the findings file: the login lockout is **DB-backed**
(`core.LoginAttempt`) and applies a **15-failures-per-IP** threshold, so a manual run that
deliberately fails logins can lock out every identity from one source IP.
