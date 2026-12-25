# Settings and Backup

This page covers the company details used on receipts and invoices, and the system backup tool.

## Who can use this page

| Action | Who can do it |
|---|---|
| Change Company Settings | Admin, Super Admin |
| Download a backup | Admin, Super Admin |
| Restore a backup | Admin, Super Admin |
| View project milestones | Most staff, plus Project Manager and Contractor |

## Company Settings

1. Open the **Company Settings** page. If your menu does not show a link, ask your administrator for the page address.
2. Update the fields.

| Field | What it controls |
|---|---|
| Company name | The name printed on receipts and invoices |
| Tagline | A short line under the company name |
| Phone | The company phone number |
| Email | The company email address |
| Address | The company address |
| Website | The company website address |
| Currency | The currency code, normally PKR |
| Currency symbol | The symbol, normally Rs. |
| Tax rate | The default tax percentage |
| Receipt footer | The text printed at the bottom of receipts and invoices |
| Facebook, Instagram, Twitter | Social media links |
| AI language | English or Roman Urdu for AI replies |

3. Click **Save Settings**.

The company details appear on customer receipts, booking invoices and other printed documents. Check them before you print a batch of receipts.

## Project milestones

Project milestones are covered in [Properties](03-properties.md). Use **Milestones** in the side menu to view construction progress. Management and above can add or update milestones. Project Manager and Contractor can view the list but cannot change it.

## Database Backup

The Backup page creates a full copy of the system data.

### Download a backup

1. Click **DB Backup** under Administration.
2. Click **Download Backup (ZIP)**.
3. The browser downloads a ZIP file and the system keeps a copy in the backup area.

The ZIP contains:

- The full set of system data, with each table exported as a CSV file that opens in Excel or a similar spreadsheet program.
- A customer media list that maps uploaded documents, images, payment attachments and receipt PDFs to the customer record.
- All uploaded media files.
- A media manifest that links each file to its record.

### Restore the latest backup

1. Click **DB Backup**.
2. In the **Restore Database** section, click **Restore Latest Backup**.
3. Read the warning.
4. Confirm.

The system uses the newest backup ZIP in the backup area.

### Restore from an uploaded ZIP

1. Click **DB Backup**.
2. In the **Upload Backup ZIP** section, choose a backup ZIP file from your computer.
3. Click **Upload and Restore**.
4. Read the warning.
5. Confirm.

**Important:** A restore replaces all current data, including customers, bookings, payments, users, settings and media. Create a fresh backup before any restore.

### After a restore

- Sign in with the accounts that exist in the restored backup.
- Check the Dashboard and a few customer records.
- Run a test payment or view a receipt if the restore was for a money problem.
- Ask your administrator to check the finance integrity if the restore changed money records.

### Backup habits

- Download a backup at least once a week.
- Download a backup before a big import, a restore or a major change.
- Keep a copy outside the office computer, such as a secure cloud drive or an external disk.
- Label the file with the date.
- Test a restore on a safe copy before you rely on a backup for a real emergency.
- The system also keeps scheduled backups. Ask your administrator for the schedule and where they are stored.

## Common problems

| Message | What it means | What to do |
|---|---|---|
| No backups found in the backups folder | There is no backup ZIP in the system | Download a backup first |
| Restore failed | The ZIP is damaged or does not match this system | Try another backup and ask your administrator for help |
| The uploaded file appears to be empty | The file did not upload correctly | Choose the file again |
| You do not have permission | Your role cannot use backups | Ask an Admin or Super Admin |


---

<!-- guide-nav -->
Previous: [Users and Access](15-users-and-access.md) | [Guide home](README.md) | Next: [Portal and Website](17-portal-and-website.md)
