import { test, expect, APIRequestContext, Page } from '@playwright/test';
import { loginViaApi, ROLES } from '../helpers/auth';
import { accountHeadByCode, ledgerRowsFor } from '../helpers/ledger';
import { financeAccounts } from '../helpers/accounts';

/**
 * Finance module E2E (specs/finance.md, 34 scenarios: FIN-HP-*, FIN-EC-*,
 * FIN-SEC-*, FIN-API-*).
 *
 * Split of tools:
 *  - `request` + `loginViaApi` for API/ledger data-plane checks.
 *  - `page` for the office / expense / cost / budget UI flows.
 *
 * Confirmed bugs (docs/qa/findings-confirmed.md F3 — the finance read-open) are
 * written RED on purpose: they assert the CORRECT behaviour and fail today.
 * The edge-case "observed bug" scenarios (FIN-EC-*) assert the CURRENT (buggy)
 * behaviour so they PASS, each tagged with a `KNOWN BUG` comment.
 */

type Role = keyof typeof ROLES;

// Contexts created by hand must reach THIS instance's server. `baseURL` is a
// test-scoped option, so capture it in a beforeEach. (It was hard-coded to
// :8000, which is a DIFFERENT database — and in a multi-instance run, somebody
// else's.)
let BASE = process.env.PW_BASE_URL ?? 'http://127.0.0.1:8000';
test.beforeEach(async ({ baseURL: configuredBaseURL }) => {
  if (configuredBaseURL) BASE = configuredBaseURL;
});

interface Ctx {
  request: APIRequestContext;
  token: string;
}

// ─────────────────────────────────────────────────────────────────────────────
// Helpers
// ─────────────────────────────────────────────────────────────────────────────

