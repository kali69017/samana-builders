from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.models import User
from django.contrib import messages
import re
from django.db.models import Sum, Count, Q
from django.db import IntegrityError, transaction
from django.db.models.functions import TruncMonth, TruncWeek, TruncYear
from django.http import JsonResponse, HttpResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from datetime import date, timedelta
from decimal import Decimal
from .models import UserProfile, AuditLog
from .forms import UserForm, UserProfileForm, CreateUserForm, UserEditForm, RestoreBackupForm
from .permissions import (
    role_required, super_admin_required, admin_or_above,
    management_or_above, finance_or_above, payments_access, get_user_role,
    payment_create_access, booking_create_access,
    PROPERTY_VIEW_ROLES, AI_VIEW_ROLES,
)
from customers.models import Customer, CustomerNominee
from properties.models import Project, Plot
from bookings.models import Booking, Installment
from payments.models import Payment
from expenses.models import Expense
from finance.reporting import (
    get_financial_metrics, collected_by_payment_type, collected_by_method,
    collected_by_project, recognized_revenue_series,
)


HISTORY_VISIBLE_LIMIT = 4


def _post_login_target(user):
    """Employees go straight to their Leave portal; customers (non-staff) go
    to the React customer portal; staff go to the ERP dashboard."""
    if getattr(user, 'employee', None):
        return 'hr_my_leave'
    if user.is_staff or hasattr(user, 'profile'):
        return 'dashboard'
    if Customer.objects.filter(user=user).exists():
        return '/portal'
    return 'dashboard'


def login_view(request):
    if request.user.is_authenticated:
        return redirect(_post_login_target(request.user))
    
    if request.method == 'POST':
        form = AuthenticationForm(request, data=request.POST)
        username = request.POST.get('username', '')
        ip = request.META.get('REMOTE_ADDR')

        # Brute-force guard: 5 failed attempts per 15 minutes locks the account.
        from api.views import _login_locked_out, _record_login_attempt
        if _login_locked_out(username, ip):
            # Deliberately NOT recorded — see api.views.api_login. Writing the
            # rejected attempt back as a failure kept the window alive forever
            # under sustained traffic.
            messages.error(request, 'Too many failed attempts. Try again after 15 minutes.')
            return render(request, 'login.html', {'form': form})

        if form.is_valid():
            user = form.get_user()
            # No is_active check here: Django's ModelBackend already refuses an
            # inactive user, so AuthenticationForm never validates for one and
            # this branch could not be reached (finding F12). The generic
            # "invalid username or password" they get instead is also the
            # better answer — a distinct "account deactivated" reply would
            # confirm the account exists.
            _record_login_attempt(username, ip, True)
            login(request, user)
            AuditLog.objects.create(
                user=user, action='login', model_name='User',
                description=f'{user.username} logged in',
                ip_address=request.META.get('REMOTE_ADDR')
            )
            messages.success(request, f'Welcome back, {user.get_full_name() or user.username}!')
            return redirect(_post_login_target(user))
        else:
            _record_login_attempt(username, ip, False)
            messages.error(request, 'Invalid username or password.')
    else:
        form = AuthenticationForm()
    
    return render(request, 'login.html', {'form': form})


def logout_view(request):
    if request.user.is_authenticated:
        AuditLog.objects.create(
            user=request.user, action='logout', model_name='User',
            description=f'{request.user.username} logged out',
            ip_address=request.META.get('REMOTE_ADDR')
        )
    logout(request)
    return redirect('login')


def password_reset_request_view(request):
    """Step 1: accept an email, generate a 6-digit code, email it, and store
    the pending user id in the session for step 2 verification."""
    if request.method == 'POST':
        email = request.POST.get('email', '').strip().lower()
        user = User.objects.filter(email__iexact=email).first()
        if user and user.is_active:
            from .models import PasswordResetCode
            PasswordResetCode.objects.filter(user=user, used=False).update(used=True, used_at=timezone.now())

            code = '{:06d}'.format(__import__('random').SystemRandom().randrange(0, 1000000))
            expiry = timezone.now() + timedelta(minutes=15)
            PasswordResetCode.objects.create(user=user, code=code, expires_at=expiry)

            from notifications.services import EmailService
            EmailService.send(
                to_email=user.email,
                subject='Your Samana ERP Password Reset Code',
                message=(
                    'Hi ' + (user.get_full_name() or user.username) + ',\n\n'
                    'Your password reset verification code is:\n\n'
                    '      ' + code + '\n\n'
                    'This code is valid for 15 minutes. If you did not request a '
                    'password reset, you can safely ignore this email.\n\n'
                    'Regards,\nSamana Builders & Developers'
                ),
            )

            request.session['reset_user_id'] = user.pk
            request.session['reset_email'] = user.email
        messages.success(request, 'If an account exists for that email, a password reset code has been sent. Please check your inbox.')
        return redirect('password_reset_verify')

    return render(request, 'password_reset_request.html')


def password_reset_verify_view(request):
    """Step 2: verify the emailed code and set a new password."""
    reset_user_id = request.session.get('reset_user_id')
    user = User.objects.filter(pk=reset_user_id).first() if reset_user_id else None

    if request.method == 'POST':
        if user is None:
            messages.error(request, 'Your reset session has expired. Please start again.')
            return redirect('password_reset_request')

        code = request.POST.get('code', '').strip()
        new_password = request.POST.get('new_password', '')
        confirm = request.POST.get('confirm_password', '')

        if new_password != confirm:
            messages.error(request, 'Passwords do not match.')
        elif len(new_password) < 6:
            messages.error(request, 'Password must be at least 6 characters.')
        else:
            from .models import PasswordResetCode
            reset = PasswordResetCode.objects.filter(
                user=user, code=code, used=False
            ).order_by('-created_at').first()
            if reset and not reset.is_expired:
                reset.used = True
                reset.used_at = timezone.now()
                reset.save()
                user.set_password(new_password)
                user.save()
                AuditLog.objects.create(
                    user=user, action='update', model_name='User',
                    description=f'Password reset for {user.username} via email code',
                    ip_address=request.META.get('REMOTE_ADDR'),
                )
                request.session.pop('reset_user_id', None)
                request.session.pop('reset_email', None)
                messages.success(request, 'Your password has been reset successfully. Please log in.')
                return redirect('login')
            else:
                messages.error(request, 'Invalid or expired verification code.')

    context = {'user': user}
    return render(request, 'password_reset_verify.html', context)


@login_required
def dashboard_view(request):
    # Employees use their own self-service Leave portal — never show them
    # the admin dashboard or its menus.
    if getattr(request.user, 'employee', None):
        return redirect('hr_my_leave')

    # Portal customers must never see the business dashboard (revenue/roster KPIs);
    # they get their own portal. This closes the /customers/ -> /dashboard/ hop
    # (CUS-SEC-05) as well as any direct navigation.
    from core.permissions import is_portal_customer
    if is_portal_customer(request.user):
        return redirect('portal')

    today = timezone.localdate()
    month_start = today.replace(day=1)
    all_time_start = date(2000, 1, 1)

    verified_payments_qs = Payment.objects.filter(status='verified')
    metrics_all = get_financial_metrics(all_time_start, today)
    metrics_month = get_financial_metrics(month_start, today)

    collected = metrics_all.collected
    recognized_revenue = metrics_all.recognized_revenue
    monthly_collected = metrics_month.collected
    monthly_recognized_revenue = metrics_month.recognized_revenue
    total_expenses = metrics_all.expenses
    net_profit = metrics_all.profit
    total_revenue = collected
    monthly_revenue = monthly_collected

    # Recognized revenue trend (last 12 months), from posted ledger lines.
    twelve_months_ago = today - timedelta(days=365)
    monthly_revenue_data = [
        {'label': bucket.strftime('%b %Y'), 'amount': float(amount)}
        for bucket, amount in recognized_revenue_series(
            twelve_months_ago, today, 'month')
    ]

    max_amount = max(
        [item['amount'] for item in monthly_revenue_data], default=0
    ) or 1
    for item in monthly_revenue_data:
        item['pct'] = round((item['amount'] / max_amount) * 100, 1)

    # Collections by payment type, from verified payments.
    type_labels = dict(Payment.PAYMENT_TYPE_CHOICES)
    payment_type_data = [
        {'type': type_labels.get(key, key), 'total': float(total)}
        for key, total in collected_by_payment_type(all_time_start, today).items()
    ]
    payment_type_data.sort(key=lambda item: item['total'], reverse=True)

    # Collection rate trend (last 12 months)
    collection_trend = []
    for i in range(11, -1, -1):
        target_date = today - timedelta(days=30 * i)
        m_start = target_date.replace(day=1)
        if m_start.month == 12:
            m_end = m_start.replace(year=m_start.year + 1, month=1, day=1)
        else:
            m_end = m_start.replace(month=m_start.month + 1, day=1)

        month_total = Installment.objects.filter(
            due_date__gte=m_start, due_date__lt=m_end
        ).aggregate(total=Sum('amount'))['total'] or 0

        month_paid = Installment.objects.filter(
            due_date__gte=m_start, due_date__lt=m_end
        ).aggregate(total=Sum('paid_amount'))['total'] or 0

        rate = round((month_paid / month_total) * 100, 1) if month_total > 0 else 0
        if rate > 100:
            rate = 100

        collection_trend.append({
            'label': m_start.strftime('%b %Y'),
            'rate': rate
        })

    # Project-wise collections, from verified payments.
    project_totals = collected_by_project(all_time_start, today)
    project_counts = {
        row['booking__plot__project_id']: row['count']
        for row in verified_payments_qs.values(
            'booking__plot__project_id').annotate(count=Count('id'))
    }
    project_names = {
        project.pk: project.name
        for project in Project.objects.filter(pk__in=project_totals)
    }
    project_revenue_data = [
        {
            'project': project_names.get(project_id, 'Unknown'),
            'revenue': float(total),
            'count': project_counts.get(project_id, 0),
        }
        for project_id, total in project_totals.items()
    ]
    project_revenue_data.sort(key=lambda item: item['revenue'], reverse=True)
    
    # Top defaulters (customers with overdue installments)
    overdue_installments_qs = Installment.objects.overdue().select_related(
        'plan__booking__customer')
    
    defaulter_map = {}
    for inst in overdue_installments_qs:
        customer = inst.plan.booking.customer
        if customer.pk not in defaulter_map:
            defaulter_map[customer.pk] = {
                'name': customer.full_name,
                'customer_id': customer.customer_id,
                'overdue_count': 0,
                'overdue_amount': 0,
            }
        defaulter_map[customer.pk]['overdue_count'] += 1
        defaulter_map[customer.pk]['overdue_amount'] += float(inst.amount + inst.late_fee - inst.paid_amount)
    
    top_defaulters_data = sorted(
        defaulter_map.values(),
        key=lambda x: x['overdue_amount'],
        reverse=True
    )[:10]

    # Booking stats
    pending_bookings = Booking.objects.filter(status='pending').count()
    active_bookings = Booking.objects.filter(status='active').count()
    confirmed_bookings = Booking.objects.filter(status='confirmed').count()
    completed_bookings = Booking.objects.filter(status='completed').count()
    cancelled_bookings = Booking.objects.filter(status='cancelled').count()
    
    # Payment stats
    pending_payments = Payment.objects.filter(status='pending').count()
    verified_payments = verified_payments_qs.count()
    
    # Property stats
    available_plots = Plot.objects.filter(status='available').count()
    booked_plots = Plot.objects.filter(status='booked').count()
    sold_plots = Plot.objects.filter(status='sold').count()
    
    plot_status_data = [
        {'label': 'Available', 'count': available_plots, 'color': '#0ca30c'},
        {'label': 'Booked', 'count': booked_plots, 'color': '#2a78d6'},
        {'label': 'Sold', 'count': sold_plots, 'color': '#fab219'},
    ]
    
    # Installment stats
    overdue_installments = Installment.objects.overdue().count()
    paid_installments = Installment.objects.filter(status='paid').count()
    pending_installments = Installment.objects.filter(status='pending').count()
    partial_installments = Installment.objects.filter(status='partial').count()
    
    installment_status_data = [
        {'label': 'Paid', 'count': paid_installments, 'color': '#0ca30c'},
        {'label': 'Overdue', 'count': overdue_installments, 'color': '#d03b3b'},
        {'label': 'Pending', 'count': pending_installments, 'color': '#fab219'},
        {'label': 'Partial', 'count': partial_installments, 'color': '#2a78d6'},
    ]
    
    # Collection rate
    total_installment_amount = Installment.objects.aggregate(total=Sum('amount'))['total'] or 1
    total_paid_amount = Installment.objects.aggregate(total=Sum('paid_amount'))['total'] or 0
    collection_rate = round((total_paid_amount / total_installment_amount) * 100, 1)
    if collection_rate > 100:
        collection_rate = 100
    
    # Collection method breakdown, from verified payments.
    method_labels = dict(Payment.METHOD_CHOICES)
    payment_method_data = [
        {'method': method_labels.get(key, key), 'total': float(total)}
        for key, total in collected_by_method(all_time_start, today).items()
    ]
    payment_method_data.sort(key=lambda item: item['total'], reverse=True)
    
    # Plots by project
    plots_by_project = (
        Plot.objects.values('project__name')
        .annotate(count=Count('id'))
        .order_by('-count')
    )
    plots_by_project_data = [
        {'project': p['project__name'], 'count': p['count']}
        for p in plots_by_project
    ]
    
    # Booking status for doughnut
    booking_status_data = [
        {'label': 'Completed', 'count': completed_bookings, 'color': '#0ca30c'},
        {'label': 'Active', 'count': active_bookings, 'color': '#2a78d6'},
        {'label': 'Confirmed', 'count': confirmed_bookings, 'color': '#7a5af8'},
        {'label': 'Pending', 'count': pending_bookings, 'color': '#fab219'},
        {'label': 'Cancelled', 'count': cancelled_bookings, 'color': '#d03b3b'},
    ]
    
    # Booking sources
    source_data = (
        Booking.objects.values('source')
        .annotate(count=Count('id'))
        .order_by('-count')
    )
    source_labels = dict(Booking.SOURCE_CHOICES)
    booking_source_data = [
        {'source': source_labels.get(s['source'], s['source']), 'count': s['count']}
        for s in source_data
    ]
    
    # Payment status breakdown (ERP verification workflow)
    payment_status_qs = (
        Payment.objects.values('status')
        .annotate(count=Count('id'))
        .order_by('-count')
    )
    payment_status_labels = dict(Payment.STATUS_CHOICES)
    payment_status_data = [
        {'status': payment_status_labels.get(p['status'], p['status']), 'count': p['count']}
        for p in payment_status_qs
    ]
    
    # Monthly target (20% above average monthly revenue)
    months_with_data = len(monthly_revenue_data) or 1
    monthly_target = round((float(total_revenue) / max(months_with_data, 1)) * 1.2, -4)
    target_remaining = max(monthly_target - float(monthly_revenue), 0)
    
    # Staff vs admin dashboard
    user_role = None
    if hasattr(request.user, 'profile'):
        user_role = request.user.profile.role
    
    context = {
        # Customers
        'total_customers': Customer.objects.count(),
        'active_customers': Customer.objects.filter(is_active=True).count(),
        
        # Projects / Properties
        'total_projects': Project.objects.exclude(status='inactive').count(),
        'total_plots': Plot.objects.count(),
        'available_plots': available_plots,
        'booked_plots': booked_plots,
        'sold_plots': sold_plots,
        'plots_sold': sold_plots,
        
        # Bookings
        'total_bookings': Booking.objects.count(),
        'pending_bookings': pending_bookings,
        'active_bookings': active_bookings,
        'confirmed_bookings': confirmed_bookings,
        'completed_bookings': completed_bookings,
        'cancelled_bookings': cancelled_bookings,
        
        # Payments
        'total_payments': Payment.objects.count(),
        'pending_payments': pending_payments,
        'verified_payments': verified_payments,
        'collected': collected,
        'recognized_revenue': recognized_revenue,
        'monthly_collected': monthly_collected,
        'monthly_recognized_revenue': monthly_recognized_revenue,
        'total_expenses': total_expenses,
        'net_profit': net_profit,
        'total_revenue': total_revenue,
        'monthly_revenue': monthly_revenue,
        'monthly_target': monthly_target,
        'target_remaining': target_remaining,
        
        # Installments
        'overdue_installments': overdue_installments,
        'paid_installments': paid_installments,
        'collection_rate': collection_rate,
        
        # Chart data
        'monthly_revenue_data': monthly_revenue_data,
        'booking_status_data': booking_status_data,
        'payment_method_data': payment_method_data,
        'payment_type_data': payment_type_data,
        'collection_trend': collection_trend,
        'plots_by_project_data': plots_by_project_data,
        'installment_status_data': installment_status_data,
        'plot_status_data': plot_status_data,
        'booking_source_data': booking_source_data,
        'payment_status_data': payment_status_data,
        'project_revenue_data': project_revenue_data,
        'top_defaulters_data': top_defaulters_data,
        
        # Recent records
        'recent_bookings': Booking.objects.select_related('customer', 'plot').order_by('-created_at')[:5],
        'recent_payments': Payment.objects.select_related('booking', 'booking__customer').order_by('-created_at')[:5],
        
        # User role for template
        'user_role': user_role,
    }
    return render(request, 'dashboard.html', context)


