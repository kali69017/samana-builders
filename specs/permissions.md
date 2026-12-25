# Permissions — Test Plan

> Plan for `specs/permissions.md`. Scenario IDs are the contract Phase C test names must match.
> Covers the per-user granular permission system shipped 2026-12 (`core/capabilities.py`,
> `core.UserPermission`, `/users/<pk>/permissions/`).

## 1. Scope & roles

Roles are now **defaults, not limits**. Each of the ~46 capabilities in
`core/capabilities.py` carries the role tuple that gets it by default; `ROLE_DEFAULTS` is
*derived* from those tuples, so a user with no override rows behaves exactly as their role
always did. A `UserPermission` row is a per-user deviation — `grant` (a capability their role
does not get) or `revoke` (one it does).

Three properties make this plan unlike the other module plans:

1. **The actor is always `super_admin`.** `/users/<pk>/permissions/` is `super_admin_required`,
   and the route is deliberately outside the capability system itself
   (`UNGOVERNED_URL_NAMES`), so it cannot be granted away to a lower role.
2. **"Inherit from role" is the absence of a row, not a third checkbox value.** The form posts
   only the ticked `capabilities`; the view diffs each code against the role default and stores
   a row only where they differ. Un-ticking and re-ticking must therefore *delete* the row, not
   write a `grant`. Several EC scenarios exist purely to pin that.
3. **A third of the plan is about who may not be edited.** Four target classes are refused
   outright (`core/views_permissions.py:31-48`), and each refusal has a distinct reason.

Expected to be denied as the **actor**: every role including `admin` and `management`.
Refused as the **target**: yourself, another super_admin, a Django superuser, and any user
without a `UserProfile`.

Web denials are **`302 → /users/` or `/dashboard/` with a message**, never 403.

## 2. Preconditions & fixtures

`tests/fixtures/seed_roles.py` must be extended first — see `specs/MANUAL_RUN.md`. This plan
needs identities the stock seed does not create:

| Identity | Role | Used as |
|---|---|---|
| `qa_super` | `super_admin` | the actor in every scenario |
| `qa_super2` | `super_admin` | target for PERM-SEC-02 |
| `qa_target` | `sales` | the standard edit target (HP + EC) |
| `qa_staff` | `staff` | the sparsest default set, for the grid-rendering scenario |
| `qa_admin` | `admin` | denied actor, PERM-SEC-05 |
| `qa_management`, `qa_accounts` | seeded | denied actors, PERM-SEC-05 |
| `qa_noprofile` | *(UserProfile deleted)* | target for PERM-SEC-04 |
| `admin` | Django superuser | target for PERM-SEC-03 |

**`admin` cannot be the actor for any of these.** `request_allows` returns `True` for any
`is_superuser` before any role or capability lookup (`core/permissions.py:88`), so every denial
asserted against `admin` would pass vacuously.

Capability used throughout as the worked example: **`records.delete`** (default: management and
above) and **`installments.view`** (default: finance roles). Both have an obvious, checkable
consequence — a Delete button and the Finance sidebar section.

URLs exercised (relative to `http://127.0.0.1:8000`):

| Path | View | Permission |
|---|---|---|
| `/users/` | `users_view` | `can_view_users`; carries the row action **🔐 Permissions** |
| `/users/<pk>/permissions/` | `user_permissions_view` | `super_admin_required` |

There is no sidebar link; the page is reachable only from `/users/`. There is no API endpoint
for `UserPermission` — the web form is the only write path.

| Role (actor) | Expected access |
|---|---|
| super_admin (or Django superuser) | full |
| admin, management, accounts, sales, hr, staff, portal customer | denied |

## 3. Scenario catalog

### HP — happy path

#### PERM-HP-01 — The grid renders grouped, with the four summary counts
- **Preconditions:** logged in as `qa_super`; target `qa_target` (sales) has no override rows.
- **Steps:** GET `/users/`; click **🔐 Permissions** on `qa_target`'s row.
- **Expected result:** heading *"Permissions — <name>"*. Cards appear in `GROUP_ORDER` (General, CRM, Projects, Sales, Finance, HR, AI, Admin); each row shows `Allow | Capability | Code | Status`. Stat labels read **Role (supplies the defaults)** = Sales, **Capabilities in effect**, **Extra grants** = 0, **Revoked from role** = 0. Every box that is ticked corresponds to a sales default, and each row's Status reads *"Role default: on"* or *"off"* — not "Granted" or "Revoked" — because there are no overrides yet.
- **Evidence on failure:** boxes reflecting raw defaults rather than *effective* state; a capability missing from every group; counts disagreeing with the ticks.

