"""Expire reservations whose window has closed, and release their plots.

``Reservation`` has always had an ``expires_at`` column and an ``expired``
status, but nothing ever acted on the date: the only writer of that status was
``ReservationViewSet.convert``, which sets it when the plot turns out to have
been taken in the meantime. A reservation that simply lapsed stayed ``active``
and left its plot ``reserved`` forever, so that inventory could never be sold
again.

The careful part is the plot, not the reservation. The reservation is pure
bookkeeping and is always moved to ``expired``. The plot is released **only**
when it is still ``reserved`` *for this reservation* — if it has since been
booked or sold, or another reservation still holds it, it is left exactly as
it is. Getting that wrong would be far worse than the bug being fixed: it would
re-list a plot somebody has already bought.

Idempotent: a second pass finds nothing, because the first one moved the rows
out of ``active``. Safe to run as often as you like.

    python manage.py expire_reservations --dry-run   # report only
    python manage.py expire_reservations             # expire and release
"""
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from bookings.models import Reservation
from properties.models import Plot


class Command(BaseCommand):
    help = (
        'Mark active reservations past their expires_at as expired and return '
        'their plots to available. Idempotent; safe to re-run.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run', action='store_true',
            help='Report what would change without writing anything.',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        now = timezone.now()

        due = list(
            Reservation.objects.filter(status='active', expires_at__lt=now)
            .select_related('plot', 'customer')
            .order_by('expires_at', 'pk')
        )

        if not due:
            self.stdout.write('0 reservations due to expire.')
            return

        released = 0
        held = 0
        for reservation in due:
            if dry_run:
                would_release = self._plot_is_still_held_by(reservation, reservation.plot)
                released += 1 if would_release else 0
                held += 0 if would_release else 1
                self.stdout.write(
                    f'  [dry-run] {self._describe(reservation)} -> expired; '
                    + ('plot released' if would_release
                       else f'plot left {reservation.plot.status} ({self._why_held(reservation)})')
                )
                continue

            did_release = self._expire(reservation)
            released += 1 if did_release else 0
            held += 0 if did_release else 1
            self.stdout.write(
                f'  {self._describe(reservation)} -> expired; '
                + ('plot released' if did_release else 'plot left as is')
            )

        prefix = '[dry-run] ' if dry_run else ''
        summary = (
            f'{prefix}{len(due)} reservation(s) expired, {released} plot(s) '
            f'released, {held} plot(s) left untouched.'
        )
        self.stdout.write(self.style.SUCCESS(summary))

    # ── helpers ─────────────────────────────────────────────────────────────
    def _describe(self, reservation):
        return (
            f'Reservation {reservation.pk} ({reservation.customer.full_name}, '
            f'plot {reservation.plot.plot_number}, expired '
            f'{timezone.localtime(reservation.expires_at):%Y-%m-%d %H:%M})'
        )

    def _other_live_reservations(self, reservation):
        """Active reservations on the same plot that have NOT lapsed."""
        return Reservation.objects.filter(
            plot_id=reservation.plot_id, status='active', expires_at__gte=timezone.now(),
        ).exclude(pk=reservation.pk)

    def _plot_is_still_held_by(self, reservation, plot):
        """True when releasing this plot is safe.

        Two ways it is not: the plot has moved on (booked, sold, already
        available, cancelled), or a second reservation is still live on it.
        """
        if plot.status != 'reserved':
            return False
        return not self._other_live_reservations(reservation).exists()

    def _why_held(self, reservation):
        if reservation.plot.status != 'reserved':
            return f'plot is {reservation.plot.status}'
        return 'another reservation still holds it'

    def _expire(self, reservation):
        """Expire one reservation, releasing its plot when that is still safe.

        The plot row is locked and re-read inside the transaction, so a booking
        landing concurrently either wins the lock first (and we then see
        ``booked`` and leave it) or waits for us.
        """
        with transaction.atomic():
            plot = Plot.objects.select_for_update().get(pk=reservation.plot_id)
            updated = Reservation.objects.filter(
                pk=reservation.pk, status='active').update(status='expired')
            if not updated:
                # Another pass (or a conversion) got here first.
                return False
            reservation.status = 'expired'
            if not self._plot_is_still_held_by(reservation, plot):
                return False
            plot.status = 'available'
            plot.save(update_fields=['status', 'updated_at'])
            return True
