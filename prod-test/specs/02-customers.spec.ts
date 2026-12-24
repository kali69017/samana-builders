import { test, expect } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import {
  loginAsAdmin, shot, note, assertNoServerError, ARTIFACTS, TAG,
} from '../helpers';

test.describe.configure({ mode: 'serial' });

/**
 * Ten customers, varied on purpose rather than ten copies of one row:
 * different cities, occupations, and two with no email so the notification
 * paths that branch on a missing contact are exercised. Every name carries the
 * run tag so the owner can find and purge them.
 */
export const CUSTOMERS = [
  { first: 'Imran',   last: 'Qureshi',  city: 'Lahore',     occupation: 'Business', email: `imran.${TAG}@example.com`,  phone: '+92-300-1000001' },
  { first: 'Ayesha',  last: 'Siddiqui', city: 'Karachi',    occupation: 'Doctor',   email: `ayesha.${TAG}@example.com`, phone: '+92-300-1000002' },
  { first: 'Bilal',   last: 'Hussain',  city: 'Islamabad',  occupation: 'Engineer', email: `bilal.${TAG}@example.com`,  phone: '+92-300-1000003' },
  { first: 'Sana',    last: 'Tariq',    city: 'Rawalpindi', occupation: 'Teacher',  email: `sana.${TAG}@example.com`,   phone: '+92-300-1000004' },
  { first: 'Usman',   last: 'Sheikh',   city: 'Faisalabad', occupation: 'Business', email: `usman.${TAG}@example.com`,  phone: '+92-300-1000005' },
  { first: 'Hira',    last: 'Nawaz',    city: 'Multan',     occupation: 'Lawyer',   email: `hira.${TAG}@example.com`,   phone: '+92-300-1000006' },
  { first: 'Kamran',  last: 'Abbasi',   city: 'Peshawar',   occupation: 'Engineer', email: '',                          phone: '+92-300-1000007' },
  { first: 'Nadia',   last: 'Farooq',   city: 'Quetta',     occupation: 'Banker',   email: `nadia.${TAG}@example.com`,  phone: '+92-300-1000008' },
  { first: 'Zeeshan', last: 'Malik',    city: 'Sialkot',    occupation: 'Business', email: '',                          phone: '+92-300-1000009' },
  { first: 'Mehwish', last: 'Raza',     city: 'Gujranwala', occupation: 'Architect', email: `mehwish.${TAG}@example.com`, phone: '+92-300-1000010' },
];

const CREATED = path.join(ARTIFACTS, 'created-customers.json');

test.describe('02 Customers', () => {
  test('create ten customers', async ({ page }) => {
    test.setTimeout(600_000);
    await loginAsAdmin(page);

    const made: Array<{ name: string; url: string; code: string }> = [];

    for (const [i, c] of CUSTOMERS.entries()) {
      const n = String(i + 1).padStart(2, '0');
      await page.goto('/customers/create/');
      await assertNoServerError(page, `customer form ${n}`);

      await page.fill('[name="first_name"]', c.first);
      await page.fill('[name="last_name"]', `${c.last} ${TAG}`);
      if (c.email) await page.fill('[name="email"]', c.email);
      await page.fill('[name="phone"]', c.phone);
      await page.fill('[name="city"]', c.city);
      await page.fill('[name="address"]', `${100 + i} Model Town, ${c.city}`);
      // CNIC is `pattern="[0-9]{13}" maxlength="13"` — thirteen digits, no
      // dashes. A dashed CNIC fails HTML5 validation, so the browser silently
      // refuses to submit and the page looks like a server rejection with no
      // error text. That is exactly how this spec failed first time round.
      await page.fill('[name="cnic"]', `3520${String(100000000 + i).slice(0, 9)}`);
      // `occupation` is a <select>, not a text input. Fall back to "Other" +
      // the free-text twin when the label is not one of the fixed choices.
      const occ = page.locator('select[name="occupation"]');
      const chose = await occ.selectOption({ label: c.occupation }).then(
        () => true,
        () => false,
      );
      if (!chose) {
        await occ.selectOption({ label: 'Other' }).catch(() => {});
        await page.fill('[name="occupation_other"]', c.occupation).catch(() => {});
      }
      await page.fill('[name="nominee_name"]', `${c.first} Nominee`);
      await page.fill('[name="relationship"]', i % 2 ? 'Wife' : 'Father');

      if (i === 0) await shot(page, `02-customers-01-form-filled`);

      await page.click('button[type="submit"], input[type="submit"]');
      await page.waitForLoadState('domcontentloaded');

      const body = await page.content();
      const stillOnForm = page.url().includes('/create');
      if (stillOnForm) {
        await shot(page, `02-customers-ERROR-${n}-${c.first}`);
        note(`02-customers: FAILED to create ${c.first} ${c.last} — form redisplayed`);
        // Surface the validation message rather than a bare failure.
        // The ERP renders errors as `.alert-error` (summary) and `.form-error`
        // (per field) — not Django's default `.errorlist`.
        const errs = await page.locator('.alert-error, .form-error').allTextContents();
        note(`02-customers: validation said: ${errs.join(' | ').slice(0, 300)}`);
        expect(stillOnForm, `customer ${c.first} was rejected: ${errs.join(' | ')}`).toBe(false);
      }

      const code = (body.match(/CUS-\d{5}/) || ['?'])[0];
      made.push({ name: `${c.first} ${c.last}`, url: page.url(), code });
      note(`02-customers: created ${c.first} ${c.last} ${TAG} -> ${code} (${page.url()})`);
    }

    fs.writeFileSync(CREATED, JSON.stringify(made, null, 2), 'utf8');
    expect(made).toHaveLength(10);

    await page.goto('/customers/');
    await assertNoServerError(page, 'customer list');
    await shot(page, '02-customers-02-list-after-create');
  });

  test('search finds the new customers', async ({ page }) => {
    await loginAsAdmin(page);
    await page.goto(`/customers/?search=${TAG}`);
    await assertNoServerError(page, 'customer search');
    const rows = await page.locator('table tbody tr').count();
    note(`02-customers: search for ${TAG} returned ${rows} rows`);
    expect(rows).toBeGreaterThanOrEqual(10);
    await shot(page, '02-customers-03-search-results');
  });

  test('customer detail page renders', async ({ page }) => {
    await loginAsAdmin(page);
    const made = JSON.parse(fs.readFileSync(CREATED, 'utf8'));
    await page.goto(made[0].url);
    await assertNoServerError(page, 'customer detail');
    await expect(page.locator('body')).toContainText(TAG);
    await shot(page, '02-customers-04-detail');
    note(`02-customers: detail page renders for ${made[0].code}`);
  });
});
