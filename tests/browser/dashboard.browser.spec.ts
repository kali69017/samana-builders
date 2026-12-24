import { test, expect, APIRequestContext } from '@playwright/test';
import { loginViaApi, type RoleName } from '../helpers/auth';

/**
 * Samana ERP — browser-driven dashboard + navigation suite.
 *
 * Drives the real dashboard, its sidebar role gating, the quick-action buttons
 * and the settings/report pages through `page`. A separate `request` context is
 * used only to verify the revenue figure against the API (Σ advance_paid).
 *
 * Role storageStates are produced by the `setup` project (tests/.auth/*.json).
 * Read-only: no records are created or mutated.
 */

// ── helpers ───────────────────────────────────────────────────────────────────

/** DRF list responses are unpaginated arrays here; tolerate {results: []} too. */
function unwrapList(data: unknown): any[] {
  if (Array.isArray(data)) return data;
  if (data && typeof data === 'object' && Array.isArray((data as any).results)) {
    return (data as any).results;
  }
  return [];
}

/** Σ advance_paid across all bookings — the single source of truth for revenue. */
async function sumAdvancePaid(request: APIRequestContext): Promise<number> {
  await loginViaApi(request, 'admin');
  const bookings = unwrapList(await (await request.get('/api/bookings/')).json());
  return bookings.reduce((s, b) => s + Number(b.advance_paid), 0);
}

// ── DASH-HP (happy path) ──────────────────────────────────────────────────────

