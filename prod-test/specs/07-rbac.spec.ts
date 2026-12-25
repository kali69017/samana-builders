import { test, expect } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import {
  login, loginAsAdmin, logout, shot, note, assertNoServerError, ARTIFACTS, TAG,
} from '../helpers';

test.describe.configure({ mode: 'serial' });

const STATE = path.join(ARTIFACTS, 'state-rbac.json');
const PASSWORD = 'QaProbe@2026';

/**
 * One user per role, plus the pages each role should and should not reach.
 * `expectBlocked` means the ERP redirects to the dashboard with a message —
 * the web gate's deny behaviour — rather than rendering the page.
 */
const USERS = [
  { role: 'sales',      allowed: ['/properties/', '/leads/'],              blocked: ['/payments/', '/finance/ledger/', '/hr/employees/'] },
  { role: 'accounts',   allowed: ['/payments/', '/finance/ledger/'],       blocked: ['/users/'] },
  { role: 'hr',         allowed: ['/hr/employees/'],                       blocked: ['/payments/', '/finance/ledger/'] },
  { role: 'management', allowed: ['/bookings/', '/customers/'],            blocked: ['/backup/'] },
  { role: 'staff',      allowed: ['/properties/'],                         blocked: ['/payments/', '/users/', '/hr/employees/'] },
];

function username(role: string): string {
  return `qa_${role}_${TAG}`.toLowerCase();
}

