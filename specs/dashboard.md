# Dashboard & Reports — Test Plan

> Plan for `specs/dashboard.md`. Scenario IDs are the contract Phase C test names must match.
> `DASH-HP-01..08` and `DASH-SEC-01/02` **retro-document** scenarios already automated in
> `tests/browser/dashboard.browser.spec.ts`, which shipped before this plan existed; the steps
> below are taken from those tests so the plan and the suite cannot drift.
> `DASH-HP-09` and `DASH-SEC-03` are new.

## 1. Scope & roles

The landing surface and the read-only reports hung off it: the dashboard cards and recent-
activity lists, the quick-action links, audit logs, project milestones, the sales report, the
receivables aging report, and company settings. Plus the **sidebar role-gating matrix**, which
is the single clearest statement of what each role is supposed to see.

This module is where role differences are most visible, so most of its value is in `SEC`:
the same URL renders materially different content per role, and the sidebar must agree with
what the routes actually allow.

Roles: every staff role lands here. `admin` sees everything; `management` loses DB Backup and
Company Settings; `accounts` additionally loses user management, notifications and the HR
lookups; `sales` loses every finance widget; `hr` loses finance but keeps HR. Portal customers
are redirected to `/portal/` and must never reach `/dashboard/`.

## 2. Preconditions & fixtures

Read-mostly: `populate_db` data is sufficient, with one exception — the revenue assertion needs
at least one **verified** payment to be meaningful.

| Fixture | Needed by | Shape |
|---|---|---|
| `F-DASH-MONEY` | DASH-HP-01 | At least one verified payment, so *collected* is non-zero |
| `F-DASH-AGED` | DASH-HP-07 | At least one installment past its due date |
| seeded roles | DASH-SEC-01/02 | `qa_management`, `qa_accounts`, `qa_sales`, `qa_hr`, plus `admin` |

URLs exercised (relative to `http://127.0.0.1:8000`):

| Path | View | Permission |
|---|---|---|
| `/dashboard/` | `dashboard_view` | authenticated staff; portal customers redirected to `/portal/` |
| `/audit-logs/` | `audit_logs_view` | management+ |
| `/projects/milestones/` | milestones list | management+ (project_manager/contractor read) |
| `/reports/sales/` | sales report | finance tier |
| `/reports/receivables/` | receivables aging | finance tier |
| `/settings/company/` | company settings | admin tier |
| `/finance/trial-balance/` | trial balance | `finance_or_above` — see `FIN-HP-08` |

| Role | Expected access |
|---|---|
| admin, super_admin | all of the above |
| management | all except company settings and DB backup |
| accounts | reports + payroll; not users/notifications/HR lookups |
| sales | dashboard, customers, properties, bookings, leads, agents, milestones only |
| hr | dashboard, HR, and the read-only business lists; no finance |
| portal customer | `/portal/` only |

## 3. Scenario catalog

### HP — happy path

#### DASH-HP-01 — The revenue card equals *collected*, i.e. verified payments
- **Preconditions:** `F-DASH-MONEY`; logged in as `admin`.
- **Steps:** GET `/dashboard/`; read the **Total Revenue** card's target value; compare against the total of **verified** payments.
- **Expected result:** the card equals `get_financial_metrics(...).collected` — the sum of **verified payments** (`core/views.py:206-212`), and the **Total Customers** and **Active Projects** cards render.
- **Evidence on failure:** the card including pending or rejected payments, or being driven by `Booking.advance_paid`. **Note for the executor:** the live test `DASH-HP-01` asserts equality with Σ `Booking.advance_paid`. That is a *stale* assertion — it passes only because `advance_paid` is itself recomputed from verified payments, so the two agree whenever every payment belongs to a booking. Record which quantity the card actually matches; if they ever diverge, the collected figure is the correct one and the test is wrong, not the view.

