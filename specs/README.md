# Specs — Test Plan Index

One test plan per module, each produced from the corresponding `docs/qa/<app>_analysis.md`.

## Scenario-ID convention (the contract for Phase C)

`<APP>-<CATEGORY>-<NN>` where `<CATEGORY>` ∈ `HP` (happy path), `EC` (edge/boundary),
`SEC` (negative & security), `API` (API contract), `A11Y` (accessibility, frontend only).
Phase C test titles must match the scenario ID so tests stay in sync with the plan.

App prefixes: `CORE, CUS, PROP, BOOK, PAY, FIN, EXP, HR, NOTIF, AI, API, FE, INST, PERM,
AUTH, DASH, LEAD, AGT`.

**Closed legacy sub-namespaces** — `CUS-DEL-01/02` and `PAY-BR-{HP,EC,SEC,INT}-NN` are live
Playwright titles that predate the contract. Do not renumber them and do not reuse those
numbers.

## Plans

| Module | Plan | Scenarios | Notes |
|---|---|---|---|
| core | `core.md` | 35 | auth, dashboard revenue, users, backup, privilege-escalation + IDOR repros |
| customers | `customers.md` | 35 | CNIC/phone validation divergence, IDOR, PII exposure |
| properties | `properties.md` | 58 | plot status machine, charge-field gaps, XSS, API delete guards, **CSV plot import** |
| bookings | `bookings.md` | 47 | lifecycle, reopen conflict, price guards, **closed-project filter** |
| payments | `payments.md` | 55 | money-flow invariants, races, receipt exposure, **amendment + bounced edit** |
| finance | `finance.md` | 44 | ledger idempotency, approval bypass, API read-open, **trial balance** |
| expenses | `expenses.md` | 32 | GET-mutation CSRF, upload XSS, media exposure |
| hr | `hr.md` | 47 | payroll/ledger, API read-open, **reporting manager, documents, salary components** |
| notifications | `notifications.md` | 27 | send triggers, normalization, 500 on filter, smishing/injection |
| ai | `ai.md` | 44 | DeepSeek gating, prompt injection, stored DOM-XSS, IDOR |
| api | `api.md` | 35 | auth handshake, privilege escalation, role×method permission matrix |
| frontend | `frontend.md` | 38 | XSS sinks, CSRF coverage, money rendering, a11y, **wheel guard** |
| installments | `installments.md` | 51 | plan + row CRUD, booking picker, templates, restructure, API guards |
| permissions | `permissions.md` | 15 | grant/revoke/inherit, the four refused targets, escalation |
| auth | `auth.md` | 15 | login, lockout, password reset, profile, session fixation |
| dashboard | `dashboard.md` | 12 | revenue card, reports, the sidebar role-gating matrix |
| leads | `leads.md` | 16 | capture, status walk, convert-to-customer, CRM role split |
| agents | `agents.md` | 10 | agent CRUD, commission earned/paid/balance |

**616 scenarios.** The last six plans were added 2026-12-07: `installments` and `permissions`
for features that existed in no plan, and `auth`/`dashboard`/`leads`/`agents` to document
namespaces whose Playwright suites shipped without a spec.

`_plan-template.md` — the required plan structure (preconditions, happy path, edge cases,
negative/security, API contract, data isolation, evidence-on-failure).

`MANUAL_RUN.md` / `MANUAL_RESULTS.md` — the run sheet and results ledger for executing these
plans by hand in a browser.

`accounting-module.md` is **not a test plan** — it is a design/decisions document for the
double-entry ledger and is deliberately absent from the table above.
