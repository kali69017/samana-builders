"""CRUD for installment plan templates.

Until now a template could only be created through Django admin, the DRF API or
a seed script — `InstallmentPlanTemplateForm` existed but was referenced by
nothing, and the list page was read-only.

The guard here matters more than for a typical lookup table: most of a
template's values are *copied* onto a plan at creation, but the three balloon
fields are read **live** by `auto_generate()`. So deleting a template makes
every plan still pointing at it regenerate flat, with no balloon.
"""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from bookings.forms import InstallmentPlanTemplateForm
from bookings.models import Booking, InstallmentPlan, InstallmentPlanTemplate
from core.models import AuditLog, UserProfile
from customers.models import Customer
from properties.models import Plot, Project


class TemplateCrudBase(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            'tc-admin', 'a@example.com', 'pass12345')
        self.client.force_login(self.admin)
        self.project = Project.objects.create(
            name='Samana Heights', location='Karachi', status='booking_open')
        self.closed_project = Project.objects.create(
            name='Finished', location='Lahore', status='completed')
        self.template = InstallmentPlanTemplate.objects.create(
            name='12 Monthly', project=self.project, total_installments=12,
            frequency='monthly', down_payment_percentage=Decimal('10.00'))

    def _payload(self, **extra):
        payload = {
            'name': 'New Plan', 'project': self.project.pk,
            'total_installments': '24', 'frequency': 'monthly',
            'down_payment_percentage': '15.00', 'late_fee_per_day': '0',
            'grace_period_days': '0', 'is_active': 'on',
        }
        payload.update(extra)
        return payload

    def make_plan_using(self, template):
        customer = Customer.objects.create(
            first_name='T', last_name='C', phone='03001234567',
            cnic='77777-7777777-7')
        plot = Plot.objects.create(
            plot_number=f'TC-{template.pk}', project=template.project,
            size_marla=Decimal('5'), price=Decimal('120000'))
        booking = Booking.objects.create(
            customer=customer, plot=plot, total_amount=Decimal('120000'),
            advance_paid=Decimal('0'), status='confirmed')
        return InstallmentPlan.objects.create(
            booking=booking, template=template, total_installments=12,
            installment_amount=Decimal('10000'),
            down_payment_amount=Decimal('0'), start_date=date(2026, 1, 1),
            frequency='monthly')


