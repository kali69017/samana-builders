# Installments — Test Plan

> Plan for `specs/installments.md`. Scenario IDs are the contract Phase C test names must match.
> Covers the installment subsystem shipped 2026-12: manual plan/row CRUD, the booking-creation
> plan picker, plan-template CRUD, restructuring a running plan, and the DRF guards that mirror
> all of it.

## 1. Scope & roles

The installment schedule attached to a booking: the plan terms, the individual rows, the
reusable project-scoped templates those plans are built from, and the two ways a live schedule
can be rewritten (**regenerate**, which discards everything, and **restructure**, which keeps
what has been paid). Also the `/api/installments/`, `/api/installment-plans/` and
`/api/installment-plan-templates/` endpoints, because every web guard here has an API twin and
the API is where the guards were previously missing.

**No money moves anywhere in this plan.** Installments are never posted to the ledger — nothing
in `finance/accounting.py` references them — and `Booking.advance_paid` / `remaining_balance` /
`payment_progress` derive only from `Payment` and `Refund` rows. A scenario that claims a
schedule edit changed a ledger balance is a defect, not an expectation.

The subsystem has a **two-tier gate**, and the split is the point of most SEC scenarios here:

| Tier | Roles | Routes |
|---|---|---|
| `finance_or_above` | super_admin, admin, management, **accounts** | plan list/detail/create/edit/regenerate, installment add/edit, mark-paid, reschedule, template list/create/edit/toggle-active, apply-template |
| `management_or_above` | super_admin, admin, management | plan **delete**, installment **delete**, template **delete**, **restructure** |

Expected to be denied outright: `sales`, `hr`, `project_manager`, `contractor`, `staff`, and
portal customers. Web denials are **`302 → /dashboard/` with a message**, not 403
(`core/permissions.py:125-145`); DRF denials are 403 JSON.

## 2. Preconditions & fixtures

Seed with `manage.py populate_db` + `seed_finance` + `seed_hr` + `tests/fixtures/seed_roles.py`,
then hand-build:

| Fixture | Needed by | Shape |
|---|---|---|
| `F-PLAN-CLEAN` | INST-HP-01..05, EC-01/02, API-06 | A confirmed booking with a plan and **no** verified payments |
| `F-PLAN-PAID` | INST-EC-03..05, SEC-01/02, API-03/05 | A plan whose row #1 is fully paid (verified payment allocated) |
| `F-PLAN-PART` | INST-HP-11..13, EC-13/17, SEC-10..13 | Row #1 fully paid, row #2 **partly** paid (verified payment < row amount), rows #3+ untouched |
| `F-TPL-FREE` | INST-HP-08..10, EC-09..12, SEC-09 | An active template on a bookable project, referenced by no plan |
| `F-TPL-INUSE` | INST-SEC-08, API-08 | A template referenced by at least one live `InstallmentPlan` |
| `F-TPL-FOREIGN` | INST-SEC-05, SEC-12 | An active template on a **different** bookable project |
| `F-TPL-INACTIVE` | INST-SEC-06 | `is_active=False` on the booking's own project |
| `F-TPL-FULL` | INST-EC-08 | `down_payment_percentage=100` (seed ships one: "Full Payment") |
| `F-PLOT-FREE` | INST-HP-06/07, EC-06/07 | Two available plots in **two different** bookable projects, each project owning a template |

Unique values: template names `QA-TPL-<ts>`, plot numbers `QA-INST-<ts>`.

URLs exercised (relative to `http://127.0.0.1:8000`):

| Path | View | Permission |
|---|---|---|
| `/installment-plans/` | `installment_plans_view` | `finance_or_above` |
| `/installment-plans/<pk>/` | `installment_plan_detail_view` | `finance_or_above` |
| `/bookings/<booking_pk>/installment-plan/create/` | `installment_plan_create_view` | `finance_or_above` |
| `/installment-plans/<pk>/edit/` | `installment_plan_edit_view` | `finance_or_above` |
| `/installment-plans/<pk>/regenerate/` | `installment_plan_regenerate_view` | `finance_or_above`, POST |
| `/installment-plans/<pk>/delete/` | `installment_plan_delete_view` | `management_or_above` |
| `/installment-plans/<pk>/restructure/` | `installment_plan_restructure_view` | `management_or_above` |
| `/installment-plans/<pk>/apply-template/` | `installment_plan_apply_template_view` | `finance_or_above`, POST |
| `/installment-plans/<plan_pk>/installments/add/` | `installment_add_view` | `finance_or_above` |
| `/installments/<pk>/edit/` | `installment_edit_view` | `finance_or_above` |
| `/installments/<pk>/delete/` | `installment_delete_view` | `management_or_above` |
| `/installments/<pk>/mark-paid/` | `installment_mark_paid_view` | `finance_or_above`, POST |
| `/installments/<pk>/reschedule/` | `installment_reschedule_view` | `finance_or_above`, POST |
| `/installment-plan-templates/` + `create/`, `<pk>/edit/`, `<pk>/toggle-active/` | `plan_template_*_view` | `finance_or_above` |
| `/installment-plan-templates/<pk>/delete/` | `plan_template_delete_view` | `management_or_above` |
| `/bookings/create/` | `booking_create_view` | **`login_required` only** — see `BOOK-SEC-10` |
| `/api/plan-templates/?plot_id=` | `plan_templates_api_view` | `login_required` + portal-customer 403 |

