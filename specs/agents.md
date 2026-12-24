# Agents — Test Plan

> Plan for `specs/agents.md`. Scenario IDs are the contract Phase C test names must match.
> `AGT-HP-01..05` and `AGT-EC-01..03` **retro-document** scenarios already automated in
> `tests/browser/agents.browser.spec.ts`, which shipped before this plan existed; the steps
> below are taken from those tests so the plan and the suite cannot drift.
> `AGT-SEC-01/02` are new — the namespace had no security scenarios at all.

## 1. Scope & roles

Sales agents (dealers): the `core.Agent` model, its auto-generated `AGT-NNNNN` id, its
commission rate, the commission-earned / paid / balance figures on the detail page, and
recording a commission payment. Views live in `core/views_crm.py`; templates are
`agents.html`, `agent_form.html` (via `base_form.html`), `agent_detail.html` and
`agent_commission_form.html`.

Money is involved — a commission payment — so the arithmetic matters: **Balance Due = earned −
paid**, and it is allowed to go negative when a commission is paid in advance of any booking.

Roles: `admin` and `super_admin` manage agents. `management` reads. `accounts` is expected to
be involved only in commission payment (finance tier). `sales`, `hr` and portal customers are
expected to be denied writes. The API is `IsAdminOrManagementRead` on `/api/agents/`.

## 2. Preconditions & fixtures

| Fixture | Needed by | Shape |
|---|---|---|
| `F-AGT-PLAIN` | most scenarios | An agent created via `POST /api/agents/` with `commission_rate='5.00'`, no bookings |
| `F-AGT-EARNING` | AGT-HP-03 (non-zero variant) | An agent linked to at least one confirmed booking so *earned* is non-zero |

Unique values: name `QA Agent <ts>`, phone `+92-300-<7 digits>`, email `qa+<ts>@example.com`.
Note the known race: `Agent.save()` derives the next `AGT-NNNNN` by `select_for_update` on the
last row, so parallel creation can 500 — the existing suite retries. Running by hand, create
agents one at a time.

URLs exercised (relative to `http://127.0.0.1:8000`):

| Path | View | Permission |
|---|---|---|
| `/agents/` | `agent_list_view` | `AGENT_VIEW_ROLES` |
| `/agents/create/` | `agent_create_view` | admin tier |
| `/agents/<pk>/` | `agent_detail_view` | `AGENT_VIEW_ROLES` |
| `/agents/<pk>/edit/` | `agent_edit_view` | admin tier |
| `/agents/<pk>/commission-payment/` | `agent_commission_payment_view` | finance tier |
| `/agents/<pk>/delete/` | `agent_delete_view` | management tier |

| Method + path | Permission |
|---|---|
| `GET/POST/PATCH/DELETE /api/agents/` | `IsAdminOrManagementRead` — admin RW, management read |

| Role | Expected access |
|---|---|
| super_admin, admin | full |
| management | read; no delete |
| accounts | commission payment |
| sales, hr, portal customer | denied writes |

## 3. Scenario catalog

### HP — happy path

#### AGT-HP-01 — Create an agent: auto `AGT-NNNNN` id and commission rate
- **Preconditions:** logged in as `admin`.
- **Steps:** GET `/agents/create/`; fill **Name**, **Phone**, **Email**, **Commission rate** = `5`; click **Create**.
- **Expected result:** redirect to `/agents/`; message matching *"Agent AGT-NNNNN created successfully!"*. The stored row has `agent_id` matching `^AGT-\d{5}$`, `commission_rate == "5.00"` (exactly, as a Decimal string) and the entered name.
- **Evidence on failure:** a blank or malformed `agent_id`; `5` stored as `5.0` or `5`; the success message not naming the generated id.

#### AGT-HP-02 — Edit an agent
- **Preconditions:** `F-AGT-PLAIN`.
- **Steps:** GET `/agents/<pk>/edit/`; change the name and commission rate; click **Update**.
- **Expected result:** redirect to `/agents/`; the list and the API both show the new values; `agent_id` is unchanged by the edit.
- **Evidence on failure:** the id regenerated on edit; the rate reverting.

#### AGT-HP-03 — Detail page: commission earned / paid / balance
- **Preconditions:** `F-AGT-PLAIN` (no bookings, no payments).
- **Steps:** GET `/agents/<pk>/`.
- **Expected result:** the page shows the `AGT-NNNNN` id, **Commission Rate** `5.00%`, and the three labelled figures **Commission Earned**, **Commission Paid**, **Balance Due**, all `Rs. 0`. With `F-AGT-EARNING`, *earned* is non-zero and equals the agent's rate applied to the linked booking(s).
- **Evidence on failure:** any of the three labels missing; earned non-zero with no bookings; the rate rendered without its `%`.