/** Unique timestamped fixture name. */
function qa(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.floor(Math.random() * 1_000_000)}`;
}

/** YYYY-MM-DD for `expense_date` / `cost_date`. */
function today(): string {
  return new Date().toISOString().slice(0, 10);
}

const csrf = (token: string) => ({ 'X-CSRFToken': token });

// Tracked so `apiLogin` can keep the browser page's session alive (see below).
let currentPage: Page | null = null;
test.beforeEach(async ({ page }) => { currentPage = page; });
test.afterEach(() => { currentPage = null; });

/**
 * Log in via API and return a FRESH CSRF token. `loginViaApi` returns the token
 * read BEFORE login, but Django rotates the CSRF token during `auth_login`, so
 * we re-read the cookie to obtain the token that matches the logged-in session.
 */
async function apiLogin(request: APIRequestContext, role: Role): Promise<string> {
  await loginViaApi(request, role);
  const state = await request.storageState();
  // The `page` fixture's saved storageState shares the SAME Django user as the
  // API context, and `login()` calls `session.cycle_key()` — which DELETES the
  // previous session row. So logging the API context in silently logs the page
  // out (HEALING.md pattern 6). Push the live session onto the page instead of
  // trusting the file on disk.
  if (currentPage) await currentPage.context().addCookies(state.cookies);
  const cookie = state.cookies.find((c) => c.name === 'csrftoken');
  return cookie ? cookie.value : '';
}

/**
 * Re-authenticate the browser page as a specific role (used by the accounts flows).
 *
 * The cookies are cleared FIRST. Django's `auth.login()` calls
 * `request.session.flush()` when the existing session belongs to a different
 * user — and flush DELETES that session row. The page is carrying the admin
 * session the `request` fixture is also using, so logging the page in as
 * `accounts` without clearing first silently logs the API context out, and every
 * later `request.get()` comes back `{"detail": "Authentication credentials were
 * not provided."}` instead of a list.
 */
async function loginPageAs(page: Page, role: Role): Promise<void> {
  await page.context().clearCookies();
  await loginViaApi(page.request, role);
}

// — fixtures (create via API, admin or finance role) —

async function createOffice(ctx: Ctx, name: string, officeType = 'head_office'): Promise<number> {
  const res = await ctx.request.post('/api/offices/', {
    data: { name, office_type: officeType, address: 'QA address', is_active: true },
    headers: csrf(ctx.token),
  });
  expect(res.status(), await res.text()).toBe(201);
  return (await res.json()).id as number;
}

async function createCategory(ctx: Ctx, name: string, categoryType = 'rent'): Promise<number> {
  const res = await ctx.request.post('/api/expense-categories/', {
    data: { name, category_type: categoryType, is_active: true },
    headers: csrf(ctx.token),
  });
  expect(res.status(), await res.text()).toBe(201);
  return (await res.json()).id as number;
}

async function createProject(ctx: Ctx, name: string): Promise<number> {
  const res = await ctx.request.post('/api/projects/', {
    data: {
      // A project needs at least one phase unless its status is `coming_soon`
      // (properties/serializers.py: "A project must have at least one phase
      // unless its status is Coming Soon"). These fixtures predate that rule,
      // which is why every one of them got a 400. The phase mirrors the
      // project's status so a Completed/Inactive project never carries a
      // Booking Open phase, which is separately refused. `total_plots` is
      // derived from the phase sum, so the project-level value is ignored.
      name, location: 'QA Location', status: 'booking_open',
      phases: [{ name: 'P1', phase_number: 1, total_plots: 200, status: 'booking_open', price_per_marla: '100' }],
    },
    headers: csrf(ctx.token),
  });
  expect(res.status(), await res.text()).toBe(201);
  return (await res.json()).id as number;
}

/**
 * Create an office expense.
 *
 * Two things changed under this helper and both are deliberate app behaviour:
 *  - `expense_account` (a leaf under Expenses) and `paid_from` (a cash/bank leaf
 *    matching `payment_method`) are now REQUIRED on create — see
 *    `finance/accounting.py::validate_expense_account` / `validate_cash_bank_account`.
 *  - `status` is READ-ONLY on the serializer, so a create always lands `pending`.
 *    `o.status` is therefore a TARGET state, reached through the real
 *    approve → pay workflow rather than written straight into the row.
 */
async function createExpense(
  ctx: Ctx,
  o: { office: number; category: number; amount: string; date: string; status?: string },
): Promise<number> {
  const accounts = await financeAccounts(ctx.request);
  const res = await ctx.request.post('/api/office-expenses/', {
    data: {
      office: o.office,
      category: o.category,
      amount: o.amount,
      expense_date: o.date,
      payment_method: 'bank_transfer',
      expense_account: accounts.officeExpenses,
      paid_from: accounts.bank,
    },
    headers: csrf(ctx.token),
  });
  expect(res.status(), await res.text()).toBe(201);
  const id = (await res.json()).id as number;
  if (o.status === 'approved' || o.status === 'paid') {
    await ctx.request.post(`/api/office-expenses/${id}/approve/`, { headers: csrf(ctx.token) });
  }
  if (o.status === 'paid') {
    await ctx.request.post(`/api/office-expenses/${id}/pay/`, { headers: csrf(ctx.token) });
  }
  return id;
}

/** As `createExpense`, for project costs (payment_method defaults to cash). */
async function createCost(
  ctx: Ctx,
  o: { project: number; amount: string; date: string; status?: string; costCategory?: string },
): Promise<number> {
  const accounts = await financeAccounts(ctx.request);
  const res = await ctx.request.post('/api/project-costs/', {
    data: {
      project: o.project,
      cost_category: o.costCategory ?? 'material',
      amount: o.amount,
      cost_date: o.date,
      payment_method: 'cash',
      expense_account: accounts.projectCosts,
      paid_from: accounts.cash,
    },
    headers: csrf(ctx.token),
  });
  expect(res.status(), await res.text()).toBe(201);
  const id = (await res.json()).id as number;
  if (o.status === 'approved' || o.status === 'paid') {
    await ctx.request.post(`/api/project-costs/${id}/approve/`, { headers: csrf(ctx.token) });
  }
  if (o.status === 'paid') {
    await ctx.request.post(`/api/project-costs/${id}/pay/`, { headers: csrf(ctx.token) });
  }
  return id;
}

/**
 * Drive an office expense to paid through the API. The status field is read-only
 * on the serializer, so a create payload alone does not guarantee a posted
 * voucher; approve then pay does. Safe to call on an already-paid record.
 */
async function postOfficeExpense(ctx: Ctx, id: number): Promise<void> {
  await ctx.request.post(`/api/office-expenses/${id}/approve/`, { headers: csrf(ctx.token) });
  await ctx.request.post(`/api/office-expenses/${id}/pay/`, { headers: csrf(ctx.token) });
}

/** Drive a project cost to paid. Safe to call on an already-paid record. */
async function postProjectCost(ctx: Ctx, id: number): Promise<void> {
  await ctx.request.post(`/api/project-costs/${id}/approve/`, { headers: csrf(ctx.token) });
  await ctx.request.post(`/api/project-costs/${id}/pay/`, { headers: csrf(ctx.token) });
}

// Ledger reads (Voucher API)
// The old transaction CRUD endpoint is removed. ledgerRowsFor reads posted
// vouchers and adapts them to the row shape used by these assertions.

// — cleanup registry (drained in afterEach as admin) —

let cleanups: Array<(ctx: Ctx) => Promise<void>> = [];

function regObject(path: string): void {
  cleanups.push(async (ctx) => {
    await ctx.request.delete(path, { headers: csrf(ctx.token) });
  });
}

/**
 * Auto-generated vouchers cannot be deleted, so there is no ledger cleanup.
 * Kept as a documented no-op so call sites show which source was posted.
 */
function regLedger(_transactionType: string, _referenceType: string, _referenceId: number): void {
  /* Vouchers are immutable; nothing to remove. */
}

test.beforeEach(() => {
  cleanups = [];
});

test.afterEach(async ({ request }) => {
  if (cleanups.length === 0) return;
  let token: string;
  try {
    token = await apiLogin(request, 'admin');
  } catch {
    return;
  }
  const ctx: Ctx = { request, token };
  for (const fn of [...cleanups].reverse()) {
    try {
      await fn(ctx);
    } catch {
      /* cleanup is best-effort */
    }
  }
});

/**
 * Expand every auto-collapsed table on the page.
 *
 * `static/js/erp.js` collapses any `table.sortable tbody` with more than 5 rows
 * to its first 5 and adds a "View More" toggle. A freshly created fixture sorts
 * past that cut-off as soon as the database has a few rows, so a row that IS
 * rendered reads as `hidden`. Expand before asserting on list content.
 */
async function expandTables(page: Page): Promise<void> {
  const toggles = page.getByRole('button', { name: 'View More' });
  for (let i = 0; i < (await toggles.count()); i++) {
    const btn = toggles.nth(i);
    if (await btn.isVisible().catch(() => false)) await btn.click();
  }
}

// — UI flows (role/label locators; selects have unassociated labels, so use name=) —

async function uiCreateOffice(
  page: Page,
  name: string,
  officeType: 'head_office' | 'branch',
  address: string,
): Promise<void> {
  await page.goto('/finance/offices/create/');
  await page.getByLabel('Name').fill(name);
  await page.locator('select[name="office_type"]').selectOption(officeType);
  await page.getByLabel('Address').fill(address);
  await page.getByRole('button', { name: 'Create' }).click();
  await expect(page).toHaveURL(/\/finance\/offices\/$/);
}

// `status` is no longer a field on OfficeExpenseForm / ProjectCostForm — a UI
// create always lands `pending` and the approve → pay buttons move it on. The
// account links below are required by both forms (`finance/forms.py`).
const EXPENSE_ACCOUNT_LABEL = '5.1.1 - Office Expenses';
const PROJECT_COST_ACCOUNT_LABEL = '5.1.2 - Project Costs';
const BANK_LABEL = '1.1.1.2 - Bank';
const CASH_LABEL = '1.1.1.1 - Cash';

async function uiCreateExpense(
  page: Page,
  o: { office: string; category: string; amount: string; date: string; paidTo?: string },
): Promise<void> {
  await page.goto('/finance/office-expenses/create/');
  // Office options render as "Name (Head Office)" (Office.__str__).
  await page.locator('select[name="office"]').selectOption({ label: `${o.office} (Head Office)` });
  await page.locator('select[name="category"]').selectOption({ label: o.category });
  await page.locator('select[name="payment_method"]').selectOption('bank_transfer');
  await page.locator('select[name="expense_account"]').selectOption({ label: EXPENSE_ACCOUNT_LABEL });
  await page.locator('select[name="paid_from"]').selectOption({ label: BANK_LABEL });
  await page.getByLabel('Amount').fill(o.amount);
  await page.getByLabel('Expense date').fill(o.date);
  if (o.paidTo) await page.getByLabel('Paid to').fill(o.paidTo);
  await page.getByRole('button', { name: 'Create' }).click();
  // Anchored: a validation failure re-renders `/finance/office-expenses/create/`,
  // which an unanchored regex would happily match.
  await expect(page).toHaveURL(/\/finance\/office-expenses\/$/);
}

async function uiCreateCost(
  page: Page,
  o: { project: string; amount: string; date: string; costCategory?: string },
): Promise<void> {
  await page.goto('/finance/project-costs/create/');
  await page.locator('select[name="project"]').selectOption({ label: o.project });
  if (o.costCategory) await page.locator('select[name="cost_category"]').selectOption(o.costCategory);
  await page.locator('select[name="payment_method"]').selectOption('cash');
  await page.locator('select[name="expense_account"]').selectOption({ label: PROJECT_COST_ACCOUNT_LABEL });
  await page.locator('select[name="paid_from"]').selectOption({ label: CASH_LABEL });
  await page.getByLabel('Amount').fill(o.amount);
  await page.getByLabel('Cost date').fill(o.date);
  await page.getByRole('button', { name: 'Create' }).click();
  await expect(page).toHaveURL(/\/finance\/project-costs\/$/);
}

async function uiEditExpense(
  page: Page,
  expenseId: number,
  updates: { amount?: string; date?: string },
): Promise<void> {
  await page.goto(`/finance/office-expenses/${expenseId}/edit/`);
  if (updates.amount !== undefined) await page.getByLabel('Amount').fill(updates.amount);
  if (updates.date !== undefined) await page.getByLabel('Expense date').fill(updates.date);
  await page.getByRole('button', { name: 'Update' }).click();
  await expect(page).toHaveURL(/\/finance\/office-expenses\/$/);
}

async function uiEditCost(
  page: Page,
  costId: number,
  updates: { amount?: string; date?: string },
): Promise<void> {
  await page.goto(`/finance/project-costs/${costId}/edit/`);
  if (updates.amount !== undefined) await page.getByLabel('Amount').fill(updates.amount);
  if (updates.date !== undefined) await page.getByLabel('Cost date').fill(updates.date);
  await page.getByRole('button', { name: 'Update' }).click();
  await expect(page).toHaveURL(/\/finance\/project-costs\/$/);
}

// ─────────────────────────────────────────────────────────────────────────────
// FIN-HP — happy paths (admin UI + API verification)
// ─────────────────────────────────────────────────────────────────────────────
test.describe('FIN-HP — happy paths', () => {
  test('FIN-HP-01 — Create office', async ({ page, request }) => {
    const token = await apiLogin(request, 'admin');
    const name = qa('QA-HO');
    await uiCreateOffice(page, name, 'head_office', 'QA Head Office address');

    // Office row persisted, listed on the offices page.
    await page.goto('/finance/offices/');
    await expandTables(page);
    await expect(page.getByText(name)).toBeVisible();

    // Verify via API and register cleanup.
    const list = await request.get('/api/offices/');
    const body = await list.json();
    const office = body.find((o: any) => o.name === name);
    expect(office, 'office should be persisted').toBeTruthy();
    expect(office.office_type).toBe('head_office');
    regObject(`/api/offices/${office.id}/`);
  });

  test('FIN-HP-02 — Office expense created in the UI lands pending, then posts exactly one ledger row', async ({
    page,
    request,
  }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const officeName = qa('QA-HO');
    const categoryName = qa('QA-Rent');
    const officeId = await createOffice(ctx, officeName);
    const categoryId = await createCategory(ctx, categoryName);
    regObject(`/api/offices/${officeId}/`);
    regObject(`/api/expense-categories/${categoryId}/`);

    await uiCreateExpense(page, {
      office: officeName,
      category: categoryName,
      amount: '25000.00',
      date: today(),
    });

    const exps = await request.get(`/api/office-expenses/?office=${officeId}`);
    const expBody = await exps.json();
    const exp = expBody[0];
    // `status` is not a form field and is read-only on the serializer: a UI create
    // can no longer post money straight out of the ledger (see FIN-EC-05).
    expect(exp.status).toBe('pending');
    regObject(`/api/office-expenses/${exp.id}/`);
    regLedger('office_expense', 'OfficeExpense', exp.id);
    expect(await ledgerRowsFor(request, 'OfficeExpense', exp.id)).toHaveLength(0);

    await postOfficeExpense(ctx, exp.id);
    expect((await (await request.get(`/api/office-expenses/${exp.id}/`)).json()).status).toBe('paid');

    const rows = await ledgerRowsFor(request, 'OfficeExpense', exp.id);
    expect(rows.length).toBe(1);
    expect(rows[0].amount).toBe('25000.00');
    expect(rows[0].direction).toBe('out');
    expect(rows[0].transaction_type).toBe('office_expense');
    expect(rows[0].narration).toContain(categoryName);
    expect(rows[0].date).toBe(today());
  });

  test('FIN-HP-03 — Approve then Pay office expense posts ledger exactly once (idempotent)', async ({
    page,
    request,
  }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const officeName = qa('QA-HO');
    const categoryName = qa('QA-Rent');
    const officeId = await createOffice(ctx, officeName);
    const categoryId = await createCategory(ctx, categoryName);
    const expenseId = await createExpense(ctx, {
      office: officeId,
      category: categoryId,
      amount: '25000.00',
      date: today(),
      status: 'pending',
    });
    regObject(`/api/offices/${officeId}/`);
    regObject(`/api/expense-categories/${categoryId}/`);
    regObject(`/api/office-expenses/${expenseId}/`);
    regLedger('office_expense', 'OfficeExpense', expenseId);

    // Approve: status approved, no ledger row yet.
    await page.goto('/finance/office-expenses/');
    await expandTables(page);
    await page.getByRole('row', { name: officeName }).getByRole('button', { name: 'Approve' }).click();
    // The approve redirects back to the same list URL, so poll the API state
    // instead of asserting on the (unchanged) URL.
    await expect
      .poll(async () => (await (await request.get(`/api/office-expenses/${expenseId}/`)).json()).status)
      .toBe('approved');
    expect(await ledgerRowsFor(request, 'OfficeExpense', expenseId)).toHaveLength(0);

    // Pay (accept the JS confirm on the form).
    await page.goto('/finance/office-expenses/');
    await expandTables(page);
    page.once('dialog', (d) => d.accept());
    await page.getByRole('row', { name: officeName }).getByRole('button', { name: 'Pay' }).click();
    await expect
      .poll(async () => (await (await request.get(`/api/office-expenses/${expenseId}/`)).json()).status)
      .toBe('paid');

    expect(await ledgerRowsFor(request, 'OfficeExpense', expenseId)).toHaveLength(1);

    // Double pay via API — still exactly one row (idempotent).
    await request.post(`/api/office-expenses/${expenseId}/pay/`, { headers: csrf(token) });
    expect(await ledgerRowsFor(request, 'OfficeExpense', expenseId)).toHaveLength(1);
  });

  test('FIN-HP-04 — Project cost created in the UI lands pending, then posts on approve → pay', async ({
    page,
    request,
  }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const projectName = qa('QA-Proj');
    const projectId = await createProject(ctx, projectName);
    regObject(`/api/projects/${projectId}/`);

    await uiCreateCost(page, { project: projectName, amount: '40000.00', date: today() });

    const costs = await request.get(`/api/project-costs/?project=${projectId}`);
    const costBody = await costs.json();
    const cost = costBody[0];
    // `ProjectCost.status` defaults to `pending` (migration finance/0005) and is
    // read-only on both the form and the serializer, so nothing posts on create.
    expect(cost.status).toBe('pending');
    regObject(`/api/project-costs/${cost.id}/`);
    regLedger('project_cost', 'ProjectCost', cost.id);
    expect(await ledgerRowsFor(request, 'ProjectCost', cost.id)).toHaveLength(0);

    await postProjectCost(ctx, cost.id);
    expect((await (await request.get(`/api/project-costs/${cost.id}/`)).json()).status).toBe('paid');

    const rows = await ledgerRowsFor(request, 'ProjectCost', cost.id);
    expect(rows.length).toBe(1);
    expect(rows[0].amount).toBe('40000.00');
    expect(rows[0].direction).toBe('out');
    expect(rows[0].transaction_type).toBe('project_cost');
  });

  test('FIN-HP-05 — Project budget: remaining = total − paid costs', async ({ page, request }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const projectName = qa('QA-Proj');
    const projectId = await createProject(ctx, projectName);
    const costId = await createCost(ctx, {
      project: projectId,
      amount: '40000.00',
      date: today(),
      status: 'paid',
    });
    regObject(`/api/projects/${projectId}/`);
    regObject(`/api/project-costs/${costId}/`);
    regLedger('project_cost', 'ProjectCost', costId);
    await postProjectCost(ctx, costId);

    // Set budget via UI.
    await page.goto(`/finance/projects/${projectId}/budget/`);
    await page.getByLabel('Total budget').fill('100000.00');
    await page.getByRole('button', { name: 'Create' }).click();
    await expect(page).toHaveURL(/\/finance\/projects\/$/);

    // Verify remaining via API (exact Decimal string).
    const budgets = await request.get('/api/project-budgets/');
    const budgetBody = await budgets.json();
    const budget = budgetBody.find((b: any) => b.project === projectId);
    expect(budget).toBeTruthy();
    expect(budget.total_budget).toBe('100000.00');
    // total_actual / remaining_budget are computed ReadOnlyFields, so DRF emits
    // them as bare JSON numbers rather than Decimal strings.
    expect(Number(budget.total_actual)).toBe(40000);
    expect(Number(budget.remaining_budget)).toBe(60000);
    regObject(`/api/project-budgets/${budget.id}/`);
  });

  test('FIN-HP-06 — Project investment recorded and shown', async ({ page, request }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const projectName = qa('QA-Proj');
    const projectId = await createProject(ctx, projectName);
    regObject(`/api/projects/${projectId}/`);

    await page.goto(`/finance/projects/${projectId}/investment/`);
    await page.getByLabel('Total investment').fill('1500000.00');
    await page.getByLabel('Notes').fill('QA investment note');
    await page.getByRole('button', { name: 'Create' }).click();
    await expect(page).toHaveURL(/\/finance\/projects\/$/);

    const investments = await request.get('/api/project-investments/');
    const invBody = await investments.json();
    const inv = invBody.find((i: any) => i.project === projectId);
    expect(inv).toBeTruthy();
    expect(inv.total_investment).toBe('1500000.00');
    regObject(`/api/project-investments/${inv.id}/`);

    // Project finance view renders the row without crashing.
    await page.goto('/finance/projects/');
    await expandTables(page);
    await expect(page.getByText(projectName)).toBeVisible();
  });

  test('FIN-HP-07 - Ledger list: totals and filters by account', async ({ page, request }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const officeName = qa('QA-HO');
    const officeCategory = qa('QA-Rent');
    const projectName = qa('QA-Proj');
    const officeId = await createOffice(ctx, officeName);
    const categoryId = await createCategory(ctx, officeCategory);
    const expenseId = await createExpense(ctx, {
      office: officeId,
      category: categoryId,
      amount: '25000.00',
      date: today(),
      status: 'paid',
    });
    const projectId = await createProject(ctx, projectName);
    const costId = await createCost(ctx, {
      project: projectId,
      amount: '40000.00',
      date: today(),
      status: 'paid',
    });
    regObject(`/api/offices/${officeId}/`);
    regObject(`/api/expense-categories/${categoryId}/`);
    regObject(`/api/office-expenses/${expenseId}/`);
    regObject(`/api/projects/${projectId}/`);
    regObject(`/api/project-costs/${costId}/`);
    regLedger('project_cost', 'ProjectCost', costId);
    await postOfficeExpense(ctx, expenseId);
    await postProjectCost(ctx, costId);

    const officeHead = await accountHeadByCode(request, '5.1.1');

    await page.goto('/finance/ledger/');
    await expect(page.getByRole('heading', { name: 'Ledger' })).toBeVisible();
    await expandTables(page);
    // A voucher posts two lines (debit + credit), so the narration appears on
    // more than one row — assert on the first match.
    await expect(page.getByText(officeName).first()).toBeVisible();
    await expect(page.getByText(projectName).first()).toBeVisible();

    // The ledger filters by account head (the old transaction-type filter is gone).
    await page.goto(`/finance/ledger/?head=${officeHead.id}`);
    await expandTables(page);
    await expect(page.getByText(officeName).first()).toBeVisible();
    await expect(page.getByText(projectName)).toHaveCount(0);
  });
});

// ─────────────────────────────────────────────────────────────────────────────
// FIN-EC — edge cases (admin UI / API)
// ─────────────────────────────────────────────────────────────────────────────
test.describe('FIN-EC — edge cases (admin)', () => {
  test('FIN-EC-01 — A paid expense cannot be demoted back to an unposted state', async ({
    page,
    request,
  }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const officeName = qa('QA-HO');
    const categoryName = qa('QA-Rent');
    const officeId = await createOffice(ctx, officeName);
    const categoryId = await createCategory(ctx, categoryName);
    const expenseId = await createExpense(ctx, {
      office: officeId,
      category: categoryId,
      amount: '25000.00',
      date: today(),
      status: 'paid',
    });
    regObject(`/api/offices/${officeId}/`);
    regObject(`/api/expense-categories/${categoryId}/`);
    regObject(`/api/office-expenses/${expenseId}/`);
    regLedger('office_expense', 'OfficeExpense', expenseId);
    await postOfficeExpense(ctx, expenseId);

    expect(await ledgerRowsFor(request, 'OfficeExpense', expenseId)).toHaveLength(1);

    // The ledger is append-only, so demoting a paid source would leave money
    // booked out against a row that claims it was never paid. Every route that
    // could do it now refuses:
    //  - `status` is not a field on OfficeExpenseForm, so the edit form cannot
    //    touch it (the edit itself still succeeds);
    //  - the web approve view refuses outright once the expense is paid;
    //  - the API approve action answers 400.
    await uiEditExpense(page, expenseId, { amount: '25000.00' });
    expect((await (await request.get(`/api/office-expenses/${expenseId}/`)).json()).status)
      .toBe('paid');

    await request.post(`/finance/office-expenses/${expenseId}/approve/`, {
      form: { action: 'reject' }, headers: csrf(token),
    });
    expect((await (await request.get(`/api/office-expenses/${expenseId}/`)).json()).status)
      .toBe('paid');

    const api = await request.post(`/api/office-expenses/${expenseId}/approve/`, {
      headers: csrf(token),
    });
    expect(api.status(), await api.text()).toBe(400);

    const exp = await (await request.get(`/api/office-expenses/${expenseId}/`)).json();
    expect(exp.status).toBe('paid');
    expect(await ledgerRowsFor(request, 'OfficeExpense', expenseId)).toHaveLength(1);
  });

  test('FIN-EC-02 - Delete paid ProjectCost is refused; the posted voucher remains', async ({ request }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const projectId = await createProject(ctx, qa('QA-Proj'));
    const costId = await createCost(ctx, {
      project: projectId,
      amount: '40000.00',
      date: today(),
      status: 'paid',
    });
    regObject(`/api/projects/${projectId}/`);
    regObject(`/api/project-costs/${costId}/`);
    regLedger('project_cost', 'ProjectCost', costId);
    await postProjectCost(ctx, costId);

    expect(await ledgerRowsFor(request, 'ProjectCost', costId)).toHaveLength(1);

    // Delete via the HTML view (management_or_above) — admin is superuser.
    const del = await request.post(`/finance/project-costs/${costId}/delete/`, {
      headers: csrf(token), maxRedirects: 0,
    });
    // A source with a posted voucher cannot be deleted; the view redirects back.
    // (`maxRedirects: 0` — Playwright follows redirects by default, which would
    // report the 200 of the page it lands on.)
    expect(del.status()).toBe(302);

    const costs = await request.get(`/api/project-costs/?project=${projectId}`);
    expect((await costs.json()).filter((c: any) => c.id === costId)).toHaveLength(1);
    expect(await ledgerRowsFor(request, 'ProjectCost', costId)).toHaveLength(1);
  });

  test('FIN-EC-03 - Editing a paid office expense leaves the posted voucher unchanged', async ({
    page,
    request,
  }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const officeName = qa('QA-HO');
    const categoryName = qa('QA-Rent');
    const officeId = await createOffice(ctx, officeName);
    const categoryId = await createCategory(ctx, categoryName);
    const expenseDate = today();
    const expenseId = await createExpense(ctx, {
      office: officeId,
      category: categoryId,
      amount: '25000.00',
      date: expenseDate,
      status: 'paid',
    });
    regObject(`/api/offices/${officeId}/`);
    regObject(`/api/expense-categories/${categoryId}/`);
    regObject(`/api/office-expenses/${expenseId}/`);
    regLedger('office_expense', 'OfficeExpense', expenseId);
    await postOfficeExpense(ctx, expenseId);

    await uiEditExpense(page, expenseId, { amount: '50000.00', date: '2020-01-01' });

    // The source row changes, but the posted voucher is immutable and keeps the
    // original amount and date.
    const exp = await (await request.get(`/api/office-expenses/${expenseId}/`)).json();
    expect(exp.amount).toBe('50000.00');
    expect(exp.expense_date).toBe('2020-01-01');

    const rows = await ledgerRowsFor(request, 'OfficeExpense', expenseId);
    expect(rows.length).toBe(1);
    expect(rows[0].amount).toBe('25000.00');
    expect(rows[0].date).toBe(expenseDate);
  });

  test('FIN-EC-04 - Editing a paid project cost leaves the posted voucher unchanged', async ({
    page,
    request,
  }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const projectId = await createProject(ctx, qa('QA-Proj'));
    const costDate = today();
    const costId = await createCost(ctx, {
      project: projectId,
      amount: '40000.00',
      date: costDate,
      status: 'paid',
    });
    regObject(`/api/projects/${projectId}/`);
    regObject(`/api/project-costs/${costId}/`);
    regLedger('project_cost', 'ProjectCost', costId);
    await postProjectCost(ctx, costId);

    await uiEditCost(page, costId, { amount: '90000.00', date: '2020-01-01' });

    const cost = await (await request.get(`/api/project-costs/${costId}/`)).json();
    expect(cost.amount).toBe('90000.00');
    expect(cost.cost_date).toBe('2020-01-01');

    const rows = await ledgerRowsFor(request, 'ProjectCost', costId);
    expect(rows.length).toBe(1);
    expect(rows[0].amount).toBe('40000.00');
    expect(rows[0].date).toBe(costDate);
  });

  test('FIN-EC-07 — Negative total_budget: the form refuses it, the API still 500s', async ({
    request,
  }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const projectId = await createProject(ctx, qa('QA-Proj'));
    regObject(`/api/projects/${projectId}/`);

    // HTML form path.
    const html = await request.post(`/finance/projects/${projectId}/budget/`, {
      data: {
        total_budget: '-1',
        material_budget: '0',
        labor_budget: '0',
        contractor_budget: '0',
        transportation_budget: '0',
        other_budget: '0',
      },
      headers: csrf(token),
    });
    // The ModelForm now rejects it: Django's `full_clean` validates the
    // `project_budget_total_non_negative` CheckConstraint, so the form re-renders
    // (200) instead of letting an IntegrityError escape.
    expect(html.status()).toBe(200);
    const persisted = await (await request.get('/api/project-budgets/')).json();
    const mine = persisted.find((b: any) => b.project === projectId);
    expect(mine === undefined || Number(mine.total_budget) >= 0).toBe(true);

    // API path (fresh project, no budget yet).
    const project2Id = await createProject(ctx, qa('QA-Proj'));
    regObject(`/api/projects/${project2Id}/`);
    // KNOWN BUG: DRF serializers do not run `Model.full_clean`, so the same value
    // reaches the database and the CheckConstraint surfaces as an unhandled
    // IntegrityError. Correct behaviour is 400.
    const api = await request.post('/api/project-budgets/', {
      data: { project: project2Id, total_budget: '-1' },
      headers: csrf(token),
    });
    expect(api.status()).toBe(500);

    // Clean up any budget row the HTML get_or_create left behind.
    const budgets = await request.get('/api/project-budgets/');
    for (const b of await budgets.json()) {
      if (b.project === projectId) regObject(`/api/project-budgets/${b.id}/`);
    }
  });

  test('FIN-EC-08 — Negative total_investment: the form refuses it, the API still 500s', async ({
    request,
  }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const projectId = await createProject(ctx, qa('QA-Proj'));
    regObject(`/api/projects/${projectId}/`);

    const html = await request.post(`/finance/projects/${projectId}/investment/`, {
      data: { total_investment: '-1', notes: '' },
      headers: csrf(token),
    });
    // The ModelForm now rejects it (Django validates CheckConstraints in
    // `full_clean`), so the form re-renders instead of 500ing.
    expect(html.status()).toBe(200);

    const project2Id = await createProject(ctx, qa('QA-Proj'));
    regObject(`/api/projects/${project2Id}/`);
    // KNOWN BUG: the DRF path skips `full_clean`, so this is an unhandled
    // IntegrityError (500) where 400 is correct.
    const api = await request.post('/api/project-investments/', {
      data: { project: project2Id, total_investment: '-1' },
      headers: csrf(token),
    });
    expect(api.status()).toBe(500);

    const investments = await request.get('/api/project-investments/');
    for (const i of await investments.json()) {
      if (i.project === projectId) regObject(`/api/project-investments/${i.id}/`);
    }
  });

  test('FIN-EC-09 — Budget remaining goes negative (no guard)', async ({ request }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const projectId = await createProject(ctx, qa('QA-Proj'));
    regObject(`/api/projects/${projectId}/`);

    const budgetRes = await request.post('/api/project-budgets/', {
      data: { project: projectId, total_budget: '100000.00' },
      headers: csrf(token),
    });
    expect(budgetRes.status()).toBe(201);
    const budgetId = (await budgetRes.json()).id;
    regObject(`/api/project-budgets/${budgetId}/`);

    const costId = await createCost(ctx, {
      project: projectId,
      amount: '150000.00',
      date: today(),
      status: 'paid',
    });
    regObject(`/api/project-costs/${costId}/`);
    regLedger('project_cost', 'ProjectCost', costId);
    await postProjectCost(ctx, costId);

    const budgets = await request.get('/api/project-budgets/');
    const budget = (await budgets.json()).find((b: any) => b.project === projectId);
    expect(Number(budget.remaining_budget)).toBe(-50000);
  });

  test('FIN-EC-10 — Office delete guard exists only in the HTML view', async ({ request }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const oaName = qa('QA-HO');
    const obName = qa('QA-BR');
    const oaId = await createOffice(ctx, oaName);
    const obId = await createOffice(ctx, obName, 'branch');
    const categoryId = await createCategory(ctx, qa('QA-Rent'));
    const expenseId = await createExpense(ctx, {
      office: oaId,
      category: categoryId,
      amount: '25000.00',
      date: today(),
      status: 'paid',
    });
    regObject(`/api/offices/${oaId}/`);
    regObject(`/api/offices/${obId}/`);
    regObject(`/api/expense-categories/${categoryId}/`);
    regObject(`/api/office-expenses/${expenseId}/`);
    regLedger('office_expense', 'OfficeExpense', expenseId);

    // OA (with dependents) must be refused.
    await request.post(`/finance/offices/${oaId}/delete/`, { headers: csrf(token) });
    const oaStill = await request.get(`/api/offices/${oaId}/`);
    expect(oaStill.status()).toBe(200);

    // OB (no dependents) must be deleted.
    await request.post(`/finance/offices/${obId}/delete/`, { headers: csrf(token) });
    const obGone = await request.get(`/api/offices/${obId}/`);
    expect(obGone.status()).toBe(404);
  });

  test('FIN-EC-11 - Zero amount rejected at expense layers (defense-in-depth)', async ({ request }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const officeId = await createOffice(ctx, qa('QA-HO'));
    const categoryId = await createCategory(ctx, qa('QA-Rent'));
    regObject(`/api/offices/${officeId}/`);
    regObject(`/api/expense-categories/${categoryId}/`);

    const accounts = await financeAccounts(request);

    // API expense amount=0 → 400.
    const exp = await request.post('/api/office-expenses/', {
      data: {
        office: officeId, category: categoryId, amount: '0', expense_date: today(),
        payment_method: 'bank_transfer',
        expense_account: accounts.officeExpenses, paid_from: accounts.bank,
      },
      headers: csrf(token),
    });
    expect(exp.status()).toBe(400);

    // HTML expense amount=0 → re-render (200) and no row persisted.
    const html = await request.post('/finance/office-expenses/create/', {
      form: {
        office: String(officeId),
        category: String(categoryId),
        amount: '0',
        expense_date: today(),
        payment_method: 'bank_transfer',
        expense_account: String(accounts.officeExpenses),
        paid_from: String(accounts.bank),
      },
      headers: csrf(token),
    });
    expect(html.status()).toBe(200);
    const exps = await request.get(`/api/office-expenses/?office=${officeId}`);
    expect(await exps.json()).toHaveLength(0);
  });

  test('FIN-EC-12 - Deleting a category still referenced by an expense is refused', async ({
    request,
  }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const officeId = await createOffice(ctx, qa('QA-HO'));
    const categoryName = qa('QA-Rent');
    const categoryId = await createCategory(ctx, categoryName);
    const expenseId = await createExpense(ctx, {
      office: officeId,
      category: categoryId,
      amount: '25000.00',
      date: today(),
      status: 'paid',
    });
    regObject(`/api/offices/${officeId}/`);
    regObject(`/api/expense-categories/${categoryId}/`);
    regObject(`/api/office-expenses/${expenseId}/`);
    regLedger('office_expense', 'OfficeExpense', expenseId);

    // The delete is now refused while anything references the category
    // (`finance/views.py::expense_category_usage` counts every related FK), so
    // the expense keeps its category rather than silently losing it to SET_NULL.
    await request.post(`/finance/expense-categories/${categoryId}/delete/`, { headers: csrf(token) });
    expect((await request.get(`/api/expense-categories/${categoryId}/`)).status()).toBe(200);

    const exp = await (await request.get(`/api/office-expenses/${expenseId}/`)).json();
    expect(exp.category).toBe(categoryId);
    expect(exp.category_name).toBe(categoryName);

    // The voucher narration keeps the category name captured when it was posted.
    const rows = await ledgerRowsFor(request, 'OfficeExpense', expenseId);
    expect(rows.length).toBe(1);
    expect(rows[0].narration).toContain(categoryName);
  });
});

// ─────────────────────────────────────────────────────────────────────────────
// FIN-EC — approval bypass (accounts UI)
// ─────────────────────────────────────────────────────────────────────────────
test.describe('FIN-EC — approval bypass (accounts)', () => {
  // The page logs in as `accounts` inside each test, after the admin-side
  // fixtures are built — a saved storageState would already be dead by then.

  test('FIN-EC-05 — Approval gate holds: an accounts user cannot create an already-paid office expense', async ({
    page,
    request,
  }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const officeName = qa('QA-HO');
    const categoryName = qa('QA-Rent');
    const officeId = await createOffice(ctx, officeName);
    const categoryId = await createCategory(ctx, categoryName);
    regObject(`/api/offices/${officeId}/`);
    regObject(`/api/expense-categories/${categoryId}/`);

    await loginPageAs(page, 'accounts');
    await uiCreateExpense(page, {
      office: officeName,
      category: categoryName,
      amount: '100000.00',
      date: today(),
    });

    const exps = await request.get(`/api/office-expenses/?office=${officeId}`);
    const expBody = await exps.json();
    expect(Array.isArray(expBody), `GET office-expenses -> ${exps.status()} ${JSON.stringify(expBody)}`).toBe(true);
    const exp = expBody[0];
    expect(exp, 'the UI create must have persisted an office expense').toBeTruthy();
    // The old bypass is closed: `status` is neither a form field nor writable on
    // the serializer, so a below-management finance user cannot post money out of
    // the ledger on create. Nothing is posted until approve → pay.
    expect(exp.status).toBe('pending');
    regObject(`/api/office-expenses/${exp.id}/`);
    regLedger('office_expense', 'OfficeExpense', exp.id);

    expect(await ledgerRowsFor(request, 'OfficeExpense', exp.id)).toHaveLength(0);

    // And `status` cannot be forced in through the API either.
    const forced = await request.patch(`/api/office-expenses/${exp.id}/`, {
      data: { status: 'paid' }, headers: csrf(token),
    });
    expect([200, 400]).toContain(forced.status());
    expect((await (await request.get(`/api/office-expenses/${exp.id}/`)).json()).status)
      .toBe('pending');
    expect(await ledgerRowsFor(request, 'OfficeExpense', exp.id)).toHaveLength(0);
  });

  test('FIN-EC-06 — Approval gate holds: a UI-created project cost lands pending, unposted', async ({
    page,
    request,
  }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const projectName = qa('QA-Proj');
    const projectId = await createProject(ctx, projectName);
    regObject(`/api/projects/${projectId}/`);

    await loginPageAs(page, 'accounts');
    await uiCreateCost(page, { project: projectName, amount: '200000.00', date: today() });

    const costs = await request.get(`/api/project-costs/?project=${projectId}`);
    const costBody = await costs.json();
    expect(Array.isArray(costBody), `GET project-costs -> ${costs.status()} ${JSON.stringify(costBody)}`).toBe(true);
    const cost = costBody[0];
    expect(cost, 'the UI create must have persisted a project cost').toBeTruthy();
    // `ProjectCost.status` now defaults to `pending` and is read-only, and an
    // approve → pay path exists, so a UI create posts nothing.
    expect(cost.status).toBe('pending');
    regObject(`/api/project-costs/${cost.id}/`);
    regLedger('project_cost', 'ProjectCost', cost.id);

    expect(await ledgerRowsFor(request, 'ProjectCost', cost.id)).toHaveLength(0);

    // Paying without approving first is refused.
    const payFirst = await request.post(`/api/project-costs/${cost.id}/pay/`, { headers: csrf(token) });
    expect(payFirst.status(), await payFirst.text()).toBe(400);
    expect(await ledgerRowsFor(request, 'ProjectCost', cost.id)).toHaveLength(0);

    // The full approve → pay flow posts exactly one row for the exact amount.
    await postProjectCost({ request, token }, cost.id);
    const rows = await ledgerRowsFor(request, 'ProjectCost', cost.id);
    expect(rows.length).toBe(1);
    expect(rows[0].amount).toBe('200000.00');
  });
});

// ─────────────────────────────────────────────────────────────────────────────
// FIN-SEC — negative & security (API)
// ─────────────────────────────────────────────────────────────────────────────
test.describe('FIN-SEC — negative & security (API)', () => {
  test('FIN-SEC-01 — Any authenticated staff can GET the finance API (leaks amounts)', async ({
    playwright,
  }) => {
    // The correct behaviour is 403 for non-finance roles; today IsFinanceOrAbove
    // returns True for all SAFE_METHODS, so these return 200.
    for (const role of ['customer', 'sales', 'hr'] as Role[]) {
      const ctx = await playwright.request.newContext({ baseURL: BASE });
      await apiLogin(ctx, role);
      for (const path of ['/api/office-expenses/', '/api/vouchers/']) {
        const res = await ctx.get(path);
        // CONFIRMED BUG: docs/qa/findings-confirmed.md F3
        expect(res.status(), `${role} GET ${path} should be 403`).toBe(403);
      }
      await ctx.dispose();
    }
  });

  test('FIN-SEC-02 — OfficeViewSet / admin DELETE has no guard (cascades expenses)', async ({
    request,
  }) => {
    // Fixtures as admin.
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const officeName = qa('QA-HO');
    const officeId = await createOffice(ctx, officeName);
    const categoryId = await createCategory(ctx, qa('QA-Rent'));
    const expenseId = await createExpense(ctx, {
      office: officeId,
      category: categoryId,
      amount: '25000.00',
      date: today(),
      status: 'paid',
    });
    regObject(`/api/offices/${officeId}/`);
    regObject(`/api/expense-categories/${categoryId}/`);
    regObject(`/api/office-expenses/${expenseId}/`);
    regLedger('office_expense', 'OfficeExpense', expenseId);

    // Switch to accounts (finance role, below management) and DELETE the office.
    const accountsToken = await apiLogin(request, 'accounts');
    const res = await request.delete(`/api/offices/${officeId}/`, {
      headers: csrf(accountsToken),
    });
    // CONFIRMED BUG: docs/qa/findings-confirmed.md F3 — OfficeViewSet is a plain
    // ModelViewSet with no destroy guard; correct behaviour is a refusal (400/403).
    expect([400, 403], `DELETE office with expenses should be refused, got ${res.status()}`).toContain(
      res.status(),
    );
  });

  test('FIN-SEC-03 — No status-transition guards on approve/pay (illegal pending→paid, paid→approved)', async ({
    request,
  }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const officeId = await createOffice(ctx, qa('QA-HO'));
    const categoryId = await createCategory(ctx, qa('QA-Rent'));
    const pendingId = await createExpense(ctx, {
      office: officeId,
      category: categoryId,
      amount: '25000.00',
      date: today(),
    });
    const paidId = await createExpense(ctx, {
      office: officeId,
      category: categoryId,
      amount: '30000.00',
      date: today(),
    });
    regObject(`/api/offices/${officeId}/`);
    regObject(`/api/expense-categories/${categoryId}/`);
    regObject(`/api/office-expenses/${pendingId}/`);
    regObject(`/api/office-expenses/${paidId}/`);
    regLedger('office_expense', 'OfficeExpense', pendingId);
    regLedger('office_expense', 'OfficeExpense', paidId);

    // Pay may only follow approve — paying a pending expense must be refused.
    // FIXED: `pay` now guards the transition (only approved may be paid).
    const payRes = await request.post(`/api/office-expenses/${pendingId}/pay/`, {
      headers: csrf(token),
    });
    expect(payRes.status(), `pending→paid should be refused, got ${payRes.status()}`).toBe(400);

    // Approve may only follow pending — approving an already-paid expense must be
    // refused because its voucher is posted and locked. Reach 'paid' through the
    // legitimate approve→pay flow first (status is read-only on the API create).
    await request.post(`/api/office-expenses/${paidId}/approve/`, { headers: csrf(token) });
    await request.post(`/api/office-expenses/${paidId}/pay/`, { headers: csrf(token) });
    const appRes = await request.post(`/api/office-expenses/${paidId}/approve/`, {
      headers: csrf(token),
    });
    expect(appRes.status(), `paid→approved should be refused, got ${appRes.status()}`).toBe(400);
  });

  test('FIN-SEC-04 - Posted vouchers survive a refused source delete', async ({ request }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const projectId = await createProject(ctx, qa('QA-Proj'));
    const costId = await createCost(ctx, {
      project: projectId,
      amount: '40000.00',
      date: today(),
      status: 'paid',
    });
    regObject(`/api/projects/${projectId}/`);
    regObject(`/api/project-costs/${costId}/`);
    regLedger('project_cost', 'ProjectCost', costId);
    await postProjectCost(ctx, costId);

    // The delete is refused because the cost has a posted voucher.
    await request.post(`/finance/project-costs/${costId}/delete/`, { headers: csrf(token) });

    // The voucher is still present and still balances; no phantom orphan can exist.
    const rows = await ledgerRowsFor(request, 'ProjectCost', costId);
    expect(rows).toHaveLength(1);
    expect(rows[0].debit).toBe(rows[0].credit);
  });

  test('FIN-SEC-05 — Non-finance staff write to finance API → 403 (control assertion)', async ({
    request,
  }) => {
    const token = await apiLogin(request, 'sales');

    const exp = await request.post('/api/office-expenses/', {
      data: { amount: '1.00', expense_date: today(), status: 'pending' },
      headers: csrf(token),
    });
    expect(exp.status()).toBe(403);

    const cost = await request.post('/api/project-costs/', {
      data: { amount: '1.00', cost_date: today(), status: 'paid' },
      headers: csrf(token),
    });
    expect(cost.status()).toBe(403);

    const del = await request.delete('/api/offices/1/', { headers: csrf(token) });
    expect(del.status()).toBe(403);
  });
});

// ─────────────────────────────────────────────────────────────────────────────
// FIN-SEC — API approval gate
// ─────────────────────────────────────────────────────────────────────────────
test.describe('FIN-SEC — API approval gate', () => {
  test('FIN-SEC-07 — accounts cannot approve/pay an office expense through the API (RED)', async ({
    request,
  }) => {
    // CONFIRMED BUG (money/ledger). The web approve + pay views are
    // `management_or_above`, and an accounts user is bounced to /dashboard/. The
    // matching DRF actions carry only `IsFinanceOrAbove`, which INCLUDES
    // 'accounts' — so the approval gate that FIN-EC-05 verifies on the web/form
    // side is wide open on the API, and an accounts user can post money out of
    // the bank account unilaterally.
    //   finance/api_views.py:23 IsFinanceOrAbove -> role in [... 'accounts']
    //   finance/api_views.py OfficeExpenseViewSet.approve / .pay (no extra gate)
    //   finance/views.py office_expense_approve_view / _pay_view (@management_or_above)
    const adminToken = await apiLogin(request, 'admin');
    const adminCtx: Ctx = { request, token: adminToken };
    const officeId = await createOffice(adminCtx, qa('QA-HO'));
    const categoryId = await createCategory(adminCtx, qa('QA-Rent'));
    const expenseId = await createExpense(adminCtx, {
      office: officeId, category: categoryId, amount: '99999.00', date: today(),
    });
    regObject(`/api/offices/${officeId}/`);
    regObject(`/api/expense-categories/${categoryId}/`);
    regObject(`/api/office-expenses/${expenseId}/`);

    const accountsToken = await apiLogin(request, 'accounts');

    // Control: the web route correctly refuses (redirect to /dashboard/).
    const web = await request.post(`/finance/office-expenses/${expenseId}/approve/`, {
      form: { action: 'approve' }, headers: csrf(accountsToken), maxRedirects: 0,
    });
    expect(web.status()).toBe(302);
    expect(web.headers()['location'] ?? '').toContain('/dashboard/');

    // The API must refuse the same user the same action.
    const approve = await request.post(`/api/office-expenses/${expenseId}/approve/`, {
      headers: csrf(accountsToken),
    });
    expect(approve.status(), 'accounts must not approve through the API').toBe(403);

    const pay = await request.post(`/api/office-expenses/${expenseId}/pay/`, {
      headers: csrf(accountsToken),
    });
    expect(pay.status(), 'accounts must not pay through the API').toBe(403);

    // And nothing may have reached the ledger.
    expect(await ledgerRowsFor(request, 'OfficeExpense', expenseId)).toHaveLength(0);
  });
});

// ─────────────────────────────────────────────────────────────────────────────
// FIN-SEC — HTML denial (sales UI)
// ─────────────────────────────────────────────────────────────────────────────
test.describe('FIN-SEC — HTML denial (sales)', () => {
  test.beforeEach(async ({ page }) => { await loginViaApi(page.request, 'sales'); });

  test('FIN-SEC-06 — Non-finance staff denied finance HTML pages (redirect to /dashboard/)', async ({
    page,
  }) => {
    for (const path of ['/finance/ledger/', '/finance/offices/', '/finance/project-costs/', '/finance/projects/']) {
      await page.goto(path);
      await expect(page, `${path} should redirect to /dashboard/`).toHaveURL(/\/dashboard\//);
    }
  });
});

// ─────────────────────────────────────────────────────────────────────────────
// FIN-API — API contract
// ─────────────────────────────────────────────────────────────────────────────
test.describe('FIN-API — API contract', () => {
  test('FIN-API-01 — GET /api/office-expenses/ list + filters', async ({ request }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const officeName = qa('QA-HO');
    const categoryName = qa('QA-Rent');
    const officeId = await createOffice(ctx, officeName);
    const categoryId = await createCategory(ctx, categoryName);
    const pendingId = await createExpense(ctx, {
      office: officeId,
      category: categoryId,
      amount: '1000.00',
      date: today(),
      status: 'pending',
    });
    const paidId = await createExpense(ctx, {
      office: officeId,
      category: categoryId,
      amount: '2000.00',
      date: today(),
      status: 'paid',
    });
    regObject(`/api/offices/${officeId}/`);
    regObject(`/api/expense-categories/${categoryId}/`);
    regObject(`/api/office-expenses/${pendingId}/`);
    regObject(`/api/office-expenses/${paidId}/`);
    regLedger('office_expense', 'OfficeExpense', paidId);

    const all = await (await request.get('/api/office-expenses/')).json();
    const mine = all.filter((e: any) => e.office === officeId);
    expect(mine.length).toBeGreaterThanOrEqual(2);
    expect(mine[0].office_name).toBe(officeName);
    expect(mine[0].category_name).toBe(categoryName);
    expect(mine[0].status_display).toBeTruthy();
    expect(typeof mine[0].amount).toBe('string');

    const byOffice = await (await request.get(`/api/office-expenses/?office=${officeId}`)).json();
    expect(byOffice.every((e: any) => e.office === officeId)).toBe(true);

    const byStatus = await (await request.get('/api/office-expenses/?status=paid')).json();
    expect(byStatus.every((e: any) => e.status === 'paid')).toBe(true);
  });

  test('FIN-API-02 — POST /api/office-expenses/ lands pending; approve → pay posts the ledger', async ({
    request,
  }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const officeId = await createOffice(ctx, qa('QA-HO'));
    const categoryId = await createCategory(ctx, qa('QA-Rent'));
    const accounts = await financeAccounts(request);
    regObject(`/api/offices/${officeId}/`);
    regObject(`/api/expense-categories/${categoryId}/`);

    // `status` is read-only, and the two account links are required.
    const res = await request.post('/api/office-expenses/', {
      data: {
        office: officeId,
        category: categoryId,
        amount: '25000.00',
        expense_date: today(),
        payment_method: 'bank_transfer',
        expense_account: accounts.officeExpenses,
        paid_from: accounts.bank,
        status: 'paid',
      },
      headers: csrf(token),
    });
    expect(res.status(), await res.text()).toBe(201);
    const exp = await res.json();
    expect(exp.status, 'status is read-only: a create always lands pending').toBe('pending');
    regObject(`/api/office-expenses/${exp.id}/`);
    regLedger('office_expense', 'OfficeExpense', exp.id);
    expect(await ledgerRowsFor(request, 'OfficeExpense', exp.id)).toHaveLength(0);

    await postOfficeExpense(ctx, exp.id);
    const rows = await ledgerRowsFor(request, 'OfficeExpense', exp.id);
    expect(rows.length).toBe(1);
    expect(rows[0].amount).toBe('25000.00');
  });

  test('FIN-API-03 — POST /api/office-expenses/{id}/approve/', async ({ request }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const officeId = await createOffice(ctx, qa('QA-HO'));
    const categoryId = await createCategory(ctx, qa('QA-Rent'));
    const expenseId = await createExpense(ctx, {
      office: officeId,
      category: categoryId,
      amount: '25000.00',
      date: today(),
      status: 'pending',
    });
    regObject(`/api/offices/${officeId}/`);
    regObject(`/api/expense-categories/${categoryId}/`);
    regObject(`/api/office-expenses/${expenseId}/`);
    regLedger('office_expense', 'OfficeExpense', expenseId);

    const res = await request.post(`/api/office-expenses/${expenseId}/approve/`, {
      headers: csrf(token),
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.status).toBe('approved');

    // No ledger row is posted by approve alone.
    expect(await ledgerRowsFor(request, 'OfficeExpense', expenseId)).toHaveLength(0);
  });

  test('FIN-API-04 — POST /api/office-expenses/{id}/pay/ (posts ledger, idempotent)', async ({
    request,
  }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const officeId = await createOffice(ctx, qa('QA-HO'));
    const categoryId = await createCategory(ctx, qa('QA-Rent'));
    const expenseId = await createExpense(ctx, {
      office: officeId,
      category: categoryId,
      amount: '25000.00',
      date: today(),
      status: 'approved',
    });
    regObject(`/api/offices/${officeId}/`);
    regObject(`/api/expense-categories/${categoryId}/`);
    regObject(`/api/office-expenses/${expenseId}/`);
    regLedger('office_expense', 'OfficeExpense', expenseId);

    const res = await request.post(`/api/office-expenses/${expenseId}/pay/`, {
      headers: csrf(token),
    });
    expect(res.status()).toBe(200);
    expect((await res.json()).status).toBe('paid');
    expect(await ledgerRowsFor(request, 'OfficeExpense', expenseId)).toHaveLength(1);

    // Idempotent: a second pay still leaves exactly one row.
    await request.post(`/api/office-expenses/${expenseId}/pay/`, { headers: csrf(token) });
    expect(await ledgerRowsFor(request, 'OfficeExpense', expenseId)).toHaveLength(1);
  });

  test('FIN-API-05 — GET/POST /api/project-costs/', async ({ request }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const projectId = await createProject(ctx, qa('QA-Proj'));
    regObject(`/api/projects/${projectId}/`);

    const accounts = await financeAccounts(request);
    const res = await request.post('/api/project-costs/', {
      data: {
        project: projectId, cost_category: 'material', amount: '40000.00',
        cost_date: today(), payment_method: 'cash',
        expense_account: accounts.projectCosts, paid_from: accounts.cash,
        status: 'paid',
      },
      headers: csrf(token),
    });
    expect(res.status(), await res.text()).toBe(201);
    const cost = await res.json();
    expect(cost.status, 'status is read-only: a create always lands pending').toBe('pending');
    regObject(`/api/project-costs/${cost.id}/`);
    regLedger('project_cost', 'ProjectCost', cost.id);

    await postProjectCost(ctx, cost.id);
    expect(await ledgerRowsFor(request, 'ProjectCost', cost.id)).toHaveLength(1);

    const byProject = await (await request.get(`/api/project-costs/?project=${projectId}`)).json();
    expect(byProject.every((c: any) => c.project === projectId)).toBe(true);
    expect(byProject[0].project_name).toBeTruthy();
    expect(byProject[0].cost_category_display).toBeTruthy();

    const byCategory = await (await request.get('/api/project-costs/?category=material')).json();
    expect(byCategory.every((c: any) => c.cost_category === 'material')).toBe(true);
  });

  test('FIN-API-06 — GET/POST/DELETE /api/offices/', async ({ request }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const name = qa('QA-HO');

    const post = await request.post('/api/offices/', {
      data: { name, office_type: 'head_office' },
      headers: csrf(token),
    });
    expect(post.status(), await post.text()).toBe(201);
    const office = await post.json();
    regObject(`/api/offices/${office.id}/`);

    // Duplicate name → 400.
    const dup = await request.post('/api/offices/', {
      data: { name, office_type: 'branch' },
      headers: csrf(token),
    });
    expect(dup.status()).toBe(400);

    // GET list includes it.
    const all = await (await request.get('/api/offices/')).json();
    expect(all.some((o: any) => o.name === name)).toBe(true);

    // DELETE a dependent office (with an expense) — KNOWN BUG: 204 cascade.
    const categoryId = await createCategory(ctx, qa('QA-Rent'));
    regObject(`/api/expense-categories/${categoryId}/`);
    const expenseId = await createExpense(ctx, {
      office: office.id,
      category: categoryId,
      amount: '25000.00',
      date: today(),
      status: 'paid',
    });
    regObject(`/api/office-expenses/${expenseId}/`);
    regLedger('office_expense', 'OfficeExpense', expenseId);

    // `OfficeViewSet.destroy` now refuses an office that still has expenses or
    // ledger transactions, so the cascade that used to silently delete them is gone.
    const del = await request.delete(`/api/offices/${office.id}/`, { headers: csrf(token) });
    expect(del.status(), await del.text()).toBe(400);
    expect((await request.get(`/api/offices/${office.id}/`)).status()).toBe(200);
    expect((await request.get(`/api/office-expenses/${expenseId}/`)).status()).toBe(200);
  });

  test('FIN-API-07 - GET/POST/DELETE /api/vouchers/ (validation, post, immutable)', async ({
    request,
  }) => {
    const token = await apiLogin(request, 'admin');
    const officeExpenses = await accountHeadByCode(request, '5.1.1');
    const cash = await accountHeadByCode(request, '1.1.1.1');

    // List returns vouchers with the ledger-relevant fields and posted lines.
    const list = await (await request.get('/api/vouchers/')).json();
    const vouchers = Array.isArray(list) ? list : (list.results ?? []);
    if (vouchers.length) {
      expect(vouchers[0]).toHaveProperty('voucher_number');
      expect(vouchers[0]).toHaveProperty('voucher_type');
      expect(vouchers[0]).toHaveProperty('status');
      expect(vouchers[0]).toHaveProperty('reference_type');
      expect(vouchers[0]).toHaveProperty('reference_id');
      expect(vouchers[0]).toHaveProperty('lines');
    }

    // Unbalanced journal -> 400.
    const unbalanced = await request.post('/api/vouchers/', {
      data: {
        voucher_type: 'JV',
        date: today(),
        narration: 'QA unbalanced',
        lines: [
          { account_head: officeExpenses.id, debit: '1000.00', credit: '0.00' },
          { account_head: cash.id, debit: '0.00', credit: '500.00' },
        ],
      },
      headers: csrf(token),
    });
    expect(unbalanced.status(), await unbalanced.text()).toBe(400);

    // Negative amount -> 400.
    const negative = await request.post('/api/vouchers/', {
      data: {
        voucher_type: 'JV',
        date: today(),
        narration: 'QA negative',
        lines: [
          { account_head: officeExpenses.id, debit: '-1.00', credit: '0.00' },
          { account_head: cash.id, debit: '0.00', credit: '-1.00' },
        ],
      },
      headers: csrf(token),
    });
    expect(negative.status(), await negative.text()).toBe(400);

    // Vouchers cannot be deleted (405 on the detail route).
    const del = await request.delete('/api/vouchers/999999/', { headers: csrf(token) });
    expect(del.status()).toBe(405);
  });

  test('FIN-API-08 — GET/POST /api/project-budgets/ (negative total_budget → 500)', async ({ request }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const p1 = await createProject(ctx, qa('QA-Proj'));
    const p2 = await createProject(ctx, qa('QA-Proj'));
    regObject(`/api/projects/${p1}/`);
    regObject(`/api/projects/${p2}/`);

    const get = await (await request.get('/api/project-budgets/')).json();
    if (get.length) {
      const sample = get[0];
      expect(sample).toHaveProperty('total_actual');
      expect(sample).toHaveProperty('remaining_budget');
    }

    const ok = await request.post('/api/project-budgets/', {
      data: { project: p1, total_budget: '100000.00' },
      headers: csrf(token),
    });
    expect(ok.status(), await ok.text()).toBe(201);
    regObject(`/api/project-budgets/${(await ok.json()).id}/`);

    // KNOWN BUG (finance_analysis §5): no validate_total_budget → IntegrityError → 500.
    const neg = await request.post('/api/project-budgets/', {
      data: { project: p2, total_budget: '-1' },
      headers: csrf(token),
    });
    expect(neg.status()).toBe(500);
  });

  test('FIN-API-09 — GET/POST /api/project-investments/ (negative → 500)', async ({ request }) => {
    const token = await apiLogin(request, 'admin');
    const ctx: Ctx = { request, token };
    const p1 = await createProject(ctx, qa('QA-Proj'));
    const p2 = await createProject(ctx, qa('QA-Proj'));
    regObject(`/api/projects/${p1}/`);
    regObject(`/api/projects/${p2}/`);

    const get = await request.get('/api/project-investments/');
    expect(get.status()).toBe(200);

    const ok = await request.post('/api/project-investments/', {
      data: { project: p1, total_investment: '1500000.00' },
      headers: csrf(token),
    });
    expect(ok.status(), await ok.text()).toBe(201);
    regObject(`/api/project-investments/${(await ok.json()).id}/`);

    // KNOWN BUG (finance_analysis §5): no validate_total_investment → 500.
    const neg = await request.post('/api/project-investments/', {
      data: { project: p2, total_investment: '-1' },
      headers: csrf(token),
    });
    expect(neg.status()).toBe(500);
  });
});