@login_required
@finance_or_above
def revenue_trend_view(request):
    """JSON endpoint for the revenue trend chart (week / month / year)."""
    period = request.GET.get('period', 'month')
    today = timezone.localdate()

    if period == 'week':
        start = today - timedelta(days=49)
        label_format = '%d %b'
    elif period == 'year':
        start = date(2000, 1, 1)
        label_format = '%Y'
    else:
        period = 'month'
        start = today - timedelta(days=180)
        label_format = '%b %Y'

    series = recognized_revenue_series(start, today, period)
    return JsonResponse({
        'labels': [bucket.strftime(label_format) for bucket, _ in series],
        'amounts': [float(amount) for _, amount in series],
    })


def _financial_reports_context(request):
    """Build shared context for the financial reports page and PDF."""
    today = timezone.localdate()
    month_start = today.replace(day=1)
    year_start = today.replace(month=1, day=1)
    all_time_start = date(2000, 1, 1)

    metrics_all = get_financial_metrics(all_time_start, today)
    metrics_year = get_financial_metrics(year_start, today)
    metrics_month = get_financial_metrics(month_start, today)

    project_collections = collected_by_project(all_time_start, today)
    project_year_collections = collected_by_project(year_start, today)
    project_month_collections = collected_by_project(month_start, today)

    projects = Project.objects.exclude(status='inactive')
    project_revenue = []
    for project in projects:
        total_bookings = Booking.objects.filter(plot__project=project).count()
        active_bookings = Booking.objects.filter(
            plot__project=project,
            status__in=['active', 'confirmed', 'pending'],
        ).count()
        project_revenue.append({
            'project': project,
            'total_revenue': project_collections.get(project.pk, Decimal('0.00')),
            'year_revenue': project_year_collections.get(project.pk, Decimal('0.00')),
            'month_revenue': project_month_collections.get(project.pk, Decimal('0.00')),
            'total_bookings': total_bookings,
            'active_bookings': active_bookings,
            'total_plots': project.plots.count(),
            'sold_plots': project.plots.filter(status='sold').count(),
        })

    six_months_ago = today - timedelta(days=180)
    monthly_chart_data = [
        {'label': bucket.strftime('%b %Y'), 'amount': float(amount)}
        for bucket, amount in recognized_revenue_series(
            six_months_ago, today, 'month')
    ]

    method_labels = dict(Payment.METHOD_CHOICES)
    payment_method_data = [
        {'method': method_labels.get(key, key), 'total': float(total)}
        for key, total in collected_by_method(all_time_start, today).items()
    ]
    payment_method_data.sort(key=lambda item: item['total'], reverse=True)

    total_installment_amount = Installment.objects.aggregate(total=Sum('amount'))['total'] or 1
    total_paid_amount = Installment.objects.aggregate(total=Sum('paid_amount'))['total'] or 0
    collection_rate = round((float(total_paid_amount) / float(total_installment_amount)) * 100, 1)

    return {
        'project_revenue': project_revenue,
        'collected': metrics_all.collected,
        'recognized_revenue': metrics_all.recognized_revenue,
        'customer_advances_held': metrics_all.customer_advances_held,
        'total_expenses': metrics_all.expenses,
        'expense_groups': metrics_all.expense_groups,
        'net_profit': metrics_all.profit,
        # Consolidated Assets / Projects / Expenses. `assets` is a balance as at
        # the end date, not a movement within the period — see
        # `finance.reporting.assets_as_at`.
        'total_assets': metrics_all.assets,
        'asset_groups': sorted(metrics_all.asset_groups.values(),
                               key=lambda row: row['code']),
        'project_count': len(project_revenue),
        'year_collected': metrics_year.collected,
        'year_recognized_revenue': metrics_year.recognized_revenue,
        'month_collected': metrics_month.collected,
        'month_recognized_revenue': metrics_month.recognized_revenue,
        # Backward-compatible keys used by older tests and templates.
        'total_revenue': metrics_all.collected,
        'year_revenue': metrics_year.collected,
        'month_revenue': metrics_month.collected,
        'monthly_chart_data': monthly_chart_data,
        'payment_method_data': payment_method_data,
        'collection_rate': min(collection_rate, 100),
    }


@login_required
@finance_or_above
def financial_reports_view(request):
    """Project-wise revenue and financial reports."""
    return render(request, 'financial_reports.html', _financial_reports_context(request))


@login_required
@finance_or_above
def financial_reports_pdf_view(request):
    """Download the financial reports as a standalone PDF document."""
    from payments.pdf_utils import render_to_pdf

    pdf = render_to_pdf('financial_reports_pdf.html', _financial_reports_context(request))
    if not pdf:
        messages.error(request, 'Could not generate the financial report PDF.')
        return redirect('financial_reports')

    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="financial-report.pdf"'
    return response


# ─── CUSTOMERS ───────────────────────────────────────────────────────────────────

@login_required
@management_or_above
def customers_view(request):
    search = request.GET.get('search', '')
    do_not_contact = request.GET.get('do_not_contact', '')
    customers = Customer.objects.all()
    if do_not_contact == '1':
        customers = customers.filter(do_not_contact=True)
    elif do_not_contact == '0':
        customers = customers.filter(do_not_contact=False)
    
    if search:
        customers = customers.filter(
            Q(customer_id__icontains=search) |
            Q(first_name__icontains=search) |
            Q(last_name__icontains=search) |
            Q(phone__icontains=search) |
            Q(cnic__icontains=search)
        )
    
    context = {
        'customers': customers,
        'search': search,
        'do_not_contact': do_not_contact,
        'total_count': Customer.objects.count(),
        'active_count': Customer.objects.filter(is_active=True).count(),
        'customers_with_bookings': Customer.objects.filter(bookings__isnull=False).distinct().count(),
    }
    return render(request, 'customers.html', context)


@login_required
@management_or_above
@transaction.atomic
def customer_create_view(request):
    # Was `@login_required` only — the same hole as `booking_create_view`
    # (finding F15): any authenticated user could create a customer record,
    # including a **portal customer**, while being unable to open the customer
    # list two lines above. Gated to match `customers_view`.
    #
    # Sales is not locked out of customer creation: `lead_convert` is the
    # intended funnel for them and remains open to LEAD_VIEW_ROLES.
    from customers.forms import CustomerForm, CustomerNomineeForm
    
    if request.method == 'POST':
        form = CustomerForm(request.POST, request.FILES, user=request.user)
        nominee_form = CustomerNomineeForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                customer = form.save(commit=False)
                customer.created_by = request.user
                if getattr(customer, 'do_not_contact', False):
                    customer.do_not_contact_set_by = request.user
                    customer.do_not_contact_at = timezone.now()
                customer.save()
                if nominee_form.is_valid() and nominee_form.cleaned_data.get('nominee_name'):
                    nominee = nominee_form.save(commit=False)
                    nominee.customer = customer
                    nominee.save()
                _mirror_customer_document(customer, request.user)
            # Send a welcome email on successful creation. Wrapped inside
            # send_customer_welcome so a broken email can never break the
            # customer transaction that just succeeded.
            from notifications.services import NotificationService
            NotificationService.send_customer_welcome(customer, user=request.user)
            AuditLog.objects.create(
                user=request.user, action='create', model_name='Customer',
                object_id=customer.customer_id,
                description=f'Created customer {customer.full_name}'
            )
            messages.success(request, f'Customer {customer.customer_id} created successfully!')
            return redirect('customers')
    else:
        form = CustomerForm(user=request.user)
        nominee_form = CustomerNomineeForm()
    
    return render(request, 'customer_form.html', {
        'form': form,
        'nominee_form': nominee_form,
        'title': 'Add New Customer',
    })


@login_required
@admin_or_above
def customer_profile_create_view(request):
    """Create a customer portal login linked to an existing Customer."""
    from customers.forms import CustomerProfileForm

    if request.method == 'POST':
        form = CustomerProfileForm(request.POST)
        if form.is_valid():
            user = form.save()
            customer = form.cleaned_data['customer']
            AuditLog.objects.create(
                user=request.user, action='create', model_name='CustomerProfile',
                object_id=customer.customer_id,
                description=f'Created customer profile for {customer.customer_id} ({user.username})'
            )
            messages.success(request, f'Portal login created for {customer.full_name} (username: {user.username}).')
            return redirect('customers')
    else:
        form = CustomerProfileForm()

    return render(request, 'customer_profile_form.html', {
        'form': form,
        'title': 'Create Customer Profile',
    })


