import { test, expect, Page } from '@playwright/test';
import { shot, note } from '../helpers';

/**
 * Full acceptance + edge-case pass over the rewritten permissions screen.
 *
 * Runs against a LOCAL Django server backed by a throwaway SQLite file, never
 * production: these tests toggle switches, save, and reset, which on the live
 * system would write real permission overrides for real staff.
 *
 *   SQLITE_NAME=perm_ui_test.sqlite3 python manage.py migrate
 *   SQLITE_NAME=perm_ui_test.sqlite3 python prod-test/seed_permissions_ui.py
 *   SQLITE_NAME=perm_ui_test.sqlite3 python manage.py runserver 127.0.0.1:8099
 *   PERM_UI_BASE=http://127.0.0.1:8099 npx playwright test specs/91-permissions-full.spec.ts
 *
 * Primary keys come from the seed script and are fixed, so the spec can name
 * each target by what it is for rather than looking it up.
 */
const BASE = process.env.PERM_UI_BASE || 'http://127.0.0.1:8099';
const EDITOR = { user: 'ui_editor', pass: 'UiProbe@2026' };

const TARGET = {
  sales: 2, accounts: 3, hr: 4, management: 5, staff: 6,
  otherAdmin: 7, superuser: 8, noProfile: 9, messy: 10,
};

/** The ladder, and the words it replaced. */
const LADDER = ['None', 'View', 'Create', 'Edit', 'Approve', 'Delete', 'Run'];
const RETIRED = ['Role default', 'Read-only', 'Read (all)', 'Create / edit',
                 'Authorise', 'No access', 'Reset to Sales'];

test.describe.configure({ mode: 'serial' });

function box(page: Page, code: string) {
  return page.locator(`#cap_${code.replace(/\./g, '\\.')}`);
}
function row(page: Page, code: string) {
  return page.locator(`tr[data-code="${code}"]`);
}

/**
 * Log in, unless already logged in.
 *
 * Visiting `/login/` with a live session redirects straight to the dashboard,
 * so the form is not there to fill. Several tests open the screen twice, and
 * blindly re-logging in made the second call time out on a missing field.
 */
async function login(page: Page, username = EDITOR.user) {
  await page.goto(`${BASE}/login/`);
  const field = page.locator('input[name="username"]');
  if (!(await field.count())) return;         // already signed in
  await field.fill(username);
  await page.fill('input[name="password"]', EDITOR.pass);
  await Promise.all([
    page.waitForURL((u: URL) => !u.pathname.startsWith('/login')),
    page.click('button[type="submit"], input[type="submit"]'),
  ]);
}

/** Sign out first, so a different account really is used. */
async function loginAs(page: Page, username: string) {
  await page.goto(`${BASE}/logout/`);
  await page.context().clearCookies();
  await login(page, username);
}

async function open(page: Page, pk: number) {
  await login(page);
  await page.goto(`${BASE}/users/${pk}/permissions/`);
}

async function openEditable(page: Page, pk: number) {
  await open(page, pk);
  await expect(page.locator('h1')).toContainText('Editing permissions for');
}

/** Turn a switch on without fighting any guard, and settle. */
async function turnOn(page: Page, code: string) {
  const target = box(page, code);
  if (!(await target.isChecked())) await target.click();
  await page.waitForTimeout(120);
}

// ─── 1. What the screen says ────────────────────────────────────────────────

