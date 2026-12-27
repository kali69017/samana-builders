"""Tests for the plot inventory CSV import (upload → preview → confirm)."""
from decimal import Decimal
from io import BytesIO

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from core.models import UserProfile

from .importers import (
    CSV_COLUMNS, PlotImportError, commit_plot_rows, parse_plot_csv, template_csv,
)
from .models import Plot, PlotImport, Project, ProjectPhase

HEADER = ','.join(CSV_COLUMNS)


def csv_bytes(*rows, header=HEADER):
    body = '\n'.join([header, *rows]) + '\n'
    return body.encode('utf-8')


def upload(*rows, name='plots.csv', header=HEADER):
    return SimpleUploadedFile(name, csv_bytes(*rows, header=header), content_type='text/csv')


def row(plot_number='A-101', block='A', street='1', phase='1', ptype='residential',
        unit='marla', size='5', price='2500000', deposit='250000',
        dev='0', lease='0', other='0', status='available',
        corner='no', park='no', facing='N', description=''):
    return ','.join([plot_number, block, street, phase, ptype, unit, size, price,
                     deposit, dev, lease, other, status, corner, park, facing,
                     description])


class PlotImportParseTest(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Samana Heights', location='Karachi')
        self.phase = ProjectPhase.objects.create(
            project=self.project, phase_number=1, name='Phase 1',
            total_plots=10, price_per_marla=Decimal('500000'))

    def parse(self, *rows, **kwargs):
        return parse_plot_csv(BytesIO(csv_bytes(*rows, **kwargs)), self.project)

    def test_valid_row_passes(self):
        parsed = self.parse(row())
        self.assertEqual(parsed['valid_count'], 1)
        self.assertEqual(parsed['error_count'], 0)
        self.assertTrue(parsed['rows'][0]['ok'])

    def test_row_numbers_account_for_the_header(self):
        parsed = self.parse(row('A-101'), row('A-102'))
        self.assertEqual([r['row_number'] for r in parsed['rows']], [2, 3])

    def test_size_is_converted_to_marla_and_sqft(self):
        parsed = self.parse(row(size='5', unit='marla'))
        cleaned = parsed['rows'][0]['cleaned']
        self.assertEqual(cleaned['size_marla'], Decimal('5.00'))
        self.assertEqual(cleaned['size_sqft'], Decimal('1361.25'))

    def test_square_yards_are_converted(self):
        parsed = self.parse(row(size='100', unit='sqyards', price='1000000', deposit='100000'))
        cleaned = parsed['rows'][0]['cleaned']
        self.assertEqual(cleaned['size_sqft'], Decimal('900.00'))

    def test_price_is_auto_filled_from_the_phase_rate(self):
        parsed = self.parse(row(price='', deposit='100000'))
        self.assertTrue(parsed['rows'][0]['ok'], parsed['rows'][0]['errors'])
        # 5 marla x 500,000 per marla
        self.assertEqual(parsed['rows'][0]['cleaned']['price'], Decimal('2500000.00'))

    def test_charges_are_parsed(self):
        parsed = self.parse(row(dev='50000', lease='25000', other='1000'))
        cleaned = parsed['rows'][0]['cleaned']
        self.assertEqual(cleaned['development_charge'], Decimal('50000'))
        self.assertEqual(cleaned['lease_charge'], Decimal('25000'))
        self.assertEqual(cleaned['other_charges'], Decimal('1000'))

    def test_charges_default_to_zero_when_blank(self):
        parsed = self.parse(row(dev='', lease='', other=''))
        self.assertEqual(parsed['rows'][0]['cleaned']['development_charge'], Decimal('0'))

    def test_booleans_accept_several_spellings(self):
        parsed = self.parse(row(corner='yes', park='TRUE'), row('A-102', corner='1', park='0'))
        self.assertTrue(parsed['rows'][0]['cleaned']['is_corner'])
        self.assertTrue(parsed['rows'][0]['cleaned']['is_park_facing'])
        self.assertTrue(parsed['rows'][1]['cleaned']['is_corner'])
        self.assertFalse(parsed['rows'][1]['cleaned']['is_park_facing'])

    def test_missing_plot_number_is_an_error(self):
        parsed = self.parse(row(plot_number=''))
        self.assertFalse(parsed['rows'][0]['ok'])
        self.assertTrue(any('plot_number' in e for e in parsed['rows'][0]['errors']))

    def test_non_numeric_price_is_an_error(self):
        parsed = self.parse(row(price='abc'))
        self.assertFalse(parsed['rows'][0]['ok'])

    def test_bad_facing_direction_is_an_error(self):
        parsed = self.parse(row(facing='North'))
        self.assertFalse(parsed['rows'][0]['ok'])
        self.assertTrue(any('facing_direction' in e for e in parsed['rows'][0]['errors']))

    def test_non_creatable_status_is_an_error(self):
        parsed = self.parse(row(status='sold'))
        self.assertFalse(parsed['rows'][0]['ok'])
        self.assertTrue(any('status' in e for e in parsed['rows'][0]['errors']))

    def test_unknown_phase_is_an_error(self):
        parsed = self.parse(row(phase='9'))
        self.assertFalse(parsed['rows'][0]['ok'])
        self.assertTrue(any('phase_number' in e for e in parsed['rows'][0]['errors']))

    def test_missing_phase_is_an_error_when_the_project_has_phases(self):
        parsed = self.parse(row(phase=''))
        self.assertFalse(parsed['rows'][0]['ok'])

    def test_deposit_above_price_is_an_error(self):
        parsed = self.parse(row(price='100000', deposit='200000'))
        self.assertFalse(parsed['rows'][0]['ok'])

    def test_zero_deposit_is_an_error(self):
        parsed = self.parse(row(deposit='0'))
        self.assertFalse(parsed['rows'][0]['ok'])

    def test_duplicate_against_the_database_is_an_error(self):
        Plot.objects.create(
            project=self.project, phase=self.phase, plot_number='A-101', block='A',
            size_marla=Decimal('5'), price=Decimal('100'), holding_deposit=Decimal('10'))
        parsed = self.parse(row('A-101'))
        self.assertFalse(parsed['rows'][0]['ok'])
        self.assertTrue(any('already exists' in e for e in parsed['rows'][0]['errors']))

    def test_duplicate_within_the_same_file_is_an_error(self):
        """PlotForm only sees the database, so the batch check has to catch this."""
        parsed = self.parse(row('A-101'), row('A-101'))
        self.assertTrue(parsed['rows'][0]['ok'])
        self.assertFalse(parsed['rows'][1]['ok'])
        self.assertTrue(any('more than once' in e for e in parsed['rows'][1]['errors']))

    def test_same_plot_number_in_a_different_block_is_allowed(self):
        parsed = self.parse(row('A-101', block='A'), row('A-101', block='B'))
        self.assertEqual(parsed['valid_count'], 2)

    def test_phase_capacity_is_cumulative_across_the_batch(self):
        """A file of 12 rows must not all fit a phase with room for 10."""
        rows = [row(f'A-{n:03d}') for n in range(1, 13)]
        parsed = self.parse(*rows)
        self.assertEqual(parsed['valid_count'], 10)
        self.assertEqual(parsed['error_count'], 2)
        self.assertTrue(any('full' in e for e in parsed['rows'][-1]['errors']))

    def test_phase_capacity_accounts_for_existing_plots(self):
        for n in range(8):
            Plot.objects.create(
                project=self.project, phase=self.phase, plot_number=f'X-{n}', block='X',
                size_marla=Decimal('5'), price=Decimal('100'), holding_deposit=Decimal('10'))
        parsed = self.parse(*[row(f'A-{n:03d}') for n in range(1, 6)])
        self.assertEqual(parsed['valid_count'], 2)

    def test_mixed_file_reports_both_outcomes(self):
        parsed = self.parse(row('A-101'), row('A-102', size=''), row('A-103'))
        self.assertEqual(parsed['valid_count'], 2)
        self.assertEqual(parsed['error_count'], 1)

    def test_project_without_phases_does_not_require_one(self):
        bare = Project.objects.create(name='No Phases', location='Lahore')
        parsed = parse_plot_csv(BytesIO(csv_bytes(row(phase='', price='500000', deposit='50000'))), bare)
        self.assertEqual(parsed['valid_count'], 1)

    def test_extra_unknown_columns_are_ignored(self):
        header = HEADER + ',some_other_column'
        parsed = self.parse(row() + ',ignored', header=header)
        self.assertTrue(parsed['rows'][0]['ok'], parsed['rows'][0]['errors'])

    def test_header_without_plot_number_is_rejected(self):
        with self.assertRaises(PlotImportError) as ctx:
            self.parse('x', header='block,price')
        self.assertIn('plot_number', str(ctx.exception))

    def test_empty_file_is_rejected(self):
        with self.assertRaises(PlotImportError):
            parse_plot_csv(BytesIO(b''), self.project)

    def test_header_only_file_is_rejected(self):
        with self.assertRaises(PlotImportError) as ctx:
            parse_plot_csv(BytesIO((HEADER + '\n').encode()), self.project)
        self.assertIn('no data rows', str(ctx.exception))

    def test_utf8_bom_is_handled(self):
        """Excel writes a BOM; without stripping it the first column name breaks."""
        body = ('﻿' + HEADER + '\n' + row() + '\n').encode('utf-8')
        parsed = parse_plot_csv(BytesIO(body), self.project)
        self.assertEqual(parsed['valid_count'], 1)

    def test_template_csv_has_the_documented_columns(self):
        first_line = template_csv().splitlines()[0]
        self.assertEqual(first_line.split(','), CSV_COLUMNS)


class PlotImportCommitTest(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Samana Heights', location='Karachi')
        self.phase = ProjectPhase.objects.create(
            project=self.project, phase_number=1, name='Phase 1',
            total_plots=10, price_per_marla=Decimal('500000'))

    def test_valid_rows_are_created(self):
        parsed = parse_plot_csv(BytesIO(csv_bytes(row('A-101'), row('A-102'))), self.project)
        created, failed, _ = commit_plot_rows(parsed, self.project)
        self.assertEqual((created, failed), (2, 0))
        self.assertEqual(Plot.objects.count(), 2)

    def test_invalid_rows_are_skipped_not_created(self):
        parsed = parse_plot_csv(
            BytesIO(csv_bytes(row('A-101'), row('A-102', facing='North'))), self.project)
        created, failed, _ = commit_plot_rows(parsed, self.project)
        self.assertEqual((created, failed), (1, 1))
        self.assertEqual(Plot.objects.count(), 1)
        self.assertEqual(Plot.objects.get().plot_number, 'A-101')

    def test_created_plot_carries_every_field(self):
        parsed = parse_plot_csv(BytesIO(csv_bytes(
            row('A-101', dev='50000', lease='25000', other='1000',
                corner='yes', park='yes', facing='SW', status='on_hold',
                description='Corner'))), self.project)
        commit_plot_rows(parsed, self.project)
        plot = Plot.objects.get()
        self.assertEqual(plot.project, self.project)
        self.assertEqual(plot.phase, self.phase)
        self.assertEqual(plot.development_charge, Decimal('50000'))
        self.assertEqual(plot.lease_charge, Decimal('25000'))
        self.assertEqual(plot.other_charges, Decimal('1000'))
        self.assertTrue(plot.is_corner)
        self.assertTrue(plot.is_park_facing)
        self.assertEqual(plot.facing_direction, 'SW')
        self.assertEqual(plot.status, 'on_hold')
        self.assertEqual(plot.total_charges, Decimal('76000'))
        self.assertEqual(plot.total_cost, Decimal('2576000'))


class PlotImportViewTest(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Samana Heights', location='Karachi')
        self.phase = ProjectPhase.objects.create(
            project=self.project, phase_number=1, name='Phase 1',
            total_plots=10, price_per_marla=Decimal('500000'))
        self.manager = User.objects.create_user('pm-mgmt', 'm@example.com', 'pass12345')
        UserProfile.objects.create(user=self.manager, role='management')
        self.client.force_login(self.manager)

    def test_upload_page_renders(self):
        response = self.client.get(reverse('plot_import_upload'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Import Plot Inventory')

    def test_template_download_is_a_csv(self):
        response = self.client.get(reverse('plot_import_template'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'text/csv')
        self.assertIn('plot_number', response.content.decode())

    def test_upload_creates_a_record_and_redirects_to_preview(self):
        response = self.client.post(reverse('plot_import_upload'), {
            'project': self.project.pk, 'file': upload(row('A-101'))})
        record = PlotImport.objects.get()
        self.assertRedirects(response, reverse('plot_import_preview', args=[record.pk]))
        self.assertEqual(record.status, 'pending')
        self.assertEqual(record.uploaded_by, self.manager)

    def test_upload_writes_nothing_to_the_plot_table(self):
        """The whole point of the preview step."""
        self.client.post(reverse('plot_import_upload'), {
            'project': self.project.pk, 'file': upload(row('A-101'))})
        self.assertEqual(Plot.objects.count(), 0)

    def test_upload_rejects_a_non_csv_file(self):
        bad = SimpleUploadedFile('plots.txt', b'nope', content_type='text/plain')
        response = self.client.post(reverse('plot_import_upload'), {
            'project': self.project.pk, 'file': bad})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(PlotImport.objects.count(), 0)

    def test_upload_rejects_an_empty_file(self):
        empty = SimpleUploadedFile('plots.csv', b'', content_type='text/csv')
        response = self.client.post(reverse('plot_import_upload'), {
            'project': self.project.pk, 'file': empty})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(PlotImport.objects.count(), 0)

    def _uploaded_record(self, *rows):
        self.client.post(reverse('plot_import_upload'), {
            'project': self.project.pk, 'file': upload(*rows)})
        return PlotImport.objects.latest('pk')

    def test_preview_lists_valid_and_invalid_rows(self):
        record = self._uploaded_record(row('A-101'), row('A-102', facing='North'))
        response = self.client.get(reverse('plot_import_preview', args=[record.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'A-101')
        self.assertContains(response, 'facing_direction')
        self.assertContains(response, '1 ready')

    def test_confirm_creates_only_the_valid_rows(self):
        record = self._uploaded_record(row('A-101'), row('A-102', facing='North'))
        response = self.client.post(reverse('plot_import_confirm', args=[record.pk]))
        self.assertRedirects(response, reverse('properties'))
        self.assertEqual(Plot.objects.count(), 1)
        record.refresh_from_db()
        self.assertEqual(record.status, 'completed')
        self.assertEqual(record.plots_created, 1)
        self.assertEqual(record.plots_failed, 1)
        self.assertIn('facing_direction', record.error_log)

    def test_confirm_is_post_only(self):
        record = self._uploaded_record(row('A-101'))
        response = self.client.get(reverse('plot_import_confirm', args=[record.pk]))
        self.assertEqual(response.status_code, 405)
        self.assertEqual(Plot.objects.count(), 0)

    def test_confirm_twice_does_not_double_import(self):
        record = self._uploaded_record(row('A-101'))
        self.client.post(reverse('plot_import_confirm', args=[record.pk]))
        self.client.post(reverse('plot_import_confirm', args=[record.pk]))
        self.assertEqual(Plot.objects.count(), 1)

    def test_confirm_refuses_a_file_with_no_valid_rows(self):
        record = self._uploaded_record(row('A-101', facing='North'))
        response = self.client.post(reverse('plot_import_confirm', args=[record.pk]))
        self.assertRedirects(response, reverse('plot_import_preview', args=[record.pk]))
        self.assertEqual(Plot.objects.count(), 0)

    def test_preview_marks_an_unreadable_file_as_failed(self):
        self.client.post(reverse('plot_import_upload'), {
            'project': self.project.pk,
            'file': SimpleUploadedFile('plots.csv', b'block,price\nA,1\n',
                                       content_type='text/csv')})
        record = PlotImport.objects.latest('pk')
        response = self.client.get(reverse('plot_import_preview', args=[record.pk]))
        self.assertRedirects(response, reverse('plot_import_upload'))
        record.refresh_from_db()
        self.assertEqual(record.status, 'failed')
        self.assertIn('plot_number', record.error_log)


class PlotImportPermissionTest(TestCase):
    def setUp(self):
        self.project = Project.objects.create(name='Samana Heights', location='Karachi')

    def test_lower_roles_are_denied_every_import_route(self):
        for role in ['sales', 'accounts', 'hr', 'staff']:
            with self.subTest(role=role):
                user = User.objects.create_user(f'pm-{role}', f'{role}@e.com', 'pass12345')
                UserProfile.objects.create(user=user, role=role)
                self.client.force_login(user)
                for name in ['plot_import_upload', 'plot_import_template']:
                    response = self.client.get(reverse(name))
                    self.assertEqual(response.status_code, 302)
                    self.assertEqual(response.url, reverse('dashboard'))

    def test_anonymous_is_sent_to_login(self):
        response = self.client.get(reverse('plot_import_upload'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response.url)


class PlotImportExcelTest(TestCase):
    """The importer accepts real Excel workbooks, not only CSV.

    The client asked for Excel; the importer was hard-blocked to CSV in three
    places. The reader now lives in `core.spreadsheets` and sniffs by content,
    so this suite's job is to prove an `.xlsx` carrying the same data reaches
    exactly the same verdict a CSV does — if the two ever diverge it will be in
    the type coercion (a `5.0` where `5` was meant, a datetime where a date
    was), which is what the equivalence test below pins.
    """

    HEADER_CELLS = HEADER.split(',')

    def setUp(self):
        self.project = Project.objects.create(name='Excel Heights', location='Lahore')
        self.phase = ProjectPhase.objects.create(
            project=self.project, phase_number=1, name='Phase 1',
            total_plots=10, price_per_marla=Decimal('500000'))

    def xlsx(self, *rows, header_cells=None):
        """Build a workbook whose cells are REAL types, not pre-stringified.

        Writing `2500000` as an int and `5` as a number is the whole point: a
        test that writes everything as text would pass even with the coercion
        broken.
        """
        from openpyxl import Workbook
        workbook = Workbook()
        sheet = workbook.active
        sheet.append(header_cells or self.HEADER_CELLS)
        for cells in rows:
            sheet.append(cells)
        buffer = BytesIO()
        workbook.save(buffer)
        buffer.seek(0)
        return buffer

    def cells(self, plot_number='X-1', size=5, price=2500000, deposit=250000):
        return [plot_number, 'A', '1', 1, 'residential', 'marla', size, price,
                deposit, 0, 0, 0, 'available', 'no', 'no', 'N', '']

    def test_a_workbook_parses(self):
        parsed = parse_plot_csv(self.xlsx(self.cells()), self.project)
        self.assertEqual(parsed['valid_count'], 1, parsed['rows'])

    def test_numeric_cells_do_not_arrive_as_floats(self):
        """`5.0` marla or `2500000.0` would fail the real PlotForm."""
        parsed = parse_plot_csv(
            self.xlsx(self.cells(size=5.0, price=2500000.0, deposit=250000.0)),
            self.project)
        self.assertEqual(parsed['valid_count'], 1, parsed['rows'])

    def test_an_invalid_row_is_reported_the_same_way_as_in_csv(self):
        parsed = parse_plot_csv(self.xlsx(self.cells(plot_number='')), self.project)
        self.assertEqual(parsed['valid_count'], 0)
        self.assertTrue(any('plot_number' in e for e in parsed['rows'][0]['errors']))

    def test_row_numbers_point_at_the_workbook_line(self):
        parsed = parse_plot_csv(
            self.xlsx(self.cells('X-1'), self.cells('X-2')), self.project)
        self.assertEqual([r['row_number'] for r in parsed['rows']], [2, 3])

    def test_csv_and_xlsx_reach_the_same_verdict(self):
        """The property that makes one reader worth having."""
        from_csv = parse_plot_csv(
            BytesIO(csv_bytes(row(plot_number='SAME-1'))), self.project)
        from_xlsx = parse_plot_csv(self.xlsx(self.cells('SAME-1')), self.project)
        self.assertEqual(from_csv['valid_count'], from_xlsx['valid_count'])
        self.assertEqual(
            [r['errors'] for r in from_csv['rows']],
            [r['errors'] for r in from_xlsx['rows']])

    def test_the_upload_form_accepts_an_xlsx_extension(self):
        from .forms import PlotImportForm
        field = PlotImportForm().fields['file']
        allowed = []
        for validator in field.validators:
            allowed.extend(getattr(validator, 'allowed_extensions', []))
        self.assertIn('xlsx', allowed)
        self.assertIn('csv', allowed)


class SuppliedPriceIsHonouredTest(TestCase):
    """A price in the file or the form must not be replaced by the phase rate.

    `PlotForm.clean` auto-filled the price from `phase.price_per_marla` on
    create whenever `price_overridden` was false — without ever checking
    whether a price had been supplied. So an import of a real price list came
    back priced at the phase rate.

    Observed on production: a row priced 3,000,000 (5 marla, phase rate 2,000)
    saved as **10,000**. `Plot.total_cost` is the floor the booking form
    enforces, so every booking on such a plot would be priced off that figure.

    The existing tests in this module could not catch it: their fixture uses a
    phase rate of 500,000 against a 5-marla row priced 2,500,000 — exactly
    5 x 500,000 — so the overwritten value equalled the supplied one. These use
    a rate that differs.
    """

    def setUp(self):
        self.project = Project.objects.create(name='Rate Mismatch', location='Lahore')
        # 2,000/marla, so a 5-marla plot derives to 10,000 — nothing like the
        # prices a real sheet would carry.
        self.phase = ProjectPhase.objects.create(
            project=self.project, phase_number=1, name='Phase 1',
            total_plots=10, price_per_marla=Decimal('2000'))

    def commit(self, *rows):
        parsed = parse_plot_csv(BytesIO(csv_bytes(*rows)), self.project)
        return commit_plot_rows(parsed, self.project)

    def test_a_supplied_price_survives_the_import(self):
        created, failed, _ = self.commit(
            row('P-1', size='5', price='3000000', deposit='300000'))
        self.assertEqual((created, failed), (1, 0))
        plot = Plot.objects.get()
        self.assertEqual(
            plot.price, Decimal('3000000'),
            'the phase rate overwrote the price supplied in the file')

    def test_a_supplied_price_is_marked_as_an_override(self):
        self.commit(row('P-2', size='5', price='3000000', deposit='300000'))
        self.assertTrue(Plot.objects.get().price_overridden)

    def test_a_supplied_price_equal_to_the_rate_is_not_an_override(self):
        """10,000 is exactly 5 x 2,000, so nothing was overridden."""
        self.commit(row('P-3', size='5', price='10000', deposit='5000'))
        plot = Plot.objects.get()
        self.assertEqual(plot.price, Decimal('10000'))
        self.assertFalse(plot.price_overridden)

    def test_a_blank_price_still_derives_from_the_phase_rate(self):
        """The documented behaviour — auto-calculate only when left blank."""
        created, failed, _ = self.commit(
            row('P-4', size='5', price='', deposit='5000'))
        self.assertEqual((created, failed), (1, 0))
        plot = Plot.objects.get()
        self.assertEqual(plot.price, Decimal('10000'))
        self.assertFalse(plot.price_overridden)

    def test_total_cost_uses_the_supplied_price(self):
        """`total_cost` is the booking price floor — it must reflect the sheet."""
        self.commit(row('P-5', size='5', price='3000000', deposit='300000',
                        dev='50000', lease='25000', other='10000'))
        plot = Plot.objects.get()
        self.assertEqual(plot.total_cost, Decimal('3085000'))


class DepositIsCheckedAgainstTheSavedPriceTest(TestCase):
    """The deposit rule must judge the price that is actually stored.

    The check read the price captured *before* the auto-fill replaced it, so a
    300,000 deposit passed against a saved price of 10,000 — a deposit thirty
    times the price, slipping through the one rule written to prevent it.
    """

    def setUp(self):
        self.project = Project.objects.create(name='Deposit Guard', location='Lahore')
        self.phase = ProjectPhase.objects.create(
            project=self.project, phase_number=1, name='Phase 1',
            total_plots=10, price_per_marla=Decimal('2000'))

    def test_a_deposit_above_the_derived_price_is_rejected(self):
        """Blank price derives 10,000, so a 300,000 deposit must not pass."""
        parsed = parse_plot_csv(BytesIO(csv_bytes(
            row('D-1', size='5', price='', deposit='300000'))), self.project)
        created, failed, _ = commit_plot_rows(parsed, self.project)
        self.assertEqual((created, failed), (0, 1))
        self.assertEqual(Plot.objects.count(), 0)

    def test_no_saved_plot_ever_has_a_deposit_above_its_price(self):
        """The invariant, stated plainly."""
        for number, price, deposit in [('D-2', '3000000', '300000'),
                                       ('D-3', '10000', '5000'),
                                       ('D-4', '', '5000')]:
            parsed = parse_plot_csv(BytesIO(csv_bytes(
                row(number, size='5', price=price, deposit=deposit))), self.project)
            commit_plot_rows(parsed, self.project)
        for plot in Plot.objects.all():
            self.assertLessEqual(
                plot.holding_deposit, plot.price,
                f'{plot.plot_number}: deposit {plot.holding_deposit} '
                f'exceeds price {plot.price}')


class WebPlotFormHonoursTypedPriceTest(TestCase):
    """The same `clean` serves the web form, so check that path too."""

    def setUp(self):
        self.project = Project.objects.create(name='Web Form', location='Lahore')
        self.phase = ProjectPhase.objects.create(
            project=self.project, phase_number=1, name='Phase 1',
            total_plots=10, price_per_marla=Decimal('2000'))

    def test_a_typed_price_is_kept(self):
        from .forms import PlotForm

        form = PlotForm(data={
            'plot_number': 'W-1', 'project': self.project.pk,
            'phase': self.phase.pk, 'block': 'A', 'plot_type': 'residential',
            'size_unit': 'marla', 'size_value': '5',
            'price': '3000000', 'holding_deposit': '300000',
            'status': 'available',
        })
        self.assertTrue(form.is_valid(), form.errors.as_json())
        plot = form.save()
        self.assertEqual(
            plot.price, Decimal('3000000'),
            'the web form let the phase rate overwrite a typed price')