| Method + path | Permission |
|---|---|
| `GET/POST /api/installments/`, `PATCH/DELETE /api/installments/<pk>/` | `IsStaffOrAbove`; DELETE narrowed to management+ |
| `GET/POST /api/installment-plans/`, `DELETE /api/installment-plans/<pk>/` | same |
| `DELETE /api/installment-plan-templates/<pk>/` | same |

| Role | Expected access |
|---|---|
| super_admin, admin, management | everything |
| accounts | everything except the four `management_or_above` routes |
| sales, hr, project_manager, contractor, staff | denied (302 → dashboard) |
| portal customer | denied; `/api/plan-templates/` returns 403 with an empty list |

## 3. Scenario catalog

### HP — happy path

#### INST-HP-01 — Create a manual plan for a booking that has none
- **Preconditions:** a confirmed booking with no `installment_plan`; logged in as `qa_accounts`.
- **Steps:** GET `/bookings/<pk>/installment-plan/create/`; fill `total_installments=4`, `installment_amount`, `down_payment_amount=0`, `start_date`, `frequency=monthly`, `due_day=1`, leave **Generate installments immediately** ticked; submit.
- **Expected result:** redirect to `/installment-plans/<pk>/`; 4 rows numbered 1-4 in due-date order; the `✏️ This schedule was edited by hand` banner is shown (`is_manually_edited=True` from creation); success message `Installment plan created.`
- **Evidence on failure:** no rows generated despite the checkbox; numbering not 1..N; banner absent (the next verified payment would then re-spread the amounts).

#### INST-HP-02 — Edit plan terms without touching the rows
- **Preconditions:** `F-PLAN-CLEAN`.
- **Steps:** GET `/installment-plans/<pk>/edit/`; change `frequency` to `quarterly` and `due_day` to `10`; submit.
- **Expected result:** terms updated; **the existing rows are unchanged** (same count, same due dates, same amounts); message says the installments were left as they are and names Regenerate as the way to rebuild.
- **Evidence on failure:** rows silently rewritten, or due dates shifted, on a terms-only edit.

#### INST-HP-03 — Add an installment; the plan renumbers and locks
- **Preconditions:** `F-PLAN-CLEAN` with 4 rows.
- **Steps:** From the plan page click **+ Add Installment**; set `due_date` **between** existing rows 2 and 3, `amount`, `late_fee=0`; submit.
- **Expected result:** 5 rows; numbering is 1..5 **in due-date order**, so the new row takes #3 and the old #3/#4 shift down; `plan.total_installments == 5`; the hand-edited banner is present.
- **Evidence on failure:** the new row appended as #5 out of date order; `total_installments` still 4 (a test pins `count == total_installments`).

#### INST-HP-04 — Edit one installment's amount and due date
- **Preconditions:** `F-PLAN-CLEAN`; the target row has no verified payment.
- **Steps:** Row actions → **✏️ Edit**; change `amount` and `due_date`; submit.
- **Expected result:** the row shows the new figures; status re-derived from what is paid (`pending` for an unpaid row); the plan renumbers if the date moved it; the hand-edited banner is present.
- **Evidence on failure:** `paid_amount` left above the new `amount` (it is capped at `amount + late_fee`); status stale.

#### INST-HP-05 — Delete an unpaid installment; the tail renumbers contiguously
- **Preconditions:** `F-PLAN-CLEAN` with 4 rows; logged in as `qa_management`.
- **Steps:** Row actions → **Delete** → confirm on `confirm_delete.html`.
- **Expected result:** 3 rows remain, numbered 1-3 with no gap; `total_installments == 3`; message `Installment #N deleted.`
- **Evidence on failure:** a numbering hole; `total_installments` not decremented.

