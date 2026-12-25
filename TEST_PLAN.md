# Samana Builders ERP — Master Test Plan (Playwright E2E)

> Generated 2026-09-13 by the QA agent. This supersedes the earlier stub plan.
> Source of truth for scenario detail = `specs/<app>.md`; static code findings =
> `docs/qa/<app>_analysis.md` + `docs/qa/README.md` (risk register).
> Every scenario has a stable ID (`<APP>-<CAT>-<NN>`) that Phase C test names must match.

## 1. Scope & approach

Browser E2E against the local Django dev server (`http://127.0.0.1:8000`, `DJANGO_DEBUG=True`,
system Chrome via Playwright `channel:'chrome'`). Plans are written from static code analysis
(models/views/serializers/forms/templates/JS) and are biased toward the money/status flows and
the authorization/IDOR/XSS/CSRF findings — not just happy paths. Highest-severity scenarios get
precise reproduction steps so Phase D can confirm or refute each suspected defect against the
live app.

## 2. Coverage map

> Revised 2026-12-07. Six modules added (`installments`, `permissions`, `auth`, `dashboard`,
> `leads`, `agents`) and six extended, to cover the fifteen features shipped in the 2026-12
> batches and to give the four orphan namespaces (`AUTH-`, `DASH-`, `LEAD-`, `AGT-`) the spec
> files their live Playwright suites never had. Counts below are generated from the spec files,
> not maintained by hand.

| Module | Scenarios Planned | Edge Cases (EC) | Negative/Security | Auth Required | Spec | Test File (Phase C) | Status |
|---|---|---|---|---|---|---|---|
| core | 35 | 8 | 12 | Yes | `specs/core.md` | `tests/core/core.spec.ts` | Planned |
| customers | 35 | 8 | 10 | Yes | `specs/customers.md` | `tests/customers/customers.spec.ts` | Planned |
| properties | 58 | 20 | 14 | Yes | `specs/properties.md` | `tests/properties/properties.spec.ts` | Planned |
| bookings | 47 | 16 | 10 | Yes | `specs/bookings.md` | `tests/bookings/bookings.spec.ts` | Planned |
| payments | 55 | 21 | 14 | Yes | `specs/payments.md` | `tests/payments/payments.spec.ts` | Planned |
| finance | 44 | 16 | 9 | Yes | `specs/finance.md` | `tests/finance/finance.spec.ts` | Planned |
| expenses | 32 | 12 | 10 | Yes | `specs/expenses.md` | `tests/expenses/expenses.spec.ts` | Planned |
| hr | 47 | 18 | 10 | Yes | `specs/hr.md` | `tests/hr/hr.spec.ts` | Planned |
| notifications | 27 | 9 | 8 | Yes | `specs/notifications.md` | `tests/notifications/notifications.spec.ts` | Planned |
| ai | 44 | 14 | 14 | Yes | `specs/ai.md` | `tests/ai/ai.spec.ts` | Planned |
| api | 35 | 6 | 14 | Mixed¹ | `specs/api.md` | `tests/api/api.spec.ts` | Planned |
| frontend | 38 | 11 | 11 + 7 a11y | Mixed² | `specs/frontend.md` | `tests/frontend/frontend.spec.ts` | Planned |
| installments | 51 | 17 | 13 | Yes | `specs/installments.md` | *(none yet)* | Planned |
| permissions | 15 | 5 | 6 | Yes | `specs/permissions.md` | *(none yet)* | Planned |
| auth | 15 | 8 | 2 | Mixed³ | `specs/auth.md` | `tests/browser/auth.browser.spec.ts` | Automated⁴ |
| dashboard | 12 | 0 | 3 | Yes | `specs/dashboard.md` | `tests/browser/dashboard.browser.spec.ts` | Automated⁴ |
| leads | 16 | 4 | 3 | Yes | `specs/leads.md` | `tests/browser/leads.browser.spec.ts` | Automated⁴ |
| agents | 10 | 3 | 2 | Yes | `specs/agents.md` | `tests/browser/agents.browser.spec.ts` | Automated⁴ |
| **Total** | **616** | **196** | **155 + 7 a11y** | | | | |

