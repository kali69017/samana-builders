# Refunds

A refund returns money to a customer. It is used when a booking is cancelled, a customer overpaid, or money must be returned for another approved reason.

## Who can use this page

| Action | Who can do it |
|---|---|
| Open the Refunds list | Accounts, Management, Admin, Super Admin |
| Create a refund | Accounts, Management, Admin, Super Admin |
| Approve or reject a refund | Admin, Super Admin |
| Process an approved refund | Management, Admin, Super Admin |

If you click a button your role does not allow, the system returns to the refund list without making the change.

## Refund statuses

| Status | Meaning |
|---|---|
| Pending Approval | The refund request is waiting for an Admin or Super Admin. |
| Approved | The request is approved. The booking balance is reduced. The money has not been sent yet. |
| Processed | The money has been sent and the refund is posted to the money record. |
| Rejected | The request was refused. Nothing changes. |

## Refund reasons

Booking Cancellation, Overpayment, Booking Transfer and Other.

## Refund methods

Cash, Bank Transfer, Cheque, Online Payment, Easypaisa and Raast Transfer.

## Open the Refunds page

1. Click **Refunds** in the side menu.
2. The page shows the total number of refunds, the pending refunds and the total amount.
3. Use the status filter to narrow the list.
4. Each row shows the booking, customer, project, plot, amount, refund percentage, method, date, reason, supporting document and status.

## Create a refund

1. Click **Refunds**.
2. Click **+ New Refund**.
3. Fill in the form.

| Field | What to enter |
|---|---|
| Booking | Choose the booking that will receive the refund. |
| Paid from | Required. Choose the cash or bank account that will pay the money. |
| Amount | The amount to return. It cannot be more than the refundable amount. |
| Reason | Booking Cancellation, Overpayment, Booking Transfer or Other. |
| Refund method | Cash, Bank Transfer, Cheque, Online, Easypaisa or Raast. |
| Refund date | Optional. |
| Supporting document | Optional. A signed request or other proof. |
| Notes | Optional. |

4. Click **Save**.

The refund is created with status **Pending Approval**.

### Refundable amount

The refundable amount is the total of verified payments minus refunds that are not rejected. A pending or approved refund reduces the amount still available. The system refuses a refund larger than the refundable amount.

The system also blocks a very similar pending refund created within the last 60 seconds. This prevents a double click from creating two requests.

## Approve a refund

1. Open the Refunds page.
2. Find a **Pending Approval** refund.
3. Click **Approve**.

What happens:

- The status becomes **Approved**.
- The booking advance is reduced by the refund amount.
- The plot has not yet received the money back in the money record. That happens at the Process step.

## Reject a refund

1. Find a **Pending Approval** refund.
2. Click **Reject**.
3. Confirm.

The status becomes **Rejected**. There is no money effect.

## Process an approved refund

1. Find an **Approved** refund.
2. Click **Process**.
3. Confirm.

What happens:

- The status becomes **Processed**.
- The refund is posted to the money record exactly once.
- The money is treated correctly for the booking. Before delivery, the refund comes out of customer advances. On or after delivery, it comes out of revenue.

## Refunds and booking cancellation

A booking with verified money cannot be cancelled until the money is refunded. The usual order is:

1. Create the refund.
2. Get it approved.
3. Process the refund.
4. Cancel the booking.

The cancellation check looks at verified payments minus non-rejected refunds. If any verified money is still unrefunded, the system refuses the cancellation.

**Important:** An approved but unprocessed refund already satisfies the cancellation check. Process the refund before you cancel so the customer is not left waiting for money after the booking is closed.

## Important rules

- Approval and processing are separate steps. Do not tell the customer the money is sent until the refund is **Processed**.
- A refund cannot be larger than the verified money on the booking.
- A rejected refund has no effect.
- Do not delete a payment or a booking to fix a refund. Use the refund process.

## Common problems

| Message | What it means | What to do |
|---|---|---|
| Refund amount cannot exceed the refundable amount | The amount is larger than the verified money still available | Check the booking payments and existing refunds |
| Refund is already Approved or Processed | Someone already acted on it | Open the row and check the status |
| Only approved refunds can be processed | The refund has not been approved yet | Ask an Admin or Super Admin to approve it |
| This booking has unrefunded verified payments | The booking cannot be cancelled yet | Complete the refund process first |


---

<!-- guide-nav -->
Previous: [Installments](06-installments.md) | [Guide home](README.md) | Next: [Leads and Agents](08-leads-and-agents.md)
