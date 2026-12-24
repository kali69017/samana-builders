"""Restructuring a schedule that is already running.

``installment_plan_regenerate_view`` calls ``assert_deletable()`` and is
therefore flatly refused once any verified payment exists — so until now a
renegotiation mid-plan had no path at all. Restructure fills exactly that hole:
settled rows stay, the unpaid tail is replaced.

The arithmetic is the whole point, so most of these assert on sums. The
invariant is ``auto_generate``'s own: the schedule covers ``total_amount``
minus any verified money that is *not* allocated to an installment (the down
payment). With every payment allocated, that is simply
``Σ amounts == total_amount``.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from bookings.models import (
    Booking, Installment, InstallmentPlan, InstallmentPlanTemplate,
    InstallmentReschedule,
)
from bookings.restructure import restructure_from_template, restructure_plan
from core.models import AuditLog, UserProfile
from customers.models import Customer
from finance.models import AccountHead
from payments.models import Payment
from properties.models import Plot, Project


class RestructureBase(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            'rs-admin', 'a@example.com', 'pass12345')
        self.client.force_login(self.admin)
        self.cash = AccountHead.objects.get(system_role='cash_default')
        self.customer = Customer.objects.create(
            first_name='R', last_name='S', phone='03001234567',
            cnic='55555-5555555-5')
        self.project = Project.objects.create(
            name='RS', location='Lahore', status='booking_open')
        self.plot = Plot.objects.create(
            plot_number='RS-1', project=self.project, size_marla=Decimal('5'),
            price=Decimal('120000'))
        self.booking = Booking.objects.create(
            customer=self.customer, plot=self.plot,
            total_amount=Decimal('120000'), advance_paid=Decimal('0'),
            status='confirmed', created_by=self.admin)

    def make_plan(self, total=4, amount='30000'):
        plan = InstallmentPlan.objects.create(
            booking=self.booking, total_installments=total,
            installment_amount=Decimal(amount), down_payment_amount=Decimal('0'),
            start_date=date(2026, 1, 1), frequency='monthly', due_day=1)
        plan.auto_generate()
        return plan

    def verify_payment(self, installment, amount):
        payment = Payment.objects.create(
            booking=self.booking, installment=installment,
            received_into=self.cash, amount=Decimal(amount),
            payment_date=date(2026, 2, 1), payment_method='cash',
            payment_type='installment', status='pending',
            created_by=self.admin)
        payment.status = 'verified'
        payment.save()
        return payment

    def schedule_total(self, plan):
        return sum((i.amount for i in plan.installments.all()), Decimal('0.00'))

    def _payload(self, **extra):
        payload = {
            'count': '3', 'frequency': 'monthly', 'start_date': '2026-06-01',
            'due_day': '5', 'reason': 'customer_request',
            'notes': 'Customer renegotiated after a job change.',
        }
        payload.update(extra)
        return payload

    def restructure(self, plan, **extra):
        kwargs = {
            'count': 3, 'frequency': 'monthly', 'start_date': date(2026, 6, 1),
            'due_day': 5, 'reason': 'customer_request',
            'notes': 'Customer renegotiated after a job change.',
            'user': self.admin,
        }
        kwargs.update(extra)
        return restructure_plan(plan.pk, **kwargs)


class RestructureArithmeticTest(RestructureBase):
    def test_an_untouched_plan_is_fully_replaced(self):
        plan = self.make_plan(total=4, amount='30000')
        self.restructure(plan, count=3)

        amounts = list(plan.installments.order_by('installment_number')
                       .values_list('amount', flat=True))
        self.assertEqual(len(amounts), 3)
        self.assertEqual(sum(amounts), Decimal('120000.00'))

    def test_a_fully_paid_row_is_frozen(self):
        plan = self.make_plan(total=4, amount='30000')
        first = plan.installments.order_by('installment_number').first()
        self.verify_payment(first, '30000')

        self.restructure(plan, count=3)

        first.refresh_from_db()
        self.assertEqual(first.amount, Decimal('30000.00'))
        self.assertEqual(first.status, 'paid')
        self.assertEqual(plan.installments.count(), 4)

    def test_the_new_tail_covers_exactly_the_remaining_balance(self):
        plan = self.make_plan(total=4, amount='30000')
        first = plan.installments.order_by('installment_number').first()
        self.verify_payment(first, '30000')

        self.restructure(plan, count=3)

        self.booking.refresh_from_db()
        self.assertEqual(self.booking.remaining_balance, Decimal('90000.00'))
        new_rows = plan.installments.exclude(pk=first.pk)
        self.assertEqual(
            sum(r.amount for r in new_rows), Decimal('90000.00'))

    def test_a_partly_paid_row_is_reduced_to_what_was_paid(self):
        """Frozen at its full amount, the schedule would exceed the booking."""
        plan = self.make_plan(total=4, amount='30000')
        first = plan.installments.order_by('installment_number').first()
        self.verify_payment(first, '12000')

        self.restructure(plan, count=3)

        first.refresh_from_db()
        self.assertEqual(first.amount, Decimal('12000.00'))
        self.assertEqual(first.late_fee, Decimal('0.00'))
        self.assertEqual(first.paid_amount, Decimal('12000.00'))
        self.assertEqual(first.status, 'paid')

    def test_the_schedule_still_totals_the_booking_amount(self):
        plan = self.make_plan(total=4, amount='30000')
        rows = list(plan.installments.order_by('installment_number'))
        self.verify_payment(rows[0], '30000')   # fully paid
        self.verify_payment(rows[1], '12000')   # partly paid

        self.restructure(plan, count=5)

        # 30,000 frozen + 12,000 reduced + 78,000 new == 120,000.
        self.assertEqual(self.schedule_total(plan), Decimal('120000.00'))

    def test_unpaid_rows_are_deleted_not_kept(self):
        plan = self.make_plan(total=4, amount='30000')
        rows = list(plan.installments.order_by('installment_number'))
        self.verify_payment(rows[0], '30000')
        doomed = [r.pk for r in rows[1:]]

        self.restructure(plan, count=2)

        self.assertFalse(Installment.objects.filter(pk__in=doomed).exists())
        self.assertEqual(plan.installments.count(), 3)

    def test_rounding_follows_recalculate_last_row_absorbs_the_remainder(self):
        """The same convention as recalculate(), not a second one."""
        self.booking.total_amount = Decimal('25000.03')
        self.booking.save(update_fields=['total_amount'])
        plan = self.make_plan(total=2, amount='12500')

        self.restructure(plan, count=3)

        amounts = list(plan.installments.order_by('installment_number')
                       .values_list('amount', flat=True))
        # base = (25000.03 / 3).quantize('0.01') = 8333.34, exactly as
        # recalculate() computes it; the last row takes the 0.01 difference.
        self.assertEqual(amounts,
                         [Decimal('8333.34'), Decimal('8333.34'), Decimal('8333.35')])
        self.assertEqual(sum(amounts), Decimal('25000.03'))

    def test_due_dates_follow_auto_generate_one_period_after_the_start(self):
        plan = self.make_plan(total=2, amount='60000')
        self.restructure(plan, count=3, start_date=date(2026, 6, 10), due_day=5)

        dates = list(plan.installments.order_by('installment_number')
                     .values_list('due_date', flat=True))
        self.assertEqual(dates, [date(2026, 7, 5), date(2026, 8, 5),
                                 date(2026, 9, 5)])

    def test_quarterly_spacing(self):
        plan = self.make_plan(total=2, amount='60000')
        self.restructure(plan, count=3, frequency='quarterly',
                         start_date=date(2026, 1, 1), due_day=1)
        dates = list(plan.installments.order_by('installment_number')
                     .values_list('due_date', flat=True))
        self.assertEqual(dates, [date(2026, 4, 1), date(2026, 7, 1),
                                 date(2026, 10, 1)])

    def test_the_due_day_is_clamped_to_28(self):
        plan = self.make_plan(total=2, amount='60000')
        self.restructure(plan, count=1, start_date=date(2026, 1, 15), due_day=28)
        self.assertEqual(plan.installments.get().due_date, date(2026, 2, 28))

    def test_numbers_stay_contiguous_from_one(self):
        plan = self.make_plan(total=4, amount='30000')
        first = plan.installments.order_by('installment_number').first()
        self.verify_payment(first, '30000')

        self.restructure(plan, count=3)

        numbers = list(plan.installments.order_by('installment_number')
                       .values_list('installment_number', flat=True))
        self.assertEqual(numbers, [1, 2, 3, 4])

    def test_total_installments_tracks_the_row_count(self):
        plan = self.make_plan(total=4, amount='30000')
        self.restructure(plan, count=6)
        plan.refresh_from_db()
        self.assertEqual(plan.total_installments, 6)
        self.assertEqual(plan.installments.count(), 6)

    def test_the_plan_terms_are_updated(self):
        plan = self.make_plan(total=4, amount='30000')
        self.restructure(plan, count=3, frequency='quarterly',
                         start_date=date(2026, 7, 1), due_day=10)
        plan.refresh_from_db()
        self.assertEqual(plan.frequency, 'quarterly')
        self.assertEqual(plan.start_date, date(2026, 7, 1))
        self.assertEqual(plan.due_day, 10)

    def test_the_per_installment_figure_is_updated(self):
        """Stale, the plan page advertises the old amount and Regenerate uses it."""
        plan = self.make_plan(total=4, amount='30000')
        self.restructure(plan, count=3)
        plan.refresh_from_db()
        self.assertEqual(plan.installment_amount, Decimal('40000.00'))

    def test_the_plan_is_marked_manually_edited(self):
        """Or the next verified payment respreads the hand-chosen amounts."""
        plan = self.make_plan(total=4, amount='30000')
        self.restructure(plan, count=3)
        plan.refresh_from_db()
        self.assertTrue(plan.is_manually_edited)

    def test_a_later_payment_does_not_respread_the_new_schedule(self):
        plan = self.make_plan(total=4, amount='30000')
        self.restructure(plan, count=3)
        plan.refresh_from_db()

        rows = list(plan.installments.order_by('installment_number'))
        self.verify_payment(rows[0], '40000')

        rows[1].refresh_from_db()
        self.assertEqual(rows[1].amount, Decimal('40000.00'))

    def test_no_voucher_is_created(self):
        """Installments never touch the ledger; restructuring must not either."""
        from finance.models import Voucher
        plan = self.make_plan(total=4, amount='30000')
        before = Voucher.objects.count()
        self.restructure(plan, count=3)
        self.assertEqual(Voucher.objects.count(), before)

    def test_the_bookings_paid_total_is_unchanged(self):
        plan = self.make_plan(total=4, amount='30000')
        self.verify_payment(plan.installments.order_by('installment_number').first(),
                            '30000')
        self.booking.refresh_from_db()
        before = self.booking.advance_paid

        self.restructure(plan, count=3)

        self.booking.refresh_from_db()
        self.assertEqual(self.booking.advance_paid, before)


class RestructureGuardTest(RestructureBase):
    def test_a_fully_paid_booking_is_refused(self):
        plan = self.make_plan(total=2, amount='60000')
        for row in plan.installments.order_by('installment_number'):
            self.verify_payment(row, '60000')

        with self.assertRaises(ValidationError) as ctx:
            self.restructure(plan, count=3)
        self.assertIn('fully paid', str(ctx.exception))

    def test_zero_installments_is_refused(self):
        plan = self.make_plan()
        with self.assertRaises(ValidationError) as ctx:
            self.restructure(plan, count=0)
        self.assertIn('count', ctx.exception.message_dict)

    def test_a_non_numeric_count_is_refused(self):
        plan = self.make_plan()
        with self.assertRaises(ValidationError):
            self.restructure(plan, count='many')

    def test_a_count_that_rounds_an_installment_to_zero_is_refused(self):
        self.booking.total_amount = Decimal('1.00')
        self.booking.save(update_fields=['total_amount'])
        plan = self.make_plan(total=1, amount='1')

        with self.assertRaises(ValidationError) as ctx:
            self.restructure(plan, count=500)
        self.assertIn('count', ctx.exception.message_dict)

    def test_an_absurd_count_is_refused_before_the_dates_overflow(self):
        """0.06 a row stays above zero, but dateutil walks past year 9999."""
        plan = self.make_plan()
        with self.assertRaises(ValidationError) as ctx:
            self.restructure(plan, count=2_000_000)
        self.assertIn('count', ctx.exception.message_dict)
        self.assertEqual(plan.installments.count(), 4)

    def test_a_short_note_is_refused(self):
        plan = self.make_plan()
        with self.assertRaises(ValidationError) as ctx:
            self.restructure(plan, notes='nope')
        self.assertIn('notes', ctx.exception.message_dict)

    def test_a_blank_note_is_refused(self):
        plan = self.make_plan()
        with self.assertRaises(ValidationError):
            self.restructure(plan, notes='   ')

    def test_an_unknown_reason_is_refused(self):
        plan = self.make_plan()
        with self.assertRaises(ValidationError) as ctx:
            self.restructure(plan, reason='because')
        self.assertIn('reason', ctx.exception.message_dict)

    def test_a_missing_start_date_is_refused(self):
        plan = self.make_plan()
        with self.assertRaises(ValidationError) as ctx:
            self.restructure(plan, start_date=None)
        self.assertIn('start_date', ctx.exception.message_dict)

    def test_a_due_day_outside_1_to_28_is_refused(self):
        plan = self.make_plan()
        with self.assertRaises(ValidationError) as ctx:
            self.restructure(plan, due_day=31)
        self.assertIn('due_day', ctx.exception.message_dict)

    def test_a_refused_restructure_changes_nothing(self):
        plan = self.make_plan(total=4, amount='30000')
        before = list(plan.installments.order_by('installment_number')
                      .values_list('pk', 'amount', 'due_date'))

        with self.assertRaises(ValidationError):
            self.restructure(plan, notes='short')

        self.assertEqual(
            list(plan.installments.order_by('installment_number')
                 .values_list('pk', 'amount', 'due_date')),
            before)
        self.assertFalse(InstallmentReschedule.objects.exists())


class RestructureAuditTest(RestructureBase):
    def test_a_plan_level_audit_row_is_written(self):
        plan = self.make_plan(total=4, amount='30000')
        record = self.restructure(plan, count=3)

        self.assertIsNone(record.installment_id)
        self.assertTrue(record.is_plan_level)
        self.assertEqual(record.plan, plan)
        self.assertEqual(record.new_installment_count, 3)
        self.assertEqual(record.approved_by, self.admin)
        self.assertEqual(record.reason, 'customer_request')
        self.assertIn('renegotiated', record.notes)

    def test_the_replaced_rows_are_snapshotted(self):
        plan = self.make_plan(total=4, amount='30000')
        record = self.restructure(plan, count=2)

        self.assertEqual(len(record.replaced_snapshot), 4)
        row = record.replaced_snapshot[0]
        self.assertEqual(row['installment_number'], 1)
        self.assertEqual(row['amount'], '30000.00')
        self.assertEqual(row['due_date'], '2026-02-01')

    def test_a_frozen_row_is_not_in_the_snapshot(self):
        plan = self.make_plan(total=4, amount='30000')
        self.verify_payment(plan.installments.order_by('installment_number').first(),
                            '30000')
        record = self.restructure(plan, count=2)
        numbers = [r['installment_number'] for r in record.replaced_snapshot]
        self.assertNotIn(1, numbers)

    def test_a_reduced_row_is_in_the_snapshot_with_its_old_amount(self):
        plan = self.make_plan(total=4, amount='30000')
        self.verify_payment(plan.installments.order_by('installment_number').first(),
                            '12000')
        record = self.restructure(plan, count=2)
        kept = [r for r in record.replaced_snapshot
                if r['installment_number'] == 1]
        self.assertEqual(kept[0]['amount'], '30000.00')

    def test_the_audit_row_cannot_be_deleted(self):
        plan = self.make_plan()
        record = self.restructure(plan, count=3)
        with self.assertRaises(ValidationError):
            record.delete()
        self.assertTrue(InstallmentReschedule.objects.filter(pk=record.pk).exists())

    def test_history_is_newest_first(self):
        plan = self.make_plan(total=4, amount='30000')
        first = self.restructure(plan, count=3)
        second = self.restructure(plan, count=2)
        self.assertEqual(list(plan.reschedules.all())[0], second)
        self.assertEqual(list(plan.reschedules.all())[1], first)


class RestructureViewTest(RestructureBase):
    def test_the_page_renders_with_the_remaining_balance(self):
        plan = self.make_plan(total=4, amount='30000')
        response = self.client.get(
            reverse('installment_plan_restructure', args=[plan.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['remaining_balance'], Decimal('120000.00'))
        self.assertEqual(response.context['replaceable_count'], 4)

    def test_the_page_lists_the_rows_that_will_be_kept(self):
        plan = self.make_plan(total=4, amount='30000')
        self.verify_payment(plan.installments.order_by('installment_number').first(),
                            '30000')
        response = self.client.get(
            reverse('installment_plan_restructure', args=[plan.pk]))
        self.assertEqual(len(response.context['settled']), 1)
        self.assertContains(response, 'Frozen unchanged')

    def test_the_page_flags_a_partial_row_as_reduced(self):
        plan = self.make_plan(total=4, amount='30000')
        self.verify_payment(plan.installments.order_by('installment_number').first(),
                            '12000')
        response = self.client.get(
            reverse('installment_plan_restructure', args=[plan.pk]))
        self.assertContains(response, 'Reduced to')

    def test_posting_restructures_and_redirects(self):
        plan = self.make_plan(total=4, amount='30000')
        response = self.client.post(
            reverse('installment_plan_restructure', args=[plan.pk]),
            self._payload(count='3'))
        self.assertRedirects(
            response, reverse('installment_plan_detail', args=[plan.pk]))
        self.assertEqual(plan.installments.count(), 3)

    def test_posting_writes_an_audit_log(self):
        plan = self.make_plan(total=4, amount='30000')
        self.client.post(
            reverse('installment_plan_restructure', args=[plan.pk]),
            self._payload())
        self.assertTrue(AuditLog.objects.filter(
            model_name='InstallmentPlan', action='update',
            description__contains='Restructured').exists())

    def test_a_service_error_comes_back_on_the_right_field(self):
        plan = self.make_plan(total=4, amount='30000')
        response = self.client.post(
            reverse('installment_plan_restructure', args=[plan.pk]),
            self._payload(count='2000000'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('count', response.context['form'].errors)
        self.assertEqual(plan.installments.count(), 4)

    def test_a_non_field_error_is_shown(self):
        plan = self.make_plan(total=2, amount='60000')
        for row in plan.installments.order_by('installment_number'):
            self.verify_payment(row, '60000')
        response = self.client.post(
            reverse('installment_plan_restructure', args=[plan.pk]),
            self._payload())
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].non_field_errors())

    def test_a_missing_note_is_a_form_error(self):
        plan = self.make_plan(total=4, amount='30000')
        response = self.client.post(
            reverse('installment_plan_restructure', args=[plan.pk]),
            self._payload(notes=''))
        self.assertIn('notes', response.context['form'].errors)
        self.assertEqual(plan.installments.count(), 4)

    def test_accounts_cannot_restructure(self):
        """It destroys rows, so it sits at the management/delete tier."""
        user = User.objects.create_user('rs-acc', 'acc@e.com', 'pass12345')
        UserProfile.objects.create(user=user, role='accounts')
        plan = self.make_plan(total=4, amount='30000')
        self.client.force_login(user)

        response = self.client.get(
            reverse('installment_plan_restructure', args=[plan.pk]))
        self.assertEqual(response.url, reverse('dashboard'))

        self.client.post(reverse('installment_plan_restructure', args=[plan.pk]),
                         self._payload(count='3'))
        self.assertEqual(plan.installments.count(), 4)

    def test_sales_cannot_restructure(self):
        user = User.objects.create_user('rs-sales', 's@e.com', 'pass12345')
        UserProfile.objects.create(user=user, role='sales')
        plan = self.make_plan(total=4, amount='30000')
        self.client.force_login(user)
        response = self.client.get(
            reverse('installment_plan_restructure', args=[plan.pk]))
        self.assertEqual(response.url, reverse('dashboard'))

    def test_the_detail_page_offers_restructure(self):
        plan = self.make_plan(total=4, amount='30000')
        response = self.client.get(
            reverse('installment_plan_detail', args=[plan.pk]))
        self.assertContains(
            response, reverse('installment_plan_restructure', args=[plan.pk]))

    def test_the_detail_page_shows_plan_level_history(self):
        plan = self.make_plan(total=4, amount='30000')
        self.restructure(plan, count=3)
        response = self.client.get(
            reverse('installment_plan_detail', args=[plan.pk]))
        self.assertContains(response, 'Restructure →')
        self.assertContains(response, 'renegotiated')


class ApplyTemplateTest(RestructureBase):
    def setUp(self):
        super().setUp()
        self.template = InstallmentPlanTemplate.objects.create(
            name='6 Monthly', project=self.project, total_installments=6,
            frequency='monthly', down_payment_percentage=Decimal('0'))

    def test_applying_a_template_rebuilds_the_tail(self):
        plan = self.make_plan(total=4, amount='30000')
        self.verify_payment(plan.installments.order_by('installment_number').first(),
                            '30000')

        restructure_from_template(
            plan.pk, template=self.template, reason='customer_request',
            notes='Moved to the standard six-month plan.', user=self.admin)

        self.assertEqual(plan.installments.count(), 7)      # 1 frozen + 6 new
        self.assertEqual(self.schedule_total(plan), Decimal('120000.00'))

    def test_the_plan_points_at_the_applied_template(self):
        """The balloon rule is read live from the template at generation time."""
        plan = self.make_plan(total=4, amount='30000')
        restructure_from_template(
            plan.pk, template=self.template, reason='other',
            notes='Standardising this booking.', user=self.admin)
        plan.refresh_from_db()
        self.assertEqual(plan.template, self.template)

    def test_a_template_from_another_project_is_refused(self):
        other = Project.objects.create(
            name='Elsewhere', location='Multan', status='booking_open')
        foreign = InstallmentPlanTemplate.objects.create(
            name='Foreign Plan', project=other, total_installments=6,
            frequency='monthly')
        plan = self.make_plan(total=4, amount='30000')

        with self.assertRaises(ValidationError) as ctx:
            restructure_from_template(
                plan.pk, template=foreign, reason='other',
                notes='Should not be possible.', user=self.admin)
        self.assertIn('Elsewhere', str(ctx.exception))
        self.assertEqual(plan.installments.count(), 4)

    def test_an_inactive_template_is_refused(self):
        self.template.is_active = False
        self.template.save(update_fields=['is_active'])
        plan = self.make_plan(total=4, amount='30000')

        with self.assertRaises(ValidationError) as ctx:
            restructure_from_template(
                plan.pk, template=self.template, reason='other',
                notes='Should not be possible.', user=self.admin)
        self.assertIn('not active', str(ctx.exception))

    def test_posting_the_picker_applies_the_template(self):
        plan = self.make_plan(total=4, amount='30000')
        response = self.client.post(
            reverse('installment_plan_apply_template', args=[plan.pk]),
            {'template': self.template.pk, 'reason': 'customer_request',
             'notes': 'Moved to the standard six-month plan.'})
        self.assertRedirects(
            response, reverse('installment_plan_detail', args=[plan.pk]))
        self.assertEqual(plan.installments.count(), 6)

    def test_the_picker_is_post_only(self):
        plan = self.make_plan()
        response = self.client.get(
            reverse('installment_plan_apply_template', args=[plan.pk]))
        self.assertEqual(response.status_code, 405)

    def test_a_missing_template_is_an_error_not_a_crash(self):
        plan = self.make_plan(total=4, amount='30000')
        response = self.client.post(
            reverse('installment_plan_apply_template', args=[plan.pk]),
            {'notes': 'No template chosen at all.'}, follow=True)
        self.assertContains(response, 'Choose a plan template')
        self.assertEqual(plan.installments.count(), 4)

    def test_a_short_note_is_refused_through_the_picker(self):
        plan = self.make_plan(total=4, amount='30000')
        response = self.client.post(
            reverse('installment_plan_apply_template', args=[plan.pk]),
            {'template': self.template.pk, 'notes': 'no'}, follow=True)
        self.assertContains(response, 'at least')
        self.assertEqual(plan.installments.count(), 4)

    def test_the_detail_page_only_offers_this_projects_templates(self):
        other = Project.objects.create(
            name='Elsewhere', location='Multan', status='booking_open')
        foreign = InstallmentPlanTemplate.objects.create(
            name='Foreign Plan', project=other, total_installments=6,
            frequency='monthly')
        plan = self.make_plan(total=4, amount='30000')

        response = self.client.get(
            reverse('installment_plan_detail', args=[plan.pk]))
        offered = list(response.context['applicable_templates'])
        self.assertIn(self.template, offered)
        self.assertNotIn(foreign, offered)

    def test_the_detail_page_hides_the_picker_when_nothing_is_owed(self):
        plan = self.make_plan(total=2, amount='60000')
        for row in plan.installments.order_by('installment_number'):
            self.verify_payment(row, '60000')
        response = self.client.get(
            reverse('installment_plan_detail', args=[plan.pk]))
        self.assertNotContains(response, 'Apply a Plan Template')


class RescheduleAlignmentTest(RestructureBase):
    """`installment_reschedule_view` brought in line with the new service."""

    def test_rescheduling_records_the_note(self):
        plan = self.make_plan(total=4, amount='30000')
        row = plan.installments.order_by('installment_number').first()
        self.client.post(reverse('installment_reschedule', args=[row.pk]), {
            'new_due_date': '2026-03-15', 'reason': 'financial_hardship',
            'notes': 'Customer asked for two more weeks.',
        })
        record = InstallmentReschedule.objects.get()
        self.assertEqual(record.notes, 'Customer asked for two more weeks.')
        self.assertFalse(record.is_plan_level)

    def test_rescheduling_renumbers_into_due_date_order(self):
        plan = self.make_plan(total=4, amount='30000')
        first = plan.installments.order_by('installment_number').first()
        # Push row 1 past every other row.
        self.client.post(reverse('installment_reschedule', args=[first.pk]), {
            'new_due_date': '2026-12-01', 'reason': 'customer_request',
        })
        first.refresh_from_db()
        self.assertEqual(first.installment_number, 4)

    def test_rescheduling_marks_the_plan_manually_edited(self):
        plan = self.make_plan(total=4, amount='30000')
        row = plan.installments.order_by('installment_number').first()
        self.client.post(reverse('installment_reschedule', args=[row.pk]), {
            'new_due_date': '2026-03-15', 'reason': 'customer_request',
        })
        plan.refresh_from_db()
        self.assertTrue(plan.is_manually_edited)

    def test_a_paid_row_cannot_be_rescheduled(self):
        plan = self.make_plan(total=4, amount='30000')
        row = plan.installments.order_by('installment_number').first()
        self.verify_payment(row, '30000')
        row.refresh_from_db()
        self.assertEqual(row.status, 'paid')

        response = self.client.post(
            reverse('installment_reschedule', args=[row.pk]),
            {'new_due_date': '2026-12-01', 'reason': 'customer_request'},
            follow=True)
        self.assertContains(response, 'already paid')
        row.refresh_from_db()
        self.assertEqual(row.due_date, date(2026, 2, 1))
        self.assertFalse(InstallmentReschedule.objects.exists())

    def test_a_missing_date_is_still_refused(self):
        plan = self.make_plan(total=4, amount='30000')
        row = plan.installments.order_by('installment_number').first()
        response = self.client.post(
            reverse('installment_reschedule', args=[row.pk]),
            {'reason': 'customer_request'}, follow=True)
        self.assertContains(response, 'new due date is required')
