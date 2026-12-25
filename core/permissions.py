from functools import wraps
from django.shortcuts import redirect
from django.contrib import messages

# ─── Role constants and groups ─────────────────────────────────────────────
SUPER_ADMIN = 'super_admin'
ADMIN = 'admin'
MANAGEMENT = 'management'
ACCOUNTS = 'accounts'
SALES = 'sales'
HR = 'hr'
PROJECT_MANAGER = 'project_manager'
CONTRACTOR = 'contractor'
STAFF = 'staff'

# super_admin + admin + management: full module access (except user management/backup)
MANAGEMENT_ROLES = (SUPER_ADMIN, ADMIN, MANAGEMENT)
# super_admin + admin + management + accounts: finance (payments) access
FINANCE_ROLES = (SUPER_ADMIN, ADMIN, MANAGEMENT, ACCOUNTS)
# super_admin + admin: user management and database backup
ADMIN_ROLES = (SUPER_ADMIN, ADMIN)
# Payments view/create (sales is excluded)
PAYMENTS_ACCESS_ROLES = (SUPER_ADMIN, ADMIN, MANAGEMENT, ACCOUNTS)
# HR management (employees, salary, attendance, leave, payroll)
HR_MANAGEMENT_ROLES = (SUPER_ADMIN, ADMIN, MANAGEMENT, HR)
# Payroll viewing + processing (accounts can record salary payments)
PAYROLL_ROLES = (SUPER_ADMIN, ADMIN, MANAGEMENT, HR, ACCOUNTS)
# Payment verification is maker-checker: accounts, admin and super_admin only.
PAYMENT_VERIFIER_ROLES = (SUPER_ADMIN, ADMIN, ACCOUNTS)
PAYMENT_CREATE_ROLES = (SUPER_ADMIN, ADMIN, MANAGEMENT, ACCOUNTS, SALES)
#: Who may open a booking on the web. The same five that may record a payment —
#: opening a booking *is* recording a pending advance — and exactly the set
#: `bookings/tests_maker_checker.py` exercises for the web form
#: ('management', 'sales', 'accounts', 'admin', 'super_admin'). Excludes hr,
#: project_manager, contractor, staff and portal customers; letting those in is
#: how a portal account came to be able to book a plot for someone else (F15).
#: Note the DRF `BookingViewSet` write tuple is narrower (no accounts) — the two
#: surfaces genuinely differ, and both are pinned by tests.
BOOKING_CREATE_ROLES = PAYMENT_CREATE_ROLES
# Roles with ordinary ERP view access. Limited view-only roles are added below.
BASE_VIEW_ROLES = (
    SUPER_ADMIN, ADMIN, MANAGEMENT, ACCOUNTS, SALES, HR, STAFF,
)
PROPERTY_VIEW_ROLES = BASE_VIEW_ROLES + (PROJECT_MANAGER,)
MILESTONE_VIEW_ROLES = BASE_VIEW_ROLES + (PROJECT_MANAGER, CONTRACTOR)
AGENT_VIEW_ROLES = BASE_VIEW_ROLES
AI_VIEW_ROLES = BASE_VIEW_ROLES
LEAD_VIEW_ROLES = MANAGEMENT_ROLES + (ACCOUNTS, SALES)
# Explicit limited-role modules. These roles get no other ERP module access.
VIEW_ONLY_ROLES = {
    PROJECT_MANAGER: ('properties', 'milestones'),
    CONTRACTOR: ('milestones',),
}


