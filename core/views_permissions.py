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

    # ── Presentation ────────────────────────────────────────────────────────
    # The people using this screen are sales staff, accountants and HR staff,
    # so it speaks their language: plain row names, one access ladder, and no
    # permission codes. All of that comes from the display tables in
    # `core.capabilities`; nothing here decides access. The codes still travel
    # as the checkbox values, because that is what `request.POST` must contain
    # for the (untouched) save branch above.
    from .capabilities import (
        ADMIN_SECTION_NOTE, CAUTIONS, DELETIONS_ARE_AUDIT_LOGGED, DISPLAY,
        DISPLAY_GROUP_ORDER, LADDER, MAKER_CHECKER_AREAS,
        PAYMENT_MAKER_CHECKER_NOTE, VIEW_DEPENDENCY, display_for,
    )

    by_code = {row['code']: row for row in rows}
    ladder_rank = {level: i for i, level in enumerate(LADDER)}

    prepared = []
    for row in rows:
        label, group, level = display_for(row['code'])
        dependency = VIEW_DEPENDENCY.get(row['code'])
        caution = CAUTIONS.get(row['code'])
        view_code = dependency[0] if dependency else ''
        area = dependency[1] if dependency else ''
        prepared.append({
            **row,
            'name': label,
            'display_group': group,
            'level': level,
            'rank': ladder_rank.get(level, 0),
            # True when the person could act on an area they cannot see. The
            # browser keeps this live as switches are toggled; this is the
            # value for the first paint, which matters for data saved before
            # the dependency rule existed.
            'needs_view': bool(
                view_code and row['effective']
                and not by_code.get(view_code, {}).get('effective')),
            'view_code': view_code,
            'area': area,
            'caution_kind': caution[0] if caution else '',
            'caution_text': caution[1] if caution else '',
            # Only say deletions are logged while they actually are.
            'caution_logged': bool(
                caution and caution[0] == 'delete' and DELETIONS_ARE_AUDIT_LOGGED),
            'changed': bool(row['override']),
        })

    groups = []
    for group in DISPLAY_GROUP_ORDER:
        group_rows = [r for r in prepared if r['display_group'] == group]
        if not group_rows:
            continue
        # Weakest level first, so each area reads as a ladder down the column.
        #
        # Within a level, a row that others depend on comes first. Two rows can
        # share a level and still depend on one another: "See everyone's
        # notifications" needs "See their own notifications" and both are View,
        # so plain alphabetical order put the dependent above its prerequisite.
        prerequisites = {view for view, _ in VIEW_DEPENDENCY.values()}
        group_rows.sort(key=lambda r: (
            r['rank'], 0 if r['code'] in prerequisites else 1, r['name']))
        groups.append({
            'name': group,
            'rows': group_rows,
            'is_admin': group == 'Administrator',
            'note': ADMIN_SECTION_NOTE if group == 'Administrator' else '',
            'on_count': sum(1 for r in group_rows if r['effective']),
        })

    # Separation-of-duties pairs the browser must confirm before saving.
    # Payments are absent on purpose and get a reassurance note instead:
    # `payment_verify_view` already refuses to let the recorder verify their
    # own payment, so the usual warning would be untrue there.
    maker_checker = [
        {'area': area, 'makers': list(makers), 'checkers': list(checkers)}
        for area, makers, checkers in MAKER_CHECKER_AREAS
    ]

    return render(request, 'user_permissions.html', {
        'target': target,
        'target_name': target.get_full_name() or target.username,
        'role_display': target.profile.get_role_display(),
        'groups': groups,
        # Passed as plain Python so the template can use `json_script`, which
        # serialises and escapes in one step. The previous `json.dumps` + `|safe`
        # was correct in fact — the data is built from module constants, never
        # user input — but `properties.tests_stage1_xss` bans `|safe` outright
        # in templates, and that blanket rule is worth more than this exception.
        'maker_checker_data': maker_checker,
        'dependency_data': {code: {'view': view, 'area': area}
                            for code, (view, area) in VIEW_DEPENDENCY.items()},
        'payment_pair_data': {
            'codes': ['payments.create', 'payments.verify'],
            'note': PAYMENT_MAKER_CHECKER_NOTE,
        },
        'override_count': sum(1 for row in rows if row['override']),
        'granted_count': sum(1 for row in rows if row['override'] == 'grant'),
        'revoked_count': sum(1 for row in rows if row['override'] == 'revoke'),
        'effective_count': sum(1 for row in rows if row['effective']),
        'total_count': len(rows),
    })