test.describe('1 Language and layout', () => {
  test('1.1 no permission code is visible', async ({ page }) => {
    await openEditable(page, TARGET.sales);
    const text = await page.locator('main').innerText();
    const leaked = ['payments.view', 'bookings.create', 'ai.hr', 'records.delete',
                    'hr.payroll_pay', 'vouchers.post']
      .filter((code) => text.includes(code));
    note(`91: codes visible on screen = ${leaked.length ? leaked.join(', ') : 'none'}`);
    expect(leaked).toEqual([]);
    await shot(page, '91-01-screen-sales');
  });

  test('1.2 no retired developer wording survives', async ({ page }) => {
    await openEditable(page, TARGET.sales);
    const text = await page.locator('main').innerText();
    const found = RETIRED.filter((word) => text.includes(word));
    note(`91: retired wording still shown = ${found.length ? found.join(', ') : 'none'}`);
    expect(found).toEqual([]);
  });

  test('1.3 every access level shown is a ladder word', async ({ page }) => {
    await openEditable(page, TARGET.sales);
    const shown = [...new Set(await page.locator('.level-badge').allInnerTexts())]
      .map((s) => s.trim());
    note(`91: levels in use = ${shown.join(', ')}`);
    expect(shown.length).toBeGreaterThan(3);
    expect(shown.filter((level) => !LADDER.includes(level))).toEqual([]);
  });

  test('1.4 groups appear in the specified order', async ({ page }) => {
    await openEditable(page, TARGET.sales);
    const headings = (await page.locator('.card-header h3').allInnerTexts())
      .map((h) => h.replace('🔐 ', '').trim());
    note(`91: groups = ${headings.join(' | ')}`);
    expect(headings).toEqual([
      'General', 'CRM', 'Projects', 'Sales',
      'Finance: Accounts', 'Finance: Payments and refunds',
      'Finance: Expenses and project costs', 'Finance: Vouchers',
      'HR', 'AI', 'Administrator',
    ]);
  });

  test('1.5 all 61 switches are on screen', async ({ page }) => {
    await openEditable(page, TARGET.sales);
    const count = await page.locator('.perm-switch').count();
    note(`91: switches rendered = ${count}`);
    expect(count).toBe(61);
  });

  test('1.6 the administrator section carries its warning', async ({ page }) => {
    await openEditable(page, TARGET.sales);
    const text = await page.locator('main').innerText();
    expect(text).toContain('Only the company owner or administrator should have these.');
    await shot(page, '91-02-administrator-section');
  });

  test('1.7 the header names the person and their role', async ({ page }) => {
    await openEditable(page, TARGET.accounts);
    const heading = await page.locator('h1').innerText();
    note(`91: header = ${heading}`);
    expect(heading).toContain('ui_accounts');
    expect(heading).toContain('Accounts');
    expect(heading).not.toContain('Sales');
  });

  test('1.8 plain labels replace registry wording', async ({ page }) => {
    await openEditable(page, TARGET.sales);
    const text = await page.locator('main').innerText();
    for (const label of ['Record a payment', 'Open a new booking',
                         'Process (pay out) a refund', 'See the home dashboard',
                         "See everyone's notifications"]) {
      expect(text, `missing plain label: ${label}`).toContain(label);
    }
  });
});

// ─── 2. Defaults come from the role, never hard-coded ───────────────────────

