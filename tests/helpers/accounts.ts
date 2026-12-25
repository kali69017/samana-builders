import { APIRequestContext, expect } from '@playwright/test';

/**
 * Chart-of-accounts lookups for the finance suites.
 *
 * `OfficeExpenseSerializer` / `ProjectCostSerializer` (and the matching web forms)
 * now REQUIRE two account links on create:
 *   - `expense_account` — a postable leaf under Expenses (root code `5`), and
 *   - `paid_from`      — an account flagged `cash` or `bank`, matching `payment_method`.
 * See `finance/accounting.py::validate_expense_account` /
 * `validate_cash_bank_account`. Fixtures that omit them get
 * `{"non_field_errors":["['Select an expense account.']"]}`.
 *
 * The seeded chart carries stable `system_role` values, so resolve by role rather
 * than by hard-coded code or name.
 */

export interface AccountHeadRow {
  id: number;
  code: string;
  name: string;
  account_kind: string;
  system_role: string | null;
  is_active: boolean;
}

let cache: AccountHeadRow[] | null = null;

export async function accountHeads(request: APIRequestContext): Promise<AccountHeadRow[]> {
  if (cache) return cache;
  const res = await request.get('/api/account-heads/');
  expect(res.status(), 'GET /api/account-heads/').toBe(200);
  const body = await res.json();
  cache = (Array.isArray(body) ? body : body.results) as AccountHeadRow[];
  return cache;
}

export async function accountHeadByRole(
  request: APIRequestContext, role: string,
): Promise<AccountHeadRow> {
  const row = (await accountHeads(request)).find((r) => r.system_role === role);
  expect(row, `account head with system_role=${role}`).toBeTruthy();
  return row as AccountHeadRow;
}

/** The four heads every office-expense / project-cost fixture needs. */
export async function financeAccounts(request: APIRequestContext) {
  const [officeExpenses, projectCosts, cash, bank] = await Promise.all([
    accountHeadByRole(request, 'office_expenses'),
    accountHeadByRole(request, 'project_costs'),
    accountHeadByRole(request, 'cash_default'),
    accountHeadByRole(request, 'bank_default'),
  ]);
  return {
    officeExpenses: officeExpenses.id,
    projectCosts: projectCosts.id,
    cash: cash.id,
    bank: bank.id,
  };
}
