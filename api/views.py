from django.contrib.auth import authenticate
from django.contrib.auth import login as auth_login
from django.contrib.auth import logout as auth_logout
from django.contrib.auth.models import User
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from customers.models import Customer
from payments.models import Payment


def _is_customer_user(user):
    return Customer.objects.filter(user=user).exists()


MAX_LOGIN_ATTEMPTS = 5
LOGIN_LOCKOUT_MINUTES = 15
#: Per-IP ceiling. Deliberately far above the per-account limit: a single office
#: NATs every employee behind one address, so this must tolerate a whole team
#: fumbling passwords on a Monday morning without locking the building out. It
#: exists only to blunt a distributed username sweep from one host.
MAX_LOGIN_ATTEMPTS_PER_IP = 50


def _login_locked_out(username, ip):
    """True if the account/IP has exceeded the failed-attempt threshold.

    Counts only failures against **existing** usernames for the IP tally. A
    sweep over invented names used to count toward the shared-IP ceiling, so
    15 requests naming nobody at all could lock out every real account behind
    that address.
    """
    from django.utils import timezone as tz
    from datetime import timedelta
    from django.contrib.auth.models import User
    from core.models import LoginAttempt
    cutoff = tz.now() - timedelta(minutes=LOGIN_LOCKOUT_MINUTES)
    recent = LoginAttempt.objects.filter(
        username=username, is_success=False, timestamp__gte=cutoff
    ).count()
    if recent >= MAX_LOGIN_ATTEMPTS:
        return True
    if not ip:
        return False
    real_usernames = set(
        User.objects.filter(
            username__in=LoginAttempt.objects.filter(
                ip_address=ip, is_success=False, timestamp__gte=cutoff,
            ).values_list('username', flat=True)
        ).values_list('username', flat=True)
    )
    if not real_usernames:
        return False
    recent_ip = LoginAttempt.objects.filter(
        ip_address=ip, is_success=False, timestamp__gte=cutoff,
        username__in=real_usernames,
    ).count()
    return recent_ip >= MAX_LOGIN_ATTEMPTS_PER_IP


def _record_login_attempt(username, ip, success):
    from core.models import LoginAttempt
    LoginAttempt.objects.create(
        username=username, ip_address=ip, is_success=success
    )


def _user_payload(user):
    is_customer = _is_customer_user(user)
    role = None
    if hasattr(user, 'profile') and user.profile:
        role = user.profile.role
    return {
        'id': user.id,
        'username': user.username,
        'email': user.email,
        'full_name': user.get_full_name() or user.username,
        'is_staff': user.is_staff,
        'is_superuser': user.is_superuser,
        'is_customer': is_customer,
        'role': role or ('customer' if is_customer else None),
    }


@ensure_csrf_cookie
@api_view(['GET'])
@permission_classes([AllowAny])
def csrf_token(request):
    """Sets the csrftoken cookie so the SPA can send X-CSRFToken on unsafe calls."""
    return Response({'detail': 'CSRF cookie set'})