test.describe('2 Role defaults', () => {
  test('2.1 a sales user and an accountant start differently', async ({ page }) => {
    await openEditable(page, TARGET.sales);
    const salesOn = await page.locator('.perm-switch:checked').count();
    await openEditable(page, TARGET.accounts);
    const accountsOn = await page.locator('.perm-switch:checked').count();
    note(`91: defaults on — sales ${salesOn}, accounts ${accountsOn}`);
    expect(salesOn).toBe(10);
    expect(accountsOn).toBe(39);
  });

  test('2.2 reset never names a role', async ({ page }) => {
    for (const pk of [TARGET.sales, TARGET.hr]) {
      await openEditable(page, pk);
      const label = await page.locator('#resetBtn').innerText();
      note(`91: reset button for pk ${pk} = "${label.trim()}"`);
      expect(label.trim()).toBe('Reset to default');
    }
  });

  test('2.3 an accountant sees accounting switches on by default', async ({ page }) => {
    await openEditable(page, TARGET.accounts);
    await expect(box(page, 'ledger.view')).toBeChecked();
    await expect(box(page, 'vouchers.manage')).toBeChecked();
    await expect(box(page, 'users.manage')).not.toBeChecked();
    await shot(page, '91-03-accountant-defaults');
  });

  test('2.4 "Changed from default" marks only deviations', async ({ page }) => {
    await openEditable(page, TARGET.sales);
    const visibleBefore = await row(page, 'ai.insights')
      .locator('.changed-badge:visible').count();
    expect(visibleBefore).toBe(0);

    await box(page, 'ai.insights').click();
    await expect(row(page, 'ai.insights').locator('.changed-badge')).toBeVisible();

    // Back to the default and the marker must go again.
    await box(page, 'ai.insights').click();
    await expect(row(page, 'ai.insights').locator('.changed-badge')).toBeHidden();
    note('91: changed-from-default marker appears and clears correctly');
  });

  test('2.5 the status column shows the real state', async ({ page }) => {
    await openEditable(page, TARGET.sales);
    const state = row(page, 'ai.insights').locator('.state-badge');
    await expect(state).toHaveText('Off');
    await box(page, 'ai.insights').click();
    await expect(state).toHaveText('On');
  });
});

// ─── 3. The dependency ladder ───────────────────────────────────────────────

test.describe('3 Higher levels imply View', () => {
  const cases: Array<[string, string, string]> = [
    ['Create', 'bookings.create', 'bookings.view'],
    ['Edit', 'customers.manage', 'customers.view'],
    ['Approve', 'refunds.approve', 'refunds.view'],
    ['Delete', 'vouchers.delete', 'vouchers.view'],
  ];

  for (const [level, higher, view] of cases) {
    test(`3.1 ${level} switches viewing on (${higher})`, async ({ page }) => {
      await openEditable(page, TARGET.staff);
      if (await box(page, higher).isChecked()) await box(page, higher).click();
      if (await box(page, view).isChecked()) {
        page.once('dialog', (d) => d.accept());
        await box(page, view).click();
      }
      await box(page, higher).click();
      await expect(box(page, view), `${higher} should switch on ${view}`).toBeChecked();
      await expect(page.locator('#autoOnNotice')).toBeVisible();
      note(`91: ${higher} -> ${view} auto-on OK`);
    });
  }

  test('3.2 the notice explains why, before saving', async ({ page }) => {
    await openEditable(page, TARGET.staff);
    await turnOn(page, 'project_costs.approve');
    const text = await page.locator('#autoOnText').innerText();
    note(`91: auto-on notice = ${text}`);
    expect(text).toContain('project costs');
    expect(text).toContain('saved along with your other changes');
    await shot(page, '91-04-auto-on-notice');
  });

  test('3.3 two areas at once are both named', async ({ page }) => {
    await openEditable(page, TARGET.staff);
    await turnOn(page, 'expenses.approve');
    await turnOn(page, 'vouchers.post');
    const text = await page.locator('#autoOnText').innerText();
    note(`91: multi-area notice = ${text}`);
    expect(text).toContain('expenses');
    expect(text).toContain('vouchers');
  });

  test('3.4 viewing cannot be switched off underneath a higher level', async ({ page }) => {
    await openEditable(page, TARGET.staff);
    await turnOn(page, 'offices.manage');
    await expect(box(page, 'offices.view')).toBeChecked();

    let warned = '';
    page.once('dialog', (d) => { warned = d.message(); d.accept(); });
    await box(page, 'offices.view').click();
    await page.waitForTimeout(300);
    note(`91: view-off guard = ${warned}`);
    expect(warned).toContain('Viewing has to stay on');
    await expect(box(page, 'offices.view')).toBeChecked();
    await shot(page, '91-05-view-locked');
  });

  test('3.5 once the higher level is off, viewing can be switched off', async ({ page }) => {
    await openEditable(page, TARGET.staff);
    await turnOn(page, 'offices.manage');
    await box(page, 'offices.manage').click();       // higher level off
    await box(page, 'offices.view').click();          // now allowed
    await expect(box(page, 'offices.view')).not.toBeChecked();
    note('91: viewing released once the higher level is off');
  });

  test('3.6 records.delete has no view partner and does not misfire', async ({ page }) => {
    await openEditable(page, TARGET.staff);
    await turnOn(page, 'records.delete');
    await expect(box(page, 'records.delete')).toBeChecked();
    // It spans several areas, so nothing should be auto-ticked for it.
    const notice = page.locator('#autoOnNotice');
    note(`91: records.delete auto-on notice shown = ${await notice.isVisible()}`);
    expect(await notice.isVisible()).toBe(false);
  });
});

