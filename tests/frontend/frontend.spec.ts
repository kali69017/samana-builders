import { test, expect, Browser } from '@playwright/test';
import { loginViaUi, loginViaApi } from '../helpers/auth';
import * as fs from 'fs';
import * as path from 'path';

/**
 * Frontend layer suite — templates / static JS / forms / cross-cutting UI risks.
 * Source of truth: specs/frontend.md + docs/qa/findings-confirmed.md.
 *
 * Storage state files are produced by the `setup` project (tests/setup/auth.setup.ts).
 * Public (anonymous) pages override with an empty storage state.
 *
 * RED tests (confirmed defects) assert the CORRECT behaviour and therefore FAIL on the
 * buggy app. They are NOT `fixme` and must stay red (see tests/CONVENTIONS.md).
 */
const ANON = { cookies: [], origins: [] } as const;

// --- source readers (for the static/template/JS scenarios) -----------------
// The suite is executed both from the canonical `tests/` tree and from per-instance
// copies under `pw/NN/tests/`, so a fixed `../..` hop lands in the wrong place.
// Walk up until the directory that actually holds `manage.py` (the repo root) is found.
function findRepoRoot(start: string): string {
  let dir = start;
  for (let i = 0; i < 10; i++) {
    if (fs.existsSync(path.join(dir, 'manage.py'))) return dir;
    const parent = path.dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  throw new Error(`Could not locate repo root (manage.py) upwards from ${start}`);
}
const ROOT = findRepoRoot(__dirname);
function readSource(rel: string): string {
  return fs.readFileSync(path.join(ROOT, rel), 'utf8');
}
function readTemplates(): string[] {
  const dir = path.join(ROOT, 'templates');
  const out: string[] = [];
  const walk = (d: string) => {
    for (const e of fs.readdirSync(d, { withFileTypes: true })) {
      const full = path.join(d, e.name);
      if (e.isDirectory()) walk(full);
      else if (e.name.endsWith('.html')) out.push(fs.readFileSync(full, 'utf8'));
    }
  };
  walk(dir);
  return out;
}

const XSS_PAYLOAD = '<img src=x onerror=window.__xss=1>';

// ============================================================================
// FE-HP — happy path
// ============================================================================
test.describe('FE-HP', () => {
  test.describe('public', () => {
    test.use({ storageState: ANON });

    test('FE-HP-01 — Login page renders', async ({ page }) => {
      const errors: string[] = [];
      page.on('pageerror', (e) => errors.push(e.message));

      await page.goto('/login/');
      const form = page.locator('form[method="post"]');
      await expect(form).toHaveAttribute('action', '/login/');
      await expect(form.locator('input[name="csrfmiddlewaretoken"]')).toHaveCount(1);

      const username = page.getByLabel('Username');
      await expect(username).toBeVisible();
      await expect(username).toHaveAttribute('autocomplete', 'username');
      const password = page.getByLabel('Password');
      await expect(password).toBeVisible();
      await expect(password).toHaveAttribute('autocomplete', 'current-password');

      await expect(page.getByRole('link', { name: /Forgot Password/ })).toBeVisible();
      expect(errors).toEqual([]);
    });

    test('FE-HP-02 — Login submits and lands on the right home', async ({ page }) => {
      // Staff land on /dashboard/
      await loginViaUi(page, 'admin');
      await page.context().clearCookies();

      // Customer lands on /portal/
      await loginViaUi(page, 'customer');
      await page.context().clearCookies();

      // Invalid credentials re-render /login/ with the error, no redirect
      await page.goto('/login/');
      await page.getByLabel('Username').fill('nonexistent-qa-user');
      await page.getByLabel('Password').fill('wrong-password');
      await page.getByRole('button', { name: 'Sign In' }).click();
      await expect(page).toHaveURL(/\/login\//);
      await expect(page.getByText(/Invalid username or password/).first()).toBeVisible();
    });

    test('FE-HP-05 — Corporate home renders (hero, projects, lead form, contact)', async ({ page }) => {
      // The corporate site is now the Webflow build rendered by
      // `core/views.py::corporate_home_view` -> `templates/corporate/lp_index.html`
      // (the old hand-written `corporate/home.html` markup — .hero-title, .project-card,
      // #testimonials, the maps iframe — is no longer served). Assert the content that
      // page actually has to render.
      await page.goto('/');
      await expect(page.locator('h1')).toContainText('Building Trust');

      // the navigable sections of the marketing page
      for (const id of ['home', 'about', 'vision', 'projects', 'contact']) {
        await expect(page.locator(`#${id}`)).toHaveCount(1);
      }
      // project imagery carries alt text
      expect(await page.locator('img[alt]:not([alt=""])').count()).toBeGreaterThan(0);

      // contact / lead form
      const form = page.locator('#contact form');
      await expect(form).toBeVisible();
      await expect(form).toHaveAttribute('action', '/lead/submit/');
      await expect(form).toHaveAttribute('method', /post/i);
      await expect(form.locator('input[name="csrfmiddlewaretoken"]')).toHaveCount(1);
      await expect(form.locator('input[name="name"]')).toBeVisible();
      await expect(form.locator('input[name="email"]')).toBeVisible();
      await expect(form.locator('input[name="phone"]')).toBeVisible();
      await expect(form.locator('select[name="interest"]')).toBeVisible();
      await expect(form.locator('textarea[name="message"]')).toBeVisible();
      await expect(form.getByRole('button', { name: 'Send Message' })).toHaveCount(1);
    });

    test('FE-HP-06 — Corporate lead form submits → creates a Lead', async ({ page, request }) => {
      const token = await loginViaApi(request, 'admin');
      const ts = Date.now();
      const name = `QA-Lead-${ts}`;
      const email = `qa-lead-${ts}@example.com`;

      await page.goto('/');
      const form = page.locator('#contact form');
      await form.locator('input[name="name"]').fill(name);
      await form.locator('input[name="email"]').fill(email);
      await form.locator('input[name="phone"]').fill('03001234567');
      // the Webflow form's option values are capitalised ('Residential', not 'residential')
      await form.locator('select[name="interest"]').selectOption('Residential');
      await form.locator('textarea[name="message"]').fill('QA enquiry');
      await form.locator('button[type="submit"]').click();

      // redirects back to the corporate home (no 403 — CSRF present)
      await expect(page).toHaveURL(/\/$/);

      // verify the Lead row was created (source=strip)
      const res = await request.get('/api/leads/');
      expect(res.ok()).toBeTruthy();
      const body = await res.json();
      const leads = Array.isArray(body) ? body : (body.results || []);
      const created = leads.find((l: any) => l.email === email);
      expect(created).toBeTruthy();
      // `lead_submit_view` reads the source from a `lead_type` POST field; the Webflow
      // contact form does not post one, so it falls back to 'hero'.
      expect(created.source).toBe('hero');

      // cleanup (data isolation)
      if (created && created.id) {
        await request.delete(`/api/leads/${created.id}/`, { headers: { 'X-CSRFToken': token } });
      }
    });
  });

  test.describe('staff', () => {
    test.beforeEach(async ({ page }) => { await loginViaApi(page.request, 'admin'); });

    test('FE-HP-03 — ERP base layout + sidebar nav render for staff', async ({ page }) => {
      const errors: string[] = [];
      page.on('pageerror', (e) => errors.push(e.message));

      await page.goto('/dashboard/');
      await expect(page.locator('.topbar')).toBeVisible();
      await expect(page.locator('.sidebar')).toBeVisible();
      await expect(page.locator('.main-content')).toBeVisible();
      await expect(page.locator('a.nav-link.active')).toContainText('Dashboard');

      // erp.js loaded with versioned query; Chart.js 4.4.7 script tag present
      // erp.js must be cache-busted; the version number itself is bumped on every
      // static-asset change, so pin the mechanism, not the current value.
      const erpSrc = await page.locator('script[src*="erp.js"]').getAttribute('src');
      expect(erpSrc).toMatch(/erp\.js\?v=\d+/);
      await expect(page.locator('script[src*="chart.js@4.4.7"]')).toHaveCount(1);

      // click through sidebar links (no 404)
      for (const name of ['Customers', 'Properties', 'Bookings']) {
        await page.getByRole('link', { name, exact: true }).first().click();
        await expect(page.locator('.main-content')).toBeVisible();
      }
      expect(errors).toEqual([]);
    });

    test('FE-HP-04 — Sidebar role gating matches server flags', async ({ browser, baseURL }) => {
      // baseURL comes from the running config (each parallel instance has its own port);
      // each context logs in for itself rather than reusing the shared storage-state files.
      const BASE = baseURL as string;

      // ---- sales: no Payments/Finance/Expenses/Reports/Manage Users/notification bell
      const salesCtx = await browser.newContext({ baseURL: BASE, storageState: ANON });
      const salesPage = await salesCtx.newPage();
      await loginViaUi(salesPage, 'sales');
      await salesPage.goto('/dashboard/');
      const salesSidebar = salesPage.locator('.sidebar');
      for (const name of ['Payments', 'Expenses', 'Financial Reports', 'Manage Users', 'DB Backup']) {
        await expect(salesSidebar.getByRole('link', { name, exact: true })).toHaveCount(0);
      }
      await expect(salesPage.locator('a[title="Notifications"]')).toHaveCount(0);
      // hitting a hidden URL directly redirects to the dashboard
      await salesPage.goto('/payments/');
      await expect(salesPage).toHaveURL(/\/dashboard\//);
      await salesCtx.close();

      // ---- accounts: sees Payments/Refunds/Ledger/Reports, but no Manage Users/DB Backup
      const accountsCtx = await browser.newContext({ baseURL: BASE, storageState: ANON });
      const accountsPage = await accountsCtx.newPage();
      await loginViaUi(accountsPage, 'accounts');
      await accountsPage.goto('/dashboard/');
      const accountsSidebar = accountsPage.locator('.sidebar');
      for (const name of ['Payments', 'Refunds', 'Ledger', 'Financial Reports']) {
        await expect(accountsSidebar.getByRole('link', { name, exact: true })).toHaveCount(1);
      }
      for (const name of ['Manage Users', 'DB Backup']) {
        await expect(accountsSidebar.getByRole('link', { name, exact: true })).toHaveCount(0);
      }
      await accountsCtx.close();
    });

    test('FE-HP-07 — Money renders consistently within a single page', async ({ page }) => {
      await page.goto('/reports/financial/');
      const amounts = await page.evaluate(() => {
        const out: string[] = [];
        document.querySelectorAll('.stat-value, .card-body span, table tbody td').forEach((el) => {
          const t = (el as HTMLElement).textContent?.trim() || '';
          if (/^Rs\./.test(t)) out.push(t);
        });
        return out;
      });
      expect(amounts.length).toBeGreaterThan(0);
      // same pattern everywhere: 'Rs. ' prefix + whole PKR (no decimals), comma grouping only.
      // A leading '-' is legitimate (net profit can be negative) and is still the same format.
      for (const a of amounts) {
        expect(a).toMatch(/^Rs\. -?\d[\d,]*$/);
      }
    });
  });

  test.describe('customer portal', () => {
    test.beforeEach(async ({ page }) => { await loginViaApi(page.request, 'customer'); });

    test('FE-HP-08 — /portal/ is the Django template, not the orphaned React build', async ({ page }) => {
      await page.goto('/portal/');
      await expect(page.locator('.portal-wrap')).toBeVisible();
      await expect(page.locator('.welcome-card')).toBeVisible();
      // Django shell (base.html topbar) is present
      await expect(page.locator('.topbar')).toBeVisible();

      const scripts = await page.locator('script[src]').evaluateAll((els) =>
        els.map((e) => (e as HTMLScriptElement).getAttribute('src') || ''),
      );
      // no React mount / dist bundle
      expect(scripts.some((s) => /assets\/index-|frontend\/dist/.test(s))).toBe(false);
      await expect(page.locator('#root')).toHaveCount(0);
      // erp.js is the loaded JS
      expect(scripts.some((s) => /erp\.js/.test(s))).toBe(true);
    });
  });
});

// ============================================================================
// FE-EC — edge / boundary
// ============================================================================
test.describe('FE-EC', () => {
  test('FE-EC-01 — Money formatting fragmentation across pages', async () => {
    // Record the distinct formatting approaches that coexist in the codebase.
    const propertiesHtml = readSource('templates/properties.html');
    const financialHtml = readSource('templates/financial_reports.html');
    const receiptHtml = readSource('templates/receipt_detail.html');
    const erpJs = readSource('static/js/erp.js');

    expect(propertiesHtml).toContain('|money'); // comma, whole
    expect(financialHtml).toContain('floatformat:0|intcomma'); // comma, whole
    expect(receiptHtml).toContain('floatformat:0'); // NO comma
    expect(erpJs).toContain('toLocaleString'); // browser-locale grouping
    expect(erpJs).toContain("toLocaleString('en-IN')"); // Indian grouping
    // => the same amount is rendered differently depending on page (baseline).
  });

  test('FE-EC-02 — Paisa precision dropped silently', async () => {
    const moneyPy = readSource('properties/templatetags/property_tags.py');
    const receiptHtml = readSource('templates/receipt_detail.html');

    // money filter defaults to decimals=0 → 1,500,000.50 renders as 1,500,000
    expect(moneyPy).toContain('def money(value, decimals=0)');
    expect(moneyPy).toContain("f'{num:,.0f}'");
    // receipt uses floatformat:0 → drops paisa too
    expect(receiptHtml).toContain('floatformat:0');
    // => DB stores 2 decimals, but the UI silently rounds .50 away.
  });

  test('FE-EC-03 — JS toLocaleString grouping follows browser locale', async () => {
    const erpJs = readSource('static/js/erp.js');
    // counter uses toLocaleString() with no locale → follows the browser locale
    expect(erpJs).toContain('toLocaleString()');
    // formatCurrency hard-codes 'en-IN' → grouping inconsistent inside the same product
    expect(erpJs).toContain("toLocaleString('en-IN')");
  });

  test('FE-EC-04 — hr/leaves.html approve/reject action forms are correctly wired', async () => {
    const leavesHtml = readSource('templates/hr/leaves.html');
    // two DISTINCT inline forms: approve vs reject, both posting to hr_leave_approve
    const approveCount = (leavesHtml.match(/value="approve"/g) || []).length;
    const rejectCount = (leavesHtml.match(/value="reject"/g) || []).length;
    expect(approveCount).toBe(1);
    expect(rejectCount).toBe(1);
    expect(leavesHtml).toContain('hr_leave_approve');
  });

  test.describe('staff forms', () => {
    test.beforeEach(async ({ page }) => { await loginViaApi(page.request, 'admin'); });

    test('FE-EC-05 — Double-submit is blocked: submit button goes .loading AND disabled', async ({ page }) => {
      await page.goto('/properties/plot/create/');
      const btn = page.locator('form button[type="submit"]').first();
      await expect(btn).toBeVisible();

      // Prevent actual navigation so we can observe the post-submit button state.
      await page.evaluate(() => {
        const form = document.querySelector('form');
        form?.addEventListener('submit', (e) => e.preventDefault());
      });

      await btn.click();
      // erp.js adds the .loading spinner class (templates/plot_form.html then disables the
      // button, so the page is NOT double-submittable — this used to be a confirmed defect
      // and is now fixed; the assertion guards against it regressing).
      await expect(btn).toHaveClass(/loading/);
      await expect(btn).toBeDisabled();
    });

    test('FE-EC-08 — Stale session: no 401/403 redirect handling on AI fetch', async ({ page }) => {
      await page.route((url) => url.pathname.startsWith('/api/ai/insights'), (route) =>
        route.fulfill({ status: 403, json: { ok: false, error: 'Forbidden' } }),
      );
      await page.goto('/ai/insights/');
      await page.getByRole('button', { name: /Generate Insights/ }).click();

      // The 403 is surfaced inline as an error; the user is NOT redirected to /login/.
      await expect(page.locator('#insightsBox')).toContainText('AI error');
      await expect(page).toHaveURL(/ai\/insights/);
    });

    test('FE-EC-09 — Print CSS hides entry/confirm forms', async () => {
      const erpCss = readSource('static/css/erp.css');
      expect(erpCss).toContain('@media print');
      expect(erpCss).toMatch(/form\s*\{\s*display:\s*none/);
    });
  });

  test.describe('login form', () => {
    test.use({ storageState: ANON });

    test('FE-EC-06 — novalidate disables browser validation (whitespace-only required field)', async ({ page }) => {
      await page.goto('/login/');
      const form = page.locator('form[method="post"]');
      await expect(form).toHaveAttribute('novalidate', '');

      // whitespace-only username + empty password still submit (novalidate bypasses client check)
      await page.locator('#id_username').fill('   ');
      await page.locator('#id_password').fill('');
      await page.getByRole('button', { name: 'Sign In' }).click();
      // server-side validation rejects and re-renders /login/ with the error
      await expect(page).toHaveURL(/\/login\//);
      await expect(page.getByText(/Invalid username or password/).first()).toBeVisible();
    });

    test('FE-EC-07 — Floating-label state on whitespace-only value', async ({ page }) => {
      await page.goto('/login/');
      await page.locator('#id_username').fill('   ');
      await page.locator('#id_username').blur();

      // syncFloatingLabels keys off value.trim() !== '' → whitespace counts as EMPTY
      const filled = await page.evaluate(() =>
        document.querySelector('.floating-group')?.classList.contains('filled'),
      );
      expect(filled).toBe(false);
      // ...but the CSS :not(:placeholder-shown) rule still floats the label (has content)
      const placeholderShown = await page.evaluate(() =>
        (document.querySelector('#id_username') as HTMLInputElement)?.matches(':placeholder-shown'),
      );
      expect(placeholderShown).toBe(false);
      // => label looks "filled" while the JS state + server `required` disagree.
    });
  });
});

// ============================================================================
// FE-SEC — negative & security
// ============================================================================
test.describe('FE-SEC', () => {
  test.describe('staff', () => {
    test.beforeEach(async ({ page }) => { await loginViaApi(page.request, 'admin'); });

    test('FE-SEC-01 — [HIGH] Stored XSS via AI insights preview (innerHTML)', async ({ page }) => {
      // Stub the LLM endpoint so no live model is needed (deterministic repro).
      await page.route((url) => url.pathname.startsWith('/api/ai/insights'), (route) =>
        route.fulfill({ json: { ok: true, result: XSS_PAYLOAD } }),
      );
      await page.goto('/ai/insights/');
      await page.evaluate(() => {
        (window as any).__xss = undefined;
      });
      await page.getByRole('button', { name: /Generate Insights/ }).click();
      await expect(page.locator('#historyList .history-item').first()).toBeVisible();

      // CORRECT behaviour: the history container renders the preview as TEXT.
      // CONFIRMED BUG: docs/qa/findings-confirmed.md F7 — innerHTML sink injects a live <img>.
      expect(await page.locator('#historyList .history-item img').count()).toBe(0); // RED (deterministic)
      await page.waitForFunction(() => (window as any).__xss === 1, undefined, { timeout: 3000 }).catch(() => {});
      expect(await page.evaluate(() => (window as any).__xss)).toBeUndefined(); // RED: will be 1
    });

    test('FE-SEC-02 — Partial-escape XSS in AI HR chat echo (insertAdjacentHTML)', async ({ page }) => {
      await page.route((url) => url.pathname.startsWith('/api/ai/hr/assistant'), (route) =>
        route.fulfill({ json: { ok: true, result: 'safe text' } }),
      );
      await page.goto('/ai/hr/');
      await page.evaluate(() => {
        (window as any).__xss = undefined;
      });
      // The entity-encoded form bypasses the `<`-only escape (the & decodes back to <).
      const payload = '&lt;img src=x onerror=window.__xss=1&gt;';
      await page.locator('#hrChatInput').fill(payload);
      await page.locator('#hrChatInput').press('Enter');
      await expect(page.locator('#hrChat .msg.user')).toHaveCount(1);

      // CORRECT behaviour: the user message is echoed as text.
      // CONFIRMED BUG: docs/qa/findings-confirmed.md F7 — partial escape lets <img> through.
      expect(await page.locator('#hrChat .msg.user img').count()).toBe(0); // RED (deterministic)
      await page.waitForFunction(() => (window as any).__xss === 1, undefined, { timeout: 3000 }).catch(() => {});
      expect(await page.evaluate(() => (window as any).__xss)).toBeUndefined(); // RED: will be 1
    });

    test('FE-SEC-03 — financial_reports.html |safe Python-repr chart data (static note)', async ({ page }) => {
      await page.goto('/reports/financial/');
      await expect(page.locator('#revenue-chart')).toBeVisible();
      // monthly_chart_data is injected via |safe as a Python repr (single-quoted), not JSON.
      const html = await page.content();
      expect(html).toContain('const chartData = ');
    });

    test('FE-SEC-04 — base.html window.SAMANA_THEME interpolation is a valid choice today', async ({ page }) => {
      await page.goto('/dashboard/');
      const theme = await page.evaluate(() => (window as any).SAMANA_THEME);
      const valid = ['professional-blue', 'modern-green', 'elegant-dark', 'warm-earth', 'minimalist-purple'];
      expect(valid).toContain(theme);
      const dataTheme = await page.evaluate(() => document.documentElement.getAttribute('data-theme'));
      expect(dataTheme).toBe(theme);
      // source-level: the interpolation lacks |escapejs — latent (free-text theme would break out)
    });

    test('FE-SEC-05 — erp.js showToast/showConfirm build innerHTML from message (latent)', async ({ page }) => {
      await page.goto('/dashboard/');
      await page.evaluate(() => {
        (window as any).__xss = undefined;
      });
      await page.evaluate(() => {
        (window as any).showToast('<img src=x onerror=window.__xss=1>');
      });
      // current behaviour: the helper interpolates into innerHTML unescaped (latent; callers pass fixed strings).
      // `img onerror` fires asynchronously after the failed load, so wait for it rather
      // than reading the flag in the same tick.
      await expect(page.locator('#toastContainer img')).toHaveCount(1);
      await page.waitForFunction(() => (window as any).__xss === 1, undefined, { timeout: 5000 });
      const toastXss = await page.evaluate(() => (window as any).__xss);
      expect(toastXss).toBe(1);

      await page.evaluate(() => {
        (window as any).__xss = undefined;
      });
      await page.evaluate(() => {
        (window as any).showConfirm('<img src=x onerror=window.__xss=1>', () => {});
      });
      await page.waitForFunction(() => (window as any).__xss === 1, undefined, { timeout: 5000 });
      const confirmXss = await page.evaluate(() => (window as any).__xss);
      expect(confirmXss).toBe(1);
    });

    test('FE-SEC-08 — List/detail pages render the XSS payload escaped (positive control)', async ({ page, request }) => {
      const token = await loginViaApi(request, 'admin');
      const ts = Date.now();
      const createRes = await request.post('/api/customers/', {
        data: {
          first_name: XSS_PAYLOAD,
          last_name: 'QA-XSS',
          email: `qa-xss-${ts}@example.com`,
          phone: '03001234567',
          // CustomerSerializer requires a (unique) CNIC
          cnic: `42101-${String(ts).slice(-7)}-${String(ts).slice(-1)}`,
        },
        headers: { 'X-CSRFToken': token },
      });
      expect(createRes.status()).toBe(201);
      const created = await createRes.json();
      // HEALING.md pattern 1: CustomerCreateSerializer returns `customer_id` only — there
      // is no numeric `id` on the create response, so resolve it with a list GET.
      const cnic = created.cnic;
      const list = await (await request.get(`/api/customers/?search=${encodeURIComponent(cnic)}`)).json();
      const rows = Array.isArray(list) ? list : (list.results || []);
      const cid = rows.find((c: any) => c.cnic === cnic).id;
      expect(cid).toBeTruthy();

      try {
        await page.goto('/customers/');
        await page.evaluate(() => {
          (window as any).__xss = undefined;
        });
        expect(await page.locator('img[onerror]').count()).toBe(0);
        expect(await page.evaluate(() => (window as any).__xss)).toBeUndefined();

        await page.goto(`/customers/${cid}/`);
        expect(await page.locator('img[onerror]').count()).toBe(0);
        expect(await page.evaluate(() => (window as any).__xss)).toBeUndefined();
        // the payload renders as escaped text, not markup
        await expect(page.locator('body')).toContainText('img src=x onerror');
      } finally {
        await request.delete(`/api/customers/${cid}/`, { headers: { 'X-CSRFToken': token } });
      }
    });
  });

  test.describe('anonymous', () => {
    test.use({ storageState: ANON });

    test('FE-SEC-06 — Login `next` open-redirect vector', async ({ page, baseURL }) => {
      const BASE = baseURL as string;
      await page.goto('/login/?next=https://evil.com');
      // The hidden next field is present; login_view does not pass an arbitrary `next` through
      // (it renders empty), so there is no markup-injection surface in the hidden field.
      await expect(page.locator('input[name="next"]')).toHaveCount(1);

      await page.getByLabel('Username').fill('admin');
      await page.getByLabel('Password').fill('admin123');
      await page.getByRole('button', { name: 'Sign In' }).click();

      // The server must NOT redirect off-host: it ignores/validates `next`.
      await expect(page).toHaveURL(new RegExp('^' + BASE.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '/'));
      await expect(page).not.toHaveURL(/evil\.com/);
    });
  });

  test.describe('static', () => {
    test('FE-SEC-07 — main.js reads a nonexistent csrf-token meta (orphaned, harmless)', async () => {
      const templates = readTemplates();
      // `static/js/main.js` is the orphaned file. The Webflow marketing build ships its own
      // unrelated bundle at `/static/lp/js/main.js`, which must not count as a reference.
      const refs = templates.filter((t) => t.replace(/\/static\/lp\/js\/main\.js/g, '').includes('main.js'));
      expect(refs).toEqual([]); // no template loads static/js/main.js
      const baseHtml = readSource('templates/base.html');
      expect(baseHtml).not.toContain('meta name="csrf-token"');
    });

    test('FE-SEC-09 — booking_form/payment_form latent innerHTML sinks', async () => {
      const paymentHtml = readSource('templates/payment_form.html');
      const bookingHtml = readSource('templates/booking_form.html');
      // good pattern: customer/project/plot strings use |escapejs
      expect(paymentHtml).toContain('|escapejs');
      // latent sinks (fed only by server enum/numbers / hardcoded config today)
      expect(paymentHtml).toContain('planInfo.innerHTML');
      expect(paymentHtml).toContain('function handleDrop');
      expect(bookingHtml).toContain('templateInfo.innerHTML');
    });

    test('FE-SEC-10 — Every POST form carries csrf_token (regression)', async () => {
      const templates = readTemplates();
      const postForms = templates.filter((t) => /<form[^>]*method\s*=\s*["']post["']/i.test(t));
      expect(postForms.length).toBeGreaterThan(0);
      for (const t of postForms) {
        expect(t).toContain('csrf_token');
      }
    });

    test('FE-SEC-11 — No receipt template leaks the amount into a wa.me share URL', async () => {
      // The receipt page used to offer a "share on WhatsApp" link that put the receipt
      // number and the paid amount into a wa.me/?text= query string (i.e. into a
      // third-party URL and the browser history). That share control has since been
      // removed; this guards against it coming back.
      const receiptHtml = readSource('templates/receipt_detail.html');
      expect(receiptHtml).toContain('receipt.receipt_number');
      expect(receiptHtml).not.toContain('wa.me');
      expect(readTemplates().filter((t) => t.includes('wa.me/?text='))).toEqual([]);
    });
  });
});

// ============================================================================
// FE-A11Y — accessibility (WCAG 2.2)
// ============================================================================
test.describe('FE-A11Y', () => {
  test.describe('public', () => {
    test.use({ storageState: ANON });

    test('FE-A11Y-01 — Corporate lead form inputs have no <label>', async ({ page }) => {
      await page.goto('/');
      // The hidden CSRF input is not a user-facing control and needs no label.
      const controls = page.locator(
        '#contact form input:not([type="hidden"]), #contact form select, #contact form textarea',
      );
      const controlCount = await controls.count();
      expect(controlCount).toBeGreaterThan(0);
      // CORRECT behaviour: every visible form control resolves to a non-empty accessible
      // name (the Webflow build wraps each control in a <label> carrying its text).
      const unnamed = await page.evaluate(() => {
        const sels = Array.from(
          document.querySelectorAll(
            '#contact form input:not([type="hidden"]), #contact form select, #contact form textarea',
          ),
        );
        return sels
          .filter((el) => {
            const aria = el.getAttribute('aria-label');
            if (aria && aria.trim()) return false;
            const id = el.id;
            if (id && document.querySelector(`label[for="${id}"]`)) return false;
            const wrapping = el.closest('label');
            if (wrapping && (wrapping.textContent || '').trim()) return false;
            return true;
          })
          .map((el) => el.getAttribute('name') || el.tagName);
      });
      expect(unnamed).toEqual([]);
    });

    test('FE-A11Y-06 — Corporate mobile menu: no Escape-to-close / focus management', async ({ page }) => {
      await page.setViewportSize({ width: 390, height: 844 });
      await page.goto('/');
      // The Webflow marketing build renders the mobile menu trigger as
      // `.g_nav_menu_button` (the old `#hamburger` id is gone).
      const hamburger = page.locator('.g_nav_menu_button').first();
      await expect(hamburger).toBeVisible();
      await hamburger.click();
      await expect(hamburger).toHaveAttribute('aria-expanded', 'true'); // RED: no expanded state at all
      await page.keyboard.press('Escape');
      // CORRECT behaviour: Escape closes the menu.
      await expect(hamburger).toHaveAttribute('aria-expanded', 'false'); // RED
    });
  });

  test.describe('staff', () => {
    test.beforeEach(async ({ page }) => { await loginViaApi(page.request, 'admin'); });

    test('FE-A11Y-02 — base_form.html select and file labels have no `for`', async ({ page }) => {
      await page.goto('/properties/plot/create/');
      const selects = page.locator('form select');
      await expect(selects.first()).toBeVisible();
      // CORRECT behaviour: every select has a for-associated label.
      const allLabeled = await page.evaluate(() => {
        const sels = Array.from(document.querySelectorAll('form select'));
        return sels.every((s) => s.id && document.querySelector(`label[for="${s.id}"]`));
      });
      expect(allLabeled).toBe(true); // RED: base_form select branch renders <label> without `for`
    });

    test('FE-A11Y-03 — Confirm dialogs lack role=dialog / aria-modal / focus trap / Escape', async ({ page }) => {
      await page.goto('/dashboard/');
      await page.evaluate(() => {
        (window as any).showConfirm('Delete this item?', () => {});
      });
      const modal = page.locator('.modal-overlay .modal');
      await expect(modal).toBeVisible();
      // CORRECT behaviour: dialog semantics + focus management.
      await expect(modal).toHaveAttribute('role', 'dialog'); // RED
      await expect(modal).toHaveAttribute('aria-modal', 'true'); // RED
      await page.keyboard.press('Escape');
      await expect(page.locator('.modal-overlay')).toHaveCount(0); // RED: no Escape handler
    });

    test('FE-A11Y-04 — Sortable <th> not keyboard-focusable, no aria-sort', async ({ page }) => {
      await page.goto('/reports/financial/');
      const th = page.locator('table.sortable thead th').first();
      await expect(th).toBeVisible();
      // CORRECT behaviour: sortable header is keyboard-focusable + announces sort state.
      expect(await th.getAttribute('tabindex')).not.toBeNull(); // RED
      expect(await th.getAttribute('aria-sort')).not.toBeNull(); // RED
    });

    test('FE-A11Y-05 — User-menu trigger and theme buttons lack state ARIA', async ({ page }) => {
      await page.goto('/profile/');
      const trigger = page.locator('.user-menu-trigger');
      await expect(trigger).toBeVisible();
      // CORRECT behaviour: the trigger exposes its expanded state.
      await expect(trigger).toHaveAttribute('aria-expanded', 'false'); // RED

      const themeOption = page.locator('.theme-option').first();
      await expect(themeOption).toBeVisible();
      // CORRECT behaviour: the selected theme is conveyed to assistive tech.
      expect(await themeOption.getAttribute('aria-pressed')).not.toBeNull(); // RED
    });

    test('FE-A11Y-07 — Inline onclick icon buttons expose accessible names (spot-check)', async ({ page }) => {
      await page.goto('/dashboard/');
      // hamburger exposes a name via aria-label
      await expect(page.locator('.menu-toggle')).toHaveAttribute('aria-label', 'Toggle menu');
      // notification bell (admin has can_audit) exposes a name via title
      await expect(page.locator('a[title="Notifications"]')).toHaveAttribute('title', 'Notifications');
    });
  });
});