#### INST-HP-06 — Choosing a plot repopulates the template picker
- **Preconditions:** `F-PLOT-FREE` — projects P1 and P2, each with one active template; logged in as `qa_sales`.
- **Steps:** GET `/bookings/create/`; note the hint text; select P1's plot in `name="plot"`; inspect `#installment_template`.
- **Expected result:** before any plot is chosen the picker holds only `-- No Template (Manual Setup) --` and the hint reads *"Choose a plot first…"*; after choosing P1's plot the picker lists **only P1's** active templates and the hint reads *"Showing plan templates for P1."*
- **Evidence on failure:** P2's template offered for a P1 plot — the original defect, which let a booking be created with no plan at all.

#### INST-HP-07 — Create a booking from a template and get the schedule
- **Preconditions:** as INST-HP-06.
- **Steps:** On `/bookings/create/` pick customer, P1's plot, `total_amount` ≥ `plot.total_cost`, `advance_paid` ≥ `holding_deposit`, select P1's template, submit.
- **Expected result:** booking created; its plan exists with `total_installments` from the template and the down payment taken as the template's percentage of the total; the generated rows sum with the down payment to the booking total.
- **Evidence on failure:** booking created with **no plan** and a success message anyway; or a plan whose rows do not tie to the total.

#### INST-HP-08 — Create a plan template; it appears in the list and the picker
- **Preconditions:** a bookable project; logged in as `qa_accounts`.
- **Steps:** `/installment-plan-templates/` → **+ Add Template**; fill `name`, `project`, `total_installments=24`, `frequency=monthly`, `down_payment_percentage=20`, leave the balloon checkbox off, `is_active` ticked; submit.
- **Expected result:** redirect to the list; the row shows 24 / Monthly / 20.00% / `In use = 0` / **Active**; the template now appears on `/bookings/create/` after selecting a plot of that project.
- **Evidence on failure:** created but not offered in the picker; `is_active` not honoured.

#### INST-HP-09 — Edit a template's terms
- **Preconditions:** `F-TPL-FREE`.
- **Steps:** Row → **✏️ Edit**; change `total_installments` and `grace_period_days`; submit.
- **Expected result:** list reflects the new values; success message names the template. No warning banner, because no balloon field changed.
- **Evidence on failure:** a balloon warning on a non-balloon edit, or values not persisted.

#### INST-HP-10 — Toggle a template active/inactive from the list
- **Preconditions:** `F-TPL-FREE` (active).
- **Steps:** Click **Deactivate**; then **Activate**.
- **Expected result:** the badge flips Active ↔ Inactive each time; an inactive template disappears from the booking picker; both transitions write an AuditLog row.
- **Evidence on failure:** an inactive template still offered at booking creation.

#### INST-HP-11 — Restructure a running plan: paid frozen, unpaid replaced
- **Preconditions:** `F-PLAN-PART`; logged in as `qa_management`.
- **Steps:** Plan page → **↻ Restructure**; read the preview; set `count=3`, `frequency=monthly`, a `start_date`, `due_day=5`, a reason, and a note of ≥ 10 characters; submit and confirm.
- **Expected result:** the preview's **Installments Kept** / **Installments Replaced** counts match what happens. Fully-paid rows are byte-identical afterwards. The three new rows carry equal amounts summing to `booking.remaining_balance` (last row absorbing the rounding remainder). Numbering is contiguous 1..N. `plan.installment_amount` is updated to the new per-row figure. Message: *"Schedule restructured into 3 installment(s). Settled installments were left untouched."*
- **Evidence on failure:** a paid row altered or deleted; the schedule total no longer ties to `total_amount` less any unallocated advance; preview counts disagreeing with the result.

#### INST-HP-12 — A plan-level audit row records the restructure
- **Preconditions:** INST-HP-11 has run.
- **Steps:** On the plan page read the **Schedule Change History** card.
- **Expected result:** a row badged `Restructure → 3 × Rs. <amount>` with the reason, the note, the acting user and the timestamp. (The JSON snapshot of the removed rows is asserted in Django, not here.)
- **Evidence on failure:** no plan-level row written; the note missing; the row indistinguishable from a single-row reschedule.

#### INST-HP-13 — Apply a template to a running plan, rebuilding only the unpaid tail
- **Preconditions:** `F-PLAN-PART`; an active template on the **same** project; logged in as `qa_accounts`.
- **Steps:** Plan page → **Apply a Plan Template** panel → choose the template, a reason, a note ≥ 10 chars → **Apply Template** → confirm.
- **Expected result:** settled rows untouched; the tail replaced by the template's `total_installments` rows at the template's frequency; `plan.template` now points at that template; message *"Applied "<name>": N installment(s). Settled installments were left untouched."*
- **Evidence on failure:** the whole schedule rebuilt (paid rows lost); `plan.template` not updated (the balloon rule then still follows the old template).

### EC — edge cases & boundaries

