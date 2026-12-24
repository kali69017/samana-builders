/**
 * Samana ERP — finance module BROWSER suite.
 *
 * Drives the finance UI (`page` + storageState) for offices, office expenses,
 * project costs, budgets, investments and the ledger, and asserts the financial
 * ledger side-effects against the DRF read endpoints with exact Decimal amounts.
 *
 * Roles: `admin` (superuser) for management-gated flows (approve/pay/delete);
 * `accounts` (finance, below management) for the approval-bypass RED test.
 *
 * CONFIRMED BUGS — written RED on purpose (assert the SECURE behaviour, which
 * currently fails):
 *   - FIN-EC-05  approval bypass via the `status` field (docs/qa/findings-confirmed.md F3)
 *   - FIN-SEC-02 OfficeViewSet DELETE has no dependency guard
 *
 * Dev server must run on http://127.0.0.1:8000 with DJANGO_DEBUG=True.
 */
import { test, expect, Page } from '@playwright/test';
import { loginViaApi } from '../helpers/auth';
import { accountHeadByCode, ledgerRowsFor as ledgerRowsForRef } from '../helpers/ledger';
import { financeAccounts } from '../helpers/accounts';


// ─────────────────────────────────────────────────────────────────────────────
// Helpers
// ─────────────────────────────────────────────────────────────────────────────

const qa = (prefix: string) => `${prefix}-${Date.now()}-${Math.floor(Math.random() * 1e6)}`;
const today = () => new Date().toISOString().slice(0, 10);

async function csrf(page: Page): Promise<string> {
  const cookies = await page.context().cookies();
  return cookies.find((c) => c.name === 'csrftoken')?.value ?? '';
}

// ── cleanup registry (drained in afterAll as admin) ──
const projectIds: number[] = [];
const officeIds: number[] = [];
const categoryIds: number[] = [];
const officeExpenseIds: number[] = [];
const projectCostIds: number[] = [];
const budgetIds: number[] = [];
const investmentIds: number[] = [];
const ledgerRefs: Array<{ type: string; id: number }> = [];

// ── fixtures (created via the authenticated API as quick setup) ──
async function createOffice(page: Page, name: string, officeType = 'head_office'): Promise<{ id: number; name: string }> {
  const res = await page.request.post('/api/offices/', {
    data: { name, office_type: officeType, address: 'QA address', is_active: true },
    headers: { 'X-CSRFToken': await csrf(page) },
  });
  expect(res.status(), await res.text()).toBe(201);
  const id = (await res.json()).id as number;
  officeIds.push(id);
  return { id, name };
}

async function createCategory(page: Page, name: string, categoryType = 'rent'): Promise<{ id: number; name: string }> {
  const res = await page.request.post('/api/expense-categories/', {
    data: { name, category_type: categoryType, is_active: true },
    headers: { 'X-CSRFToken': await csrf(page) },
  });
  expect(res.status(), await res.text()).toBe(201);
  const id = (await res.json()).id as number;
  categoryIds.push(id);
  return { id, name };
}

async function createProject(page: Page, name: string): Promise<{ id: number; name: string }> {
  const res = await page.request.post('/api/projects/', {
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
    headers: { 'X-CSRFToken': await csrf(page) },
  });
  expect(res.status(), await res.text()).toBe(201);
  const id = (await res.json()).id as number;
  projectIds.push(id);
  return { id, name };
}

/**
 * Create a project cost.
 *
 * `expense_account` (a leaf under Expenses) and `paid_from` (a cash/bank leaf
 * matching `payment_method`) are required on create — see
 * `finance/accounting.py::validate_expense_account`. `status` is READ-ONLY on the
 * serializer, so a create always lands `pending`; `o.status` is a TARGET reached
 * through the real approve → pay workflow.
 */