#### DASH-HP-02 — Quick-action links reach their create pages
- **Preconditions:** logged in as `admin`.
- **Steps:** From `/dashboard/` click each of **New Customer**, **New Booking**, **Record Payment**, **Add Plot**, returning to the dashboard between each.
- **Expected result:** they land on `/customers/create/`, `/bookings/create/`, `/payments/create/` and `/properties/plot/create/` respectively. (The empty-state variants `+ New Booking` / `+ Record Payment` point at the same pages.)
- **Evidence on failure:** a dead link, or one landing on a list instead of a form.

#### DASH-HP-03 — Recent bookings and payments lists render
- **Preconditions:** `populate_db` data; logged in as `admin`.
- **Steps:** GET `/dashboard/`.
- **Expected result:** headings **Recent Bookings** and **Recent Payments** are both visible, each with rows or an explicit empty state.
- **Evidence on failure:** a card present with neither rows nor an empty state (a silently failing query).

#### DASH-HP-04 — Audit logs render with their filter
- **Preconditions:** logged in as `qa_management`.
- **Steps:** GET `/audit-logs/`.
- **Expected result:** heading **Audit Logs**; an **IP Address** column; a **Filter** button. Recent actions from earlier phases appear.
- **Evidence on failure:** no IP column (it is PII and its visibility is role-gated — see `CORE-SEC-*`); the filter 500ing.

#### DASH-HP-05 — Project milestones render
- **Preconditions:** logged in as `qa_management`.
- **Steps:** GET `/projects/milestones/`.
- **Expected result:** heading **Project Milestones**, a **Milestones** table, and an **Add Milestone** link. Progress bars reflect `completion_percent`.
- **Evidence on failure:** the add link visible to a read-only role (project_manager/contractor).

#### DASH-HP-06 — The sales report renders with a print button
- **Preconditions:** logged in as `qa_accounts`.
- **Steps:** GET `/reports/sales/`.
- **Expected result:** a **Total Sales Value** figure and a Print control; the print stylesheet hides the sidebar and chrome when printing.
- **Evidence on failure:** the print view carrying the navigation; totals not tying to the underlying bookings.

#### DASH-HP-07 — The receivables aging report renders
- **Preconditions:** `F-DASH-AGED`; logged in as `qa_accounts`.
- **Steps:** GET `/reports/receivables/`.
- **Expected result:** **Total Receivables** and the aging buckets including **Overdue (30+ days)**. **Record what the buckets actually contain**: the report keys on `Installment.status == 'overdue'`, and no production code path ever sets that status — every `refresh_statuses()` pass converts it back to `pending`. So a bucket reading zero while genuinely overdue installments exist is the expected-but-wrong behaviour, and must be recorded as a finding rather than a pass.
- **Evidence on failure:** buckets populated only by seed data that set `status='overdue'` directly.

#### DASH-HP-08 — The company settings form renders
- **Preconditions:** logged in as `admin`.
- **Steps:** GET `/settings/company/`.
- **Expected result:** the settings form renders with current values and saves.
- **Evidence on failure:** reachable by `management` (it is admin-tier — see DASH-SEC-01).

#### DASH-HP-09 — Finance-only sidebar entries appear for the finance tier *(new)*
- **Preconditions:** `qa_accounts`, then `qa_sales`.
- **Steps:** For each, GET `/dashboard/` and inspect the sidebar for **Trial Balance**, **Plan Templates** and **Installment Plans**.
- **Expected result:** all three are present for `qa_accounts` (gated on `can_view_payments`) and absent for `qa_sales`. Each link resolves to a page that role can actually open — the sidebar and the route gate must agree.
- **Evidence on failure:** a link rendered that then redirects to `/dashboard/` with a permission message, or a page reachable with no link to it. These three are the newest finance pages and are the most likely to have been missed in the sidebar gating.

### SEC — negative & security

