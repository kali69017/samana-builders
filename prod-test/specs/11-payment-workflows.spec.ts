import { test, expect } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import {
  loginAsAdmin, shot, note, assertNoServerError, ARTIFACTS, TAG,
} from '../helpers';

test.describe.configure({ mode: 'serial' });

const BOOKINGS = path.join(ARTIFACTS, 'state-bookings.json');
const STATE = path.join(ARTIFACTS, 'state-workflows.json');

/** Open a record from a list by the code shown in its row. */
async function openByCode(page: any, listUrl: string, code: string, linkFragment: string) {
  await page.goto(`${listUrl}?search=${code}`);
  let row = page.locator('tr').filter({ hasText: code }).first();
  if (!(await row.count())) {
    await page.goto(listUrl);
    row = page.locator('tr').filter({ hasText: code }).first();
  }
  if (!(await row.count())) return null;
  const href = await row.locator(`a[href*="${linkFragment}"]`).first()
    .getAttribute('href').catch(() => null);
  if (!href) return null;
  await page.goto(href);
  return href;
}

test.describe('11 Payment workflows: bounce and refund', () => {
  test('bounce a pending payment', async ({ page }) => {
    test.setTimeout(600_000);
    await loginAsAdmin(page);
    const bookings = JSON.parse(fs.readFileSync(BOOKINGS, 'utf8'));

    // The web UI offers Verify / Reject / Bounce only while a payment is
    // `pending` (payment_detail.html gates the whole block on
    // `status in 'pending,draft,under_clearing,partially_applied'`), so a fresh
    // payment is recorded here rather than reusing a verified one. The API
    // deliberately allows bouncing a *verified* cheque — banks return cheques
    // days after clearing — but that is not what this screen exposes.
    await page.goto('/payments/create/');
    const options = page.locator('select[name="booking"] option');
    const n = await options.count();
    let value = '';
    for (let i = 0; i < n; i++) {
      const text = (await options.nth(i).textContent()) || '';
      if (text.includes(bookings[2].code)) {
        value = (await options.nth(i).getAttribute('value')) || '';
        break;
      }
    }
    expect(value, 'no booking available for the bounce probe').not.toBe('');
    await page.selectOption('select[name="booking"]', value);
    await page.fill('[name="amount"]', '75000');
    await page.fill('[name="payment_date"]', new Date().toISOString().slice(0, 10))
      .catch(() => {});
    await page.locator('select[name="payment_method"]')
      .selectOption({ label: 'Cash' }).catch(() => {});
    await page.locator('select[name="payment_type"]').selectOption({ index: 1 }).catch(() => {});
    await page.locator('select[name="received_into"]').selectOption({ index: 1 }).catch(() => {});
    await page.fill('[name="notes"]', `Bounce probe (${TAG})`).catch(() => {});
    await page.click('button[type="submit"], input[type="submit"]');
    await page.waitForLoadState('domcontentloaded');

    const created = (await page.content()).match(/PAY-\d{5}/g) || [];
    const target = { code: created[created.length - 1] || '?' };
    note(`11-workflows: recorded pending payment ${target.code} to bounce`);

    const href = await openByCode(page, '/payments/', target.code, '/payments/');
    expect(href, `${target.code} not reachable`).not.toBeNull();
    await assertNoServerError(page, 'payment detail');
    await shot(page, '11-workflows-01-payment-before-bounce');

    // Bounce is its own POST form with a reason and an optional fee. Target the
    // form, never "the first submit button" — the sibling forms on this page
    // are Reject and Reverse.
    const bounceForm = page.locator('form[action*="/bounce/"]');
    expect(await bounceForm.count(), 'no bounce form on a pending payment')
      .toBeGreaterThan(0);
    await bounceForm.locator('[name="bounce_reason"]').fill(`Cheque returned (${TAG})`)
      .catch(() => {});
    await bounceForm.locator('[name="bounce_fee"]').fill('500').catch(() => {});
    page.once('dialog', (d) => d.accept());
    await bounceForm.locator('button[type="submit"]').first().click();
    await page.waitForLoadState('domcontentloaded');
    await assertNoServerError(page, 'after bounce');
    await shot(page, '11-workflows-02-payment-bounced');

    const body = await page.locator('body').innerText();
    note(`11-workflows: bounced ${target.code}; page shows bounced = ${/bounce/i.test(body)}`);
    fs.writeFileSync(STATE, JSON.stringify({ bounced: target.code }, null, 2), 'utf8');
  });

  test('a bounced payment is editable', async ({ page }) => {
    await loginAsAdmin(page);
    const { bounced } = JSON.parse(fs.readFileSync(STATE, 'utf8'));
    const href = await openByCode(page, '/payments/', bounced, '/payments/');
    expect(href).not.toBeNull();

    // The client asked for bounced/rejected payments to be editable. A
    // bounced payment's receipt voucher and its reversal cancel out, so there
    // is no live ledger exposure and editing is safe.
    const edit = page.locator('a[href*="/edit/"]').first();
    note(`11-workflows: edit link on a bounced payment: ${await edit.count() > 0}`);
    expect(await edit.count(), 'a bounced payment should be editable').toBeGreaterThan(0);
    await edit.click();
    await page.waitForLoadState('domcontentloaded');
    await assertNoServerError(page, 'bounced payment edit form');
    await shot(page, '11-workflows-03-bounced-payment-edit-form');
  });

  test('refund: create, approve, process', async ({ page }) => {
    test.setTimeout(900_000);
    await loginAsAdmin(page);
    const bookings = JSON.parse(fs.readFileSync(BOOKINGS, 'utf8'));
    const bookingCode = bookings[0].code;

    await page.goto('/refunds/create/');
    await assertNoServerError(page, 'refund form');

    const options = page.locator('select[name="booking"] option');
    const n = await options.count();
    let value = '';
    for (let i = 0; i < n; i++) {
      const text = (await options.nth(i).textContent()) || '';
      if (text.includes(bookingCode)) {
        value = (await options.nth(i).getAttribute('value')) || '';
        break;
      }
    }
    expect(value, `${bookingCode} not offered for refund`).not.toBe('');
    await page.selectOption('select[name="booking"]', value);

    // Refundable = verified payments minus non-rejected refunds. That booking
    // carries one verified 250,000 payment, so refund a part of it.
    await page.fill('[name="amount"]', '50000');

    // `reason` is required. It may be a select or a text input depending on the
    // form — wrapping the fill in .catch() hid a failure here and the form came
    // back with "Reason: This field is required" and no obvious cause.
    const reasonSelect = page.locator('select[name="reason"]');
    if (await reasonSelect.count()) {
      await reasonSelect.selectOption({ index: 1 });
    } else {
      await page.fill('[name="reason"]', `Acceptance partial refund (${TAG})`);
    }
    await page.fill('[name="refund_date"]', new Date().toISOString().slice(0, 10))
      .catch(() => {});
    await page.locator('select[name="refund_method"]').selectOption({ index: 1 }).catch(() => {});

    // "Select an account flagged as bank" — so /bank|cash/ is wrong: it matched
    // "Cash in Hand" first and the form rejected it.
    const paidFrom = page.locator('select[name="paid_from"] option');
    const pf = await paidFrom.count();
    let chosen = '';
    for (let i = 1; i < pf; i++) {
      const text = (await paidFrom.nth(i).textContent()) || '';
      if (/bank/i.test(text)) {
        chosen = text.trim();
        await page.selectOption('select[name="paid_from"]',
          (await paidFrom.nth(i).getAttribute('value')) || '');
        break;
      }
    }
    note(`11-workflows: refund paid_from = ${chosen || '(none matched)'}`);
    await shot(page, '11-workflows-04-refund-form');
    await page.click('button[type="submit"], input[type="submit"]');
    await page.waitForLoadState('domcontentloaded');

    if (page.url().includes('/create')) {
      const errs = await page.locator('.alert-error, .form-error').allTextContents();
      note(`11-workflows: refund rejected: ${errs.join(' | ').slice(0, 250)}`);
      await shot(page, '11-workflows-ERROR-refund');
      expect(page.url(), `refund rejected: ${errs.join(' | ')}`).not.toContain('/create');
    }
    await assertNoServerError(page, 'refunds list');
    await shot(page, '11-workflows-05-refund-created');
    note('11-workflows: refund created');

    // approve → process, each its own POST form.
    for (const [action, label] of [['approve', '06-refund-approved'],
                                   ['process', '07-refund-processed']] as const) {
      await page.goto('/refunds/');
      const form = page.locator(`form[action*="/${action}/"]`).first();
      if (!(await form.count())) {
        note(`11-workflows: no ${action} control on the refunds list`);
        continue;
      }
      page.once('dialog', (d) => d.accept());
      await form.locator('button[type="submit"]').first().click();
      await page.waitForLoadState('domcontentloaded');
      await assertNoServerError(page, `refund ${action}`);
      await shot(page, `11-workflows-${label}`);
      note(`11-workflows: refund ${action}d`);
    }

    await page.goto('/refunds/');
    const text = await page.locator('body').innerText();
    note(`11-workflows: refunds list mentions processed: ${/processed/i.test(text)}`);
    await shot(page, '11-workflows-08-refunds-list');
  });

  test('ledger still balances after bounce and refund', async ({ page }) => {
    await loginAsAdmin(page);
    await page.goto('/finance/trial-balance/');
    await assertNoServerError(page, 'trial balance after workflows');
    const text = await page.locator('body').innerText();
    const outOfBalance = /out of balance/i.test(text);
    note(`11-workflows: trial balance out of balance after workflows: ${outOfBalance}`);
    await shot(page, '11-workflows-09-trial-balance-after');
    expect(outOfBalance,
      'bouncing and refunding must leave the ledger balanced').toBe(false);
  });
});
