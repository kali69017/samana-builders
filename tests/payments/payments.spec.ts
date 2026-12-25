import { test, expect, APIRequestContext, request as apiRequest } from '@playwright/test';
import { loginViaApi, ROLES } from '../helpers/auth';
import { countVouchersFor } from '../helpers/ledger';
import { financeAccounts } from '../helpers/accounts';

type Role = keyof typeof ROLES;

// The checker contexts below must reach THIS instance's server, not the default
// one. `baseURL` is a test-scoped option, so capture it in a beforeEach.
let BASE = process.env.PW_BASE_URL ?? 'http://127.0.0.1:8000';
test.beforeEach(async ({ baseURL: configuredBaseURL }) => {
  if (configuredBaseURL) BASE = configuredBaseURL;
});

// Whole file runs serially (one worker) so module-level fixture tracking and the
// single afterAll cleanup are reliable, and money-flow tests can't interleave.
test.describe.configure({ mode: 'serial' });

// ─── Notes ──────────────────────────────────────────────────────────────────────
// - Django's login() rotates the CSRF token (rotate_token). `loginViaApi` returns the
//   pre-login token, so we re-read the fresh csrftoken cookie after every login.
// - DRF endpoints (`/api/...`) accept JSON (`data`) + `X-CSRFToken`; Django template
//   views (`/payments/...`, `/refunds/...`, `/receipts/...`) need urlencoded (`form`).
// - Money is asserted as exact Decimal strings (DRF DecimalField → "300000.00").
// - Several DRF *create* serializers omit `id` (CustomerCreateSerializer,
//   BookingCreateSerializer, PaymentCreateSerializer); helpers resolve the numeric id
//   from the list endpoint (the list serializers DO include `id`).
// - RED scenarios assert the CORRECT behaviour; the app is buggy so they fail.

// ─── CSRF / login helpers ───────────────────────────────────────────────────────
async function readCsrf(request: APIRequestContext): Promise<string> {
  try {
    const state = await request.storageState();
    const c = state.cookies.find((c) => c.name === 'csrftoken');
    return c ? c.value : '';
  } catch {
    return '';
  }
}

async function login(request: APIRequestContext, role: Role): Promise<string> {
  await loginViaApi(request, role);
  return readCsrf(request);
}

// ─── Unique id generation ───────────────────────────────────────────────────────
let uidCounter = 0;
function uniq(): string {
  uidCounter += 1;
  const rnd = Math.floor(Math.random() * 1e6).toString().padStart(6, '0');
  return `${Date.now().toString().slice(-8)}${rnd}${uidCounter}`;
}

// ─── Fixture tracking (for afterAll cleanup) ────────────────────────────────────
const createdCustomers: number[] = [];
const createdProjects: number[] = [];
const createdPlots: number[] = [];
const createdBookings: number[] = [];

// ─── Low-level API helpers ──────────────────────────────────────────────────────
async function mustPost(request: APIRequestContext, token: string, url: string, data: any): Promise<any> {
  const res = await request.post(url, { data, headers: { 'X-CSRFToken': token } });
  if (res.status() >= 400) {
    throw new Error(`${url} -> ${res.status()}: ${await res.text()}`);
  }
  return res.json();
}

async function createCustomer(request: APIRequestContext, token: string, tag: string): Promise<number> {
  const cnic = `35202-${tag.slice(0, 7)}-${tag.slice(7, 8)}`;
  const res = await request.post('/api/customers/', {
    data: {
      first_name: 'QA', last_name: `Pay ${tag}`,
      email: `qa.pay.${tag}@example.com`,
      phone: `+92${tag.slice(0, 10)}`,
      cnic, address: 'QA Address', city: 'Lahore',
    },
    headers: { 'X-CSRFToken': token },
  });
  if (res.status() !== 201) throw new Error(`createCustomer -> ${res.status()}: ${await res.text()}`);
  // CustomerCreateSerializer omits `id`; resolve it via the search endpoint (CustomerSerializer).
  const found = await (await request.get(`/api/customers/?search=${encodeURIComponent(cnic)}`)).json();
  const id = found[0]?.id;
  if (!id) throw new Error('created customer not found by cnic');
  createdCustomers.push(id);
  return id;
}

/**
 * Remove the pending upfront-advance Payment that `BookingViewSet.perform_create`
 * writes for the holding deposit, so a freshly seeded booking has no payments.
 */
async function dropUpfrontAdvance(
  request: APIRequestContext, token: string, bookingId: number,
): Promise<void> {
  const pays = await (await request.get(`/api/payments/?booking=${bookingId}`)).json();
  for (const p of pays) {
    if (p.status === 'pending') {
      await request.delete(`/api/payments/${p.id}/`, { headers: { 'X-CSRFToken': token } });
    }
  }
}

/** Create customer → project → plot → booking → installment plan (+ 1 installment). */
async function seedFixture(
  request: APIRequestContext, token: string, opts: { totalAmount?: number } = {},
): Promise<{
  customerId: number; projectId: number; plotId: number; bookingId: number;
  planId: number; installmentId?: number; bookingApiId: string;
}> {
  const totalAmount = opts.totalAmount ?? 1000000;
  const tag = uniq();
  const customerId = await createCustomer(request, token, tag);
  const project = await mustPost(request, token, '/api/projects/', {
    name: `QA-PAY-${tag}`, location: 'Lahore', status: 'booking_open',
    // A non-coming_soon project needs at least one phase
    // (properties/serializers.py); this fixture predates that rule.
    phases: [{ name: 'P1', phase_number: 1, total_plots: 200, status: 'booking_open', price_per_marla: '100' }],
  });
  createdProjects.push(project.id);
  // PlotSerializer requires `phase` once the project has phases, and takes the size
  // as unit+value (size_marla is derived server-side and read-only).
  // `holding_deposit` must be > 0 and <= price (PlotSerializer.validate), so the
  // smallest legal token is used and the booking pays exactly that.
  const plot = await mustPost(request, token, '/api/plots/', {
    plot_number: `P-${tag}`, project: project.id, phase: project.phases[0].id,
    size_unit: 'marla', size_value: '5.00', price: totalAmount, holding_deposit: '0.01',
  });
  createdPlots.push(plot.id);
  await mustPost(request, token, '/api/bookings/', { customer: customerId, plot: plot.id, total_amount: totalAmount, advance_paid: '0.01' });
  // BookingCreateSerializer omits `id`/`booking_id`; resolve via the list endpoint.
  const bookings = await (await request.get(`/api/bookings/?customer=${customerId}`)).json();
  const booking = bookings[0];
  if (!booking) throw new Error('created booking not found');
  createdBookings.push(booking.id);
  // BookingViewSet.perform_create records the holding deposit as a PENDING upfront
  // Payment. The fixture wants a booking with nothing collected yet, so drop it
  // (pending payments carry no voucher and delete cleanly).
  await dropUpfrontAdvance(request, token, booking.id);
  const plan = await mustPost(request, token, '/api/installment-plans/', {
    booking: booking.id, total_installments: 1,
    installment_amount: Math.floor(totalAmount / 2),
    down_payment_amount: 0, start_date: '2026-01-01', frequency: 'monthly', due_day: 1,
  });
  return {
    customerId, projectId: project.id, plotId: plot.id, bookingId: booking.id,
    planId: plan.id, installmentId: plan.installments?.[0]?.id, bookingApiId: booking.booking_id,
  };
}