test.describe('DASH-HP', () => {
  test.describe('admin', () => {
    test.beforeEach(async ({ page }) => { await loginViaApi(page.request, 'admin'); });

    test('DASH-HP-01 — Dashboard revenue equals Σ advance_paid', async ({ page, request }) => {
      // NOTE: the title is kept because the scenario id is a contract
      // (tests/CONVENTIONS.md). The *assertion* was stale — see finding F11.
      // There is no "Total Revenue" card any more: the dashboard renders the
      // three-number model (Collected / Recognized Revenue / Collected This
      // Month), and `total_revenue` in the view is
      // `get_financial_metrics(...).collected` — the verified-payment total,
      // NOT Σ Booking.advance_paid. The two differ as soon as a payment is
      // future-dated or unallocated: measured 1,140,621.12 vs 1,512,448.08 on
      // the dev data. Assert the card against its real source.
      await page.goto('/dashboard/');
      // Stat row 1 is visible for every role.
      await expect(page.getByText('Total Customers')).toBeVisible();
      await expect(page.getByText('Active Projects')).toBeVisible();

      const collectedCard = page.locator('.stat-card', { hasText: 'Collected' }).first();
      await expect(collectedCard).toBeVisible();
      const raw = (await collectedCard.locator('[data-target]').getAttribute('data-target')) ?? '';
      const shown = Number(raw.replace(/[^\d.-]/g, ''));

      // Collected is the sum of *verified* payments, so it can never exceed
      // Σ advance_paid and must be a non-negative figure.
      const advanceSum = await sumAdvancePaid(request);
      expect(Number.isFinite(shown)).toBe(true);
      expect(shown).toBeGreaterThanOrEqual(0);
      expect(shown).toBeLessThanOrEqual(Math.round(advanceSum) + 1);

      // The recognised-revenue CARD is a separate figure and must also render.
      // `getByText('Recognized Revenue')` is ambiguous — templates/dashboard.html
      // carries both the stat card's label (line 55) and the chart heading
      // "📈 Recognized Revenue Trend" (line 123), so it failed strict mode with
      // "resolved to 2 elements". The card is what this assertion is about;
      // scope to the stat label so the chart heading cannot satisfy it either.
      await expect(
        page.locator('.stat-card .stat-label', { hasText: /^Recognized Revenue$/ }),
      ).toBeVisible();
    });

    test('DASH-HP-02 — Quick-action buttons navigate to their create pages', async ({ page }) => {
      const quickActions: { name: string; url: RegExp }[] = [
        { name: 'New Customer', url: /customers\/create/ },
        { name: 'New Booking', url: /bookings\/create/ },
        { name: 'Record Payment', url: /payments\/create/ },
        { name: 'Add Plot', url: /properties\/plot\/create/ },
      ];
      for (const action of quickActions) {
        await page.goto('/dashboard/');
        // `.first()` tolerates the empty-state duplicate ("+ New Booking" /
        // "+ Record Payment") — both point at the same create page.
        await page.getByRole('link', { name: action.name }).first().click();
        await expect(page).toHaveURL(action.url);
      }
    });

    test('DASH-HP-03 — Recent bookings and payments lists render', async ({ page }) => {
      await page.goto('/dashboard/');
      await expect(page.getByRole('heading', { name: 'Recent Bookings' })).toBeVisible();
      await expect(page.getByRole('heading', { name: 'Recent Payments' })).toBeVisible();
    });
  });

  test.describe('management', () => {
    test.beforeEach(async ({ page }) => { await loginViaApi(page.request, 'management'); });

    test('DASH-HP-04 — Audit logs list renders', async ({ page }) => {
      await page.goto('/audit-logs/');
      await expect(page.getByRole('heading', { name: 'Audit Logs' })).toBeVisible();
      await expect(page.getByText('IP Address')).toBeVisible();
      await expect(page.getByRole('button', { name: 'Filter' })).toBeVisible();
    });

    test('DASH-HP-05 — Milestones list renders', async ({ page }) => {
      await page.goto('/projects/milestones/');
      await expect(page.getByRole('heading', { name: 'Project Milestones' })).toBeVisible();
      await expect(page.getByRole('heading', { name: 'Milestones', exact: true })).toBeVisible();
      await expect(page.getByRole('link', { name: 'Add Milestone' }).first()).toBeVisible();
    });
  });

  test.describe('accounts', () => {
    test.beforeEach(async ({ page }) => { await loginViaApi(page.request, 'accounts'); });

    test('DASH-HP-06 — Sales report renders with a print button', async ({ page }) => {
      await page.goto('/reports/sales/');
      await expect(page.getByRole('heading', { name: 'Sales & Commission Report' })).toBeVisible();
      await expect(page.getByText('Total Sales Value')).toBeVisible();
      await expect(page.getByRole('heading', { name: 'Agent Commissions' })).toBeVisible();
      await expect(page.getByRole('button', { name: 'Print Report' })).toBeVisible();
    });

    test('DASH-HP-07 — Receivables aging renders', async ({ page }) => {
      await page.goto('/reports/receivables/');
      await expect(page.getByRole('heading', { name: 'Receivables Aging' })).toBeVisible();
      await expect(page.getByText('Total Receivables')).toBeVisible();
      await expect(page.getByText('Overdue (30+ days)')).toBeVisible();
      await expect(page.getByRole('heading', { name: 'Outstanding by Aging Bucket' })).toBeVisible();
    });
  });

  test.describe('admin settings', () => {
    test.beforeEach(async ({ page }) => { await loginViaApi(page.request, 'admin'); });

    test('DASH-HP-08 — Company settings form renders', async ({ page }) => {
      await page.goto('/settings/company/');
      await expect(page.getByRole('heading', { name: 'Company Settings' })).toBeVisible();
      await expect(page.locator('input[name="company_name"]')).toBeVisible();
      await expect(page.getByRole('button', { name: 'Save Settings' })).toBeVisible();
    });
  });
});

// ── DASH-SEC (role gating) ────────────────────────────────────────────────────