#### DASH-SEC-01 — The sidebar matrix matches the role
- **Preconditions:** `admin`, `qa_management`, `qa_accounts`, `qa_sales`, `qa_hr`.
- **Steps:** For each identity GET `/dashboard/` and read the `<nav>` region, asserting the visible set and the hidden set below.
- **Expected result:**

  | Role | Must be visible | Must be hidden |
  |---|---|---|
  | admin | Dashboard, Customers, Properties, Bookings, Payments, Expenses, Leads, Agents, Receivables, Sales Report, Milestones, Ledger, HR Overview, Departments, Manage Users, Notifications, DB Backup, Company Settings, Preferences | — |
  | management | Dashboard, Payments, Expenses, Leads, Receivables, Sales Report, Milestones, HR Overview, Departments, Manage Users, Notifications, Preferences | DB Backup, Company Settings |
  | accounts | Dashboard, Payments, Expenses, Leads, Receivables, Sales Report, Milestones, HR Overview, Payroll, Preferences | Manage Users, Notifications, DB Backup, Company Settings, Departments, Designations, Salary Components |
  | sales | Dashboard, Customers, Properties, Bookings, Leads, Agents, Milestones, Preferences | Payments, Expenses, Receivables, Sales Report, HR Overview, Manage Users, Notifications, DB Backup, Company Settings |
  | hr | Dashboard, Customers, Properties, Bookings, Agents, Milestones, HR Overview, Departments, Payroll, Preferences | Payments, Expenses, Leads, Receivables, Sales Report, Manage Users, Notifications, DB Backup, Company Settings |

- **Evidence on failure:** any hidden item appearing. Treat the sidebar as a *hint*, not a control: a hidden item whose URL still works is a far worse defect, covered by each module's own SEC scenarios.

#### DASH-SEC-02 — The sales dashboard hides every finance widget
- **Preconditions:** logged in as `qa_sales`.
- **Steps:** GET `/dashboard/`.
- **Expected result:** **Recent Bookings** renders, but **Recent Payments**, **Total Revenue** and **This Month** are entirely absent (count 0, not merely blank) — every `can_view_payments`-gated block is omitted.
- **Evidence on failure:** a revenue figure rendered as `Rs. 0` instead of being omitted; any payment amount reaching a sales user's dashboard.

#### DASH-SEC-03 — A revoked capability removes the sidebar item *and* blocks the route *(new)*
- **Preconditions:** `PERM-HP-03` has revoked a capability (e.g. `installments.view`) from `qa_accounts`.
- **Steps:** As `qa_accounts` GET `/dashboard/` and check the sidebar; then navigate directly to the governed URL.
- **Expected result:** the item is gone from the sidebar **and** the URL redirects to `/dashboard/` with a permission message. Both layers read the same effective capability set.
- **Evidence on failure:** the sidebar updating but the route still open (or the reverse). This is the integration point between the capability system and the sidebar, and nothing else tests it.

## 4. Data isolation rules

- Read-only except `DASH-HP-08`, which saves company settings — note the original values and
  restore them.
- `DASH-SEC-03` depends on a `PERM-*` override. Because the permissions module runs **last**,
  run `DASH-SEC-03` as part of that phase, not with the rest of this plan, and reset the
  override immediately afterwards.
- `DASH-HP-01` reads live totals; record the figure and the comparison basis in the ledger
  rather than asserting a fixed number — any later phase that verifies a payment changes it.

## 5. Coverage checklist (for the master map)

```
DASH-HP-01 — The revenue card equals collected, i.e. verified payments
DASH-HP-02 — Quick-action links reach their create pages
DASH-HP-03 — Recent bookings and payments lists render
DASH-HP-04 — Audit logs render with their filter
DASH-HP-05 — Project milestones render
DASH-HP-06 — The sales report renders with a print button
DASH-HP-07 — The receivables aging report renders
DASH-HP-08 — The company settings form renders
DASH-HP-09 — Finance-only sidebar entries appear for the finance tier
DASH-SEC-01 — The sidebar matrix matches the role
DASH-SEC-02 — The sales dashboard hides every finance widget
DASH-SEC-03 — A revoked capability removes the sidebar item and blocks the route
```

12 scenarios: 9 HP, 3 SEC. (10 retro-documented from the live suite, 2 new.)
