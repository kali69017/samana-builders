from django.contrib.auth.models import User
from django.core.validators import FileExtensionValidator
from django.db import models
from django.db.models.fields.files import FieldFile
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from core.storage import protected_storage

# The route the gated download must be registered under. Named here because
# this module has to produce the URL (see `ReceiptFieldFile`) and the route
# itself lives in `expenses/urls.py`.
RECEIPT_DOWNLOAD_URL_NAME = 'expense_receipt_download'


class ReceiptFieldFile(FieldFile):
    """Returns the *gated* download URL instead of a public media URL.

    `ProtectedFileSystemStorage.url()` raises on purpose, which is right for
    `EmployeeDocument` (its template links the view by name) but would 500 the
    two expense pages, both of which render `expense.receipt_attachment.url`
    directly. Overriding it here means those templates keep working and can no
    longer emit a `/media/` link under any circumstances — the one failure mode
    this fix exists to remove.

    The URL keys on the **expense**, not the stored filename, so the view can
    authorise before it opens anything.
    """

    @property
    def url(self):
        self._require_file()   # an empty field still raises ValueError
        pk = self.instance.pk
        try:
            return reverse(RECEIPT_DOWNLOAD_URL_NAME, args=[pk])
        except NoReverseMatch:
            # The route is added centrally (it is a core/urls change, not a
            # model one). Until it lands, return the path it will occupy: a
            # 404 on a link is recoverable, a 500 on the expense list is not.
            return f'/expenses/{pk}/receipt/'


class ProtectedFileField(models.FileField):
    attr_class = ReceiptFieldFile


class Expense(models.Model):
    EXPENSE_TYPES = [
        ('internal', 'Internal'),
        ('external', 'External'),
        ('miscellaneous', 'Miscellaneous'),
    ]

    STATUS_CHOICES = [
        ('pending', 'Pending Approval'),
        ('approved', 'Approved'),
        ('paid', 'Paid'),
        ('rejected', 'Rejected'),
    ]

    METHOD_CHOICES = [
        ('cash', 'Cash'),
        ('bank_transfer', 'Bank Transfer'),
        ('cheque', 'Cheque'),
        ('online', 'Online'),
    ]

    project = models.ForeignKey(
        'properties.Project', on_delete=models.CASCADE,
        related_name='expenses', verbose_name='Project',
    )
    expense_account = models.ForeignKey(
        'finance.AccountHead', on_delete=models.PROTECT, null=True, blank=True,
        related_name='expenses_posted_to',
        help_text='Expense account under the Expenses root.',
    )
    paid_from = models.ForeignKey(
        'finance.AccountHead', on_delete=models.PROTECT, null=True, blank=True,
        related_name='expenses_paid_from',
        help_text='Cash or bank account used to pay this expense.',
    )
    description = models.TextField()
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    expense_type = models.CharField(max_length=20, choices=EXPENSE_TYPES, default='internal')
    paid_to = models.CharField(max_length=200, blank=True, verbose_name='Paid To')
    payment_method = models.CharField(
        max_length=20, choices=METHOD_CHOICES, default='cash',
        verbose_name='Payment Method',
        help_text='Determines the Cash/Bank ledger head the expense posts against.',
    )
    expense_date = models.DateField(default=timezone.localdate)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='expenses_created')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # ─── Expense approval workflow ─────────────────────────────────────────
    payment_reference = models.CharField(
        max_length=100, blank=True,
        verbose_name='Payment Reference / Cheque No.',
        help_text='Cheque No. / Bank Reference / Transaction ID for this expense.',
    )
    receipt_attachment = ProtectedFileField(
        # Stored outside MEDIA_ROOT: Caddy serves /media/* directly with
        # file_server, so a vendor invoice kept there was downloadable by URL
        # with no login at all, whatever the page's role gate said
        # (EXP-SEC-06). Same move as `hr.EmployeeDocument` (F31b). Reachable
        # only through the gated `expense_receipt_download` view.
        storage=protected_storage,
        upload_to='expenses/receipts/', blank=True, null=True,
        validators=[FileExtensionValidator(['pdf', 'png', 'jpg', 'jpeg', 'gif', 'webp'])],
        verbose_name='Receipt / Bill Attachment',
        help_text='Upload a scanned receipt, bill, or invoice as proof.',
    )
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default='pending',
        verbose_name='Approval Status', db_index=True,
    )
    approved_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='expenses_approved', verbose_name='Approved By',
    )
    approved_at = models.DateTimeField(null=True, blank=True, verbose_name='Approved At')

    def delete(self, *args, **kwargs):
        from finance.accounting import block_source_delete
        block_source_delete(self, 'Expense')
        return super().delete(*args, **kwargs)

    def __str__(self):
        return f"{self.expense_type.title()} · {self.amount} — {self.project.name}"

    @property
    def status_label(self):
        return self.get_status_display()

    def can_be_posted(self):
        """An expense may only hit the final ledger once approved/paid."""
        return self.status in ('approved', 'paid') and not self.status == 'rejected'

    def post_to_ledger(self, user=None):
        """Post through the central finance posting service (idempotent)."""
        from finance.accounting import post_expense
        return post_expense(self)

    def is_posted_to_ledger(self):
        from finance.models import Voucher
        return Voucher.objects.filter(
            reference_type='Expense', reference_id=self.pk,
        ).exists()

    class Meta:
        ordering = ['-expense_date', '-created_at']
        indexes = [
            models.Index(fields=['project', 'expense_date']),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name='expense_amount_positive',
            ),
        ]