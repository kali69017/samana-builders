# Access Matrix

This page lists who can open each area and who can change records. It reflects the current build of the ERP.

A menu link can sometimes be visible to more roles than the page allows. If you click a link and see **You do not have permission to access this page**, your role does not include that page. Ask an administrator if your job needs it.

## How to read this page

- **View** means open the page and read records.
- **Change** means create, edit, approve, pay, delete or post, as allowed on that page.
- **Management and above** means Management, Admin and Super Admin.
- **Finance roles** means Accounts, Management, Admin and Super Admin.
- A Django Super Admin account always has full access.

## Customers and sales

| Area | View | Change |
|---|---|---|
| Customer list and customer profile | Management, Admin, Super Admin | Management, Admin, Super Admin |
| Add a customer | Any logged-in staff user. In normal use, Management and above open it from the customer list; other roles need the direct link. | Any logged-in staff user who can open the page |
| Customer portal login | Management, Admin, Super Admin | Admin, Super Admin |
| Leads | Management, Accounts, Sales, Admin, Super Admin | Management, Accounts, Sales, Admin, Super Admin |
| Delete a lead | Management, Admin, Super Admin | Management, Admin, Super Admin |
| Agents | All staff roles except Project Manager and Contractor | Management, Admin, Super Admin |
| Properties, phases and plots | All staff roles plus Project Manager | Management, Admin, Super Admin |
| Reservations | Management, Admin, Super Admin | Management, Admin, Super Admin |
| Milestones | All staff roles plus Project Manager and Contractor. Project Manager and Contractor see the list only. | Management, Admin, Super Admin |
| Bookings list and booking detail | Management, Admin, Super Admin | Management, Admin, Super Admin |
| Create a booking | Any logged-in staff user who has the booking form link. In normal use, Management and above open it from the customer or plot page. | Any logged-in staff user who can open the page |
| Download a booking invoice | Accounts, Management, Admin, Super Admin | Not applicable |

**Sales note:** Sales can add a customer or create a booking when given the direct page link. The full customer list, booking list and booking detail pages are limited to Management and above in the current build, so a manager may need to open the record after creation. If Sales needs those pages every day, ask an administrator to review the role setup.

## Payments and customer money

| Area | View | Change |
|---|---|---|
| Payments list and payment detail | Accounts, Management, Admin, Super Admin | Accounts, Management, Admin, Super Admin |
| Record a payment | Accounts, Management, Admin, Super Admin | Accounts, Management, Admin, Super Admin, and Sales by direct link |
| Verify a payment | Accounts, Admin, Super Admin | Accounts, Admin, Super Admin, with the two-person rule |
| Reject, bounce or reverse a payment | Accounts, Management, Admin, Super Admin | Admin, Super Admin |
| Receipts and receipt PDFs | Accounts, Management, Admin, Super Admin | Created by the system on verification |
| Installment plans, mark paid and reschedule | Accounts, Management, Admin, Super Admin | Accounts, Management, Admin, Super Admin |
| Refunds | Accounts, Management, Admin, Super Admin | Create: Accounts, Management, Admin, Super Admin |
| Approve or reject a refund | Accounts, Management, Admin, Super Admin | Admin, Super Admin |
| Process an approved refund | Accounts, Management, Admin, Super Admin | Management, Admin, Super Admin |

## Expenses and company costs

| Area | View | Change |
|---|---|---|
| Expenses | Accounts, Management, Admin, Super Admin | Accounts, Management, Admin, Super Admin |
| Company expenses | Accounts, Management, Admin, Super Admin | Create and edit: Accounts, Management, Admin, Super Admin. Approve and pay: Management, Admin, Super Admin |
| Project costs | Accounts, Management, Admin, Super Admin | Create and edit: Accounts, Management, Admin, Super Admin. Approve, pay and delete: Management, Admin, Super Admin |
| Offices | Accounts, Management, Admin, Super Admin | Create and edit: Accounts, Management, Admin, Super Admin. Delete: Management, Admin, Super Admin |
| Expense categories | Accounts, Management, Admin, Super Admin | Accounts, Management, Admin, Super Admin |

