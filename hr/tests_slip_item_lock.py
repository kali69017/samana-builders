"""The salary-slip item lock, and the UI agreeing with it.

Regression cover for finding **F13**. The views lock item edits at
``status == 'paid'`` — deliberately, because a paid slip's ``SalaryPayment`` has
snapshotted ``slip.net`` and posted an immutable voucher. But the template
rendered the Add/Update and Remove controls only for ``draft``, so an
**approved** slip was mutable by direct POST while showing no controls at all:
invisible in the UI, editable by URL.

The fix makes the template agree with the views (`!= 'paid'`) rather than
tightening the views, because the view's own comment states that an approved
slip is still meant to be correctable — it has not been paid yet. These tests
pin both halves so the two layers cannot drift apart again.
"""
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.models import UserProfile
from hr.models import (
    Department, Designation, Employee, PayrollRun, SalaryComponent, SalarySlip,
    SalarySlipItem,
)


class SlipItemLockTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('slip_hr', 'sh@example.com', 'pass12345')
        UserProfile.objects.create(user=self.user, role='hr')
        self.client.force_login(self.user)

        dept = Department.objects.create(name='Slip Dept')
        desig = Designation.objects.create(title='Slip Role')
        self.employee = Employee.objects.create(
            first_name='Slip', last_name='Target', department=dept,
            designation=desig, joining_date='2025-01-01', cnic='9090909090901')
        self.earning = SalaryComponent.objects.create(
            name='Slip Basic', component_type='earning')
        self.spare = SalaryComponent.objects.create(
            name='Slip Bonus', component_type='earning')
        # SalarySlip is unique on (employee, run) and PayrollRun on
        # (month, year), so each slip needs its own run.
        self._month = 0

    def next_run(self):
        self._month += 1
        return PayrollRun.objects.create(
            month=(self._month % 12) + 1, year=2031 + self._month // 12)

    def slip(self, status):
        slip = SalarySlip.objects.create(
            employee=self.employee, run=self.next_run(), status=status)
        SalarySlipItem.objects.create(
            slip=slip, component=self.earning, amount=Decimal('50000'))
        slip.recalculate()
        return slip

    def add_item(self, slip, component=None, amount='7000'):
        return self.client.post(
            reverse('hr_salary_slip_add_item', args=[slip.pk]),
            {'component': (component or self.spare).pk, 'amount': amount},
            follow=True)

    def controls_rendered(self, slip):
        html = self.client.get(
            reverse('hr_salary_slip_detail', args=[slip.pk])
        ).content.decode('utf-8', 'replace')
        return 'add-item' in html or 'Add / Update' in html

    # ── paid is locked, on both layers ──────────────────────────────────────

    def test_a_paid_slip_refuses_add_item(self):
        slip = self.slip('paid')
        before = slip.items.count()
        response = self.add_item(slip)
        self.assertContains(response, 'cannot be edited once the slip is paid')
        self.assertEqual(slip.items.count(), before)

    def test_a_paid_slip_refuses_remove_item(self):
        slip = self.slip('paid')
        item = slip.items.first()
        response = self.client.post(
            reverse('hr_salary_slip_remove_item', args=[item.pk]), follow=True)
        self.assertContains(response, 'cannot be edited once the slip is paid')
        self.assertTrue(SalarySlipItem.objects.filter(pk=item.pk).exists())

    def test_a_paid_slip_renders_no_controls(self):
        self.assertFalse(self.controls_rendered(self.slip('paid')))

    # ── F13: approved must be consistent, not invisible-but-mutable ────────

    def test_an_approved_slip_renders_its_controls(self):
        """It accepts edits, so the UI must say so."""
        self.assertTrue(
            self.controls_rendered(self.slip('approved')),
            'an approved slip accepts item edits by POST, so hiding the '
            'controls makes it editable only by URL — the F13 discrepancy')

    def test_an_approved_slip_accepts_an_edit_and_recalculates(self):
        slip = self.slip('approved')
        before = slip.items.count()
        self.add_item(slip, amount='7000')
        slip.refresh_from_db()
        self.assertEqual(slip.items.count(), before + 1)
        self.assertEqual(slip.gross, Decimal('57000.00'))
        self.assertEqual(slip.net, slip.gross - slip.total_deductions)

    def test_a_draft_slip_renders_its_controls_and_accepts_edits(self):
        slip = self.slip('draft')
        self.assertTrue(self.controls_rendered(slip))
        self.add_item(slip)
        self.assertEqual(slip.items.count(), 2)

    def test_the_ui_gate_and_the_view_gate_agree_for_every_status(self):
        """The invariant that was broken: visible ⇔ editable."""
        for status in ('draft', 'approved', 'paid'):
            with self.subTest(status=status):
                slip = self.slip(status)
                visible = self.controls_rendered(slip)
                before = slip.items.count()
                self.add_item(slip)
                editable = slip.items.count() > before
                self.assertEqual(
                    visible, editable,
                    f'status={status}: controls rendered={visible} but '
                    f'editable={editable}')
