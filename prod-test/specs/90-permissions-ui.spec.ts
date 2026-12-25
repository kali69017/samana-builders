import { test, expect } from '@playwright/test';
import { shot, note } from '../helpers';

/**
 * Visual and behavioural check of the rewritten permissions screen, run
 * against a LOCAL dev server — never production, because it toggles switches
 * and would otherwise write real permission overrides on the live system.
 *
 * Point it at a running server with:
 *   PERM_UI_BASE=http://127.0.0.1:8099 PERM_UI_PK=4 \
 *   npx playwright test specs/90-permissions-ui.spec.ts
 *
 * It exists because the `{# #}` bug taught the hard way that a page can
 * compile, return 200 and still be wrong in a way only looking at it reveals.
 */
const BASE = process.env.PERM_UI_BASE || '';
const PK = process.env.PERM_UI_PK || '';
const USER = process.env.PERM_UI_USER || 'admin';
const PASS = process.env.PERM_UI_PASS || 'admin123';

test.describe.configure({ mode: 'serial' });

test.skip(!BASE || !PK, 'set PERM_UI_BASE and PERM_UI_PK to run the local UI check');

async function open(page: any) {
  await page.goto(`${BASE}/login/`);
  await page.fill('input[name="username"]', USER);
  await page.fill('input[name="password"]', PASS);
  await Promise.all([
    page.waitForURL((u: URL) => !u.pathname.startsWith('/login')),
    page.click('button[type="submit"], input[type="submit"]'),
  ]);
  await page.goto(`${BASE}/users/${PK}/permissions/`);
  await expect(page.locator('h1')).toContainText('Editing permissions for');
}

test('the screen renders in plain language', async ({ page }) => {
  await open(page);
  await shot(page, '90-permissions-01-full-screen');

  const text = await page.locator('main').innerText();
  // No developer vocabulary anywhere a reader can see it.
  for (const banned of ['Role default', 'Read-only', 'Read (all)',
                        'Create / edit', 'Authorise', 'Reset to Sales']) {
    expect(text, `"${banned}" is still on screen`).not.toContain(banned);
  }
  for (const code of ['payments.view', 'bookings.create', 'ai.hr']) {
    expect(text, `permission code ${code} is visible`).not.toContain(code);
  }
  note('90-permissions: no codes or developer labels visible');

  // Every group heading, in order.
  const headings = await page.locator('.card-header h3').allInnerTexts();
  note(`90-permissions: groups = ${headings.join(' | ')}`);
  expect(headings.join(' ')).toContain('Finance: Payments and refunds');
  expect(headings.join(' ')).toContain('Administrator');
});

test('turning on a higher level turns on viewing, visibly', async ({ page }) => {
  await open(page);
  const create = page.locator('#cap_bookings\\.create');
  const view = page.locator('#cap_bookings\\.view');

  await view.uncheck({ force: true }).catch(() => {});
  if (await create.isChecked()) await create.uncheck();
  await view.uncheck().catch(() => {});

  await create.check();
  await expect(view, 'viewing should switch on with it').toBeChecked();
  await expect(page.locator('#autoOnNotice')).toBeVisible();
  const notice = await page.locator('#autoOnText').innerText();
  note(`90-permissions: auto-on notice = ${notice}`);
  expect(notice).toContain('bookings');
  await shot(page, '90-permissions-02-auto-view-on');
});

test('viewing cannot be switched off underneath a higher level', async ({ page }) => {
  await open(page);
  const create = page.locator('#cap_bookings\\.create');
  const view = page.locator('#cap_bookings\\.view');

  // A sales user loads with "Open a new booking" ON and "See bookings" OFF —
  // a mismatch that pre-dates the dependency rule. Auto-tick only fires when
  // somebody *turns on* a higher level, so for an existing mismatch the screen
  // shows the warning and its one-click fix instead. Use that fix to reach the
  // state this test is actually about.
  await expect(create).toBeChecked();
  const warning = page.locator('tr[data-code="bookings.create"] .perm-needs-view');
  await expect(warning, 'an existing mismatch should be flagged on load').toBeVisible();
  await warning.locator('.fix-view').click();
  await expect(view, 'the one-click fix should switch viewing on').toBeChecked();
  await expect(warning, 'the warning should clear once viewing is on').toBeHidden();

  // A plain click, NOT uncheck(): uncheck() retries until the box is
  // unchecked, which fights the guard that re-checks it and makes the two
  // race. One user-like click, then look at the result.
  let warned = '';
  page.once('dialog', (d) => { warned = d.message(); d.accept(); });
  await view.click();
  await page.waitForTimeout(400);
  note(`90-permissions: view-off guard said = ${warned}`);
  expect(warned, 'the guard should explain why viewing stays on')
    .toContain('Viewing has to stay on');
  await expect(view, 'viewing must stay on').toBeChecked();
  await shot(page, '90-permissions-03-view-locked-on');
});

test('create-and-approve asks for confirmation before saving', async ({ page }) => {
  await open(page);
  for (const code of ['expenses.view', 'expenses.manage', 'expenses.approve']) {
    const box = page.locator(`#cap_${code.replace('.', '\\.')}`);
    if (!(await box.isChecked())) await box.check();
  }
  await shot(page, '90-permissions-04-maker-checker-set');

  let asked = '';
  page.once('dialog', (d) => { asked = d.message(); d.dismiss(); });
  await page.click('#saveBtn');
  await page.waitForTimeout(600);
  note(`90-permissions: maker-checker confirm = ${asked}`);
  expect(asked).toContain('create and approve');
  expect(asked).toContain('expenses');
});

test('both payment switches show reassurance, not a warning', async ({ page }) => {
  await open(page);
  for (const code of ['payments.view', 'payments.create', 'payments.verify']) {
    const box = page.locator(`#cap_${code.replace('.', '\\.')}`);
    if (!(await box.isChecked())) await box.check();
  }
  await expect(page.locator('#paymentPairNote')).toBeVisible();
  const note_ = await page.locator('#paymentPairText').innerText();
  note(`90-permissions: payment pair note = ${note_}`);
  expect(note_).toContain('already stops');
  await shot(page, '90-permissions-05-payment-pair-note');
});

test('leaving with unsaved changes warns', async ({ page }) => {
  await open(page);
  await page.locator('#cap_ai\\.insights').click();
  await expect(page.locator('#unsavedBadge')).toBeVisible();

  let asked = '';
  page.once('dialog', (d) => { asked = d.message(); d.accept(); });
  await page.click('#cancelBtn');
  await page.waitForTimeout(400);
  note(`90-permissions: cancel warning = ${asked}`);
  expect(asked).toContain('unsaved permission changes');
  await shot(page, '90-permissions-06-unsaved-warning');
});

test('reset explains what it will do', async ({ page }) => {
  await open(page);
  let asked = '';
  page.once('dialog', (d) => { asked = d.message(); d.dismiss(); });
  await page.click('#resetBtn');
  await page.waitForTimeout(400);
  note(`90-permissions: reset warning = ${asked}`);
  expect(asked).toContain('standard setup for their role');
  expect(asked).not.toContain('Sales');
});