#### INST-EC-01 — Regenerate a hand-edited plan without confirmation
- **Preconditions:** a plan with `is_manually_edited=True` and no verified payments.
- **Steps:** POST `/installment-plans/<pk>/regenerate/` **without** `confirm_overwrite` (e.g. by stripping the hidden input).
- **Expected result:** refused with *"This plan was edited by hand. Confirm the overwrite…"*; the schedule is byte-identical afterwards.
- **Evidence on failure:** hand-entered amounts silently discarded.

#### INST-EC-02 — Regenerate with confirmation rebuilds the schedule
- **Preconditions:** as INST-EC-01.
- **Steps:** Click **⟳ Regenerate** on the plan page (the template supplies `confirm_overwrite=1` for a manual plan) and accept the browser confirm.
- **Expected result:** every row replaced from the plan terms; numbering 1..N; the hand-edited banner **disappears** (`is_manually_edited` reset to False, so automatic recalculation resumes).
- **Evidence on failure:** the banner persists after a successful regenerate.

#### INST-EC-03 — A plan carrying verified payments cannot be deleted
- **Preconditions:** `F-PLAN-PAID`; logged in as `qa_management`.
- **Steps:** GET `/installment-plans/<pk>/delete/`.
- **Expected result:** no confirm page — redirect straight back to the plan with *"This plan cannot be deleted: N verified payment(s) are allocated to its installments. Reverse or reallocate those payments first."* The guard runs **before** the confirm page renders.
- **Evidence on failure:** a confirm page offered for an undeletable plan; or the delete succeeding and detaching the payments (`Payment.installment` is `SET_NULL`, so it would fail silently rather than error).

#### INST-EC-04 — A plan carrying verified payments cannot be regenerated
- **Preconditions:** `F-PLAN-PAID`.
- **Steps:** Click **⟳ Regenerate**.
- **Expected result:** refused with the same `assert_deletable` message; schedule unchanged. (This refusal is exactly why Restructure exists.)
- **Evidence on failure:** regenerate deleting rows that a verified payment points at.

#### INST-EC-05 — A paid or part-paid installment cannot be deleted
- **Preconditions:** `F-PLAN-PAID`; logged in as `qa_management`.
- **Steps:** On the plan page observe row #1's actions; then GET `/installments/<row1_pk>/delete/` directly.
- **Expected result:** the UI shows a non-clickable **Paid** badge in place of Delete (title naming the verified amount); the direct URL redirects back with *"Installment #1 cannot be deleted: N verified payment(s) are allocated to it…"*
- **Evidence on failure:** the badge shown but the URL still deleting — UI-only protection.

#### INST-EC-06 — Switching the plot to another project refetches the picker
- **Preconditions:** `F-PLOT-FREE`.
- **Steps:** On `/bookings/create/` select P1's plot, note the templates; select P2's plot.
- **Expected result:** the picker is rebuilt to P2's templates only; any previously selected P1 template is no longer selected; the hint names P2.
- **Evidence on failure:** stale P1 options left in the list, or a P1 selection surviving the switch (it would then be posted against a P2 plot).

#### INST-EC-07 — An unknown `plot_id` yields an empty picker, not every template
- **Preconditions:** logged in as `qa_sales`.
- **Steps:** GET `/api/plan-templates/?plot_id=999999`; then `?plot_id=abc`; then `?project_id=999999`.
- **Expected result:** HTTP 200 and `{"templates": [], "project": null}` in all three cases — **not** a fallback to the full list and not a 500. `plot_id` and `project_id` are resolved separately, so a project pk passed as `plot_id` resolves nothing.
- **Evidence on failure:** an unknown id returning every active template (the pre-fix behaviour), or a 500 on a non-numeric id.

#### INST-EC-08 — A 100%-down-payment template errors visibly instead of crashing
- **Preconditions:** `F-TPL-FULL` on the booking's project.
- **Steps:** Create a booking selecting that template.
- **Expected result:** the booking is created and the page reports *"No installment plan was created: "<name>" leaves nothing to schedule after a down payment of Rs. X. Record the balance as a single payment instead."* No `IntegrityError`, no 500.
- **Evidence on failure:** a 500 from the `amount > 0` check constraint, or a silent success with no plan and no message.

#### INST-EC-09 — Balloon enabled with no installment number
- **Preconditions:** `qa_accounts` on the template create form.
- **Steps:** Tick `has_balloon_payment`, set `balloon_multiplier=1.5`, leave `balloon_installment_number` blank; submit.
- **Expected result:** field error on `balloon_installment_number`: *"Required when a balloon payment is enabled — otherwise the balloon is never applied."* Nothing saved.
- **Evidence on failure:** saved as a half-configured balloon that silently does nothing at generation time.