#### PERM-HP-02 — Grant a capability the role does not have
- **Preconditions:** `qa_target` is sales, so `installments.view` is **off** by default; confirm they are denied `/installment-plans/` first.
- **Steps:** On the permissions page tick `cap_installments.view`; **Save Permissions**. Then log in as `qa_target` and open `/installment-plans/`.
- **Expected result:** message *"Permissions updated: 1 granted, 0 revoked, 0 reset to default."*; **Extra grants** becomes 1; the row's Status reads *"Granted (not a Sales default)"*. `qa_target` can now open `/installment-plans/` **and** sees the Finance sidebar entry. An AuditLog row records the grant.
- **Evidence on failure:** the sidebar item appearing but the route still denied (or the reverse) — the grant must drive both.

#### PERM-HP-03 — Revoke a capability the role does have
- **Preconditions:** target `qa_management`, whose role gets `records.delete`; confirm a Delete control is visible to them somewhere first (e.g. an installment plan).
- **Steps:** As `qa_super`, un-tick `cap_records.delete` for `qa_management`; save. Then log in as `qa_management` and revisit that page.
- **Expected result:** *"0 granted, 1 revoked, 0 reset to default."*; **Revoked from role** becomes 1; Status reads *"Revoked (is a Management default)"*. The Delete control is gone **and** a direct POST to the delete URL redirects to `/dashboard/` with a permission message.
- **Evidence on failure:** the button hidden but the URL still working — cosmetic-only revocation.

#### PERM-HP-04 — Reset clears every override
- **Preconditions:** `qa_target` carries at least two overrides from PERM-HP-02/03.
- **Steps:** Click **Reset to Sales defaults** and accept the confirm.
- **Expected result:** the confirm text names the exact override count and the username; afterwards **Extra grants** and **Revoked from role** are both 0, every box matches the sales defaults, no `UserPermission` row remains for that user, and the message names how many were cleared.
- **Evidence on failure:** some overrides surviving; the counts not returning to zero.

### EC — edge cases & boundaries

#### PERM-EC-01 — Ticking a box that is already a role default stores nothing
- **Preconditions:** `qa_target` (sales) with no overrides.
- **Steps:** Open the page, change nothing, **Save Permissions**. Then tick a box that is already ticked (a no-op) and save again.
- **Expected result:** *"No changes were made."* both times; zero `UserPermission` rows; **Extra grants** and **Revoked from role** stay 0.
- **Evidence on failure:** a `grant` row written for a capability the role already has — it would then survive a role change and silently become a real deviation.

#### PERM-EC-02 — Un-tick then re-tick returns the capability to *inherit*
- **Preconditions:** `qa_management` with `records.delete` revoked (from PERM-HP-03).
- **Steps:** Re-tick `cap_records.delete`; save.
- **Expected result:** the message counts it under **reset to default**, not under *granted*; the `UserPermission` row is **deleted**, not flipped to `grant`; Status returns to *"Role default: on"*; **Revoked from role** returns to 0.
- **Evidence on failure:** a `grant` row left behind. The user would keep the capability even after a role change that should have removed it — the single most likely silent bug in this design.

#### PERM-EC-03 — Changing the target's role re-inherits everything never deviated from
- **Preconditions:** `qa_target` is sales with exactly one override: `installments.view` granted.
- **Steps:** Edit the user and change their role to `accounts` (for whom `installments.view` is already a default). Reopen the permissions page.
- **Expected result:** every non-deviated capability now follows the **accounts** defaults. The one override row still exists but is now redundant; the page should show it as a grant of something already default, or normalise it — either way the *effective* set must equal the accounts defaults, with no capability lost or doubled.
- **Evidence on failure:** the effective set still reflecting sales; or the stale `grant` row making a capability un-revokable later.

#### PERM-EC-04 — An unknown capability code in the POST is ignored
- **Preconditions:** `qa_super` on `qa_target`'s page.
- **Steps:** Submit the form with an extra `capabilities=not.a.real.capability` value injected.
- **Expected result:** the save succeeds, the bogus code is silently dropped, no `UserPermission` row is created for it, and no 500. Real selections in the same POST still apply.
- **Evidence on failure:** a 500, or a junk row stored that then appears in the grid or breaks `effective_capabilities()`.

#### PERM-EC-05 — Reset with nothing to clear
- **Preconditions:** a target with zero overrides.
- **Steps:** Click **Reset to <Role> defaults**.
- **Expected result:** info message *"There were no overrides to clear."*; no AuditLog row written for a no-op.
- **Evidence on failure:** a success message implying work was done, or a spurious audit entry.

### SEC — negative & security

