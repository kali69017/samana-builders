# Notifications

The Notification Center shows the messages the system has sent or tried to send to customers. Messages are sent automatically by the system. There is no manual send form on this page.

## Who can use this page

Management, Admin and Super Admin can open the Notification Center.

- Admin and Super Admin see all notification logs.
- Management users see only the logs they created.

## Channels

The system can send:

- Email
- SMS
- WhatsApp

## Notification types

| Type | When it is used |
|---|---|
| Installment Reminder | Before an installment is due |
| Overdue Payment | When an installment is late |
| Payment Confirmation | After a payment is verified |
| Receipt Notification | When a receipt is ready |
| Booking Notification | When a booking is created |
| Booking Approval | When a booking is confirmed |
| Customer Welcome | When a customer record is created |
| General | Other messages |

## Statuses

| Status | Meaning |
|---|---|
| Queued | Waiting in the sending queue |
| Sending | A background worker is sending it now |
| Pending | Waiting, or waiting for another try after a temporary problem |
| Sent | The message service accepted the message |
| Skipped | Not sent. The most common reason is that the customer is marked **Do not message**. |
| Failed | The message service refused the message or an error occurred |
| Needs check | The message service did not give a clear result. Check the service account before resending. |

## Open the Notification Center

1. Click **Notifications** under Administration.
2. The top cards show total sent, sent, pending, skipped, failed and needs check.
3. Use the filters for channel, type and status.
4. The table shows the channel, recipient, contact, customer, booking, type, subject, status, error, sent time and created time.

Contact details are masked for users who are not Admin or Super Admin.

## The do not contact rule

A customer can be marked **Do not message**.

When that switch is on:

- The system does not send email, SMS or WhatsApp messages to that customer.
- The check runs before a message is added to the waiting list and again before it is sent.
- A waiting message is skipped and the log shows **Skipped**.
- The customer shows a red **Do not message** badge in the Customers page.

To change the setting, open the customer profile and use **Message Settings**. Only Management and above can change it.

**Important:** Do not contact means all channels and all message types. There is no separate SMS-only or email-only block.

## Retry and waiting list

The system keeps messages in a waiting list and sends them in the background. If a message service has a temporary problem, the message may be tried again later. A failed message keeps the error text so you can see what happened.

## Good habits

- Check the Notification Center after a busy payment day.
- If a customer says they did not receive a message, check the status first.
- If the status is **Needs check**, look at the message service account before sending again.
- Respect the **Do not message** setting. It is a customer instruction, not a suggestion.


---

<!-- guide-nav -->
Previous: [HR](12-hr.md) | [Guide home](README.md) | Next: [AI Tools](14-ai.md)
