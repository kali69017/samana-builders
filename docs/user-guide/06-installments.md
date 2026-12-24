# Installments

An installment plan is the payment schedule for a booking. The plan divides the remaining price into due dates. Each due date is one installment.

## Who can use this page

| Action | Who can do it |
|---|---|
| View plans and installments | Accounts, Management, Admin, Super Admin |
| Mark an installment paid | Accounts, Management, Admin, Super Admin |
| Reschedule an installment | Accounts, Management, Admin, Super Admin |
| Verify the payment created by mark paid | Accounts, Admin, Super Admin, with the same two-person rule as other payments |

## Installment statuses

| Status | Meaning |
|---|---|
| Pending | The due date has not arrived, or the installment is not yet paid. |
| Partial | Part of the amount has been paid. |
| Paid | The full amount has been paid and verified. |
| Overdue | The due date has passed and the amount is not fully paid. |

The screen may also show **Payment pending verification** when a payment for the installment is waiting for a second person.

**Note:** The system does not change a late installment from Pending to Overdue automatically. A late installment can still show Pending. Check the due date, and ask an administrator to correct the status if the report needs it.

## Open the plans

1. Click **Installment Plans** in the side menu.
2. The list shows each plan, its booking, customer, total installments and progress.
3. Use the search box to find a booking or customer.
4. Click a plan to open the schedule.

## Open a plan

The plan page shows:

- Booking and customer details.
- Total planned amount and total paid.
- Every installment with number, due date, amount, late fee, paid amount, pending amount, remaining amount and status.
- The reschedule history.

## Mark an installment paid

1. Open the plan.
2. Find the installment.
3. Click **Mark Paid**.
4. Confirm.

What happens:

- The system creates a **pending cash payment** for the remaining amount of that installment.
- The installment is not marked paid yet.
- The booking advance is not changed yet.
- The installment shows **Payment pending verification**.

**Important:** The web **Mark Paid** button records the payment as cash. If the customer paid into a bank account, use **Record a Payment** instead so the correct cash or bank account is posted.

The payment then follows the normal payment check process. When it is verified:

- The installment paid amount increases.
- The installment status becomes Paid or Partial.
- The booking advance increases.
- A receipt and a money entry are created.

**Important:** Mark Paid does not mean the money is verified. It only records that the customer paid. A second person must verify the payment.

### If mark paid is refused

- The installment already has a payment waiting for verification.
- The installment has no remaining amount.
- The payment type or amount is not allowed.

Check the payment list and the installment row before trying again.

## Reschedule an installment

Use this when a customer asks for more time.

1. Open the plan.
2. Find the installment.
3. Click **Reschedule**.
4. Choose the new due date.
5. Choose a reason.
6. Save.

The system records the old date, the new date, the reason and the user who approved the change. If the installment was Overdue, it returns to Pending.

Rescheduling does not change the amount. It only changes the due date.

## Late fees

A plan can have a late fee per day and a grace period. The late fee is added to the installment amount when the plan applies it. Check the installment row for the late fee amount.

## Plan templates

A plan template is a preset schedule for a project, for example 36 monthly installments with a fixed down payment percentage. When you create a booking, you can choose a template and the system generates the schedule.

## Common problems

| Message | What it means | What to do |
|---|---|---|
| A payment for this installment is already pending verification | Someone already recorded a payment | Open the Payments page and check the pending payment |
| This installment has no remaining amount | The installment is already fully paid | Check the paid amount and status |
| Only pending payments can be verified | The payment is already verified, rejected or reversed | Open the payment to see its status |
| The new due date is required | The reschedule form was saved without a date | Choose a date and save again |


---

<!-- guide-nav -->
Previous: [Payments](05-payments.md) | [Guide home](README.md) | Next: [Refunds](07-refunds.md)
