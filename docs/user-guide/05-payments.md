# Payments

The Payments page records money received from customers. It also records the second-person check that makes a payment official.

## Who can use this page

| Action | Who can do it |
|---|---|
| Open the Payments list and payment details | Accounts, Management, Admin, Super Admin |
| Record a payment | Accounts, Management, Admin, Super Admin |
| Verify a payment | Accounts, Admin, Super Admin |
| Reject, bounce or reverse a payment | Admin, Super Admin |
| View and print a receipt | Accounts, Management, Admin, Super Admin |

Sales users can record a payment entry only when a direct link is provided. They cannot open the Payments list. A payment recorded by Sales still waits for verification. After saving, Sales is returned to the Dashboard. Ask Accounts or a manager to verify the payment.

**Important:** A person cannot verify a payment they created, unless that person is a Super Admin. This is the two-person check.

## Payment statuses

| Status | Meaning |
|---|---|
| Draft | Started but not sent for checking. |
| Pending Verification | Waiting for a second person to check it. |
| Under Clearing | The bank or cheque is still clearing. |
| Verified | Checked and official. The receipt and money record are created. |
| Rejected | Refused. A pending payment has no money effect. A verified payment gets a reversal. |
| Bounced | A cheque did not clear. A pending payment has no money effect. A verified payment gets a reversal. |
| Reversed | A verified payment was undone. A reversal entry is posted. |
| Partially Applied | Part of the money has been used. |

## Payment methods

Cash, Bank Transfer, Cheque, Online Payment, JazzCash, Easypaisa and Raast Transfer.

## Payment types

Down Payment, Installment, Full Payment, Advance, Final Payment, Late Fee, Adjustment and Other.

## Open the Payments page

1. Click **Payments** in the side menu.
2. The page shows the number of payments, the total amount and the amount received this month.
3. Use the filters for status, method, type, customer and search.
4. Click a payment to open its detail page.

The list shows the payment ID, booking, customer, amount, method, date and status.

## Record a payment

1. Click **Payments**.
2. Click **+ Record Payment**.
3. Fill in the form.

| Field | What to enter |
|---|---|
| Booking | Choose the booking that received the money. Only pending, confirmed and active bookings are shown. |
| Installment | Optional. If the money is for a specific installment, choose it. It must belong to the chosen booking. |
| Received into | Required. Choose the cash or bank account that received the money. |
| Amount | The amount received. It must be more than zero. |
| Payment date | The date the money was received. |
| Payment method | Cash, Bank Transfer, Cheque, Online, JazzCash, Easypaisa or Raast. |
| Payment type | Down Payment, Installment, Full Payment, Advance, Final Payment, Late Fee, Adjustment or Other. |
| Reference number | Optional. Bank transaction ID, cheque number or other reference. |
| Bank name | Required for a cheque. |
| Cheque number | Required for a cheque. |
| Cheque date | Optional. |
| Notes | Optional. |
| Attachment | Optional. A photo of the receipt, cheque or payment screenshot. |

4. Click **Save Payment**.

The payment is saved as **Pending Verification**.

### What a pending payment does

A pending payment:

- Does not increase the booking advance.
- Does not mark an installment as paid.
- Does not create a receipt.
- Does not post to the money record.
- Does count in the booking **Pending Verification** amount.

This is deliberate. Money is not official until a second person checks it.

### Duplicate protection

If the same booking, amount, date and method are entered twice within 60 seconds, the system warns about a possible duplicate and does not save the second one. Check the payment list before you try again.

### Cheque payments

For a cheque, you must enter the cheque number and bank name. If the cheque does not clear, use **Bounce**.

## Verify a payment

1. Open a payment with status **Pending Verification**.
2. Check the customer, booking, amount, date, method and attachment.
3. Click **Verify**.
4. Confirm the action.

What happens:

- The status becomes **Verified**.
- The payment is added to the booking advance.
- If the payment is linked to an installment, the installment paid amount is updated.
- A receipt is created with a receipt number.
- A money entry (voucher) is posted.
- The customer can receive a payment confirmation message, unless they are marked **Do not message**.

**Important:** Before delivery, a verified payment is held as a customer advance. On or after the delivery date, it is counted as revenue. The system chooses the correct treatment from the delivery date.

### If you cannot verify

- You created the payment and you are not a Super Admin. Ask another Accounts, Admin or Super Admin user to verify it.
- The payment is no longer pending. The system will show its current status.
- You do not have the verifier role. Management can record payments but cannot verify them.

## Reject a payment

1. Open a pending or draft payment.
2. Click **Reject**.
3. Confirm.

The payment becomes **Rejected**. The booking advance, installment paid amount, receipt and money record do not change. Add a note if you need to explain why.

## Bounce a cheque

1. Open a pending cheque payment.
2. Type the bounce reason.
3. Click **Bounce**.
4. Confirm.

The payment becomes **Bounced**. A pending payment had no money effect, so the balances do not change. If the cheque was already verified, use **Reverse** instead.

## Reverse a verified payment

Use this when a verified payment was wrong, duplicated or returned by the bank.

1. Open the verified payment.
2. Click **Reverse Payment**.
3. Confirm.

What happens:

- The payment becomes **Reversed**.
- The original receipt stays in history as proof of the original entry. Its number is not reused. The reversal is recorded separately.
- A reversal entry is posted to the money record.
- The booking and installment balances are recalculated from the remaining verified payments.

**Important:** Only a verified payment can be reversed. You cannot reverse a pending payment.

### Reject, bounce or reverse?

| Action | Use it when | Money effect |
|---|---|---|
| Reject | The payment is wrong, duplicate or was never received, and it is still pending | None. The payment never reached the Ledger |
| Bounce | A cheque did not clear and the payment is still pending | None. The payment never reached the Ledger |
| Reverse | A verified payment was wrong, duplicated or returned by the bank | A reversal entry is posted. The original receipt stays in history |

If a cheque was already verified and then bounces, use **Reverse**. Do not use **Bounce** on a verified payment.

## Receipts

A receipt is created automatically when a payment is verified.

1. Open the verified payment.
2. Click the receipt link or **View Receipt**.
3. Use the print or download button to save the PDF.

The receipt shows the company details, customer, booking, plot, amount, amount in words and receipt number. Receipt numbers follow the fiscal year and are not reused.

## Payment detail page

The payment detail page shows:

- Status and who recorded it.
- Who verified it and when.
- Amount and payment date.
- Customer and booking information.
- Pricing summary and payment progress.
- Payment method details.
- Attachments.
- The installment schedule.
- The verification actions available to your role.

## Good habits

- Record the payment on the day it is received.
- Attach the bank slip or cheque image.
- Check the booking and amount before saving.
- Ask a second person to verify. Do not share a login to get around the check.
- Print or send the receipt only after verification.


---

<!-- guide-nav -->
Previous: [Bookings](04-bookings.md) | [Guide home](README.md) | Next: [Installments](06-installments.md)
