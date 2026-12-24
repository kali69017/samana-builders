import { test, expect } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import {
  loginAsAdmin, shot, note, assertNoServerError, savePdfFromUrl, ARTIFACTS, TAG,
} from '../helpers';

test.describe.configure({ mode: 'serial' });

const STATE = path.join(ARTIFACTS, 'state-hr.json');
const UPLOADS = path.join(ARTIFACTS, 'uploads');
fs.mkdirSync(UPLOADS, { recursive: true });

const EMPLOYEES = [
  { first: 'Asif',   last: 'Mehmood' },
  { first: 'Rabia',  last: 'Khan' },
  { first: 'Danish', last: 'Iqbal' },
];

/** A tiny but genuine PDF, so the upload exercises the real content type. */
function makeDocument(file: string, title: string): void {
  const body = `%PDF-1.4
1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj
2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj
3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 120]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>endobj
4 0 obj<</Length 70>>stream
BT /F1 12 Tf 20 60 Td (${title}) Tj ET
endstream endobj
5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj
trailer<</Root 1 0 R>>`;
  fs.writeFileSync(file, body, 'latin1');
}

test.describe('06 HR', () => {
  test('create employees', async ({ page }) => {
    test.setTimeout(600_000);
    await loginAsAdmin(page);
    const made: Array<{ name: string; url: string }> = [];

    for (const [i, e] of EMPLOYEES.entries()) {
      await page.goto('/hr/employees/create/');
      await assertNoServerError(page, 'employee form');

      await page.fill('[name="first_name"]', e.first);
      await page.fill('[name="last_name"]', `${e.last} ${TAG}`);
      await page.fill('[name="email"]', `${e.first.toLowerCase()}.${TAG}@example.com`);
      await page.fill('[name="phone"]', `+92-301-200000${i + 1}`);
      // Same 13-digit, dash-free rule as the customer CNIC.
      await page.fill('[name="cnic"]', `3521${String(200000000 + i).slice(0, 9)}`);
      await page.fill('[name="address"]', `${i + 1} Staff Colony, Lahore`).catch(() => {});
      await page.fill('[name="joining_date"]', '2026-01-15').catch(() => {});
      for (const sel of ['department', 'designation']) {
        await page.locator(`select[name="${sel}"]`).selectOption({ index: 1 }).catch(() => {});
      }
      await page.locator('select[name="status"]').selectOption('active').catch(() => {});

      if (i === 0) await shot(page, '06-hr-01-employee-form');
      await page.click('button[type="submit"], input[type="submit"]');
      await page.waitForLoadState('domcontentloaded');

      if (page.url().includes('/create')) {
        const errs = await page.locator('.alert-error, .form-error').allTextContents();
        await shot(page, `06-hr-ERROR-employee-${e.first}`);
        note(`06-hr: FAILED employee ${e.first}: ${errs.join(' | ').slice(0, 300)}`);
        expect(page.url(), `employee ${e.first} rejected: ${errs.join(' | ')}`)
          .not.toContain('/create');
      }
      made.push({ name: `${e.first} ${e.last} ${TAG}`, url: page.url() });
      note(`06-hr: created employee ${e.first} ${e.last} ${TAG} -> ${page.url()}`);
    }

    fs.writeFileSync(STATE, JSON.stringify(made, null, 2), 'utf8');
    await page.goto('/hr/employees/');
    await assertNoServerError(page, 'employee list');
    await shot(page, '06-hr-02-employee-list');
  });

  test('upload an employee document and download it back', async ({ page }) => {
    await loginAsAdmin(page);
    const made = JSON.parse(fs.readFileSync(STATE, 'utf8'));
    const doc = path.join(UPLOADS, `employee-doc-${TAG}.pdf`);
    makeDocument(doc, `Employment contract ${TAG}`);

    await page.goto(made[0].url);
    await assertNoServerError(page, 'employee detail');

    const fileInput = page.locator('input[type="file"]').first();
    expect(await fileInput.count(), 'employee detail should offer a document upload').toBeGreaterThan(0);
    await fileInput.setInputFiles(doc);
    await page.fill('[name="title"]', `Contract ${TAG}`).catch(() => {});
    await page.locator('form').filter({ has: page.locator('input[type="file"]') })
      .locator('button[type="submit"]').first().click();
    await page.waitForLoadState('domcontentloaded');
    await assertNoServerError(page, 'after document upload');
    await shot(page, '06-hr-03-employee-document-uploaded');

    // The file must be reachable only through the gated download view — it is
    // stored outside MEDIA_ROOT precisely so Caddy cannot serve it directly.
    const link = page.locator('a[href*="/documents/"], a[href*="document"]').first();
    if (await link.count()) {
      const href = await link.getAttribute('href');
      note(`06-hr: document link is ${href}`);
      expect(href, 'documents must not be served from /media/').not.toContain('/media/');
      const res = await page.request.get(href!);
      note(`06-hr: gated document download returned HTTP ${res.status()}`);
      expect(res.status()).toBe(200);
    } else {
      note('06-hr: no document link rendered after upload');
    }
  });

  test('record attendance manually', async ({ page }) => {
    await loginAsAdmin(page);
    await page.goto('/hr/attendance/create/');
    await assertNoServerError(page, 'attendance form');
    await shot(page, '06-hr-04-attendance-form');

    await page.locator('select[name="employee"]').selectOption({ index: 1 }).catch(() => {});
    await page.fill('[name="date"]', '2026-12-01').catch(() => {});
    await page.locator('select[name="status"]').selectOption('present').catch(() => {});
    await page.fill('[name="notes"]', `Manual attendance (${TAG})`).catch(() => {});
    await page.click('button[type="submit"], input[type="submit"]');
    await page.waitForLoadState('domcontentloaded');
    await assertNoServerError(page, 'after attendance create');
    await shot(page, '06-hr-05-attendance-recorded');
    note(`06-hr: manual attendance submitted, landed on ${page.url()}`);
  });

  test('import attendance from Excel', async ({ page }) => {
    test.setTimeout(300_000);
    await loginAsAdmin(page);

    // Employee ids are the only human-readable key the importer accepts.
    await page.goto('/hr/employees/');
    const ids = await page.locator('body').innerText();
    const empIds = [...new Set(ids.match(/EMP-\d{5}/g) || [])].slice(0, 3);
    note(`06-hr: importing attendance for ${empIds.join(', ')}`);
    expect(empIds.length, 'need at least one EMP id to import attendance').toBeGreaterThan(0);

    const rows = [['employee_id', 'date', 'status', 'notes']];
    const dates = ['2026-12-02', '2026-12-03', '2026-12-04'];
    for (const id of empIds) {
      for (const d of dates) {
        rows.push([id, d, 'present', `Imported ${TAG}`]);
      }
    }
    const csv = path.join(UPLOADS, `attendance-${TAG}.csv`);
    const xlsx = path.join(UPLOADS, `attendance-${TAG}.xlsx`);
    fs.writeFileSync(csv, rows.map((r) => r.join(',')).join('\n') + '\n', 'utf8');

    const { execFileSync } = require('child_process');
    execFileSync('D:\\samana\\.venv312\\Scripts\\python.exe', ['-c', [
      'import csv, sys, openpyxl',
      'rows = list(csv.reader(open(sys.argv[1], newline="", encoding="utf-8")))',
      'wb = openpyxl.Workbook(); ws = wb.active',
      '[ws.append(r) for r in rows]',
      'wb.save(sys.argv[2])',
    ].join('\n'), csv, xlsx], { stdio: 'pipe' });

    await page.goto('/hr/attendance/import/');
    await assertNoServerError(page, 'attendance import upload');
    await shot(page, '06-hr-06-attendance-import-upload');
    await page.setInputFiles('input[type="file"]', xlsx);
    await page.click('button[type="submit"], input[type="submit"]');
    await page.waitForLoadState('domcontentloaded');
    await assertNoServerError(page, 'attendance import preview');
    await shot(page, '06-hr-07-attendance-import-preview');

    const confirm = page.locator('form[action*="confirm"] button[type="submit"]').first();
    if (!(await confirm.count())) {
      const errs = await page.locator('td li, .row-errors li, .alert-error').allTextContents();
      note(`06-hr: attendance import had no valid rows: ${[...new Set(errs)].join(' | ')}`);
      expect(await confirm.count(),
        `attendance import rejected every row: ${[...new Set(errs)].join(' | ')}`).toBeGreaterThan(0);
    }
    page.once('dialog', (d) => d.accept());
    await confirm.click();
    await page.waitForLoadState('domcontentloaded');
    await assertNoServerError(page, 'attendance import confirm');
    await shot(page, '06-hr-08-attendance-imported');
    note('06-hr: attendance xlsx import confirmed');
  });

  test('leave balance is visible to HR', async ({ page }) => {
    await loginAsAdmin(page);
    await page.goto('/hr/leaves/');
    await assertNoServerError(page, 'leaves list');
    await shot(page, '06-hr-09-leaves-list');
    const text = await page.locator('body').innerText();
    // The client asked for the annual entitlement (18) to be visible to HR.
    note(`06-hr: leaves page mentions a balance: ${/\bof\s+18\b|18\s*(days|left)/i.test(text)}`);

    const made = JSON.parse(fs.readFileSync(STATE, 'utf8'));
    await page.goto(made[0].url);
    await shot(page, '06-hr-10-employee-detail-leave-balance');
    const detail = await page.locator('body').innerText();
    note(`06-hr: employee detail mentions leave balance: ${/leave/i.test(detail)}`);
  });

  test('payroll run and payslip PDF', async ({ page }) => {
    test.setTimeout(600_000);
    await loginAsAdmin(page);
    await page.goto('/hr/payroll-runs/');
    await assertNoServerError(page, 'payroll runs');
    await shot(page, '06-hr-11-payroll-runs');

    // Save whichever salary slips exist as PDFs — the owner wants to judge the
    // payslip layout, and the HR-side route renders the same template as the
    // employee self-service one.
    let saved = 0;
    for (let pk = 1; pk <= 20 && saved < 3; pk++) {
      const file = await savePdfFromUrl(page, `/hr/slips/${pk}/pdf/`, `payslip-${pk}.pdf`);
      if (file && fs.readFileSync(file).subarray(0, 5).toString('latin1').startsWith('%PDF')) {
        saved++;
      } else if (file) {
        fs.unlinkSync(file);
      }
    }
    note(`06-hr: saved ${saved} payslip PDFs`);
  });
});