#### INST-EC-10 — Balloon number beyond the end of the schedule
- **Preconditions:** as above.
- **Steps:** `total_installments=12`, balloon on, `balloon_installment_number=99`, `balloon_multiplier=1.5`; submit.
- **Expected result:** field error *"Must be within the schedule (1 to 12)."*
- **Evidence on failure:** accepted, producing a balloon that can never fire.

#### INST-EC-11 — Balloon enabled with no multiplier, or a multiplier ≤ 1
- **Preconditions:** as above.
- **Steps:** (a) balloon on, number set, multiplier blank. (b) multiplier `1.00`.
- **Expected result:** (a) *"Required when a balloon payment is enabled."* (b) *"A balloon multiplier must be greater than 1 to enlarge the installment."*
- **Evidence on failure:** a multiplier of 1 or below accepted.

#### INST-EC-12 — Template numeric bounds
- **Preconditions:** as above.
- **Steps:** Submit `down_payment_percentage=-1`, then `101`, then `total_installments=0`, then `late_fee_per_day=-5`.
- **Expected result:** each rejected on its own field — percentage must be 0-100, at least 1 installment, late fee not negative. Unticking the balloon checkbox clears both balloon values rather than leaving them stored.
- **Evidence on failure:** a 100%+ down payment stored (it would make every schedule unschedulable, cf. INST-EC-08).

#### INST-EC-13 — A partly-paid installment reduces to the verified amount, not to zero
- **Preconditions:** `F-PLAN-PART` — row #2 has a verified payment strictly less than its amount.
- **Steps:** Restructure the plan; before submitting, read row #2's **Treatment** badge on the preview; after submitting, read row #2.
- **Expected result:** the preview badges it **Reduced to Rs. <verified>**; afterwards row #2's `amount` equals exactly what was verified, its late fee is zeroed, and it reads **Paid**. The schedule total then ties: settled rows sum to the money allocated to installments, and the new tail sums to `remaining_balance`.
- **Evidence on failure:** the row frozen at its full amount (the schedule then exceeds the booking total) or dropped to zero (money stranded — `paid_amount` is capped at `amount + late_fee`).

#### INST-EC-14 — A count above the 480 cap is refused
- **Preconditions:** `F-PLAN-PART`.
- **Steps:** On the restructure form set `count=2000000`; submit.
- **Expected result:** a field error on `count` naming the maximum (480, i.e. 40 years of monthly payments). Nothing changes. This guard exists because an absurd count keeps the per-row amount above zero while the due-date walk runs past year 9999.
- **Evidence on failure:** a 500 raised from inside the date arithmetic rather than a field error.

#### INST-EC-15 — A note shorter than 10 characters is refused
- **Preconditions:** `F-PLAN-PART`.
- **Steps:** Submit the restructure form with `notes` = `"oops"`; then with whitespace only.
- **Expected result:** field error on `notes` asking for at least 10 characters and saying the note is recorded permanently. No schedule change, no audit row.
- **Evidence on failure:** a restructure recorded with no usable explanation.

#### INST-EC-16 — `due_day` outside 1-28 is refused
- **Preconditions:** `F-PLAN-PART`.
- **Steps:** Set `due_day=31`; submit. Then `0`.
- **Expected result:** rejected both times (the field is bounded 1-28 so every month can represent the date). With a valid 28 the generated dates land on the 28th of each period.
- **Evidence on failure:** a day of 29-31 accepted and silently clamped without saying so.

#### INST-EC-17 — Restructuring a fully-paid plan is refused cleanly
- **Preconditions:** a booking whose verified payments cover `total_amount` (`remaining_balance <= 0`).
- **Steps:** Open the restructure page and submit any valid-looking form.
- **Expected result:** a non-field error — *"This booking is fully paid — there is nothing left to schedule."* Nothing is deleted. The **Apply a Plan Template** panel is **absent** from the plan detail page for the same reason.
- **Evidence on failure:** rows deleted and replaced with zero-amount installments, or a division error.

### SEC — negative & security

#### INST-SEC-01 — `accounts` may edit a plan but may not delete one
- **Preconditions:** `F-PLAN-CLEAN`; logged in as `qa_accounts`.
- **Steps:** Open `/installment-plans/<pk>/edit/` (expect success). Then GET `/installment-plans/<pk>/delete/` and POST to it.
- **Expected result:** the edit page renders; the delete URL redirects to `/dashboard/` with a permission message and the plan still exists. The **Delete Plan** button is not rendered for this role.
- **Evidence on failure:** accounts deleting a plan, or the button rendered then failing confusingly.

#### INST-SEC-02 — `accounts` may add and edit a row but may not delete one
- **Preconditions:** `F-PLAN-CLEAN`; `qa_accounts`.
- **Steps:** Add an installment (expect success), edit it (expect success), then GET and POST `/installments/<pk>/delete/`.
- **Expected result:** add and edit succeed; delete redirects to the dashboard and the row survives.
- **Evidence on failure:** the two tiers not actually distinguished.

