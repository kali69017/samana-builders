from django.db import models
from django.contrib.auth.models import User


class NotificationLog(models.Model):
    CHANNEL_CHOICES = [
        ('email', 'Email'),
        ('sms', 'SMS'),
        ('whatsapp', 'WhatsApp'),
    ]
    TYPE_CHOICES = [
        ('installment_reminder', 'Installment Reminder'),
        ('overdue_payment', 'Overdue Payment'),
        ('payment_confirmation', 'Payment Confirmation'),
        ('receipt_notification', 'Receipt Notification'),
        ('booking_notification', 'Booking Notification'),
        ('booking_approval', 'Booking Approval'),
        ('customer_welcome', 'Customer Welcome'),
        ('general', 'General'),
    ]
    STATUS_CHOICES = [
        ('queued', 'Queued'),
        ('sending', 'Sending'),
        ('pending', 'Pending'),
        ('sent', 'Sent'),
        # Provider switched off or recipient opted out: the send was deliberately
        # not attempted, so it must never be counted alongside real deliveries.
        ('skipped', 'Skipped'),
        ('failed', 'Failed'),
        ('unknown', 'Unknown'),
    ]

    # Widths are set by what the *writers* can produce, not by eyeballing.
    # `Customer.full_name` is two CharField(100)s and a space → 201, which
    # overflowed the old CharField(200); `Customer.email` is an EmailField,
    # whose ceiling is 254, which overflowed it too (NOTIF-EC-05). SQLite
    # ignores declared widths so neither showed up locally; PostgreSQL raises
    # DataError, and the hottest writer (`send_customer_welcome`) runs inside
    # the customer-create transaction, so it poisoned the customer save.
    recipient_name = models.CharField(max_length=255)
    recipient_contact = models.CharField(max_length=254)  # email or phone
    channel = models.CharField(max_length=20, choices=CHANNEL_CHOICES)
    notification_type = models.CharField(max_length=30, choices=TYPE_CHOICES)
    subject = models.CharField(max_length=300, blank=True)
    message = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='queued')
    error_message = models.TextField(blank=True)
    attempts = models.PositiveIntegerField(default=0)
    template_params = models.JSONField(default=dict, blank=True)
    provider_message_id = models.CharField(max_length=255, blank=True, help_text="Gateway message/delivery ID (e.g. SendPK messageid)")
    related_customer_id = models.CharField(max_length=20, blank=True)
    related_booking_id = models.CharField(max_length=20, blank=True)
    related_payment_id = models.CharField(max_length=20, blank=True, null=True, db_index=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    sending_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)

    # Clamped on write as a backstop to the widths above. The widths are sized
    # so this never fires for a value the app can legitimately produce — it
    # exists for the ones it cannot, and only on *log* text. This row records
    # that a message was sent; the business record it describes lives
    # elsewhere. Writers are spread across `notifications/services.py` and
    # `core/views.py`, several of them inside transactions that are doing
    # something far more important than logging, so a DataError here is always
    # the wrong trade against a truncated tail.
    # Free-text display fields only. The identifier columns
    # (`related_*_id`, `provider_message_id`) are deliberately excluded:
    # silently truncating a key would break the payment-dedupe constraint and
    # the WhatsApp delivery lookup, which is worse than an error that is at
    # least visible. None of them is written from inside a customer or payment
    # transaction.
    _CLAMPED_FIELDS = ('recipient_name', 'recipient_contact', 'subject')

    def _clamp_text_fields(self, update_fields=None):
        for name in self._CLAMPED_FIELDS:
            if update_fields is not None and name not in update_fields:
                continue
            value = getattr(self, name, None)
            if not isinstance(value, str):
                continue
            limit = self._meta.get_field(name).max_length
            if limit and len(value) > limit:
                setattr(self, name, value[:limit])

    def save(self, *args, **kwargs):
        update_fields = kwargs.get('update_fields')
        self._clamp_text_fields(
            None if update_fields is None else set(update_fields))
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.channel} to {self.recipient_name}: {self.subject or self.message[:50]}"

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status', 'channel']),
            models.Index(fields=['notification_type']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['notification_type', 'related_payment_id', 'channel'],
                name='uniq_notification_payment_channel',
            ),
        ]


class NotificationPreference(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='notification_prefs')
    email_enabled = models.BooleanField(default=True)
    sms_enabled = models.BooleanField(default=False)
    whatsapp_enabled = models.BooleanField(default=True)
    installment_reminders = models.BooleanField(default=True)
    overdue_payments = models.BooleanField(default=True)
    payment_confirmations = models.BooleanField(default=True)
    booking_notifications = models.BooleanField(default=True)

    def __str__(self):
        return f"Preferences for {self.user.username}"
