"""Super-admin management of per-user permission overrides.

A role supplies a user's defaults; this screen lets a super-admin deviate from
them for one person without inventing a new role. The grid is diffed against
``ROLE_DEFAULTS`` on save, so ticking a box that is already a role default
creates **no row** — the user keeps following the template, and a later role
change re-inherits everything that was never deviated from.
"""
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render

from .capabilities import (
    ALL_CODES, GROUP_ORDER, ROLE_DEFAULTS, capability_rows_for,
    invalidate_capabilities,
)
from .models import AuditLog, UserPermission
from .permissions import SUPER_ADMIN, super_admin_required


def _log(request, action, model, object_id, description):
    AuditLog.objects.create(
        user=request.user, action=action, model_name=model,
        object_id=str(object_id), description=description,
        ip_address=request.META.get('REMOTE_ADDR'),
    )


def _blocked(request, target):
    """Why this target may not be edited, or None.

    A super-admin may not edit their own permissions or another super-admin's.
    That, plus ``can_manage_permissions`` being a role test rather than a
    grantable capability, plus ``is_superuser`` remaining an unconditional
    bypass, is what makes self-lockout impossible.
    """
    if target == request.user:
        return 'You cannot edit your own permissions.'
    if getattr(getattr(target, 'profile', None), 'role', None) == SUPER_ADMIN:
        return 'Super Admin permissions cannot be edited — the role already grants everything.'
    if target.is_superuser:
        return 'A Django superuser bypasses the permission system entirely.'
    if not getattr(target, 'profile', None):
        return ('This user has no profile, so they have no role and no access. '
                'Assign a role first.')
    return None


@login_required
@super_admin_required
def user_permissions_view(request, pk):
    target = get_object_or_404(User.objects.select_related('profile'), pk=pk)

    reason = _blocked(request, target)
    if reason:
        messages.error(request, reason)
        return redirect('users')

    role = target.profile.role
    defaults = ROLE_DEFAULTS.get(role, frozenset())

    if request.method == 'POST':
        if 'reset' in request.POST:
            removed = list(UserPermission.objects.filter(user=target)
                           .values_list('capability', flat=True))
            UserPermission.objects.filter(user=target).delete()
            invalidate_capabilities(target)
            if removed:
                _log(request, 'revoke', 'UserPermission', target.username,
                     f'Reset {target.username} to {target.profile.get_role_display()} '
                     f'defaults, clearing {len(removed)} override(s): '
                     f'{", ".join(sorted(removed))}')
                messages.success(
                    request,
                    f'{len(removed)} override(s) cleared. {target.username} now '
                    f'follows the {target.profile.get_role_display()} defaults.')
            else:
                messages.info(request, 'There were no overrides to clear.')
            return redirect('user_permissions', pk=target.pk)

        checked = {code for code in request.POST.getlist('capabilities')
                   if code in ALL_CODES}
        granted, revoked, cleared = [], [], []
        with transaction.atomic():
            for code in sorted(ALL_CODES):
                wanted = code in checked
                is_default = code in defaults
                if wanted == is_default:
                    # Matches the role template — store nothing, so the user
                    # keeps inheriting this capability from their role.
                    deleted, _ = UserPermission.objects.filter(
                        user=target, capability=code).delete()
                    if deleted:
                        cleared.append(code)
                    continue
                effect = UserPermission.GRANT if wanted else UserPermission.REVOKE
                UserPermission.objects.update_or_create(
                    user=target, capability=code,
                    defaults={'effect': effect, 'granted_by': request.user})
                (granted if wanted else revoked).append(code)
        invalidate_capabilities(target)

        # At most two audit rows per save, not one per capability.
        if granted:
            _log(request, 'grant', 'UserPermission', target.username,
                 f'Granted {", ".join(sorted(granted))} to {target.username}')
        if revoked:
            _log(request, 'revoke', 'UserPermission', target.username,
                 f'Revoked {", ".join(sorted(revoked))} from {target.username}')

        if granted or revoked or cleared:
            parts = []
            if granted:
                parts.append(f'{len(granted)} granted')
            if revoked:
                parts.append(f'{len(revoked)} revoked')
            if cleared:
                parts.append(f'{len(cleared)} reset to default')
            messages.success(request, f'Permissions updated: {", ".join(parts)}.')
        else:
            messages.info(request, 'No changes were made.')
        return redirect('user_permissions', pk=target.pk)

    rows = capability_rows_for(target)

    # Presented module-by-module, each module showing its access levels as
    # labelled rows (Read / Create / edit / Authorise / Delete). That is what
    # "module-wise permissions" means to the person using this screen — the
    # flat list of 60-odd codes it replaced was accurate but unreadable.
    from .capabilities import LEVEL_ORDER, level_of, module_label, module_of

    groups = []
    for group in GROUP_ORDER:
        group_rows = [row for row in rows if row['group'] == group]
        if not group_rows:
            continue
        modules = {}
        for row in group_rows:
            row['level'] = level_of(row['code'])
            modules.setdefault(module_of(row['code']), []).append(row)
        module_list = []
        for module, module_rows in modules.items():
            module_rows.sort(
                key=lambda r: (LEVEL_ORDER.index(r['level'])
                               if r['level'] in LEVEL_ORDER else 99, r['code']))
            writes = [r for r in module_rows if r['level'] != 'Read']
            module_list.append({
                'key': module,
                'label': module_label(module),
                'rows': module_rows,
                # Shown as a badge: "read-only" is derived from the absence of
                # effective write levels, never granted as a thing in itself.
                'read_only': (any(r['effective'] for r in module_rows)
                              and not any(r['effective'] for r in writes)),
                'has_access': any(r['effective'] for r in module_rows),
            })
        module_list.sort(key=lambda m: m['label'])
        groups.append({'name': group, 'modules': module_list,
                       'rows': group_rows})

    return render(request, 'user_permissions.html', {
        'target': target,
        'role_display': target.profile.get_role_display(),
        'groups': groups,
        'override_count': sum(1 for row in rows if row['override']),
        'granted_count': sum(1 for row in rows if row['override'] == 'grant'),
        'revoked_count': sum(1 for row in rows if row['override'] == 'revoke'),
        'effective_count': sum(1 for row in rows if row['effective']),
        'total_count': len(rows),
    })