## Finance and reports

| Area | View | Change |
|---|---|---|
| Ledger | Accounts, Management, Admin, Super Admin | Export only |
| Vouchers | Accounts, Management, Admin, Super Admin | Create: Accounts, Management, Admin, Super Admin. Post and unlock: Management, Admin, Super Admin |
| Chart of accounts | Accounts, Management, Admin, Super Admin | Create and edit: Accounts, Management, Admin, Super Admin. Delete: Management, Admin, Super Admin |
| Deleted vouchers | Admin, Super Admin | Delete a manual voucher: Admin, Super Admin |
| Project finance, budgets and investment | Accounts, Management, Admin, Super Admin | Accounts, Management, Admin, Super Admin |
| Financial Reports | Accounts, Management, Admin, Super Admin | Not applicable |
| Receivables | Accounts, Management, Admin, Super Admin | Not applicable |
| Sales Report | Accounts, Management, Admin, Super Admin | Not applicable |

## HR and payroll

| Area | View | Change |
|---|---|---|
| HR Overview | HR, Accounts, Management, Admin, Super Admin | Not applicable |
| Employees list and employee detail | HR, Accounts, Management, Admin, Super Admin | Add, edit and delete: HR, Management, Admin, Super Admin |
| Employee salary structure | HR, Accounts, Management, Admin, Super Admin | HR, Management, Admin, Super Admin |
| Departments, designations and salary components | HR, Management, Admin, Super Admin | HR, Management, Admin, Super Admin |
| Payroll runs and salary slips | HR, Accounts, Management, Admin, Super Admin | Create, generate and process: HR, Management, Admin, Super Admin. Mark paid: HR, Accounts, Management, Admin, Super Admin |
| Attendance | HR, Accounts, Management, Admin, Super Admin | HR, Management, Admin, Super Admin |
| Leave | HR, Accounts, Management, Admin, Super Admin | HR, Management, Admin, Super Admin |
| My Leave | A user linked to an employee record | Apply for own leave |

## Administration and tools

| Area | View | Change |
|---|---|---|
| Manage Users | Management, Admin, Super Admin | Create, edit, change role and deactivate: Admin, Super Admin |
| Audit Logs | Management, Admin, Super Admin | Not applicable |
| Notifications | Management, Admin, Super Admin | Management sees only the messages it created |
| Company Settings | Admin, Super Admin | Admin, Super Admin |
| DB Backup and restore | Admin, Super Admin | Admin, Super Admin |
| AI Assistant | All staff roles except Project Manager and Contractor | Read only |
| AI Insights | Accounts, Management, Admin, Super Admin | Read only |
| AI HR | HR, Accounts, Management, Admin, Super Admin menu access | Read only |
| My Profile | Every logged-in user | Own name, email and theme only |
| Customer Portal | A user linked to a customer record | Read only |

## Roles at a glance

| Role | Main purpose |
|---|---|
| Super Admin | Full control, including payment checks, users and backups |
| Admin | Full business work, users, backups and payment checks |
| Management | Business oversight, approvals, bookings, refunds, expenses and reports. Records payments but does not verify them |
| Accounts | Payments, receipts, finance, expenses and payroll view. Verifies payments; does not approve refunds |
| Sales | Customers, leads, agents and pending payment entry |
| HR | Employees, attendance, leave and payroll |
| Project Manager | View properties and milestones |
| Contractor | View milestones |
| Staff | Limited staff access, plus My Leave when linked to an employee |
| Customer | Customer portal only |


---

<!-- guide-nav -->
Previous: [Troubleshooting and Words](18-troubleshooting-and-words.md) | [Guide home](README.md) | Next: [What Changed in This Release](20-whats-new.md)