// ─── 4. Pre-existing mismatches ─────────────────────────────────────────────

test.describe('4 Existing data that breaks the rule', () => {
  test('4.1 a saved create-without-view is flagged on load', async ({ page }) => {
    await openEditable(page, TARGET.messy);
    const warning = row(page, 'payments.create').locator('.perm-needs-view');
    await expect(warning).toBeVisible();
    const text = await warning.innerText();
    note(`91: existing mismatch warning = ${text.replace(/\s+/g, ' ').trim()}`);
    expect(text).toContain('payments');
    await shot(page, '91-06-existing-mismatch');
  });

  test('4.2 the one-click fix resolves it', async ({ page }) => {
    await openEditable(page, TARGET.messy);
    const warning = row(page, 'payments.create').locator('.perm-needs-view');
    await warning.locator('.fix-view').click();
    await expect(box(page, 'payments.view')).toBeChecked();
    await expect(warning).toBeHidden();
    note('91: one-click fix turned viewing on and cleared the warning');
  });

  test('4.3 a revoked default still shows as changed', async ({ page }) => {
    await openEditable(page, TARGET.messy);
    await expect(box(page, 'leads.view')).not.toBeChecked();
    await expect(row(page, 'leads.view').locator('.changed-badge')).toBeVisible();
  });
});

// ─── 5. Cautions ────────────────────────────────────────────────────────────

test.describe('5 Warnings beside the switch', () => {
  test('5.1 delete switches warn, and say deletions are logged', async ({ page }) => {
    await openEditable(page, TARGET.sales);
    for (const code of ['records.delete', 'expenses.manage',
                        'expense_categories.manage', 'vouchers.delete']) {
      const caution = row(page, code).locator('.perm-caution');
      await expect(caution, `${code} has no delete caution`).toBeVisible();
      const text = await caution.innerText();
      expect(text).toContain('cannot be recovered');
      expect(text).toContain('logged in the audit log');
    }
    note('91: all four delete switches carry the caution');
  });

  test('5.2 money movers carry the money warning', async ({ page }) => {
    await openEditable(page, TARGET.sales);
    for (const code of ['refunds.process', 'hr.payroll_pay', 'expenses.approve',
                        'project_costs.approve', 'office_expenses.approve']) {
      const text = await row(page, code).locator('.perm-caution').innerText();
      expect(text, `${code}`).toContain('moving company money');
    }
    await shot(page, '91-07-money-cautions');
  });

  test('5.3 payment reversal warns about balances', async ({ page }) => {
    await openEditable(page, TARGET.sales);
    const text = await row(page, 'payments.reject').locator('.perm-caution').innerText();
    expect(text).toContain('undo recorded payments');
  });

  test('5.4 AI HR warns about employee data', async ({ page }) => {
    await openEditable(page, TARGET.sales);
    const text = await row(page, 'ai.hr').locator('.perm-caution').innerText();
    note(`91: ai.hr caution = ${text.trim()}`);
    expect(text).toContain('employee and salary information');
  });

  test('5.5 switches without a caution show none', async ({ page }) => {
    await openEditable(page, TARGET.sales);
    for (const code of ['dashboard.view', 'agents.view', 'receipts.view']) {
      expect(await row(page, code).locator('.perm-caution').count(),
             `${code} should carry no caution`).toBe(0);
    }
  });
});