class TemplateCrudViewTest(TemplateCrudBase):
    def test_list_page_renders_with_actions(self):
        response = self.client.get(reverse('plan_templates'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '12 Monthly')
        self.assertContains(response, reverse('plan_template_edit', args=[self.template.pk]))

    def test_create_a_template(self):
        response = self.client.post(reverse('plan_template_create'), self._payload())
        self.assertRedirects(response, reverse('plan_templates'))
        created = InstallmentPlanTemplate.objects.get(name='New Plan')
        self.assertEqual(created.total_installments, 24)
        self.assertEqual(created.project, self.project)
        self.assertTrue(created.is_active)

    def test_create_writes_an_audit_log(self):
        self.client.post(reverse('plan_template_create'), self._payload())
        self.assertTrue(AuditLog.objects.filter(
            model_name='InstallmentPlanTemplate', action='create').exists())

    def test_edit_a_template(self):
        self.client.post(
            reverse('plan_template_edit', args=[self.template.pk]),
            self._payload(name='12 Monthly', total_installments='18'))
        self.template.refresh_from_db()
        self.assertEqual(self.template.total_installments, 18)

    def test_toggle_active(self):
        response = self.client.post(
            reverse('plan_template_toggle_active', args=[self.template.pk]))
        self.assertRedirects(response, reverse('plan_templates'))
        self.template.refresh_from_db()
        self.assertFalse(self.template.is_active)

        self.client.post(reverse('plan_template_toggle_active', args=[self.template.pk]))
        self.template.refresh_from_db()
        self.assertTrue(self.template.is_active)

    def test_toggle_active_is_post_only(self):
        response = self.client.get(
            reverse('plan_template_toggle_active', args=[self.template.pk]))
        self.assertEqual(response.status_code, 405)

    def test_delete_an_unused_template(self):
        response = self.client.post(
            reverse('plan_template_delete', args=[self.template.pk]))
        self.assertRedirects(response, reverse('plan_templates'))
        self.assertFalse(
            InstallmentPlanTemplate.objects.filter(pk=self.template.pk).exists())

    def test_delete_is_refused_while_a_plan_uses_it(self):
        """Deleting SET_NULLs the FK, after which those plans regenerate flat."""
        self.make_plan_using(self.template)
        response = self.client.post(
            reverse('plan_template_delete', args=[self.template.pk]), follow=True)
        self.assertTrue(
            InstallmentPlanTemplate.objects.filter(pk=self.template.pk).exists())
        self.assertContains(response, 'cannot be deleted')
        self.assertContains(response, 'Deactivate it instead')

    def test_the_guard_also_blocks_the_confirm_page(self):
        self.make_plan_using(self.template)
        response = self.client.get(
            reverse('plan_template_delete', args=[self.template.pk]))
        self.assertRedirects(response, reverse('plan_templates'))

    def test_list_shows_the_in_use_count(self):
        self.make_plan_using(self.template)
        response = self.client.get(reverse('plan_templates'))
        self.assertContains(response, 'still reference this template')

    def test_editing_balloon_terms_warns_about_live_plans(self):
        self.make_plan_using(self.template)
        response = self.client.post(
            reverse('plan_template_edit', args=[self.template.pk]),
            self._payload(name='12 Monthly', total_installments='12',
                          has_balloon_payment='on',
                          balloon_installment_number='12',
                          balloon_multiplier='1.50'),
            follow=True)
        self.assertContains(response, 'Balloon terms changed')

    def test_editing_non_balloon_terms_does_not_warn(self):
        self.make_plan_using(self.template)
        response = self.client.post(
            reverse('plan_template_edit', args=[self.template.pk]),
            self._payload(name='12 Monthly', total_installments='18'),
            follow=True)
        self.assertNotContains(response, 'Balloon terms changed')

    def test_lower_roles_cannot_manage_templates(self):
        for role in ['sales', 'hr', 'staff']:
            with self.subTest(role=role):
                user = User.objects.create_user(f'tc-{role}', f'{role}@e.com', 'pass12345')
                UserProfile.objects.create(user=user, role=role)
                self.client.force_login(user)
                for name, args in [
                    ('plan_templates', []),
                    ('plan_template_create', []),
                    ('plan_template_edit', [self.template.pk]),
                ]:
                    response = self.client.get(reverse(name, args=args))
                    self.assertEqual(response.status_code, 302)
                    self.assertEqual(response.url, reverse('dashboard'))

    def test_accounts_can_manage_but_not_delete(self):
        user = User.objects.create_user('tc-acc', 'acc@e.com', 'pass12345')
        UserProfile.objects.create(user=user, role='accounts')
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse('plan_templates')).status_code, 200)
        # Delete is management-tier, like every other delete in the ERP.
        response = self.client.post(
            reverse('plan_template_delete', args=[self.template.pk]))
        self.assertEqual(response.url, reverse('dashboard'))
        self.assertTrue(
            InstallmentPlanTemplate.objects.filter(pk=self.template.pk).exists())


