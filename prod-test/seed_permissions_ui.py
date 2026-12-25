"""Seed a throwaway database for the permissions-screen UI tests.

Runs against whatever `SQLITE_NAME` points at, so the real `db.sqlite3` is
never touched. Creates one target per role plus the four accounts the screen
must refuse to edit, and prints the primary keys as JSON for the spec to read.

    SQLITE_NAME=perm_ui.sqlite3 python manage.py migrate
    SQLITE_NAME=perm_ui.sqlite3 python prod-test/seed_permissions_ui.py
"""
import json
import os
import sys

import django

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'samana_erp.settings')
django.setup()

from django.contrib.auth.models import User  # noqa: E402

from core.models import UserPermission, UserProfile  # noqa: E402

PASSWORD = 'UiProbe@2026'


def user(username, role=None, superuser=False):
    User.objects.filter(username=username).delete()
    if superuser:
        account = User.objects.create_superuser(username, f'{username}@e.com', PASSWORD)
    else:
        account = User.objects.create_user(username, f'{username}@e.com', PASSWORD)
    if role:
        UserProfile.objects.create(user=account, role=role)
    return account


# The super-admin doing the editing. A plain profile, not a Django superuser:
# `_blocked` lets a superuser through the screen but the capability layer
# short-circuits them to ALL_CODES, which would hide real behaviour.
editor = user('ui_editor', 'super_admin')

targets = {
    'sales': user('ui_sales', 'sales'),
    'accounts': user('ui_accounts', 'accounts'),
    'hr': user('ui_hr', 'hr'),
    'management': user('ui_management', 'management'),
    'staff': user('ui_staff', 'staff'),
}

# The four the screen must refuse, each for a different reason.
refused = {
    'super_admin': user('ui_other_admin', 'super_admin'),
    'superuser': user('ui_superuser', 'admin', superuser=True),
    'no_profile': user('ui_no_profile'),
}

# A target carrying existing overrides, so the screen is exercised against
# saved data rather than only against role defaults.
messy = user('ui_messy', 'sales')
UserPermission.objects.create(
    user=messy, capability='payments.create', effect=UserPermission.GRANT)
UserPermission.objects.create(
    user=messy, capability='expenses.manage', effect=UserPermission.GRANT)
UserPermission.objects.create(
    user=messy, capability='expenses.approve', effect=UserPermission.GRANT)
UserPermission.objects.create(
    user=messy, capability='leads.view', effect=UserPermission.REVOKE)

print(json.dumps({
    'password': PASSWORD,
    'editor': editor.username,
    'editor_pk': editor.pk,
    'targets': {role: account.pk for role, account in targets.items()},
    'refused': {why: account.pk for why, account in refused.items()},
    'messy': messy.pk,
}, indent=2))