// ─── 6. Separation of duties ────────────────────────────────────────────────

test.describe('6 Create and approve', () => {
  const areas: Array<[string, string, string]> = [
    ['expenses', 'expenses.manage', 'expenses.approve'],
    ['company expenses', 'office_expenses.manage', 'office_expenses.approve'],
    ['project costs', 'project_costs.manage', 'project_costs.approve'],
    ['refunds', 'refunds.manage', 'refunds.approve'],
    ['vouchers', 'vouchers.manage', 'vouchers.post'],
  ];

  for (const [area, maker, checker] of areas) {
    test(`6.1 ${area} asks before saving`, async ({ page }) => {
      await openEditable(page, TARGET.staff);
      await turnOn(page, maker);
      await turnOn(page, checker);

      let asked = '';
      page.once('dialog', (d) => { asked = d.message(); d.dismiss(); });
      await page.click('#saveBtn');
      await page.waitForTimeout(500);
      note(`91: ${area} confirm = ${asked}`);
      expect(asked).toContain('create and approve');
      expect(asked).toContain(area);
    });
  }

  test('6.2 dismissing the confirmation does not save', async ({ page }) => {
    await openEditable(page, TARGET.staff);
    await turnOn(page, 'expenses.manage');
    await turnOn(page, 'expenses.approve');
    page.once('dialog', (d) => d.dismiss());
    await page.click('#saveBtn');
    await page.waitForTimeout(600);
    // Still on the form, nothing written.
    expect(page.url()).toContain('/permissions/');
    await expect(box(page, 'expenses.approve')).toBeChecked();
    note('91: dismissing the maker-checker confirm kept the user on the form');
  });

  test('6.3 one half alone asks nothing', async ({ page }) => {
    await openEditable(page, TARGET.staff);
    await turnOn(page, 'expenses.manage');
    let asked = '';
    page.once('dialog', (d) => { asked = d.message(); d.dismiss(); });
    await page.click('#saveBtn');
    await page.waitForTimeout(700);
    note(`91: maker alone asked = "${asked}"`);
    expect(asked).toBe('');
  });

  test('6.4 payments get reassurance, not a warning', async ({ page }) => {
    await openEditable(page, TARGET.staff);
    await turnOn(page, 'payments.create');
    await turnOn(page, 'payments.verify');
    await expect(page.locator('#paymentPairNote')).toBeVisible();
    const text = await page.locator('#paymentPairText').innerText();
    note(`91: payments pair note = ${text}`);
    expect(text).toContain('already stops');
    await shot(page, '91-08-payment-reassurance');

    // And saving must NOT raise the create-and-approve confirmation.
    let asked = '';
    page.once('dialog', (d) => { asked = d.message(); d.dismiss(); });
    await page.click('#saveBtn');
    await page.waitForTimeout(700);
    expect(asked).not.toContain('create and approve');
  });

  test('6.5 the reassurance disappears when one half is off', async ({ page }) => {
    await openEditable(page, TARGET.staff);
    await turnOn(page, 'payments.create');
    await turnOn(page, 'payments.verify');
    await expect(page.locator('#paymentPairNote')).toBeVisible();
    await box(page, 'payments.verify').click();
    await expect(page.locator('#paymentPairNote')).toBeHidden();
  });
});

// ─── 7. Save, reset, cancel ─────────────────────────────────────────────────