¹ `api`: one public endpoint (`/api/plots/list/`); everything else authenticated.
² `frontend`: corporate landing/lead form are public; ERP pages authenticated.
³ `auth`: login and the two password-reset pages are public; profile is authenticated.
⁴ **Automated** means a Playwright suite already asserts most of these IDs; the spec was
written *after* the tests to close the documentation gap, so the plan follows the test rather
than the reverse. Newly added IDs in those four files (`AUTH-EC-08`, `AUTH-SEC-02`,
`DASH-HP-09`, `DASH-SEC-03`, `LEAD-SEC-03`, `AGT-SEC-01/02`) have **no** test yet.

### Closed legacy sub-namespaces

`CUS-DEL-01/02` and `PAY-BR-{HP,EC,SEC,INT}-NN` are live Playwright titles that predate the
ID contract and do not follow `<APP>-<CAT>-<NN>`. They are deliberately **not** renumbered
(that would mean editing passing tests) and their numbers are **not** reused. Documented in
the §5 checklist of `specs/customers.md` and `specs/payments.md`.

### Manual execution

`specs/MANUAL_RUN.md` is the run sheet (seed recipe, identity roster, phase order, snapshot
points, and the list of assertions that are not browser-observable).
`specs/MANUAL_RESULTS.md` is the results ledger — one row per scenario, recording the actual
outcome rather than a tick.

## 3. Priority targets for Phase D reproduction

These are the suspected defects (from `docs/qa/README.md`) that the plans turn into concrete,
reproducible scenarios. Phase D will confirm/refute each with browser + API evidence.

1. **CRITICAL — vertical privilege escalation** (`CORE-SEC-01/02`, `API-SEC-01/02`):
   `role` writable via `profile_view` / `ProfileViewSet.update_profile` → any user becomes `super_admin`.
2. **CRITICAL — systemic IDOR / PII read-open** (`CUS-SEC-*`, `BOOK-SEC-*`, `HR-SEC-01`, `PAY-SEC-01`,
   `API-SEC-03…08`, `FIN-SEC-01`): `@login_required`-only views + DRF `SAFE_METHODS` open to any
   authenticated user leak CNIC/phone/address/salary/amounts/audit IPs to customer-portal users.
3. **HIGH — CSRF via GET** (`EXP-SEC-01…03`): expense approve/reject/mark-paid mutate on GET.
4. **HIGH — booking reopen conflict** (`BOOK-EC-01`): two active bookings on one re-sold plot.
5. **HIGH — money-flow bugs** (`PAY-EC-01/02/03`, `BOOK-EC-02/03`): reverse-corruption,
   double-verify race, double-approve refund, cancel-without-verified.
6. **HIGH — stored XSS** (`AI-SEC-01`, `FE-SEC-01/02`): AI insights/history + AI HR chat.
7. **HIGH — HR API read-open + leave self-approve** (`HR-SEC-01/02`).

## 4. Data isolation & conventions (all suites)

- Unique, timestamped test data (`QA-<ts>-...` names/emails/phones); never depend on another
  test's rows. Clean up created records in `afterEach`/`afterAll` unless a fixture is meant to persist.
- Only the local dev SQLite `db.sqlite3`. No production/staging URLs anywhere.
- Never modify application code; report defects, don't patch them.
- Auth-heavy suites reuse a login via a storageState helper (`tests/helpers/auth.ts`) instead of
  logging in per test.

## 5. Evidence capture on failure

- `trace: 'on-first-retry'` + `screenshot: 'only-on-failure'` (already in `playwright.config.ts`).
- For a suspected real bug: capture screenshot + trace + console + HAR via the `playwright` MCP
  browser, and record severity + exact repro steps into `test_report.md`.

## 6. Spec index

See `specs/README.md` for the full file list and the scenario-ID convention.
