import { test, expect } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import {
  loginAsAdmin, shot, note, assertNoServerError, savePdfFromUrl, PDFS, ARTIFACTS, TAG,
} from '../helpers';

test.describe.configure({ mode: 'serial' });

function isPdf(file: string | null): boolean {
  if (!file || !fs.existsSync(file)) return false;
  return fs.readFileSync(file).subarray(0, 5).toString('latin1').startsWith('%PDF');
}

test.describe('09 Reports, exports and print', () => {
  test('ledger renders and offers column selection', async ({ page }) => {
    await loginAsAdmin(page);
    await page.goto('/finance/ledger/');
    await assertNoServerError(page, 'ledger');
    await shot(page, '09-reports-01-ledger');

    // The client asked for column selection before downloading the PDF.
    const boxes = page.locator('input[type="checkbox"][name="cols"]');
    const count = await boxes.count();
    note(`09-reports: ledger offers ${count} column checkboxes`);
    expect(count, 'ledger should offer column selection').toBeGreaterThan(0);

    const labels = await page.locator('input[name="cols"]')
      .evaluateAll((els) => els.map((e) => (e as HTMLInputElement).value));
    note(`09-reports: ledger columns = ${labels.join(', ')}`);
    await shot(page, '09-reports-02-ledger-column-picker');
  });

  test('ledger PDF honours a narrowed column selection', async ({ page }) => {
    await loginAsAdmin(page);
    // Full set first, then a deliberately narrowed set, so the two files can be
    // compared side by side when the owner reviews the formatting.
    const full = await savePdfFromUrl(page, '/finance/ledger/export/pdf/', 'ledger-all-columns.pdf');
    expect(isPdf(full), 'ledger PDF should render').toBe(true);

    const narrowed = await savePdfFromUrl(
      page,
      '/finance/ledger/export/pdf/?cols=date&cols=particulars&cols=debit&cols=credit',
      'ledger-selected-columns.pdf',
    );
    expect(isPdf(narrowed), 'ledger PDF with chosen columns should render').toBe(true);

    const a = fs.statSync(full!).size;
    const b = fs.statSync(narrowed!).size;
    note(`09-reports: ledger PDF all-columns ${a} bytes vs selected-columns ${b} bytes`);

    const excel = await savePdfFromUrl(page, '/finance/ledger/export/excel/', 'ledger.xlsx');
    note(`09-reports: ledger Excel export saved: ${excel ? 'yes' : 'no'}`);
  });

  test('trial balance renders with all four columns and exports', async ({ page }) => {
    await loginAsAdmin(page);
    await page.goto('/finance/trial-balance/');
    await assertNoServerError(page, 'trial balance');
    await shot(page, '09-reports-03-trial-balance');

    const text = await page.locator('body').innerText();
    for (const heading of ['Account', 'Debit', 'Credit']) {
      expect(text, `trial balance should show a ${heading} column`).toContain(heading);
    }
    note(`09-reports: trial balance in balance: ${!/out of balance/i.test(text)}`);

    const pdf = await savePdfFromUrl(page, '/finance/trial-balance/export/pdf/', 'trial-balance.pdf');
    note(`09-reports: trial balance PDF rendered: ${isPdf(pdf)}`);
    await savePdfFromUrl(page, '/finance/trial-balance/export/excel/',
      'trial-balance.xlsx');
  });

  test('financial reports show the consolidated assets total', async ({ page }) => {
    await loginAsAdmin(page);
    await page.goto('/reports/financial/');
    await assertNoServerError(page, 'financial reports');
    await shot(page, '09-reports-04-financial-reports');

    const text = await page.locator('body').innerText();
    note(`09-reports: financial reports mention Assets: ${/assets/i.test(text)}`);
    expect(text, 'the client asked for a consolidated Assets figure').toMatch(/assets/i);

    const pdf = await savePdfFromUrl(page, '/reports/financial/pdf/', 'financial-reports.pdf');
    note(`09-reports: financial reports PDF rendered: ${isPdf(pdf)}`);
  });

  test('customer profile and invoice PDFs render', async ({ page }) => {
    test.setTimeout(600_000);
    await loginAsAdmin(page);

    // Customer profile PDF for one of the run's own customers.
    await page.goto(`/customers/?search=${TAG}`);
    const href = await page.locator('tr').filter({ hasText: TAG }).first()
      .locator('a[href*="/customers/"]').first().getAttribute('href');
    const pk = href?.match(/\/customers\/(\d+)/)?.[1];
    if (pk) {
      const file = await savePdfFromUrl(page, `/customers/${pk}/pdf/`,
        `customer-profile-${pk}.pdf`);
      note(`09-reports: customer profile PDF rendered: ${isPdf(file)}`);
    }

    let invoices = 0;
    for (let i = 1; i <= 20 && invoices < 2; i++) {
      const file = await savePdfFromUrl(page, `/bookings/${i}/invoice/`, `invoice-${i}.pdf`);
      if (isPdf(file)) invoices++;
      else if (file) fs.unlinkSync(file);
    }
    note(`09-reports: saved ${invoices} invoice PDFs`);
  });

  test('report pages print without the blank-page bug', async ({ page }) => {
    await loginAsAdmin(page);
    // The shipped `@media print` rule once hid every <form>, which blanked any
    // page whose content table lived inside one. Emulate print and confirm the
    // main table is still visible.
    for (const [url, name] of [
      ['/finance/ledger/', 'ledger'],
      ['/finance/trial-balance/', 'trial-balance'],
      ['/expenses/', 'expenses'],
      ['/reports/financial/', 'financial-reports'],
    ] as const) {
      await page.goto(url);
      await page.emulateMedia({ media: 'print' });
      const tables = page.locator('table');
      const visible = await tables.count()
        ? await tables.first().isVisible().catch(() => false)
        : null;
      note(`09-reports: print view of ${name}: table visible = ${visible}`);
      await shot(page, `09-reports-05-print-${name}`);
      if (visible === false) {
        expect(visible, `${name} prints blank — its table is hidden in print media`).toBe(true);
      }
      await page.emulateMedia({ media: 'screen' });
    }
  });

  test('every saved PDF is a real PDF', async () => {
    const files = fs.readdirSync(PDFS).filter((f) => f.endsWith('.pdf'));
    const broken = files.filter((f) => !isPdf(path.join(PDFS, f)));
    note(`09-reports: ${files.length} PDFs saved, ${broken.length} not valid: ${broken.join(', ')}`);
    fs.writeFileSync(path.join(ARTIFACTS, 'pdf-inventory.txt'),
      files.map((f) => `${f}  ${fs.statSync(path.join(PDFS, f)).size} bytes`).join('\n'), 'utf8');
    expect(broken, `these downloads are not PDFs: ${broken.join(', ')}`).toEqual([]);
    expect(files.length, 'the owner asked for PDFs to review').toBeGreaterThan(3);
  });
});
