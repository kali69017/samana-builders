"""Read an uploaded CSV or Excel file into plain string rows.

One reader, shared by every importer, so `.xlsx` support is implemented once.
The plot importer (`properties.importers`) and the attendance importer
(`hr.importers`) both consume it; a second copy would mean a second set of the
float-formatting and date-coercion edge cases below, and the two would drift the
moment one of them was fixed.

Deliberately model-free — it imports only the standard library and `openpyxl` —
so `properties → core.spreadsheets` and `hr → core.spreadsheets` are both leaf
edges and no import cycle appears. `payments.pdf_utils` is the same shape: a
cross-app utility with no Django model imports.

**Everything comes back as a string**, exactly as `csv.DictReader` would have
produced it, because the downstream validation is written against form fields
that expect strings. Getting that conversion right is most of this module —
see `_cell_text`.
"""
import csv
import io
import re
import zipfile
from collections import namedtuple
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

#: A parsed row plus the 1-based line it came from, so an error message can
#: point at the real line even though blank rows are skipped.
Row = namedtuple('Row', 'number values')

#: An xlsx is a zip; a legacy .xls is an OLE2 compound file.
_XLSX_MAGIC = b'PK\x03\x04'
_XLS_MAGIC = b'\xd0\xcf\x11\xe0'

_TEXT_ENCODINGS = ('utf-8-sig', 'utf-8', 'cp1252', 'latin-1')


class SpreadsheetError(Exception):
    """The file as a whole is unusable. Row-level problems are not this."""


def _norm_header(name):
    """`' Employee ID '`, `'employee-id'` and `'Employee  ID'` all -> `employee_id`."""
    text = (name or '').replace('﻿', '').strip().lower()
    text = re.sub(r'[\s\-]+', '_', text)
    return text


def _cell_text(value):
    """Render one cell the way a CSV would have held it.

    openpyxl hands back real Python objects, so without this a spreadsheet and
    a CSV carrying the same data validate differently:

    * `5` arrives as int and `5.0` as float — both must render ``'5'``, because
      ``'5.0'`` fails a field expecting an integer and ``'1E+3'`` (which
      ``str(Decimal)`` produces) fails every numeric field.
    * a date cell arrives as ``datetime.datetime``, whose ``str()`` is
      ``'2026-01-05 00:00:00'`` — not something a date field will parse.
    * ``bool`` is a **subclass of int**, so it has to be tested first or
      ``True`` renders as ``'1'``.
    """
    if value is None:
        return ''
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, bool):
        return 'yes' if value else 'no'
    if isinstance(value, datetime):
        if value.time() == time(0, 0):
            return value.date().isoformat()
        return value.isoformat(' ')
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return value.isoformat()
    if isinstance(value, int):
        return str(value)
    if isinstance(value, (float, Decimal)):
        try:
            # str() first so a binary float's noise is not inherited;
            # format(..., 'f') so normalize() cannot emit exponent form.
            return format(Decimal(str(value)).normalize(), 'f')
        except (InvalidOperation, ValueError):
            return str(value)
    return str(value).strip()


def _decode_text(raw):
    for encoding in _TEXT_ENCODINGS:
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise SpreadsheetError(
        'Could not read the file as text. Save it as CSV (UTF-8) or as .xlsx and retry.')


def _read_csv(raw, max_rows):
    text = _decode_text(raw) if isinstance(raw, bytes) else raw
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise SpreadsheetError('The file is empty — no header row found.')
    columns = [_norm_header(name) for name in reader.fieldnames]
    _assert_no_duplicate_headers(columns)

    rows = []
    for line_number, raw_row in enumerate(reader, start=2):
        values = {}
        for key, value in raw_row.items():
            if key is None:          # DictReader's restkey: a ragged long row
                continue
            values[_norm_header(key)] = (value or '').strip() if isinstance(value, str) else _cell_text(value)
        if any(values.values()):
            rows.append(Row(line_number, values))
        _assert_within_cap(rows, max_rows)
    return columns, rows


