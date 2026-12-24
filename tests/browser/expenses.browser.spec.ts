/**
 * Samana ERP — expenses module BROWSER suite.
 *
 * Drives the web-only expenses module through the rendered UI (`page` + admin
 * storageState). There is no DRF ViewSet for `Expense`, so every expense is
 * created/edited/approved/rejected/paid/deleted through the Django forms, and
 * the financial ledger side-effects are asserted against the Voucher API
 * (`/api/vouchers/`).
 *
 * CONFIRMED BUGS — written RED on purpose (assert the SECURE behaviour, which
 * currently fails):
 *   - EXP-EC-01          GET-mutation (docs/qa/findings-confirmed.md F4)
 *   - EXP-SEC-04/05      stored XSS via the receipt FileField (F4)
 *   - EXP-SEC-06         unauthenticated /media/ serving
 *
 * The dev server is whatever `baseURL` the active config points at, with
 * DJANGO_DEBUG=True.
 */
import { test, expect, Page } from '@playwright/test';
import { loginViaApi } from '../helpers/auth';
import { ledgerRowsFor } from '../helpers/ledger';

// ─────────────────────────────────────────────────────────────────────────────
// Helpers
// ─────────────────────────────────────────────────────────────────────────────

/** Unique, timestamped fixture token (safe for regex / list matching). */
const qa = (id: string) => `${id}-${Date.now()}-${Math.floor(Math.random() * 1e6)}`;

const today = () => new Date().toISOString().slice(0, 10);

/** Read the csrftoken cookie from the page context (valid post-login token). */
async function csrf(page: Page): Promise<string> {
  const cookies = await page.context().cookies();
  return cookies.find((c) => c.name === 'csrftoken')?.value ?? '';
}

// Tracked for afterAll cleanup (projects cascade their expenses).
const createdProjectIds: number[] = [];

async function createProject(page: Page, opts: { name?: string; status?: string } = {}): Promise<{ id: number; name: string }> {
  const name = opts.name ?? qa('QA-Exp');
  const res = await page.request.post('/api/projects/', {
    data: {
      name,
      description: 'QA expenses browser fixture',
      location: 'QA',
      total_plots: 0,
      status: opts.status ?? 'booking_open',
      // A project needs at least one phase unless its status is `coming_soon`
      // (properties/serializers.py: "A project must have at least one phase
      // unless its status is Coming Soon"). These fixtures predate that rule,
      // which is why every one of them got a 400. The phase mirrors the
      // project's status so a Completed/Inactive project never carries a
      // Booking Open phase, which is separately refused. `total_plots` is
      // derived from the phase sum, so the project-level value is ignored.
      phases: [{
        name: 'P1', phase_number: 1, total_plots: 200,
        status: opts.status ?? 'booking_open', price_per_marla: '100',
      }],
    },
    headers: { 'X-CSRFToken': await csrf(page) },
  });
  expect(res.status(), `create project ${name}`).toBe(201);
  const body = await res.json();
  createdProjectIds.push(body.id);
  return { id: body.id, name };
}

/** Locate an expense's pk on the list page by its unique description. */
async function findExpensePk(page: Page, description: string): Promise<number> {
  const html = await (await page.request.get('/expenses/')).text();
  const esc = description.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const m = html.match(new RegExp(`<tr[\\s\\S]*?${esc}[\\s\\S]*?href="/expenses/(\\d+)/"`));
  if (!m) throw new Error(`Expense "${description}" not found on /expenses/`);
  return Number(m[1]);
}

/** Read an expense's status from its detail page HTML. */
async function getStatus(page: Page, pk: number): Promise<string> {
  const html = await (await page.request.get(`/expenses/${pk}/`)).text();
  if (html.includes('>Pending Approval</span>')) return 'pending';
  if (html.includes('>Approved</span>')) return 'approved';
  if (html.includes('>Paid</span>')) return 'paid';
  if (html.includes('>Rejected</span>')) return 'rejected';
  return 'unknown';
}

/** Ledger rows (Voucher API) for an expense (reference_type='Expense', reference_id=pk). */
async function ledgerFor(page: Page, pk: number): Promise<any[]> {
  return ledgerRowsFor(page.request, 'Expense', pk);
}