def _mirror_customer_document(customer, user):
    """Record a file uploaded through `Customer.document` in the child table.

    Two upload paths now exist — the single field on the customer form, and
    the multi-file control on the detail page. Without this, a file uploaded
    through the first would be absent from the list built from the second, and
    the list is meant to be the complete picture.

    The file is not copied: the row points at the name already saved, so there
    is one file on disk with two references to it.
    """
    from customers.models import CustomerDocument
    import os

    name = customer.document.name if customer.document else ''
    if not name:
        return
    if CustomerDocument.objects.filter(customer=customer, file=name).exists():
        return
    CustomerDocument.objects.create(
        customer=customer, title=os.path.basename(name)[:100],
        file=name, uploaded_by=user)


@login_required
@management_or_above
def customer_edit_view(request, pk):
    from customers.forms import CustomerForm, CustomerNomineeForm
    
    customer = get_object_or_404(Customer, pk=pk)
    nominee_instance = getattr(customer, 'nominee', None)
    was_do_not_contact = customer.do_not_contact
    if request.method == 'POST':
        form = CustomerForm(request.POST, request.FILES, instance=customer, user=request.user)
        nominee_form = CustomerNomineeForm(request.POST, instance=nominee_instance)
        if form.is_valid():
            with transaction.atomic():
                updated = form.save()
                if updated.do_not_contact != was_do_not_contact:
                    updated.do_not_contact_set_by = request.user
                    updated.do_not_contact_at = timezone.now()
                    if not updated.do_not_contact:
                        updated.do_not_contact_reason = ''
                    updated.save(update_fields=[
                        'do_not_contact_set_by', 'do_not_contact_at',
                        'do_not_contact_reason',
                    ])
                if nominee_form.is_valid() and nominee_form.cleaned_data.get('nominee_name'):
                    nominee = nominee_form.save(commit=False)
                    nominee.customer = customer
                    nominee.save()
                elif nominee_instance and not nominee_form.cleaned_data.get('nominee_name'):
                    nominee_instance.delete()
                # A replacement uploaded through the single field is recorded
                # here too, so the detail page lists it alongside the rest
                # instead of it quietly superseding what came before.
                _mirror_customer_document(updated, request.user)
            AuditLog.objects.create(
                user=request.user, action='update', model_name='Customer',
                object_id=customer.customer_id,
                description=f'Updated customer {customer.full_name}'
            )
            messages.success(request, f'Customer {customer.customer_id} updated successfully!')
            return redirect('customers')
    else:
        form = CustomerForm(instance=customer, user=request.user)
        # Pre-fill CNIC as plain digits (input field only accepts digits now)
        if form.initial.get('cnic'):
            form.initial['cnic'] = re.sub(r'\D', '', str(form.initial['cnic']))
        nominee_form = CustomerNomineeForm(instance=nominee_instance)
    
    return render(request, 'customer_form.html', {
        'form': form,
        'nominee_form': nominee_form,
        'title': f'Edit Customer {customer.customer_id}',
        'customer': customer,
    })

@login_required
@management_or_above
def customer_nominee_manage_view(request, pk):
    """Add or edit a nominee for a customer from the Customer detail page.

    Lets a customer created through a lead (which has no nominee) add nominee
    information later, without editing the whole customer profile.
    """
    from customers.forms import CustomerNomineeForm
    from customers.models import Customer

    customer = get_object_or_404(Customer, pk=pk)
    nominee = getattr(customer, 'nominee', None)
    is_edit = nominee is not None

    if request.method == 'POST':
        form = CustomerNomineeForm(request.POST, instance=nominee)
        if form.is_valid():
            with transaction.atomic():
                data = form.cleaned_data
                if not data.get('nominee_name'):
                    # Clearing the form removes the nominee.
                    if nominee:
                        nominee.delete()
                else:
                    nominee = form.save(commit=False)
                    nominee.customer = customer
                    nominee.save()
            AuditLog.objects.create(
                user=request.user, action='update', model_name='CustomerNominee',
                object_id=customer.customer_id,
                description=('Removed nominee' if not data.get('nominee_name')
                             else f'{"Updated" if is_edit else "Added"} nominee for {customer.full_name}')
            )
            messages.success(
                request,
                f'Nominee {"updated" if is_edit else "added"} for {customer.full_name} successfully.'
            )
            return redirect('customer_detail', pk=customer.pk)
    else:
        form = CustomerNomineeForm(instance=nominee)

    return render(request, 'customer_nominee_form.html', {
        'form': form,
        'customer': customer,
        'nominee': nominee,
        'is_edit': is_edit,
        'title': f'{"Edit" if is_edit else "Add"} Nominee - {customer.full_name}',
    })