def _read_xlsx(raw, max_rows):
    try:
        workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except (zipfile.BadZipFile, InvalidFileException, KeyError, ValueError) as exc:
        raise SpreadsheetError(
            f'Could not read the spreadsheet: {exc}. '
            f'Re-save it from Excel as .xlsx and retry.') from exc
    try:
        if not workbook.sheetnames:
            raise SpreadsheetError('The workbook has no sheets.')
        # First sheet only. Documented on the upload page so a multi-sheet
        # workbook does not silently import a third of itself.
        sheet = workbook[workbook.sheetnames[0]]

        columns = None
        rows = []
        # Never consult ws.max_row: in read_only mode it comes from the sheet's
        # optional <dimension> record, which is absent or wrong in files written
        # by non-Excel tools. Count while iterating instead, which also means
        # the cap short-circuits before the rest of the sheet is parsed.
        for index, raw_row in enumerate(sheet.iter_rows(values_only=True), start=1):
            cells = [_cell_text(cell) for cell in raw_row]
            if columns is None:
                if not any(cells):
                    continue          # leading blank rows before the header
                columns = [_norm_header(cell) for cell in cells]
                # openpyxl pads every row to the sheet's widest, so a stray
                # value in a far column gives the header trailing empty cells.
                # Those are not columns; without trimming they become an
                # unnamed key that shadows the row's real data.
                while columns and not columns[-1]:
                    columns.pop()
                _assert_no_duplicate_headers(columns)
                continue
            if not any(cells):
                continue              # Excel leaves styled empty rows behind
            # Pad or truncate so a ragged row cannot shift its own values.
            cells = (cells + [''] * len(columns))[:len(columns)]
            rows.append(Row(index, dict(zip(columns, cells))))
            _assert_within_cap(rows, max_rows)

        if columns is None:
            raise SpreadsheetError('The file is empty — no header row found.')
        return columns, rows
    finally:
        # read_only leaves the underlying zip handle open, which locks the
        # uploaded file on Windows.
        workbook.close()


def _assert_no_duplicate_headers(columns):
    seen = set()
    for name in columns:
        if not name:
            continue
        if name in seen:
            # csv.DictReader would silently keep only the last of these.
            raise SpreadsheetError(
                f'The header row has more than one "{name}" column. '
                f'Give each column a distinct name and retry.')
        seen.add(name)


def _assert_within_cap(rows, max_rows):
    if max_rows is not None and len(rows) > max_rows:
        raise SpreadsheetError(
            f'The file has more than {max_rows} rows. Split it into smaller files.')


def read_table(upload, required_columns=(), max_rows=None):
    """Return ``(columns, [Row, ...])`` from a CSV or xlsx upload.

    Raises :class:`SpreadsheetError` when the file as a whole is unusable —
    unreadable, empty, over the row cap, or missing a required column.
    """
    raw = upload.read() if hasattr(upload, 'read') else upload

    if isinstance(raw, bytes) and raw.startswith(_XLS_MAGIC):
        raise SpreadsheetError(
            'This is an old .xls file. Open it in Excel and use '
            'File → Save As → Excel Workbook (.xlsx), then upload that.')

    # Sniff by content, not by file name: users rename files in both
    # directions, and an extension check gets both cases wrong.
    if isinstance(raw, bytes) and raw.startswith(_XLSX_MAGIC):
        columns, rows = _read_xlsx(raw, max_rows)
    else:
        columns, rows = _read_csv(raw, max_rows)

    missing = [name for name in required_columns if name not in columns]
    if missing:
        wanted = ', '.join(f'"{name}"' for name in missing)
        found = ', '.join(name for name in columns if name) or 'nothing'
        raise SpreadsheetError(
            f'The header row must include a {wanted} column. Found: {found}.')

    if not rows:
        raise SpreadsheetError('The file has a header but no data rows.')
    return columns, rows
