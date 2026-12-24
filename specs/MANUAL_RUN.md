# Manual Execution Run Sheet

> How to execute the 616 scenarios in `specs/*.md` by hand in a browser.
> The plans say *what* to test; this says *in what order, as whom, against what data*.
> Results go in `specs/MANUAL_RESULTS.md`, which is a resumable ledger — this is a
> multi-session job and the phases below are independently restartable.

## Before any browser-driven run: outbound providers

A dev server no longer sends (finding F29) — `settings._provider_enabled` refuses while
`DEBUG` is on. Start the server normally and nothing reaches a customer:

```powershell
$env:DJANGO_DEBUG='True'; python manage.py runserver 127.0.0.1:8000 --noreload
```

Do **not** set `ALLOW_OUTBOUND_IN_DEBUG` for a test run. It exists only for deliberately
exercising a live provider, and the `.env` in this checkout carries production WhatsApp,
SendPK and SMTP credentials. The first full Playwright sweep done without this guard sent 278
real WhatsApp messages.


## 0. Non-negotiables

- **`DJANGO_DEBUG=True` throughout.** Without it `SECURE_SSL_REDIRECT` 301s every plain-HTTP
  request and nothing works.
- **Never execute against production.** Production runs `f6243b5` and carries live business
  data. Everything here runs against a local scratch SQLite file on `127.0.0.1:8000`.
- **Never fix application code mid-run.** Record the defect and carry on
  (`tests/CONVENTIONS.md`). A fix applied halfway invalidates every result before it.
- **Record what actually happened**, including for a pass. "Pass" with no observed value is
  not evidence; several scenarios (`DASH-HP-01`, `DASH-HP-07`, `PROP-SEC-14`, `PAY-SEC-12`,
  `HR-SEC-08/10`, `BOOK-SEC-10`) exist precisely to *record* behaviour that may be wrong even
  when nothing errors.

## 1. Build the scratch database

```powershell
# 1. Snapshot the working dev DB. The SQLite path is hardcoded (settings.py), so the scratch
#    DB has to occupy db.sqlite3 — which means the real one must be put somewhere safe first.
Copy-Item db.sqlite3 db.pre-manual.sqlite3

# 2. Schema + data
python manage.py migrate
python manage.py populate_db        # idempotent; 50+ rows in every business table
python manage.py seed_finance       # offices + expense categories
python manage.py seed_hr            # departments, designations, salary components
python tests/fixtures/seed_roles.py # QA role users (extended — see §2)

# 3. Build the fixtures in §3, then freeze the baseline
Copy-Item db.sqlite3 db.manual-base.sqlite3
```

Serve it with `DJANGO_DEBUG=True python manage.py runserver` on port 8000.

### ⚠️ Snapshots must checkpoint the WAL first — a plain copy loses recent writes

`settings.py` sets `journal_mode=WAL`, so committed rows can still be sitting in
`db.sqlite3-wal` rather than in `db.sqlite3`. **`Copy-Item db.sqlite3 …` therefore produces a
snapshot that is silently missing the newest commits.** This cost a fixture rebuild during the
first run: `db.manual-base.sqlite3` was copied right after the Phase 0 build and captured the
role users but *none* of the QAF projects, plans or payments, so the first "restore" between
phases quietly rolled the fixtures away.

Before every snapshot, run `PRAGMA wal_checkpoint(TRUNCATE)` (and copy the `-wal`/`-shm`
sidecars if any remain). The helper used for this run does both:

```
python dbsnap.py save manual-base      # checkpoint, copy, then print row counts to prove it
python dbsnap.py load manual-base      # remove sidecars, copy back, checkpoint
```

It prints `properties_project` / `payments_payment` / `bookings_installment` counts after
every operation — always confirm those against what you expect rather than trusting the copy.
Stop the dev server before restoring: an open connection will keep writing to the old WAL.

"Restore" anywhere below means exactly that `load` operation. `db.*.sqlite3` snapshots are
existing house practice and are gitignored.

## 2. Identity roster

`tests/fixtures/seed_roles.py` ships five identities: `qa_management`, `qa_accounts`,
`qa_sales`, `qa_hr` and `qa_customer` (a portal customer with **no** `UserProfile`).
`populate_db` adds `admin` (Django superuser) and `sales_seed`.

**That is not enough.** Of `UserProfile.ROLE_CHOICES`, `super_admin`, `admin`,
`project_manager`, `contractor` and `staff` are unseeded — and three of the newest features
are super_admin-only.