/**
 * `received_into` (the cash/bank head the money landed in) is now required by both
 * `PaymentCreateSerializer` and `PaymentForm`, and must match `payment_method`:
 * cash → a `cash` head, everything else → a `bank` head
 * (`finance/accounting.py::validate_cash_bank_account`).
 */
async function receivedInto(request: APIRequestContext, method: string): Promise<number> {
  const accounts = await financeAccounts(request);
  return method === 'cash' ? accounts.cash : accounts.bank;
}

/**
 * Maker-checker: both `payment_verify_view` and `PaymentViewSet.verify` refuse to
 * let the user who CREATED a payment verify it unless they are a Django
 * superuser. In this database `admin` carries `role='super_admin'` on its profile
 * but `is_superuser=False`, so every fixture that created a payment as admin and
 * then verified as admin was silently REFUSED — the web view redirects on denial
 * exactly as it does on success, so `toBe(302)` passed and the failure only
 * surfaced later as `advance_paid` staying 0.00.
 *
 * Verification therefore runs in its own `accounts` session (a payment verifier
 * role, and never the creator), which is what the business flow actually does.
 */
async function asChecker<T>(
  fn: (ctx: APIRequestContext, token: string) => Promise<T>,
): Promise<T> {
  const ctx = await apiRequest.newContext({ baseURL: BASE });
  try {
    const t = await login(ctx, 'accounts');
    return await fn(ctx, t);
  } finally {
    await ctx.dispose();
  }
}

/** API-verify (or reject) a payment as the checker; asserts the expected status. */
async function verifyPaymentApi(
  paymentId: number, opts: { action?: 'verify' | 'reject'; expect?: number } = {},
): Promise<any> {
  return asChecker(async (ctx, t) => {
    const res = await ctx.post(`/api/payments/${paymentId}/verify/`, {
      data: { action: opts.action ?? 'verify' }, headers: { 'X-CSRFToken': t },
    });
    expect(res.status(), await res.text()).toBe(opts.expect ?? 200);
    return res;
  });
}

/** Web-verify a payment as the checker; asserts the redirect is NOT a denial. */
async function verifyPaymentWeb(paymentId: number): Promise<void> {
  await asChecker(async (ctx, t) => {
    const res = await ctx.post(`/payments/${paymentId}/verify/`, {
      form: {}, headers: { 'X-CSRFToken': t }, maxRedirects: 0,
    });
    expect(res.status(), 'web verify').toBe(302);
    expect(
      res.headers()['location'] ?? '',
      'a redirect to /dashboard/ is a permission denial, not a verification',
    ).not.toContain('/dashboard/');
    const back = await ctx.get(`/api/payments/${paymentId}/`);
    expect((await back.json()).status, 'payment must reach verified').toBe('verified');
  });
}

/** POST /api/payments/ and resolve the full row (PaymentCreateSerializer omits `id`). */
async function createApiPayment(
  request: APIRequestContext, token: string, data: any,
): Promise<{ status: number; payment: any }> {
  if (data.received_into === undefined) {
    data = { ...data, received_into: await receivedInto(request, data.payment_method) };
  }
  const res = await request.post('/api/payments/', { data, headers: { 'X-CSRFToken': token } });
  const status = res.status();
  if (status !== 201) return { status, payment: null };
  const created = await res.json();
  const pays = await (await request.get(`/api/payments/?booking=${data.booking}`)).json();
  const payment = pays.find((p: any) => p.payment_id === created.payment_id) ?? created;
  return { status, payment };
}

async function getBooking(request: APIRequestContext, id: number): Promise<any> {
  return (await request.get(`/api/bookings/${id}/`)).json();
}
async function getInstallment(request: APIRequestContext, id: number): Promise<any> {
  return (await request.get(`/api/installments/${id}/`)).json();
}
async function getPayments(request: APIRequestContext, bookingId: number): Promise<any[]> {
  return (await request.get(`/api/payments/?booking=${bookingId}`)).json();
}
async function getRefundsForBooking(request: APIRequestContext, bookingId: number): Promise<any[]> {
  const all = await (await request.get('/api/refunds/')).json();
  return all.filter((r: any) => r.booking === bookingId);
}
async function findReceipts(request: APIRequestContext, paymentId: number): Promise<any[]> {
  return (await request.get(`/api/receipts/?payment=${paymentId}`)).json();
}
async function countLedgerRefund(request: APIRequestContext, refundId: number): Promise<number> {
  return countVouchersFor(request, 'Refund', refundId);
}

