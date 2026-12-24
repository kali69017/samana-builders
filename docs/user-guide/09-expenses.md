# Expenses

The ERP has three places for money spent. They look similar, but they are used for different costs.

| Page | Use it for |
|---|---|
| Expenses | General company or project overhead, such as marketing, admin, utilities or procurement |
| Company Expenses | Running costs of a physical office or branch, such as rent, electricity or stationery |
| Project Costs | Construction and development costs, such as material, labour, contractors and transport |

Keeping them separate helps the reports show the right profit for each project.

## Who can use these pages

| Action | Who can do it |
|---|---|
| View and create expenses | Accounts, Management, Admin, Super Admin |
| Approve, pay, reject or delete an expense | Accounts, Management, Admin, Super Admin |
| View and create company expenses | Accounts, Management, Admin, Super Admin |
| Approve or pay a company expense | Management, Admin, Super Admin |
| View and create project costs | Accounts, Management, Admin, Super Admin |
| Approve, pay or delete a project cost | Management, Admin, Super Admin |

## Expenses

### Open the Expenses page

1. Click **Expenses** in the side menu.
2. The page shows total expenses, this month's expenses and the number of records.
3. It also shows a breakdown by type and a project-wise revenue and expense summary.
4. The list at the bottom shows each expense.

### Add an expense

1. Click **Expenses**.
2. Click **+ Add Expense**.
3. Fill in the form.

| Field | What to enter |
|---|---|
| Project | Required. The project this cost belongs to. |
| Expense type | Internal, External or Miscellaneous. |
| Amount | Required. Must be more than zero. |
| Expense date | Required. |
| Expense account | Required. Choose the expense account under the Expenses group. |
| Paid from cash or bank | Optional at entry, but needed when the expense is paid. |
| Payment method | Cash, Bank Transfer, Cheque or Online. |
| Description | Required. Say what the money was spent on. |
| Paid to | Optional. Vendor or person paid. |
| Payment reference | Optional. Cheque number or bank reference. |
| Receipt or bill attachment | Optional. PDF, PNG, JPG, GIF or WEBP. |

4. Click **Save**.

The expense is created as **Pending Approval**.

### Expense statuses

| Status | Meaning |
|---|---|
| Pending Approval | Waiting for review. |
| Approved | Approved and posted to the money record. |
| Paid | Marked paid. The payment status is recorded. |
| Rejected | Refused. No money effect. |

### Approve, pay or reject

- **Approve:** click **Approve** on the expense. The status becomes Approved and the bill is posted to the money record as an amount the company owes.
- **Mark Paid:** click **Mark Paid**. The status becomes Paid and the payment is recorded. If it was still pending, this also counts as approval.
- **Reject:** click **Reject**. The status becomes Rejected. No money effect.

An approved or paid expense cannot be edited. A paid expense cannot be rejected.

### Delete an expense

1. Open the expense.
2. Click **Delete**.
3. Confirm.

The system refuses to delete an expense that has already been posted to the money record. Use reject or correct the source record instead.

## Company Expenses

Company Expenses are for offices and branches. Each office can have its own rent, utilities and other running costs.

### Set up offices

1. Click **Offices** under Finance and Accounts.
2. Click **+ Add Office**.
3. Enter the office name, office type, address and active status.
4. Save.

An office with expenses cannot be deleted. Mark it inactive instead.

### Set up expense categories

1. Click **Categories** under Finance and Accounts.
2. Click **+ Add Category**.
3. Enter the category name, category type and active status.
4. Save.

A category that is used by records cannot be deleted. Deactivate it instead.

### Add a company expense

1. Click **Company Expenses**.
2. Click **+ Add Expense**.
3. Fill in the office, category, expense account, paid from account, amount, date, paid to, payment method and description.
4. Choose the status. The normal flow is **Pending Approval**.
5. Save.

### Approve and pay a company expense

1. Find a pending company expense.
2. Click **Approve**. The status becomes Approved.
3. Click **Pay**. The status becomes Paid and the expense is posted to the money record.

Only approved expenses can be paid. A paid expense cannot be sent back for approval.

### Company expense report

1. Click **Company Expenses**.
2. Click **Report**.
3. Choose a month.
4. The report shows totals by office and by category.

## Project Costs

Project Costs are construction and development costs. They are linked to a project and count toward the project budget.

### Add a project cost

1. Click **Project Costs** under Finance and Accounts.
2. Click **+ Add Cost**.
3. Fill in the project, cost category, expense account, paid from account, amount, cost date, vendor, invoice reference, payment method and description.
4. Choose the status. The normal flow is **Pending Approval**.
5. Save.

Cost categories are Material, Labour, Contractor, Transportation and Other.

### Approve and pay a project cost

1. Find a pending project cost.
2. Click **Approve**. The status becomes Approved.
3. Click **Pay**. The status becomes Paid and the cost is posted to the money record.

Only approved costs can be paid. Only paid costs count toward the project budget and the Project Finance page.

### Delete a project cost

1. Open the cost.
2. Click **Delete**.
3. Confirm.

A cost that has already been posted cannot be deleted.

## Project Finance

The Project Finance page shows the budget, investment, actual paid cost, revenue and profit for each project.

1. Click **Project Finance** under Finance and Accounts.
2. Find the project row.
3. Click the budget or investment link to update the figures.

A project can have:

- A total budget and smaller budgets for material, labour, contractor, transport and other.
- A total investment figure with notes.
- The actual paid cost from Project Costs.
- The revenue from bookings.
- The remaining budget and profit.

## Good habits

- Choose the right page. A construction bill belongs in Project Costs, not in general Expenses.
- Attach the bill or receipt.
- Do not edit an expense after it is approved or paid.
- Check the expense account and paid-from account before you save.
- Review the office report and project finance page every month.


---

<!-- guide-nav -->
Previous: [Leads and Agents](08-leads-and-agents.md) | [Guide home](README.md) | Next: [Finance](10-finance.md)