> **The `admin` superuser is not a substitute for a `super_admin`-role user.**
> `request_allows` returns `True` for any `is_superuser` *before* any role or capability
> lookup, so every denial asserted against `admin` passes vacuously. And
> `user_permissions_view` explicitly refuses a Django superuser as a *target*.
> Running `PAY-SEC-09..11` or any `PERM-*` as `admin` proves nothing.

Extend the seed with eight identities (`is_staff=True`, `is_superuser=False`, password
`admin123`):

| Username | Role | Needed by |
|---|---|---|
| `qa_super` | `super_admin` | `PAY-HP-09/10`, `PAY-EC-15..18`, every `PERM-*` (as actor) |
| `qa_super2` | `super_admin` | `PERM-SEC-02` (target: another super_admin) |
| `qa_admin` | `admin` | `PAY-SEC-09`, `PAY-HP-11/12`, `PERM-SEC-05` — the role-admin contrast |
| `qa_target` | `sales` | `PERM-HP-02/03/04`, `PERM-EC-01..03` (standard edit target) |
| `qa_staff` | `staff` | sparsest default set; `DASH-SEC-01` |
| `qa_pm` | `project_manager` | `BOOK-SEC-10`, `PROP-SEC-12`, `DASH-SEC-01` |
| `qa_contractor` | `contractor` | `BOOK-SEC-10`, `DASH-SEC-01` |
| `qa_noprofile` | *(UserProfile deleted)* | `PERM-SEC-04` — `qa_customer` also lacks a profile but is a portal customer, which confounds the message |

Also needed: one or two **throwaway** staff users for `AUTH-EC-03/04/08`, which deactivate an
account and trip the 5-attempt / 15-minute lockout. Never trip it on an identity another phase
depends on.

## 3. Fixtures the seeds do not produce

Build these once in Phase 0, before snapshotting.

| Id | Shape | Needed by |
|---|---|---|
| `F-PLAN-CLEAN` | A plan with no verified payments | `INST-HP-01..05`, `INST-EC-01/02`, `INST-API-06` |
| `F-PLAN-PAID` | Plan whose row #1 is fully paid | `INST-EC-03..05`, `INST-SEC-01/02`, `INST-API-03/05` |
| `F-PLAN-PART` | Row #1 fully paid, row #2 **partly** paid, rest untouched | `INST-HP-11..13`, `INST-EC-13..17`, `INST-SEC-10..13` |
| `F-TPL-*` | Templates: free, in-use, foreign-project, inactive, 100%-down-payment | `INST-HP-08..10`, `INST-EC-08..12`, `INST-SEC-05/06/08`, `INST-API-08` |
| `F-PAY-POSTED` | Verified + posted payment with a live receipt | `PAY-HP-09/10`, `PAY-EC-15..18`, `PAY-SEC-09..11` |
| `F-PAY-BOUNCED-CLEAN` | Bounced, **never** posted | `PAY-HP-11/12`, `PAY-EC-19/20`, `PAY-SEC-14` |
| `F-PAY-BOUNCED-REVERSED` | Verified → posted → bounced, so voucher and reversal cancel | `PAY-EC-21`, `PAY-SEC-13` |
| `F-PROJ-CLOSED` | A `completed` project that still has `available` plots | `BOOK-EC-14/15`, `BOOK-SEC-09`, `BOOK-API-09` |
| `F-HR-SLIPS` | One **paid** salary slip and one **approved** slip | `HR-SEC-09/10` |
| `F-HR-MGR` | Two employees, one managing the other | `HR-HP-07/08`, `HR-EC-11..13` |
| CSV files | `valid-3row`, `bad-header`, `dupe`, `non-numeric`, `oversize` (2001 rows), plus a non-CSV | `PROP-HP-11..13`, `PROP-EC-16..20` |
| Upload files | A small PDF, an `.exe`, an `.svg`, an 11 MB blob, a zero-byte file | `HR-HP-09/10`, `HR-EC-14..16` |
| `F-LEDGER-UNBALANCED` | A deliberately out-of-balance ledger | `FIN-SEC-07/08` |

`F-LEDGER-UNBALANCED` **cannot be built through the UI** — model validation refuses an
unbalanced voucher on every normal path. It needs a scripted direct write against the scratch
DB. Build it last, verify with `manage.py finance_integrity_check`, and **restore immediately
after** `FIN-SEC-07/08`: leaving it in place would make every later finance scenario read as
broken.

### 3b. The built baseline — `db.manual-base.sqlite3`