class TemplateFormValidationTest(TemplateCrudBase):
    def _form(self, **extra):
        return InstallmentPlanTemplateForm(self._payload(**extra))

    def test_is_active_is_now_editable(self):
        """It was omitted from the form, so deactivation was impossible."""
        self.assertIn('is_active', InstallmentPlanTemplateForm().fields)

    def test_balloon_requires_a_number(self):
        form = self._form(has_balloon_payment='on', balloon_multiplier='1.5')
        self.assertFalse(form.is_valid())
        self.assertIn('balloon_installment_number', form.errors)

    def test_balloon_requires_a_multiplier(self):
        form = self._form(has_balloon_payment='on', balloon_installment_number='12')
        self.assertFalse(form.is_valid())
        self.assertIn('balloon_multiplier', form.errors)

    def test_balloon_number_must_be_within_the_schedule(self):
        form = self._form(total_installments='12', has_balloon_payment='on',
                          balloon_installment_number='99',
                          balloon_multiplier='1.5')
        self.assertFalse(form.is_valid())
        self.assertIn('balloon_installment_number', form.errors)

    def test_balloon_multiplier_must_exceed_one(self):
        form = self._form(has_balloon_payment='on', balloon_installment_number='12',
                          balloon_multiplier='1.00')
        self.assertFalse(form.is_valid())
        self.assertIn('balloon_multiplier', form.errors)

    def test_a_valid_balloon_passes(self):
        form = self._form(total_installments='12', has_balloon_payment='on',
                          balloon_installment_number='12',
                          balloon_multiplier='1.50')
        self.assertTrue(form.is_valid(), form.errors)

    def test_balloon_fields_are_cleared_when_disabled(self):
        form = self._form(balloon_installment_number='12', balloon_multiplier='1.5')
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(form.cleaned_data['balloon_installment_number'])
        self.assertIsNone(form.cleaned_data['balloon_multiplier'])

    def test_down_payment_percentage_is_bounded(self):
        for value in ['-1', '101']:
            with self.subTest(value=value):
                form = self._form(down_payment_percentage=value)
                self.assertFalse(form.is_valid())
                self.assertIn('down_payment_percentage', form.errors)

    def test_zero_installments_is_rejected(self):
        form = self._form(total_installments='0')
        self.assertFalse(form.is_valid())
        self.assertIn('total_installments', form.errors)

    def test_negative_late_fee_is_rejected(self):
        form = self._form(late_fee_per_day='-5')
        self.assertFalse(form.is_valid())
        self.assertIn('late_fee_per_day', form.errors)

    def test_closed_projects_are_not_selectable(self):
        choices = InstallmentPlanTemplateForm().fields['project'].queryset
        self.assertIn(self.project, choices)
        self.assertNotIn(self.closed_project, choices)

    def test_the_current_project_stays_selectable_if_it_closes(self):
        """Otherwise a project closing would freeze its templates."""
        self.project.status = 'completed'
        self.project.save(update_fields=['status'])
        form = InstallmentPlanTemplateForm(instance=self.template)
        self.assertIn(self.project, form.fields['project'].queryset)


class TemplateModelTest(TemplateCrudBase):
    def test_plans_using_count(self):
        self.assertEqual(self.template.plans_using_count, 0)
        self.make_plan_using(self.template)
        self.assertEqual(self.template.plans_using_count, 1)

    def test_assert_deletable_raises_when_in_use(self):
        self.make_plan_using(self.template)
        with self.assertRaises(ValidationError):
            self.template.assert_deletable()

    def test_assert_deletable_passes_when_unused(self):
        self.template.assert_deletable()

    def test_templates_are_ordered_by_project_then_name(self):
        """It had no Meta at all, so list order was undefined."""
        InstallmentPlanTemplate.objects.create(
            name='Zulu Plan', project=self.project, total_installments=6,
            frequency='monthly')
        # Same project, so name decides. '1' sorts before 'Z'.
        names = list(InstallmentPlanTemplate.objects.values_list('name', flat=True))
        self.assertEqual(names, ['12 Monthly', 'Zulu Plan'])

    def test_ordering_groups_by_project_first(self):
        other = Project.objects.create(
            name='Another', location='Multan', status='booking_open')
        InstallmentPlanTemplate.objects.create(
            name='AAA Plan', project=other, total_installments=6,
            frequency='monthly')
        rows = list(InstallmentPlanTemplate.objects.values_list('project_id', flat=True))
        self.assertEqual(rows, sorted(rows))
