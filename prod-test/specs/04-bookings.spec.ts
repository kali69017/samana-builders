import { test, expect } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import {
  loginAsAdmin, shot, note, assertNoServerError, ARTIFACTS, TAG,
} from '../helpers';

test.describe.configure({ mode: 'serial' });

const STATE = path.join(ARTIFACTS, 'state-bookings.json');

/**
 * Plot economics from the imported sheet: price 2,500,000 + development 50,000
 * + lease 25,000 + other 10,000 = `Plot.total_cost` 2,585,000, holding deposit
 * 250,000. The booking form rejects a `total_amount` below total_cost and an
 * `advance_paid` below the holding deposit, so both floors are honoured here
 * and probed deliberately in the guard test at the end.
 */
const PLOT_TOTAL_COST = 2_585_000;
const HOLDING_DEPOSIT = 250_000;

test.describe('04 Bookings', () => {
  test('plot picker groups plots under their project', async ({ page }) => {
    await loginAsAdmin(page);
    await page.goto('/bookings/create/');
    await assertNoServerError(page, 'booking form');

    const groups = await page.locator('select[name="plot"] optgroup')
      .evaluateAll((els) => els.map((e) => (e as HTMLOptGroupElement).label));
    note(`04-bookings: plot picker optgroups: ${groups.join(' | ')}`);
    expect(groups.length, 'plots should be grouped by project').toBeGreaterThan(0);
    expect(groups.some((g) => g.includes(TAG))).toBe(true);

    // Closed projects must not appear at all — the client was explicit.
    expect(groups.join(' ')).not.toContain('Samana Builders and Developers');
    expect(groups.join(' ')).not.toContain('Samana Developers');

    await shot(page, '04-bookings-01-grouped-plot-picker');
  });

  test('create ten bookings', async ({ page }) => {
    test.setTimeout(900_000);
    await loginAsAdmin(page);
    const made: Array<{ plot: string; customer: string; url: string; code: string }> = [];

    for (let i = 1; i <= 10; i++) {
      const plotLabel = `Q${String(i).padStart(3, '0')}`;
      await page.goto('/bookings/create/');

      // Pick the customer by our run tag so this never grabs a real client.
      const customerOptions = page.locator('select[name="customer"] option');
      const count = await customerOptions.count();
      let customerValue = '';
      let customerText = '';
      let seen = 0;
      for (let o = 0; o < count; o++) {
        const text = (await customerOptions.nth(o).textContent()) || '';
        if (text.includes(TAG)) {
          seen++;
          if (seen === i) {
            customerValue = (await customerOptions.nth(o).getAttribute('value')) || '';
            customerText = text.trim();
            break;
          }
        }
      }
      expect(customerValue, `no tagged customer #${i} in the picker`).not.toBe('');
      await page.selectOption('select[name="customer"]', customerValue);

      // And the plot by its number, inside the tagged project's optgroup.
      const plotOptions = page.locator('select[name="plot"] option');
      const pc = await plotOptions.count();
      let plotValue = '';
      for (let o = 0; o < pc; o++) {
        const text = (await plotOptions.nth(o).textContent()) || '';
        if (text.includes(plotLabel)) {
          plotValue = (await plotOptions.nth(o).getAttribute('value')) || '';
          break;
        }
      }
      expect(plotValue, `plot ${plotLabel} not offered`).not.toBe('');
      await page.selectOption('select[name="plot"]', plotValue);

      await page.fill('[name="total_amount"]', String(PLOT_TOTAL_COST + i * 10_000));
      await page.fill('[name="advance_paid"]', String(HOLDING_DEPOSIT));
      await page.fill('[name="notes"]', `Acceptance booking ${i} (${TAG})`).catch(() => {});

      if (i === 1) await shot(page, '04-bookings-02-form-filled');

      await page.click('button[type="submit"], input[type="submit"]');
      await page.waitForLoadState('domcontentloaded');

      if (page.url().includes('/create')) {
        const errs = await page.locator('.alert-error, .form-error').allTextContents();
        await shot(page, `04-bookings-ERROR-${plotLabel}`);
        note(`04-bookings: FAILED ${plotLabel}: ${errs.join(' | ').slice(0, 300)}`);
        expect(page.url(), `booking ${plotLabel} rejected: ${errs.join(' | ')}`)
          .not.toContain('/create');
      }

      const body = await page.content();
      const code = (body.match(/BKG-\d{5}/) || ['?'])[0];
      made.push({ plot: plotLabel, customer: customerText, url: page.url(), code });
      note(`04-bookings: ${plotLabel} -> ${code} for ${customerText}`);
    }

    fs.writeFileSync(STATE, JSON.stringify(made, null, 2), 'utf8');
    expect(made).toHaveLength(10);

    await page.goto('/bookings/');
    await assertNoServerError(page, 'booking list');
    await shot(page, '04-bookings-03-list');
  });

  test('a booking below plot cost is refused', async ({ page }) => {
    await loginAsAdmin(page);
    await page.goto('/bookings/create/');

    const plotOptions = page.locator('select[name="plot"] option');
    const pc = await plotOptions.count();
    let plotValue = '';
    for (let o = 0; o < pc; o++) {
      const text = (await plotOptions.nth(o).textContent()) || '';
      if (text.includes("Q012")) {
        plotValue = (await plotOptions.nth(o).getAttribute('value')) || '';
        break;
      }
    }
    test.skip(!plotValue, 'Q012 not available to probe the price floor');

    const customerOption = page.locator('select[name="customer"] option')
      .filter({ hasText: TAG }).first();
    await page.selectOption('select[name="customer"]',
      (await customerOption.getAttribute('value')) || '');
    await page.selectOption('select[name="plot"]', plotValue);

    // Choosing a plot kicks off an async price lookup (`plot_price_json`) that
    // writes `total_amount`. Typing before it resolves means the JS overwrites
    // the test's value and the server never sees the under-price — which is
    // exactly how this probe silently passed a full-price booking first time.
    // Wait for the auto-filled value to land, THEN undercut it.
    await expect
      .poll(async () => page.inputValue('[name="total_amount"]'), { timeout: 20_000 })
      .toMatch(/^\d{5,}/);
    const autofilled = await page.inputValue('[name="total_amount"]');
    note(`04-bookings: price autofill produced ${autofilled} before the under-price probe`);

    // Deliberately below `Plot.total_cost`.
    await page.fill('[name="total_amount"]', '1000');
    await page.fill('[name="advance_paid"]', String(HOLDING_DEPOSIT));
    await page.click('button[type="submit"], input[type="submit"]');
    await page.waitForLoadState('domcontentloaded');

    const errs = (await page.locator('.alert-error, .form-error').allTextContents()).join(' ');
    note(`04-bookings: under-price guard said: ${errs.slice(0, 200)}`);
    await shot(page, '04-bookings-04-underprice-refused');
    expect(page.url(), 'an under-priced booking must not be accepted').toContain('/create');
  });

  test('confirm the first booking', async ({ page }) => {
    await loginAsAdmin(page);
    const made = JSON.parse(fs.readFileSync(STATE, 'utf8'));
    await page.goto(made[0].url);
    await assertNoServerError(page, 'booking detail');
    await shot(page, '04-bookings-05-detail-before-confirm');

    const confirm = page.locator('a,button').filter({ hasText: /^\s*(Confirm)/i }).first();
    if (await confirm.count()) {
      page.once('dialog', (d) => d.accept());
      await confirm.click();
      await page.waitForLoadState('domcontentloaded');
      // The confirm page may be a form of its own.
      const submit = page.locator('button[type="submit"], input[type="submit"]');
      if (await submit.count()) {
        page.once('dialog', (d) => d.accept());
        await submit.first().click();
        await page.waitForLoadState('domcontentloaded');
      }
      await assertNoServerError(page, 'booking confirm');
      await shot(page, '04-bookings-06-after-confirm');
      note(`04-bookings: confirmed ${made[0].code}; page says ${page.url()}`);
    } else {
      note('04-bookings: no Confirm control on the detail page');
    }
  });
});