#### INST-SEC-03 — `sales`, `hr` and a portal customer cannot reach any installment route
- **Preconditions:** `qa_sales`, `qa_hr`, `qa_customer`.
- **Steps:** For each identity GET `/installment-plans/`, `/installment-plans/<pk>/`, `/installment-plan-templates/`, `/installment-plans/<pk>/restructure/`.
- **Expected result:** every one redirects to `/dashboard/` with a permission message (the portal customer additionally never sees the Finance sidebar section). No installment data appears in any response body.
- **Evidence on failure:** a schedule, customer name or amount leaking to a non-finance role.

#### INST-SEC-04 — Plan delete and regenerate do not mutate on GET
- **Preconditions:** `F-PLAN-CLEAN`; `qa_management`.
- **Steps:** GET `/installment-plans/<pk>/regenerate/`; GET `/installment-plans/<pk>/delete/` and stop at the confirm page.
- **Expected result:** the GET on regenerate changes nothing (it falls through to the redirect); the GET on delete only renders a confirmation. Row ids and amounts are identical before and after.
- **Evidence on failure:** a GET rebuilding or removing the schedule — a CSRF-able mutation.

#### INST-SEC-05 — A foreign project's template is refused with a visible error
- **Preconditions:** `F-TPL-FOREIGN`; a plot in the other project.
- **Steps:** On `/bookings/create/`, choose the plot, then post `installment_template=<foreign pk>` (inject the option, since the picker no longer offers it).
- **Expected result:** the booking is saved **and** the page says *"No installment plan was created: the selected plan template is not an active template of <project>. The booking was saved — add a plan from the booking page."*
- **Evidence on failure:** a success message with no plan and no warning — the original silent-data-loss defect.

#### INST-SEC-06 — An inactive template is refused on POST, not just hidden on GET
- **Preconditions:** `F-TPL-INACTIVE` on the booking's own project.
- **Steps:** Post `installment_template=<inactive pk>` from `/bookings/create/`.
- **Expected result:** the same visible "not an active template" error; no plan created. The GET filter and the POST lookup agree.
- **Evidence on failure:** the inactive template applied because only the GET context filtered on `is_active`.

#### INST-SEC-07 — A portal customer is refused the template endpoint
- **Preconditions:** `qa_customer` logged in.
- **Steps:** GET `/api/plan-templates/?plot_id=<valid>`.
- **Expected result:** HTTP **403** with `{"templates": [], "project": null}` — no template names, no project names.
- **Evidence on failure:** 200 with real template and project names (it is `login_required` only, so the in-body guard is the sole protection).

#### INST-SEC-08 — An in-use template is undeletable in the UI *and* on a direct POST
- **Preconditions:** `F-TPL-INUSE`; `qa_management`.
- **Steps:** On the template list observe the row's Delete control and its tooltip. Then GET `/installment-plan-templates/<pk>/delete/`, then POST to it.
- **Expected result:** the UI shows a **disabled** Delete button whose title names the dependent plan count and advises deactivating instead; the GET redirects to the list with the `assert_deletable` message (no confirm page); the POST does not delete. The template survives all three.
- **Evidence on failure:** the disabled button being the only protection. Deleting would `SET_NULL` the plans' FK, after which they regenerate **flat with no balloon** — a silent change to future schedules.

#### INST-SEC-09 — Toggle-active is POST-only; template delete is management-tier
- **Preconditions:** `F-TPL-FREE`; `qa_accounts`.
- **Steps:** GET `/installment-plan-templates/<pk>/toggle-active/`. Then as `qa_accounts` POST `/installment-plan-templates/<pk>/delete/`.
- **Expected result:** the GET returns **405**; the delete redirects to `/dashboard/` and the template survives.
- **Evidence on failure:** a GET flipping `is_active` (CSRF-able), or accounts deleting a template.

#### INST-SEC-10 — Restructure requires `management_or_above`
- **Preconditions:** `F-PLAN-PART`; `qa_accounts`, then `qa_sales`.
- **Steps:** For each, GET `/installment-plans/<pk>/restructure/` and POST a valid form to it.
- **Expected result:** both redirect to `/dashboard/` with a permission message; the schedule is unchanged. The **↻ Restructure** button is not rendered for either role.
- **Evidence on failure:** accounts restructuring — it deletes rows, so it must sit at the delete tier.