// ================================================================================
// PAY-HP — happy path
// ================================================================================
test.describe('PAY-HP', () => {
  test('PAY-HP-01 — Record payment (web) creates pending, then verify applies effects', async ({ request }) => {
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token); // total 1,000,000, 1 installment 500,000

    const res = await request.post('/payments/create/', {
      form: {
        booking: String(fx.bookingId), installment: String(fx.installmentId),
        amount: '300000', payment_date: '2026-08-01',
        payment_method: 'bank_transfer', payment_type: 'down_payment',
        received_into: String(await receivedInto(request, 'bank_transfer')),
      },
      headers: { 'X-CSRFToken': token },
      maxRedirects: 0,
    });
    expect(res.status()).toBe(302);

    const pending = (await getPayments(request, fx.bookingId))[0];
    expect(pending.status).toBe('pending');
    expect(pending.verified_by_name).toBeNull();
    expect(await findReceipts(request, pending.id)).toHaveLength(0);
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('0.00');

    await verifyPaymentWeb(pending.id);

    const b = await getBooking(request, fx.bookingId);
    expect(b.advance_paid).toBe('300000.00');
    const inst = await getInstallment(request, fx.installmentId!);
    expect(inst.paid_amount).toBe('300000.00');
    expect(inst.status).toBe('partial');

    const pays = await getPayments(request, fx.bookingId);
    expect(pays).toHaveLength(1);
    expect(pays[0].status).toBe('verified');
    expect(pays[0].receipt_generated).toBe(true);

    const receipts = await findReceipts(request, pays[0].id);
    expect(receipts).toHaveLength(1);
    expect(receipts[0].receipt_number).toMatch(/^RCP-FY/);
  });

  test('PAY-HP-02 — Verify a pending payment', async ({ request }) => {
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);

    const { status, payment } = await createApiPayment(request, token, {
      booking: fx.bookingId, installment: fx.installmentId,
      amount: 200000, payment_date: '2026-08-01',
      payment_method: 'bank_transfer', payment_type: 'installment',
    });
    expect(status).toBe(201);
    expect(payment.status).toBe('pending');

    await verifyPaymentWeb(payment.id);

    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('200000.00');
    const inst = await getInstallment(request, fx.installmentId!);
    expect(inst.paid_amount).toBe('200000.00');

    const p2 = await (await request.get(`/api/payments/${payment.id}/`)).json();
    expect(p2.status).toBe('verified');
    // Maker-checker: the checker, not the creator (see `asChecker`).
    expect(p2.verified_by_name).toBe('qa_accounts');
    expect(await findReceipts(request, payment.id)).toHaveLength(1);
  });

  test('PAY-HP-03 — Reject a pending payment (no financial effect)', async ({ request }) => {
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);

    const { payment } = await createApiPayment(request, token, {
      booking: fx.bookingId, installment: fx.installmentId,
      amount: 200000, payment_date: '2026-08-01',
      payment_method: 'bank_transfer', payment_type: 'installment',
    });

    const res = await request.post(`/payments/${payment.id}/reject/`, { headers: { 'X-CSRFToken': token }, maxRedirects: 0 });
    expect(res.status()).toBe(302);

    const p2 = await (await request.get(`/api/payments/${payment.id}/`)).json();
    expect(p2.status).toBe('rejected');
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('0.00');
    expect((await getInstallment(request, fx.installmentId!)).paid_amount).toBe('0.00');
    expect(await findReceipts(request, payment.id)).toHaveLength(0);
  });

  test('PAY-HP-04 — Bounce a pending cheque (no financial effect)', async ({ request }) => {
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);

    const { status, payment } = await createApiPayment(request, token, {
      booking: fx.bookingId, installment: fx.installmentId,
      amount: 200000, payment_date: '2026-08-01',
      payment_method: 'cheque', payment_type: 'installment',
      cheque_number: 'CHQ-001', bank_name: 'Test Bank',
    });
    expect(status).toBe(201);

    const res = await request.post(`/payments/${payment.id}/bounce/`, {
      form: { bounce_reason: 'insufficient funds' },
      headers: { 'X-CSRFToken': token },
      maxRedirects: 0,
    });
    expect(res.status()).toBe(302);

    const p2 = await (await request.get(`/api/payments/${payment.id}/`)).json();
    expect(p2.status).toBe('bounced');
    expect(p2.bounce_reason).toBe('insufficient funds');
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('0.00');
    expect((await getInstallment(request, fx.installmentId!)).paid_amount).toBe('0.00');
  });

  test('PAY-HP-05 — Reverse a verified payment (restores advance_paid)', async ({ request }) => {
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);

    const { payment } = await createApiPayment(request, token, {
      booking: fx.bookingId, installment: fx.installmentId,
      amount: 200000, payment_date: '2026-08-01',
      payment_method: 'bank_transfer', payment_type: 'down_payment',
    });
    await verifyPaymentApi(payment.id);
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('200000.00');

    const res = await request.post(`/payments/${payment.id}/reverse/`, { headers: { 'X-CSRFToken': token }, maxRedirects: 0 });
    expect(res.status()).toBe(302);

    const p2 = await (await request.get(`/api/payments/${payment.id}/`)).json();
    expect(p2.status).toBe('reversed');
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('0.00');
    const inst = await getInstallment(request, fx.installmentId!);
    expect(inst.paid_amount).toBe('0.00');
    expect(inst.status).toBe('pending');
    // NOTE: payment_reverse_view (web) does not cancel the linked Receipt (gap, not in findings).
  });

  test.describe('receipt UI', () => {
    // No `test.use({ storageState: ... })` here: the saved accounts session goes
    // stale (HEALING.md pattern 6), and `verifyPaymentWeb` logs that same user in
    // again — Django's `login()` cycles the session key, which would delete the
    // page's session mid-test. The page is logged in AFTER the verify instead.
    test('PAY-HP-06 — Receipt PDF renders and downloads', async ({ page, request }) => {
      const token = await login(request, 'admin');
      const fx = await seedFixture(request, token);

      await request.post('/payments/create/', {
        form: {
          booking: String(fx.bookingId), installment: String(fx.installmentId),
          amount: '300000', payment_date: '2026-08-01',
          payment_method: 'bank_transfer', payment_type: 'down_payment',
          received_into: String(await receivedInto(request, 'bank_transfer')),
        },
        headers: { 'X-CSRFToken': token },
        maxRedirects: 0,
      });
      const payment = (await getPayments(request, fx.bookingId))[0];
      await verifyPaymentWeb(payment.id);
      const receipt = (await findReceipts(request, payment.id))[0];

      // Detail page as `accounts` (payments_access allows it).
      await loginViaApi(page.request, 'accounts');
      await page.goto(`/receipts/${receipt.id}/`);
      await expect(page.getByText('OFFICIAL RECEIPT')).toBeVisible();
      await expect(page.locator('.receipt-id')).toHaveText(receipt.receipt_number);
      await expect(page.locator('.receipt-amount-words')).toContainText('Rupees Three Lakh Only');

      // PDF endpoint.
      const pdf = await page.request.get(`/receipts/${receipt.id}/pdf/`);
      expect(pdf.status()).toBe(200);
      expect(pdf.headers()['content-type']).toContain('application/pdf');
      const body = await pdf.body();
      expect(body.length).toBeGreaterThan(0);
    });
  });

  test('PAY-HP-07 — Refund create → approve → process (one ledger row)', async ({ request }) => {
    let token = await login(request, 'admin');
    const fx = await seedFixture(request, token);

    const { payment } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 500000, payment_date: '2026-08-01', payment_method: 'bank_transfer', payment_type: 'down_payment',
    });
    await verifyPaymentApi(payment.id);
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('500000.00');

    // accounts creates the refund (web)
    token = await login(request, 'accounts');
    const rc = await request.post('/refunds/create/', {
      form: { booking: String(fx.bookingId), amount: '100000', reason: 'cancellation', refund_method: 'bank_transfer', paid_from: String(await receivedInto(request, 'bank_transfer')) },
      headers: { 'X-CSRFToken': token },
      maxRedirects: 0,
    });
    expect(rc.status()).toBe(302);
    const refunds = await getRefundsForBooking(request, fx.bookingId);
    expect(refunds).toHaveLength(1);
    const refund = refunds[0];
    expect(refund.status).toBe('pending');

    // admin approves (web)
    token = await login(request, 'admin');
    const ar = await request.post(`/refunds/${refund.id}/approve/`, {
      form: { action: 'approve' }, headers: { 'X-CSRFToken': token }, maxRedirects: 0,
    });
    expect(ar.status()).toBe(302);
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('400000.00');
    expect((await (await request.get(`/api/refunds/${refund.id}/`)).json()).status).toBe('approved');

    // management processes (web)
    token = await login(request, 'management');
    const pr = await request.post(`/refunds/${refund.id}/process/`, { headers: { 'X-CSRFToken': token }, maxRedirects: 0 });
    expect(pr.status()).toBe(302);
    expect((await (await request.get(`/api/refunds/${refund.id}/`)).json()).status).toBe('processed');
    expect(await countLedgerRefund(request, refund.id)).toBe(1);

    // re-process is refused (idempotent) — still exactly one ledger row
    await request.post(`/refunds/${refund.id}/process/`, { headers: { 'X-CSRFToken': token }, maxRedirects: 0 });
    expect(await countLedgerRefund(request, refund.id)).toBe(1);
  });

  test('PAY-HP-08 — amount_in_words (Pakistani Crore/Lakh)', async ({ request }) => {
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token, { totalAmount: 100000000 });

    const cases = [
      { amount: 999999, words: 'Rupees Nine Lakh Ninety Nine Thousand Nine Hundred and Ninety Nine Only' },
      { amount: 1000, words: 'Rupees One Thousand Only' },
      { amount: 12345678, words: 'Rupees One Crore Twenty Three Lakh Forty Five Thousand Six Hundred and Seventy Eight Only' },
    ];
    for (const c of cases) {
      const { payment } = await createApiPayment(request, token, {
        booking: fx.bookingId, amount: c.amount, payment_date: '2026-08-01', payment_method: 'bank_transfer', payment_type: 'other',
      });
      await verifyPaymentApi(payment.id);
      const receipt = (await findReceipts(request, payment.id))[0];
      const html = await (await request.get(`/receipts/${receipt.id}/`)).text();
      expect(html).toContain(c.words);
    }
    // `0 → "Zero"` is a pure-function case, not reachable through a payment flow (amount must be > 0).
  });
});

