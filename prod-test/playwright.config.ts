import { defineConfig, devices } from '@playwright/test';

/**
 * Production acceptance suite — runs HEADED against https://samanabuilders.com.
 *
 * Deliberately separate from the root `playwright.config.ts`, which points at a
 * local dev server, seeds fixtures and deletes them again. Nothing here deletes
 * anything: production's ledger is append-only (`Voucher.delete()` raises), so a
 * cleanup phase would fail half-way and leave the data in a worse state than
 * leaving it alone. The owner will dump the database before client handover.
 *
 * Serial, single worker, on purpose. The specs build on each other — customers
 * feed bookings, bookings feed payments — and every spec authenticates as the
 * same `superadmin`, so parallel workers would contend over one server-side
 * session. That contention is what made the bookings suite look flaky before.
 *
 * `channel: 'chrome'` because the Playwright browser CDN is blocked on this
 * network; the system Chrome needs no download.
 */
export default defineConfig({
  testDir: './specs',
  // Artifacts land beside the repo so the owner can open them directly.
  outputDir: '../prod-test-artifacts/_playwright',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  // A slow, visible run: the point is to be watched and screenshotted.
  timeout: 180_000,
  expect: { timeout: 20_000 },
  reporter: [
    ['list'],
    ['html', { outputFolder: '../prod-test-artifacts/report', open: 'never' }],
    ['json', { outputFile: '../prod-test-artifacts/results.json' }],
  ],
  use: {
    baseURL: 'https://samanabuilders.com',
    headless: false,
    viewport: { width: 1600, height: 1000 },
    actionTimeout: 30_000,
    navigationTimeout: 60_000,
    trace: 'retain-on-failure',
    video: 'off',
    // Every test screenshots deliberately via `shot()`; this catches the rest.
    screenshot: 'only-on-failure',
    acceptDownloads: true,
    ...devices['Desktop Chrome'],
    channel: 'chrome',
    launchOptions: { slowMo: 150 },
  },
  projects: [{ name: 'production', use: {} }],
});