async function createCost(
  page: Page,
  o: { project: number; amount: string; date: string; status?: string; costCategory?: string },
): Promise<number> {
  const accounts = await financeAccounts(page.request);
  const header = { 'X-CSRFToken': await csrf(page) };
  const res = await page.request.post('/api/project-costs/', {
    data: {
      project: o.project,
      cost_category: o.costCategory ?? 'material',
      amount: o.amount,
      cost_date: o.date,
      payment_method: 'cash',
      expense_account: accounts.projectCosts,
      paid_from: accounts.cash,
    },
    headers: header,
  });
  expect(res.status(), await res.text()).toBe(201);
  const id = (await res.json()).id as number;
  projectCostIds.push(id);
  ledgerRefs.push({ type: 'ProjectCost', id });
  const target = o.status ?? 'paid';
  if (target === 'approved' || target === 'paid') {
    await page.request.post(`/api/project-costs/${id}/approve/`, { headers: header });
  }
  if (target === 'paid') {
    await page.request.post(`/api/project-costs/${id}/pay/`, { headers: header });
  }
  return id;
}

/** Drive an office expense through approve → pay (management-gated in the UI). */
async function payOfficeExpense(page: Page, id: number): Promise<void> {
  const header = { 'X-CSRFToken': await csrf(page) };
  await page.request.post(`/api/office-expenses/${id}/approve/`, { headers: header });
  await page.request.post(`/api/office-expenses/${id}/pay/`, { headers: header });
}

// Ledger reads (Voucher API; exact Decimal strings)
async function ledgerRowsFor(page: Page, refType: string, refId: number): Promise<any[]> {
  return ledgerRowsForRef(page.request, refType, refId);
}

async function firstOfficeExpense(page: Page, officeId: number): Promise<any> {
  const rows = (await (await page.request.get(`/api/office-expenses/?office=${officeId}`)).json()) as any[];
  return rows[0];
}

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

// ── UI flows (selects in base_form.html have unassociated labels → use name=) ──
async function uiCreateOffice(page: Page, name: string, officeType: 'head_office' | 'branch', address: string): Promise<void> {
  await page.goto('/finance/offices/create/');
  await page.getByLabel('Name').fill(name);
  await page.locator('select[name="office_type"]').selectOption(officeType);
  await page.getByLabel('Address').fill(address);
  await page.getByRole('button', { name: 'Create' }).click();
  await expect(page).toHaveURL(/\/finance\/offices\/$/);
}

// `status` is no longer a field on OfficeExpenseForm / ProjectCostForm — a UI
// create always lands `pending` and the approve → pay buttons move it on. Both
// forms now require the two account links (`finance/forms.py`).
const EXPENSE_ACCOUNT_LABEL = '5.1.1 - Office Expenses';
const PROJECT_COST_ACCOUNT_LABEL = '5.1.2 - Project Costs';
const BANK_LABEL = '1.1.1.2 - Bank';
const CASH_LABEL = '1.1.1.1 - Cash';

async function uiCreateOfficeExpense(
  page: Page,
  o: { office: string; category: string; amount: string; date: string },
): Promise<void> {
  await page.goto('/finance/office-expenses/create/');
  // Office options render as "Name (Head Office)" (Office.__str__), so match the full label.
  await page.locator('select[name="office"]').selectOption({ label: `${o.office} (Head Office)` });
  await page.locator('select[name="category"]').selectOption({ label: o.category });
  await page.locator('select[name="payment_method"]').selectOption('bank_transfer');
  await page.locator('select[name="expense_account"]').selectOption({ label: EXPENSE_ACCOUNT_LABEL });
  await page.locator('select[name="paid_from"]').selectOption({ label: BANK_LABEL });
  await page.getByLabel('Amount').fill(o.amount);
  await page.getByLabel('Expense date').fill(o.date);
  await page.getByRole('button', { name: 'Create' }).click();
  await expect(page).toHaveURL(/\/finance\/office-expenses\/$/);
}

