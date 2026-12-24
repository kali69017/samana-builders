# Finance

The Finance pages hold the official money record. They show where money came from, where it went, and whether the two sides of every entry match.

## Who can use these pages

| Page or action | Who can do it |
|---|---|
| Ledger, Vouchers, Chart of Accounts, Offices, Categories, Company Expenses, Project Costs, Project Finance | Accounts, Management, Admin, Super Admin |
| Post or unlock a voucher | Management, Admin, Super Admin |
| Delete a manual voucher and view Deleted Vouchers | Admin, Super Admin |

## The chart of accounts

The chart of accounts is the list of all accounts the company uses. It is a tree.

There are five main groups:

1. **Assets:** things the company owns, such as cash and bank money.
2. **Liabilities:** things the company owes, such as customer advances and supplier bills.
3. **Capital:** the owners' share.
4. **Revenue:** money earned from sales.
5. **Expenses:** money spent to run the business.

The main accounts used by the system are:

| Code | Account | What it means |
|---|---|---|
| 1.1.1.1 | Cash | Money kept in cash |
| 1.1.1.2 | Bank | Money kept in the bank |
| 1.1.2.1 | Accounts Receivable | Money customers still owe |
| 2.1.1 | Customer Advances and Bookings | Money received before delivery |
| 2.1.2 | Refunds Payable | Money approved to be returned |
| 2.1.3 | Accounts Payable | Bills the company has not paid yet |
| 4.1.1 | Plot Sales Revenue | Revenue from plot sales |
| 5.1.3 | Salaries | Salary expense |

Only the smallest accounts, called **leaf** accounts, can receive money entries. A group account holds other accounts and cannot be posted to directly.

### Add an account

1. Click **Chart of Accounts**.
2. Click **+ Add Account Head**.
3. Enter the name, choose the parent account, choose the account kind and set active.
4. Save.

The tree supports up to four levels. Cash and bank flags are only allowed under Assets. An account that is already used cannot be deleted. Deactivate it instead.

## Vouchers

A voucher is one entry in the money record. Every voucher has two sides: money in and money out. The total of both sides must match.

### Voucher types

| Type | Meaning |
|---|---|
| Cash Receipt | Cash comes in |
| Cash Payment | Cash goes out |
| Bank Receipt | Money comes into the bank |
| Bank Payment | Money goes out of the bank |
| Journal Voucher | A correction or transfer between accounts |

### Voucher statuses

| Status | Meaning |
|---|---|
| Draft | Still being prepared. Can be changed. |
| Posted | Final. Locked against changes. |

### Open the Vouchers page

1. Click **Vouchers** under Finance and Accounts.
2. Use the type and status filters.
3. The list shows the voucher number, date, type, narration, number of lines, status, source and actions.

A voucher with a source such as Payment, Expense, ProjectCost, Refund or Salary is a **system voucher**. A voucher with no source is a **manual voucher**.

### Create a manual voucher

1. Click **Vouchers**.
2. Click **+ New Voucher**, or use one of the quick buttons for Cash Receipt, Cash Payment, Bank Receipt, Bank Payment or Journal.
3. Choose the voucher type.
4. Choose the date.
5. Write a narration that explains the entry.
6. For a cash or bank voucher, choose the cash or bank account.
7. Add lines. Each line needs an account and either a debit or a credit. A line cannot have both.
8. Make sure the total debit equals the total credit.
9. Save as a draft, or post and lock it.

### Post and lock

1. Open a draft voucher.
2. Check every line.
3. Click **Post and Lock**.

A posted voucher cannot be changed. If a correction is truly needed, a supervisor can unlock it with a reason. The audit history keeps the unlock and re-post events.

### Delete a manual voucher

Only a manual voucher can be deleted. A system voucher must be corrected at its source.

1. Open the manual voucher.
2. Click **Delete Manual Voucher**.
3. Type a reason of at least five characters.
4. Confirm.

The system stores a full copy of the voucher, its lines and its audit history in **Deleted Vouchers**. The voucher number is retired and will not be used again.

**Important:** Do not delete a system voucher. Correct the payment, expense, refund or salary record instead.

## The Ledger

The Ledger is the list of posted voucher lines.

1. Click **Ledger** under Finance and Accounts.
2. Choose an account to see one account at a time, or leave it blank to see all accounts.
3. Choose a start date and end date.
4. Click **Filter**.
5. Use **Export Excel** or **Export PDF** to save the result.

With one account selected, the page shows the opening balance, each line with a running balance, and the closing balance. With all accounts selected, the page shows every line and a trial balance check. The trial balance should say **Balanced**.

## How money moves

This table shows the usual entries. It helps you understand the Ledger.

| Event | Money in side | Money out side |
|---|---|---|
| Payment received before delivery | Cash or bank | Customer Advances |
| Payment received on or after delivery | Cash or bank | Plot Sales Revenue |
| Refund paid before delivery | Customer Advances | Cash or bank |
| Refund paid on or after delivery | Plot Sales Revenue | Cash or bank |
| Booking delivered | Customer Advances | Plot Sales Revenue |
| Expense paid | Expense account | Cash or bank |
| Expense approved but not paid | Expense account | Accounts Payable |
| Project cost paid | Expense account | Cash or bank |
| Company expense paid | Expense account | Cash or bank |
| Salary paid | Salaries | Cash or bank |

A booking that is created, confirmed, cancelled or reopened does not create a voucher by itself. An installment that is raised or paid does not create a voucher by itself. The payment that pays the installment creates the voucher.

## Finance integrity check

The system has a check that looks for:

- Debit totals that do not equal credit totals.
- Money posted on a group account instead of a leaf account.
- Vouchers that do not balance.
- Customer advances that do not match payments minus refunds for undelivered bookings.
- A payment with the wrong receipt or reversal state. For example, a pending payment with a receipt, or a verified payment with no receipt.
- A booking with a debit Customer Advances balance.
- Revenue linked to a delivered booking that does not match delivered net collected.

Ask your administrator to run this check after a big change. A manual journal posted directly to Customer Advances can make the check fail by design. Use the proper payment, refund or delivery process instead.

## Good habits

- Read the narration before you post a voucher.
- Never post a voucher that does not balance.
- Do not delete a system voucher.
- Use the proper source page for payments, refunds, expenses and salaries.
- Check the Ledger trial balance after a busy day.
- Keep the chart of accounts clean. Deactivate unused accounts instead of deleting them.


---

<!-- guide-nav -->
Previous: [Expenses](09-expenses.md) | [Guide home](README.md) | Next: [Reports](11-reports.md)
