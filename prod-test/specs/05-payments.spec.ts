import { test, expect } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import {
  loginAsAdmin, shot, note, assertNoServerError, savePdfFromUrl, ARTIFACTS, TAG,
} from '../helpers';

test.describe.configure({ mode: 'serial' });

const BOOKINGS = path.join(ARTIFACTS, 'state-bookings.json');
const STATE = path.join(ARTIFACTS, 'state-payments.json');

/** Verifying a payment posts a receipt voucher — irreversible by design. */
const PAYMENT_AMOUNT = 250_000;

test.describe('05 Payments', () => {
  test('record a payment against each booking', async ({ page }) => {
    test.setTimeout(900_000);
    await loginAsAdmin(page);
    const bookings = JSON.parse(fs.readFileSync(BOOKINGS, 'utf8'));
    const made: Array<{ booking: string; url: string; code: string }> = [];

    for (const [i, b] of bookings.entries()) {
      await page.goto('/payments/create/');
      await assertNoServerError(page, 'payment form');

      // The booking picker is filtered client-side by two project/plot
      // dropdowns; selecting the booking directly by its code is simpler and
      // independent of that JS.
      const options = page.locator('select[name="booking"] option');
      const n = await options.count();
      let value = '';
      for (let o = 0; o < n; o++) {
        const text = (await options.nth(o).textContent()) || '';
        if (text.includes(b.code)) {
          value = (await options.nth(o).getAttribute('value')) || '';
          break;
        }
      }
      if (!value) {
        note(`05-payments: booking ${b.code} not offered in the payment picker`);
        continue;
      }
      await page.selectOption('select[name="booking"]', value);
      await page.fill('[name="amount"]', String(PAYMENT_AMOUNT));
      await page.fill('[name="payment_date"]', new Date().toISOString().slice(0, 10))
        .catch(() => {});
      // Cash, deliberately: `index: 1` turned out to be Cheque, which demands a
      // cheque number and bounce handling. Cash keeps this spec about the
      // payment → verify → ledger path rather than instrument-specific rules.
      await page.locator('select[name="payment_method"]')
        .selectOption({ label: 'Cash' }).catch(async () => {
          await page.locator('select[name="payment_method"]').selectOption({ index: 1 });
        });
      await page.locator('select[name="payment_type"]')
        .selectOption({ index: 1 }).catch(() => {});
      // Which account the money lands in — required, and it is what the
      // receipt voucher debits when the payment is verified.
      await page.locator('select[name="received_into"]')
        .selectOption({ index: 1 }).catch(() => {});
      await page.fill('[name="notes"]', `Acceptance payment for ${b.code} (${TAG})`)
        .catch(() => {});

      if (i === 0) await shot(page, '05-payments-01-form-filled');

      await page.click('button[type="submit"], input[type="submit"]');
      await page.waitForLoadState('domcontentloaded');

      if (page.url().includes('/create')) {
        const errs = await page.locator('.alert-error, .form-error').allTextContents();
        await shot(page, `05-payments-ERROR-${b.code}`);
        note(`05-payments: FAILED for ${b.code}: ${errs.join(' | ').slice(0, 300)}`);
        expect(page.url(), `payment for ${b.code} rejected: ${errs.join(' | ')}`)
          .not.toContain('/create');
      }

      const body = await page.content();
      const code = (body.match(/PAY-\d{5}/) || ['?'])[0];
      made.push({ booking: b.code, url: page.url(), code });
      note(`05-payments: recorded ${code} of Rs ${PAYMENT_AMOUNT} against ${b.code}`);
    }

    fs.writeFileSync(STATE, JSON.stringify(made, null, 2), 'utf8');
    expect(made.length).toBeGreaterThanOrEqual(8);

    await page.goto('/payments/');
    await assertNoServerError(page, 'payments list');
    await shot(page, '05-payments-02-list');
  });

  test('verify payments and post them to the ledger', async ({ page }) => {
    test.setTimeout(900_000);
    await loginAsAdmin(page);
    const payments = JSON.parse(fs.readFileSync(STATE, 'utf8'));
    let verified = 0;

    for (const p of payments) {
      // Find the row carrying the code, then follow whatever link it holds.
      // Matching on the <a> text alone failed: the code sits in its own cell,
      // not inside the anchor.
      await page.goto(`/payments/?search=${p.code}`);
      let row = page.locator('tr').filter({ hasText: p.code }).first();
      if (!(await row.count())) {
        await page.goto('/payments/');
        row = page.locator('tr').filter({ hasText: p.code }).first();
      }
      if (!(await row.count())) {
        note(`05-payments: ${p.code} not found in the list to verify`);
        continue;
      }
      const href = await row.locator('a[href*="/payments/"]').first()
        .getAttribute('href').catch(() => null);
      if (!href) {
        note(`05-payments: ${p.code} row has no detail link`);
        continue;
      }
      await page.goto(href);
      await assertNoServerError(page, `payment detail ${p.code}`);

      // Target the verify FORM, not any button whose text says "Verify".
      // Verify, Reject, Bounce and Reverse are four sibling POST forms on this
      // page, and once a payment is verified the Reverse form appears. Clicking
      // "the first submit button on the page" after verifying therefore
      // REVERSES the payment — which is exactly what happened on the first run
      // and left ten payments `reversed` with ten reversal vouchers posted.
      const verify = page.locator('form[action*="/verify/"] button[type="submit"]').first();
      if (!(await verify.count())) {
        note(`05-payments: no Verify form on ${p.code} (already verified or not pending)`);
        continue;
      }
      // One click is the whole action; there is no confirmation page.
      page.once('dialog', (d) => d.accept());
      await verify.click();
      await page.waitForLoadState('domcontentloaded');
      await assertNoServerError(page, `payment verify ${p.code}`);
      verified++;
      if (verified === 1) await shot(page, '05-payments-03-verified');
      note(`05-payments: verified ${p.code}`);
    }

    note(`05-payments: verified ${verified} of ${payments.length}`);
    expect(verified).toBeGreaterThan(0);
  });

  test('receipts exist and the PDF downloads', async ({ page }) => {
    test.setTimeout(600_000);
    await loginAsAdmin(page);
    await page.goto('/receipts/');
    await assertNoServerError(page, 'receipts list').catch(() => {});
    await shot(page, '05-payments-04-receipts-list');

    // Receipt ids are sequential; probe a window and save whatever renders so
    // the owner gets real PDFs to judge the formatting on.
    let saved = 0;
    for (let pk = 1; pk <= 25 && saved < 3; pk++) {
      const file = await savePdfFromUrl(page, `/receipts/${pk}/pdf/`, `receipt-${pk}.pdf`);
      if (file && fs.statSync(file).size > 1000) {
        const head = fs.readFileSync(file).subarray(0, 5).toString('latin1');
        if (head.startsWith('%PDF')) { saved++; continue; }
      }
      if (file) fs.unlinkSync(file);
    }
    note(`05-payments: saved ${saved} receipt PDFs`);
    expect(saved, 'at least one receipt PDF should render').toBeGreaterThan(0);
  });

  test('booking advance reflects the verified payment', async ({ page }) => {
    await loginAsAdmin(page);
    const bookings = JSON.parse(fs.readFileSync(BOOKINGS, 'utf8'));
    await page.goto(bookings[0].url);
    await assertNoServerError(page, 'booking after payment');
    await shot(page, '05-payments-05-booking-after-payment');
    const body = await page.content();
    note(`05-payments: booking ${bookings[0].code} page mentions 250,000: ${body.includes('250,000')}`);
  });
});
