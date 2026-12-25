"""Report accounts that can reach the staff dashboard without holding a role.

`dashboard_view` is gated deny-by-exception, not allow-by-role: it is
`@login_required`, redirects anyone with an `Employee` row to their leave
portal, redirects portal customers to `/portal/`, and lets **everything else
through** to the full business dashboard — revenue tiles, booking and customer
counts.

So an account with no `UserProfile`, no `Employee` and no `Customer` is in a
limbo that reads as staff. Two ways to get there:

* **Orphaned portal logins.** Creating a second portal login for a customer used
  to re-point `Customer.user` at the new account and leave the old one intact
  and active. `core.permissions.is_portal_customer` is defined as "a User some
  Customer row points at", so the orphan stopped being a portal customer and
  started reaching the dashboard — with the password its owner already knew.
  That path is now refused in `CustomerProfileCreateSerializer.validate` and
  `CustomerProfileForm.clean`, but rows created before the fix are still there.
* **Users created outside the normal flow** — shell, fixtures, a restored
  backup — that never got a `UserProfile`.

This command only reports. It never deactivates anything: on a live system some
of these may be legitimate accounts mid-setup, and that call is the operator's.

    python manage.py audit_dashboard_access
    python manage.py audit_dashboard_access --include-superusers
"""
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Report active accounts that reach the staff dashboard with no role.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--include-superusers', action='store_true',
            help='Also list superusers (a superuser is always treated as '
                 'super_admin, so reaching the dashboard is correct for them).')

    def handle(self, *args, **options):
        from customers.models import Customer
        from core.models import UserProfile
        from hr.models import Employee

        profiled = set(UserProfile.objects.values_list('user_id', flat=True))
        customers = set(Customer.objects.exclude(user=None)
                        .values_list('user_id', flat=True))
        employees = set(Employee.objects.exclude(user=None)
                        .values_list('user_id', flat=True))

        limbo = []
        for user in User.objects.filter(is_active=True).order_by('username'):
            if user.pk in profiled or user.pk in customers or user.pk in employees:
                continue
            if user.is_superuser and not options['include_superusers']:
                continue
            limbo.append(user)

        if not limbo:
            self.stdout.write(self.style.SUCCESS(
                'No role-less accounts can reach the staff dashboard.'))
            return

        self.stdout.write(self.style.WARNING(
            f'{len(limbo)} active account(s) reach the staff dashboard with no '
            f'UserProfile, no Employee and no Customer:\n'))
        for user in limbo:
            flag = ' [superuser]' if user.is_superuser else ''
            last = user.last_login.date().isoformat() if user.last_login else 'never'
            self.stdout.write(
                f'  {user.username:34} {user.email or "(no email)":32} '
                f'last_login={last}{flag}')
        self.stdout.write(
            '\nEach of these can log in and see revenue, booking and customer '
            '\ntotals. Review them, then deactivate any that should not exist:'
            '\n  User.objects.filter(username="...").update(is_active=False)')
