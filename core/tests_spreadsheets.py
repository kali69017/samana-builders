"""The shared CSV/xlsx reader behind every importer.

Most of these pin **type coercion**, which is where a spreadsheet reader
actually goes wrong. openpyxl hands back real Python objects, so without
careful rendering a workbook and a CSV carrying the same data validate
differently — `5.0` instead of `5`, `1E+3` instead of `1000`, a
`datetime.datetime` repr where a date field expects `2026-01-05`. Each of those
produces a confusing per-row validation error far from its cause, so they are
pinned here at the layer that creates them.
"""
import io
from datetime import date, datetime

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from openpyxl import Workbook

from core.spreadsheets import Row, SpreadsheetError, read_table


def csv_upload(text, name='data.csv'):
    return SimpleUploadedFile(name, text.encode('utf-8'), content_type='text/csv')


def xlsx_upload(rows, name='data.xlsx'):
    """Build a real .xlsx in memory, the idiom finance/tests_trial_balance uses."""
    workbook = Workbook()
    sheet = workbook.active
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return SimpleUploadedFile(
        name, buffer.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


class CsvReadingTests(SimpleTestCase):
    def test_reads_a_simple_csv(self):
        columns, rows = read_table(csv_upload('a,b\n1,2\n'))
        self.assertEqual(columns, ['a', 'b'])
        self.assertEqual(rows, [Row(2, {'a': '1', 'b': '2'})])

    def test_row_numbers_account_for_the_header(self):
        _, rows = read_table(csv_upload('a\n1\n2\n'))
        self.assertEqual([r.number for r in rows], [2, 3])

    def test_decodes_cp1252(self):
        raw = 'name\nCaf\xe9\n'.encode('cp1252')
        upload = SimpleUploadedFile('d.csv', raw, content_type='text/csv')
        _, rows = read_table(upload)
        self.assertEqual(rows[0].values['name'], 'Café')

    def test_utf8_bom_is_stripped_from_the_header(self):
        raw = '﻿plot_number\nA-1\n'.encode('utf-8')
        columns, _ = read_table(SimpleUploadedFile('d.csv', raw))
        self.assertEqual(columns, ['plot_number'])

    def test_empty_file_is_refused(self):
        with self.assertRaises(SpreadsheetError):
            read_table(csv_upload(''))

    def test_header_with_no_data_rows_is_refused(self):
        with self.assertRaises(SpreadsheetError):
            read_table(csv_upload('a,b\n'))


class XlsxReadingTests(SimpleTestCase):
    def test_reads_a_simple_workbook(self):
        columns, rows = read_table(xlsx_upload([['a', 'b'], [1, 2]]))
        self.assertEqual(columns, ['a', 'b'])
        self.assertEqual(rows[0].values, {'a': '1', 'b': '2'})

    def test_an_integer_cell_does_not_gain_a_decimal_point(self):
        _, rows = read_table(xlsx_upload([['n'], [5]]))
        self.assertEqual(rows[0].values['n'], '5')

    def test_a_float_that_is_whole_renders_without_the_decimal(self):
        """`5.0` must not reach a field that expects `5`."""
        _, rows = read_table(xlsx_upload([['n'], [5.0]]))
        self.assertEqual(rows[0].values['n'], '5')

    def test_a_fractional_float_keeps_its_fraction(self):
        _, rows = read_table(xlsx_upload([['n'], [5.5]]))
        self.assertEqual(rows[0].values['n'], '5.5')

    def test_a_large_number_does_not_become_exponent_notation(self):
        """`str(Decimal('1000').normalize())` is `'1E+3'`, which no field parses."""
        _, rows = read_table(xlsx_upload([['n'], [1000.0]]))
        self.assertEqual(rows[0].values['n'], '1000')

    def test_a_date_cell_renders_iso(self):
        _, rows = read_table(xlsx_upload([['d'], [date(2026, 1, 5)]]))
        self.assertEqual(rows[0].values['d'], '2026-01-05')

    def test_a_midnight_datetime_renders_as_a_bare_date(self):
        """Excel stores dates as datetimes; `'2026-01-05 00:00:00'` is not a date."""
        _, rows = read_table(xlsx_upload([['d'], [datetime(2026, 1, 5)]]))
        self.assertEqual(rows[0].values['d'], '2026-01-05')

    def test_a_datetime_with_a_time_keeps_it(self):
        _, rows = read_table(xlsx_upload([['d'], [datetime(2026, 1, 5, 9, 30)]]))
        self.assertEqual(rows[0].values['d'], '2026-01-05 09:30:00')

    def test_a_boolean_is_not_rendered_as_an_integer(self):
        """`bool` subclasses `int`, so the type checks must try bool first."""
        _, rows = read_table(xlsx_upload([['flag'], [True], [False]]))
        self.assertEqual(rows[0].values['flag'], 'yes')
        self.assertEqual(rows[1].values['flag'], 'no')

    def test_blank_rows_are_skipped_but_row_numbers_stay_true(self):
        _, rows = read_table(xlsx_upload([['a'], [1], [None], [3]]))
        self.assertEqual([r.values['a'] for r in rows], ['1', '3'])
        self.assertEqual([r.number for r in rows], [2, 4])

    def test_a_ragged_row_does_not_shift_its_values(self):
        _, rows = read_table(xlsx_upload([['a', 'b'], [1, 2, 99]]))
        self.assertEqual(rows[0].values, {'a': '1', 'b': '2'})

    def test_only_the_first_sheet_is_read(self):
        workbook = Workbook()
        workbook.active.append(['a'])
        workbook.active.append([1])
        second = workbook.create_sheet('Other')
        second.append(['a'])
        second.append([2])
        buffer = io.BytesIO()
        workbook.save(buffer)
        _, rows = read_table(SimpleUploadedFile('d.xlsx', buffer.getvalue()))
        self.assertEqual([r.values['a'] for r in rows], ['1'])


class FormatSniffingTests(SimpleTestCase):
    """Sniff by content, because users rename files in both directions."""

    def test_a_csv_named_xlsx_still_reads(self):
        columns, rows = read_table(csv_upload('a\n1\n', name='actually_csv.xlsx'))
        self.assertEqual(columns, ['a'])
        self.assertEqual(rows[0].values['a'], '1')

    def test_an_xlsx_named_csv_still_reads(self):
        columns, rows = read_table(xlsx_upload([['a'], [1]], name='actually_xlsx.csv'))
        self.assertEqual(columns, ['a'])
        self.assertEqual(rows[0].values['a'], '1')

    def test_a_legacy_xls_gets_an_actionable_message(self):
        upload = SimpleUploadedFile('old.xls', b'\xd0\xcf\x11\xe0' + b'\x00' * 64)
        with self.assertRaises(SpreadsheetError) as ctx:
            read_table(upload)
        self.assertIn('.xlsx', str(ctx.exception))

    def test_a_corrupt_zip_does_not_escape_as_a_traceback(self):
        upload = SimpleUploadedFile('broken.xlsx', b'PK\x03\x04' + b'garbage' * 8)
        with self.assertRaises(SpreadsheetError):
            read_table(upload)


class HeaderTests(SimpleTestCase):
    def test_headers_are_normalised(self):
        columns, rows = read_table(csv_upload('Employee ID,Full-Name\nEMP-1,Ana\n'))
        self.assertEqual(columns, ['employee_id', 'full_name'])
        self.assertEqual(rows[0].values['employee_id'], 'EMP-1')

    def test_duplicate_headers_are_refused(self):
        """csv.DictReader silently keeps only the last — a deliberate change."""
        with self.assertRaises(SpreadsheetError) as ctx:
            read_table(csv_upload('a,a\n1,2\n'))
        self.assertIn('"a"', str(ctx.exception))

    def test_headers_that_collide_only_after_normalising_are_refused(self):
        with self.assertRaises(SpreadsheetError):
            read_table(csv_upload('Employee ID,employee_id\n1,2\n'))

    def test_a_missing_required_column_names_what_is_missing_and_what_was_found(self):
        with self.assertRaises(SpreadsheetError) as ctx:
            read_table(csv_upload('b\n1\n'), required_columns=('plot_number',))
        message = str(ctx.exception)
        self.assertIn('"plot_number"', message)
        self.assertIn('b', message)


class RowCapTests(SimpleTestCase):
    def test_csv_over_the_cap_is_refused(self):
        body = 'a\n' + ''.join(f'{n}\n' for n in range(5))
        with self.assertRaises(SpreadsheetError) as ctx:
            read_table(csv_upload(body), max_rows=3)
        self.assertIn('3', str(ctx.exception))

    def test_xlsx_over_the_cap_is_refused(self):
        rows = [['a']] + [[n] for n in range(5)]
        with self.assertRaises(SpreadsheetError):
            read_table(xlsx_upload(rows), max_rows=3)

    def test_exactly_the_cap_is_allowed(self):
        rows = [['a']] + [[n] for n in range(3)]
        _, parsed = read_table(xlsx_upload(rows), max_rows=3)
        self.assertEqual(len(parsed), 3)


class EquivalenceTests(SimpleTestCase):
    """The whole point of one reader: both formats must agree."""

    def test_the_same_data_parses_identically_from_csv_and_xlsx(self):
        csv_cols, csv_rows = read_table(
            csv_upload('plot_number,price,is_corner\nA-1,500000,yes\n'))
        xlsx_cols, xlsx_rows = read_table(
            xlsx_upload([['plot_number', 'price', 'is_corner'],
                         ['A-1', 500000, True]]))
        self.assertEqual(csv_cols, xlsx_cols)
        self.assertEqual(
            [r.values for r in csv_rows], [r.values for r in xlsx_rows])