#### AGT-HP-04 — Record a commission payment
- **Preconditions:** `F-AGT-PLAIN`.
- **Steps:** GET `/agents/<pk>/commission-payment/`; fill **Amount** `5000`, **Method** `Bank Transfer`, **Reference** `CHQ-<ts>`; click **Save Payment**.
- **Expected result:** redirect to `/agents/<pk>/`; message *"Commission payment of Rs. …"*; **Commission Paid** reads `Rs. 5000` and **Balance Due** reads `Rs. -5000` — negative is correct here, because nothing has been earned yet.
- **Evidence on failure:** the balance floored at zero (it would hide an advance); the payment not reflected on the detail page.

#### AGT-HP-05 — Delete an agent
- **Preconditions:** `F-AGT-PLAIN` with no dependent bookings.
- **Steps:** GET `/agents/<pk>/delete/`; confirm the **Confirm Deletion** page; click **Yes, Delete**.
- **Expected result:** redirect to `/agents/`; message *"Agent deleted successfully!"*; `GET /api/agents/<pk>/` returns **404** — the delete is hard, not a soft flag.
- **Evidence on failure:** the row surviving; or an agent with bookings deleted without a guard, orphaning those bookings' `agent` FK.

### EC — edge cases & boundaries

#### AGT-EC-01 — A commission rate above 100 is rejected
- **Preconditions:** logged in as `admin`.
- **Steps:** On `/agents/create/` submit a commission rate above `100`.
- **Expected result:** the form re-renders on `/agents/create/` with a field error; no agent created.
- **Evidence on failure:** a rate above 100% stored, which would compute a commission larger than the sale.

#### AGT-EC-02 — A negative commission rate is rejected
- **Preconditions:** as above.
- **Steps:** Submit a negative commission rate.
- **Expected result:** the form re-renders with a field error; no agent created.
- **Evidence on failure:** a negative rate stored, inverting the commission arithmetic.

#### AGT-EC-03 — Duplicate phone: the HTML form diverges from the API serializer
- **Preconditions:** `F-AGT-PLAIN` exists with a known phone.
- **Steps:** Create a second agent through the web form using the **same** phone. Then `POST /api/agents/` with that same phone.
- **Expected result:** **This records a known divergence, not a pass.** The web form *succeeds* (`AgentForm` has no `clean_phone` and `Agent.phone` is not unique) while the API returns **400** from `validate_phone`. Assert both sides as they actually behave and record the divergence.
- **Evidence on failure:** either side changing behaviour without the other — the point of the scenario is that the two layers disagree. **CODE-CONFIRMED divergence**; see `core/forms.py` (`AgentForm`) vs `core/serializers.py` (`validate_phone`).

### SEC — negative & security

#### AGT-SEC-01 — `sales` cannot delete an agent
- **Preconditions:** `F-AGT-PLAIN`; logged in as `qa_sales`.
- **Steps:** GET `/agents/` and look for a Delete control; GET `/agents/<pk>/delete/`; POST to it.
- **Expected result:** the control is not rendered; the GET and POST both redirect to `/dashboard/` with a permission message; the agent survives. Repeat for `qa_hr` and `qa_customer`, which should additionally be denied the list itself.
- **Evidence on failure:** a sales user removing a dealer record — it carries commission history.

#### AGT-SEC-02 — Recording a commission payment requires the finance tier
- **Preconditions:** `F-AGT-PLAIN`; logged in as `qa_sales`, then `qa_hr`.
- **Steps:** For each, GET `/agents/<pk>/commission-payment/` and POST a `5000` payment.
- **Expected result:** both redirect to `/dashboard/` with a permission message; **Commission Paid** stays `Rs. 0`. `qa_accounts` is permitted.
- **Evidence on failure:** a non-finance role paying out money.

## 4. Data isolation rules

- Every agent is created with a timestamped name and a random phone; nothing depends on a
  seeded agent's pk.
- `AGT-HP-05` and `AGT-SEC-01` are destructive — run `AGT-SEC-01` **first** (it must not delete)
  and `AGT-HP-05` last in the module.
- `AGT-EC-03` deliberately leaves a duplicate-phone agent behind; delete both afterwards.
- Create agents **one at a time**: the `AGT-NNNNN` sequence derives from the last row under a
  row lock and races under concurrency.

## 5. Coverage checklist (for the master map)

```
AGT-HP-01 — Create an agent: auto AGT-NNNNN id and commission rate
AGT-HP-02 — Edit an agent
AGT-HP-03 — Detail page: commission earned / paid / balance
AGT-HP-04 — Record a commission payment
AGT-HP-05 — Delete an agent
AGT-EC-01 — A commission rate above 100 is rejected
AGT-EC-02 — A negative commission rate is rejected
AGT-EC-03 — Duplicate phone: the HTML form diverges from the API serializer
AGT-SEC-01 — sales cannot delete an agent
AGT-SEC-02 — Recording a commission payment requires the finance tier
```

10 scenarios: 5 HP, 3 EC, 2 SEC. (8 retro-documented from the live suite, 2 new.)
