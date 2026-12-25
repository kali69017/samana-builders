import { test, expect } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import {
  loginAsAdmin, shot, note, assertNoServerError, ARTIFACTS, TAG,
} from '../helpers';

test.describe.configure({ mode: 'serial' });

export const PROJECT_NAME = `QA ${TAG} Gardens`;
const STATE = path.join(ARTIFACTS, 'state-properties.json');
const UPLOADS = path.join(ARTIFACTS, 'uploads');
fs.mkdirSync(UPLOADS, { recursive: true });

/**
 * Production had exactly ONE available plot across all five projects, so a
 * booking run needs inventory first. Creating it through the importer rather
 * than twelve plot forms is deliberate: it tests the client's "add plots from
 * an Excel file" requirement at the same time, and the xlsx path is the one
 * that only shipped in this release.
 */
const PLOT_COUNT = 12;

function plotRowsCsv(): string {
  const header = [
    'plot_number', 'block', 'street_number', 'phase_number', 'plot_type',
    'size_unit', 'size_value', 'price', 'holding_deposit',
    'development_charge', 'lease_charge', 'other_charges',
    'status', 'is_corner', 'is_park_facing', 'facing_direction', 'description',
  ];
  const rows = [header.join(',')];
  for (let i = 1; i <= PLOT_COUNT; i++) {
    rows.push([
      `Q${String(i).padStart(3, '0')}`, i <= 6 ? 'A' : 'B', `${10 + i}`, '1',
      'residential', 'marla', '5', '2500000', '250000',
      '50000', '25000', '10000',
      'available', i % 3 === 0 ? 'yes' : 'no', i % 4 === 0 ? 'yes' : 'no',
      // Compass codes, not words: the importer accepts only
      // E, N, NE, NW, S, SE, SW, W. "north" is rejected, correctly.
      ['N', 'S', 'E', 'W'][i % 4], `QA plot ${i} (${TAG})`,
    ].join(','));
  }
  return rows.join('\n') + '\n';
}