async function uiCreateProjectCost(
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

// ─────────────────────────────────────────────────────────────────────────────
// Cleanup (drained once after the whole file, as admin)
// ─────────────────────────────────────────────────────────────────────────────

test.afterAll(async ({ request }) => {
  await loginViaApi(request, 'admin');
  const state = await request.storageState();
  const token = state.cookies.find((c) => c.name === 'csrftoken')?.value ?? '';
  const header = { 'X-CSRFToken': token };

  // 1. Posted vouchers are immutable; there is no ledger cleanup to perform.

  // 2. Budgets + investments.
  for (const id of budgetIds) {
    try { await request.delete(`/api/project-budgets/${id}/`, { headers: header }); } catch { /* noop */ }
  }
  for (const id of investmentIds) {
    try { await request.delete(`/api/project-investments/${id}/`, { headers: header }); } catch { /* noop */ }
  }

  // 3. Expenses + costs.
  for (const id of officeExpenseIds) {
    try { await request.delete(`/api/office-expenses/${id}/`, { headers: header }); } catch { /* noop */ }
  }
  for (const id of projectCostIds) {
    try { await request.delete(`/api/project-costs/${id}/`, { headers: header }); } catch { /* noop */ }
  }

  // 4. Offices, categories, projects.
  for (const id of officeIds) {
    try { await request.delete(`/api/offices/${id}/`, { headers: header }); } catch { /* noop */ }
  }
  for (const id of categoryIds) {
    try { await request.delete(`/api/expense-categories/${id}/`, { headers: header }); } catch { /* noop */ }
  }
  for (const id of projectIds) {
    // Children first (PROP-SEC-07): a project with plots is now refused.
    try {
      const plots = await (await request.get(`/api/plots/?project=${id}`)).json();
      for (const plot of Array.isArray(plots) ? plots : []) {
        const bks = await (await request.get(`/api/bookings/?plot=${plot.id}`)).json();
        for (const bk of Array.isArray(bks) ? bks : []) {
          await request.delete(`/api/bookings/${bk.id}/`, { headers: header });
        }
        await request.delete(`/api/plots/${plot.id}/`, { headers: header });
      }
      await request.delete(`/api/projects/${id}/`, { headers: header });
    } catch { /* noop */ }
  }
});

// ─────────────────────────────────────────────────────────────────────────────
// FIN-HP — happy paths (admin UI + API verification)
// ─────────────────────────────────────────────────────────────────────────────

test.describe('FIN — browser flows (admin)', () => {

  // storageState sessions can go stale mid-run; re-authenticate via the API so
  // page.request carries a fresh sessionid + csrftoken for every test.
  test.beforeEach(async ({ page }) => {
    await loginViaApi(page.request, 'admin');
  });

  test('FIN-HP-01 — create office', async ({ page }) => {
    const name = qa('QA-HO');
    await uiCreateOffice(page, name, 'head_office', 'QA Head Office address');

    await page.goto('/finance/offices/');
    await expandTables(page);
    await expect(page.getByText(name)).toBeVisible();

    const res = await page.request.get('/api/offices/');
    const list = await res.json();
    expect(Array.isArray(list), `GET /api/offices/ -> ${res.status()} ${JSON.stringify(list).slice(0, 300)}`).toBe(true);
    const office = list.find((o: any) => o.name === name);
    expect(office).toBeTruthy();
    expect(office.office_type).toBe('head_office');
  });

  test('FIN-HP-02 — office expense created in the UI lands pending, then posts exactly one ledger row', async ({ page }) => {
    const office = await createOffice(page, qa('QA-HO'));
    const category = await createCategory(page, qa('QA-Rent'));

    await uiCreateOfficeExpense(page, {
      office: office.name,
      category: category.name,
      amount: '25000.00',
      date: today(),
    });

    const exp = await firstOfficeExpense(page, office.id);
    // `status` is not a form field and is read-only on the serializer, so a UI
    // create cannot post money out of the ledger (see FIN-EC-05).
    expect(exp.status).toBe('pending');
    officeExpenseIds.push(exp.id);
    ledgerRefs.push({ type: 'OfficeExpense', id: exp.id });
    expect(await ledgerRowsFor(page, 'OfficeExpense', exp.id)).toHaveLength(0);

    await payOfficeExpense(page, exp.id);
    const rows = await ledgerRowsFor(page, 'OfficeExpense', exp.id);
    expect(rows).toHaveLength(1);
    expect(rows[0].amount).toBe('25000.00');
    expect(rows[0].direction).toBe('out');
    expect(rows[0].transaction_type).toBe('office_expense');
    expect(rows[0].narration).toContain(category.name);
    expect(rows[0].date).toBe(today());
  });

  test('FIN-HP-03 — approve then pay office expense posts ledger exactly once', async ({ page }) => {
    const office = await createOffice(page, qa('QA-HO'));
    const category = await createCategory(page, qa('QA-Rent'));

    await uiCreateOfficeExpense(page, {
      office: office.name,
      category: category.name,
      amount: '30000.00',
      date: today(),
    });
    const exp = await firstOfficeExpense(page, office.id);
    officeExpenseIds.push(exp.id);
    ledgerRefs.push({ type: 'OfficeExpense', id: exp.id });

    // Approve (no ledger yet).
    await page.goto('/finance/office-expenses/');
    await expandTables(page);
    await page.getByRole('row', { name: office.name }).getByRole('button', { name: 'Approve' }).click();
    await expect
      .poll(async () => (await (await page.request.get(`/api/office-expenses/${exp.id}/`)).json()).status)
      .toBe('approved');
    expect(await ledgerRowsFor(page, 'OfficeExpense', exp.id)).toHaveLength(0);

    // Pay (accept the confirm) → exactly one ledger row.
    await page.goto('/finance/office-expenses/');
    await expandTables(page);
    page.once('dialog', (d) => d.accept());
    await page.getByRole('row', { name: office.name }).getByRole('button', { name: 'Pay' }).click();
    await expect
      .poll(async () => (await (await page.request.get(`/api/office-expenses/${exp.id}/`)).json()).status)
      .toBe('paid');

    const rows = await ledgerRowsFor(page, 'OfficeExpense', exp.id);
    expect(rows).toHaveLength(1);
    expect(rows[0].amount).toBe('30000.00');
  });

  test('FIN-HP-04 — project cost created in the UI lands pending, then posts on approve → pay', async ({ page }) => {
    const project = await createProject(page, qa('QA-Proj'));

    await uiCreateProjectCost(page, { project: project.name, amount: '40000.00', date: today() });

    const costs = (await (await page.request.get(`/api/project-costs/?project=${project.id}`)).json()) as any[];
    const cost = costs[0];
    // `ProjectCost.status` defaults to `pending` (migration finance/0005) and is
    // read-only, so nothing is posted on create.
    expect(cost.status).toBe('pending');
    projectCostIds.push(cost.id);
    ledgerRefs.push({ type: 'ProjectCost', id: cost.id });
    expect(await ledgerRowsFor(page, 'ProjectCost', cost.id)).toHaveLength(0);

    const header = { 'X-CSRFToken': await csrf(page) };
    await page.request.post(`/api/project-costs/${cost.id}/approve/`, { headers: header });
    await page.request.post(`/api/project-costs/${cost.id}/pay/`, { headers: header });

    const rows = await ledgerRowsFor(page, 'ProjectCost', cost.id);
    expect(rows).toHaveLength(1);
    expect(rows[0].amount).toBe('40000.00');
    expect(rows[0].direction).toBe('out');
    expect(rows[0].transaction_type).toBe('project_cost');
  });

  test('FIN-HP-05 — project budget: remaining = total − paid costs', async ({ page }) => {
    const project = await createProject(page, qa('QA-Proj'));
    await createCost(page, { project: project.id, amount: '40000.00', date: today(), status: 'paid' });

    await page.goto(`/finance/projects/${project.id}/budget/`);
    await page.getByLabel('Total budget').fill('100000.00');
    await page.getByRole('button', { name: 'Create' }).click();
    await expect(page).toHaveURL(/\/finance\/projects\/$/);

    const budgets = (await (await page.request.get('/api/project-budgets/')).json()) as any[];
    const budget = budgets.find((b: any) => b.project === project.id);
    expect(budget).toBeTruthy();
    expect(budget.total_budget).toBe('100000.00');
    // total_actual / remaining_budget are computed ReadOnlyFields → bare numbers.
    expect(budget.total_actual).toBe(40000);
    expect(budget.remaining_budget).toBe(60000);
    budgetIds.push(budget.id);
  });

  test('FIN-HP-06 — project investment recorded and shown', async ({ page }) => {
    const project = await createProject(page, qa('QA-Proj'));

    await page.goto(`/finance/projects/${project.id}/investment/`);
    await page.getByLabel('Total investment').fill('1500000.00');
    await page.getByLabel('Notes').fill('QA investment note');
    await page.getByRole('button', { name: 'Create' }).click();
    await expect(page).toHaveURL(/\/finance\/projects\/$/);

    const investments = (await (await page.request.get('/api/project-investments/')).json()) as any[];
    const inv = investments.find((i: any) => i.project === project.id);
    expect(inv).toBeTruthy();
    expect(inv.total_investment).toBe('1500000.00');
    investmentIds.push(inv.id);

    await page.goto('/finance/projects/');
    await expandTables(page);
    await expect(page.getByText(project.name)).toBeVisible();
  });

  test('FIN-HP-07 - ledger list: totals and filters by account', async ({ page }) => {
    const office = await createOffice(page, qa('QA-HO'));
    const category = await createCategory(page, qa('QA-Rent'));
    const project = await createProject(page, qa('QA-Proj'));

    await uiCreateOfficeExpense(page, {
      office: office.name,
      category: category.name,
      amount: '25000.00',
      date: today(),
    });
    const exp = await firstOfficeExpense(page, office.id);
    officeExpenseIds.push(exp.id);
    ledgerRefs.push({ type: 'OfficeExpense', id: exp.id });
    await payOfficeExpense(page, exp.id);

    await uiCreateProjectCost(page, { project: project.name, amount: '40000.00', date: today() });
    const costs = (await (await page.request.get(`/api/project-costs/?project=${project.id}`)).json()) as any[];
    const cost = costs[0];
    projectCostIds.push(cost.id);
    ledgerRefs.push({ type: 'ProjectCost', id: cost.id });
    const costHeader = { 'X-CSRFToken': await csrf(page) };
    await page.request.post(`/api/project-costs/${cost.id}/approve/`, { headers: costHeader });
    await page.request.post(`/api/project-costs/${cost.id}/pay/`, { headers: costHeader });

    const officeHead = await accountHeadByCode(page.request, '5.1.1');

    await page.goto('/finance/ledger/');
    await expect(page.getByRole('heading', { name: 'Ledger' })).toBeVisible();
    await expandTables(page);
    // A voucher posts two lines (debit + credit), so the narration appears on
    // more than one row — assert on the first match.
    await expect(page.getByText(office.name).first()).toBeVisible();
    await expect(page.getByText(project.name).first()).toBeVisible();

    // The ledger filters by account head (the old transaction-type filter is gone).
    await page.goto(`/finance/ledger/?head=${officeHead.id}`);
    await expandTables(page);
    await expect(page.getByText(office.name).first()).toBeVisible();
    await expect(page.getByText(project.name)).toHaveCount(0);
  });
});

// ─────────────────────────────────────────────────────────────────────────────
// FIN-EC — edge cases
// ─────────────────────────────────────────────────────────────────────────────

test.describe('FIN — edge cases (browser)', () => {

  test.beforeEach(async ({ page }) => {
    await loginViaApi(page.request, 'admin');
  });

  test('FIN-EC-11 — zero / negative amount rejected', async ({ page }) => {
    const office = await createOffice(page, qa('QA-HO'));
    const category = await createCategory(page, qa('QA-Rent'));

    for (const amount of ['0', '-1']) {
      await page.goto('/finance/office-expenses/create/');
      await page.locator('select[name="office"]').selectOption({ label: `${office.name} (Head Office)` });
      await page.locator('select[name="category"]').selectOption({ label: category.name });
      await page.locator('select[name="payment_method"]').selectOption('bank_transfer');
      await page.locator('select[name="expense_account"]').selectOption({ label: EXPENSE_ACCOUNT_LABEL });
      await page.locator('select[name="paid_from"]').selectOption({ label: BANK_LABEL });
      await page.getByLabel('Amount').fill(amount);
      await page.getByLabel('Expense date').fill(today());
      await page.getByRole('button', { name: 'Create' }).click();

      // clean_amount raises, form re-renders, no row persisted.
      await expect(page).toHaveURL(/\/finance\/office-expenses\/create\/$/);
      // The error appears twice now: once in the form-errors summary list and
      // once under the field itself.
      await expect(page.getByText('Amount must be greater than 0').first()).toBeVisible();
    }

    const rows = await (await page.request.get(`/api/office-expenses/?office=${office.id}`)).json();
    expect(rows).toHaveLength(0);
  });

  test('FIN-API-04 — ledger idempotency: repeated pay keeps exactly one row', async ({ page }) => {
    const office = await createOffice(page, qa('QA-HO'));
    const category = await createCategory(page, qa('QA-Rent'));

    await uiCreateOfficeExpense(page, {
      office: office.name,
      category: category.name,
      amount: '27000.00',
      date: today(),
    });
    const exp = await firstOfficeExpense(page, office.id);
    officeExpenseIds.push(exp.id);
    ledgerRefs.push({ type: 'OfficeExpense', id: exp.id });

    await payOfficeExpense(page, exp.id);
    expect(await ledgerRowsFor(page, 'OfficeExpense', exp.id)).toHaveLength(1);

    // Re-pay twice: update_or_create must never duplicate the ledger row.
    const header = { 'X-CSRFToken': await csrf(page) };
    await page.request.post(`/api/office-expenses/${exp.id}/pay/`, { headers: header });
    await page.request.post(`/api/office-expenses/${exp.id}/pay/`, { headers: header });

    const rows = await ledgerRowsFor(page, 'OfficeExpense', exp.id);
    expect(rows).toHaveLength(1);
    expect(rows[0].amount).toBe('27000.00');
  });

  test('FIN-SEC-02 — office delete guard', async ({ page }) => {
    const office = await createOffice(page, qa('QA-HO'));
    const category = await createCategory(page, qa('QA-Rent'));

    // A paid expense gives the office both an expense and a ledger transaction,
    // so the delete must be refused.
    await uiCreateOfficeExpense(page, {
      office: office.name,
      category: category.name,
      amount: '25000.00',
      date: today(),
    });
    const exp = await firstOfficeExpense(page, office.id);
    officeExpenseIds.push(exp.id);
    ledgerRefs.push({ type: 'OfficeExpense', id: exp.id });
    await payOfficeExpense(page, exp.id);

    const del = await page.request.delete(`/api/offices/${office.id}/`, {
      headers: { 'X-CSRFToken': await csrf(page) },
    });

    // `OfficeViewSet.destroy` now refuses an office that still owns expenses or
    // ledger rows, so the silent cascade is gone.
    expect([400, 403], `DELETE office with expenses should be refused, got ${del.status()}`).toContain(
      del.status(),
    );
    expect((await page.request.get(`/api/offices/${office.id}/`)).status()).toBe(200);
    expect((await page.request.get(`/api/office-expenses/${exp.id}/`)).status()).toBe(200);
  });
});

// ─────────────────────────────────────────────────────────────────────────────
// FIN-EC — approval bypass (accounts, RED)
// ─────────────────────────────────────────────────────────────────────────────

test.describe('FIN — approval bypass (accounts, RED)', () => {

  test.beforeEach(async ({ page }) => {
    await loginViaApi(page.request, 'accounts');
  });

  test('FIN-EC-05 — approval gate: an accounts create cannot post to the ledger', async ({ page }) => {
    const office = await createOffice(page, qa('QA-HO'));
    const category = await createCategory(page, qa('QA-Rent'));

    await uiCreateOfficeExpense(page, {
      office: office.name,
      category: category.name,
      amount: '100000.00',
      date: today(),
    });
    const exp = await firstOfficeExpense(page, office.id);
    // The bypass is closed: `status` is neither a form field nor serializer-writable.
    expect(exp.status).toBe('pending');
    officeExpenseIds.push(exp.id);
    ledgerRefs.push({ type: 'OfficeExpense', id: exp.id });

    // A below-management finance user can no longer post money out of the ledger
    // on create: nothing is posted until approve → pay.
    expect(await ledgerRowsFor(page, 'OfficeExpense', exp.id)).toHaveLength(0);

    // The management-gated web approve route is closed to them too (redirects to
    // /dashboard/ rather than approving).
    const approve = await page.request.post(`/finance/office-expenses/${exp.id}/approve/`, {
      form: { action: 'approve' },
      headers: { 'X-CSRFToken': await csrf(page) },
      maxRedirects: 0,
    });
    expect(approve.status()).toBe(302);
    expect(approve.headers()['location'] ?? '').toContain('/dashboard/');
    expect((await (await page.request.get(`/api/office-expenses/${exp.id}/`)).json()).status)
      .toBe('pending');
    expect(await ledgerRowsFor(page, 'OfficeExpense', exp.id)).toHaveLength(0);
  });
});
