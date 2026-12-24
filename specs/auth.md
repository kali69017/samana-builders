# Auth & Profile — Test Plan

> Plan for `specs/auth.md`. Scenario IDs are the contract Phase C test names must match.
> `AUTH-HP-01..05`, `AUTH-EC-01..07` and `AUTH-SEC-01` **retro-document** scenarios already
> automated in `tests/browser/auth.browser.spec.ts`, which shipped before this plan existed;
> the steps below are taken from those tests so the plan and the suite cannot drift.
> `AUTH-EC-08` and `AUTH-SEC-02` are new.

## 1. Scope & roles

The session boundary: login, logout, the brute-force lockout, the two-step password reset
(request a code → verify it and set a new password), and the self-service profile page. Views
are in `core/views.py` (`login_view`, `logout_view`, the password-reset pair, `profile_view`).

Two things make this module distinct from `core`:

- It is the only plan whose scenarios run **unauthenticated**, so it cannot reuse a saved
  session. Each scenario starts from a clean browser context.
- `profile_view` is the historical privilege-escalation surface. The form is now `theme`-only
  (`role` and `is_active` are not user-editable) and `UserProfile.role` is `read_only` on the
  serializer. That fix is asserted in `CORE-SEC-01/02` and `API-SEC-01/02`; this plan covers
  only the legitimate profile edits.

Every role exercises this module — it is the front door. Portal customers land on `/portal/`
rather than `/dashboard/`, and a user with a linked `Employee` lands on `/hr/my-leave/`
(`core/views.py:38-47`).

## 2. Preconditions & fixtures

| Fixture | Needed by | Shape |
|---|---|---|
| `F-AUTH-THROWAWAY` | AUTH-EC-03, EC-04, EC-08 | A **disposable** staff user. These scenarios deactivate an account and trip the lockout, so they must never touch a user other scenarios need |
| `F-AUTH-EMAILED` | AUTH-HP-03, EC-05..07 | A user with a known, valid `email` |
| `F-AUTH-STAFF` | AUTH-HP-01/02/04/05, SEC-01/02 | Any seeded staff identity, e.g. `qa_management` |

Credentials are `admin123` throughout the QA seed. The lockout is **5 failed attempts per 15
minutes**, keyed per account (`core/views.py:59-64`) — which is why `F-AUTH-THROWAWAY` exists
and why this module runs in its own phase.

URLs exercised (relative to `http://127.0.0.1:8000`):

| Path | View | Permission |
|---|---|---|
| `/login/` | `login_view` | public; redirects an authenticated user to their landing page |
| `/logout/` | `logout_view` | authenticated |
| `/password-reset/` | password-reset request | public |
| `/password-reset/verify/` | password-reset verify | public |
| `/profile/` | `profile_view` | authenticated; `theme` + name only |
| `/dashboard/` | `dashboard_view` | used as the post-login assertion target |

Form controls: `/login/` has `name="username"` / `name="password"` and a **Sign In** button
(the `remember` checkbox is decorative and has no `name`). `/password-reset/` has **Work Email
Address** and **Send Verification Code**. `/password-reset/verify/` has **6-Digit Code**,
**New Password**, **Confirm New Password** and **Reset Password**. `/profile/` has **First
Name**, the theme tiles, and **Save Changes**.

| Role | Expected access |
|---|---|
| all staff roles | login → `/dashboard/`; profile editable (theme + name) |
| portal customer | login → `/portal/` |
| user with a linked Employee | login → `/hr/my-leave/` |
| unauthenticated | only `/login/` and the two reset pages |

## 3. Scenario catalog

### HP — happy path

#### AUTH-HP-01 — Valid login lands on the dashboard
- **Preconditions:** a fresh browser context; `F-AUTH-STAFF` credentials.
- **Steps:** GET `/login/`; fill username and password; click **Sign In**.
- **Expected result:** URL becomes `/dashboard/`; the dashboard renders (e.g. the **Total Customers** card is visible); a welcome message naming the user appears.
- **Evidence on failure:** landing anywhere else for a staff role; the dashboard shell rendering with no data.