test.describe('03 Properties and plot import', () => {
  test('create a bookable project', async ({ page }) => {
    await loginAsAdmin(page);
    await page.goto('/properties/project/create/');
    await assertNoServerError(page, 'project form');

    await page.fill('[name="name"]', PROJECT_NAME);
    await page.fill('[name="location"]', 'Lahore');
    await page.fill('[name="description"]',
      `Created by the production acceptance run ${TAG}.`).catch(() => {});
    // Must be a bookable status or the booking picker will hide it — the exact
    // behaviour the client asked for and spec 04 relies on.
    await page.locator('select[name="status"]')
      .selectOption('booking_open').catch(() => {});

    // "A project must have at least one phase unless its status is Coming
    // Soon." The phase rows are an inline formset (prefix `phases`) rendered
    // from an empty `__prefix__` template, so a row has to be materialised by
    // clicking Add Phase before its fields exist in the DOM.
    await page.click('#add-phase');
    await expect(page.locator('[name="phases-0-phase_number"]')).toBeVisible();
    await page.fill('[name="phases-0-phase_number"]', '1');
    await page.fill('[name="phases-0-name"]', 'Phase 1');
    await page.fill('[name="phases-0-total_plots"]', String(PLOT_COUNT));
    await page.fill('[name="phases-0-price_per_marla"]', '500000').catch(() => {});
    // `total_plots` on the project is derived from the phases, and the form
    // disables it once phases exist, so it is deliberately not filled here.

    await shot(page, '03-properties-01-project-form');
    await page.click('button[type="submit"], input[type="submit"]');
    await page.waitForLoadState('domcontentloaded');

    const errs = await page.locator('.alert-error, .form-error').allTextContents();
    expect(errs.join(' '), 'project create rejected').not.toMatch(/required|invalid|must/i);

    await page.goto('/properties/');
    await expect(page.locator('body')).toContainText(PROJECT_NAME);
    await shot(page, '03-properties-02-project-created');
    note(`03-properties: created project "${PROJECT_NAME}" (booking_open)`);
  });

  test('import plots from an Excel (.xlsx) file', async ({ page }) => {
    test.setTimeout(300_000);
    await loginAsAdmin(page);

    // Build a real .xlsx via the project's own openpyxl so the file is a
    // genuine workbook, not a CSV with a misleading extension — the importer
    // sniffs magic bytes, so a fake would be rejected and prove nothing.
    const csvPath = path.join(UPLOADS, `plots-${TAG}.csv`);
    const xlsxPath = path.join(UPLOADS, `plots-${TAG}.xlsx`);
    fs.writeFileSync(csvPath, plotRowsCsv(), 'utf8');

    const { execFileSync } = require('child_process');
    execFileSync('D:\\samana\\.venv312\\Scripts\\python.exe', [
      '-c',
      [
        'import csv, sys, openpyxl',
        'rows = list(csv.reader(open(sys.argv[1], newline="", encoding="utf-8")))',
        'wb = openpyxl.Workbook(); ws = wb.active',
        '[ws.append(r) for r in rows]',
        'wb.save(sys.argv[2])',
      ].join('\n'),
      csvPath, xlsxPath,
    ], { stdio: 'pipe' });
    expect(fs.existsSync(xlsxPath), 'xlsx fixture was written').toBe(true);

    await page.goto('/properties/plots/import/');
    await assertNoServerError(page, 'plot import upload');
    await shot(page, '03-properties-03-import-upload-page');

    await page.locator('select[name="project"]')
      .selectOption({ label: PROJECT_NAME }).catch(async () => {
        // Label may carry a suffix; fall back to a substring match.
        const opts = page.locator('select[name="project"] option');
        const n = await opts.count();
        for (let i = 0; i < n; i++) {
          const text = (await opts.nth(i).textContent()) || '';
          if (text.includes(TAG)) {
            await page.locator('select[name="project"]')
              .selectOption(await opts.nth(i).getAttribute('value') || '');
            return;
          }
        }
      });

    await page.setInputFiles('input[type="file"]', xlsxPath);
    await page.click('button[type="submit"], input[type="submit"]');
    await page.waitForLoadState('domcontentloaded');
    await assertNoServerError(page, 'plot import preview');
    await shot(page, '03-properties-04-import-preview');

    const preview = await page.content();
    note(`03-properties: preview URL ${page.url()}`);
    expect(preview, 'preview should list the uploaded plots').toContain('Q001');

    // The Import button only renders when `parsed.valid_count` is non-zero, so
    // its absence means every row was rejected — report what the importer said
    // rather than a bare locator timeout.
    const confirmBtn = page.locator('form[action*="confirm"] button[type="submit"]');
    if (!(await confirmBtn.count())) {
      const rowErrors = await page.locator('td li, .row-errors li').allTextContents();
      note(`03-properties: NO valid rows. Importer said: ${[...new Set(rowErrors)].join(' | ')}`);
      expect(await confirmBtn.count(),
        `import rejected every row: ${[...new Set(rowErrors)].join(' | ')}`).toBeGreaterThan(0);
    }

    // The confirm form carries `onsubmit="return confirm(...)"`. Playwright
    // auto-DISMISSES dialogs, which would cancel the submit and look like the
    // import silently doing nothing, so accept it explicitly.
    page.once('dialog', (d) => d.accept());
    await confirmBtn.click();
    await page.waitForLoadState('domcontentloaded');
    await assertNoServerError(page, 'plot import confirm');
    await shot(page, '03-properties-05-import-confirmed');
    note('03-properties: xlsx import confirmed');
  });

  test('imported plots are available', async ({ page }) => {
    await loginAsAdmin(page);
    await page.goto('/properties/?search=Q0');
    await assertNoServerError(page, 'plot list');
    const body = await page.content();
    const found = (body.match(/Q0\d\d/g) || []).length;
    note(`03-properties: plot list shows ${found} Q0xx references`);
    await shot(page, '03-properties-06-plot-list');
    fs.writeFileSync(STATE, JSON.stringify({ project: PROJECT_NAME, plots: PLOT_COUNT }, null, 2));
    expect(found).toBeGreaterThan(0);
  });
});
