"""CSV bulk import for plot inventory.

Every row is validated through ``PlotForm`` so the importer inherits the real
business rules (size conversion, phase/project consistency, price auto-fill from
the phase rate, holding-deposit bounds) rather than re-implementing them. Two
checks that ``PlotForm`` cannot make on its own are layered on top, because the
form only ever sees one row against the saved database:

* **in-batch duplicates** — two rows in the same file claiming the same
  ``(project, block, plot_number)``;
* **cumulative phase capacity** — the form compares ``existing + 1`` against
  ``phase.total_plots``, which would let a file of 50 rows into a phase with
  room for 5.

Nothing is written during parsing. ``parse_plot_csv`` returns a verdict per row
and the caller decides whether to commit.
"""
import csv
import io
from decimal import Decimal, InvalidOperation

from django.db import transaction

from .models import Plot

#: Column order used by the downloadable template. ``plot_number`` is the only
#: strictly required column; the rest fall back to the model/phase defaults.
CSV_COLUMNS = [
    'plot_number', 'block', 'street_number', 'phase_number', 'plot_type',
    'size_unit', 'size_value', 'price', 'holding_deposit',
    'development_charge', 'lease_charge', 'other_charges',
    'status', 'is_corner', 'is_park_facing', 'facing_direction', 'description',
]

#: Columns the form handles. The three charge fields are absent from PlotForm
#: entirely, so the importer validates and assigns them itself.
CHARGE_COLUMNS = ['development_charge', 'lease_charge', 'other_charges']

TRUE_VALUES = {'1', 'true', 'yes', 'y', 't'}
FALSE_VALUES = {'', '0', 'false', 'no', 'n', 'f'}

MAX_ROWS = 2000


class PlotImportError(Exception):
    """The file itself is unusable (bad encoding, no header, too many rows)."""