/**
 * Drive the create form in the browser. Returns the new expense pk (located on
 * the list page by its unique description).
 */
async function uiCreateExpense(
  page: Page,
  opts: { projectName: string; description: string; amount: string },
): Promise<number> {
  await page.goto('/expenses/create/');
  await page.getByLabel(/Project/).selectOption({ label: opts.projectName });
  await page.getByLabel(/Expense Type/).selectOption({ label: 'Internal' });
  await page.getByLabel(/Amount/).fill(opts.amount);
  await page.getByLabel(/Expense Date/).fill(today());
  await page.getByLabel(/Description/).fill(opts.description);
  await page.getByLabel(/Paid To/).fill('ACME');
  await fillExpenseAccountsViaUi(page);
  await page.getByRole('button', { name: 'Add Expense' }).click();
  await expect(page).toHaveURL(/\/expenses\/$/);
  return findExpensePk(page, opts.description);
}

/**
 * Fill the three account fields `ExpenseForm` requires but this suite never set:
 * `expense_account`, `paid_from` and `payment_method`. Omitting them makes
 * `finance.accounting` reject the submit with the **non-field** error "Select an
 * expense account.", so the page simply re-renders and the only symptom was a
 * `toHaveURL` timeout. These selects render without a `for` attribute, so they
 * are reached by name — the exception `tests/HEALING.md:27-31` sanctions.
 */
async function fillExpenseAccountsViaUi(page: Page): Promise<void> {
  // Resolve by id rather than option text: `selectOption`'s `label` must be a
  // string, so a regex is rejected outright ("expected string, got object").
  const heads = await expenseAccountHeads(page.request);
  await page.locator('select[name="payment_method"]').selectOption('cash');
  await page.locator('select[name="paid_from"]').selectOption(String(heads.cash));
  await page.locator('select[name="expense_account"]').selectOption(String(heads.expense));
}

/** Create a project + a pending expense via the UI, returning both ids. */
async function newPendingExpense(
  page: Page,
  id: string,
  amount = '500.00',
): Promise<{ pid: number; eid: number; description: string }> {
  const project = await createProject(page);
  const description = qa(id);
  const eid = await uiCreateExpense(page, {
    projectName: project.name,
    description,
    amount,
  });
  return { pid: project.id, eid, description };
}

// ─────────────────────────────────────────────────────────────────────────────
// Cleanup
// ─────────────────────────────────────────────────────────────────────────────

test.afterAll(async ({ request }) => {
  await loginViaApi(request, 'admin');
  const state = await request.storageState();
  const token = state.cookies.find((c) => c.name === 'csrftoken')?.value ?? '';
  const header = { 'X-CSRFToken': token };

  // Posted vouchers are immutable; there is no ledger cleanup to perform.

  // Delete created projects (cascades any remaining expenses).
  for (const id of createdProjectIds) {
    try {
      // Children first: `DELETE /api/projects/<id>/` now refuses (400)
      // while the project has plots, rather than cascading them and their
      // bookings away silently (PROP-SEC-07).
      const plots = await (await request.get(`/api/plots/?project=${id}`)).json();
      for (const plot of Array.isArray(plots) ? plots : []) {
        const bks = await (await request.get(`/api/bookings/?plot=${plot.id}`)).json();
        for (const bk of Array.isArray(bks) ? bks : []) {
          await request.delete(`/api/bookings/${bk.id}/`, { headers: header });
        }
        await request.delete(`/api/plots/${plot.id}/`, { headers: header });
      }
      await request.delete(`/api/projects/${id}/`, { headers: header });
    } catch {
      /* already gone */
    }
  }
});

// ─────────────────────────────────────────────────────────────────────────────
// Happy-path flows (UI driven)
// ─────────────────────────────────────────────────────────────────────────────

/**
 * Resolve the account heads `ExpenseForm` requires.
 *
 * The form's fields are `['project', 'expense_account', 'paid_from', ...,
 * 'payment_method', ...]`, but this fixture only ever posted project /
 * description / amount / type / paid_to / date. `finance.accounting`
 * then refused it with "Select an expense account." — a **non-field** error, so
 * the only visible symptom was a 200 where a 302 was expected. The fixture
 * predates those fields; the app is right.
 *
 * Resolved from the live chart of accounts rather than hard-coded ids, which
 * differ per database: the expense account must be a non-root head under `5`
 * (`validate_expense_account`), and `paid_from` must be flagged `cash` or
 * `bank` to match `payment_method` (`validate_cash_bank_account`).
 */
