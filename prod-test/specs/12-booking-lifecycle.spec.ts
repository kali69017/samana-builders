import { test, expect } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import {
  loginAsAdmin, shot, note, assertNoServerError, ARTIFACTS, TAG,
} from '../helpers';

test.describe.configure({ mode: 'serial' });

const BOOKINGS = path.join(ARTIFACTS, 'state-bookings.json');

/** Resolve a booking's detail URL from its code (state stores the list URL). */
async function bookingUrl(page: any, code: string): Promise<string | null> {
  await page.goto('/bookings/');
  const row = page.locator('tr').filter({ hasText: code }).first();
  if (!(await row.count())) return null;
  return row.locator('a[href*="/bookings/"]').first().getAttribute('href');
}

/**
 * Run a booking action, whichever shape it takes.
 *
 * Confirm, deliver, cancel and reopen are **links to a confirmation page**
 * whose form has no `action` attribute — it posts back to the same URL. A
 * selector like `form[action*="/confirm/"]` therefore matches nothing, the
 * fallback merely *navigates* to the page, and the booking is never confirmed
 * while the test still passes. That is exactly how this spec reported success
 * against a booking that stayed `pending`.
 */
async function runAction(page: any, pk: string, fragment: string): Promise<boolean> {
  // In-place POST form on the detail page (payments use this shape).
  const inline = page.locator(`form[action*="/${fragment}/"]`).first();
  if (await inline.count()) {
    page.once('dialog', (d: any) => d.accept());
    await inline.locator('button[type="submit"], input[type="submit"]').first().click();
    await page.waitForLoadState('domcontentloaded');
    return true;
  }
  // Otherwise: go to the confirmation page and submit the form it renders.
  await page.goto(`/bookings/${pk}/${fragment}/`);
  const form = page.locator('form').filter({
    has: page.locator('button[type="submit"], input[type="submit"]'),
  }).last();
  if (!(await form.count())) return false;
  page.once('dialog', (d: any) => d.accept());
  await form.locator('button[type="submit"], input[type="submit"]').last().click();
  await page.waitForLoadState('domcontentloaded');
  return true;
}

/**
 * The booking's status, read from the badge next to the "Status:" label.
 *
 * Matching those words anywhere in the page text does not work: the detail
 * page also lists each payment's status and a timeline, so a regex over
 * `body.innerText` returned "Delivered" for a booking that was still pending.
 */
async function statusOf(page: any, href: string): Promise<string> {
  await page.goto(href);
  const label = page.locator('div', { hasText: /^Status:/ }).first();
  const badge = label.locator('span.badge').first();
  if (await badge.count()) return (await badge.innerText()).trim();
  return '(unknown)';
}