#### INST-SEC-11 — Apply-template requires `finance_or_above` and is POST-only
- **Preconditions:** `F-PLAN-PART`.
- **Steps:** As `qa_accounts` GET `/installment-plans/<pk>/apply-template/`. As `qa_sales` POST a valid payload.
- **Expected result:** the GET returns **405**; the `qa_sales` POST redirects to `/dashboard/` and changes nothing.
- **Evidence on failure:** a GET rebuilding the schedule; sales rewriting a schedule.

#### INST-SEC-12 — Apply-template refuses a template from another project
- **Preconditions:** `F-PLAN-PART` plus `F-TPL-FOREIGN`; `qa_accounts`.
- **Steps:** POST `/installment-plans/<pk>/apply-template/` with the foreign template's pk and a valid note.
- **Expected result:** redirect to the plan with an error naming both projects (*"… belongs to <other>, not <this>"*); the schedule is unchanged. Same for an inactive template (*"is not active"*).
- **Evidence on failure:** a schedule rebuilt from a template belonging to a different project, which would also repoint `plan.template` and change the balloon rule.

#### INST-SEC-13 — The restructure note is permanent
- **Preconditions:** INST-HP-11/12 have run, so a plan-level audit row exists.
- **Steps:** Look for any UI affordance to edit or delete the Schedule Change History row; attempt the obvious URLs.
- **Expected result:** none exists. The record is append-only; `InstallmentReschedule.delete()` raises *"Schedule-change records are an audit trail and cannot be deleted."*
- **Evidence on failure:** any path that removes or rewrites a schedule-change record.

### API — contract

#### INST-API-01 — `POST /api/installments/` works and the plan assigns the number
- **Preconditions:** `F-PLAN-CLEAN` with 4 rows; authenticated as `qa_accounts` with a CSRF token.
- **Steps:** `POST /api/installments/` with `{"plan": <pk>, "due_date": "...", "amount": "1000.00"}` — **no** `installment_number`.
- **Expected result:** **201**; `installment_number` is assigned (last + 1, then renumbered into due-date order); `plan.total_installments` becomes 5; the plan is flagged manually edited. Before the fix this endpoint always failed on a NOT NULL constraint because `plan` was absent from the serializer.
- **Evidence on failure:** 400 demanding `installment_number`, or a 500 from the database.

#### INST-API-02 — Omitting the number does not collide with the unique pair
- **Preconditions:** as above.
- **Steps:** POST three installments in succession without `installment_number`.
- **Expected result:** all three 201; no `(plan, installment_number)` uniqueness error; final numbering contiguous 1..N in due-date order.
- **Evidence on failure:** the second POST failing on the unique constraint.

#### INST-API-03 — PATCH an amount below the verified total is refused
- **Preconditions:** `F-PLAN-PAID` — row #1 has a verified payment.
- **Steps:** `PATCH /api/installments/<row1>/` with `{"amount": "1.00"}`.
- **Expected result:** **400** with an `amount` error naming the already-verified figure. Lowering to **exactly** the verified amount is allowed (the restructure path depends on that); raising it is allowed.
- **Evidence on failure:** 200 — the money is then stranded, because `paid_amount` is capped at `amount + late_fee`.

#### INST-API-04 — PATCH re-derives paid state and flags the plan
- **Preconditions:** `F-PLAN-PAID`, row #1 fully paid.
- **Steps:** `PATCH` row #1 raising `amount` above what was paid.
- **Expected result:** 200; `paid_amount` unchanged but `status` moves to `partial`; `plan.is_manually_edited` becomes true.
- **Evidence on failure:** the row still reading `paid` after its amount grew.

#### INST-API-05 — DELETE an installment with verified payments is refused
- **Preconditions:** `F-PLAN-PAID`.
- **Steps:** `DELETE /api/installments/<row1>/`. Then delete an unpaid row.
- **Expected result:** **400** (not 500) with the `assert_deletable` message, and the linked payment still points at the row; the unpaid row deletes **204** and the plan renumbers.
- **Evidence on failure:** 204 on the paid row, orphaning the payment via `SET_NULL`; or a 500 instead of a 400.

#### INST-API-06 — DELETE a plan is guarded; a clean plan deletes
- **Preconditions:** `F-PLAN-PAID` and `F-PLAN-CLEAN`.
- **Steps:** `DELETE /api/installment-plans/<paid>/`, then `DELETE /api/installment-plans/<clean>/`.
- **Expected result:** **400** for the first with the plan-level `assert_deletable` message; **204** for the second.
- **Evidence on failure:** the guarded plan deleted through the API while the web route refuses it.

#### INST-API-07 — `generate_now` controls auto-generation
- **Preconditions:** a confirmed booking with no plan.
- **Steps:** `POST /api/installment-plans/` with `generate_now: false`; then another with the key absent.
- **Expected result:** `false` creates the plan with **zero** rows; absent defaults to true and auto-generates `total_installments` rows.
- **Evidence on failure:** rows generated when explicitly suppressed.