def is_portal_customer(user):
    """True if the (authenticated) user is a portal customer — i.e. linked to a
    Customer row. Portal customers must not read staff/financial data via the API."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    from customers.models import Customer
    return Customer.objects.filter(user=user).exists()


def user_role_allows(request, roles, capability=None):
    """True when the request user is a superuser or holds the gated access.

    The least-privilege gate every DRF permission class funnels through. Keeps
    its original two-argument signature, so existing call sites became
    capability-aware without being touched; pass ``capability=`` explicitly
    where one URL name serves two different role tuples (a read tuple and a
    wider create tuple, say), since the URL alone cannot distinguish them.
    """
    return request_allows(request, roles, capability=capability)


def api_write_allows(request, view, roles):
    """Role test for a DRF write, closed by an explicit revoke.

    The rule is deliberately narrow: **an explicit revoke denies; nothing else
    changes.** A capability the user simply never had by role default does not
    deny, and a grant does not widen.

    Both halves of that are load-bearing, and the second was got wrong first.

    *Why a grant cannot widen:* several API write tuples diverge from the
    capability that names the same action — ``booking`` writes exclude
    ``accounts`` while ``bookings.create`` includes it — so honouring grants
    would move default access under cover of a wiring fix.

    *Why a non-default must not deny:* the obvious formulation,
    ``role_floor and code in effective_capabilities(user)``, still subtracts.
    ``sales`` may POST a reservation by role, but ``properties.manage`` is not a
    sales default, so that rule silently took the endpoint away.
    ``api/tests_api_permission_matrix`` caught it on six endpoints.

    What remains is exactly what the client asked for and what the API was
    missing: "restrict this user from editing payments" now holds on every
    surface, where before it held only on the web.
    """
    if not request_allows(request, roles):
        return False

    from .capabilities import api_write_capability, is_revoked
    code = api_write_capability(request, view)
    if code is None:
        return True
    return not is_revoked(getattr(request, 'user', None), code)


def request_allows(request, roles, capability=None):
    """Capability-aware membership test. The single gate for web and API.

    Resolution order:

    1. unauthenticated -> ``False``; superuser -> ``True``.
    2. If a capability applies — either passed explicitly or resolved from the
       current URL name — and the registry's role tuple for it is **identical**
       to ``roles``, decide on the user's effective capabilities, which is what
       makes per-user grants and revokes take effect.
    3. Otherwise fall back to the plain role membership test.

    Step 3 is a deliberate safety valve: if the registry and the call site ever
    disagree about which roles guard a view, the gate degrades to today's
    behaviour rather than silently widening or narrowing access.
    ``core.tests_capability_parity`` asserts that no such disagreement exists.
    """
    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True

    from .capabilities import (
        BY_CODE, capability_for_request, effective_capabilities,
    )
    code = capability if capability is not None else capability_for_request(request)
    if code is not None:
        spec = BY_CODE.get(code)
        if spec is not None and (
                capability is not None or tuple(spec.roles) == tuple(roles)):
            return code in effective_capabilities(user)

    role = getattr(getattr(user, 'profile', None), 'role', None)
    return role in roles


def get_user_role(request):
    """Return the effective ERP role for the request user (or None)."""
    if not request.user.is_authenticated:
        return None
    if request.user.is_superuser:
        return SUPER_ADMIN
    profile = getattr(request.user, 'profile', None)
    if profile:
        return profile.role
    return None


def user_has_role(request, *roles):
    return get_user_role(request) in roles


def _web_gate(view_func, roles, gate_name):
    """The one web-page gate. Every role decorator below is a thin alias.

    The four-branch ladder is exactly what the eight hand-written decorators
    did before they were collapsed here:

    1. not authenticated      -> redirect('login')
    2. ``is_superuser``       -> allow, unconditionally, before any role or
                                 capability lookup is attempted
    3. permitted              -> allow
    4. otherwise              -> ``messages.error(... 'permission' ...)`` +
                                 redirect('dashboard')

    Three contracts depend on that shape and are asserted by the existing
    suite: a web denial is a **302 to the dashboard** carrying a message
    containing the word "permission" (never a 403), and a superuser bypasses
    everything.

    ``_erp_roles`` / ``_erp_gate`` are stamped on the wrapper so the URLconf
    can be introspected to prove the capability registry agrees with the role
    tuple actually guarding each view — see ``core.capabilities``.
    """
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('login')
        if request.user.is_superuser:
            return view_func(request, *args, **kwargs)
        if request_allows(request, roles):
            return view_func(request, *args, **kwargs)
        messages.error(request, 'You do not have permission to access this page.')
        return redirect('dashboard')

    wrapper._erp_roles = tuple(roles)
    wrapper._erp_gate = gate_name
    return wrapper


def role_required(*roles):
    """Gate a view on an explicit set of roles.

    Usage: ``@role_required('super_admin', 'admin')`` or
    ``@role_required(*PROPERTY_VIEW_ROLES)``.
    """
    def decorator(view_func):
        return _web_gate(view_func, roles, 'role_required')
    return decorator


def super_admin_required(view_func):
    """Allow only super_admin."""
    return _web_gate(view_func, (SUPER_ADMIN,), 'super_admin_required')


def admin_or_above(view_func):
    """Allow super_admin and admin."""
    return _web_gate(view_func, ADMIN_ROLES, 'admin_or_above')


def management_or_above(view_func):
    """Allow super_admin, admin and management."""
    return _web_gate(view_func, MANAGEMENT_ROLES, 'management_or_above')


def finance_or_above(view_func):
    """Allow super_admin, admin, management and accounts."""
    return _web_gate(view_func, FINANCE_ROLES, 'finance_or_above')


def payments_access(view_func):
    """Allow payment view/detail: super_admin, admin, management, accounts."""
    return _web_gate(view_func, PAYMENTS_ACCESS_ROLES, 'payments_access')


def payment_create_access(view_func):
    """Allow recording a pending payment, including sales."""
    return _web_gate(view_func, PAYMENT_CREATE_ROLES, 'payment_create_access')


def booking_create_access(view_func):
    """Allow opening a booking: super_admin, admin, management, sales."""
    return _web_gate(view_func, BOOKING_CREATE_ROLES, 'booking_create_access')


def hr_required(view_func):
    """Allow HR management: super_admin, admin, management, hr."""
    return _web_gate(view_func, HR_MANAGEMENT_ROLES, 'hr_required')


def payroll_access(view_func):
    """Allow payroll view/process: super_admin, admin, management, hr, accounts."""
    return _web_gate(view_func, PAYROLL_ROLES, 'payroll_access')