@api_view(['POST'])
@permission_classes([AllowAny])
def api_login(request):
    username = request.data.get('username', '')
    password = request.data.get('password', '')
    ip = request.META.get('REMOTE_ADDR')

    if _login_locked_out(username, ip):
        # Deliberately NOT recorded: a request rejected *by* the lockout used to
        # be written back as another failure, so every retry pushed the 15-minute
        # window forward and the lock never expired while traffic continued.
        return Response(
            {'detail': 'Too many failed attempts. Try again after 15 minutes.'},
            status=status.HTTP_429_TOO_MANY_REQUESTS
        )

    user = authenticate(request, username=username, password=password)

    if user is None:
        # Tell a deactivated user why — but ONLY once they have proved the
        # password. ``authenticate`` returns None for inactive users, so the
        # explicit check below is what distinguishes the two cases.
        #
        # This used to answer "your account has been deactivated" (403) for any
        # inactive username, whatever password was supplied, while an unknown
        # username got "invalid username or password" (400). That difference is
        # a free account-existence oracle: anyone could probe the login endpoint
        # with a junk password and learn which usernames are real.
        #
        # The web login already takes the stricter line and says so in a
        # comment (`core/views.py`, finding F12): "a distinct 'account
        # deactivated' reply would confirm the account exists". The two
        # surfaces disagreed; this makes the API match.
        #
        # Gating on the password keeps the helpful message for the person it is
        # actually for — someone who knows their own password and is confused
        # about why they cannot get in — while telling a prober nothing, since
        # they would already need the password to see it.
        existing = User.objects.filter(username=username).first()
        _record_login_attempt(username, ip, False)
        if (existing is not None and not existing.is_active
                and existing.check_password(password)):
            return Response({'detail': 'Your account has been deactivated. Contact an administrator.'},
                            status=status.HTTP_403_FORBIDDEN)
        return Response({'detail': 'Invalid username or password.'},
                        status=status.HTTP_400_BAD_REQUEST)

    _record_login_attempt(username, ip, True)
    auth_login(request, user)
    from core.models import AuditLog
    AuditLog.objects.create(
        user=user, action='login', model_name='User',
        description=f'{user.username} logged in',
        ip_address=ip,
    )
    return Response(_user_payload(user))


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_logout(request):
    from core.models import AuditLog
    AuditLog.objects.create(
        user=request.user, action='logout', model_name='User',
        description=f'{request.user.username} logged out',
        ip_address=request.META.get('REMOTE_ADDR'),
    )
    auth_logout(request)
    return Response({'detail': 'Logged out.'})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def current_user(request):
    return Response(_user_payload(request.user))


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def portal_dashboard(request):
    """Customer-only dashboard summary: their bookings, payments, installments."""
    customer = Customer.objects.filter(user=request.user).first()
    if customer is None:
        return Response({'detail': 'No customer profile linked to this account.'},
                        status=status.HTTP_403_FORBIDDEN)

    active_statuses = ['pending', 'confirmed', 'active']
    bookings = customer.bookings.select_related('plot', 'plot__project').all()

    active_bookings = [b for b in bookings if b.status in active_statuses]
    total_amount = sum((b.total_amount for b in active_bookings), 0)
    total_paid = sum(
        (p.amount for p in Payment.objects.filter(booking__customer=customer, status='verified')), 0
    )

    payments = (
        Payment.objects.filter(booking__customer=customer)
        .select_related('booking')
        .order_by('-payment_date', '-created_at')
    )

    booking_payload = []
    installments = []
    for b in bookings:
        plan = getattr(b, 'installment_plan', None)
        plan_installments = list(plan.installments.all().order_by('installment_number')) if plan else []
        installments.extend(plan_installments)
        booking_payload.append({
            'id': b.id,
            'booking_id': b.booking_id,
            'plot_number': b.plot.plot_number,
            'project': b.plot.project.name if b.plot.project else None,
            'total_amount': float(b.total_amount),
            'advance_paid': float(b.advance_paid),
            'remaining_balance': float(b.remaining_balance),
            'status': b.status,
            'booking_date': b.booking_date,
            'payment_progress': b.payment_progress,
        })

    installment_payload = [{
        'id': ins.id,
        'booking_id': ins.plan.booking.booking_id,
        'installment_number': ins.installment_number,
        'due_date': ins.due_date,
        'amount': float(ins.amount),
        'late_fee': float(ins.late_fee),
        'paid_amount': float(ins.paid_amount),
        'remaining_amount': float(ins.remaining_amount),
        'status': ins.status,
    } for ins in installments]

    pending_installments = [i for i in installment_payload if i['status'] == 'pending']
    overdue_installments = [i for i in installment_payload if i['status'] == 'overdue']
    next_due = min(pending_installments + overdue_installments, key=lambda i: i['due_date']) \
        if (pending_installments or overdue_installments) else None

    return Response({
        'customer': {
            'customer_id': customer.customer_id,
            'full_name': customer.full_name,
            'email': customer.email,
            'phone': customer.phone,
            'city': customer.city,
        },
        'summary': {
            'total_bookings': bookings.count(),
            'total_amount': float(total_amount),
            'total_paid': float(total_paid),
            'remaining_balance': float(total_amount - total_paid),
            'pending_installments': len(pending_installments),
            'overdue_installments': len(overdue_installments),
            'next_due': next_due,
        },
        'bookings': booking_payload,
        'payments': [
            {
                'id': p.id,
                'payment_id': p.payment_id,
                'booking_id': p.booking.booking_id,
                'amount': float(p.amount),
                'payment_date': p.payment_date,
                'payment_method': p.get_payment_method_display(),
                'status': p.status,
            }
            for p in payments
        ],
        'installments': installment_payload,
    })