#### PERM-SEC-01 — A super_admin cannot edit their own permissions
- **Preconditions:** logged in as `qa_super`.
- **Steps:** GET `/users/<qa_super pk>/permissions/` directly (the row action is not rendered for yourself).
- **Expected result:** redirect to `/users/` with a message explaining you cannot edit your own permissions. No grid rendered.
- **Evidence on failure:** the page rendering — a super_admin could revoke their own access and lock the system's last administrator out.

#### PERM-SEC-02 — Another super_admin's permissions cannot be edited
- **Preconditions:** `qa_super` acting, `qa_super2` as target.
- **Steps:** GET `/users/<qa_super2 pk>/permissions/`.
- **Expected result:** redirect to `/users/` with a message naming the reason. No grid; no rows writable.
- **Evidence on failure:** one super_admin able to strip another's capabilities — a lateral privilege attack between peers.

#### PERM-SEC-03 — A Django superuser target is refused
- **Preconditions:** the `admin` account (`is_superuser=True`).
- **Steps:** GET `/users/<admin pk>/permissions/`.
- **Expected result:** redirect with a message saying a Django superuser bypasses the permission system entirely, so editing rows would have no effect.
- **Evidence on failure:** the grid rendering and accepting saves that do nothing — misleading, because `request_allows` short-circuits on `is_superuser` before any capability lookup.

#### PERM-SEC-04 — A user with no profile is refused
- **Preconditions:** `qa_noprofile` (no `UserProfile`).
- **Steps:** GET `/users/<qa_noprofile pk>/permissions/`.
- **Expected result:** redirect with a message saying a role must be assigned first — there are no defaults to deviate from without one.
- **Evidence on failure:** a 500 from a missing `profile` attribute, or a grid with every box blank that silently writes grants.

#### PERM-SEC-05 — No role below super_admin can reach the page
- **Preconditions:** `qa_admin` (role admin), `qa_management`, `qa_accounts`, `qa_sales`, `qa_hr`, `qa_customer`.
- **Steps:** For each identity: GET `/users/` and look for the **🔐 Permissions** action, then GET `/users/<qa_target pk>/permissions/` directly, then POST a payload granting `records.delete`.
- **Expected result:** the action is never rendered; every GET redirects to `/dashboard/` with a permission message; every POST changes nothing. Verify by re-reading `qa_target`'s override count as `qa_super`.
- **Evidence on failure:** a role-`admin` user granting themselves `records.delete` — vertical privilege escalation. This is the highest-severity scenario in the plan.

#### PERM-SEC-06 — A revoked capability is enforced on the route, not merely hidden
- **Preconditions:** PERM-HP-03 has revoked `records.delete` from `qa_management`.
- **Steps:** As `qa_management`, for each surface that capability governs (installment plan delete, installment delete, plan-template delete, customer delete) check the control is absent, then POST directly to each URL.
- **Expected result:** every POST redirects to `/dashboard/` with a permission message and nothing is deleted. The capability is resolved from `request.resolver_match.url_name`, so the enforcement is in the decorator, not the template.
- **Evidence on failure:** any one of those URLs still deleting. Because no decorator call site changed when this system shipped, a missing registry entry would show up exactly here.

## 4. Data isolation rules

- Only ever edit `qa_target`, `qa_management`, `qa_staff` — never `admin` and never `qa_super`.
- **Every scenario that writes an override must undo it**, via **Reset to defaults**, before the
  next scenario runs. A stray grant silently invalidates every role assertion in every other
  plan, which is why this module runs **last** in the execution order.
- PERM-EC-03 changes a user's *role*; restore it to `sales` immediately afterwards.
- Capability codes are stable strings; no timestamped data is needed. Record the before/after
  override count for each scenario in the results ledger so drift is detectable.

## 5. Coverage checklist (for the master map)

```
PERM-HP-01 — The grid renders grouped, with the four summary counts
PERM-HP-02 — Grant a capability the role does not have
PERM-HP-03 — Revoke a capability the role does have
PERM-HP-04 — Reset clears every override
PERM-EC-01 — Ticking a box that is already a role default stores nothing
PERM-EC-02 — Un-tick then re-tick returns the capability to inherit
PERM-EC-03 — Changing the target's role re-inherits everything never deviated from
PERM-EC-04 — An unknown capability code in the POST is ignored
PERM-EC-05 — Reset with nothing to clear
PERM-SEC-01 — A super_admin cannot edit their own permissions
PERM-SEC-02 — Another super_admin's permissions cannot be edited
PERM-SEC-03 — A Django superuser target is refused
PERM-SEC-04 — A user with no profile is refused
PERM-SEC-05 — No role below super_admin can reach the page
PERM-SEC-06 — A revoked capability is enforced on the route, not merely hidden
```

15 scenarios: 4 HP, 5 EC, 6 SEC.