Built 2026-12-07 on top of the existing dev data rather than a bare `populate_db`. **Why:**
the dev DB already carries 67 posted vouchers and a balanced ledger, which the trial-balance
and amendment scenarios need. `populate_db` creates payments and bookings through the ORM
without posting vouchers, so layering it on would add rows the ledger knows nothing about and
make every finance scenario read as broken. `seed_finance`, `seed_hr` and the extended
`seed_roles.py` were applied; `populate_db` was deliberately **not**.

All fixture objects are prefixed `QAF`. Pks are stable for the life of this baseline:

| Fixture | Identity in the DB |
|---|---|
| `F-PROJ-CLOSED` | project pk **1046** "QAF Closed Estate" (`completed`) with plots `QAF-CLOSED-1` pk 840 and `QAF-CLOSED-2` pk 841, both still `available` |
| Bookable P1 / P2 | project pk **1047** "QAF Alpha Gardens" / pk **1048** "QAF Beta Heights"; free plots `QAF-A-FREE` pk 842 and `QAF-B-FREE` pk 843 |
| `F-TPL-FREE` | template pk **56** "QAF Free 24M" (P1, active, unused) |
| `F-TPL-INUSE` | template pk **57** "QAF InUse 12M" — wired to plan pk 246, `plans_using=1` |
| `F-TPL-FOREIGN` | template pk **58** "QAF Foreign 18M" (P2) |
| `F-TPL-INACTIVE` | template pk **59** "QAF Retired 6M" (`is_active=False`) |
| `F-TPL-FULL` | template pk **60** "QAF Full Payment" (100% down payment) |
| `F-PLAN-CLEAN` | plan pk **246**, booking `BKG-00013`, 4 rows, verified `0.00` |
| `F-PLAN-PAID` | plan pk **247**, booking `BKG-00014`; row #1 pk 382 `300000.00` fully paid |
| `F-PLAN-PART` | plan pk **248**, booking `BKG-00015`; row #1 pk 386 paid in full, **row #2 pk 387 amount 300000.00 with only 120000 verified**; booking advance `420000.00`, remaining `780000.00` |
| `F-PAY-POSTED` | `PAY-00024` pk **393**, `250000.00`, verified, voucher `CR-00012` posted, receipt `RCP-FY25-26/00004`, booking `BKG-00016`; `_has_live_ledger_exposure()` **True** |
| `F-PAY-BOUNCED-CLEAN` | `PAY-00025` pk **394**, bounced, **0 vouchers**; ever-posted **False**, live exposure **False** |
| `F-PAY-BOUNCED-REVERSED` | `PAY-00026` pk **395**, bounced after posting; vouchers `CR-00013` (Payment) **and** `CP-00005` (PaymentReversal), both posted; ever-posted **True**, live exposure **False** |
| `F-HR-MGR` | manager `EMP-00004` pk 135 (1 direct report) ← report `EMP-00005` pk 136 |
| `F-HR-SLIPS` | slip pk **1** `paid` (1 item); slip pk **400** `approved` (2 items) |

`F-PAY-BOUNCED-CLEAN` and `F-PAY-BOUNCED-REVERSED` are the two states the whole
bounced-edit feature turns on, and the build confirms they really differ: both report
`_has_live_ledger_exposure() == False` (so both reach the ordinary-edit branch) while only the
second reports `_posted_receipt_exists() == True` (so only the second must lose its
return-to-pending checkbox). Use them in exactly that pairing for `PAY-EC-21` and
`PAY-SEC-13`.

**Ledger state at baseline:** 73 posted vouchers, total debit == total credit ==
`2,947,923.70`, zero unbalanced vouchers. `finance_integrity_check` reports the four
**pre-existing** issues already present before this work (`PAY-00014..17` pending with no
reversal; Customer Advances mismatch `52,074.66`; `BKG-00012` debit balance `1,500.00`) — the
mismatch figure is byte-identical before and after the fixture build, so the fixtures
introduced nothing. Treat those four as the known baseline, not as findings.

### 3c. File fixtures

Generated outside the repo so the working-tree diff stays text-only and small
(`qaf-oversize.pdf` alone is 11 MB). Regenerate them anywhere with the script at
`scratchpad/build_fixtures.py`'s sibling block, or by hand:

| File | Size | Used by |
|---|---|---|
| `valid-3row.csv` | 553 B | `PROP-HP-12/13` |
| `bad-header.csv` | 319 B | `PROP-EC-16` (`plot_number` renamed `plot_no`) |
| `header-whitespace-case.csv` | 328 B | `PROP-EC-16` (` Plot_Number ` must still be accepted) |
| `dupe-existing.csv` | 453 B | `PROP-EC-17` (repeats `QAF-A-FREE`) |
| `dupe-infile.csv` | 441 B | `PROP-EC-17` (two identical rows in one file) |
| `non-numeric.csv` | 443 B | `PROP-EC-18` (`five` as size, `not-a-price` as price) |
| `oversize-2001.csv` | 244 KB | `PROP-EC-19` (2001 data rows) |
| `not-a-csv.txt`, `empty.csv` | 18 B, 0 B | `PROP-EC-19` (extension + empty-file guards) |
| `qaf-doc.pdf` | 193 B | `HR-HP-09/10` |
| `qaf-evil.exe`, `qaf-evil.svg` | 130 B, 71 B | `HR-EC-14` |
| `qaf-zero.pdf` | 0 B | `HR-EC-16` |
| `qaf-oversize.pdf` | 11.0 MB | `HR-EC-15` |

## 4. Phase order

Three constraints drive the sequence:

1. **Finance before payments.** A payment amendment reverses and reposts vouchers, which
   invalidates any trial-balance figure recorded earlier.
2. **Templates before plans.** The booking-picker scenarios need a template to exist.
3. **Permissions last.** `PERM-*` mutates the authorization state that every other phase's
   role assertions depend on.

Within each phase, **run the SEC scenarios first**: they assert that nothing happens, so they
need the fixture pristine and they do not consume it.

| Phase | Primary identity | Scenarios | DB action |
|---|---|---|---|
| **0** | — | Seed, build §3 fixtures | → snapshot `db.manual-base` |
| **1** | `qa_management` | `FE-HP-09`, `FE-EC-10/11`; `DASH-*` (12); `FIN-HP-08..10`, `FIN-EC-13..16`, `FIN-SEC-07..09` | restore after `FIN-SEC-08` (unbalanced fixture) |
| **1b** | throwaway users | `AUTH-*` (15) — fresh browser context per scenario | none |
| **2** | `qa_hr` (+`qa_sales`, `qa_accounts` for gates) | `HR-SEC-06..10` first, then `HR-HP-07..12`, `HR-EC-11..18`. Put `HR-EC-13` (delete a manager) and `HR-HP-12` (delete a component) last | none |
| **3** | `qa_management` (+`qa_sales` for the gate) | `PROP-SEC-12..14`, then `PROP-HP-11..13`, `PROP-EC-16..20`. **Destructive** — `PROP-HP-13` creates real plots | restore after |
| **4a** | `qa_accounts` (+`qa_management` for delete) | `INST-SEC-08/09`, `INST-EC-09..12`, `INST-HP-08..10` | → snapshot `db.manual-tpl` |
| **4b** | `qa_accounts` | `INST-SEC-01..04`, `INST-EC-01..05`, `INST-HP-01..05` | none |
| **4c** | `qa_sales` (+`qa_customer` for `INST-SEC-07`) | `INST-SEC-05..07`, `INST-EC-06..08`, `INST-HP-06/07`. **Creates bookings** | restore to `db.manual-tpl` |
| **4d** | `qa_management` (+`qa_accounts` for apply-template) | `INST-SEC-10..13`, `INST-EC-13..17`, `INST-HP-11..13`. **One-way** — rewrites schedules | restore to `db.manual-tpl` |
| **5** | `qa_sales` (+`qa_pm`, `qa_contractor`, `qa_customer` for `BOOK-SEC-10`) | `BOOK-SEC-09/10`, `BOOK-EC-14..16`, `BOOK-HP-12`, `BOOK-API-09`. Flips a project's status mid-phase | restore after |
| **6** | `qa_admin`, `qa_management`, `qa_accounts` for denials; then `qa_super` | `PAY-SEC-09..14` **first**, then `PAY-HP-09/10` + `PAY-EC-15..18` (ledger reversal — one-way), then `PAY-HP-11/12` + `PAY-EC-19..21`. **Most destructive phase** | restore **before and after** |
| **7** | `qa_super` | `PERM-SEC-01..05` first, then `PERM-HP-01..04`, `PERM-EC-01..05`, `PERM-SEC-06`, `DASH-SEC-03`. **Must be last** | restore after |
| **8** | `qa_accounts` | `INST-API-01..08` — drive `fetch()` from an authenticated page with the CSRF token | restore after |
| **9** | per module | The 430 pre-existing scenarios, module by module in `specs/` order | snapshot per module |