@login_required
@management_or_above
def customer_delete_view(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    # Data protection: a customer with bookings or ledger history cannot be
    # deleted (matches the API guard). Deactivate instead.
    if customer.bookings.exists() or customer.ledger_entries.exists():
        messages.error(
            request,
            'Cannot delete a customer with bookings or ledger history. Deactivate them instead.'
        )
        return redirect('customer_detail', pk=customer.pk)
    if request.method == 'POST':
        customer_id = customer.customer_id
        customer.delete()
        AuditLog.objects.create(
            user=request.user, action='delete', model_name='Customer',
            object_id=customer_id,
            description=f'Deleted customer {customer_id}'
        )
        messages.success(request, f'Customer {customer_id} deleted successfully!')
        return redirect('customers')
    
    return render(request, 'confirm_delete.html', {'object': customer, 'title': 'Delete Customer', 'cancel_url': 'customers'})


@login_required
@management_or_above
def customer_detail_view(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    bookings = customer.bookings.select_related('plot', 'plot__project').all()
    payments = (
        Payment.objects.filter(booking__customer=customer)
        .select_related('booking', 'booking__plot')
        .order_by('-payment_date', '-created_at')
    )
    nominee = getattr(customer, 'nominee', None)
    from customers.forms import CustomerDocumentForm
    context = {
        'customer': customer,
        'bookings': bookings,
        'payments': payments,
        'latest_payment': payments.first(),
        'nominee': nominee,
        # Every document, not just the one `Customer.document` happens to hold.
        'documents': customer.documents.select_related('uploaded_by').all(),
        'document_form': CustomerDocumentForm(),
    }
    return render(request, 'customer_detail.html', context)


@login_required
@management_or_above
@require_POST
def customer_document_upload_view(request, pk):
    """Attach one or more documents to an existing customer."""
    from customers.forms import CustomerDocumentForm
    from customers.models import CustomerDocument

    customer = get_object_or_404(Customer, pk=pk)
    form = CustomerDocumentForm(request.POST, request.FILES)
    if form.is_valid():
        uploads = form.cleaned_data['documents']
        title = (form.cleaned_data.get('title') or '').strip()
        for upload in uploads:
            CustomerDocument.objects.create(
                customer=customer,
                # A supplied title wins for a single upload; for several files
                # the filename is clearer than "CNIC copy (2)".
                title=(title if title and len(uploads) == 1
                       else (getattr(upload, 'name', '') or 'Document'))[:100],
                file=upload,
                uploaded_by=request.user,
            )
        AuditLog.objects.create(
            user=request.user, action='create', model_name='CustomerDocument',
            object_id=customer.customer_id,
            description=f'Uploaded {len(uploads)} document(s) to {customer.full_name}',
            ip_address=request.META.get('REMOTE_ADDR'),
        )
        messages.success(
            request,
            f'{len(uploads)} document(s) uploaded.' if len(uploads) != 1
            else 'Document uploaded.')
    else:
        for error in form.errors.get('documents', []) or form.non_field_errors():
            messages.error(request, error)
    return redirect('customer_detail', pk=customer.pk)


@login_required
@management_or_above
@require_POST
def customer_document_delete_view(request, pk):
    """Remove one document from a customer, file included."""
    from customers.models import CustomerDocument

    document = get_object_or_404(
        CustomerDocument.objects.select_related('customer'), pk=pk)
    customer = document.customer
    title = document.title
    # `Customer.document` may still point at this same file — the backfilled
    # row does. Clear it too, or the header keeps offering a dead link.
    if customer.document and customer.document.name == document.file.name:
        customer.document = None
        customer.save(update_fields=['document'])
    document.file.delete(save=False)
    document.delete()
    AuditLog.objects.create(
        user=request.user, action='delete', model_name='CustomerDocument',
        object_id=customer.customer_id,
        description=f'Deleted document "{title}" from {customer.full_name}',
        ip_address=request.META.get('REMOTE_ADDR'),
    )
    messages.success(request, f'Document "{title}" deleted.')
    return redirect('customer_detail', pk=customer.pk)


@login_required
@management_or_above
@require_POST
def customer_do_not_contact_view(request, pk):
    """Turn all messaging to a customer on or off, recording who and when."""
    customer = get_object_or_404(Customer, pk=pk)
    enabled = request.POST.get('do_not_contact') == 'on'
    reason = (request.POST.get('do_not_contact_reason') or '').strip()[:200]
    customer.do_not_contact = enabled
    customer.do_not_contact_reason = reason if enabled else ''
    customer.do_not_contact_set_by = request.user
    customer.do_not_contact_at = timezone.now()
    customer.save(update_fields=[
        'do_not_contact', 'do_not_contact_reason',
        'do_not_contact_set_by', 'do_not_contact_at', 'updated_at',
    ])
    AuditLog.objects.create(
        user=request.user, action='update', model_name='Customer',
        object_id=customer.customer_id,
        description=(
            'Enabled do not message' if enabled else 'Disabled do not message'
        ) + f' for {customer.customer_id}',
    )
    messages.success(
        request,
        'Customer messaging stopped.' if enabled else 'Customer messaging allowed again.',
    )
    return redirect('customer_detail', pk=pk)


# ─── PROPERTIES / PROJECTS / PLOTS ───────────────────────────────────────────────

@login_required
@role_required(*PROPERTY_VIEW_ROLES)
def properties_view(request):
    projects = Project.objects.prefetch_related('phases').all()
    plots = Plot.objects.select_related('project', 'phase').all()
    
    project_filter = request.GET.get('project', '')
    status_filter = request.GET.get('status', '')
    search = request.GET.get('search', '').strip()
    
    if project_filter:
        plots = plots.filter(project_id=project_filter)
        projects = projects.filter(pk=project_filter)
    if status_filter:
        plots = plots.filter(status=status_filter)
    if search:
        plots = plots.filter(
            Q(plot_number__icontains=search) |
            Q(project__name__icontains=search)
        )
        projects = projects.filter(
            Q(name__icontains=search) |
            Q(location__icontains=search)
        )
    
    context = {
        'projects': projects,
        'plots': plots,
        'project_filter': project_filter,
        'status_filter': status_filter,
        'search': search,
        'available_plots_count': plots.filter(status='available').count(),
    }
    return render(request, 'properties.html', context)


@login_required
@management_or_above
def plot_price_json_view(request, pk):
    """JSON price for a plot, used by the booking/create forms to auto-fill the
    Total amount from the DB (so sellers never under-sell the defined price)."""
    from properties.models import Plot
    plot = get_object_or_404(Plot, pk=pk)
    from django.http import JsonResponse
    return JsonResponse({
        'id': plot.pk,
        'price': str(plot.price or 0),
        'total_cost': str(plot.total_cost if hasattr(plot, 'total_cost') else (plot.price or 0)),
        'holding_deposit': str(plot.holding_deposit if plot.holding_deposit is not None else 0),
    })


@login_required
@management_or_above
def project_create_view(request):
    from properties.forms import (
        ProjectForm, ProjectPhaseFormSet, get_project_phase_errors,
        active_phase_forms, phase_total_plots,
    )

    if request.method == 'POST':
        form = ProjectForm(request.POST)
        has_phase = any(k.startswith('phases-') for k in request.POST)
        formset = ProjectPhaseFormSet(request.POST) if has_phase else ProjectPhaseFormSet()
        if form.is_valid() and (not formset.is_bound or formset.is_valid()):
            phase_errors = get_project_phase_errors(
                form.cleaned_data.get('status'),
                form.cleaned_data.get('total_plots'),
                formset.forms,
            )
            if phase_errors:
                for error in phase_errors:
                    form.add_error(None, error)
            else:
                if formset.is_bound and active_phase_forms(formset.forms):
                    form.instance.total_plots = phase_total_plots(formset.forms)
                project = form.save()
                if formset.is_bound:
                    formset.instance = project
                    formset.save()
                AuditLog.objects.create(
                    user=request.user, action='create', model_name='Project',
                    object_id=str(project.id),
                    description=f'Created project {project.name}'
                )
                messages.success(request, f'Project "{project.name}" created successfully!')
                return redirect('properties')
    else:
        form = ProjectForm()
        formset = ProjectPhaseFormSet()

    return render(request, 'project_form.html', {
        'form': form, 'formset': formset, 'title': 'Add New Project',
        'plots_created': 0,
    })


@login_required
@management_or_above
def project_edit_view(request, pk):
    from properties.forms import (
        ProjectForm, ProjectPhaseFormSet, get_project_phase_errors,
        active_phase_forms, phase_total_plots,
    )

    project = get_object_or_404(Project, pk=pk)
    if request.method == 'POST':
        form = ProjectForm(request.POST, instance=project)
        has_phase = any(k.startswith('phases-') for k in request.POST)
        formset = (
            ProjectPhaseFormSet(request.POST, instance=project)
            if has_phase else ProjectPhaseFormSet(instance=project)
        )
        if form.is_valid() and (not formset.is_bound or formset.is_valid()):
            phase_errors = get_project_phase_errors(
                form.cleaned_data.get('status'),
                form.cleaned_data.get('total_plots'),
                formset.forms,
            )
            if phase_errors:
                for error in phase_errors:
                    form.add_error(None, error)
            else:
                if formset.is_bound and active_phase_forms(formset.forms):
                    form.instance.total_plots = phase_total_plots(formset.forms)
                elif formset.is_bound and project.phases.exists():
                    form.instance.total_plots = 0
                form.save()
                if formset.is_bound:
                    formset.save()
                AuditLog.objects.create(
                    user=request.user, action='update', model_name='Project',
                    object_id=str(project.id),
                    description=f'Updated project {project.name}'
                )
                messages.success(request, f'Project "{project.name}" updated successfully!')
                return redirect('properties')
    else:
        form = ProjectForm(instance=project)
        formset = ProjectPhaseFormSet(instance=project)

    return render(request, 'project_form.html', {
        'form': form, 'formset': formset, 'title': 'Edit Project', 'project': project,
        'plots_created': project.plots.count(),
    })


@login_required
@management_or_above
def project_delete_view(request, pk):
    project = get_object_or_404(Project, pk=pk)
    # Dependency guard: a project with plots (and therefore bookings, payments,
    # expenses linked through those plots) must NOT be deleted — doing so would
    # cascade away financial history. Refuse and suggest marking it inactive.
    if project.plots.exists():
        messages.error(
            request,
            f'Cannot delete project "{project.name}" — it has {project.plots.count()} plot(s). '
            'Delete or move those plots first, or mark the project inactive instead.'
        )
        return redirect('properties')
    if request.method == 'POST':
        project_name = project.name
        project.delete()
        AuditLog.objects.create(
            user=request.user, action='delete', model_name='Project',
            object_id=str(pk),
            description=f'Deleted project {project_name}'
        )
        messages.success(request, f'Project "{project_name}" deleted successfully!')
        return redirect('properties')
    
    return render(request, 'confirm_delete.html', {'object': project, 'title': 'Delete Project', 'cancel_url': 'properties'})


@login_required
@management_or_above
def plot_create_view(request):
    from properties.forms import PlotForm
    
    if request.method == 'POST':
        form = PlotForm(request.POST)
        if form.is_valid():
            from django.db import IntegrityError
            try:
                plot = form.save()
            except IntegrityError:
                form.add_error(
                    'plot_number',
                    'A plot with this number already exists in this project and block. '
                    'Plot numbers must be unique per project and block.'
                )
                return render(request, 'plot_form.html', {'form': form, 'title': 'Add New Plot'})
            AuditLog.objects.create(
                user=request.user, action='create', model_name='Plot',
                object_id=str(plot.id),
                description=f'Created plot {plot.plot_number} in {plot.project.name}'
            )
            messages.success(request, f'Plot {plot.plot_number} created successfully!')
            return redirect('properties')
    else:
        form = PlotForm()
    
    return render(request, 'plot_form.html', {'form': form, 'title': 'Add New Plot'})


@login_required
@management_or_above
def plot_edit_view(request, pk):
    from properties.forms import PlotForm
    
    plot = get_object_or_404(Plot, pk=pk)
    if plot.status in ('booked', 'sold'):
        messages.error(request, f'Plot {plot.plot_number} is {plot.get_status_display()} and cannot be edited.')
        return redirect('properties')
    if request.method == 'POST':
        form = PlotForm(request.POST, instance=plot)
        if form.is_valid():
            from django.db import IntegrityError
            try:
                form.save()
            except IntegrityError:
                form.add_error(
                    'plot_number',
                    'A plot with this number already exists in this project and block. '
                    'Plot numbers must be unique per project and block.'
                )
                return render(request, 'plot_form.html', {'form': form, 'title': f'Edit Plot', 'plot': plot})
            AuditLog.objects.create(
                user=request.user, action='update', model_name='Plot',
                object_id=str(plot.id),
                description=f'Updated plot {plot.plot_number}'
            )
            messages.success(request, f'Plot {plot.plot_number} updated successfully!')
            return redirect('properties')
    else:
        form = PlotForm(instance=plot)
    
    return render(request, 'plot_form.html', {'form': form, 'title': f'Edit Plot', 'plot': plot})


@login_required
@management_or_above
def plot_delete_view(request, pk):
    plot = get_object_or_404(Plot, pk=pk)
    # Data protection: a plot with bookings or reservations cannot be deleted
    # (deleting it would cascade away payment history).
    if plot.bookings.exists() or plot.reservations.exists():
        messages.error(
            request,
            'Cannot delete a plot that has bookings or reservations. Mark it inactive instead.'
        )
        return redirect('properties')
    if request.method == 'POST':
        plot_info = f'{plot.plot_number} ({plot.project.name})'
        plot.delete()
        AuditLog.objects.create(
            user=request.user, action='delete', model_name='Plot',
            object_id=str(pk),
            description=f'Deleted plot {plot_info}'
        )
        messages.success(request, f'Plot deleted successfully!')
        return redirect('properties')
    
    return render(request, 'confirm_delete.html', {'object': plot, 'title': 'Delete Plot', 'cancel_url': 'properties'})

@login_required
@role_required(*PROPERTY_VIEW_ROLES)
def plot_detail_view(request, pk):
    plot = get_object_or_404(
        Plot.objects.select_related('project', 'phase'),
        pk=pk,
    )
    price_history = plot.price_history.select_related('changed_by').all()
    booking = plot.bookings.select_related('customer').order_by('-id').first()
    return render(request, 'plot_detail.html', {
        'plot': plot,
        'bookings': plot.bookings.select_related('customer').all(),
        'reservations': plot.reservations.select_related('customer').all(),
        'documents': plot.documents.all(),
        'price_history': price_history,
        'current_booking': booking,
    })

# ─── BOOKINGS ────────────────────────────────────────────────────────────────────

@login_required
@management_or_above
def bookings_view(request):
    bookings = Booking.objects.select_related('customer', 'plot', 'plot__project').all()
    status_filter = request.GET.get('status', '')
    search = request.GET.get('search', '').strip()
    
    if status_filter:
        bookings = bookings.filter(status=status_filter)
    if search:
        bookings = bookings.filter(
            Q(booking_id__icontains=search) |
            Q(customer__first_name__icontains=search) |
            Q(customer__last_name__icontains=search) |
            Q(plot__plot_number__icontains=search)
        )
    
    context = {
        'bookings': bookings,
        'status_filter': status_filter,
        'search': search,
        'confirmed_count': bookings.filter(status='confirmed').count(),
        'pending_count': bookings.filter(status='pending').count(),
        'total_amount': bookings.aggregate(total=Sum('total_amount'))['total'] or 0,
    }
    return render(request, 'bookings.html', context)


def _find_existing_booking(idempotency_key):
    if not idempotency_key:
        return None
    return Booking.objects.filter(idempotency_key=idempotency_key).first()


@login_required
@booking_create_access
@transaction.atomic
@never_cache
def booking_create_view(request):
    """Create a booking.

    ``booking_create_access`` is super_admin / admin / management / **sales** —
    the same set the DRF ``BookingViewSet`` allows to write, and the set
    ``bookings/tests_maker_checker.py`` exercises explicitly. Sales are
    included deliberately: opening a booking is their job, and the advance
    still lands as a *pending* payment for someone else to verify.

    Until F15 this view carried only ``@login_required``, so **any**
    authenticated account — including a portal customer, a project_manager or a
    contractor — could POST a booking for an arbitrary customer, flip a plot to
    ``booked`` and create a pending payment. Note it is deliberately *not*
    ``management_or_above`` like ``bookings_view``: the list and detail pages
    are management-tier, but creation is not.
    """
    from uuid import uuid4
    from bookings.forms import BookingForm
    from bookings.models import InstallmentPlanTemplate
    
    customer_id = request.GET.get('customer_id')
    plot_id = request.GET.get('plot_id')
    initial = {}
    if customer_id:
        initial['customer'] = customer_id
    if plot_id:
        initial['plot'] = plot_id
    
    if request.method == 'POST':
        form = BookingForm(request.POST)
        if form.is_valid():
            booking = form.save(commit=False)
            idem_key = form.cleaned_data.get('idempotency_key')
            existing = _find_existing_booking(idem_key)
            if existing:
                messages.info(request, f'This booking was already saved as {existing.booking_id}.')
                return redirect('booking_detail', pk=existing.pk)
            booking.idempotency_key = idem_key or None
            booking.created_by = request.user
            requested_advance = booking.advance_paid or Decimal('0')
            booking.advance_paid = Decimal('0')
            try:
                with transaction.atomic():
                    booking.save()
            except IntegrityError:
                existing = _find_existing_booking(idem_key)
                if existing:
                    messages.info(request, f'This booking was already saved as {existing.booking_id}.')
                    return redirect('booking_detail', pk=existing.pk)
                raise
            
            # Update plot status
            plot = booking.plot
            plot.status = 'booked'
            plot.save()
            
            # Auto-generate installment plan from template if selected.
            #
            # Every failure here is reported. This used to `pass` silently, so a
            # template belonging to another project produced a confirmed booking
            # with no schedule and a success message — the picker was unfiltered,
            # so that was a reachable mis-click, not a rare edge case.
            template_id = request.POST.get('installment_template')
            if template_id:
                from bookings.models import InstallmentPlanTemplate, InstallmentPlan
                template = InstallmentPlanTemplate.objects.filter(
                    pk=template_id,
                    project=booking.plot.project,
                    # Matches the picker's filter; without it an inactive
                    # template still applied when its id was posted.
                    is_active=True,
                ).first()
                if template is None:
                    messages.error(
                        request,
                        f'No installment plan was created: the selected plan template is '
                        f'not an active template of {booking.plot.project.name}. '
                        f'The booking was saved — add a plan from the booking page.')
                else:
                    # Down payment = what the customer actually paid at booking
                    # time (falling back to the template's expected percentage).
                    down_payment = requested_advance if requested_advance > 0 else (
                        booking.total_amount * template.down_payment_percentage / 100
                    )
                    installment_amount = (
                        (booking.total_amount - down_payment) / template.total_installments
                    ).quantize(Decimal('0.01'))
                    if installment_amount <= 0:
                        # Installment.amount has a strict > 0 check constraint, so
                        # auto_generate() would raise IntegrityError. Reachable with
                        # a 100%-down-payment template (the seed data ships one).
                        messages.error(
                            request,
                            f'No installment plan was created: "{template.name}" leaves '
                            f'nothing to schedule after a down payment of '
                            f'Rs. {down_payment:,.2f}. Record the balance as a single '
                            f'payment instead.')
                    else:
                        plan = InstallmentPlan.objects.create(
                            booking=booking,
                            template=template,
                            total_installments=template.total_installments,
                            installment_amount=installment_amount,
                            down_payment_amount=down_payment,
                            start_date=booking.booking_date,
                            frequency=template.frequency,
                            late_fee_per_day=template.late_fee_per_day,
                            grace_period_days=template.grace_period_days,
                        )
                        plan.auto_generate()
                        messages.success(request, f'Installment plan generated: {template.total_installments} {template.frequency} installments.')
            
            # Record the upfront advance as a pending Payment. The booking
            # balance and receipt are only applied when it is verified.
            if requested_advance > 0:
                from finance.accounting import cash_bank_head
                from payments.models import Payment
                Payment.objects.create(
                    booking=booking,
                    received_into=cash_bank_head('cash'),
                    amount=requested_advance,
                    payment_date=booking.booking_date,
                    payment_method='cash',
                    payment_type='down_payment',
                    status='pending',
                    created_by=request.user,
                    notes='Upfront advance recorded at booking, pending verification',
                )
            
            AuditLog.objects.create(
                user=request.user, action='create', model_name='Booking',
                object_id=booking.booking_id,
                description=f'Created booking {booking.booking_id} for {booking.customer.full_name}'
            )

            # AUTO-SEND BOOKING NOTIFICATION
            try:
                from notifications.services import NotificationService
                NotificationService.send_booking_notification(booking)
            except Exception as e:
                import logging
                logging.getLogger(__name__).warning(f'Booking notification failed: {e}')

            messages.success(request, f'Booking {booking.booking_id} created successfully!')
            return redirect('bookings')
    else:
        form = BookingForm(initial={**initial, 'idempotency_key': uuid4().hex})
    
    # Only projects still open for sales — matches the plot picker's filter in
    # BookingForm, so the offered installment templates agree with it.
    projects = Project.objects.filter(status__in=Project.BOOKABLE_STATUSES)
    templates = InstallmentPlanTemplate.objects.filter(project__in=projects, is_active=True).select_related('project')
    
    return render(request, 'booking_form.html', {
        'form': form,
        'title': 'Create New Booking',
        'plan_templates': templates,
        # `projects` is deliberately NOT passed. The template never read it —
        # there has never been a separate project dropdown here — and now that
        # the plot picker groups its options under each project (see
        # `bookings.forms.GroupedPlotChoiceField`) there is nothing for a second
        # control to do. The local `projects` above is still needed to scope the
        # installment-template list.
    })


@login_required
def plan_templates_api_view(request):
    """Active installment plan templates for one project, as JSON.

    Drives the booking form's template picker, which repopulates whenever the
    plot changes — templates are project-scoped, so offering every project's at
    once lets a user pick one that cannot apply.

    ``plot_id`` and ``project_id`` are now resolved separately. They used to
    share one variable, so the value was tried as a Plot pk first and a Project
    pk second whichever name was used — meaning a project id that happened to
    match a plot id resolved to the wrong project.
    """
    from bookings.models import InstallmentPlanTemplate
    from core.permissions import is_portal_customer
    from properties.models import Plot

    # Staff-only. A deliberate in-body check rather than a role decorator: this
    # feeds the booking form's picker, so any role tuple narrow enough to be
    # worth adding would break the picker for someone who can create a booking.
    # The real exposure was portal customers, who `@login_required` alone admits.
    if is_portal_customer(request.user):
        return JsonResponse({'templates': [], 'project': None}, status=403)

    templates = InstallmentPlanTemplate.objects.select_related('project').filter(
        is_active=True)

    plot_id = (request.GET.get('plot_id') or '').strip()
    project_id = (request.GET.get('project_id') or '').strip()
    resolved_project = None

    if plot_id:
        plot = Plot.objects.filter(pk=plot_id).select_related('project').first() \
            if plot_id.isdigit() else None
        if plot is None:
            # An unknown plot must yield nothing, not everything.
            return JsonResponse({'templates': [], 'project': None})
        resolved_project = plot.project
    elif project_id:
        if not project_id.isdigit():
            return JsonResponse({'templates': [], 'project': None})
        resolved_project = Project.objects.filter(pk=project_id).first()
        if resolved_project is None:
            return JsonResponse({'templates': [], 'project': None})

    if resolved_project is not None:
        templates = templates.filter(project=resolved_project)

    data = [{
        'id': t.id,
        'name': t.name,
        'project_id': t.project_id,
        'project_name': t.project.name,
        'total_installments': t.total_installments,
        'frequency': t.frequency,
        'frequency_display': t.get_frequency_display(),
        'down_payment_percentage': float(t.down_payment_percentage),
        'late_fee_per_day': float(t.late_fee_per_day),
        'grace_period_days': t.grace_period_days,
        'has_balloon_payment': t.has_balloon_payment,
    } for t in templates]
    return JsonResponse({
        'templates': data,
        'project': ({'id': resolved_project.pk, 'name': resolved_project.name}
                    if resolved_project else None),
    })


@login_required
@management_or_above
def booking_detail_view(request, pk):
    booking = get_object_or_404(
        Booking.objects.select_related('customer', 'plot', 'plot__project'),
        pk=pk
    )
    installments = booking.installment_plan.installments.all() if hasattr(booking, 'installment_plan') else []
    payments = booking.payments.select_related('verified_by').prefetch_related('receipts').all()
    
    context = {
        'booking': booking,
        'installments': installments,
        'payments': payments,
        'customer_advances_held': booking.customer_advances_held,
    }
    return render(request, 'booking_detail.html', context)


@login_required
@management_or_above
def booking_deliver_view(request, pk):
    """Mark a booking delivered and release its customer advances to revenue."""
    from datetime import date
    from django.core.exceptions import ValidationError
    from django.utils import timezone
    booking = get_object_or_404(
        Booking.objects.select_related('customer', 'plot', 'plot__project'), pk=pk)
    if booking.delivery_date:
        messages.info(request, f'Booking {booking.booking_id} is already delivered.')
        return redirect('booking_detail', pk=pk)
    if booking.status not in ('confirmed', 'active', 'completed'):
        messages.error(
            request,
            'Only a confirmed, active or completed booking can be marked as delivered.',
        )
        return redirect('booking_detail', pk=pk)

    paid = booking.amount_paid
    unpaid = max(booking.total_amount - paid, 0)
    if request.method == 'POST':
        raw_date = request.POST.get('delivery_date') or timezone.localdate().isoformat()
        try:
            delivery_date = date.fromisoformat(raw_date)
        except ValueError:
            messages.error(request, 'Enter a valid delivery date.')
            return render(request, 'booking_deliver.html', {
                'booking': booking, 'paid': paid, 'unpaid': unpaid,
                'today': timezone.localdate().isoformat(),
            })
        if unpaid > 0 and request.POST.get('confirm_unpaid') != 'on':
            messages.error(
                request,
                f'Confirm the unpaid balance of Rs. {unpaid:,.2f} before delivering.',
            )
            return render(request, 'booking_deliver.html', {
                'booking': booking, 'paid': paid, 'unpaid': unpaid,
                'today': timezone.localdate().isoformat(),
            })
        try:
            booking.mark_delivered(request.user, delivery_date)
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
            return render(request, 'booking_deliver.html', {
                'booking': booking, 'paid': paid, 'unpaid': unpaid,
                'today': timezone.localdate().isoformat(),
            })
        AuditLog.objects.create(
            user=request.user, action='update', model_name='Booking',
            object_id=booking.booking_id,
            description=f'Marked booking {booking.booking_id} delivered on {delivery_date}',
        )
        messages.success(
            request,
            f'Booking {booking.booking_id} marked delivered. Customer advances '
            'were released to revenue.',
        )
        return redirect('booking_detail', pk=pk)

    return render(request, 'booking_deliver.html', {
        'booking': booking, 'paid': paid, 'unpaid': unpaid,
        'today': timezone.localdate().isoformat(),
    })


@login_required
@management_or_above
def booking_edit_view(request, pk):
    from bookings.forms import BookingForm
    
    booking = get_object_or_404(Booking, pk=pk)
    if request.method == 'POST':
        form = BookingForm(request.POST, instance=booking)
        if form.is_valid():
            form.save()
            AuditLog.objects.create(
                user=request.user, action='update', model_name='Booking',
                object_id=booking.booking_id,
                description=f'Updated booking {booking.booking_id}'
            )
            messages.success(request, f'Booking {booking.booking_id} updated successfully!')
            return redirect('bookings')
    else:
        form = BookingForm(instance=booking)
    
    return render(request, 'booking_form.html', {'form': form, 'title': f'Edit Booking', 'booking': booking})


@login_required
@management_or_above
def booking_delete_view(request, pk):
    booking = get_object_or_404(Booking, pk=pk)
    # Data protection: a booking with payments cannot be hard-deleted
    # (payments and receipts would vanish from the ledger).
    if booking.payments.exists():
        messages.error(
            request,
            'Cannot delete a booking that has payments. Cancel it and process a refund instead.'
        )
        return redirect('booking_detail', pk=booking.pk)
    if request.method == 'POST':
        booking_id = booking.booking_id
        # Reset plot status
        plot = booking.plot
        plot.status = 'available'
        plot.save()
        booking.delete()
        AuditLog.objects.create(
            user=request.user, action='delete', model_name='Booking',
            object_id=booking_id,
            description=f'Deleted booking {booking_id}'
        )
        messages.success(request, f'Booking {booking_id} deleted successfully!')
        return redirect('bookings')
    
    return render(request, 'confirm_delete.html', {'object': booking, 'title': 'Delete Booking', 'cancel_url': 'bookings'})


@login_required
@management_or_above
def booking_cancel_view(request, pk):
    """Cancel a booking and consistently release the plot.

    Cancellation requires no verified payments (a booking with money must go
    through the refund workflow instead — matching the existing delete guard),
    sets the status/cancelled timestamps, and returns the plot to available.
    """
    booking = get_object_or_404(Booking, pk=pk)
    if booking.status == 'cancelled':
        messages.info(request, f'Booking {booking.booking_id} is already cancelled.')
        return redirect('booking_detail', pk=pk)

    from django.db.models import Sum
    verified_amount = booking.payments.filter(status='verified').aggregate(
        total=Sum('amount'))['total'] or 0
    refunded_amount = booking.refunds.exclude(status='rejected').aggregate(
        total=Sum('amount'))['total'] or 0
    if verified_amount > refunded_amount:
        messages.error(
            request,
            'This booking has unrefunded verified payments. Process a refund before cancelling it.'
        )
        return redirect('booking_detail', pk=pk)

    if request.method == 'POST':
        reason = request.POST.get('reason', 'customer_request')
        notes = request.POST.get('notes', '')

        plot = booking.plot
        plot.status = 'available'
        plot.save(update_fields=['status', 'updated_at'])

        booking.status = 'cancelled'
        booking.cancelled_at = timezone.now()
        booking.cancelled_by = request.user
        booking.cancelled_reason = reason
        if notes:
            booking.notes = (booking.notes + '\n---\nCancelled: ' + notes) if booking.notes else notes
        booking.save()

        AuditLog.objects.create(
            user=request.user, action='cancel', model_name='Booking',
            object_id=booking.booking_id,
            description=f'Cancelled booking {booking.booking_id} - Reason: {reason}'
        )
        messages.success(request, f'Booking {booking.booking_id} cancelled successfully.')
        return redirect('booking_detail', pk=pk)

    return render(request, 'booking_cancel.html', {'booking': booking})


@login_required
@management_or_above
def booking_reopen_view(request, pk):
    """Reopen a cancelled booking back to pending and reserve its plot."""
    booking = get_object_or_404(Booking, pk=pk)
    if booking.status != 'cancelled':
        messages.info(request, f'Booking {booking.booking_id} is not cancelled.')
        return redirect('booking_detail', pk=pk)

    if request.method == 'POST':
        plot = booking.plot
        # Guard: do not re-reserve a plot that now has another active booking.
        from bookings.models import Booking as BookingModel
        conflict = BookingModel.objects.filter(
            plot=plot, status__in=['pending', 'confirmed', 'active']
        ).exclude(pk=booking.pk).exists()
        if conflict:
            messages.error(request, f'Plot {plot.plot_number} has been re-booked; cannot reopen.')
            return redirect('booking_detail', pk=pk)
        plot.status = 'reserved'
        plot.save(update_fields=['status', 'updated_at'])

        booking.status = 'pending'
        booking.reopened_at = timezone.now()
        booking.cancelled_reason = ''
        booking.save()

        AuditLog.objects.create(
            user=request.user, action='update', model_name='Booking',
            object_id=booking.booking_id,
            description=f'Reopened booking {booking.booking_id} (was cancelled)'
        )
        messages.success(request, f'Booking {booking.booking_id} reopened to pending.')
        return redirect('booking_detail', pk=pk)

    return render(request, 'booking_reopen.html', {'booking': booking})



@login_required
@management_or_above
@transaction.atomic
def booking_confirm_view(request, pk):
    """Confirm a pending booking status"""
    booking = get_object_or_404(Booking, pk=pk)
    # ─── Task 2: a booking with 0 advance payment cannot be confirmed ─────
    # A booking must have some advance/holding payment before it can reach
    # Confirmed status. This is enforced here (and in the API) so callers
    # cannot bypass it. The plot's required holding deposit is the floor.
    if booking.advance_paid <= 0:
        messages.error(
            request,
            'Cannot confirm booking: no advance payment has been recorded. '
            'Record the deposit/advance before confirming.'
        )
        return redirect('booking_detail', pk=pk)

    
    # Only allow confirming pending bookings
    if booking.status != 'pending':
        messages.error(request, f'Only pending bookings can be confirmed. Current status: {booking.get_status_display()}')
        return redirect('booking_detail', pk=pk)
    
    if request.method == 'POST':
        booking.status = 'confirmed'
        booking.save()
        AuditLog.objects.create(
            user=request.user, action='update', model_name='Booking',
            object_id=booking.booking_id,
            description=f'Confirmed booking {booking.booking_id}'
        )

        # AUTO-SEND BOOKING APPROVAL NOTIFICATION
        try:
            from notifications.services import NotificationService
            customer = booking.customer
            msg = (
                f"Dear {customer.full_name},\n\n"
                f"Your booking {booking.booking_id} has been CONFIRMED.\n\n"
                f"Plot: {booking.plot.plot_number}\n"
                f"Project: {booking.plot.project.name}\n"
                f"Total Amount: Rs. {booking.total_amount:,.0f}\n\n"
                f"Please proceed with the down payment as per your payment plan.\n\n"
                f"Samana Builders & Developers"
            )
            wa_params = {
                'customer_name': customer.full_name,
                'booking_id': booking.booking_id,
                'plot_number': booking.plot.plot_number,
                'project_name': booking.plot.project.name,
                'total_amount': f'{booking.total_amount:,.0f}',
            }
            channels = ['email']
            if customer.phone:
                channels.append('whatsapp')
            for ch in channels:
                contact = customer.email if ch == 'email' else customer.phone
                if contact:
                    NotificationService.queue_notification(
                        recipient_name=customer.full_name,
                        recipient_contact=contact,
                        channel=ch,
                        notification_type='booking_approval',
                        subject=f'Booking Approved - {booking.booking_id}',
                        message=msg,
                        template_params=wa_params,
                        customer_id=customer.customer_id,
                        booking_id=booking.booking_id,
                    )
        except Exception as e:
            import logging
            logging.getLogger(__name__).warning(f'Booking approval notification failed: {e}')

        messages.success(request, f'Booking {booking.booking_id} confirmed successfully!')
        return redirect('booking_detail', pk=pk)
    
    return render(request, 'booking_confirm.html', {'booking': booking})


# ─── BOOKING TRANSFER ──────────────────────────────────────────────────────────

@login_required
@management_or_above
def booking_transfer_view(request, pk):
    from bookings.forms import BookingTransferForm

    booking = get_object_or_404(Booking, pk=pk)

    if request.method == 'POST':
        form = BookingTransferForm(request.POST, booking=booking)
        if form.is_valid():
            old_customer = booking.customer
            transfer = form.save(commit=False)
            transfer.booking = booking
            transfer.from_customer = old_customer
            transfer.approved_by = request.user
            transfer.save()

            booking.customer = transfer.to_customer
            booking.save()

            AuditLog.objects.create(
                user=request.user, action='transfer', model_name='Booking',
                object_id=booking.booking_id,
                description=f'Transferred booking {booking.booking_id} from {old_customer.full_name} to {transfer.to_customer.full_name}'
            )
            messages.success(request, 'Booking transferred successfully!')
            return redirect('booking_detail', pk=booking.pk)
        messages.error(request, 'Please correct the errors below.')
    else:
        form = BookingTransferForm(booking=booking)

    return render(request, 'booking_transfer.html', {
        'booking': booking,
        'form': form,
    })


# ─── RESERVATION ──────────────────────────────────────────────────────────────

@login_required
@management_or_above
def reservation_create_view(request):
    from bookings.models import Reservation
    from bookings.forms import ReservationForm
    
    if request.method == 'POST':
        form = ReservationForm(request.POST)
        if form.is_valid():
            reservation = form.save(commit=False)
            reservation.created_by = request.user
            reservation.save()
            
            # Reserve the plot
            plot = reservation.plot
            plot.status = 'reserved'
            plot.save()
            
            AuditLog.objects.create(
                user=request.user, action='create', model_name='Reservation',
                object_id=str(reservation.id),
                description=f'Created reservation for {reservation.customer.full_name} on plot {plot.plot_number}'
            )
            messages.success(request, 'Plot reserved successfully!')
            return redirect('properties')
    else:
        form = ReservationForm()
    
    return render(request, 'reservation_form.html', {'form': form, 'title': 'Create Reservation'})


# ─── PAYMENTS ────────────────────────────────────────────────────────────────────

@login_required
@payments_access  # sales has no access to payment details; staff keeps legacy view access
def payments_view(request):
    payments = Payment.objects.select_related('booking', 'booking__customer').all()
    status_filter = request.GET.get('status', '')
    method_filter = request.GET.get('method', '')
    search = request.GET.get('search', '')
    customer_id = request.GET.get('customer', '')
    
    if status_filter:
        payments = payments.filter(status=status_filter)
    if method_filter:
        payments = payments.filter(payment_method=method_filter)
    type_filter = request.GET.get('type', '')
    if type_filter:
        if type_filter == 'other':
            payments = payments.exclude(payment_type__in=['down_payment', 'installment', 'full_payment', 'late_fee'])
        else:
            payments = payments.filter(payment_type=type_filter)
    if customer_id:
        payments = payments.filter(booking__customer_id=customer_id)
    if search:
        payments = payments.filter(
            Q(payment_id__icontains=search) |
            Q(booking__booking_id__icontains=search) |
            Q(booking__customer__first_name__icontains=search) |
            Q(booking__customer__last_name__icontains=search)
        )
    
    payments = payments.select_related('booking', 'booking__customer', 'booking__plot', 'verified_by').prefetch_related('receipts')

    today = timezone.localdate()
    month_start = today.replace(day=1)

    # A payment that was refused, bounced or reversed is money that did not
    # arrive, and the card is labelled "Total Amount (Rs.)". Summing every
    # status counted all three as though they had — the same fault found on
    # the expenses page, where rejecting a 5,000 expense left the headline
    # 5,000 too high.
    #
    # Statuses still in flight (draft, pending, under_clearing, partially
    # applied) keep counting: they are recorded payments that have not failed.
    # What "collected" means is a narrower question, and the dashboard and
    # Financial Reports already answer it from verified payments only.
    #
    # Filtering to one of the excluded statuses keeps its own total, because
    # then it is exactly what was asked for and the filter is on screen.
    failed_statuses = ('rejected', 'bounced', 'reversed')
    counted = (payments if status_filter in failed_statuses
               else payments.exclude(status__in=failed_statuses))
    total_amount = counted.aggregate(total=Sum('amount'))['total'] or 0
    month_amount = counted.filter(payment_date__gte=month_start).aggregate(total=Sum('amount'))['total'] or 0

    all_payments = Payment.objects.all()
    type_counts = {
        'all': all_payments.count(),
        'down_payment': all_payments.filter(payment_type='down_payment').count(),
        'installment': all_payments.filter(payment_type='installment').count(),
        'full_payment': all_payments.filter(payment_type='full_payment').count(),
        'late_fee': all_payments.filter(payment_type='late_fee').count(),
        'other': all_payments.exclude(payment_type__in=['down_payment', 'installment', 'full_payment', 'late_fee']).count(),
    }

    context = {
        'payments': payments,
        'status_filter': status_filter,
        'method_filter': method_filter,
        'type_filter': type_filter,
        'search': search,
        'customer_filter': Customer.objects.filter(pk=customer_id).first() if customer_id else None,
        'total_count': payments.count(),
        'total_amount': total_amount,
        'month_amount': month_amount,
        'type_counts': type_counts,
    }
    return render(request, 'payments.html', context)


def _find_existing_payment(idempotency_key):
    if not idempotency_key:
        return None
    return Payment.objects.filter(idempotency_key=idempotency_key).first()


@login_required
@payment_create_access
@transaction.atomic
@never_cache
def payment_create_view(request):
    from uuid import uuid4
    from payments.forms import PaymentForm
    from payments.models import Receipt, PaymentAttachment
    from django.db import transaction
    
    booking_id = request.GET.get('booking_id')
    pre_filled_booking = None
    
    if booking_id:
        pre_filled_booking = get_object_or_404(Booking, pk=booking_id)
    
    if request.method == 'POST':
        form = PaymentForm(request.POST)
        if form.is_valid():
            payment = form.save(commit=False)
            idem_key = form.cleaned_data.get('idempotency_key')
            existing = _find_existing_payment(idem_key)
            if existing:
                messages.info(request, f'This payment was already saved as {existing.payment_id}.')
                return redirect('payment_detail', pk=existing.pk)
            payment.idempotency_key = idem_key or None
            payment.created_by = request.user
            payment.status = 'pending'
            payment.verified_by = None
            payment.verified_at = None

            # ── VALIDATION: installment must belong to this booking ──────────
            if payment.installment:
                if payment.installment.plan.booking_id != payment.booking_id:
                    form.add_error('installment', 'Selected installment does not belong to this booking.')
                    return render(request, 'payment_form.html', {
                        'form': form, 'title': 'Record New Payment',
                        'projects': Project.objects.exclude(status='inactive'),
                        'plots': Plot.objects.all(),
                        'bookings': Booking.objects.filter(status__in=['pending', 'confirmed', 'active']).select_related('customer', 'plot', 'plot__project'),
                        'pre_filled_booking': pre_filled_booking,
                    })

            # ── DUPLICATE CHECK: same booking + amount + date within 60s ─────
            recent_cutoff = timezone.now() - timedelta(seconds=60)
            duplicate = Payment.objects.filter(
                booking=payment.booking,
                amount=payment.amount,
                payment_date=payment.payment_date,
                payment_method=payment.payment_method,
                created_at__gte=recent_cutoff,
            ).exists()
            if duplicate:
                messages.error(request, 'Possible duplicate payment detected. This payment was already recorded. Please check the payment list.')
                return redirect('payments')

            # ── ATOMIC TRANSACTION: all-or-nothing ──────────────────────────
            try:
                with transaction.atomic():
                    payment.save()

            except IntegrityError:
                existing = _find_existing_payment(idem_key)
                if existing:
                    messages.info(request, f'This payment was already saved as {existing.payment_id}.')
                    return redirect('payment_detail', pk=existing.pk)
                raise
            
            # Handle file attachments (outside transaction - non-critical)
            method_type_map = {
                'cash': 'receipt_image',
                'cheque': 'cheque_image',
                'bank_transfer': 'payment_screenshot',
                'jazzcash': 'payment_screenshot',
                'easypaisa': 'payment_screenshot',
                'raast': 'payment_screenshot',
                'online': 'payment_screenshot',
            }
            files = request.FILES.getlist('attachments')
            for f in files:
                PaymentAttachment.objects.create(
                    payment=payment,
                    file=f,
                    attachment_type=method_type_map.get(payment.payment_method, 'other'),
                    filename=f.name,
                    uploaded_by=request.user,
                )
            
            AuditLog.objects.create(
                user=request.user, action='create', model_name='Payment',
                object_id=payment.payment_id,
                description=f'Created payment {payment.payment_id} for booking {payment.booking.booking_id}'
            )

            messages.success(
                request,
                f'Payment {payment.payment_id} recorded as pending verification.')
            # Whoever cannot open the payments list is sent back to the
            # dashboard rather than to a page that would deny them.
            from .capabilities import has_capability
            if not has_capability(request, 'payments.view'):
                return redirect('dashboard')
            return redirect('payments')
    else:
        form = PaymentForm(initial={'idempotency_key': uuid4().hex})
        if pre_filled_booking:
            form.fields['booking'].initial = pre_filled_booking.id
            form.fields['booking'].widget.attrs['disabled'] = True
    
    projects = Project.objects.exclude(status='inactive')
    plots = Plot.objects.all()
    bookings = Booking.objects.filter(status__in=['pending', 'confirmed', 'active']).select_related('customer', 'plot', 'plot__project')
    
    return render(request, 'payment_form.html', {
        'form': form,
        'title': 'Receive Payment' if pre_filled_booking else 'Record New Payment',
        'projects': projects,
        'plots': plots,
        'bookings': bookings,
        'pre_filled_booking': pre_filled_booking,
    })


@login_required
@payments_access
def payment_detail_view(request, pk):
    payment = get_object_or_404(Payment.objects.select_related(
        'booking', 'booking__customer', 'booking__plot', 'booking__plot__project',
        'installment', 'created_by', 'verified_by'
    ).prefetch_related('receipts'), pk=pk)
    
    installments = []
    payment_summary = None
    plan = getattr(payment.booking, 'installment_plan', None)
    
    if plan:
        installments = plan.installments.all().order_by('installment_number')
        total_paid = float(payment.booking.advance_paid)
        progress = payment.booking.payment_progress
        paid_count = installments.filter(status='paid').count()
        payment_summary = {
            'property_price': float(payment.booking.total_amount),
            'down_payment': float(plan.down_payment_amount),
            'total_paid': total_paid,
            'remaining': float(payment.booking.remaining_balance),
            'total_installments': plan.total_installments,
            'installment_amount': float(plan.installment_amount),
            'paid_installments': paid_count,
            'remaining_installments': plan.total_installments - paid_count,
            'progress': progress,
            'is_fully_paid': payment.booking.remaining_balance <= 0,
        }
    
    all_attachments = payment.attachments.all()
    
    customer_payments = (
        Payment.objects.filter(booking__customer=payment.booking.customer)
        .select_related('booking')
        .order_by('-payment_date', '-created_at')
    )
    
    return render(request, 'payment_detail.html', {
        'payment': payment,
        'installments': installments,
        'payment_summary': payment_summary,
        'attachments': all_attachments,
        'customer_payments': customer_payments,
        # Amending a posted payment rewrites the ledger, so it is super-admin
        # only. Supplied locally rather than as a global erp_context flag
        # because this is the one page that offers it.
        'can_amend_payment': (
            request.user.is_superuser or get_user_role(request) == 'super_admin'),
        'amendments': payment.amendments.select_related(
            'reversal_voucher', 'repost_voucher', 'amended_by').all(),
    })


# ─── RECEIPTS ─────────────────────────────────────────────────────────────────────

@login_required
@payments_access
def receipt_detail_view(request, pk):
    from payments.models import Receipt
    from payments.utils import amount_in_words
    
    receipt = get_object_or_404(
        Receipt.objects.select_related(
            'payment', 'payment__booking', 'payment__booking__customer',
            'payment__booking__plot', 'payment__booking__plot__project',
            'generated_by'
        ),
        pk=pk
    )
    
    payment = receipt.payment
    booking = payment.booking
    amount_words = amount_in_words(payment.amount)
    
    return render(request, 'receipt_detail.html', {
        'receipt': receipt,
        'payment': payment,
        'booking': booking,
        'amount_words': amount_words,
    })


@login_required
@payments_access
def receipt_pdf_view(request, pk):
    from payments.models import Receipt
    from payments.pdf_utils import generate_receipt_pdf

    receipt = get_object_or_404(Receipt, pk=pk)

    pdf_content = generate_receipt_pdf(receipt)
    if pdf_content:
        response = HttpResponse(pdf_content, content_type='application/pdf')
        filename = f"receipt_{receipt.receipt_number.replace('/', '-')}.pdf"
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        response['Cache-Control'] = 'no-store'
        return response

    messages.error(request, 'Failed to generate PDF. Please try again.')
    return redirect('receipt_detail', pk=pk)


@login_required
@payments_access
def invoice_pdf_view(request, pk):
    from payments.pdf_utils import generate_invoice_pdf

    booking = get_object_or_404(Booking, pk=pk)
    pdf_content = generate_invoice_pdf(booking)

    if pdf_content:
        response = HttpResponse(pdf_content, content_type='application/pdf')
        filename = f"invoice_{booking.booking_id}.pdf"
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        response['Cache-Control'] = 'no-store'
        return response

    messages.error(request, 'Failed to generate invoice PDF.')
    return redirect('booking_detail', pk=pk)


@login_required
@management_or_above
def customer_profile_pdf_view(request, pk):
    from payments.pdf_utils import generate_customer_profile_pdf

    customer = get_object_or_404(Customer, pk=pk)
    pdf_content = generate_customer_profile_pdf(customer)

    if pdf_content:
        response = HttpResponse(pdf_content, content_type='application/pdf')
        filename = f"customer_profile_{customer.customer_id}.pdf"
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response

    messages.error(request, 'Failed to generate customer profile PDF.')
    return redirect('customer_detail', pk=pk)


# ─── USERS (admin/super_admin only; management read-only) ──────────────────────────

#: Value used by the users-page role filter to mean "has a portal login".
#: Deliberately not a member of `UserProfile.ROLE_CHOICES` — see `users_view`.
CUSTOMER_FILTER = 'customer'

@login_required
@management_or_above
def users_view(request):
    users = User.objects.select_related('profile').order_by('-date_joined')
    search = request.GET.get('search', '')
    role_filter = request.GET.get('role', '')
    if search:
        users = users.filter(
            Q(username__icontains=search)
            | Q(first_name__icontains=search)
            | Q(last_name__icontains=search)
            | Q(email__icontains=search)
        )
    # "Customer" is not a role. A portal login is an ordinary User with a
    # `Customer` row pointing at it, and it still carries whatever profile role
    # it was given, so it cannot be found by filtering on the role column.
    if role_filter == CUSTOMER_FILTER:
        users = users.filter(customer__isnull=False)
    elif role_filter:
        users = users.filter(profile__role=role_filter)

    role_choices = [(k, v) for k, v in UserProfile.ROLE_CHOICES if k != 'super_admin']
    # Kept separate from `role_choices` on purpose. That list also fills the
    # per-row dropdown that *changes* a user's role, and "Customer" is not a
    # role anyone can be given — offering it there would write a value
    # `UserProfile.role` does not accept.
    filter_choices = role_choices + [(CUSTOMER_FILTER, 'Customer (portal login)')]

    return render(request, 'users.html', {
        'users': users,
        'search': search,
        'role_filter': role_filter,
        'role_choices': role_choices,
        'filter_choices': filter_choices,
        'active_count': User.objects.filter(is_active=True).count(),
        'admin_count': User.objects.filter(profile__role__in=['super_admin', 'admin']).count(),
    })


@login_required
@admin_or_above
def user_create_view(request):
    from .forms import CreateUserForm

    if request.method == 'POST':
        form = CreateUserForm(request.POST, actor=request.user)
        if form.is_valid():
            user = User.objects.create_user(
                username=form.cleaned_data['username'],
                email=form.cleaned_data['email'],
                password=form.cleaned_data['password'],
                first_name=form.cleaned_data['first_name'],
                last_name=form.cleaned_data['last_name'],
            )
            UserProfile.objects.create(
                user=user,
                role=form.cleaned_data['role'],
                phone=form.cleaned_data.get('phone', ''),
                cnic=form.cleaned_data.get('cnic', ''),
            )
            AuditLog.objects.create(
                user=request.user, action='create', model_name='User',
                object_id=user.username,
                description=f'Created user {user.username} with role {form.cleaned_data["role"]}'
            )
            messages.success(request, f'User {user.username} created successfully!')
            return redirect('users')
    else:
        form = CreateUserForm()

    return render(request, 'user_form.html', {'form': form, 'title': 'Create New User'})


@login_required
@admin_or_above
def user_edit_view(request, pk):
    user = get_object_or_404(User.objects.select_related('profile'), pk=pk)
    actor_role = get_user_role(request)
    target_role = getattr(getattr(user, 'profile', None), 'role', None)

    if target_role == 'super_admin' and actor_role != 'super_admin':
        messages.error(request, 'Only a Super Admin can edit a Super Admin account.')
        return redirect('users')

    if request.method == 'POST':
        form = UserEditForm(request.POST, instance=user)
        if form.is_valid():
            new_role = form.cleaned_data['role']

            if user == request.user and new_role != target_role:
                form.add_error('role', 'You cannot change your own role.')
            elif (
                target_role == 'super_admin'
                and new_role != 'super_admin'
                and User.objects.filter(is_active=True, profile__role='super_admin').count() <= 1
            ):
                form.add_error('role', 'Cannot change the role of the last active Super Admin.')
            else:
                password_changed = bool(form.cleaned_data.get('new_password'))
                form.save()
                AuditLog.objects.create(
                    user=request.user, action='update', model_name='User',
                    object_id=user.username,
                    description=f'Updated user {user.username}' + (' and changed password' if password_changed else '')
                )
                messages.success(request, f'User {user.username} updated successfully!')
                return redirect('users')
    else:
        form = UserEditForm(instance=user)

    return render(request, 'user_form.html', {'form': form, 'title': f'Edit User: {user.username}', 'user': user})


@login_required
@admin_or_above
def user_role_update_view(request, pk):
    """Inline role dropdown update from the Manage Users list."""
    user = get_object_or_404(User.objects.select_related('profile'), pk=pk)
    allowed = [k for k, _ in UserProfile.ROLE_CHOICES if k != 'super_admin']

    if request.method == 'POST':
        role = request.POST.get('role', '')
        if user == request.user:
            messages.error(request, 'You cannot change your own role.')
        elif not hasattr(user, 'profile'):
            messages.error(request, f'User {user.username} has no profile.')
        elif getattr(user.profile, 'role', None) == 'super_admin':
            messages.error(request, 'Super Admin roles cannot be changed.')
        elif role not in allowed:
            messages.error(request, 'Invalid role selected.')
        else:
            old_role = user.profile.get_role_display()
            user.profile.role = role
            user.profile.save()
            AuditLog.objects.create(
                user=request.user, action='update', model_name='User',
                object_id=user.username,
                description=f'Changed role of {user.username} from {old_role} to {user.profile.get_role_display()}'
            )
            messages.success(request, f'Role updated for {user.username}.')
    return redirect('users')


@login_required
@admin_or_above
def user_deactivate_view(request, pk):
    user = get_object_or_404(User, pk=pk)
    actor_role = get_user_role(request)
    target_role = getattr(getattr(user, 'profile', None), 'role', None)

    # Prevent self-deactivation
    if user == request.user:
        messages.error(request, 'You cannot deactivate your own account.')
        return redirect('users')

    # Only a super admin may deactivate another super admin
    if target_role == 'super_admin' and actor_role != 'super_admin':
        messages.error(request, 'Only a Super Admin can deactivate another Super Admin.')
        return redirect('users')

    # Never lock out the last active super admin
    if (
        target_role == 'super_admin' and user.is_active
        and User.objects.filter(is_active=True, profile__role='super_admin').count() <= 1
    ):
        messages.error(request, 'Cannot deactivate the last active Super Admin.')
        return redirect('users')

    if request.method == 'POST':
        user.is_active = not user.is_active
        user.save()
        status = 'activated' if user.is_active else 'deactivated'
        AuditLog.objects.create(
            user=request.user, action='update', model_name='User',
            object_id=user.username,
            description=f'{status.title()} user {user.username}'
        )
        messages.success(request, f'User {user.username} {status} successfully!')
        return redirect('users')

    return render(request, 'confirm_deactivate.html', {
        'object': user,
        'user': user,
        'title': f'{"Deactivate" if user.is_active else "Activate"} User',
        'action_label': 'Deactivate' if user.is_active else 'Activate',
        'message': f'Are you sure you want to {"deactivate" if user.is_active else "activate"} user "{user.username}"?',
        'cancel_url': 'users',
    })


# ─── AUDIT LOGS ──────────────────────────────────────────────────────────────────

@login_required
@management_or_above
def audit_logs_view(request):
    logs = AuditLog.objects.select_related('user').all()[:100]
    return render(request, 'audit_logs.html', {'logs': logs})


# ─── PROFILE (self-service) ──────────────────────────────────────────────────────

@login_required
def profile_view(request):
    user = request.user
    
    if request.method == 'POST':
        user_form = UserForm(request.POST, instance=user)
        # Bind to an EXISTING profile only — never create one here.
        #
        # This used to fall back to `UserProfileForm(request.POST)`, which saves
        # a brand-new `UserProfile`, and `role` defaults to `'sales'`
        # (core/models.py). A portal customer has no profile by design — that
        # absence is what keeps them out of staff endpoints — so saving the
        # self-service profile page PROMOTED them: `GET /api/bookings/` went
        # from 403 to 200, exposing every customer's name, plot, total and
        # balance. Verified end-to-end.
        #
        # The form being `theme`-only (F1/F2) does not help: the escalation is
        # in the row being *created* with the model's default role, not in any
        # field the user submits. Same defect as `save_theme_view` had; this is
        # the second door to it.
        profile = getattr(user, 'profile', None)
        profile_form = (UserProfileForm(request.POST, instance=profile)
                        if profile else None)

        if user_form.is_valid() and (profile_form is None or profile_form.is_valid()):
            user_form.save()
            if profile_form is not None:
                profile_form.save()
            messages.success(request, 'Profile updated successfully!')
            return redirect('profile')
        if profile_form is None:
            profile_form = UserProfileForm()
    else:
        user_form = UserForm(instance=user)
        profile = getattr(user, 'profile', None)
        profile_form = UserProfileForm(instance=profile) if profile else UserProfileForm()
    
    # A staff member with an Employee record can set their own photo here.
    # Its form is separate from `UserProfileForm` on purpose — see the comment
    # above about what binding a wider form on this page once allowed.
    employee = getattr(user, 'employee', None)
    photo_form = None
    if employee is not None:
        from hr.forms import EmployeePhotoForm
        photo_form = EmployeePhotoForm(instance=employee)

    context = {
        'user_form': user_form,
        'profile_form': profile_form,
        'employee': employee,
        'photo_form': photo_form,
    }
    return render(request, 'profile.html', context)


@login_required
def save_theme_view(request):
    """AJAX endpoint to persist theme preference."""
    if request.method == 'POST':
        import json
        try:
            body = json.loads(request.body)
            theme = body.get('theme', 'professional-blue')
        except (json.JSONDecodeError, AttributeError):
            theme = request.POST.get('theme', 'professional-blue')
        
        valid_themes = ['professional-blue', 'modern-green', 'elegant-dark', 'warm-earth', 'minimalist-purple']
        if theme in valid_themes:
            # UPDATE an existing profile — never create one.
            #
            # This was `get_or_create(user=request.user)`, and `UserProfile.role`
            # defaults to `'sales'` (core/models.py). A portal customer has no
            # profile by design, so saving a theme MINTED them a sales role:
            # one unprivileged POST took `GET /api/bookings/` from 403 to 200,
            # exposing every customer's name, plot, total and outstanding
            # balance. Verified end-to-end.
            #
            # There is no safe role to create here — the cheapest fix is not to
            # create. Someone with no profile has no theme preference to store,
            # and `erp_context` already falls back to the default theme.
            updated = UserProfile.objects.filter(user=request.user).update(theme=theme)
            if not updated:
                return JsonResponse(
                    {'status': 'error', 'error': 'No staff profile for this account.'},
                    status=403)
            return JsonResponse({'status': 'ok', 'theme': theme})

    return JsonResponse({'status': 'error'}, status=400)


# ─── DB BACKUP (admin/super_admin only) ──────────────────────────────────────────

@login_required
@admin_or_above
def backup_view(request):
    from pathlib import Path
    from datetime import datetime
    from django.conf import settings

    backup_dir = Path(settings.BASE_DIR) / 'backups'
    last_backups = []
    if backup_dir.exists():
        files = sorted(backup_dir.glob('samana_backup_*.zip'), reverse=True)[:5]
        for f in files:
            last_backups.append({
                'name': f.name,
                'size': f.stat().st_size,
                'time': datetime.fromtimestamp(f.stat().st_mtime),
            })

    restore_form = RestoreBackupForm()
    return render(request, 'backup.html', {
        'last_backups': last_backups,
        'restore_form': restore_form,
    })


@login_required
@admin_or_above
def backup_download_view(request):
    import io
    from pathlib import Path
    from django.conf import settings
    from django.http import FileResponse
    from .backup import build_backup_zip

    data = build_backup_zip()
    filename = f"samana_backup_{timezone.now().strftime('%Y%m%d_%H%M%S')}.zip"

    backup_dir = Path(settings.BASE_DIR) / 'backups'
    backup_dir.mkdir(parents=True, exist_ok=True)
    (backup_dir / filename).write_bytes(data)

    AuditLog.objects.create(
        user=request.user, action='backup', model_name='Database',
        object_id=filename,
        description=f'Database backup downloaded: {filename}'
    )
    messages.success(request, f'Backup created successfully: {filename}')

    response = FileResponse(io.BytesIO(data), as_attachment=True, filename=filename)
    response['Cache-Control'] = 'no-store'
    return response


def _perform_restore(request, data, name):
    from .backup import restore_from_backup
    try:
        summary = restore_from_backup(data)
    except Exception as exc:
        try:
            AuditLog.objects.create(
                user=request.user, action='restore', model_name='Database',
                object_id=name, description=f'Restore FAILED: {exc}',
            )
        except Exception:
            pass
        messages.error(request, f'Restore failed: {exc}')
        return False

    # Protected uploads are counted separately so a restore from a backup taken
    # before they were included reads as "0 protected files" rather than looking
    # complete. `.get` because such an archive has no such entry at all.
    counts = (summary['total_rows'], len(summary['tables']),
              summary['media_files'], summary.get('protected_files', 0))
    AuditLog.objects.create(
        user=request.user, action='restore', model_name='Database',
        object_id=name,
        description='Database restored: {} rows across {} tables, {} media files, '
                    '{} protected files'.format(*counts),
    )
    messages.success(
        request,
        'Database restored successfully: {} rows across {} tables, {} media files, '
        '{} protected files.'.format(*counts),
    )
    return True


def _restore_blocked(request, name):
    """Basic guard against duplicate restores in quick succession (non-DEBUG).

    ``AuditLog`` stamps its rows with ``timestamp``, not ``created_at`` — most
    other models in ``core`` use the latter, which is how the wrong name got
    here. Filtering on a field that does not exist raises ``FieldError``, so
    this guard did not merely fail open, it **500'd every restore attempt**.

    What let it survive a 2,125-test suite is simply that **nothing tested
    backup or restore at all** — ``build_backup_zip``, ``restore_from_backup``
    and this guard had zero coverage before ``core/tests_backup_restore.py``.
    Note it is *not* the ``DEBUG`` early return that hid it: ``DiscoverRunner``
    forces ``settings.DEBUG = False`` for the duration of a test run, so any
    test that reached this call would have raised immediately.
    """
    from django.conf import settings
    if settings.DEBUG:
        return False
    user_ip = request.META.get('HTTP_X_FORWARDED_FOR', request.META.get('REMOTE_ADDR'))
    return AuditLog.objects.filter(
        user=request.user, action='restore', object_id=name,
        description__icontains=(user_ip or ''),
        timestamp__gte=timezone.now() - timedelta(seconds=60),
    ).exists()


@login_required
@admin_or_above
def backup_restore_latest_view(request):
    from pathlib import Path
    from django.conf import settings

    if request.method != 'POST':
        return redirect('backup')

    backup_dir = Path(settings.BASE_DIR) / 'backups'
    if not backup_dir.exists():
        messages.error(request, 'No backups found in the backups folder. Create a backup first.')
        return redirect('backup')

    files = sorted(backup_dir.glob('samana_backup_*.zip'), reverse=True)
    if not files:
        messages.error(request, 'No backups found in the backups folder. Create a backup first.')
        return redirect('backup')

    latest = files[0]
    name = latest.name

    if _restore_blocked(request, name):
        messages.error(request, 'Restore already in progress. Please wait and try again shortly.')
        return redirect('backup')

    with latest.open('rb') as fh:
        data = fh.read()
    _perform_restore(request, data, name)
    return redirect('backup')


@login_required
@admin_or_above
def backup_restore_upload_view(request):
    from django.core.files.uploadedfile import InMemoryUploadedFile

    if request.method != 'POST':
        return redirect('backup')

    form = RestoreBackupForm(request.POST, request.FILES)
    if not form.is_valid():
        for field, errors in form.errors.items():
            for error in errors:
                messages.error(request, error)
        return redirect('backup')

    upload = form.cleaned_data['backup_file']
    if isinstance(upload, InMemoryUploadedFile):
        data = upload.read()
    else:
        data = upload.file.read()

    name = getattr(upload, 'name', 'uploaded_backup.zip')
    if _restore_blocked(request, name):
        messages.error(request, 'Restore already in progress. Please wait and try again shortly.')
        return redirect('backup')

    _perform_restore(request, data, name)
    return redirect('backup')


# ─── CORPORATE SITE + CUSTOMER PORTAL (Django templates) ─────────────────────

def corporate_home_view(request):
    return render(request, 'corporate/lp_index.html', {})


def lead_submit_view(request):
    from .models import Lead
    if request.method != 'POST':
        return redirect('corporate_home')

    name = request.POST.get('name', '').strip()
    email = request.POST.get('email', '').strip()
    phone = request.POST.get('phone', '').strip()
    source = request.POST.get('lead_type', 'hero')
    if source not in dict(Lead.LEAD_SOURCE_CHOICES):
        source = 'hero'

    if not name and not email and not phone:
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'success': False, 'error': 'Please provide at least your name or email.'}, status=400)
        messages.error(request, 'Please provide at least your name or email.')
        return redirect('corporate_home')

    # Create Lead record
    # interest: the 'interest' select plus any checked building-type checkboxes
    # (Residential/Commercial/Villa/Investment) all describe what the visitor wants.
    interest = request.POST.get('interest', '').strip()
    building_types = [
        t for t in ('Residential', 'Commercial', 'Villa', 'Investment')
        if request.POST.get(t) in ('on', 'true', t, 'Value')
    ]
    if building_types:
        interest = (interest + ', ' + ', '.join(building_types)).strip(', ')
    message = request.POST.get('message', '').strip()
    notes_parts = []
    if interest:
        notes_parts.append(f'Interest: {interest}')
    if message:
        notes_parts.append(f'Message: {message}')

    # This view is public and unauthenticated, and writes raw POST strings into
    # bounded CharFields (name 100, email 254, phone 20). SQLite ignores
    # VARCHAR limits, so an over-length value is stored and the tests pass;
    # PostgreSQL raises `DataError: value too long for type character
    # varying(n)`, which is an unhandled 500 on the corporate site that any
    # visitor can trigger. Truncate rather than reject — this is lead capture,
    # and refusing an enquiry because a phone number carried an extra space is
    # worse than storing a trimmed one — but keep the full value in `notes`
    # (a TextField) so nothing the visitor typed is actually lost.
    overflow = []
    trimmed = {}
    for field, value in (('name', name), ('email', email), ('phone', phone)):
        limit = Lead._meta.get_field(field).max_length
        if len(value) > limit:
            overflow.append(f'{field} (submitted in full): {value}')
            value = value[:limit]
        trimmed[field] = value
    notes_parts.extend(overflow)

    lead = Lead.objects.create(source=source, notes='\n'.join(notes_parts),
                               **trimmed)

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'success': True, 'message': 'Thank you! Your enquiry has been received. Our team will contact you soon.'})

    messages.success(request, 'Thank you! Your enquiry has been received. Our team will contact you soon.')
    return redirect('corporate_home')


