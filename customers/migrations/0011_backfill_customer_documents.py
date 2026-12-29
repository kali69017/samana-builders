"""Bring the single ``Customer.document`` into the new child table.

Without this the list on the customer page would start empty for every
customer who already has a document, and the file would look lost even though
the old field still points at it.

Only the *current* value can be recovered. Files superseded by an earlier
re-upload are orphans on disk with nothing recording which customer they
belonged to, so they stay unlisted — recovering those would mean guessing from
filenames, and attributing one customer's CNIC scan to another is worse than
leaving it out.
"""
import os

from django.db import migrations


def forwards(apps, schema_editor):
    Customer = apps.get_model('customers', 'Customer')
    CustomerDocument = apps.get_model('customers', 'CustomerDocument')

    created = 0
    for customer in Customer.objects.exclude(document='').exclude(document=None):
        name = customer.document.name if customer.document else ''
        if not name:
            continue
        if CustomerDocument.objects.filter(customer=customer, file=name).exists():
            continue
        CustomerDocument.objects.create(
            customer=customer,
            title=os.path.basename(name),
            file=name,
        )
        created += 1
    if created:
        print(f'  backfilled {created} customer document(s)')


def backwards(apps, schema_editor):
    """Drop only the rows this migration could have created.

    A row whose file matches the customer's `document` column is one of ours;
    anything uploaded through the new multi-upload screen is not, and must
    survive a rollback.
    """
    Customer = apps.get_model('customers', 'Customer')
    CustomerDocument = apps.get_model('customers', 'CustomerDocument')
    for customer in Customer.objects.exclude(document='').exclude(document=None):
        name = customer.document.name if customer.document else ''
        if name:
            CustomerDocument.objects.filter(customer=customer, file=name).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('customers', '0010_customerdocument'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
