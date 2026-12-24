import { test, expect } from '@playwright/test';
import { loginAsAdmin, shot, note, assertNoServerError, SUPERADMIN } from '../helpers';

test.describe.configure({ mode: 'serial' });

test.describe('01 Authentication', () => {
  test('login page renders', async ({ page }) => {
    await page.goto('/login/');
    await expect(page.locator('input[name="username"]')).toBeVisible();
    await expect(page.locator('input[name="password"]')).toBeVisible();
    await assertNoServerError(page, 'login page');
    await shot(page, '01-auth-01-login-page');
    note('01-auth: login page renders with username and password fields');
  });

  test('a wrong password is rejected', async ({ page }) => {
    await page.goto('/login/');
    await page.fill('input[name="username"]', SUPERADMIN.username);
    await page.fill('input[name="password"]', 'definitely-not-the-password');
    await page.click('button[type="submit"], input[type="submit"]');
    await page.waitForLoadState('domcontentloaded');
    // Must stay on /login/ — landing anywhere else would mean the password was
    // not actually checked.
    expect(page.url()).toContain('/login');
    await shot(page, '01-auth-02-wrong-password-rejected');
    note('01-auth: wrong password correctly rejected, stayed on /login/');
  });

  test('superadmin logs in and reaches the dashboard', async ({ page }) => {
    await loginAsAdmin(page);
    expect(page.url()).toContain('/dashboard');
    await expect(page.locator('body')).toContainText('superadmin');
    await assertNoServerError(page, 'dashboard');
    await shot(page, '01-auth-03-dashboard');
    note('01-auth: superadmin signed in, dashboard rendered');
  });

  test('anonymous visitors cannot reach the dashboard', async ({ page }) => {
    await page.context().clearCookies();
    await page.goto('/dashboard/');
    expect(page.url()).toContain('/login');
    await shot(page, '01-auth-04-anonymous-redirected');
    note('01-auth: anonymous request to /dashboard/ redirected to login');
  });
});