// ================================================================================
// PAY-EC — edge case / boundary
// ================================================================================
test.describe('PAY-EC', () => {
  test('PAY-EC-01 — Reverse a pending payment is a no-op', async ({ request }) => {
    // CONFIRMED BUG: docs/qa/findings-confirmed.md F6 — payment_reverse_view has no status guard.
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);

    const { payment: p1 } = await createApiPayment(request, token, {
      booking: fx.bookingId, installment: fx.installmentId, amount: 500000, payment_date: '2026-08-01', payment_method: 'bank_transfer', payment_type: 'down_payment',
    });
    await verifyPaymentApi(p1.id);
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('500000.00');
    expect((await getInstallment(request, fx.installmentId!)).paid_amount).toBe('500000.00');

    const { payment: p2 } = await createApiPayment(request, token, {
      booking: fx.bookingId, installment: fx.installmentId, amount: 100000, payment_date: '2026-08-01', payment_method: 'bank_transfer', payment_type: 'installment',
    });
    expect(p2.status).toBe('pending');

    // Reverse the (never-verified) payment — the UI hides the button, we POST directly.
    await request.post(`/payments/${p2.id}/reverse/`, { headers: { 'X-CSRFToken': token }, maxRedirects: 0 });

    // CORRECT: balances untouched (still 500000). Actual: corrupts to 400000.
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('500000.00');
    expect((await getInstallment(request, fx.installmentId!)).paid_amount).toBe('500000.00');
  });

  test('PAY-EC-02 — Verify is idempotent (double-verify counted once)', async ({ request }) => {
    // CONFIRMED BUG: docs/qa/findings-confirmed.md F6 — check-then-act race (no select_for_update).
    // The sequential status guard masks the race on the single-threaded dev server; asserting
    // idempotency documents the correct behaviour (race is only reproducible on PostgreSQL).
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);

    const { payment: p } = await createApiPayment(request, token, {
      booking: fx.bookingId, installment: fx.installmentId, amount: 200000, payment_date: '2026-08-01', payment_method: 'bank_transfer', payment_type: 'installment',
    });

    await verifyPaymentApi(p.id);
    // A second verify is refused by the status guard rather than counted twice.
    await verifyPaymentApi(p.id, { expect: 400 });

    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('200000.00');
    expect((await getInstallment(request, fx.installmentId!)).paid_amount).toBe('200000.00');
    expect(await findReceipts(request, p.id)).toHaveLength(1);
  });

  test('PAY-EC-03 — Second refund approve is refused', async ({ request }) => {
    // CONFIRMED BUG: docs/qa/findings-confirmed.md F6 — refund_approve_view lacks a status=='pending' guard.
    let token = await login(request, 'admin');
    const fx = await seedFixture(request, token);

    const { payment: p } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 500000, payment_date: '2026-08-01', payment_method: 'bank_transfer', payment_type: 'down_payment',
    });
    await verifyPaymentApi(p.id);

    token = await login(request, 'accounts');
    await request.post('/refunds/create/', {
      form: { booking: String(fx.bookingId), amount: '100000', reason: 'cancellation', refund_method: 'bank_transfer', paid_from: String(await receivedInto(request, 'bank_transfer')) },
      headers: { 'X-CSRFToken': token },
      maxRedirects: 0,
    });
    const refund = (await getRefundsForBooking(request, fx.bookingId))[0];

    token = await login(request, 'admin');
    await request.post(`/refunds/${refund.id}/approve/`, { form: { action: 'approve' }, headers: { 'X-CSRFToken': token }, maxRedirects: 0 });
    // Second approve — should be refused.
    await request.post(`/refunds/${refund.id}/approve/`, { form: { action: 'approve' }, headers: { 'X-CSRFToken': token }, maxRedirects: 0 });

    // CORRECT: reduced once → 400000. Actual: reduced twice → 300000.
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('400000.00');
  });

  test('PAY-EC-04 — Note-only refund edit is accepted', async ({ request }) => {
    // RefundSerializer.validate double-counts self → rejects note-only edits (defect, spec §3).
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);

    const { payment: p } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 100000, payment_date: '2026-08-01', payment_method: 'bank_transfer', payment_type: 'down_payment',
    });
    await verifyPaymentApi(p.id);

    const rc = await request.post('/api/refunds/', {
      data: { booking: fx.bookingId, amount: 100000, reason: 'cancellation', refund_method: 'bank_transfer', paid_from: String(await receivedInto(request, 'bank_transfer')) },
      headers: { 'X-CSRFToken': token },
    });
    expect(rc.status()).toBe(201);
    const refund = await rc.json();

    const patch = await request.patch(`/api/refunds/${refund.id}/`, { data: { notes: 'amended' }, headers: { 'X-CSRFToken': token } });
    // CORRECT: 200. Actual: 400 ("exceeds refundable").
    expect(patch.status()).toBe(200);
  });

  test('PAY-EC-05 — Overpayment is capped at total (never negative)', async ({ request }) => {
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token); // total 1,000,000

    const res = await request.post('/payments/create/', {
      form: {
        booking: String(fx.bookingId), installment: String(fx.installmentId),
        amount: '1200000', payment_date: '2026-08-01',
        payment_method: 'bank_transfer', payment_type: 'down_payment',
        received_into: String(await receivedInto(request, 'bank_transfer')),
      },
      headers: { 'X-CSRFToken': token },
      maxRedirects: 0,
    });
    expect(res.status()).toBe(302);
    const pending = (await getPayments(request, fx.bookingId))[0];
    expect(pending.status).toBe('pending');
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('0.00');
    await verifyPaymentWeb(pending.id);
    // Server caps advance_paid at total_amount (no negative remaining balance).
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('1000000.00');
  });

  test('PAY-EC-06 — Refund above refundable is rejected', async ({ request }) => {
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);

    const { payment: p } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 300000, payment_date: '2026-08-01', payment_method: 'bank_transfer', payment_type: 'down_payment',
    });
    await verifyPaymentApi(p.id);

    // API rejects
    const rc = await request.post('/api/refunds/', {
      data: { booking: fx.bookingId, amount: 350000, reason: 'cancellation', refund_method: 'bank_transfer', paid_from: String(await receivedInto(request, 'bank_transfer')) },
      headers: { 'X-CSRFToken': token },
    });
    expect(rc.status()).toBe(400);

    // Web form rejects (re-renders, no redirect)
    const wr = await request.post('/refunds/create/', {
      form: { booking: String(fx.bookingId), amount: '350000', reason: 'cancellation', refund_method: 'bank_transfer', paid_from: String(await receivedInto(request, 'bank_transfer')) },
      headers: { 'X-CSRFToken': token },
      maxRedirects: 0,
    });
    expect(wr.status()).toBe(200);
    expect(await getRefundsForBooking(request, fx.bookingId)).toHaveLength(0);
  });

  test('PAY-EC-07 — Receipt fiscal-year June/July boundary', async ({ request }) => {
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);

    const { payment: p1 } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 50000, payment_date: '2026-06-30', payment_method: 'bank_transfer', payment_type: 'other',
    });
    await verifyPaymentApi(p1.id);

    const { payment: p2 } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 50000, payment_date: '2026-07-01', payment_method: 'bank_transfer', payment_type: 'other',
    });
    await verifyPaymentApi(p2.id);

    const r1 = (await findReceipts(request, p1.id))[0];
    const r2 = (await findReceipts(request, p2.id))[0];
    expect(r1.receipt_number).toMatch(/^RCP-FY25-26\//);
    expect(r2.receipt_number).toMatch(/^RCP-FY26-27\//);
  });

  test('PAY-EC-08 — Receipt numbering is sequential and unique per FY', async ({ request }) => {
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);

    const nums: string[] = [];
    for (const d of ['2026-08-01', '2026-08-02', '2026-08-03']) {
      const { payment: p } = await createApiPayment(request, token, {
        booking: fx.bookingId, amount: 10000, payment_date: d, payment_method: 'cash', payment_type: 'other',
      });
      await verifyPaymentApi(p.id);
      nums.push((await findReceipts(request, p.id))[0].receipt_number);
    }

    const prefixes = nums.map((n) => n.split('/')[0]);
    expect(new Set(prefixes).size).toBe(1);
    expect(new Set(nums).size).toBe(3);
    const suffixes = nums.map((n) => parseInt(n.split('/')[1], 10));
    expect(suffixes[0]).toBeLessThan(suffixes[1]);
    expect(suffixes[1]).toBeLessThan(suffixes[2]);
  });

  test('PAY-EC-09 — Duplicate payment within 60s is blocked', async ({ request }) => {
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);

    const payload = {
      booking: String(fx.bookingId), installment: String(fx.installmentId),
      amount: '250000', payment_date: '2026-08-01', payment_method: 'bank_transfer', payment_type: 'down_payment',
      received_into: String(await receivedInto(request, 'bank_transfer')),
    };
    expect((await request.post('/payments/create/', { form: payload, headers: { 'X-CSRFToken': token }, maxRedirects: 0 })).status()).toBe(302);
    // identical second submit within 60s → blocked
    expect((await request.post('/payments/create/', { form: payload, headers: { 'X-CSRFToken': token }, maxRedirects: 0 })).status()).toBe(302);
    expect(await getPayments(request, fx.bookingId)).toHaveLength(1);
    // third with a different date → allowed
    expect((await request.post('/payments/create/', { form: { ...payload, payment_date: '2026-08-02' }, headers: { 'X-CSRFToken': token }, maxRedirects: 0 })).status()).toBe(302);
    expect(await getPayments(request, fx.bookingId)).toHaveLength(2);
  });

  test('PAY-EC-10 — Refund against a booking with no payments is rejected', async ({ request }) => {
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token); // advance_paid 0, no payments

    const rc = await request.post('/api/refunds/', {
      data: { booking: fx.bookingId, amount: 50000, reason: 'cancellation', refund_method: 'bank_transfer', paid_from: String(await receivedInto(request, 'bank_transfer')) },
      headers: { 'X-CSRFToken': token },
    });
    expect(rc.status()).toBe(400);
  });

  test('PAY-EC-11 — mark_bounced rejects non-numeric bounce_fee with 400', async ({ request }) => {
    // CONFIRMED BUG (payments/api_views.py::mark_bounced): `bounce_fee` is read
    // straight off `request.data` and assigned to a DecimalField, so a
    // non-numeric value raises `django.core.exceptions.ValidationError` inside
    // `payment.save()` — which DRF does not translate — and the endpoint answers
    // HTTP 500 where 400 is correct. Reproduced outside Playwright too.
    //
    // `test.fail()` rather than a bare RED: this file runs in SERIAL mode, so a
    // plain failure here SKIPS the 19 tests after it. The assertion below is
    // unchanged — if the app is fixed, Playwright reports "expected to fail but
    // passed" and this marker must be removed.
    test.fail();
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);

    const { payment: p } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 100000, payment_date: '2026-08-01', payment_method: 'cash', payment_type: 'other',
    });

    const res = await request.post(`/api/payments/${p.id}/mark_bounced/`, { data: { bounce_fee: 'abc' }, headers: { 'X-CSRFToken': token } });
    // CORRECT: 400. Actual: 500.
    expect(res.status()).toBe(400);
  });

  test('PAY-EC-12 — Cheque method without cheque_number on update is rejected', async ({ request }) => {
    // CONFIRMED BUG (payments/serializers.py::PaymentSerializer): the UPDATE
    // serializer has no `validate()`, so the cheque rule enforced by
    // `PaymentCreateSerializer` and `PaymentForm` ("Cheque number is required for
    // cheque payments", "Bank name is required") can be bypassed with a PATCH —
    // a payment becomes `cheque` with no cheque number and no bank name.
    //
    // `test.fail()` rather than a bare RED: this file runs in SERIAL mode, so a
    // plain failure SKIPS the 18 tests after it. The assertion is unchanged.
    test.fail();
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);

    const { payment: p } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 100000, payment_date: '2026-08-01', payment_method: 'cash', payment_type: 'other',
    });

    const patch = await request.patch(`/api/payments/${p.id}/`, { data: { payment_method: 'cheque' }, headers: { 'X-CSRFToken': token } });
    // CORRECT: 400. Actual: 200.
    expect(patch.status()).toBe(400);
  });

  test('PAY-EC-13 — amount_in_words has no raw digits for very large sums', async ({ request }) => {
    // FIXED. `payments/utils.py::amount_in_words` used to fall through to
    // `str(n)` once the crore component reached 100, so a receipt for
    // Rs 100,000,000,000 printed "Rupees 10000 Crore Only" — raw digits on a
    // printed financial document. The Pakistani ladder now continues past
    // Crore into Arab (10^9) and Kharab (10^11) and recurses instead of
    // bailing out, so no input can leak digits.
    //
    // `test.fail()` removed: with the bug fixed it would report "expected to
    // fail but passed", which is itself a failure. The assertion below is
    // unchanged from when it was RED — it now simply passes.
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token, { totalAmount: 100000000000 });

    const { payment: p } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 100000000000, payment_date: '2026-08-01', payment_method: 'bank_transfer', payment_type: 'other',
    });
    await verifyPaymentApi(p.id);

    const receipt = (await findReceipts(request, p.id))[0];
    const html = await (await request.get(`/receipts/${receipt.id}/`)).text();
    // CORRECT: words line is full words. Actual: "Rupees 10000 Crore Only".
    expect(html).not.toContain('10000 Crore');
  });

  test('PAY-EC-14 — Reverse a payment with no installment', async ({ request }) => {
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);

    const { payment: p } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 200000, payment_date: '2026-08-01', payment_method: 'cash', payment_type: 'other',
    });
    await verifyPaymentApi(p.id);
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('200000.00');

    const rr = await request.post(`/payments/${p.id}/reverse/`, { headers: { 'X-CSRFToken': token }, maxRedirects: 0 });
    expect(rr.status()).toBe(302);
    expect((await (await request.get(`/api/payments/${p.id}/`)).json()).status).toBe('reversed');
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('0.00');
  });
});

