from django import forms
from django.conf import settings
from django.contrib.auth.models import User
from django.core.validators import FileExtensionValidator
from django.db.models import Q
from .models import UserProfile, Lead, LeadNote, Agent, AgentCommissionPayment, CompanySettings
from core.forms_base import BlankNumericModelForm

LIMITED_USER_ROLES = {'project_manager', 'contractor'}


def available_role_choices():
    choices = [
        (key, label) for key, label in UserProfile.ROLE_CHOICES
        if key != 'super_admin'
    ]
    if not getattr(settings, 'SHOW_LIMITED_ROLES', False):
        choices = [
            (key, label) for key, label in choices
            if key not in LIMITED_USER_ROLES
        ]
    return choices


class UserForm(BlankNumericModelForm):
    """Form for editing User fields."""
    class Meta:
        model = User
        fields = ['first_name', 'last_name', 'email']
        widgets = {
            'first_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'last_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'email': forms.EmailInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class UserProfileForm(BlankNumericModelForm):
    """Form for editing UserProfile fields (self-service: role/is_active are not user-editable)."""
    class Meta:
        model = UserProfile
        fields = ['theme']
        widgets = {
            'role': forms.Select(attrs={'class': 'form-control'}),
            'theme': forms.Select(attrs={'class': 'form-control'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class CreateUserForm(forms.Form):
    username = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '})
    )
    email = forms.EmailField(
        widget=forms.EmailInput(attrs={'class': 'form-control', 'placeholder': ' '})
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': ' '})
    )
    password_confirm = forms.CharField(
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': ' '})
    )
    first_name = forms.CharField(
        max_length=30,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '})
    )
    last_name = forms.CharField(
        max_length=30,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '})
    )
    role = forms.ChoiceField(
        choices=UserProfile.ROLE_CHOICES,
        help_text='Super Admin accounts cannot be created from here.',
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    phone = forms.CharField(
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '})
    )
    cnic = forms.CharField(
        max_length=15,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '})
    )

    def __init__(self, *args, **kwargs):
        self.actor = kwargs.pop('actor', None)
        super().__init__(*args, **kwargs)
        self.fields['role'].choices = available_role_choices()

    def clean_role(self):
        role = self.cleaned_data.get('role')
        if role == 'super_admin':
            actor_is_super_admin = bool(
                self.actor and (self.actor.is_superuser or getattr(getattr(self.actor, 'profile', None), 'role', None) == 'super_admin')
            )
            if actor_is_super_admin:
                raise forms.ValidationError('A Super Admin cannot create another Super Admin account.')
            raise forms.ValidationError('Super Admin accounts cannot be created from here.')
        return role

    def clean_password_confirm(self):
        password = self.cleaned_data.get('password')
        password_confirm = self.cleaned_data.get('password_confirm')
        if password and password_confirm and password != password_confirm:
            raise forms.ValidationError('Passwords do not match')
        return password_confirm

    def clean_username(self):
        username = self.cleaned_data.get('username')
        if User.objects.filter(username=username).exists():
            raise forms.ValidationError('Username already exists')
        return username


class RestoreBackupForm(forms.Form):
    backup_file = forms.FileField(
        label='Backup ZIP file',
        help_text='Upload a previously downloaded Samana backup ZIP file.',
        validators=[FileExtensionValidator(['zip'])],
        widget=forms.ClearableFileInput(attrs={'class': 'form-control'})
    )

    def clean_backup_file(self):
        uploaded = self.cleaned_data.get('backup_file')
        if uploaded and uploaded.size == 0:
            raise forms.ValidationError('The uploaded file appears to be empty.')
        return uploaded


class UserEditForm(BlankNumericModelForm):
    """Form for editing an existing user, profile and password together."""
    role = forms.ChoiceField(
        choices=[(k, v) for k, v in UserProfile.ROLE_CHOICES if k != 'super_admin'],
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    new_password = forms.CharField(
        label='New Password', required=False,
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': ' '})
    )
    confirm_password = forms.CharField(
        label='Confirm New Password', required=False,
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': ' '})
    )
    phone = forms.CharField(
        max_length=20, required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '})
    )
    cnic = forms.CharField(
        max_length=15, required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '})
    )

    class Meta:
        model = User
        fields = ['first_name', 'last_name', 'email', 'is_active']
        widgets = {
            'first_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'last_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'email': forms.EmailInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        choices = available_role_choices()
        profile = getattr(self.instance, 'profile', None)
        if profile:
            # Existing super admin roles stay visible so they can be viewed/edited.
            if profile.role == 'super_admin':
                choices = list(UserProfile.ROLE_CHOICES)
            elif profile.role not in [key for key, _ in choices]:
                # Existing limited-role users keep their current role even when hidden.
                choices.append((profile.role, dict(UserProfile.ROLE_CHOICES)[profile.role]))
            self.fields['role'].choices = choices
            self.fields['role'].initial = profile.role
            self.fields['phone'].initial = profile.phone
            self.fields['cnic'].initial = profile.cnic
        else:
            self.fields['role'].choices = choices

    def clean(self):
        cleaned = super().clean()
        p1 = cleaned.get('new_password')
        p2 = cleaned.get('confirm_password')
        if p1 or p2:
            if p1 != p2:
                raise forms.ValidationError('Passwords do not match.')
            if len(p1) < 8:
                raise forms.ValidationError('Password must be at least 8 characters.')
        return cleaned

    def save(self, commit=True):
        user = super().save(commit)
        password = self.cleaned_data.get('new_password')
        if password:
            user.set_password(password)
            if commit:
                user.save()
        if commit and hasattr(user, 'profile'):
            user.profile.role = self.cleaned_data['role']
            user.profile.phone = self.cleaned_data['phone']
            user.profile.cnic = self.cleaned_data['cnic']
            user.profile.save()
        return user

class LeadForm(BlankNumericModelForm):
    class Meta:
        model = Lead
        fields = ['name', 'email', 'phone', 'source', 'status', 'assigned_to',
                  'interest_project', 'budget', 'notes']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'email': forms.EmailInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'phone': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '+92-300-1234567'}),
            'source': forms.Select(attrs={'class': 'form-control'}),
            'status': forms.Select(attrs={'class': 'form-control'}),
            'assigned_to': forms.Select(attrs={'class': 'form-control'}),
            'interest_project': forms.Select(attrs={'class': 'form-control'}),
            'budget': forms.NumberInput(attrs={'class': 'form-control', 'placeholder': ' ', 'step': '0.01'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': ' '}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Staff only. `Customer.user` is the portal login handed to a buyer, so
        # those accounts were appearing in the list of people a lead could be
        # assigned to — a customer cannot work a lead, and seeing their own
        # name there invites assigning one to them by mistake.
        assignable = (
            User.objects.filter(is_active=True)
            .exclude(customer__isnull=False)
            .order_by('username')
        )
        # Keep whoever is already on the lead selectable even if they would now
        # be filtered out — a login issued to a customer after the lead was
        # assigned would otherwise make the form unsaveable, or silently drop
        # the assignment on the next edit.
        current = getattr(self.instance, 'assigned_to_id', None)
        if current and not assignable.filter(pk=current).exists():
            assignable = (
                User.objects.filter(Q(pk=current) | Q(pk__in=assignable))
                .order_by('username')
            )
        self.fields['assigned_to'].queryset = assignable
        self.fields['name'].required = False
        self.fields['email'].required = False
        self.fields['phone'].required = False

    def clean(self):
        cleaned = super().clean()
        if not any([cleaned.get('name'), cleaned.get('email'), cleaned.get('phone')]):
            raise forms.ValidationError('At least a name, email, or phone is required.')
        return cleaned


class LeadNoteForm(BlankNumericModelForm):
    class Meta:
        model = LeadNote
        fields = ['note']
        widgets = {
            'note': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Add a note...'}),
        }


class AgentForm(BlankNumericModelForm):
    class Meta:
        model = Agent
        fields = ['name', 'phone', 'email', 'cnic', 'commission_rate', 'is_active', 'notes']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'phone': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '+92-300-1234567'}),
            'email': forms.EmailInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'cnic': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '37405-0235722-4'}),
            'commission_rate': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'placeholder': ' '}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': ' '}),
        }

    def clean_commission_rate(self):
        rate = self.cleaned_data.get('commission_rate')
        if rate is not None and (rate < 0 or rate > 100):
            raise forms.ValidationError('Commission rate must be between 0 and 100.')
        return rate