@login_required
def portal_view(request):
    from django.db.models import Sum
    customer = Customer.objects.filter(user=request.user).first()
    if customer is None:
        messages.error(request, 'No customer profile is linked to this account.')
        return redirect('dashboard')

    active_statuses = ['pending', 'confirmed', 'active']
    bookings_qs = customer.bookings.select_related('plot', 'plot__project').all()
    active_bookings = [b for b in bookings_qs if b.status in active_statuses]
    total_amount = sum((b.total_amount for b in active_bookings), 0)
    total_paid = Payment.objects.filter(booking__customer=customer, status='verified').aggregate(
        total=Sum('amount'))['total'] or 0

    payments = (
        Payment.objects.filter(booking__customer=customer)
        .select_related('booking')
        .order_by('-payment_date', '-created_at')
    )

    bookings_payload = []
    installments = []
    for b in bookings_qs:
        plan = getattr(b, 'installment_plan', None)
        plan_installments = list(plan.installments.all().order_by('installment_number')) if plan else []
        installments.extend(plan_installments)
        bookings_payload.append({
            'booking_id': b.booking_id,
            'plot_number': b.plot.plot_number,
            'project': b.plot.project.name if b.plot.project else None,
            'total_amount': float(b.total_amount),
            'advance_paid': float(b.advance_paid),
            'remaining_balance': float(b.remaining_balance),
            'status': b.status,
        })

    installment_payload = [{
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

    payments_payload = [{
        'payment_id': p.payment_id,
        'booking_id': p.booking.booking_id,
        'amount': float(p.amount),
        'payment_date': p.payment_date,
        'payment_method': p.get_payment_method_display(),
        'status': p.status,
    } for p in payments]

    context = {
        'customer': customer,
        'nominee': getattr(customer, 'nominee', None),
        'summary': {
            'total_bookings': bookings_qs.count(),
            'total_paid': float(total_paid),
            'remaining_balance': float(total_amount - total_paid),
            'pending_installments': len(pending_installments),
            'overdue_installments': len(overdue_installments),
            'next_due': next_due,
        },
        'bookings': bookings_payload,
        'payments': payments_payload,
        'installments': installment_payload,
    }
    return render(request, 'portal/dashboard.html', context)


# ─── AI ASSISTANT (LangChain + OpenRouter) ─────────────────────────────────────

@login_required
@role_required(*AI_VIEW_ROLES)
def ai_assistant_page_view(request):
    """ERP AI chat assistant page (staff only)."""
    from django.conf import settings
    from core.models import CompanySettings
    from .capabilities import has_capability
    settings_obj = CompanySettings.load()
    context = {
        'ai_enabled': bool(getattr(settings, 'AI_ENABLED', False)),
        'ai_configured': bool(getattr(settings, 'OPENROUTER_API_KEY', '')),
        'ai_language': settings_obj.ai_language,
        'can_manage_ai_language': has_capability(request, 'settings.manage'),
    }
    return render(request, 'ai/assistant.html', context)


@login_required
@finance_or_above
def ai_insights_page_view(request):
    """AI business insights page (finance/management only)."""
    from django.conf import settings
    from django.db.models import Sum
    from bookings.models import Booking, Installment
    from payments.models import Payment
    from properties.models import Plot
    from ai.models import AiInteractionLog

    today = timezone.localdate()
    month_start = today.replace(day=1)
    metrics_all = get_financial_metrics(date(2000, 1, 1), today)
    metrics_month = get_financial_metrics(month_start, today)
    pending_payments = Payment.objects.filter(status='pending').count()
    overdue_count = Installment.objects.overdue().count()
    overdue_amount = Installment.objects.overdue().aggregate(
        total=Sum('amount'))['total'] or 0
    available_plots = Plot.objects.filter(status='available').count()
    active_bookings = Booking.objects.filter(status__in=['active', 'confirmed']).count()

    history = list(
        AiInteractionLog.objects.filter(feature='insights', status='success')
        .order_by('-created_at')[:6]
    )

    context = {
        'ai_enabled': bool(getattr(settings, 'AI_ENABLED', False)),
        'ai_configured': bool(getattr(settings, 'OPENROUTER_API_KEY', '')),
        'collected': metrics_all.collected,
        'customer_advances_held': metrics_all.customer_advances_held,
        'recognized_revenue': metrics_all.recognized_revenue,
        'expenses': metrics_all.expenses,
        'profit': metrics_all.profit,
        'monthly_collected': metrics_month.collected,
        'monthly_recognized_revenue': metrics_month.recognized_revenue,
        'pending_payments': pending_payments,
        'overdue_count': overdue_count,
        'overdue_amount': overdue_amount,
        'available_plots': available_plots,
        'active_bookings': active_bookings,
        'insights_history': history,
        'history_visible_limit': HISTORY_VISIBLE_LIMIT,
    }
    return render(request, 'ai/insights.html', context)


@login_required
def ai_hr_page_view(request):
    """AI HR tools page (HR/management roles)."""
    from django.conf import settings
    from .capabilities import has_capability

    if not has_capability(request, 'ai.hr'):
        messages.error(request, 'You do not have permission to access this page.')
        return redirect('dashboard')

    from hr.models import Department, Designation, Leave, PayrollRun
    context = {
        'ai_enabled': bool(getattr(settings, 'AI_ENABLED', False)),
        'ai_configured': bool(getattr(settings, 'OPENROUTER_API_KEY', '')),
        'departments': Department.objects.filter(is_active=True),
        'designations': Designation.objects.filter(is_active=True),
        'pending_leaves': Leave.objects.filter(status='pending').select_related('employee')[:10],
        'payroll_runs': PayrollRun.objects.all()[:10],
    }
    return render(request, 'ai/hr.html', context)