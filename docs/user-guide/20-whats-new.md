# What Changed in This Release

This page explains the changes that affect daily work. If you used the older single-page guide, read this page first.

## Payments now wait for a second person

Every new payment is created as **Pending Verification**. This applies to:

- Payments recorded from the Payments page.
- Payments recorded through the API.
- The advance entered when you create a booking.
- The token amount converted from a reservation.
- The payment created by **Mark Paid** on an installment.

A pending payment does not:

- Increase the booking advance.
- Mark an installment paid.
- Create a receipt.
- Post to the Ledger.
- Send a payment confirmation or receipt message.

These effects happen only when a second person verifies the payment.

## The two-person rule

A payment must be verified by Accounts, Admin or Super Admin.

The person who created the payment cannot verify it, unless that person is a Super Admin. If you created the payment, ask another Accounts, Admin or Super Admin user to check it.

Management can record payments but cannot verify them.

Sales can record a pending payment when given the direct page link. Sales cannot open the Payments list or verify a payment.

## Booking advance stays at zero until verification

When you create a booking with an advance, the booking is saved with **Advance Paid 0**. The advance is stored as a pending payment.

The booking page shows the pending amount separately. The advance, payment progress and receipt appear only after verification.

A booking cannot be confirmed until it has a verified advance.

## Installment Mark Paid creates a pending payment

**Mark Paid** no longer marks the installment paid immediately. It creates a pending payment for the remaining amount.

The installment shows **Payment pending verification** until that payment is verified. Only one pending payment is allowed per installment at a time.

The web Mark Paid button uses the default cash account. If the customer paid into a bank account, use **Record a Payment** instead so the money is posted to the correct account.

## Reversals are recorded separately

If a verified payment is rejected, bounced or reversed, the system posts a reversing entry to the Ledger. It does not rewrite or delete the original entry.

The original receipt stays in history. Its number is not reused. Do not print a second receipt for the same money. The reversal is the correction.

## Reports separate collected money from revenue

The Dashboard and Financial Reports now use two different figures:

- **Collected** means verified customer payments.
- **Recognized Revenue** means money counted as revenue after delivery.
- **Customer Advances Held** means verified money held for bookings that are not delivered.

A payment received before delivery increases Collected and Customer Advances. Delivery moves the net advances to Recognized Revenue.

## Booking completed does not always mean delivered

A booking becomes **Completed** when it is fully paid, even if the plot has not been handed over. The real handover marker is the **Delivery Date**.

A booking with a delivery date has been handed over. A completed booking without a delivery date is fully paid but still waiting for delivery.

Delivery cannot be undone. Check the customer and the plot before you confirm it.

## Access changes

- Project Manager is view-only for properties and milestones.
- Contractor is view-only for milestones.
- Sales can create pending payments but cannot verify them or open the Payments list.
- Management can view the user list but cannot create or change users.

## If you are unsure

Open the page for your work area. Most pages start with **Who can use this page** and end with common problems. If a menu link says you do not have permission, your role does not include that page.


---

<!-- guide-nav -->
Previous: [Access Matrix](19-access-matrix.md) | [Guide home](README.md) | Next: [Guide home](README.md)