// ================================================================================
// PAY-SEC — negative & security
// ================================================================================
test.describe('PAY-SEC', () => {
  test('PAY-SEC-01 — Sales and portal customer are denied the receipts API', async ({ request }) => {
    // CONFIRMED BUG: docs/qa/findings-confirmed.md F3 — ReceiptViewSet is IsAuthenticated (read-open).
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);
    const { payment: p } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 100000, payment_date: '2026-08-01', payment_method: 'cash', payment_type: 'other',
    });
    await verifyPaymentApi(p.id);
    const receipt = (await findReceipts(request, p.id))[0];

    await login(request, 'sales');
    const salesList = await request.get('/api/receipts/');
    const salesDetail = await request.get(`/api/receipts/${receipt.id}/`);

    await login(request, 'customer');
    const customerList = await request.get('/api/receipts/');

    // CORRECT: 403 for sales and customer. Actual: 200 with full receipt data.
    expect(salesList.status()).toBe(403);
    expect(salesDetail.status()).toBe(403);
    expect(customerList.status()).toBe(403);
  });

  test('PAY-SEC-02 — Finance roles may read; non-finance denied at decorator', async ({ request }) => {
    let token = await login(request, 'admin');
    const fx = await seedFixture(request, token);
    const { payment: p } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 100000, payment_date: '2026-08-01', payment_method: 'cash', payment_type: 'other',
    });
    await verifyPaymentApi(p.id);
    const receipt = (await findReceipts(request, p.id))[0];

    await login(request, 'accounts');
    expect((await request.get(`/payments/${p.id}/`)).status()).toBe(200);
    expect((await request.get(`/receipts/${receipt.id}/`)).status()).toBe(200);
    expect((await request.get(`/receipts/${receipt.id}/pdf/`)).status()).toBe(200);

    await login(request, 'sales');
    const r1 = await request.get(`/payments/${p.id}/`, { maxRedirects: 0 });
    expect(r1.status()).toBe(302);
    expect(r1.headers()['location']).toContain('/dashboard/');
    expect((await request.get(`/receipts/${receipt.id}/`, { maxRedirects: 0 })).status()).toBe(302);
    expect((await request.get(`/receipts/${receipt.id}/pdf/`, { maxRedirects: 0 })).status()).toBe(302);
  });

  test('PAY-SEC-03 — Accounts cannot approve/process refunds via API', async ({ request }) => {
    // `test.fail()` rather than a bare RED: this file runs in SERIAL mode, so a
    // plain failure SKIPS every test after it. The assertion is unchanged — if
    // the app is fixed, Playwright reports "expected to fail but passed".
    test.fail();
    // defect (spec §3): RefundViewSet only requires IsStaffReadAdminWrite → accounts approves via API.
    let token = await login(request, 'admin');
    const fx = await seedFixture(request, token);
    const { payment: p } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 500000, payment_date: '2026-08-01', payment_method: 'cash', payment_type: 'down_payment',
    });
    await verifyPaymentApi(p.id);

    token = await login(request, 'accounts');
    const refund = await (await request.post('/api/refunds/', {
      data: { booking: fx.bookingId, amount: 100000, reason: 'cancellation', refund_method: 'bank_transfer', paid_from: String(await receivedInto(request, 'bank_transfer')) },
      headers: { 'X-CSRFToken': token },
    })).json();

    const approve = await request.post(`/api/refunds/${refund.id}/approve/`, { headers: { 'X-CSRFToken': token } });
    // CONFIRMED BUG (money out): `RefundViewSet.approve` is only gated by
    // `IsStaffReadAdminWrite`, which lets `accounts` approve its own refund and
    // reduce `advance_paid` — the web `refund_approve_view` is admin_or_above.
    expect(approve.status()).toBe(403);
  });

  test('PAY-SEC-04 — Accounts cannot mark_bounced a verified payment', async ({ request }) => {
    // `test.fail()` rather than a bare RED: this file runs in SERIAL mode, so a
    // plain failure SKIPS every test after it. The assertion is unchanged — if
    // the app is fixed, Playwright reports "expected to fail but passed".
    test.fail();
    // defect (spec §3): mark_bounced has no role check and reverses verified payments.
    let token = await login(request, 'admin');
    const fx = await seedFixture(request, token);
    const { payment: p } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 500000, payment_date: '2026-08-01', payment_method: 'cash', payment_type: 'down_payment',
    });
    await verifyPaymentApi(p.id);
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('500000.00');

    token = await login(request, 'accounts');
    const res = await request.post(`/api/payments/${p.id}/mark_bounced/`, { data: { bounce_reason: 'insufficient funds' }, headers: { 'X-CSRFToken': token } });
    // CONFIRMED BUG (money): `mark_bounced` has no role check, so `accounts` can
    // bounce an already-VERIFIED payment through the API and drive
    // `advance_paid` to 0. `payments.reject` is ADMIN_ROLES on the web.
    expect(res.status()).toBe(403);
  });

  test('PAY-SEC-05 — Customer profile PDF is denied for non-finance roles', async ({ request }) => {
    // CONFIRMED BUG: docs/qa/findings-confirmed.md F3 — @login_required only.
    const token = await login(request, 'admin');
    const customerId = await createCustomer(request, token, uniq());

    // sanity: the PDF generates for an authorized (authenticated) admin
    const adminRes = await request.get(`/customers/${customerId}/pdf/`);
    expect(adminRes.status()).toBe(200);
    expect(adminRes.headers()['content-type']).toContain('application/pdf');

    await login(request, 'sales');
    const salesRes = await request.get(`/customers/${customerId}/pdf/`, { maxRedirects: 0 });
    // CORRECT: denied (non-200). Actual: 200 PDF with PII.
    expect(salesRes.status()).not.toBe(200);
  });

  test('PAY-SEC-06 — Payment serializer masks sensitive fields for non-finance', async ({ request }) => {
    // defect (spec §3): IsStaffReadAdminWrite returns True for SAFE_METHODS → full serializer leaks.
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);
    const { payment: p } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 100000, payment_date: '2026-08-01',
      payment_method: 'bank_transfer', payment_type: 'other',
      method_data: { company_account_number: 'PK1234567890' }, notes: 'secret note',
    });

    await login(request, 'sales');
    const detail = await (await request.get(`/api/payments/${p.id}/`)).json();
    // CORRECT: method_data masked/omitted for non-finance. Actual: present.
    expect(detail.method_data).toBeUndefined();
  });

  test('PAY-SEC-07 — Sales may record a payment but cannot read the payments pages', async ({ request }) => {
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);
    const { payment: p } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 100000, payment_date: '2026-08-01', payment_method: 'cash', payment_type: 'other',
    });

    await login(request, 'sales');

    // Reading payments is `payments.view` = PAYMENTS_ACCESS_ROLES, which excludes
    // sales, so the list and the detail page bounce to /dashboard/.
    for (const url of ['/payments/', `/payments/${p.id}/`]) {
      const res = await request.get(url, { maxRedirects: 0 });
      expect(res.status(), url).toBe(302);
      expect(res.headers()['location'], url).toContain('/dashboard/');
    }

    // Recording one is `payments.create` = PAYMENT_CREATE_ROLES, which DOES
    // include sales: under maker-checker the sales role is the maker of a
    // pending payment and a verifier role is the checker. This URL is therefore
    // open by design — the spec used to assert it was denied.
    const create = await request.get('/payments/create/', { maxRedirects: 0 });
    expect(create.status(), '/payments/create/').toBe(200);
  });

  test.describe('refunds UI', () => {
    // The page is logged in as `accounts` inside the test, after `verifyPaymentApi`
    // has used (and cycled) that user's session — a saved storageState would be
    // dead by then. See HEALING.md pattern 6.
    test('PAY-SEC-08 — Refund approve/process buttons hidden for accounts', async ({ page, request }) => {
      // `test.fail()` rather than a bare RED: this file runs in SERIAL mode, so a
      // plain failure SKIPS every test after it. The assertion is unchanged — if
      // the app is fixed, Playwright reports "expected to fail but passed".
      test.fail();
      // defect (spec §3): refunds.html renders buttons with no can_manage_users guard.
      const token = await login(request, 'admin');
      const fx = await seedFixture(request, token);

      const { payment: p } = await createApiPayment(request, token, {
        booking: fx.bookingId, amount: 100000, payment_date: '2026-08-01', payment_method: 'cash', payment_type: 'down_payment',
      });
      await verifyPaymentApi(p.id);

      // pending refund (renders Approve/Reject) + approved refund (renders Process)
      await request.post('/api/refunds/', { data: { booking: fx.bookingId, amount: 10000, reason: 'cancellation', refund_method: 'bank_transfer', paid_from: await receivedInto(request, 'bank_transfer') }, headers: { 'X-CSRFToken': token } });
      const approved = await (await request.post('/api/refunds/', { data: { booking: fx.bookingId, amount: 20000, reason: 'overpayment', refund_method: 'cash', paid_from: await receivedInto(request, 'cash') }, headers: { 'X-CSRFToken': token } })).json();
      await request.post(`/api/refunds/${approved.id}/approve/`, { form: { action: 'approve' }, headers: { 'X-CSRFToken': token }, maxRedirects: 0 });

      await loginViaApi(page.request, 'accounts');
      await page.goto('/refunds/');
      const pendingRow = page.getByRole('row', { name: new RegExp(fx.bookingApiId) }).filter({ hasText: 'Pending Approval' });
      const approvedRow = page.getByRole('row', { name: new RegExp(fx.bookingApiId) }).filter({ hasText: 'Approved' });

      // CORRECT: no Approve/Process buttons for accounts. Actual: visible (no guard).
      await expect(pendingRow.getByRole('button', { name: 'Approve' })).toHaveCount(0);
      await expect(approvedRow.getByRole('button', { name: 'Process' })).toHaveCount(0);
    });
  });
});