let cachedHeads: { expense: number; cash: number } | null = null;
async function expenseAccountHeads(
  ctx: APIRequestContext,
): Promise<{ expense: number; cash: number }> {
  if (cachedHeads) return cachedHeads;
  const res = await ctx.get('/api/account-heads/');
  const heads = (await res.json()) as Array<{
    id: number; code: string; account_kind: string | null; is_active: boolean;
  }>;
  const expense = heads.find(
    (h) => h.code.startsWith('5.') && h.code.split('.').length >= 3 && h.is_active);
  const cash = heads.find((h) => h.account_kind === 'cash' && h.is_active);
  expect(expense, 'an expense account head under 5 must exist').toBeTruthy();
  expect(cash, 'a cash account head must exist').toBeTruthy();
  cachedHeads = { expense: expense!.id, cash: cash!.id };
  return cachedHeads;
}

test.describe('EXP — browser flows', () => {
  test.beforeEach(async ({ page }) => { await loginViaApi(page.request, 'admin'); });

  test('EXP-HP-01 — create expense lands as pending (no ledger)', async ({ page }) => {
    const { eid } = await newPendingExpense(page, 'EXP-HP-01', '5000.00');

    expect(await getStatus(page, eid)).toBe('pending');
    expect(await ledgerFor(page, eid)).toHaveLength(0);
  });

  test('EXP-HP-02 — approve posts the ledger exactly once', async ({ page }) => {
    const { eid } = await newPendingExpense(page, 'EXP-HP-02', '5001.50');

    await page.goto(`/expenses/${eid}/`);
    await page.getByRole('button', { name: '✓ Approve' }).click();
    await expect(page).toHaveURL(/\/expenses\/$/);

    expect(await getStatus(page, eid)).toBe('approved');
    const ledger = await ledgerFor(page, eid);
    expect(ledger).toHaveLength(1);
    expect(ledger[0].amount).toBe('5001.50');
    expect(ledger[0].direction).toBe('out');
    expect(ledger[0].transaction_type).toBe('office_expense');
  });

  test('EXP-HP-04 — reject writes no ledger row', async ({ page }) => {
    const { eid } = await newPendingExpense(page, 'EXP-HP-04', '5003.00');

    await page.goto(`/expenses/${eid}/`);
    await page.getByRole('button', { name: '✗ Reject' }).click();
    await expect(page).toHaveURL(/\/expenses\/$/);

    expect(await getStatus(page, eid)).toBe('rejected');
    expect(await ledgerFor(page, eid)).toHaveLength(0);
  });

  test('EXP-HP-03 — mark-paid keeps the ledger at one row', async ({ page }) => {
    const { eid } = await newPendingExpense(page, 'EXP-HP-03', '5002.00');

    await page.goto(`/expenses/${eid}/`);
    await page.getByRole('button', { name: '✓ Approve' }).click();
    await expect(page).toHaveURL(/\/expenses\/$/);
    expect(await ledgerFor(page, eid)).toHaveLength(1);

    await page.goto(`/expenses/${eid}/`);
    await page.getByRole('button', { name: 'Mark Paid' }).click();
    await expect(page).toHaveURL(/\/expenses\/$/);

    expect(await getStatus(page, eid)).toBe('paid');
    const ledger = await ledgerFor(page, eid);
    expect(ledger).toHaveLength(1);
    expect(ledger[0].amount).toBe('5002.00');
  });

  test('EXP-HP-05 — edit a pending expense', async ({ page }) => {
    const { eid } = await newPendingExpense(page, 'EXP-HP-05', '5000.00');
    const newDescription = qa('EXP-HP-05-edited');

    await page.goto(`/expenses/${eid}/edit/`);
    await page.getByLabel(/Amount/).fill('7500.00');
    await page.getByLabel(/Description/).fill(newDescription);
    await page.getByRole('button', { name: 'Save Changes' }).click();
    await expect(page).toHaveURL(/\/expenses\/$/);

    expect(await getStatus(page, eid)).toBe('pending');
    expect(await ledgerFor(page, eid)).toHaveLength(0);
    const html = await (await page.request.get(`/expenses/${eid}/`)).text();
    expect(html).toContain('Rs. 7500');
  });

  test('EXP-HP-08 — delete an expense (confirm page)', async ({ page }) => {
    const { eid, description } = await newPendingExpense(page, 'EXP-HP-08', '5010.00');

    await page.goto(`/expenses/${eid}/delete/`);
    await expect(page.getByRole('heading', { name: 'Delete Expense' })).toBeVisible();
    await page.getByRole('button', { name: /Yes, Delete/ }).click();
    await expect(page).toHaveURL(/\/expenses\/$/);

    await expect(page.getByText(description)).toHaveCount(0);
  });
});

