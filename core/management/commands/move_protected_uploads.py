"""Move already-uploaded employee documents off the public media root.

`EmployeeDocument.file` now uses `core.storage.protected_storage`, which is
rooted at `PROTECTED_MEDIA_ROOT`. The database column holds a *relative* path,
so after that change Django looks for existing rows' files in the new root and
finds nothing — the rows survive, the files do not move themselves.

Run once per environment after deploying:

    python manage.py move_protected_uploads --dry-run
    python manage.py move_protected_uploads

Idempotent: a file already in the new location is left alone, and one missing
from both roots is reported rather than treated as an error, since a restored
database without its media volume is a real situation.
"""
import shutil
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Move employee documents from MEDIA_ROOT to PROTECTED_MEDIA_ROOT.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true',
                            help='Report what would move, change nothing.')

    def sources(self):
        """Every (label, queryset, field) whose files moved to the protected root.

        Expense receipts joined employee documents here (finding EXP-SEC-06):
        vendor invoices and payment proofs were served by Caddy's
        `handle /media/*` to anyone with the URL, with no login.
        """
        from expenses.models import Expense
        from hr.models import EmployeeDocument

        yield 'employee document', EmployeeDocument.objects.all(), 'file'
        yield ('expense receipt',
               Expense.objects.exclude(receipt_attachment='')
                              .exclude(receipt_attachment__isnull=True),
               'receipt_attachment')

    def handle(self, *args, **options):
        dry = options['dry_run']
        old_root = Path(settings.MEDIA_ROOT)
        new_root = Path(settings.PROTECTED_MEDIA_ROOT)
        moved = already = missing = 0

        for label, queryset, field in self.sources():
            for obj in queryset:
                name = getattr(obj, field).name
                if not name:
                    continue
                source, target = old_root / name, new_root / name
                if target.exists():
                    already += 1
                    continue
                if not source.exists():
                    missing += 1
                    self.stdout.write(self.style.WARNING(
                        f'  missing: {name} ({label} #{obj.pk})'))
                    continue
                if dry:
                    self.stdout.write(f'  would move: {name} ({label})')
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    # MOVE, never copy. A copy left under MEDIA_ROOT keeps the
                    # public URL alive and the hole open — which would make
                    # this command look like it had worked while changing
                    # nothing that matters.
                    shutil.move(str(source), str(target))
                    self.stdout.write(f'  moved: {name} ({label})')
                moved += 1

        verb = 'would move' if dry else 'moved'
        self.stdout.write(self.style.SUCCESS(
            f'{verb} {moved}; {already} already in place; {missing} missing.'))
        if missing and not dry:
            self.stdout.write(self.style.WARNING(
                'Missing files leave their rows in place — the download view '
                'returns 404 for them rather than erroring.'))