class AgentCommissionPaymentForm(BlankNumericModelForm):
    class Meta:
        model = AgentCommissionPayment
        fields = ['amount', 'payment_date', 'method', 'reference']
        widgets = {
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'placeholder': ' '}),
            'payment_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'method': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Cash / Bank Transfer / Cheque'}),
            'reference': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Cheque no. / tx id / notes'}),
        }

    def clean_amount(self):
        amount = self.cleaned_data.get('amount')
        if amount is not None and amount <= 0:
            raise forms.ValidationError('Payment amount must be greater than 0.')
        return amount


class CompanySettingsForm(BlankNumericModelForm):
    """Company settings. One field is narrower than the rest.

    The page is `admin_or_above`, which is right for a phone number or a
    receipt footer. `refund_percentage` decides how much money leaves the
    business on every cancellation, so it is super-admin only — removed from
    the form entirely for anyone else, which also means a hand-made POST
    cannot set it: a field that is not on the form is never read from the
    submitted data.
    """

    #: Not editable by an `admin`; see the class docstring.
    SUPER_ADMIN_ONLY_FIELDS = ('refund_percentage',)

    def __init__(self, *args, **kwargs):
        self.actor = kwargs.pop('actor', None)
        super().__init__(*args, **kwargs)
        if not self._actor_is_super_admin():
            for name in self.SUPER_ADMIN_ONLY_FIELDS:
                self.fields.pop(name, None)

    def _actor_is_super_admin(self):
        actor = self.actor
        if actor is None or not getattr(actor, 'is_authenticated', False):
            return False
        if actor.is_superuser:
            return True
        return getattr(getattr(actor, 'profile', None), 'role', None) == 'super_admin'

    class Meta:
        model = CompanySettings
        fields = ['company_name', 'tagline', 'phone', 'email', 'address', 'website',
                  'currency', 'currency_symbol', 'tax_rate', 'refund_percentage',
                  'receipt_footer', 'facebook', 'instagram', 'twitter', 'ai_language']
        widgets = {
            'company_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'tagline': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'phone': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'email': forms.EmailInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'address': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': ' '}),
            'website': forms.URLInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'currency': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'currency_symbol': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'tax_rate': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'placeholder': ' '}),
            'refund_percentage': forms.NumberInput(attrs={
                'class': 'form-control', 'step': '0.01', 'min': '0', 'max': '100',
                'placeholder': ' '}),
            'receipt_footer': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': ' '}),
            'facebook': forms.URLInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'instagram': forms.URLInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'twitter': forms.URLInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'ai_language': forms.Select(attrs={'class': 'form-control'}),
        }
        labels = {
            'ai_language': 'AI Language',
        }