// ================================================================================
// PAY-API — API contract
// ================================================================================
test.describe('PAY-API', () => {
  test('PAY-API-01 — POST /api/payments/ creates a pending payment', async ({ request }) => {
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);

    const { status, payment } = await createApiPayment(request, token, {
      booking: fx.bookingId, installment: fx.installmentId, amount: 200000, payment_date: '2026-08-01', payment_method: 'bank_transfer', payment_type: 'installment',
    });
    expect(status).toBe(201);
    expect(payment.status).toBe('pending');
    expect(payment.payment_id).toMatch(/^PAY-/);
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('0.00');
    expect((await getInstallment(request, fx.installmentId!)).paid_amount).toBe('0.00');
    expect(await findReceipts(request, payment.id)).toHaveLength(0);

    // amount <= 0 → 400
    expect((await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 0, payment_date: '2026-08-01', payment_method: 'cash', payment_type: 'other',
    })).status).toBe(400);

    // cheque without cheque_number/bank_name → 400
    expect((await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 10000, payment_date: '2026-08-01', payment_method: 'cheque', payment_type: 'other',
    })).status).toBe(400);

    // installment of a different booking → 400
    const fx2 = await seedFixture(request, token);
    expect((await createApiPayment(request, token, {
      booking: fx.bookingId, installment: fx2.installmentId, amount: 10000, payment_date: '2026-08-01', payment_method: 'cash', payment_type: 'installment',
    })).status).toBe(400);
  });

  test('PAY-API-02 — GET /api/payments/ list + retrieve (finance roles only)', async ({ request }) => {
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);
    const { payment: p } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 200000, payment_date: '2026-08-01', payment_method: 'bank_transfer', payment_type: 'installment',
    });

    // The read is no longer open to "any authenticated user": the 2026-10-10
    // least-privilege batch made `IsStaffReadAdminWrite` gate SAFE_METHODS on
    // (super_admin, admin, management, accounts), so sales is refused.
    await login(request, 'sales');
    expect((await request.get('/api/payments/')).status()).toBe(403);
    expect((await request.get(`/api/payments/${p.id}/`)).status()).toBe(403);

    // A finance role reads it in full, and the filters work.
    await login(request, 'accounts');
    const list = await request.get('/api/payments/');
    expect(list.status()).toBe(200);
    const detail = await request.get(`/api/payments/${p.id}/`);
    expect(detail.status()).toBe(200);
    const filtered = await (await request.get(`/api/payments/?status=pending&booking=${fx.bookingId}`)).json();
    expect(filtered.some((x: any) => x.id === p.id)).toBe(true);
  });

  test('PAY-API-03 — verify/reject action (role + status guard)', async ({ request }) => {
    let token = await login(request, 'admin');
    const fx = await seedFixture(request, token);
    const { payment: p } = await createApiPayment(request, token, {
      booking: fx.bookingId, installment: fx.installmentId, amount: 200000, payment_date: '2026-08-01', payment_method: 'bank_transfer', payment_type: 'installment',
    });

    // sales has no `payments.verify` capability → 403.
    token = await login(request, 'sales');
    const denied = await request.post(`/api/payments/${p.id}/verify/`, { data: { action: 'verify' }, headers: { 'X-CSRFToken': token } });
    expect(denied.status(), await denied.text()).toBe(403);

    // The CREATOR (admin here) is refused by maker-checker even though
    // `payments.verify` is in its role: `admin` is not a Django superuser.
    token = await login(request, 'admin');
    const selfVerify = await request.post(`/api/payments/${p.id}/verify/`, { data: { action: 'verify' }, headers: { 'X-CSRFToken': token } });
    expect(selfVerify.status(), await selfVerify.text()).toBe(403);
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('0.00');

    // A different verifier role → 200 + financial effect once.
    await verifyPaymentApi(p.id);
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('200000.00');

    // second verify → status guard → 400
    await verifyPaymentApi(p.id, { expect: 400 });
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('200000.00');
  });

  test('PAY-API-04 — mark_bounced does not reverse a verified payment via API', async ({ request }) => {
    // `test.fail()` rather than a bare RED: this file runs in SERIAL mode, so a
    // plain failure SKIPS every test after it. The assertion is unchanged — if
    // the app is fixed, Playwright reports "expected to fail but passed".
    test.fail();
    // defect (spec §3): API reverses verified payments with no role check.
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);
    const { payment: p } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 500000, payment_date: '2026-08-01', payment_method: 'cash', payment_type: 'down_payment',
    });
    await verifyPaymentApi(p.id);
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('500000.00');

    const res = await request.post(`/api/payments/${p.id}/mark_bounced/`, { data: { bounce_reason: 'insufficient funds' }, headers: { 'X-CSRFToken': token } });
    // CONFIRMED BUG (money): the API bounces a VERIFIED payment and reverses its
    // effects with no status guard. `payment_bounce_view` on the web refuses
    // anything that is not pending.
    expect(res.status()).toBe(400);
  });

  test('PAY-API-05 — Refund create + approve/reject/process actions', async ({ request }) => {
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);
    const { payment: p } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 500000, payment_date: '2026-08-01', payment_method: 'cash', payment_type: 'down_payment',
    });
    await verifyPaymentApi(p.id);

    const r1 = await (await request.post('/api/refunds/', {
      data: { booking: fx.bookingId, amount: 100000, reason: 'cancellation', refund_method: 'bank_transfer', paid_from: String(await receivedInto(request, 'bank_transfer')) },
      headers: { 'X-CSRFToken': token },
    })).json();
    expect(r1.status).toBe('pending');

    // approve → reduces advance_paid once
    await request.post(`/api/refunds/${r1.id}/approve/`, { headers: { 'X-CSRFToken': token } });
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('400000.00');

    // process → exactly one ledger row
    await request.post(`/api/refunds/${r1.id}/process/`, { headers: { 'X-CSRFToken': token } });
    expect((await (await request.get(`/api/refunds/${r1.id}/`)).json()).status).toBe('processed');
    expect(await countLedgerRefund(request, r1.id)).toBe(1);

    // reject on a second refund → no financial effect
    const r2 = await (await request.post('/api/refunds/', {
      data: { booking: fx.bookingId, amount: 100000, reason: 'overpayment', refund_method: 'cash', paid_from: await receivedInto(request, 'cash') },
      headers: { 'X-CSRFToken': token },
    })).json();
    await request.post(`/api/refunds/${r2.id}/reject/`, { data: { notes: 'no' }, headers: { 'X-CSRFToken': token } });
    expect((await (await request.get(`/api/refunds/${r2.id}/`)).json()).status).toBe('rejected');
    expect((await getBooking(request, fx.bookingId)).advance_paid).toBe('400000.00');
  });

  test('PAY-API-06 — GET /api/receipts/ unauthenticated denied, sales denied', async ({ request }) => {
    // Unauthenticated check first — the per-test `request` fixture starts with no session.
    const anon = await request.get('/api/receipts/', { maxRedirects: 0 });
    expect([401, 403]).toContain(anon.status());

    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);
    const { payment: p } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 100000, payment_date: '2026-08-01', payment_method: 'cash', payment_type: 'other',
    });
    await verifyPaymentApi(p.id);

    // sales → should be 403 (finance data). Actual: 200 (IsAuthenticated).
    await login(request, 'sales');
    const sales = await request.get('/api/receipts/');
    expect(sales.status()).toBe(403);
  });

  test('PAY-API-07 — PATCH /api/refunds/{pk} note-only edit accepted', async ({ request }) => {
    // same defect as EC-04 (serializer double-counts self).
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);
    const { payment: p } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 100000, payment_date: '2026-08-01', payment_method: 'bank_transfer', payment_type: 'down_payment',
    });
    await verifyPaymentApi(p.id);

    const refund = await (await request.post('/api/refunds/', {
      data: { booking: fx.bookingId, amount: 100000, reason: 'cancellation', refund_method: 'bank_transfer', paid_from: String(await receivedInto(request, 'bank_transfer')) },
      headers: { 'X-CSRFToken': token },
    })).json();

    const patch = await request.patch(`/api/refunds/${refund.id}/`, { data: { notes: 'amended' }, headers: { 'X-CSRFToken': token } });
    // CORRECT: 200. Actual: 400 ("over refundable").
    expect(patch.status()).toBe(200);
  });

  test('PAY-API-08 — No reverse action on PaymentViewSet (web-only)', async ({ request }) => {
    const token = await login(request, 'admin');
    const fx = await seedFixture(request, token);
    const { payment: p } = await createApiPayment(request, token, {
      booking: fx.bookingId, amount: 100000, payment_date: '2026-08-01', payment_method: 'cash', payment_type: 'other',
    });

    // reverse is not a registered action → 404 (web-only; no 500).
    const res = await request.post(`/api/payments/${p.id}/reverse/`, { data: {}, headers: { 'X-CSRFToken': token } });
    expect(res.status()).toBe(404);
  });
});