#### AUTH-HP-02 — Logout clears the session
- **Preconditions:** logged in as `F-AUTH-STAFF`.
- **Steps:** GET `/logout/`; then GET `/dashboard/`.
- **Expected result:** the logout redirects to `/login/` and the **Sign In** button is visible; the subsequent `/dashboard/` request also redirects to `/login/` — the session is genuinely gone, not merely navigated away from.
- **Evidence on failure:** `/dashboard/` still rendering after logout (a live session cookie).

#### AUTH-HP-03 — Reset request renders the verify page for a known email
- **Preconditions:** `F-AUTH-EMAILED`; unauthenticated.
- **Steps:** GET `/password-reset/`; fill **Work Email Address** with that user's email; click **Send Verification Code**.
- **Expected result:** redirect to `/password-reset/verify/`; the **6-Digit Code** field is present; the page echoes the email and confirms *"password reset code has been sent"*. (Whether an email was actually delivered is asserted in Django via `mail.outbox`, not here.)
- **Evidence on failure:** a 500; or the code itself appearing in the page.

#### AUTH-HP-04 — A profile name update persists
- **Preconditions:** logged in as `F-AUTH-STAFF`; note the original first name.
- **Steps:** GET `/profile/`; change **First Name**; **Save Changes**; reload.
- **Expected result:** *"Profile updated successfully!"*; the field holds the new value after a reload. **Restore the original name afterwards.**
- **Evidence on failure:** the value lost on reload; or the save silently accepting a `role` field injected into the POST (that case belongs to `CORE-SEC-01`).

#### AUTH-HP-05 — A theme change applies and persists
- **Preconditions:** logged in as `F-AUTH-STAFF`; note the current theme.
- **Steps:** GET `/profile/`; select a different theme tile (e.g. **Modern Green**); **Save Changes**; reload.
- **Expected result:** *"Profile updated successfully!"*; the new theme's stylesheet is in effect and the tile stays selected after a reload. **Restore the original theme afterwards.**
- **Evidence on failure:** the theme reverting; or the stylesheet not switching despite the saved value.

### EC — edge cases & boundaries

#### AUTH-EC-01 — Empty credentials are rejected
- **Preconditions:** unauthenticated.
- **Steps:** Submit `/login/` with both fields blank.
- **Expected result:** stays on `/login/` with *"Invalid username or password. Please try again."* — the same wording as a wrong password, so no information is disclosed about which field was wrong.
- **Evidence on failure:** a distinct message for a blank username (username enumeration), or a 500.

#### AUTH-EC-02 — A wrong password is rejected
- **Preconditions:** a valid username.
- **Steps:** Submit `/login/` with the right username and a wrong password.
- **Expected result:** stays on `/login/` with the identical *"Invalid username or password."* message. No session created.
- **Evidence on failure:** a message distinguishing "no such user" from "wrong password".

#### AUTH-EC-03 — A deactivated user cannot log in
- **Preconditions:** `F-AUTH-THROWAWAY` with `is_active=False`.
- **Steps:** Submit valid credentials for that user.
- **Expected result:** rejected on `/login/`. (The code carries a distinct *"Your account has been deactivated"* message; the live suite observes the generic invalid-credentials message, so **record which one actually appears** — a deactivated-account message is an enumeration trade-off worth flagging either way.)
- **Evidence on failure:** a deactivated account logging in successfully.

#### AUTH-EC-04 — The account locks out after 5 failed attempts
- **Preconditions:** `F-AUTH-THROWAWAY`, active, not already locked.
- **Steps:** Submit a wrong password **five** times; on the sixth attempt submit the **correct** password.
- **Expected result:** attempts 1-5 each return *"Invalid username or password."*; the sixth returns *"Too many failed attempts. Try again after 15 minutes."* — i.e. the lockout beats a correct password.
- **Evidence on failure:** the sixth attempt succeeding (no lockout), or the lockout tripping before five attempts (a denial-of-service against legitimate users).

#### AUTH-EC-05 — A wrong reset code is rejected
- **Preconditions:** `F-AUTH-EMAILED` has requested a code (AUTH-HP-03).
- **Steps:** On `/password-reset/verify/` enter code `999999`, a valid matching new password pair; **Reset Password**.
- **Expected result:** *"Invalid or expired verification code."*; the password is **unchanged** (confirm by logging in with the old one).
- **Evidence on failure:** the password changed despite a bad code — a complete account-takeover path.

