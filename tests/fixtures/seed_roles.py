"""Idempotent seed of QA role users + a portal customer (non-staff, no UserProfile).

Run from the repo root:
    env -u PYTHONPATH DJANGO_DEBUG=True /d/samana/.venv312/Scripts/python.exe tests/fixtures/seed_roles.py

Creates (password 'admin123' for all):
  qa_management (role management), qa_accounts (accounts), qa_sales (sales),
  qa_hr (hr)  — all is_staff=True, with UserProfile.
  qa_customer  — is_staff=False, linked to a Customer, NO UserProfile (matches the
                 privilege-escalation "customer with no profile" scenario).

Plus the identities added for the 2026-12 manual run (`specs/MANUAL_RUN.md` §2):
  qa_super, qa_super2 (super_admin), qa_admin (admin), qa_target (sales),
  qa_staff (staff), qa_pm (project_manager), qa_contractor (contractor),
  qa_noprofile (staff user whose UserProfile is removed).

**Why a super_admin *role* user is needed rather than the `admin` superuser.**
`core.permissions.request_allows` returns True for any `is_superuser` *before* any
role or capability lookup, so a denial asserted against `admin` passes vacuously —
it is allowed for the wrong reason. `user_permissions_view` also refuses a Django
superuser as an edit *target*. Scenarios PAY-SEC-09..11 and every PERM-* therefore
need `qa_super` / `qa_super2`, which are staff with a role and nothing more.

None of these users is a superuser. Re-running is safe: users are matched on
username and their role is re-asserted, but existing passwords are left alone.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'samana_erp.settings')
os.environ.setdefault('DJANGO_DEBUG', 'True')

import django  # noqa: E402

django.setup()

from django.contrib.auth.models import User  # noqa: E402
from core.models import UserProfile  # noqa: E402
from customers.models import Customer  # noqa: E402

PWD = 'admin123'

for uname, role in [
    ('qa_management', 'management'),
    ('qa_accounts', 'accounts'),
    ('qa_sales', 'sales'),
    ('qa_hr', 'hr'),
    # ── added for the 2026-12 manual run ──────────────────────────────────────
    ('qa_super', 'super_admin'),      # actor for PERM-* and the payment amendment
    ('qa_super2', 'super_admin'),     # PERM-SEC-02 target: another super_admin
    ('qa_admin', 'admin'),            # the role-admin denial contrast (not a superuser)
    ('qa_target', 'sales'),           # the standard PERM edit target
    ('qa_staff', 'staff'),            # sparsest default capability set
    ('qa_pm', 'project_manager'),     # VIEW_ONLY_ROLES: properties + milestones
    ('qa_contractor', 'contractor'),  # VIEW_ONLY_ROLES: milestones only
]:
    u, created = User.objects.get_or_create(username=uname, defaults={'is_staff': True})
    if created:
        u.set_password(PWD)
        u.is_staff = True
        u.is_superuser = False
        u.save()
    UserProfile.objects.update_or_create(user=u, defaults={'role': role})
    print(f'role user {uname}: {role} ({ "created" if created else "exists" })')

# A staff user with NO UserProfile. qa_customer also lacks one, but it is a portal
# customer, which confounds PERM-SEC-04's "assign a role first" message with the
# portal-isolation rules. This one is staff and roleless, nothing more.
np, created = User.objects.get_or_create(username='qa_noprofile', defaults={'is_staff': True})
if created:
    np.set_password(PWD)
    np.is_staff = True
    np.is_superuser = False
    np.save()
UserProfile.objects.filter(user=np).delete()
print(f'roleless staff qa_noprofile ({ "created" if created else "exists" }), '
      f'profile rows={UserProfile.objects.filter(user=np).count()}')

cu, created = User.objects.get_or_create(username='qa_customer', defaults={'is_staff': False})
if created:
    cu.set_password(PWD)
    cu.is_staff = False
    cu.is_superuser = False
    cu.save()
UserProfile.objects.filter(user=cu).delete()
c, ccreated = Customer.objects.get_or_create(
    user=cu,
    defaults=dict(
        first_name='QA', last_name='Customer', email='qa.customer.qa@example.com',
        phone='+92-300-8888888', cnic='35202-8888888-8',
        address='QA Address', city='Lahore',
    ),
)
print(f'portal customer {cu.username} ({ "new" if created else "exists" }) '
      f'-> customer {c.customer_id} ({ "new" if ccreated else "exists" }), is_staff={cu.is_staff}')
print('DONE')