test.describe('7 Saving and leaving', () => {
  test('7.1 a grant is saved and reloads as changed', async ({ page }) => {
    await openEditable(page, TARGET.hr);
    await turnOn(page, 'ai.insights');
    await page.click('#saveBtn');
    await page.waitForLoadState('domcontentloaded');

    await openEditable(page, TARGET.hr);
    await expect(box(page, 'ai.insights')).toBeChecked();
    await expect(row(page, 'ai.insights').locator('.changed-badge')).toBeVisible();
    note('91: grant persisted and shows as changed from default');
    await shot(page, '91-09-after-save');
  });

  test('7.2 a revoke is saved too', async ({ page }) => {
    await openEditable(page, TARGET.hr);
    await box(page, 'employees.view').click();   // a HR default, now off
    await page.click('#saveBtn');
    await page.waitForLoadState('domcontentloaded');

    await openEditable(page, TARGET.hr);
    await expect(box(page, 'employees.view')).not.toBeChecked();
    await expect(row(page, 'employees.view').locator('.changed-badge')).toBeVisible();
  });

  test('7.3 reset explains itself and clears overrides', async ({ page }) => {
    await openEditable(page, TARGET.hr);
    let asked = '';
    page.once('dialog', (d) => { asked = d.message(); d.accept(); });
    await page.click('#resetBtn');
    await page.waitForLoadState('domcontentloaded');
    note(`91: reset confirm = ${asked}`);
    expect(asked).toContain('standard setup for their role');
    expect(asked).not.toContain('Sales');

    await openEditable(page, TARGET.hr);
    await expect(box(page, 'ai.insights')).not.toBeChecked();
    await expect(box(page, 'employees.view')).toBeChecked();
    expect(await page.locator('.changed-badge:visible').count()).toBe(0);
    note('91: reset returned the user to their role defaults');
  });

  test('7.4 dismissing reset changes nothing', async ({ page }) => {
    await openEditable(page, TARGET.management);
    const before = await page.locator('.perm-switch:checked').count();
    page.once('dialog', (d) => d.dismiss());
    await page.click('#resetBtn');
    await page.waitForTimeout(600);
    expect(page.url()).toContain('/permissions/');
    expect(await page.locator('.perm-switch:checked').count()).toBe(before);
  });

  test('7.5 an unsaved change is flagged and warns on leaving', async ({ page }) => {
    await openEditable(page, TARGET.management);
    await expect(page.locator('#unsavedBadge')).toBeHidden();
    await box(page, 'ai.insights').click();
    await expect(page.locator('#unsavedBadge')).toBeVisible();

    let asked = '';
    page.once('dialog', (d) => { asked = d.message(); d.accept(); });
    await page.click('#cancelBtn');
    await page.waitForTimeout(500);
    note(`91: cancel warning = ${asked}`);
    expect(asked).toContain('unsaved permission changes');
    expect(page.url(), 'accepting keeps you on the page to save').toContain('/permissions/');
    await shot(page, '91-10-unsaved-warning');
  });

  test('7.6 cancel with no changes leaves quietly', async ({ page }) => {
    await openEditable(page, TARGET.management);
    let asked = '';
    page.once('dialog', (d) => { asked = d.message(); d.accept(); });
    await page.click('#cancelBtn');
    await page.waitForTimeout(700);
    note(`91: cancel with no changes asked = "${asked}"`);
    expect(asked).toBe('');
    expect(page.url()).toContain('/users/');
  });

  test('7.7 live counters follow the switches', async ({ page }) => {
    await openEditable(page, TARGET.staff);
    const before = Number(await page.locator('#onCount').innerText());
    await turnOn(page, 'ai.insights');
    const after = Number(await page.locator('#onCount').innerText());
    note(`91: on-count ${before} -> ${after}`);
    expect(after).toBe(before + 1);
  });
});

// ─── 8. Edge cases: who may use the screen at all ───────────────────────────

