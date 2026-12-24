# Users and Access

This page explains staff accounts, roles and the audit log.

## Who can use this page

| Action | Who can do it |
|---|---|
| Open Manage Users | Management, Admin, Super Admin |
| Create a user | Admin, Super Admin |
| Edit a user, change a role, reset a password, deactivate a user | Admin, Super Admin |
| Open Audit Logs | Management, Admin, Super Admin |

Management can see the user list but cannot change accounts. This lets managers check who has access without changing it.

## Roles

A user has one role. The role decides which menus and buttons appear.

| Role | Simple description |
|---|---|
| Super Admin | Full control. Can do everything, including payment checks, user management and backups. |
| Admin | Full business work, user management, backups and payment checks. |
| Management | Business oversight, bookings, refunds, expenses and reports. Can record payments but cannot verify them. Cannot manage users or backups. |
| Accounts | Payments, receipts, finance, expenses and payroll view. Can verify payments. Cannot approve refunds. |
| Sales | Customers, leads and agents. Can add a pending payment from a direct link. Cannot open the full customer, booking or payment lists, or verify payments. |
| HR | Employees, attendance, leave and payroll. |
| Project Manager | Properties and milestones, view only. |
| Contractor | Milestones, view only. |
| Staff | Dashboard and properties. A user linked to an employee record goes to My Leave. |
| Customer | Customer portal only. |

**Important:** A Super Admin account is special. It always has full access. The system does not allow a normal user to create a new Super Admin from the user form.

The full access list is in the [Access Matrix](19-access-matrix.md).

## Open Manage Users

1. Click **Manage Users** under Administration.
2. The page shows the users, their role, active status and last login.
3. Use the search to find a user.

## Create a user

1. Click **Manage Users**.
2. Click **+ Add User**.
3. Fill in the form.

| Field | What to enter |
|---|---|
| Username | The name used to sign in. It must be unique. |
| Email | The user's email address. |
| Password | A strong starting password. |
| Confirm password | Type the same password again. |
| First name | The user's first name. |
| Last name | The user's last name. |
| Role | Choose the job role. |
| Phone | Optional. |
| CNIC | Optional. |

4. Click **Save**.
5. Give the username and starting password to the user in a safe way. Ask them to change the password after the first login.

Some limited roles may be hidden by the administrator. If you cannot see a role, ask a Super Admin.

## Edit a user

1. Click **Manage Users**.
2. Click **Edit** on the user row.
3. Change the name, email, phone, CNIC or active status.
4. Choose a new role if needed.
5. To set a new password, type it in **New Password** and confirm it. A new password must be at least 8 characters.
6. Save.

### Role change rules

- You cannot change your own role.
- Only a Super Admin can edit another Super Admin.
- The last active Super Admin cannot be changed to another role.
- A Super Admin role cannot be changed from the normal list.

## Deactivate a user

1. Click **Manage Users**.
2. Find the user.
3. Click **Deactivate**.

A deactivated user cannot sign in. Their records and history stay in the system.

To let the user back in, click **Activate**.

**Important:** Do not delete a user who has created records. Deactivate the account instead. This keeps the audit history and the record ownership intact.

## Audit Logs

The Audit Logs page shows important actions in the system.

1. Open the **Audit Logs** page from the link your administrator provides. The current menu may not show a link.
2. Use the search box to find a user, action or record type.
3. Use the action filter for Create, Update, Delete or Login.
4. Use the model filter for Customer, Booking, Payment, Plot, Project or User.
5. The table shows the time, user, action, record type, record number, description and network address.

The page shows the latest 100 entries. Use the search and filters to narrow the list.

Use Audit Logs when:

- A record changed and nobody knows who changed it.
- A payment was verified or rejected.
- A booking was cancelled or delivered.
- A user account was created or changed.
- A voucher was posted, unlocked or deleted.

## Password help

- A user can use **Forgot Password** on the login page to set a new password by email.
- An Admin can set a new password from **Manage Users**.
- Never ask a user to share their password. Reset it instead.

## Good habits

- Give each person their own account.
- Use the smallest role that lets the person do their job.
- Deactivate accounts when someone leaves.
- Review the user list every month.
- Check Audit Logs after a money or booking problem.


---

<!-- guide-nav -->
Previous: [AI Tools](14-ai.md) | [Guide home](README.md) | Next: [Settings and Backup](16-settings-and-backup.md)
