# Customers

The Customers page is the main record of every buyer. Every booking, payment and portal login connects to a customer record.

## Who can use this page

| Action | Who can do it |
|---|---|
| View the customer list and customer details | Management, Admin, Super Admin |
| Add a customer | Any staff user with the Add Customer link. Management and above reach it from the customer list. |
| Edit a customer, add a nominee, download the profile PDF, change message settings | Management, Admin, Super Admin |
| Create a customer portal login | Admin, Super Admin |
| Delete a customer | Management, Admin, Super Admin, and only when there are no bookings or money records |

**Sales note:** Sales can add a customer from the Add Customer page when given the direct link, but the full customer list and customer profile are limited to Management and above in the current build. After saving, ask a manager to open the new record. If your job needs the full customer list, ask an administrator.

## Open the customer list

1. Click **Customers** in the side menu.
2. The page shows the total number of customers, active customers and customers who have bookings.
3. Use the search box to find a customer by customer ID, name, phone number or CNIC.
4. Use the messaging filter to show only customers who are marked **Do not message** or only those who can receive messages.
5. Click **View** on a row to open the full profile.

## Add a customer

1. Click **Customers**.
2. Click **+ Add Customer**.
3. Fill in the form.

| Field | What to enter |
|---|---|
| First name | Required. The customer's first name. |
| Last name | Required. The customer's last name. |
| Email | Optional. Used for email messages and the portal login. |
| Phone | Required. Use the form `+92-300-1234567`. |
| Alternate phone | Optional. Same format. |
| CNIC | Required. Type the 13 digits with no dashes. The system adds the dashes in the saved record. |
| Occupation | Choose from the list. If you choose **Other**, write the occupation in the box that appears. |
| Address | Optional. Full postal address. |
| City | Optional. |
| Notes | Optional. Short internal notes. |
| Document | Optional. A PDF, Word file or image of a document such as the identity card. |
| Customer photo | Optional. A clear photo of the customer. |
| Active | Leave this ticked for a normal customer. Untick it to stop new business with the customer. |
| Do not contact | Only visible to Management and above. Tick it to stop all messages. |
| Do not contact reason | Optional short reason. |

4. If you have nominee details, fill in the nominee section on the same form.
5. Click **Save Customer**.

The system gives the customer a number such as `CUS-00001`.

### Phone and CNIC rules

- Phone numbers must use the full local format with the country code, for example `+92-300-1234567`.
- CNIC must be exactly 13 digits. If you paste it with dashes, the system removes the dashes before saving. The saved record shows the standard dashed form.
- The system checks for duplicate CNIC values. Search before adding a customer to avoid a duplicate.

## Add or change a nominee

A nominee is the person the customer names as their family contact or beneficiary.

1. Open the customer profile.
2. In the **Nominee Information** section, click **+ Add Nominee** or **Edit Nominee**.
3. Enter the nominee name, CNIC, phone and relationship.
4. Click **Save**.

To remove a nominee, open the nominee form, clear the name and save.

## Edit a customer

1. Open the customer profile.
2. Click **Edit**.
3. Change the details you need.
4. Click **Save Customer**.

Only Management and above can edit an existing customer. If you are in Sales and see a wrong detail, ask a manager to correct it.

## View the customer profile

The profile shows:

- Name, customer ID, active or inactive status and the **Do not message** badge.
- Phone, alternate phone, email, CNIC and occupation.
- City, address and the dates the record was created and updated.
- Nominee details.
- Financial summary: total bookings, total paid and current balance.
- Payment history and related bookings, if your role can see payments.

Use the buttons at the top to record a payment, start a new booking or download the profile as a PDF.

## Stop or allow messages

A customer may ask the company to stop all calls and messages. The system has one switch for this.

1. Open the customer profile.
2. In the **Message Settings** section, tick **Do not message this customer**.
3. Type a short reason if you have one.
4. Click **Save message setting**.

When the switch is on:

- The system does not send email, SMS or WhatsApp messages to that customer.
- The customer shows a red **Do not message** badge in the list and profile.
- If a message was already waiting to be sent, the system skips it.

To allow messages again, untick the box and save.

## Create a customer portal login

1. Click **Customers**.
2. Click **+ Create Customer Profile**.
3. Choose the customer.
4. Enter a username, email, password and confirm the password.
5. Click **Save**.

The customer can then log in at the normal login page and will see the Customer Portal. They see only their own bookings, payments, installments and nominee details.

**Important:** Creating a portal login does not give the customer staff access. They see only the portal.

## Download a customer profile

1. Open the customer profile.
2. Click **Download Profile PDF**.
3. The file opens or downloads. Save it or print it.

## Delete a customer

1. Open the customer profile.
2. Click **Delete Customer**.
3. Confirm the action.

The system refuses the delete if the customer has any booking or customer ledger entry. This protects the money history.

**Important:** If the customer has history, do not try to force a delete. Open **Edit** and untick **Active** instead. The record stays for the books, but the customer is no longer used for new business.

## Common problems

| Message | What it means | What to do |
|---|---|---|
| CNIC must be exactly 13 digits | The CNIC box has a letter, space or the wrong number of digits | Type or paste only the 13 digits |
| Phone must be in format +92-300-1234567 | The phone number is missing the country code or has the wrong shape | Use the full format with dashes |
| A customer with this CNIC already exists | The system found a duplicate | Search for the customer and open the existing record |
| Cannot delete a customer with bookings or ledger history | Money records are attached | Mark the customer inactive instead |


---

<!-- guide-nav -->
Previous: [Start Here](01-start-here.md) | [Guide home](README.md) | Next: [Properties](03-properties.md)