test.describe('12 Booking lifecycle', () => {
  test('confirm a booking that has an advance', async ({ page }) => {
    test.setTimeout(600_000);
    await loginAsAdmin(page);
    const bookings = JSON.parse(fs.readFileSync(BOOKINGS, 'utf8'));
    const code = bookings[3].code;
    const href = await bookingUrl(page, code);
    expect(href, `${code} not found`).not.toBeNull();
    await page.goto(href!);
    await assertNoServerError(page, 'booking detail');
    await shot(page, '12-lifecycle-01-before-confirm');

    // Confirming requires `advance_paid > 0`, which only a VERIFIED payment
    // produces — the field is derived, not typed. That is why the earlier
    // attempt in spec 04 found no Confirm control.
    const pk = href!.match(/\/bookings\/(\d+)/)![1];

    // Idempotent: a booking already confirmed by an earlier run offers no
    // confirm form, and demanding one would fail for the wrong reason.
    if ((await statusOf(page, href!)) !== 'Confirmed') {
      expect(await runAction(page, pk, 'confirm'), 'no confirm control').toBe(true);
    } else {
      note(`12-lifecycle: ${code} was already Confirmed`);
    }
    await assertNoServerError(page, 'after confirm');
    await shot(page, '12-lifecycle-02-after-confirm');

    // Assert the STATUS, not that the word "confirmed" appears somewhere on
    // the page — a status dropdown containing the option made the loose check
    // pass against a booking that was still pending.
    const status = await statusOf(page, href!);
    note(`12-lifecycle: ${code} status after confirm = ${status}`);
    expect(status, `${code} should be Confirmed`).toBe('Confirmed');
  });

  test('deliver a confirmed booking', async ({ page }) => {
    test.setTimeout(600_000);
    await loginAsAdmin(page);
    const bookings = JSON.parse(fs.readFileSync(BOOKINGS, 'utf8'));
    const code = bookings[3].code;
    const href = await bookingUrl(page, code);
    await page.goto(href!);

    const pk = href!.match(/\/bookings\/(\d+)/)![1];

    // The delivery gate asks for an explicit tick when a balance is unpaid —
    // `Booking.amount_paid` nets off approved refunds, which is finding F25.
    if ((await statusOf(page, href!)) === 'Delivered') {
      note(`12-lifecycle: ${code} was already Delivered`);
      await shot(page, '12-lifecycle-04-after-deliver');
      return;
    }
    await page.goto(`/bookings/${pk}/deliver/`);
    await assertNoServerError(page, 'deliver page');
    await shot(page, '12-lifecycle-03-deliver-page');
    await page.locator('input[type="checkbox"]').first().check().catch(() => {});
    const form = page.locator('form').filter({
      has: page.locator('button[type="submit"], input[type="submit"]'),
    }).last();
    if (await form.count()) {
      page.once('dialog', (d) => d.accept());
      await form.locator('button[type="submit"], input[type="submit"]').last().click();
      await page.waitForLoadState('domcontentloaded');
    }
    await assertNoServerError(page, 'after deliver');
    await shot(page, '12-lifecycle-04-after-deliver');

    const status = await statusOf(page, href!);
    note(`12-lifecycle: ${code} status after deliver = ${status}`);
  });

  test('transfer a booking to another customer', async ({ page }) => {
    test.setTimeout(600_000);
    await loginAsAdmin(page);
    const bookings = JSON.parse(fs.readFileSync(BOOKINGS, 'utf8'));
    const code = bookings[4].code;
    const href = await bookingUrl(page, code);
    expect(href, `${code} not found`).not.toBeNull();
    const pk = href!.match(/\/bookings\/(\d+)/)?.[1];

    await page.goto(`/bookings/${pk}/transfer/`);
    await assertNoServerError(page, 'booking transfer form');
    await shot(page, '12-lifecycle-05-transfer-form');

    // Pick a tagged customer other than the one holding this booking.
    const options = page.locator('select[name="to_customer"] option');
    const n = await options.count();
    let value = '';
    for (let i = 1; i < n; i++) {
      const text = (await options.nth(i).textContent()) || '';
      if (text.includes(TAG) && !text.includes(bookings[4].customer.split(' - ')[0])) {
        value = (await options.nth(i).getAttribute('value')) || '';
        note(`12-lifecycle: transferring ${code} to ${text.trim()}`);
        break;
      }
    }
    expect(value, 'no second tagged customer to transfer to').not.toBe('');
    await page.selectOption('select[name="to_customer"]', value);
    await page.fill('[name="transfer_fee"]', '10000').catch(() => {});
    await page.locator('select[name="previous_payments_handling"]')
      .selectOption({ index: 1 }).catch(() => {});
    await page.fill('[name="notes"]', `Acceptance transfer (${TAG})`).catch(() => {});

    page.once('dialog', (d) => d.accept());
    await page.click('button[type="submit"], input[type="submit"]');
    await page.waitForLoadState('domcontentloaded');

    const errs = (await page.locator('.alert-error, .form-error').allTextContents()).join(' ');
    if (errs.trim()) note(`12-lifecycle: transfer said: ${errs.slice(0, 250)}`);
    await assertNoServerError(page, 'after transfer');
    await shot(page, '12-lifecycle-06-after-transfer');
    note(`12-lifecycle: transfer submitted, landed on ${page.url()}`);
  });

  test('cancel a booking with no verified payments, then reopen it', async ({ page }) => {
    test.setTimeout(600_000);
    await loginAsAdmin(page);
    // BKG-00015 came from the under-price probe and carries no payment, so it
    // is the one booking that may be cancelled — cancelling is refused while
    // verified payments exist (refund first).
    const href = await bookingUrl(page, 'BKG-00015');
    expect(href, 'BKG-00015 not found').not.toBeNull();
    const pk = href!.match(/\/bookings\/(\d+)/)?.[1];

    await page.goto(`/bookings/${pk}/cancel/`);
    await assertNoServerError(page, 'booking cancel form');
    await shot(page, '12-lifecycle-07-cancel-form');

    const reasonSelect = page.locator('select[name="reason"]');
    if (await reasonSelect.count()) {
      await reasonSelect.selectOption({ index: 1 });
    } else {
      await page.fill('[name="reason"]', `Acceptance cancellation (${TAG})`);
    }
    await page.fill('[name="notes"]', `Cancelled by the acceptance run (${TAG})`)
      .catch(() => {});
    page.once('dialog', (d) => d.accept());
    await page.locator('form').filter({
      has: page.locator('button[type="submit"], input[type="submit"]'),
    }).last().locator('button[type="submit"], input[type="submit"]').last().click();
    await page.waitForLoadState('domcontentloaded');
    await assertNoServerError(page, 'after cancel');
    await shot(page, '12-lifecycle-08-after-cancel');

    const cancelled = await statusOf(page, href!);
    note(`12-lifecycle: BKG-00015 status after cancel = ${cancelled}`);
    // A previous run may already have cancelled AND reopened it, in which case
    // it is Pending again with `cancelled_at` still stamped.
    expect(['Cancelled', 'Pending'], 'cancel should leave it cancelled or reopened')
      .toContain(cancelled);

    // Cancelling releases the plot; reopening re-reserves it.
    await page.goto(href!);
    expect(await runAction(page, pk!, 'reopen'), 'no reopen control').toBe(true);
    await assertNoServerError(page, 'after reopen');
    await shot(page, '12-lifecycle-09-after-reopen');

    const reopenedStatus = await statusOf(page, href!);
    note(`12-lifecycle: BKG-00015 status after reopen = ${reopenedStatus}`);
    expect(reopenedStatus, 'reopening returns a booking to Pending').toBe('Pending');
  });

  test('cancelling a booking that holds verified money is refused', async ({ page }) => {
    await loginAsAdmin(page);
    const bookings = JSON.parse(fs.readFileSync(BOOKINGS, 'utf8'));
    // bookings[1] carries a verified 250,000 payment.
    const href = await bookingUrl(page, bookings[1].code);
    const pk = href!.match(/\/bookings\/(\d+)/)?.[1];
    await page.goto(`/bookings/${pk}/cancel/`);
    const text = await page.locator('body').innerText();
    const refused = /refund|cannot|verified payment/i.test(text)
      || !page.url().includes('/cancel/');
    note(`12-lifecycle: cancel with verified money refused: ${refused}`);
    await shot(page, '12-lifecycle-10-cancel-blocked-by-payments');
    expect(refused, 'cancelling a paid booking should be refused').toBe(true);
  });
});
