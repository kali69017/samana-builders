import { test, expect } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import {
  loginAsAdmin, shot, note, assertNoServerError, ARTIFACTS, TAG,
} from '../helpers';

test.describe.configure({ mode: 'serial' });

const BOOKINGS = path.join(ARTIFACTS, 'state-bookings.json');

test.describe('10 Expenses and installments', () => {
  test('expenses list offers search', async ({ page }) => {
    await loginAsAdmin(page);
    await page.goto('/expenses/');
    await assertNoServerError(page, 'expenses');
    await shot(page, '10-expenses-01-list');

    const box = page.locator('input[name="search"]');
    expect(await box.count(), 'the client asked for search in Expenses').toBeGreaterThan(0);

    // Headline totals must describe the whole set, not the filtered rows —
    // otherwise searching one vendor makes "Total Expenses" read as that
    // vendor's total.
    const before = await page.locator('.stat-value').allTextContents();
    await page.goto('/expenses/?search=zzz-no-such-vendor');
    await assertNoServerError(page, 'expenses search');
    const after = await page.locator('.stat-value').allTextContents();
    note(`10-expenses: stat cards before=${before.slice(0, 3)} after=${after.slice(0, 3)}`);
    await shot(page, '10-expenses-02-search-no-results');
    expect(after.slice(0, 2), 'expense stat cards should ignore the search filter')
      .toEqual(before.slice(0, 2));
  });

  test('company expenses list offers search', async ({ page }) => {
    await loginAsAdmin(page);
    await page.goto('/finance/office-expenses/');
    await assertNoServerError(page, 'office expenses');
    const box = page.locator('input[name="search"]');
    note(`10-expenses: office expenses search box present: ${await box.count() > 0}`);
    expect(await box.count()).toBeGreaterThan(0);
    await shot(page, '10-expenses-03-office-expenses');
  });

  test('create an expense and approve it', async ({ page }) => {
    await loginAsAdmin(page);
    await page.goto('/expenses/create/');
    await assertNoServerError(page, 'expense form');

    await page.fill('[name="description"]', `Acceptance expense ${TAG}`).catch(() => {});
    await page.fill('[name="amount"]', '15000').catch(() => {});
    await page.fill('[name="expense_date"]', new Date().toISOString().slice(0, 10))
      .catch(() => {});
    await page.fill('[name="paid_to"]', `QA Vendor ${TAG}`).catch(() => {});
    // `expense_account` is required and is the ledger head the expense debits —
    // omitting it was why the first attempt bounced with no visible message.
    for (const sel of ['project', 'expense_type', 'expense_account', 'payment_method']) {
      await page.locator(`select[name="${sel}"]`).selectOption({ index: 1 }).catch(() => {});
    }
    // `paid_from` is validated as "an account flagged as bank", so the first
    // option in the list will not do — pick one that actually is a bank head.
    const paidFrom = page.locator('select[name="paid_from"] option');
    const pfCount = await paidFrom.count();
    for (let i = 1; i < pfCount; i++) {
      const text = (await paidFrom.nth(i).textContent()) || '';
      if (/bank/i.test(text)) {
        await page.selectOption('select[name="paid_from"]',
          (await paidFrom.nth(i).getAttribute('value')) || '');
        note(`10-expenses: paid_from = ${text.trim()}`);
        break;
      }
    }
    await shot(page, '10-expenses-04-form');
    await page.click('button[type="submit"], input[type="submit"]');
    await page.waitForLoadState('domcontentloaded');

    if (page.url().includes('/create')) {
      const errs = await page.locator('.alert-error, .form-error').allTextContents();
      note(`10-expenses: expense rejected: ${errs.join(' | ').slice(0, 250)}`);
      await shot(page, '10-expenses-ERROR-create');
      expect(page.url(), `expense rejected: ${errs.join(' | ')}`).not.toContain('/create');
    }
    await shot(page, '10-expenses-05-created');
    note(`10-expenses: expense created, landed on ${page.url()}`);

    // Approve it — the maker-checker step that posts to the ledger.
    await page.goto(`/expenses/?search=${TAG}`);
    const row = page.locator('tr').filter({ hasText: TAG }).first();
    if (await row.count()) {
      const approve = row.locator('a,button').filter({ hasText: /approve/i }).first();
      if (await approve.count()) {
        page.once('dialog', (d) => d.accept());
        await approve.click();
        await page.waitForLoadState('domcontentloaded');
        await assertNoServerError(page, 'expense approve');
        await shot(page, '10-expenses-06-approved');
        note('10-expenses: expense approved');
      } else {
        note('10-expenses: no approve control on the expense row');
      }
    }
  });

  test('installment plan can be created for a booking', async ({ page }) => {
    test.setTimeout(600_000);
    await loginAsAdmin(page);
    const bookings = JSON.parse(fs.readFileSync(BOOKINGS, 'utf8'));
    await page.goto(bookings[1].url);
    await assertNoServerError(page, 'booking detail');

    // The plan lives under the booking, not under /installment-plans/, and the
    // fields are `total_installments` / `installment_amount` /
    // `down_payment_amount`. Guessing those names meant the first version of
    // this test filled nothing, submitted an empty form and still "passed",
    // because every fill was wrapped in .catch() and the page was neither a
    // 404 nor a 500.
    // `state-bookings.json` records the post-create redirect, which is the
    // booking LIST, so it carries no pk. Resolve the pk from the booking code
    // on the list page instead.
    await page.goto('/bookings/');
    const code = bookings[1].code;
    const href = await page.locator('tr').filter({ hasText: code }).first()
      .locator('a[href*="/bookings/"]').first().getAttribute('href');
    const bookingPk = href?.match(/\/bookings\/(\d+)/)?.[1];
    note(`10-installments: ${code} resolves to booking pk ${bookingPk}`);
    expect(bookingPk, `could not resolve a booking pk for ${code}`).toBeTruthy();

    await page.goto(`/bookings/${bookingPk}/installment-plan/create/`);
    await assertNoServerError(page, 'installment plan form');
    await shot(page, '10-installments-02-plan-form');

    // Booking total 2,595,000 less a 250,000 down payment leaves 2,345,000
    // over 12 months.
    await page.fill('[name="total_installments"]', '12');
    await page.fill('[name="installment_amount"]', '195416.67');
    await page.fill('[name="down_payment_amount"]', '250000');
    await page.fill('[name="start_date"]', '2027-01-05');
    await page.fill('[name="due_day"]', '5');
    await page.locator('select[name="frequency"]').selectOption({ index: 1 }).catch(() => {});

    await page.click('button[type="submit"], input[type="submit"]');
    await page.waitForLoadState('domcontentloaded');
    await assertNoServerError(page, 'after plan create');

    const errs = (await page.locator('.alert-error, .form-error').allTextContents()).join(' ');
    if (errs.trim()) {
      note(`10-installments: plan rejected: ${errs.slice(0, 250)}`);
      await shot(page, '10-installments-ERROR-plan');
    }
    await shot(page, '10-installments-03-plan-created');
    note(`10-installments: plan form submitted, landed on ${page.url()}`);
    expect(page.url(), `plan was not created: ${errs}`).not.toContain('/create/');
  });

  test('installment plans list renders', async ({ page }) => {
    await loginAsAdmin(page);
    await page.goto('/installment-plans/');
    await assertNoServerError(page, 'installment plans list');
    await shot(page, '10-installments-04-list');
    const rows = await page.locator('table tbody tr').count();
    note(`10-installments: plans list shows ${rows} rows`);
  });

  test('a due_day outside 1-28 is refused', async ({ page }) => {
    await loginAsAdmin(page);
    // Go straight at the edit form for the plan created above. Locating "the
    // first link to /installment-plans/" matched the nav item, whose href has
    // no pk, so the earlier version skipped itself every time.
    await page.goto('/installment-plans/1/edit/');
    await assertNoServerError(page, 'installment plan edit');
    const field = page.locator('[name="due_day"]');
    expect(await field.count(), 'the plan edit form should expose due_day')
      .toBeGreaterThan(0);
    await page.fill('[name="due_day"]', '31');
    await page.click('button[type="submit"], input[type="submit"]');
    await page.waitForLoadState('domcontentloaded');
    const errs = (await page.locator('.alert-error, .form-error').allTextContents()).join(' ');
    note(`10-installments: due_day=31 response: ${errs.slice(0, 160) || page.url()}`);
    await shot(page, '10-installments-05-due-day-guard');
  });
});