def template_csv():
    """The header-only template offered for download on the upload page."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CSV_COLUMNS)
    # One illustrative row so the expected formats are self-evident.
    writer.writerow([
        'A-101', 'A', '12', '1', 'residential',
        'marla', '5', '2500000', '250000',
        '50000', '25000', '0',
        'available', 'no', 'yes', 'N', 'Corner plot near the park',
    ])
    return buffer.getvalue()


def _norm(value):
    return (value or '').strip()


def _parse_bool(raw, field, errors):
    text = _norm(raw).lower()
    if text in TRUE_VALUES:
        return True
    if text in FALSE_VALUES:
        return False
    errors.append(f'{field}: "{raw}" is not a yes/no value.')
    return False


def _parse_decimal(raw, field, errors, default=None):
    text = _norm(raw)
    if not text:
        return default
    try:
        return Decimal(text)
    except (InvalidOperation, ValueError):
        errors.append(f'{field}: "{raw}" is not a number.')
        return default


def _read_rows(upload):
    """Decode the upload and return ``(fieldnames, rows)``.

    A thin adapter over :func:`core.spreadsheets.read_table`, which handles both
    CSV and `.xlsx`. The reader lives in `core` because the attendance importer
    needs exactly the same thing, and a second copy would mean a second set of
    the date/float coercion edge cases.

    `SpreadsheetError` is re-raised as `PlotImportError` so callers —
    `core/views_plot_import.py` in particular — keep catching one exception type.
    """
    from core.spreadsheets import SpreadsheetError, read_table

    try:
        return read_table(
            upload, required_columns=('plot_number',), max_rows=MAX_ROWS)
    except SpreadsheetError as exc:
        raise PlotImportError(str(exc)) from exc


def parse_plot_csv(upload, project):
    """Validate every row of ``upload`` against ``project``. Writes nothing.

    Returns a dict with ``rows`` (one entry per CSV data row, each carrying
    ``row_number``, ``plot_number``, ``display``, ``errors`` and — when valid —
    ``cleaned``), plus ``valid_count``, ``error_count`` and ``columns``.
    """
    from .forms import PlotForm  # local import: forms imports models

    fieldnames, raw_rows = _read_rows(upload)

    phases = {str(p.phase_number): p for p in project.phases.all()}
    # Capacity and duplicates accumulate across the batch.
    phase_remaining = {
        str(p.phase_number): max(p.total_plots - p.plots.count(), 0)
        for p in project.phases.all()
    }
    seen_keys = set()

    results = []
    valid_count = 0
    # `read_table` returns Row(number, values) and already skips blank rows, so
    # the reported line number stays true to the source file instead of being
    # re-derived from the surviving rows' position.
    for row in raw_rows:
        index, raw = row.number, row.values
        errors = []
        plot_number = _norm(raw.get('plot_number'))
        block = _norm(raw.get('block'))

        if not plot_number:
            errors.append('plot_number: required.')

        # ── phase ────────────────────────────────────────────────────────────
        phase = None
        phase_key = _norm(raw.get('phase_number'))
        if phase_key:
            phase = phases.get(phase_key)
            if phase is None:
                errors.append(
                    f'phase_number: "{phase_key}" is not a phase of {project.name}. '
                    f'Known phases: {", ".join(sorted(phases)) or "none"}.')
        elif phases:
            errors.append(
                'phase_number: required — this project has phases '
                f'({", ".join(sorted(phases))}).')

        # ── in-batch duplicate ───────────────────────────────────────────────
        key = (block, plot_number)
        if plot_number and key in seen_keys:
            errors.append(
                f'plot_number: "{plot_number}" appears more than once in this file '
                f'for block "{block or "(none)"}".')
        elif plot_number:
            seen_keys.add(key)

        # ── charges (absent from PlotForm, so validated here) ────────────────
        charges = {}
        for column in CHARGE_COLUMNS:
            value = _parse_decimal(raw.get(column), column, errors, default=Decimal('0'))
            if value is not None and value < 0:
                errors.append(f'{column}: cannot be negative.')
                value = Decimal('0')
            charges[column] = value or Decimal('0')

        # ── booleans ─────────────────────────────────────────────────────────
        is_corner = _parse_bool(raw.get('is_corner'), 'is_corner', errors)
        is_park_facing = _parse_bool(raw.get('is_park_facing'), 'is_park_facing', errors)

        facing = _norm(raw.get('facing_direction')).upper()
        valid_facings = {code for code, _ in Plot.FACING_CHOICES}
        if facing and facing not in valid_facings:
            errors.append(
                f'facing_direction: "{facing}" is not one of '
                f'{", ".join(sorted(valid_facings))}.')
            facing = ''

        status = _norm(raw.get('status')).lower() or 'available'
        if status not in Plot.CREATABLE_STATUSES:
            errors.append(
                f'status: "{status}" cannot be set on import. Allowed: '
                f'{", ".join(Plot.CREATABLE_STATUSES)}.')
            status = 'available'

        # ── delegate the rest to PlotForm ────────────────────────────────────
        form_data = {
            'plot_number': plot_number,
            'project': project.pk,
            'phase': phase.pk if phase else '',
            'block': block,
            'street_number': _norm(raw.get('street_number')),
            'plot_type': _norm(raw.get('plot_type')).lower() or 'residential',
            'size_unit': _norm(raw.get('size_unit')).lower() or 'marla',
            'size_value': _norm(raw.get('size_value')),
            'price': _norm(raw.get('price')),
            'holding_deposit': _norm(raw.get('holding_deposit')),
            'status': status,
            'is_corner': is_corner,
            'is_park_facing': is_park_facing,
            'facing_direction': facing,
            'description': _norm(raw.get('description')),
        }
        form = PlotForm(form_data)
        # PlotForm.clean() auto-fills a blank price from the phase's rate per
        # marla, but `price` is a required field, so that branch can never be
        # reached through the web form. Relaxing it on this instance only lets
        # the importer use the existing logic instead of duplicating it, and
        # leaves the plot-create screen's behaviour untouched. A row with
        # neither a price nor a phase rate still fails in clean().
        form.fields['price'].required = False
        cleaned = None
        if form.is_valid():
            cleaned = dict(form.cleaned_data)
            cleaned.pop('size_unit', None)
            cleaned.pop('size_value', None)
            cleaned.pop('features', None)
            cleaned.update(charges)
        else:
            for field, field_errors in form.errors.items():
                label = 'row' if field == '__all__' else field
                for message in field_errors:
                    # PlotForm's own capacity message is replaced below with a
                    # batch-aware one; suppressing it avoids a confusing pair.
                    if 'Phase capacity reached' in message:
                        continue
                    errors.append(f'{label}: {message}')

        # ── cumulative phase capacity ────────────────────────────────────────
        if phase is not None and phase_key in phase_remaining:
            if phase_remaining[phase_key] <= 0:
                errors.append(
                    f'phase_number: phase {phase_key} is full — it allows '
                    f'{phase.total_plots} plots in total.')
            else:
                phase_remaining[phase_key] -= 1

        ok = not errors and cleaned is not None
        if ok:
            valid_count += 1
        results.append({
            'row_number': index,
            'plot_number': plot_number or '(blank)',
            'block': block,
            'display': {
                'plot_number': plot_number or '(blank)',
                'block': block or '—',
                'phase': phase_key or '—',
                'size': _norm(raw.get('size_value')) or '—',
                'price': (cleaned or {}).get('price') or _norm(raw.get('price')) or '—',
                'status': status,
            },
            'errors': errors,
            'cleaned': cleaned if ok else None,
            'ok': ok,
        })

    return {
        'rows': results,
        'valid_count': valid_count,
        'error_count': len(results) - valid_count,
        'total_count': len(results),
        'columns': fieldnames,
    }


@transaction.atomic
def commit_plot_rows(parsed, project, user=None):
    """Create a Plot for every valid row. Returns ``(created, failed, errors)``.

    Atomic: a database-level failure (a race on the unique constraint, say)
    rolls the whole import back rather than leaving the inventory half-loaded.
    """
    created = 0
    errors = []
    for row in parsed['rows']:
        if not row['ok']:
            continue
        fields = dict(row['cleaned'])
        fields['project'] = project
        try:
            Plot.objects.create(**fields)
            created += 1
        except Exception as exc:  # unique-constraint race, bad choice value...
            errors.append(f'Row {row["row_number"]} ({row["plot_number"]}): {exc}')
    if errors:
        raise PlotImportError(
            'Import rolled back — no plots were created. ' + ' | '.join(errors))
    failed = parsed['error_count']
    return created, failed, errors