#### AUTH-EC-06 — Mismatched reset passwords are rejected
- **Preconditions:** as above.
- **Steps:** Enter any code with **New Password** and **Confirm New Password** differing.
- **Expected result:** *"Passwords do not match."*; nothing changed.
- **Evidence on failure:** the first value silently winning.

#### AUTH-EC-07 — A reset password below 6 characters is rejected
- **Preconditions:** as above.
- **Steps:** Enter a 5-character password in both fields.
- **Expected result:** *"Password must be at least 6 characters."*; nothing changed.
- **Evidence on failure:** a 5-character password accepted; or the length check running only client-side.

#### AUTH-EC-08 — The lockout window expires and login succeeds again *(new)*
- **Preconditions:** `F-AUTH-THROWAWAY` locked out by AUTH-EC-04.
- **Steps:** Confirm the lockout message; wait out the window (or advance the stored attempt timestamps past 15 minutes against the scratch DB); submit the correct password.
- **Expected result:** login succeeds and lands on the user's normal landing page. The lockout is a **window**, not a permanent disable — nothing in the UI unlocks an account, so a non-expiring lockout would need a DBA to fix.
- **Evidence on failure:** still locked after the window; or the counter never resetting on a *successful* login, so the next single failure re-locks immediately.

### SEC — negative & security

#### AUTH-SEC-01 — `next=` must never redirect off-origin
- **Preconditions:** unauthenticated.
- **Steps:** GET `/login/?next=//evil.example`; log in with valid credentials.
- **Expected result:** lands on `/dashboard/` and the URL **never** contains `evil.example`. Repeat with `?next=https://evil.example`, `?next=/\evil.example` and a percent-encoded variant.
- **Evidence on failure:** any variant navigating off-origin after login — a phishing primitive that carries the user's fresh session.

#### AUTH-SEC-02 — The session id rotates on login *(new)*
- **Preconditions:** a fresh browser context, unauthenticated.
- **Steps:** Load `/login/` and record the `sessionid` cookie (an anonymous session exists because of the CSRF flow). Log in. Record `sessionid` again.
- **Expected result:** the value **differs** after authentication — Django cycles the session key on login. Also confirm the cookie carries `HttpOnly`, and `Secure` whenever `DJANGO_DEBUG=False`.
- **Evidence on failure:** the same `sessionid` before and after login — session fixation: an attacker who plants a known session id on a victim's browser inherits their authenticated session.

## 4. Data isolation rules

- `AUTH-EC-03`, `AUTH-EC-04` and `AUTH-EC-08` **must** use a throwaway user. Tripping the
  lockout on `qa_management` or `admin` would block every other phase for 15 minutes.
- `AUTH-HP-04` and `AUTH-HP-05` mutate a real profile; both restore the original value in the
  same scenario. Record the original in the results ledger before changing it.
- Every scenario here starts from a **fresh browser context** — no stored session, no
  pre-seeded cookies. Clear cookies between scenarios rather than relying on the previous one.
- The reset-code value is never known to the browser, so the reset scenarios can only assert
  the *rejection* paths. A successful end-to-end reset needs the code from `mail.outbox` and
  therefore belongs to the Django suite.

## 5. Coverage checklist (for the master map)

```
AUTH-HP-01 — Valid login lands on the dashboard
AUTH-HP-02 — Logout clears the session
AUTH-HP-03 — Reset request renders the verify page for a known email
AUTH-HP-04 — A profile name update persists
AUTH-HP-05 — A theme change applies and persists
AUTH-EC-01 — Empty credentials are rejected
AUTH-EC-02 — A wrong password is rejected
AUTH-EC-03 — A deactivated user cannot log in
AUTH-EC-04 — The account locks out after 5 failed attempts
AUTH-EC-05 — A wrong reset code is rejected
AUTH-EC-06 — Mismatched reset passwords are rejected
AUTH-EC-07 — A reset password below 6 characters is rejected
AUTH-EC-08 — The lockout window expires and login succeeds again
AUTH-SEC-01 — next= must never redirect off-origin
AUTH-SEC-02 — The session id rotates on login
```

15 scenarios: 5 HP, 8 EC, 2 SEC. (13 retro-documented from the live suite, 2 new.)
