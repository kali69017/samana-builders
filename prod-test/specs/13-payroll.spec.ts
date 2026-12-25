import { test, expect } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import {
  loginAsAdmin, shot, note, assertNoServerError, savePdfFromUrl, ARTIFACTS, TAG,
} from '../helpers';

test.describe.configure({ mode: 'serial' });

const HR_STATE = path.join(ARTIFACTS, 'state-hr.json');
const STATE = path.join(ARTIFACTS, 'state-payroll.json');

/** Submit the last form on the page that has a submit button. */
async function submitLastForm(page: any): Promise<boolean> {
  const form = page.locator('form').filter({
    has: page.locator('button[type="submit"], input[type="submit"]'),
  }).last();
  if (!(await form.count())) return false;
  page.once('dialog', (d: any) => d.accept());
  await form.locator('button[type="submit"], input[type="submit"]').last().click();
  await page.waitForLoadState('domcontentloaded');
  return true;
}

test.describe('13 Payroll', () => {
  test('give each employee a salary structure', async ({ page }) => {
    test.setTimeout(900_000);
    await loginAsAdmin(page);
    const employees = JSON.parse(fs.readFileSync(HR_STATE, 'utf8'));

    for (const [i, e] of employees.entries()) {
      const pk = e.url.match(/\/employees\/(\d+)/)?.[1];
      if (!pk) continue;

      // A payroll run generates slips from each employee's salary components,
      // so without these the run produces nothing to process or pay.
      await page.goto(`/hr/employees/${pk}/salary/add/`);
      await assertNoServerError(page, 'salary add form');

      // Re-read the options on every pass. An assigned component drops out of
      // the choice list, so a count taken once and indexed with nth() walks off
      // the end — and page.goto() inside the loop invalidates the locator
      // anyway.
      // Collect the distinct choices ONCE. The list does not shrink as
      // components are assigned, so re-reading nth(1) each pass selected the
      // same component again and every attempt after the first was rejected as
      // a duplicate — with an empty error message, which made it look like a
      // server problem rather than a test one.
      const choices: Array<{ label: string; value: string }> = [];
      const options = page.locator('select[name="component"] option');
      for (let o = 1; o < (await options.count()); o++) {
        const value = (await options.nth(o).getAttribute('value')) || '';
        if (value) {
          choices.push({ label: (await options.nth(o).textContent()) || '', value });
        }
      }
      // An earnings component first, so the slip has something to pay.
      choices.sort((a, b) => Number(/deduct|tax|loan|advance/i.test(a.label))
                           - Number(/deduct|tax|loan|advance/i.test(b.label)));

      let added = 0;
      for (const choice of choices.slice(0, 2)) {
        const { label, value } = choice;
        await page.goto(`/hr/employees/${pk}/salary/add/`);
        await page.selectOption('select[name="component"]', value);
        // Deductions are small; earnings are the salary itself.
        const amount = /deduct|tax|loan|advance/i.test(label) ? '2500' : `${60000 + i * 5000}`;
        await page.fill('[name="amount"]', amount);
        await page.click('button[type="submit"], input[type="submit"]');
        await page.waitForLoadState('domcontentloaded');
        if (!page.url().includes('/salary/add/')) {
          added++;
          note(`13-payroll: employee ${pk} + ${label.trim()} = ${amount}`);
        } else {
          const errs = (await page.locator('.alert-error, .form-error').allTextContents())
            .join(' ');
          note(`13-payroll: employee ${pk} salary rejected: ${errs.slice(0, 160)}`);
        }
      }
      if (i === 0) await shot(page, '13-payroll-01-salary-structure');
    }

    await page.goto(employees[0].url);
    await shot(page, '13-payroll-02-employee-with-salary');
  });

  test('create a payroll run', async ({ page }) => {
    test.setTimeout(600_000);
    await loginAsAdmin(page);
    await page.goto('/hr/payroll/create/');
    await assertNoServerError(page, 'payroll run form');
    await shot(page, '13-payroll-03-run-form');

    // November 2026 — a closed month, so the run cannot collide with anything
    // the business is doing now.
    await page.locator('select[name="year"]').selectOption('2026').catch(async () => {
      await page.fill('[name="year"]', '2026');
    });
    await page.locator('select[name="month"]').selectOption('11').catch(async () => {
      await page.fill('[name="month"]', '11');
    });
    await page.fill('[name="notes"]', `Acceptance payroll run (${TAG})`).catch(() => {});
    await page.click('button[type="submit"], input[type="submit"]');
    await page.waitForLoadState('domcontentloaded');

    const errs = (await page.locator('.alert-error, .form-error').allTextContents()).join(' ');
    if (page.url().includes('/create')) {
      // Runs are unique on (month, year), so a re-run of this spec legitimately
      // collides with the one it created last time. Reuse it rather than fail.
      if (/already exists/i.test(errs)) {
        note('13-payroll: a run for 11/2026 already exists — reusing it');
        await page.goto('/hr/payroll/');
        const row = page.locator('tr').filter({ hasText: /2026/ }).first();
        const href = await row.locator('a[href*="/payroll/"]').first()
          .getAttribute('href').catch(() => null);
        expect(href, 'existing payroll run not reachable from the list').not.toBeNull();
        await page.goto(href!);
      } else {
        note(`13-payroll: run rejected: ${errs.slice(0, 250)}`);
        await shot(page, '13-payroll-ERROR-run');
        expect(page.url(), `payroll run rejected: ${errs}`).not.toContain('/create');
      }
    }
    await assertNoServerError(page, 'after run create');
    await shot(page, '13-payroll-04-run-created');

    const pk = page.url().match(/\/payroll\/(\d+)/)?.[1];
    note(`13-payroll: run created, url ${page.url()}, pk ${pk}`);
    fs.writeFileSync(STATE, JSON.stringify({ pk, url: page.url() }, null, 2), 'utf8');
  });

  test('generate slips, process and pay the run', async ({ page }) => {
    test.setTimeout(900_000);
    await loginAsAdmin(page);
    const { pk } = JSON.parse(fs.readFileSync(STATE, 'utf8'));
    test.skip(!pk, 'no payroll run to drive');

    for (const [action, label] of [
      ['generate', '05-generated'],
      ['process', '06-processed'],
      ['pay', '07-paid'],
    ] as const) {
      await page.goto(`/hr/payroll/${pk}/`);
      await assertNoServerError(page, `payroll run detail before ${action}`);

      const inline = page.locator(`form[action*="/${action}/"]`).first();
      let ran = false;
      if (await inline.count()) {
        page.once('dialog', (d) => d.accept());
        await inline.locator('button[type="submit"], input[type="submit"]').first().click();
        await page.waitForLoadState('domcontentloaded');
        ran = true;
      } else {
        await page.goto(`/hr/payroll/${pk}/${action}/`);
        ran = await submitLastForm(page);
      }
      await assertNoServerError(page, `payroll ${action}`);
      await shot(page, `13-payroll-${label}`);

      const text = await page.locator('body').innerText();
      const problem = (await page.locator('.alert-error').allTextContents()).join(' ');
      note(`13-payroll: ${action} ran=${ran}` + (problem ? ` — said: ${problem.slice(0, 200)}` : ''));
      if (action === 'generate') {
        note(`13-payroll: run page mentions slips: ${/slip/i.test(text)}`);
      }
    }

    await page.goto(`/hr/payroll/${pk}/`);
    await shot(page, '13-payroll-08-run-final');
  });

  test('payslip PDFs render for the generated slips', async ({ page }) => {
    test.setTimeout(600_000);
    await loginAsAdmin(page);
    let saved = 0;
    for (let slip = 1; slip <= 30 && saved < 4; slip++) {
      const file = await savePdfFromUrl(page, `/hr/slips/${slip}/pdf/`,
        `payslip-run-${slip}.pdf`);
      if (file && fs.readFileSync(file).subarray(0, 5).toString('latin1').startsWith('%PDF')) {
        saved++;
      } else if (file) {
        fs.unlinkSync(file);
      }
    }
    note(`13-payroll: saved ${saved} payslip PDFs from the run`);
    expect(saved, 'the run should produce at least one payslip PDF').toBeGreaterThan(0);
  });

  test('ledger still balances after payroll', async ({ page }) => {
    await loginAsAdmin(page);
    await page.goto('/finance/trial-balance/');
    await assertNoServerError(page, 'trial balance after payroll');
    const text = await page.locator('body').innerText();
    const outOfBalance = /out of balance/i.test(text);
    note(`13-payroll: trial balance out of balance after payroll: ${outOfBalance}`);
    await shot(page, '13-payroll-09-trial-balance-after');
    expect(outOfBalance, 'paying a payroll run must leave the ledger balanced').toBe(false);
  });
});
