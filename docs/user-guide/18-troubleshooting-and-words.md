# Troubleshooting and Words

This page lists common messages and explains the words used in the ERP.

## Common messages

| Message | What it means | What to do |
|---|---|---|
| You do not have permission to access this page | Your role does not include that page | Ask an administrator to check your role |
| Account locked | Too many wrong passwords | Wait 15 minutes, then try again or ask an administrator |
| CNIC must be exactly 13 digits | The identity number is not the right length | Type or paste only the 13 digits |
| Phone must be in format +92-300-1234567 | The phone number is missing the country code or dashes | Use the full format |
| A customer with this CNIC already exists | A duplicate customer record was found | Search for the customer and open the existing record |
| Cannot delete a customer with bookings or ledger history | The customer has money or booking records | Mark the customer inactive instead |
| Cannot delete a booking that has payments | The booking has payment history | Cancel the booking and process a refund |
| Cannot confirm booking: no advance payment has been recorded | The booking has no verified advance | Verify the advance payment first |
| Only pending payments can be verified | The payment is already verified, rejected or reversed | Open the payment and check its status |
| You cannot verify a payment you created | The two-person rule is active | Ask another Accounts, Admin or Super Admin user to verify it |
| Refund amount cannot exceed the refundable amount | The refund is larger than the verified money available | Check the payments and existing refunds |
| Only approved refunds can be processed | The refund is still pending approval | Ask an Admin or Super Admin to approve it |
| This booking has unrefunded verified payments | The booking still holds customer money | Complete the refund process before cancelling |
| A project must have at least one phase unless its status is Coming Soon | The project has no phases | Add a phase or change the status to Coming Soon |
| Holding deposit must be greater than 0 | The plot has no token amount | Enter a holding deposit |
| Phase capacity reached | The phase already has its full number of plots | Add a new phase or increase the phase total |
| Plot is booked or sold and cannot be edited | The plot is already in a sale | Do not edit the plot. Use the booking record |
| Cannot delete a project that has plots | Plots are linked to the project | Remove or move the plots, or mark the project inactive |
| Cannot delete a plot that has bookings or reservations | The plot has history | Keep the plot and cancel or move the booking |
| Cannot delete an employee with payroll history | Salary slips exist for the employee | Set the status to Resigned or Terminated |
| Only approved company expenses or project costs can be paid | The company expense or project cost is still pending | Approve it first |
| A paid expense is already posted and cannot be changed | The money record is locked | Correct with a new entry, not by editing the paid expense |
| A payment with a posted voucher cannot be deleted | The payment is already in the money record | Do not delete it. Reverse the payment or process a refund |
| This booking has already been delivered | Delivery was recorded earlier | Check the Delivery Date. Delivery cannot be undone |
| Only a manual voucher can be deleted | The voucher came from a payment, expense, refund, salary or delivery | Correct the source record instead |
| AI is not configured | The AI service key is missing or the feature is off | Ask an administrator to check the AI settings |
| No customer profile is linked to this account | A staff user opened the customer portal | Use the staff ERP, or link the account to a customer |

## Who to ask

| Problem | Ask |
|---|---|
| I cannot see a page or button | Your administrator or manager |
| I forgot my password | Use Forgot Password, or ask an administrator |
| A payment is waiting for verification | Accounts, Admin or Super Admin |
| A refund needs approval | Admin or Super Admin |
| A refund needs processing | Management, Admin or Super Admin |
| A booking needs confirmation or delivery | Management, Admin or Super Admin |
| A salary or payroll problem | HR or Accounts |
| A backup or restore problem | Admin or Super Admin |
| The AI tools do not work | Admin or Super Admin |
| The website or a lead form is broken | Sales or Admin |

## Word list

| Word | Simple meaning |
|---|---|
| Advance | Money paid before the full sale is complete. |
| Agent | An outside sales person or dealer who brings buyers. |
| Asset | Something the company owns, such as cash or bank money. |
| Booking | The sale of a plot to a customer, with a price and payment plan. |
| CNIC | The Pakistani identity card number. The ERP uses 13 digits. |
| Collected | Money received from customers and verified by the finance team. |
| Credit | One side of a money entry. It records where money came from or a liability. |
| Customer advance | Money received before delivery. It is held for the customer until delivery or refund. |
| Debit | One side of a money entry. It records where money went or an asset. |
| Delivery | The handover of the plot to the customer. Delivery moves customer advances to revenue. |
| Expense | Money spent to run the business or build a project. |
| Installment | One due date in a payment plan. |
| Ledger | The official money record made of posted vouchers. |
| Liability | Something the company owes, such as customer advances or supplier bills. |
| Nominee | The person a customer names as their family contact or beneficiary. |
| Pending verification | A payment is recorded but a second person has not checked it yet. It is not official. |
| Phase | A part of a project, such as Phase 1 or Phase 2. |
| Plot | The piece of land or unit that is sold. |
| Project | A housing scheme or building development. |
| Receipt | The proof of a verified payment. |
| Recognized revenue | Money counted as a sale because the plot has been delivered. |
| Refund | Money returned to a customer. |
| Revenue | Money earned from sales. |
| Voucher | One entry in the money record with two matching sides. |

## A final safety reminder

If you are unsure, stop and ask. A wrong delete, a wrong delivery or a wrong payment can be hard to undo. The system keeps history, so the safe path is usually to cancel, reverse, refund or deactivate rather than delete.


---

<!-- guide-nav -->
Previous: [Portal and Website](17-portal-and-website.md) | [Guide home](README.md) | Next: [Access Matrix](19-access-matrix.md)