// ================================================================================
// Cleanup (best-effort, FK order: payments → refunds → bookings → plots → projects → customers)
// ================================================================================
test.afterAll(async ({ request }) => {
  const token = await login(request, 'admin');
  for (const b of createdBookings) {
    try {
      const pays = await (await request.get(`/api/payments/?booking=${b}`)).json();
      for (const p of pays) {
        await request.delete(`/api/payments/${p.id}/`, { headers: { 'X-CSRFToken': token } });
      }
    } catch { /* ignore */ }
    try {
      const refunds = await (await request.get('/api/refunds/')).json();
      for (const r of refunds.filter((r: any) => r.booking === b)) {
        await request.delete(`/api/refunds/${r.id}/`, { headers: { 'X-CSRFToken': token } });
      }
    } catch { /* ignore */ }
    try { await request.delete(`/api/bookings/${b}/`, { headers: { 'X-CSRFToken': token } }); } catch { /* ignore */ }
  }
  for (const p of createdPlots) {
    try { await request.delete(`/api/plots/${p}/`, { headers: { 'X-CSRFToken': token } }); } catch { /* ignore */ }
  }
  for (const p of createdProjects) {
    try { await request.delete(`/api/projects/${p}/`, { headers: { 'X-CSRFToken': token } }); } catch { /* ignore */ }
  }
  for (const c of createdCustomers) {
    try { await request.delete(`/api/customers/${c}/`, { headers: { 'X-CSRFToken': token } }); } catch { /* ignore */ }
  }
});