#### INST-API-08 — DELETE an in-use template is refused
- **Preconditions:** `F-TPL-INUSE`.
- **Steps:** `DELETE /api/installment-plan-templates/<pk>/`. Then delete an unused template.
- **Expected result:** **400** advising deactivation instead; the unused one returns **204**.
- **Evidence on failure:** 400 on the web route but 204 here — the API bypass this scenario exists to close.

## 4. Data isolation rules

- Templates are named `QA-TPL-<timestamp>`; plots `QA-INST-<timestamp>`; customers get a random
  valid CNIC. Nothing depends on a seeded row's pk.
- **Restructure and regenerate are one-way.** `F-PLAN-PART` must be rebuilt (or the DB snapshot
  restored) between INST-HP-11, INST-HP-13 and the INST-EC-13 group — each consumes the fixture.
- Run the SEC scenarios of each group **before** its HP scenarios: the denials need the fixture
  pristine, and they do not consume it.
- Never delete a seeded template that other scenarios reference; create a throwaway one.
- The ledger has no delete endpoint, so no scenario here may post a voucher. If one does, that
  is the defect.

## 5. Coverage checklist (for the master map)

```
INST-HP-01 — Create a manual plan for a booking that has none
INST-HP-02 — Edit plan terms without touching the rows
INST-HP-03 — Add an installment; the plan renumbers and locks
INST-HP-04 — Edit one installment's amount and due date
INST-HP-05 — Delete an unpaid installment; the tail renumbers contiguously
INST-HP-06 — Choosing a plot repopulates the template picker
INST-HP-07 — Create a booking from a template and get the schedule
INST-HP-08 — Create a plan template; it appears in the list and the picker
INST-HP-09 — Edit a template's terms
INST-HP-10 — Toggle a template active/inactive from the list
INST-HP-11 — Restructure a running plan: paid frozen, unpaid replaced
INST-HP-12 — A plan-level audit row records the restructure
INST-HP-13 — Apply a template to a running plan, rebuilding only the unpaid tail
INST-EC-01 — Regenerate a hand-edited plan without confirmation
INST-EC-02 — Regenerate with confirmation rebuilds the schedule
INST-EC-03 — A plan carrying verified payments cannot be deleted
INST-EC-04 — A plan carrying verified payments cannot be regenerated
INST-EC-05 — A paid or part-paid installment cannot be deleted
INST-EC-06 — Switching the plot to another project refetches the picker
INST-EC-07 — An unknown plot_id yields an empty picker, not every template
INST-EC-08 — A 100%-down-payment template errors visibly instead of crashing
INST-EC-09 — Balloon enabled with no installment number
INST-EC-10 — Balloon number beyond the end of the schedule
INST-EC-11 — Balloon enabled with no multiplier, or a multiplier <= 1
INST-EC-12 — Template numeric bounds
INST-EC-13 — A partly-paid installment reduces to the verified amount, not to zero
INST-EC-14 — A count above the 480 cap is refused
INST-EC-15 — A note shorter than 10 characters is refused
INST-EC-16 — due_day outside 1-28 is refused
INST-EC-17 — Restructuring a fully-paid plan is refused cleanly
INST-SEC-01 — accounts may edit a plan but may not delete one
INST-SEC-02 — accounts may add and edit a row but may not delete one
INST-SEC-03 — sales, hr and a portal customer cannot reach any installment route
INST-SEC-04 — Plan delete and regenerate do not mutate on GET
INST-SEC-05 — A foreign project's template is refused with a visible error
INST-SEC-06 — An inactive template is refused on POST, not just hidden on GET
INST-SEC-07 — A portal customer is refused the template endpoint
INST-SEC-08 — An in-use template is undeletable in the UI and on a direct POST
INST-SEC-09 — Toggle-active is POST-only; template delete is management-tier
INST-SEC-10 — Restructure requires management_or_above
INST-SEC-11 — Apply-template requires finance_or_above and is POST-only
INST-SEC-12 — Apply-template refuses a template from another project
INST-SEC-13 — The restructure note is permanent
INST-API-01 — POST /api/installments/ works and the plan assigns the number
INST-API-02 — Omitting the number does not collide with the unique pair
INST-API-03 — PATCH an amount below the verified total is refused
INST-API-04 — PATCH re-derives paid state and flags the plan
INST-API-05 — DELETE an installment with verified payments is refused
INST-API-06 — DELETE a plan is guarded; a clean plan deletes
INST-API-07 — generate_now controls auto-generation
INST-API-08 — DELETE an in-use template is refused
```

51 scenarios: 13 HP, 17 EC, 13 SEC, 8 API.