// ─────────────────────────────────────────────────────────────────────────────
// Edge cases
// ─────────────────────────────────────────────────────────────────────────────

test.describe('EXP — edge cases (browser)', () => {
  test.beforeEach(async ({ page }) => { await loginViaApi(page.request, 'admin'); });

  test('EXP-EC-06 — zero / negative amount rejected', async ({ page }) => {
    const project = await createProject(page);

    for (const amount of ['0', '-1500']) {
      const description = qa('EXP-EC-06');
      await page.goto('/expenses/create/');
      await page.getByLabel(/Project/).selectOption({ label: project.name });
      await page.getByLabel(/Expense Type/).selectOption({ label: 'Internal' });
      await page.getByLabel(/Amount/).fill(amount);
      await page.getByLabel(/Expense Date/).fill(today());
      await page.getByLabel(/Description/).fill(description);
      // Fill the required account fields, otherwise the re-render is caused by
      // "Select an expense account." and the amount is never reached.
      await fillExpenseAccountsViaUi(page);
      await page.getByRole('button', { name: 'Add Expense' }).click();

      // Re-rendered (no redirect) with the raw DB-constraint non-field error.
      // The text appears twice (summary + inline), so pin the inline <li>.
      await expect(page).toHaveURL(/\/expenses\/create\/$/);
      await expect(
        page.getByText('Constraint “expense_amount_positive” is violated.', { exact: true }),
      ).toBeVisible();

      const listHtml = await (await page.request.get('/expenses/')).text();
      expect(listHtml).not.toContain(description);
    }
  });

  test('EXP-EC-07 — edit is locked on an approved expense', async ({ page }) => {
    const { eid } = await newPendingExpense(page, 'EXP-EC-07', '5000.00');

    await page.goto(`/expenses/${eid}/`);
    await page.getByRole('button', { name: '✓ Approve' }).click();
    await expect(page).toHaveURL(/\/expenses\/$/);

    await page.goto(`/expenses/${eid}/edit/`);
    await expect(page).toHaveURL(new RegExp(`/expenses/${eid}/$`));
    await expect(page.getByText('An approved/paid expense can no longer be edited.')).toBeVisible();
    expect(await getStatus(page, eid)).toBe('approved');
  });

  test('EXP-EC-01 — approve/reject/mark-paid refuse GET (F4 fixed)', async ({ page }) => {
    // F4 is FIXED: expenses/views.py stamps @require_POST on all three views, so
    // a GET is 405 and nothing moves. `page.goto()` cannot be used to assert this
    // — Chromium turns a 405 into net::ERR_HTTP_RESPONSE_CODE_FAILURE — so the
    // navigation is issued through the page's own request context instead.
    const a = await newPendingExpense(page, 'EXP-EC-01', '6001.00');
    const b = await newPendingExpense(page, 'EXP-EC-01', '6002.00');
    const c = await newPendingExpense(page, 'EXP-EC-01', '6003.00');

    for (const [eid, route] of [[a.eid, 'approve'], [b.eid, 'reject'], [c.eid, 'mark-paid']] as const) {
      const res = await page.request.get(`/expenses/${eid}/${route}/`, { maxRedirects: 0 });
      expect(res.status(), route).toBe(405);
    }

    expect(await getStatus(page, a.eid)).toBe('pending');
    expect(await getStatus(page, b.eid)).toBe('pending');
    expect(await getStatus(page, c.eid)).toBe('pending');
  });
});

// ─────────────────────────────────────────────────────────────────────────────
// Security (RED on purpose)
// ─────────────────────────────────────────────────────────────────────────────

