import { expect, Page, Download } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';

/** Everything the owner is meant to open and inspect afterwards. */
export const ARTIFACTS = path.resolve(__dirname, '..', 'prod-test-artifacts');
export const SHOTS = path.join(ARTIFACTS, 'screenshots');
export const PDFS = path.join(ARTIFACTS, 'pdfs');
export const LOGS = path.join(ARTIFACTS, 'logs');

for (const dir of [ARTIFACTS, SHOTS, PDFS, LOGS]) {
  fs.mkdirSync(dir, { recursive: true });
}

export const SUPERADMIN = { username: 'superadmin', password: 'Samana@2026' };

/** Marks every row this suite creates, so the owner can find and purge them. */
export const TAG = 'QA1225';

/**
 * Screenshot the full page into `prod-test-artifacts/screenshots`.
 *
 * Named, not numbered by the runner, because the owner reviews these by hand
 * and a filename like `04-bookings-03-booking-created.png` tells them what they
 * are looking at. Prefix with the spec so the folder sorts in run order.
 */
export async function shot(page: Page, name: string): Promise<string> {
  const safe = name.replace(/[^a-z0-9._-]+/gi, '-').toLowerCase();
  const file = path.join(SHOTS, `${safe}.png`);
  // `fullPage` so long tables and ledgers are captured in one image rather
  // than cropped at the viewport, which is the whole point for manual review.
  await page.screenshot({ path: file, fullPage: true });
  return file;
}

/** Append a line to the human-readable run log. */
export function note(line: string): void {
  const stamp = new Date().toISOString().replace('T', ' ').slice(0, 19);
  fs.appendFileSync(path.join(LOGS, 'run.log'), `${stamp}  ${line}\n`, 'utf8');
}

/**
 * Log in through the real form.
 *
 * Returns after the post-login redirect has settled. Staff land on
 * `/dashboard/`, portal customers on `/portal/`, so callers assert the
 * destination themselves rather than this helper guessing.
 */
export async function login(
  page: Page,
  username: string,
  password: string,
): Promise<void> {
  await page.goto('/login/');
  await page.fill('input[name="username"]', username);
  await page.fill('input[name="password"]', password);
  await Promise.all([
    page.waitForURL((u) => !u.pathname.startsWith('/login'), { timeout: 60_000 }),
    page.click('button[type="submit"], input[type="submit"]'),
  ]);
}

export async function loginAsAdmin(page: Page): Promise<void> {
  await login(page, SUPERADMIN.username, SUPERADMIN.password);
}

export async function logout(page: Page): Promise<void> {
  await page.goto('/logout/');
  await page.waitForLoadState('domcontentloaded');
}

/**
 * Click something that triggers a download and save it under `pdfs/`.
 *
 * The owner asked for the PDFs themselves so they can judge the formatting, so
 * the saved name is descriptive rather than the server's `download.pdf`.
 */
export async function savePdfFromClick(
  page: Page,
  selector: string,
  saveAs: string,
): Promise<string | null> {
  const [download] = await Promise.all([
    page.waitForEvent('download', { timeout: 60_000 }).catch(() => null),
    page.click(selector),
  ]);
  return finishDownload(download, saveAs);
}

/** Navigate straight to a PDF URL and save the response body. */
export async function savePdfFromUrl(
  page: Page,
  url: string,
  saveAs: string,
): Promise<string | null> {
  // A PDF URL may either stream inline or trigger a download, depending on the
  // Content-Disposition the view sets. Fetching through the authenticated page
  // context sidesteps that difference entirely.
  const response = await page.request.get(url);
  if (!response.ok()) {
    note(`PDF FAILED ${saveAs}: HTTP ${response.status()} ${url}`);
    return null;
  }
  const body = await response.body();
  const header = body.subarray(0, 5).toString('latin1');
  // Keep whatever extension the caller asked for — appending `.pdf` to an
  // Excel export produced `ledger.xlsx.pdf`, which then failed the "is it
  // really a PDF" check for an entirely cosmetic reason.
  const file = path.join(PDFS, /\.[a-z0-9]{2,5}$/i.test(saveAs) ? saveAs : `${saveAs}.pdf`);
  fs.writeFileSync(file, body);
  // A view that errors can still return 200 with an HTML error page. Recording
  // the magic bytes means a 2 KB "PDF" that is really a traceback is obvious in
  // the log instead of being discovered when the owner opens it.
  const wantPdf = file.toLowerCase().endsWith('.pdf');
  const looksRight = !wantPdf || header.startsWith('%PDF');
  note(
    `PDF saved ${path.basename(file)} (${body.length} bytes)` +
      (looksRight ? '' : `  WARNING: not a PDF — starts ${JSON.stringify(header)}`),
  );
  return file;
}

async function finishDownload(
  download: Download | null,
  saveAs: string,
): Promise<string | null> {
  if (!download) {
    note(`download never fired for ${saveAs}`);
    return null;
  }
  const file = path.join(PDFS, /\.[a-z0-9]{2,5}$/i.test(saveAs) ? saveAs : `${saveAs}.pdf`);
  await download.saveAs(file);
  note(`PDF saved ${path.basename(file)}`);
  return file;
}

/** True when the page is a Django error, not a rendered ERP page. */
export async function assertNoServerError(page: Page, where: string): Promise<void> {
  const body = await page.content();
  expect(body, `${where}: server error page`).not.toContain('Server Error (500)');
  // 404 too, not just 500. Checking only for 500 let a mistyped URL sail
  // through: `/financial-reports/` 404s (the real path is `/reports/financial/`)
  // and the assets assertion then "passed" against Django's Not Found page.
  expect(body, `${where}: page not found (check the URL)`).not.toContain('<title>Not Found');
  // The multi-line `{# #}` bug rendered comment markup into the page. Cheap to
  // assert everywhere now that a whole release shipped with it visible.
  expect(body, `${where}: template comment leaked into the page`).not.toContain('{#');
  expect(body, `${where}: unrendered comment tag`).not.toContain('{% comment %}');
}

/** Fill a Django form field by its `name`, tolerating select vs input. */
export async function setField(
  page: Page,
  name: string,
  value: string,
): Promise<void> {
  const select = page.locator(`select[name="${name}"]`);
  if (await select.count()) {
    await select.selectOption({ label: value }).catch(async () => {
      await select.selectOption(value);
    });
    return;
  }
  await page.fill(`[name="${name}"]`, value);
}
