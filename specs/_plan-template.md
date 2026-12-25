# <Module> — Test Plan

> Template for `specs/<app>.md`. Scenario IDs are the contract Phase C test names must match.

## 1. Scope & roles
- One paragraph: what this plan covers.
- Roles that exercise it (and which are expected to be denied).

## 2. Preconditions & fixtures
- Seed data / roles needed (how to create cleanly; timestamped unique values).
- URLs exercised (relative to http://127.0.0.1:8000).

## 3. Scenario catalog
Grouped by category. Each scenario: **ID**, **Title**, **Preconditions**, **Steps**, **Expected result**, **Evidence on failure**.

Categories:
- `HP` — happy path
- `EC` — edge case / boundary
- `SEC` — negative & security (auth, authorization, IDOR, injection)
- `API` — API contract (only where the module exposes DRF endpoints)

Scenario ID convention: `<APP>-<CATEGORY>-<NN>`, e.g. `CUS-HP-01`, `BOOK-EC-03`, `PAY-SEC-02`, `HR-API-01`.
App prefixes: CORE, CUS, PROP, BOOK, PAY, FIN, EXP, HR, NOTIF, AI, API, FE, INST, PERM, AUTH, DASH, LEAD, AGT.

Numbering is contiguous from `01` within each `<APP>-<CATEGORY>` pair. Before adding a
scenario, take the next free number — `specs/README.md` lists the modules and
`grep -hoE '^(#### |\*\*)<APP>-<CAT>-[0-9]+' specs/<app>.md | sort -u | tail -1` gives the
current maximum. Never renumber an existing ID: Playwright test titles are keyed to them
(`tests/CONVENTIONS.md`).

## 4. Data isolation rules
- What is unique/timestamped so tests never depend on each other; what to clean up.

## 5. Coverage checklist (for the master map)
List of scenario IDs, one line each, ready to paste into TEST_PLAN.md.
