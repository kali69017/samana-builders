# Bookings

A booking is the official sale of a plot to a customer. It links the customer, the plot, the sale price, the payment plan and every payment.

## Who can use this page

| Action | Who can do it |
|---|---|
| Open the full Bookings list and booking details | Management, Admin, Super Admin |
| Start a booking from a customer or plot page | Management, Admin, Super Admin. Sales and Staff should ask a manager in the current build. |
| Confirm, cancel, reopen, transfer or deliver a booking | Management, Admin, Super Admin |
| Download the booking invoice | Accounts, Management, Admin, Super Admin |
| Edit a booking | Management, Admin, Super Admin |
| Delete a booking | Management, Admin, Super Admin, and only when it has no payments |

## Booking statuses

| Status | Meaning |
|---|---|
| Pending | The booking is created but not yet confirmed. |
| Confirmed | Management has confirmed the booking. |
| Active | The booking is running and payments are being made. |
| Completed | The booking is fully paid or the plot has been delivered. Check the **Delivery Date** to see whether handover has happened. |
| Cancelled | The booking was cancelled. |

**Important:** **Completed** does not always mean delivered. A fully paid booking becomes Completed before handover. The **Delivery Date** is the real proof that the plot was handed over.

## Open the booking list

1. Click **Bookings** in the side menu.
2. The page shows the total amount, pending bookings and confirmed bookings.
3. Use the search box to find a booking by booking ID, customer name or plot number.
4. Use the status filter to narrow the list.
5. Click a booking to open its detail page.

## Create a booking

1. Open the **Customers** page and click **New Booking** on a customer, or open the booking form from the link your office uses.
2. Fill in the form.

| Field | What to enter |
|---|---|
| Customer | Choose an active customer. |
| Plot | Choose an available plot. A plot that is already booked cannot be chosen again. |
| Total amount | The sale price. It cannot be less than the plot total cost, including charges. |
| Advance paid | The holding deposit or advance received now. It must be at least the plot holding deposit and cannot be more than the total. |
| Source | Website, Walk-In, Referral, Agent or Other. |
| Agent | Optional. Choose the agent who brought the sale. |
| Notes | Optional internal notes. |
| Installment plan template | Optional. Choose a preset plan to create the schedule automatically. |

3. Click **Create Booking**.

**Access note:** In the current build, the booking list and booking detail are limited to Management and above. Sales and Staff should ask a manager to create or open the booking.

### What happens after you save

- The booking is created with status **Pending**.
- The plot becomes **Booked**.
- If you entered an advance, the system records a **pending payment** for that amount.
- The booking advance stays at **0** until that payment is verified.
- The installment plan is generated if you chose a template.

**Important:** Do not tell the customer that the advance is fully received until the payment shows **Verified** and a receipt exists.

### Price and deposit rules

- The total amount cannot be below the plot price plus development, lease and other charges.
- The advance must be at least the plot holding deposit.
- The advance cannot be more than the booking total.
- A booking with no verified advance cannot be confirmed.

## Open a booking

The booking detail page shows:

- Booking ID, customer, phone, plot, project, block and plot type.
- Original plot price, development charge, lease charge, other charges and total plot cost.
- Booking total, advance paid, pending verification amount, remaining balance and customer advances held.
- Delivery date, if delivered.
- Payment progress.
- Tabs for installments, payments and the booking timeline.

Use the buttons at the top for **Download Invoice**, **Edit Booking**, **Mark as Delivered**, **Confirm Booking**, **Cancel Booking** or **Reopen Booking**.

## Confirm a booking

1. Open a **Pending** booking.
2. Check that the advance payment has been verified.
3. Click **Confirm Booking**.
4. Confirm the action.

The status changes to **Confirmed**. The system prepares a confirmation email and, when a phone number exists, a WhatsApp message.

If the advance is still pending, ask the finance team to verify it first. The confirm button will refuse a booking with no verified advance.

## Edit a booking

1. Open the booking.
2. Click **Edit Booking**.
3. Change the fields you need.
4. Click **Update**.

**Important:** The **Advance Paid** box on the edit form can overwrite the verified balance. Leave it at the value shown. To correct money, use the payment page to record, reverse or refund it, then check the booking again. Do not type a new advance to fix the balance.

Be careful with the total amount, plot and customer. Change them only when the sale record is genuinely wrong.

## Cancel a booking

1. Open the booking.
2. Click **Cancel Booking**.
3. Choose a reason and add notes if needed.
4. Confirm.

The plot returns to **Available** and the booking becomes **Cancelled**.

**Important:** If the customer has verified payments that have not been refunded, the system refuses the cancellation. Create and process a refund first. This protects the customer's money.

## Reopen a cancelled booking

1. Open a cancelled booking.
2. Click **Reopen Booking**.
3. Confirm.

The booking returns to **Pending** and the plot becomes **Reserved**. If another active booking now uses the same plot, the system refuses to reopen.

## Transfer a booking

1. Open the booking.
2. Click **Transfer Booking**.
3. If the page shows a customer selector, choose the new customer, transfer fee and how previous payments are handled.
4. Confirm.

The booking moves to the new customer. The payment and receipt history stays with the booking.

**If the page has no customer selector:** the web form is incomplete in this build. Ask an administrator to complete the transfer.

## Mark a booking delivered

Delivery means the plot has been handed over to the customer. It is a major step.

1. Open a confirmed, active or completed booking.
2. Click **Mark as Delivered**.
3. Check the paid amount, unpaid amount and customer advances held.
4. Choose the delivery date. It can be today or an earlier date, but not a future date.
5. If there is an unpaid balance, tick the confirmation box to show that you accept delivery with money still owed.
6. Click **Mark as Delivered**.

What happens:

- The booking becomes **Completed**.
- The delivery date and the user who marked it are saved.
- The customer advances held for this booking are moved to recognized revenue in the money record.
- A delivery entry is written to the audit log.

**Important:** Delivery cannot be undone. Check the customer and the plot before you confirm.

## Download the invoice

1. Open the booking.
2. Click **Download Invoice**.
3. The invoice PDF opens or downloads.

The invoice shows the customer, booking, plot, total amount and payment details.

## Delete a booking

1. Open the booking.
2. Click **Delete**.
3. Confirm.

The system refuses the delete if the booking has any payment. Cancel the booking and process a refund instead.

## Good habits

- Verify the advance before confirming a booking.
- Check the plot total cost before you agree a sale price.
- Use the installment template if the customer has a standard plan.
- Look at **Pending Verification** on the booking page every day.
- Do not mark delivery until the handover is real. There is no undo.


---

<!-- guide-nav -->
Previous: [Properties](03-properties.md) | [Guide home](README.md) | Next: [Payments](05-payments.md)