Phases 1-8 cover the **160** scenarios nothing previously verified — the 133 written for the
fifteen 2026-12 features plus `AUTH-*` and the `DASH-*` set — so the highest-value findings
land first. `LEAD-*` and `AGT-*` are already automated and run in phase 9 with the other
pre-existing modules, so phase 9 covers **456**, not 430.

This ordering needs roughly **15 logins** across phases 1-8, versus ~190 if the scenarios were
run in ID order.

### What the first run (2026-12-07) learned about method

Worth reading before repeating this:

- **Drive the stack, not the browser, unless the assertion is about the DOM.** Only four
  scenarios genuinely needed a browser — the wheel guard (`FE-HP-09`, `FE-EC-10/11`) and the
  JS picker (`INST-HP-06`, `INST-EC-06`). The wheel guard *must* use a real
  `page.mouse.wheel()`: a **synthetic** `WheelEvent` proves nothing, because browsers only
  increment a number input on trusted input, so a dispatched event would "pass" vacuously.
  Everything else ran as real authenticated HTTP through the full middleware → view → ORM
  stack, which is equally faithful and far faster.
- **Assert on rendered content, not raw HTML.** `DASH-SEC-02` first read as a failure because
  "Recent Payments" matched an HTML **comment** while the block itself was correctly omitted.
- **Read form errors from the response body.** `response.context['form']` came back empty in
  several cases; the `class="form-error"` divs carry the real messages. **Non-field** errors
  may not render at all — that turned out to be finding **F14**.
- **Suspect the fixture before the code.** Five first-pass "failures" were my own
  preconditions: a CSV with a non-existent `phase_number` and `facing_direction=north`
  (`PROP-HP-12`), a duplicate row that differed in `block` so it was legitimately a distinct
  plot (`PROP-EC-17`), a 100%-down-payment template posted *with* an advance (`INST-EC-08`),
  a `cheque` payment method with no cheque fields (`PAY-HP-11`), and an `ocean-blue` theme
  that is not in `THEME_CHOICES` (`AUTH-HP-05`).
- **Identity matters more than it looks.** Every Phase 8 write first returned 403 because
  `IsStaffOrAbove` makes `accounts` read-only on the API while the web routes admit them via
  `finance_or_above`.
- **Build the out-of-balance ledger by deactivating an account head, not by forging a
  voucher.** `FIN-EC-14` showed that excluding an active head holding `25,000` unbalances the
  report by exactly that amount — which exercises `FIN-SEC-07/08` through entirely supported
  data. Restore the head immediately afterwards.

## 5. Not browser-observable

Assert the browser-visible part, and leave the rest to the Django suite rather than guessing.

| Thing | What the browser can assert | Who owns the rest |
|---|---|---|
| `notify_customer`; any email / SMS / WhatsApp payload | the success banner only | `mail.outbox` + provider mocks |
| Concurrency races: double-amend, double-verify, two confirms of one `PlotImport`, simultaneous restructures | — | `TransactionTestCase`; a browser cannot interleave two transactions |
| Capability memoisation; registry↔URLconf parity | — | `core/tests_permission_overrides.py`, `core/tests_capability_parity.py` |
| Exact boundaries: 10,485,760 bytes; 2000 vs 2001 CSV rows | one clearly-over-cap rejection | Django, parametrised |
| `InstallmentReschedule.replaced_snapshot` **contents** | the audit row exists and cannot be deleted | Django field assertions |
| Excel / PDF **contents** | the download, its filename, and that export was permitted | `openpyxl` in Django |
| `_has_live_ledger_exposure()` across all payment statuses | the two states that split the edit route | one parametrised unit test |
| Building `F-LEDGER-UNBALANCED` | — | a script; validation blocks every normal path |

## 6. Recording results

For each scenario append a row to `specs/MANUAL_RESULTS.md`. For a **failure** also:

1. Capture a screenshot and the browser console.
2. Note the exact URL, the identity, and the request payload if it was injected.
3. Add an entry to `docs/qa/findings-confirmed.md` in the house shape — `### F<N> — <title>`
   with **Status** (`CONFIRMED (live)` or `CODE-CONFIRMED`), **Proof**, **Root cause**
   (`file:line`), **Severity**.
4. Do **not** fix it. Record and continue.

## 7. Teardown

```powershell
Copy-Item db.pre-manual.sqlite3 db.sqlite3   # restore the real dev data
```

Then confirm `git status` shows only `specs/*`, `TEST_PLAN.md` and
`tests/fixtures/seed_roles.py` — **no application code**, and no commit, push or deploy.