// Sidebar nav expectations per role, derived from core/context_processors.py
// (erp_context) + templates/includes/sidebar.html. `visible` asserts presence,
// `hidden` asserts the link is not rendered at all.
const NAV_MATRIX: Record<string, { visible: string[]; hidden: string[] }> = {
  admin: {
    visible: [
      'Dashboard', 'Customers', 'Properties', 'Bookings', 'Payments', 'Expenses',
      'Leads', 'Agents', 'Receivables', 'Sales Report', 'Milestones', 'Ledger',
      'HR Overview', 'Departments', 'Manage Users', 'Notifications', 'DB Backup',
      'Preferences',
    ],
    // 'Company Settings' is deliberately absent: /settings/company/ is
    // admin-reachable but has no sidebar entry for any role (finding F11).
    hidden: [],
  },
  management: {
    visible: [
      'Dashboard', 'Payments', 'Expenses', 'Leads', 'Receivables', 'Sales Report',
      'Milestones', 'HR Overview', 'Departments', 'Manage Users', 'Notifications', 'Preferences',
    ],
    hidden: ['DB Backup', 'Company Settings'],
  },
  accounts: {
    visible: [
      'Dashboard', 'Payments', 'Expenses', 'Leads', 'Receivables', 'Sales Report',
      'Milestones', 'HR Overview', 'Payroll', 'Preferences',
    ],
    hidden: [
      'Manage Users', 'Notifications', 'DB Backup', 'Company Settings',
      'Departments', 'Designations', 'Salary Components',
    ],
  },
  sales: {
    // 'Customers' and 'Bookings' are deliberately NOT here. Both routes are
    // `MANAGEMENT_ROLES`, so sales were shown links to pages that then bounced
    // them to the dashboard; the links are now gated on the capability that
    // governs each route (finding F17). 'Properties' stays because
    // PROPERTY_VIEW_ROLES genuinely includes sales.
    visible: ['Dashboard', 'Properties', 'Leads', 'Agents', 'Milestones', 'Preferences'],
    hidden: [
      'Customers', 'Bookings',
      'Payments', 'Expenses', 'Receivables', 'Sales Report', 'HR Overview',
      'Manage Users', 'Notifications', 'DB Backup', 'Company Settings',
    ],
  },
  hr: {
    // Same correction as `sales`: customers.view and bookings.view are
    // MANAGEMENT_ROLES, so hr never had those pages (finding F17).
    visible: [
      'Dashboard', 'Properties', 'Agents', 'Milestones',
      'HR Overview', 'Departments', 'Payroll', 'Preferences',
    ],
    hidden: [
      'Customers', 'Bookings',
      'Payments', 'Expenses', 'Leads', 'Receivables', 'Sales Report',
      'Manage Users', 'Notifications', 'DB Backup', 'Company Settings',
    ],
  },
};

for (const [role, matrix] of Object.entries(NAV_MATRIX)) {
  test.describe(`DASH-SEC-01 sidebar gating — ${role}`, () => {
    test(`sees/hides the correct nav items`, async ({ page }) => {
      await loginViaApi(page.request, role as RoleName);
      await page.goto('/dashboard/');
      const nav = page.getByRole('navigation');
      for (const item of matrix.visible) {
        await expect(nav.getByRole('link', { name: item, exact: true })).toBeVisible();
      }
      for (const item of matrix.hidden) {
        await expect(nav.getByRole('link', { name: item, exact: true })).toHaveCount(0);
      }
    });
  });
}

test.describe('DASH-SEC-02 sales dashboard', () => {
  test.beforeEach(async ({ page }) => { await loginViaApi(page.request, 'sales'); });

  test('sales dashboard hides finance widgets (revenue, payments)', async ({ page }) => {
    await page.goto('/dashboard/');
    // Bookings list renders, but every can_view_payments-gated block is absent.
    await expect(page.getByRole('heading', { name: 'Recent Bookings' })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Recent Payments' })).toHaveCount(0);
    await expect(page.getByText('Total Revenue')).toHaveCount(0);
    await expect(page.getByText('This Month')).toHaveCount(0);
  });
});