test.describe('8 Refusals and access', () => {
  test('8.1 another super admin cannot be edited', async ({ page }) => {
    await open(page, TARGET.otherAdmin);
    note(`91: editing another super admin -> ${page.url()}`);
    expect(page.url()).not.toContain('/permissions/');
    await shot(page, '91-11-refuse-super-admin');
  });

  test('8.2 a Django superuser cannot be edited', async ({ page }) => {
    await open(page, TARGET.superuser);
    note(`91: editing a Django superuser -> ${page.url()}`);
    expect(page.url()).not.toContain('/permissions/');
  });

  test('8.3 a user with no profile cannot be edited', async ({ page }) => {
    await open(page, TARGET.noProfile);
    note(`91: editing a profile-less user -> ${page.url()}`);
    expect(page.url()).not.toContain('/permissions/');
  });

  test('8.4 editing yourself is refused', async ({ page }) => {
    await open(page, 1);
    note(`91: editing yourself -> ${page.url()}`);
    expect(page.url()).not.toContain('/permissions/');
  });

  test('8.5 a non-super-admin cannot open the screen', async ({ page }) => {
    await loginAs(page, 'ui_accounts');
    await page.goto(`${BASE}/users/${TARGET.sales}/permissions/`);
    note(`91: accounts user opening the screen -> ${page.url()}`);
    expect(page.url()).not.toContain('/permissions/');
    await shot(page, '91-12-refuse-non-super-admin');
  });

  test('8.6 an unknown user id is not found', async ({ page }) => {
    await login(page);
    const response = await page.goto(`${BASE}/users/99999/permissions/`);
    note(`91: unknown user id -> HTTP ${response?.status()}`);
    expect(response?.status()).toBe(404);
  });

  test('8.7 anonymous visitors are sent to login', async ({ page }) => {
    await page.context().clearCookies();
    await page.goto(`${BASE}/users/${TARGET.sales}/permissions/`);
    expect(page.url()).toContain('/login');
  });
});

// ─── 9. Edge cases: extremes ────────────────────────────────────────────────

test.describe('9 Extremes', () => {
  test('9.1 turning everything on saves all 61', async ({ page }) => {
    await openEditable(page, TARGET.staff);
    const switches = await page.locator('.perm-switch').all();
    for (const item of switches) {
      if (!(await item.isChecked())) await item.click();
    }
    expect(await page.locator('.perm-switch:checked').count()).toBe(61);
    page.once('dialog', (d) => d.accept());   // maker-checker confirmation
    await page.click('#saveBtn');
    await page.waitForLoadState('domcontentloaded');

    await openEditable(page, TARGET.staff);
    const on = await page.locator('.perm-switch:checked').count();
    note(`91: after granting everything, ${on} of 61 on`);
    expect(on).toBe(61);
    await shot(page, '91-13-everything-on');
  });

  test('9.2 turning everything off saves none', async ({ page }) => {
    await openEditable(page, TARGET.staff);
    // ONE persistent handler, not `once` per iteration: a dialog only appears
    // for some clicks, so per-iteration handlers pile up unused and the first
    // real dialog is then accepted by several at once —
    // "Cannot accept dialog which is already handled".
    page.on('dialog', (d) => d.accept().catch(() => {}));

    // Rows are ordered weakest-level-first within each group, so clearing in
    // reverse takes the higher levels down before their View row and the
    // view-off guard never has cause to fire.
    const ordered = await page.locator('.perm-switch').all();
    for (const item of ordered.reverse()) {
      if (await item.isChecked()) await item.click();
    }
    await page.click('#saveBtn');
    await page.waitForLoadState('domcontentloaded');

    await openEditable(page, TARGET.staff);
    const on = await page.locator('.perm-switch:checked').count();
    note(`91: after revoking everything, ${on} of 61 on`);
    expect(on).toBe(0);
    await shot(page, '91-14-everything-off');
  });

  test('9.3 reset recovers from the extremes', async ({ page }) => {
    await openEditable(page, TARGET.staff);
    page.once('dialog', (d) => d.accept());
    await page.click('#resetBtn');
    await page.waitForLoadState('domcontentloaded');

    await openEditable(page, TARGET.staff);
    const on = await page.locator('.perm-switch:checked').count();
    note(`91: staff back to ${on} defaults after reset`);
    expect(on).toBe(6);
    expect(await page.locator('.changed-badge:visible').count()).toBe(0);
  });
});
