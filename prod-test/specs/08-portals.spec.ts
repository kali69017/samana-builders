import { test, expect } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import {
  login, loginAsAdmin, logout, shot, note, assertNoServerError, ARTIFACTS, TAG,
} from '../helpers';

test.describe.configure({ mode: 'serial' });

const HR_STATE = path.join(ARTIFACTS, 'state-hr.json');
const CUST_STATE = path.join(ARTIFACTS, 'state-customers-portal.json');
const EMP_STATE = path.join(ARTIFACTS, 'state-employee-portal.json');
const PASSWORD = 'QaPortal@2026';

/**
 * Both "create a login" forms take the same shape: a picker for the person,
 * a username, an email, and `password` + `confirm_password`. They live at
 * standalone URLs (`/customers/create-profile/`, `/hr/employee-profile/`)
 * rather than under the person's pk, so the subject is chosen on the form.
 */
async function fillLoginForm(
  page: any, pickerName: string, pickerMatch: string, username: string,
): Promise<void> {
  const options = page.locator(`select[name="${pickerName}"] option`);
  const n = await options.count();
  let value = '';
  for (let i = 0; i < n; i++) {
    const text = (await options.nth(i).textContent()) || '';
    if (text.includes(pickerMatch)) {
      value = (await options.nth(i).getAttribute('value')) || '';
      break;
    }
  }
  if (!value) {
    // Fall back to the first real option so the spec still exercises the form.
    value = (await options.nth(1).getAttribute('value')) || '';
  }
  await page.selectOption(`select[name="${pickerName}"]`, value);
  await page.fill('[name="username"]', username);
  await page.fill('[name="email"]', `${username}@example.com`).catch(() => {});
  await page.fill('[name="password"]', PASSWORD);
  await page.fill('[name="confirm_password"]', PASSWORD);
}

test.describe('08 Portals', () => {
  test('give an employee a self-service login', async ({ page }) => {
    await loginAsAdmin(page);
    const employees = JSON.parse(fs.readFileSync(HR_STATE, 'utf8'));
    await page.goto(employees[0].url);
    await assertNoServerError(page, 'employee detail');

    await page.goto('/hr/employee-profile/');
    await assertNoServerError(page, 'employee login form');
    await shot(page, '08-portals-01-employee-login-form');

    const username = `qa_emp_${TAG}`.toLowerCase();
    await fillLoginForm(page, 'employee', TAG, username);
    await page.click('button[type="submit"], input[type="submit"]');
    await page.waitForLoadState('domcontentloaded');
    await assertNoServerError(page, 'after employee login create');
    await shot(page, '08-portals-02-employee-login-created');

    fs.writeFileSync(EMP_STATE, JSON.stringify({ username }, null, 2), 'utf8');
    note(`08-portals: employee login ${username} — landed on ${page.url()}`);
  });

  test('employee self-service: my leave and my payslips', async ({ page }) => {
    const { username } = JSON.parse(fs.readFileSync(EMP_STATE, 'utf8'));
    await page.context().clearCookies();
    await login(page, username, PASSWORD);
    note(`08-portals: employee landed on ${page.url()}`);
    await shot(page, '08-portals-03-employee-landing');

    for (const [url, name] of [
      ['/hr/my-leave/', 'my-leave'],
      ['/hr/my-payslips/', 'my-payslips'],
    ] as const) {
      await page.goto(url);
      await assertNoServerError(page, name);
      note(`08-portals: employee GET ${url} -> ${page.url()}`);
      await shot(page, `08-portals-04-employee-${name}`);
    }

    // An employee must not reach staff pages.
    for (const url of ['/payments/', '/customers/', '/users/', '/finance/ledger/']) {
      await page.goto(url);
      const blocked = page.url().includes('/dashboard') || page.url().includes('/login')
        || page.url().includes('/portal') || page.url().includes('/hr/my-');
      note(`08-portals: employee GET ${url} -> ${page.url()} (${blocked ? 'blocked' : 'REACHED'})`);
      expect(blocked, `employee reached ${url}`).toBe(true);
    }
    await shot(page, '08-portals-05-employee-blocked-from-staff');
    await logout(page);
  });

  test('give a customer a portal login', async ({ page }) => {
    await loginAsAdmin(page);
    await page.goto(`/customers/?search=${TAG}`);
    const row = page.locator('tr').filter({ hasText: TAG }).first();
    const href = await row.locator('a[href*="/customers/"]').first().getAttribute('href');
    expect(href, 'a tagged customer row should link to its detail').not.toBeNull();
    await page.goto(href!);
    await assertNoServerError(page, 'customer detail');

    await page.goto('/customers/create-profile/');
    await assertNoServerError(page, 'customer portal login form');
    await shot(page, '08-portals-06-customer-login-form');

    const username = `qa_cust_${TAG}`.toLowerCase();
    await fillLoginForm(page, 'customer', TAG, username);
    await page.click('button[type="submit"], input[type="submit"]');
    await page.waitForLoadState('domcontentloaded');
    await assertNoServerError(page, 'after customer login create');
    await shot(page, '08-portals-07-customer-login-created');

    fs.writeFileSync(CUST_STATE, JSON.stringify({ username, customer: href }, null, 2), 'utf8');
    note(`08-portals: customer login ${username} — landed on ${page.url()}`);
  });

  test('customer portal is isolated from the staff ERP', async ({ page }) => {
    const { username } = JSON.parse(fs.readFileSync(CUST_STATE, 'utf8'));
    await page.context().clearCookies();
    await login(page, username, PASSWORD);
    note(`08-portals: customer landed on ${page.url()}`);
    await assertNoServerError(page, 'customer portal');
    await shot(page, '08-portals-08-customer-portal');

    // The portal customer must land on /portal/ and never on the business
    // dashboard — this is the isolation that CUS-SEC-05 closed.
    expect(page.url(), 'a portal customer should land on /portal/').toContain('/portal');

    for (const url of ['/dashboard/', '/customers/', '/payments/', '/bookings/', '/finance/ledger/']) {
      await page.goto(url);
      const blocked = !page.url().includes(url) || page.url().includes('/portal');
      note(`08-portals: customer GET ${url} -> ${page.url()} (${blocked ? 'blocked' : 'REACHED'})`);
      expect(blocked, `portal customer reached ${url}`).toBe(true);
    }
    await shot(page, '08-portals-09-customer-blocked-from-erp');

    // And the API must refuse them too.
    for (const api of ['/api/customers/', '/api/payments/', '/api/bookings/']) {
      const res = await page.request.get(api);
      note(`08-portals: customer GET ${api} -> HTTP ${res.status()}`);
      expect([401, 403], `portal customer got ${res.status()} from ${api}`)
        .toContain(res.status());
    }
    await logout(page);
  });
});
