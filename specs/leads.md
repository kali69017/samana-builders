# Leads (CRM) — Test Plan

> Plan for `specs/leads.md`. Scenario IDs are the contract Phase C test names must match.
> `LEAD-HP-01..09`, `LEAD-EC-01..04` and `LEAD-SEC-01/02` **retro-document** scenarios already
> automated in `tests/browser/leads.browser.spec.ts`, which shipped before this plan existed;
> the steps below are taken from those tests so the plan and the suite cannot drift.
> `LEAD-SEC-03` is new.

## 1. Scope & roles

The CRM intake funnel: capturing a lead (from the corporate site's form or by hand), moving it
through its status walk, noting contact history on its timeline, and **converting it into a
`Customer`**. Views are in `core/views_crm.py`; the public capture path is `lead_submit` from
`templates/corporate/home.html`.

The conversion is the scenario that matters most: it creates a real `Customer` with a
`CUS-NNNNN` id, links it back to the lead, flips the lead to `converted`, and fires the
customer-welcome notification. It must be **idempotent** — a lead can only convert once.

Roles: `sales` is a first-class actor here (it is their primary screen) and may create and edit
but **not delete**. `admin`, `super_admin` and `management` have full access. `accounts` reads.
`hr` and portal customers are denied. The role tuple is `LEAD_VIEW_ROLES`
(`core/permissions.py:38`).

## 2. Preconditions & fixtures

| Fixture | Needed by | Shape |
|---|---|---|
| `F-LEAD-NEW` | most scenarios | A lead created via `POST /api/leads/` with `status='new'`, a unique name and phone |
| `F-LEAD-CONVERTED` | LEAD-EC-03 | A lead already converted, with its `converted_customer` set |
| `F-LEAD-SOURCED` | LEAD-HP-07 | A lead with a known `source` (e.g. `referral`) for the filter assertions |

Unique values: name `QA Lead <ts>`, phone `+92-300-<7 digits>`, email `qa+<ts>@example.com`,
and a freshly generated valid CNIC for each conversion (CNIC is unique on `Customer`).

URLs exercised (relative to `http://127.0.0.1:8000`):

| Path | View | Permission |
|---|---|---|
| `/leads/` | `lead_list_view` | `LEAD_VIEW_ROLES` |
| `/leads/create/` | `lead_create_view` | CRM roles incl. sales |
| `/leads/<pk>/` | `lead_detail_view` | `LEAD_VIEW_ROLES` |
| `/leads/<pk>/edit/` | `lead_edit_view` | CRM roles |
| `/leads/<pk>/status/` | `lead_status_update_view` | CRM roles, POST |
| `/leads/<pk>/note/` | add a timeline note | CRM roles, POST |
| `/leads/<pk>/convert/` | `lead_convert_view` | CRM roles |
| `/leads/<pk>/delete/` | `lead_delete_view` | management tier |
| `/` (corporate) | `lead_submit` | **public** — see `FE-*` |

| Method + path | Permission |
|---|---|
| `GET/POST /api/leads/`, `/api/lead-notes/` | `IsCRMViewer` — admin RW, management read, sales read |
| `POST /api/leads/<pk>/convert/` | CRM roles |

| Role | Expected access |
|---|---|
| super_admin, admin, management | full, including delete |
| sales | list, create, edit, status, note, convert — **not** delete |
| accounts | read |
| hr, portal customer | denied |

## 3. Scenario catalog

### HP — happy path

#### LEAD-HP-01 — Create a lead with name, email and phone
- **Preconditions:** logged in as `admin`.
- **Steps:** GET `/leads/create/`; fill **Name**, **Email**, **Phone**; click **Create**.
- **Expected result:** redirect to `/leads/`; *"Lead created successfully!"*; the row appears in the list with status **New**.
- **Evidence on failure:** the lead created with a status other than `new`; the list not refreshed.

#### LEAD-HP-02 — Phone only is enough (at least one contact field)
- **Preconditions:** logged in as `admin`.
- **Steps:** On `/leads/create/` fill **Phone** only; click **Create**.
- **Expected result:** accepted — the rule is *at least one* of email or phone, not both. Redirect to `/leads/` with the success message.
- **Evidence on failure:** name or email demanded; or a lead accepted with neither contact field (see LEAD-EC-01).

#### LEAD-HP-03 — Edit a lead
- **Preconditions:** `F-LEAD-NEW`.
- **Steps:** GET `/leads/<pk>/edit/`; change the name and phone; click **Update**.
- **Expected result:** redirect to `/leads/<pk>/` (the detail page, not the list); *"Lead updated successfully!"*; the new values shown.
- **Evidence on failure:** redirecting to the list, losing the user's place; values not persisted.

#### LEAD-HP-04 — The status walk, and the contacted flag
- **Preconditions:** `F-LEAD-NEW` showing the **New** badge.
- **Steps:** On `/leads/<pk>/` use the status `<select name="status">` + **Update Status** to walk `contacted` → `qualified` → `lost`, confirming the badge after each.
- **Expected result:** the badge reads **Contacted**, **Qualified**, **Lost** in turn; the final stored status is `lost`; and `is_contacted` is **true** — set as a side effect of passing through `contacted` and never cleared by later transitions.
- **Evidence on failure:** `is_contacted` still false after the walk (contact history lost); a badge not matching the stored status.

#### LEAD-HP-05 — Add a note to the timeline
- **Preconditions:** `F-LEAD-NEW`.
- **Steps:** On `/leads/<pk>/` type a note and click **Add Note**.
- **Expected result:** back on the detail page with the note text visible in the timeline, attributed and timestamped.
- **Evidence on failure:** the note lost on redirect; notes rendered unescaped (that XSS case is `FE-SEC-*`).

#### LEAD-HP-06 — Convert a lead into a customer
- **Preconditions:** `F-LEAD-NEW`; a fresh valid CNIC.
- **Steps:** GET `/leads/<pk>/convert/`; fill `first_name`, `last_name`, `cnic`, `city`; click **Convert to Customer**.
- **Expected result:** redirect to the **new customer's** detail page (`/customers/<pk>/`); message *"Lead converted to customer CUS-NNNNN!"*. The lead's status is `converted` and its `converted_customer` points at the new pk. The customer carries the entered names and CNIC. The customer-welcome notification is attempted and **cannot** break the transaction.
- **Evidence on failure:** a customer created but the lead not marked converted (it would convert again); a `CUS-` id not generated; a notification failure rolling back the customer.

#### LEAD-HP-07 — Filter by status and source
- **Preconditions:** `F-LEAD-SOURCED` with `status='new'`, `source='referral'`.
- **Steps:** On `/leads/` select `status=new` → **Filter**; then `status=lost` → **Filter**. Repeat with `source=referral`, then `source=agent`.
- **Expected result:** the lead is listed under the matching filter and **absent** under the non-matching one; the URL carries the filter (`?status=new`).
- **Evidence on failure:** filters ignored, or combining them producing a union rather than an intersection.

#### LEAD-HP-08 — Search by name, email and phone
- **Preconditions:** `F-LEAD-NEW` with all three fields populated.
- **Steps:** On `/leads/` search by the exact name, then the email, then the phone; then by a string matching nothing.
- **Expected result:** found by each of the three; the no-match search shows **No Leads Found** rather than an empty table or every row.
- **Evidence on failure:** a partial-match search returning the full list (an ignored filter), or 500ing.

#### LEAD-HP-09 — Delete a lead
- **Preconditions:** `F-LEAD-NEW`; logged in as `admin`.
- **Steps:** GET `/leads/<pk>/delete/`; confirm on the **Confirm Deletion** page; click **Yes, Delete**.
- **Expected result:** redirect to `/leads/`; *"Lead deleted successfully!"*; the row is gone. A **converted** lead's customer must survive the lead's deletion.
- **Evidence on failure:** deleting a converted lead cascading into the customer.

### EC — edge cases & boundaries

#### LEAD-EC-01 — Both contact fields empty is rejected
- **Preconditions:** logged in as `admin`.
- **Steps:** Submit `/leads/create/` with a name but **no** email and **no** phone.
- **Expected result:** stays on `/leads/create/` with *"Please correct the errors below."* and a field-level error; no lead created. An unreachable lead is useless to the sales team, which is why this is enforced.
- **Evidence on failure:** a contactless lead stored.

#### LEAD-EC-02 — An out-of-range status is rejected and the lead is untouched
- **Preconditions:** `F-LEAD-NEW` with `status='new'`.
- **Steps:** POST `/leads/<pk>/status/` with `status=bogus`.
- **Expected result:** the stored status remains `new` — the view validates against `LEAD_STATUS_CHOICES` rather than writing whatever arrives. No 500.
- **Evidence on failure:** the raw string stored, after which the badge renders the bogus value and every status filter misses the row.

#### LEAD-EC-03 — Converting an already-converted lead is refused
- **Preconditions:** `F-LEAD-CONVERTED`.
- **Steps:** GET `/leads/<pk>/convert/` in the browser. Then `POST /api/leads/<pk>/convert/` again.
- **Expected result:** the page redirects to the **existing** customer's detail with a message containing *"already converted"* — no second form. The API returns **400** with an `error` key. Exactly one `Customer` exists for that lead.
- **Evidence on failure:** a duplicate customer created (duplicate PII, two `CUS-` ids for one person), or a CNIC uniqueness 500 instead of a clean refusal.

#### LEAD-EC-04 — `next=` on the status update cannot redirect off-site
- **Preconditions:** `F-LEAD-NEW`.
- **Steps:** POST `/leads/<pk>/status/` with `status=new` and `next=https://evil.example.com/phish`, following no redirects.
- **Expected result:** the redirect target is the local `/leads/` — never the attacker's host. `core/views_crm.py:147` validates `next` with `url_has_allowed_host_and_scheme` against the request host.
- **Evidence on failure:** a `Location` header pointing off-origin. **Historical note:** this was a confirmed open-redirect bug and the live test was deliberately written RED; the guard is now in place, so this scenario should now **pass**. If it fails, the fix has regressed.

### SEC — negative & security

#### LEAD-SEC-01 — `sales` can create a lead
- **Preconditions:** logged in as `qa_sales`.
- **Steps:** GET `/leads/create/`; fill **Name** and **Phone**; **Create**.
- **Expected result:** success — this is a *positive* authorization assertion. Sales is the intended primary user of this module; a regression that locks them out is as serious as one that opens a door.
- **Evidence on failure:** sales redirected to `/dashboard/` from their own primary screen.

#### LEAD-SEC-02 — `sales` cannot delete a lead
- **Preconditions:** `F-LEAD-NEW`; logged in as `qa_sales`.
- **Steps:** GET `/leads/<pk>/delete/`, then POST to it.
- **Expected result:** both redirect to `/dashboard/` with a permission message; the lead survives; no Delete control is rendered in the list for this role.
- **Evidence on failure:** a sales user destroying pipeline records — delete is management-tier.

#### LEAD-SEC-03 — Every lead route is closed to `hr` and to a portal customer *(new)*
- **Preconditions:** `qa_hr`, then `qa_customer`.
- **Steps:** For each identity attempt `/leads/`, `/leads/create/`, `/leads/<pk>/`, `/leads/<pk>/convert/` and `POST /leads/<pk>/status/`; also `GET /api/leads/`.
- **Expected result:** every web route redirects to `/dashboard/` (the portal customer to `/portal/`) with no lead data in the body; `/api/leads/` returns **403** for both. Lead rows carry names, phone numbers and emails, so a leak here is a PII disclosure.
- **Evidence on failure:** any lead name, phone or email reaching a non-CRM role — the `IsCRMViewer` gate on the API is the only thing standing between a portal customer and the whole prospect list.

## 4. Data isolation rules

- Every lead is created with a timestamped name and a random phone; conversions use a freshly
  generated CNIC, because `Customer.cnic` is unique and a reused one fails confusingly.
- Conversions create **customers** that must also be cleaned up — track both pks.
- `LEAD-HP-09` and `LEAD-SEC-02` are destructive; run `LEAD-SEC-02` first (it must not delete),
  and `LEAD-HP-09` last in the module.
- `LEAD-HP-04` walks a lead to `lost`; do not reuse that lead for the filter scenarios.
- The public `lead_submit` path is covered in `specs/frontend.md`; do not duplicate it here.

## 5. Coverage checklist (for the master map)

```
LEAD-HP-01 — Create a lead with name, email and phone
LEAD-HP-02 — Phone only is enough (at least one contact field)
LEAD-HP-03 — Edit a lead
LEAD-HP-04 — The status walk, and the contacted flag
LEAD-HP-05 — Add a note to the timeline
LEAD-HP-06 — Convert a lead into a customer
LEAD-HP-07 — Filter by status and source
LEAD-HP-08 — Search by name, email and phone
LEAD-HP-09 — Delete a lead
LEAD-EC-01 — Both contact fields empty is rejected
LEAD-EC-02 — An out-of-range status is rejected and the lead is untouched
LEAD-EC-03 — Converting an already-converted lead is refused
LEAD-EC-04 — next= on the status update cannot redirect off-site
LEAD-SEC-01 — sales can create a lead
LEAD-SEC-02 — sales cannot delete a lead
LEAD-SEC-03 — Every lead route is closed to hr and to a portal customer
```

16 scenarios: 9 HP, 4 EC, 3 SEC. (15 retro-documented from the live suite, 1 new.)