test.describe('EXP — security (browser, RED)', () => {
  test.beforeEach(async ({ page }) => { await loginViaApi(page.request, 'admin'); });

  test('EXP-SEC-04 — SVG receipt upload is rejected (RED)', async ({ page }) => {
    const project = await createProject(page);
    await page.goto('/expenses/create/');
    await page.getByLabel(/Project/).selectOption({ label: project.name });
    await page.getByLabel(/Amount/).fill('500.00');
    await page.getByLabel(/Expense Date/).fill(today());
    await page.getByLabel(/Description/).fill(qa('EXP-SEC-04'));
    await page.getByLabel(/Receipt/).setInputFiles({
      name: `poc-${Date.now()}.svg`,
      mimeType: 'image/svg+xml',
      buffer: Buffer.from(
        `<svg xmlns="http://www.w3.org/2000/svg" onload="alert(document.domain)"><script>fetch('/expenses/')</script></svg>`,
      ),
    });
    // Without these the submit is refused for a missing expense account, and the
    // re-render this test asserts would prove nothing about the upload.
    await fillExpenseAccountsViaUi(page);
    await page.getByRole('button', { name: 'Add Expense' }).click();

    // FIXED: receipt_attachment carries a FileExtensionValidator, so the SVG is
    // refused by name and the form re-renders with that error.
    await expect(page).toHaveURL(/\/expenses\/create\/$/);
    // The message renders twice (error summary + inline field error).
    await expect(page.getByText(/File extension .svg. is not allowed/).first()).toBeVisible();
  });

  test('EXP-SEC-05 — HTML receipt upload is rejected (RED)', async ({ page }) => {
    const project = await createProject(page);
    await page.goto('/expenses/create/');
    await page.getByLabel(/Project/).selectOption({ label: project.name });
    await page.getByLabel(/Amount/).fill('500.00');
    await page.getByLabel(/Expense Date/).fill(today());
    await page.getByLabel(/Description/).fill(qa('EXP-SEC-05'));
    await page.getByLabel(/Receipt/).setInputFiles({
      name: `poc-${Date.now()}.html`,
      mimeType: 'text/html',
      buffer: Buffer.from('<script>alert(document.domain)</script>'),
    });
    // See EXP-SEC-04: without the account fields the re-render proves nothing.
    await fillExpenseAccountsViaUi(page);
    await page.getByRole('button', { name: 'Add Expense' }).click();

    // FIXED: the FileExtensionValidator refuses .html.
    await expect(page).toHaveURL(/\/expenses\/create\/$/);
    // The message renders twice (error summary + inline field error).
    await expect(page.getByText(/File extension .html. is not allowed/).first()).toBeVisible();
  });

  test('EXP-SEC-06 — unauthenticated /media/ serving (RED)', async ({ page, playwright, baseURL }) => {
    const project = await createProject(page);
    const description = qa('EXP-SEC-06');

    await page.goto('/expenses/create/');
    await page.getByLabel(/Project/).selectOption({ label: project.name });
    await page.getByLabel(/Amount/).fill('500.00');
    await page.getByLabel(/Expense Date/).fill(today());
    await page.getByLabel(/Description/).fill(description);
    await page.getByLabel(/Receipt/).setInputFiles({
      name: `invoice-${Date.now()}.png`,
      mimeType: 'image/png',
      buffer: Buffer.from('invoice'),
    });
    await fillExpenseAccountsViaUi(page);
    await page.getByRole('button', { name: 'Add Expense' }).click();
    await expect(page).toHaveURL(/\/expenses\/$/);

    const eid = await findExpensePk(page, description);
    const detailHtml = await (await page.request.get(`/expenses/${eid}/`)).text();
    const m = detailHtml.match(/href="(\/media\/[^"]+)"/);
    expect(m).toBeTruthy();

    // Use the configured baseURL — the hard-coded 127.0.0.1:8000 pointed this
    // request at a different instance's server.
    const anon = await playwright.request.newContext({ baseURL });
    const res = await anon.get(m![1], { maxRedirects: 0 });
    await anon.dispose();

    // CONFIRMED BUG: media is served with no authentication — the invoice must
    // be gated behind login (302/403).
    expect(res.status()).toBeGreaterThanOrEqual(300);
  });
});
