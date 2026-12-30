from .permissions import get_user_role, SUPER_ADMIN


def user_theme_processor(request):
    """Pass the logged-in user's saved theme to all templates."""
    if request.user.is_authenticated:
        profile = getattr(request.user, 'profile', None)
        if profile:
            return {'user_theme': profile.theme}
    return {'user_theme': 'professional-blue'}


def erp_context(request):
    """Per-user capability flags for role-aware UI.

    **These control visibility only.** They hide menu entries and buttons; the
    gate that actually refuses a request is the view decorator or the DRF
    permission class. A hidden link is not a protected URL.

    Every flag name is unchanged from the role-based version, so the ~70
    template usages and the sidebar-scraping tests keep working — only the
    expression behind each name moved from "role in TUPLE" to a capability
    lookup, which is what makes per-user grants and revokes show up in the UI.
    ``user_capabilities`` is exposed so new templates need no new flag.
    """
    from django.conf import settings
    from .capabilities import effective_capabilities

    role = get_user_role(request)
    user = request.user
    if user.is_authenticated:
        display_name = user.get_full_name() or user.username
        initials = (display_name[0] if display_name else 'U').upper()
    else:
        display_name = ''
        initials = ''

    caps = effective_capabilities(user if user.is_authenticated else None)
    has = caps.__contains__

    # The avatar in the top bar and the sidebar showed initials even after a
    # photo had been set, because only the profile card knew about the photo.
    # Resolved here so every avatar in the chrome gets it from one place.
    #
    # `employee` is fetched once and reused: `is_employee` below already paid
    # for this lookup, so reading the photo costs no extra query.
    employee = getattr(user, 'employee', None) if user.is_authenticated else None
    photo_url = ''
    if employee is not None and employee.photo:
        from django.urls import reverse
        photo_url = reverse('hr_employee_photo', args=[employee.pk])

    return {
        'user_role': role,
        'user_display_name': display_name,
        'user_initials': initials,
        'user_photo_url': photo_url,
        'is_employee': bool(employee),
        'user_capabilities': caps,
        'can_view_payments': has('payments.view'),
        # Each sidebar item must be gated on the capability that governs its own
        # route, not on a neighbour's. The Finance section used to hang entirely
        # off `can_view_payments`, so granting `installments.view` opened the
        # page but showed no link, and granting `payments.view` advertised pages
        # that then refused the user (finding F17).
        'can_view_installments': has('installments.view'),
        'can_view_customers': has('customers.view'),
        'can_manage_customers': has('customers.manage'),
        'can_view_bookings': has('bookings.view'),
        'can_view_properties': has('properties.view'),
        # Section *headers* gate on the union of what they contain, so a user
        # granted any one capability inside still sees the heading that holds
        # its link. Each link then gates on its own capability.
        'can_view_finance_nav': (has('payments.view') or has('installments.view')
                                 or has('refunds.view') or has('reports.view')),
        'can_view_ledger_nav': (has('expenses.view') or has('ledger.view')),
        'can_view_refunds': has('refunds.view'),
        'can_view_ledger': has('ledger.view'),
        'can_view_expenses': has('expenses.view'),
        'can_manage_users': has('users.manage'),
        'can_verify_payments': has('payments.verify'),
        'can_view_users': has('users.view'),
        'can_backup': has('backup.run'),
        'can_audit': has('audit.view'),
        'can_delete': has('records.delete'),
        'can_view_leads': has('leads.view'),
        'can_view_reports': has('reports.view'),
        'can_manage_settings': has('settings.manage'),
        'can_manage_hr': has('hr.manage'),
        'can_view_payroll': has('hr.view'),
        # Deliberately a role test, not a capability: the permission screen
        # must never be grantable, or a granted admin could escalate itself.
        'can_manage_permissions': (
            user.is_authenticated and (user.is_superuser or role == SUPER_ADMIN)),
        'whatsapp_number': getattr(settings, 'WHATSAPP_PHONE_NUMBER', ''),
    }


def company_context(request):
    """Expose company branding/settings to every template."""
    from .models import CompanySettings
    try:
        company = CompanySettings.load()
    except Exception:
        company = None
    currency_symbol = getattr(company, 'currency_symbol', 'Rs.') or 'Rs.'
    return {
        'company': company,
        'company_name': getattr(company, 'company_name', 'Samana Builders') or 'Samana Builders',
        'currency_symbol': currency_symbol,
    }