test.describe('07 RBAC', () => {
  test('create one user per role', async ({ page }) => {
    test.setTimeout(600_000);
    await loginAsAdmin(page);
    const made: Array<{ role: string; username: string }> = [];

    for (const [i, u] of USERS.entries()) {
      const name = username(u.role);
      await page.goto('/users/create/');
      await assertNoServerError(page, 'user form');
      await page.fill('[name="username"]', name);
      await page.fill('[name="first_name"]', 'QA');
      await page.fill('[name="last_name"]', u.role);
      await page.fill('[name="email"]', `${name}@example.com`);
      await page.fill('[name="phone"]', `+92-302-30000${i}${i}`).catch(() => {});
      await page.fill('[name="cnic"]', `3522${String(300000000 + i).slice(0, 9)}`).catch(() => {});
      await page.fill('[name="password"]', PASSWORD);
      await page.fill('[name="password_confirm"]', PASSWORD);
      await page.locator('select[name="role"]').selectOption(u.role);

      if (i === 0) await shot(page, '07-rbac-01-user-form');
      await page.click('button[type="submit"], input[type="submit"]');
      await page.waitForLoadState('domcontentloaded');

      if (page.url().includes('/create')) {
        const errs = await page.locator('.alert-error, .form-error').allTextContents();
        note(`07-rbac: user ${name} rejected: ${errs.join(' | ').slice(0, 250)}`);
        await shot(page, `07-rbac-ERROR-${u.role}`);
        expect(page.url(), `user ${name} rejected: ${errs.join(' | ')}`).not.toContain('/create');
      }
      made.push({ role: u.role, username: name });
      note(`07-rbac: created ${name} with role ${u.role}`);
    }

    fs.writeFileSync(STATE, JSON.stringify(made, null, 2), 'utf8');
    await page.goto('/users/');
    await shot(page, '07-rbac-02-user-list');
  });

  test('each role reaches only what its role allows', async ({ page }) => {
    test.setTimeout(900_000);
    const findings: string[] = [];

    for (const u of USERS) {
      const name = username(u.role);
      await page.context().clearCookies();
      await login(page, name, PASSWORD);
      await shot(page, `07-rbac-03-${u.role}-dashboard`);

      for (const url of u.allowed) {
        await page.goto(url);
        const reached = !page.url().includes('/dashboard') || url.includes('dashboard');
        note(`07-rbac: ${u.role} GET ${url} -> ${page.url()} (${reached ? 'allowed' : 'DENIED'})`);
        if (!reached) findings.push(`${u.role} was denied ${url}, which its role should allow`);
        await shot(page, `07-rbac-04-${u.role}-allowed-${url.replace(/\W+/g, '-')}`);
      }

      for (const url of u.blocked) {
        await page.goto(url);
        const blocked = page.url().includes('/dashboard') || page.url().includes('/login');
        note(`07-rbac: ${u.role} GET ${url} -> ${page.url()} (${blocked ? 'blocked' : 'REACHED'})`);
        if (!blocked) findings.push(`${u.role} REACHED ${url}, which it should not`);
        await shot(page, `07-rbac-05-${u.role}-blocked-${url.replace(/\W+/g, '-')}`);
      }
      await logout(page);
    }

    note(`07-rbac: role matrix findings: ${findings.length ? findings.join(' ; ') : 'none'}`);
    expect(findings, findings.join('\n')).toEqual([]);
  });

  test('a granted capability opens a page the role denies', async ({ page }) => {
    test.setTimeout(600_000);
    const name = username('sales');

    // Baseline: sales cannot see payments.
    await page.context().clearCookies();
    await login(page, name, PASSWORD);
    await page.goto('/payments/');
    expect(page.url(), 'sales should not reach payments by role').toContain('/dashboard');
    await shot(page, '07-rbac-06-sales-payments-denied-before-grant');
    await logout(page);

    // Grant `payments.view` to that one user.
    await loginAsAdmin(page);
    await page.goto('/users/');
    const row = page.locator('tr').filter({ hasText: name }).first();
    const href = await row.locator('a[href*="/permissions/"]').first()
      .getAttribute('href').catch(() => null);
    expect(href, 'permissions link should be on the user row').not.toBeNull();
    await page.goto(href!);
    await assertNoServerError(page, 'permissions screen');
    await shot(page, '07-rbac-07-permissions-screen');

    await page.check('input[name="capabilities"][value="payments.view"]');
    await page.click('button[type="submit"], input[type="submit"]');
    await page.waitForLoadState('domcontentloaded');
    await shot(page, '07-rbac-08-payments-view-granted');
    note(`07-rbac: granted payments.view to ${name}`);
    await logout(page);

    // The grant must take effect on the web.
    await page.context().clearCookies();
    await login(page, name, PASSWORD);
    await page.goto('/payments/');
    const reached = !page.url().includes('/dashboard');
    note(`07-rbac: after grant, sales GET /payments/ -> ${page.url()}`);
    await shot(page, '07-rbac-09-sales-payments-after-grant');
    expect(reached, 'granted payments.view should open the payments page').toBe(true);
    await logout(page);
  });

  test('a revoked capability closes a page the role allows', async ({ page }) => {
    test.setTimeout(600_000);
    const name = username('accounts');

    await page.context().clearCookies();
    await login(page, name, PASSWORD);
    await page.goto('/payments/');
    expect(page.url(), 'accounts should reach payments by role').not.toContain('/dashboard');
    await shot(page, '07-rbac-10-accounts-payments-before-revoke');
    await logout(page);

    await loginAsAdmin(page);
    await page.goto('/users/');
    const row = page.locator('tr').filter({ hasText: name }).first();
    const href = await row.locator('a[href*="/permissions/"]').first().getAttribute('href');
    await page.goto(href!);
    await page.uncheck('input[name="capabilities"][value="payments.view"]');
    await page.click('button[type="submit"], input[type="submit"]');
    await page.waitForLoadState('domcontentloaded');
    await shot(page, '07-rbac-11-payments-view-revoked');
    note(`07-rbac: revoked payments.view from ${name}`);
    await logout(page);

    await page.context().clearCookies();
    await login(page, name, PASSWORD);
    await page.goto('/payments/');
    const blocked = page.url().includes('/dashboard');
    note(`07-rbac: after revoke, accounts GET /payments/ -> ${page.url()}`);
    await shot(page, '07-rbac-12-accounts-payments-after-revoke');
    expect(blocked, 'revoking payments.view should close the payments page').toBe(true);

    // And the same revoke must now bind on the API — the half that was missing
    // before this release and the reason api_write_allows exists.
    const api = await page.request.get('/api/payments/');
    note(`07-rbac: after revoke, GET /api/payments/ -> HTTP ${api.status()}`);
    expect(api.status(), 'a revoke must close the API too').toBe(403);
    await logout(page);
  });
});
