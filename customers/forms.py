import re
from django import forms
from django.core.exceptions import ValidationError
from django.contrib.auth.models import User
from django.db import transaction
from .models import (
    Customer, CustomerLedgerEntry, CustomerNominee, CustomerDocument,
    CUSTOMER_DOCUMENT_EXTENSIONS, CUSTOMER_DOCUMENT_MAX_BYTES,
    format_cnic, format_phone,
)
from core.forms_base import BlankNumericModelForm


def validate_cnic(value):
    # Only 13 digits, no dashes or other characters allowed.
    if not re.match(r'^\d{13}$', value or ''):
        raise ValidationError('CNIC must be exactly 13 digits (numbers only, no dashes)')


def validate_phone(value):
    pattern = r'^\+92-\d{3}-\d{7}$'
    if not re.match(pattern, value):
        raise ValidationError('Phone must be in format +92-300-1234567')


class CustomerForm(BlankNumericModelForm):
    class Meta:
        model = Customer
        fields = ['first_name', 'last_name', 'email', 'phone', 'alternate_phone',
                  'cnic', 'occupation', 'occupation_other', 'address', 'city',
                  'notes', 'document', 'image', 'is_active',
                  'do_not_contact', 'do_not_contact_reason']
        widgets = {
            'first_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'last_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'email': forms.EmailInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'phone': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '+92-300-1234567'}),
            'alternate_phone': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '+92-300-1234567'}),
            'cnic': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 3740502357224',
                                            'inputmode': 'numeric',
                                            'pattern': '[0-9]{13}', 'autocomplete': 'off'}),
            'occupation': forms.Select(attrs={'class': 'form-control', 'placeholder': ' '}),
            'occupation_other': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'address': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': ' '}),
            'city': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': ' '}),
            'document': forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': '.pdf,.doc,.docx,.jpg,.jpeg,.png'}),
            'image': forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'do_not_contact': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'do_not_contact_reason': forms.TextInput(attrs={
                'class': 'form-control', 'placeholder': 'Optional reason',
                'maxlength': '200',
            }),
        }

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)
        if self.user is not None:
            role = getattr(getattr(self.user, 'profile', None), 'role', None)
            if not self.user.is_superuser and role not in ('super_admin', 'admin', 'management'):
                self.fields.pop('do_not_contact', None)
                self.fields.pop('do_not_contact_reason', None)
        if 'do_not_contact' in self.fields:
            self.fields['do_not_contact'].required = False
            self.fields['do_not_contact_reason'].required = False
        # Let the server show a length error instead of the browser silently
        # stopping input at 100 characters.
        self.fields['first_name'].widget.attrs.pop('maxlength', None)
        self.fields['last_name'].widget.attrs.pop('maxlength', None)
        # Hard-cap the input at 13 digits. The model stores the canonical
        # dashed form (15 chars), so Django would otherwise render
        # maxlength="15" from the model field — set it here to win.
        self.fields['cnic'].widget.attrs['maxlength'] = '13'
        # When editing, pre-fill the raw 13-digit value (strip dashes) so the
        # field shows 13 characters and re-submission passes validation.
        if self.instance and self.instance.pk and self.instance.cnic:
            raw = re.sub(r'\D', '', self.instance.cnic or '')
            self.initial['cnic'] = raw

    def clean_cnic(self):
        cnic = self.cleaned_data.get('cnic')
        if cnic:
            # Accept the raw 13 digits (no dashes). Dashes from a pasted
            # value are stripped before the length check.
            cnic = re.sub(r'\D', '', cnic)
            validate_cnic(cnic)
            # Store in the canonical display format (XXXXX-XXXXXXX-X).
            return format_cnic(cnic)
        return cnic

    def clean_phone(self):
        phone = self.cleaned_data.get('phone')
        if phone:
            phone = format_phone(phone)
        validate_phone(phone)
        return phone

    def clean_first_name(self):
        value = (self.cleaned_data.get('first_name') or '').strip()
        if not value:
            raise forms.ValidationError('First name is required.')
        if len(value) > 100:
            raise forms.ValidationError('First name cannot exceed 100 characters.')
        return value

    def clean_last_name(self):
        value = (self.cleaned_data.get('last_name') or '').strip()
        if not value:
            raise forms.ValidationError('Last name is required.')
        if len(value) > 100:
            raise forms.ValidationError('Last name cannot exceed 100 characters.')
        return value

    def clean_alternate_phone(self):
        phone = self.cleaned_data.get('alternate_phone')
        if phone:
            phone = format_phone(phone)
            validate_phone(phone)
        return phone

    def clean(self):
        cleaned = super().clean()
        occupation = cleaned.get('occupation')
        other = cleaned.get('occupation_other')
        if occupation == 'other' and not (other and other.strip()):
            self.add_error('occupation_other', 'Please specify your occupation.')
        return cleaned


class CustomerProfileForm(forms.Form):
    """Create a Django login linked to an existing Customer."""
    customer = forms.ModelChoiceField(
        queryset=Customer.objects.filter(is_active=True),
        label='Customer',
        widget=forms.Select(attrs={'class': 'form-control', 'placeholder': ' '}),
    )
    username = forms.CharField(
        max_length=150, label='Username',
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
    )
    email = forms.EmailField(
        label='Email',
        widget=forms.EmailInput(attrs={'class': 'form-control', 'placeholder': ' '}),
    )
    password = forms.CharField(
        label='Password', min_length=6,
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': ' '}),
    )
    confirm_password = forms.CharField(
        label='Confirm Password',
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': ' '}),
    )

    def clean_username(self):
        username = self.cleaned_data.get('username')
        if User.objects.filter(username=username).exists():
            raise ValidationError('Username already exists')
        return username

    def clean_email(self):
        email = self.cleaned_data.get('email')
        if User.objects.filter(email=email).exists():
            raise ValidationError('Email is already in use')
        return email

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get('password')
        confirm = cleaned.get('confirm_password')
        if password and confirm and password != confirm:
            self.add_error('confirm_password', ValidationError('Passwords do not match'))
        customer = cleaned.get('customer')
        if customer is not None and customer.user_id:
            # Same guard as `CustomerProfileCreateSerializer.validate` — see the
            # comment there. Re-pointing `customer.user` orphans the previous
            # login, and because `is_portal_customer` is defined by the Customer
            # FK, the orphan stops being a portal customer and starts reaching
            # the full staff dashboard with its original password.
            self.add_error('customer', ValidationError(
                f'{customer.customer_id} already has the portal login '
                f'"{customer.user.username}". Deactivate or delete that user '
                f'first; creating a second one would leave the first able to '
                f'log in with staff-level access.'))
        return cleaned

    def save(self):
        customer = self.cleaned_data['customer']
        with transaction.atomic():
            user = User(username=self.cleaned_data['username'], email=self.cleaned_data['email'])
            user.set_password(self.cleaned_data['password'])
            user.save()
            customer.user = user
            customer.save(update_fields=['user'])
        return user


class CustomerLedgerEntryForm(BlankNumericModelForm):
    class Meta:
        model = CustomerLedgerEntry
        fields = ['customer', 'booking', 'transaction_type', 'reference_id',
                  'debit', 'credit', 'description', 'entry_date']
        widgets = {
            'customer': forms.Select(attrs={'class': 'form-control'}),
            'booking': forms.Select(attrs={'class': 'form-control'}),
            'transaction_type': forms.Select(attrs={'class': 'form-control'}),
            'reference_id': forms.TextInput(attrs={'class': 'form-control'}),
            'debit': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'credit': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
            'entry_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
        }
    
    def clean(self):
        cleaned = super().clean()
        debit = cleaned.get('debit', 0) or 0
        credit = cleaned.get('credit', 0) or 0
        if debit == 0 and credit == 0:
            raise forms.ValidationError('Either debit or credit must be greater than 0')
        return cleaned


class CustomerNomineeForm(BlankNumericModelForm):
    class Meta:
        model = CustomerNominee
        fields = ['nominee_name', 'nominee_cnic', 'nominee_phone', 'relationship']
        widgets = {
            'nominee_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'nominee_cnic': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 3740502357224',
                                                   'inputmode': 'numeric',
                                                   'pattern': '[0-9]{13}', 'autocomplete': 'off'}),
            'nominee_phone': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '+92-300-1234567'}),
            'relationship': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Father, Wife, Son'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Hard-cap the input at 13 digits. The model stores the canonical
        # dashed form (15 chars), so Django would otherwise render
        # maxlength="15" from the model field — set it here to win.
        self.fields['nominee_cnic'].widget.attrs['maxlength'] = '13'
        # When editing, pre-fill the raw 13-digit value (strip dashes) so the
        # field shows 13 characters and re-submission passes validation.
        if self.instance and self.instance.pk and self.instance.nominee_cnic:
            raw = re.sub(r'\D', '', self.instance.nominee_cnic or '')
            self.initial['nominee_cnic'] = raw

    def clean_nominee_cnic(self):
        cnic = self.cleaned_data.get('nominee_cnic')
        if cnic:
            # Accept the raw 13 digits (no dashes). Dashes from a pasted
            # value are stripped before the length check.
            cnic = re.sub(r'\D', '', cnic)
            # Same rule as customer CNIC: exactly 13 digits, no dashes.
            validate_cnic(cnic)
            return format_cnic(cnic)
        return cnic

class MultipleFileInput(forms.ClearableFileInput):
    """``<input type="file" multiple>``. Django ships no multi-file widget."""
    allow_multiple_selected = True


class CustomerDocumentMultiField(forms.FileField):
    """A ``FileField`` that cleans a list of uploads instead of one.

    Each file is validated on its own so a single bad attachment names itself
    in the error rather than failing the whole upload anonymously. Same shape
    as ``hr.forms.MultiFileField``; kept separate only because the allowed
    extensions and size limit belong to the customers app.
    """

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('widget', MultipleFileInput(attrs={
            'class': 'form-control',
            'multiple': True,
            'accept': ','.join(f'.{ext}' for ext in CUSTOMER_DOCUMENT_EXTENSIONS),
        }))
        kwargs.setdefault('error_messages', {})
        kwargs['error_messages'].setdefault(
            'required', 'Choose at least one file to upload.')
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        files = data if isinstance(data, (list, tuple)) else ([data] if data else [])
        cleaned = []
        for upload in files:
            single = super().clean(upload, initial)
            if single in self.empty_values:
                continue
            name = getattr(single, 'name', '') or ''
            ext = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
            if ext not in CUSTOMER_DOCUMENT_EXTENSIONS:
                raise ValidationError(
                    f'"{name}" is a .{ext or "?"} file. Allowed types: '
                    f'{", ".join(CUSTOMER_DOCUMENT_EXTENSIONS)}.')
            # An empty upload never reaches here: FileField.to_python raises
            # "The submitted file is empty." first. Only the size ceiling is
            # ours to enforce.
            size = getattr(single, 'size', 0) or 0
            if size > CUSTOMER_DOCUMENT_MAX_BYTES:
                limit_mb = CUSTOMER_DOCUMENT_MAX_BYTES // (1024 * 1024)
                raise ValidationError(f'"{name}" is larger than {limit_mb} MB.')
            cleaned.append(single)
        # `required` has to be enforced here. The base class checks the raw
        # value, which for a multi-upload is a list it does not understand, so
        # submitting the form with nothing selected validated cleanly and the
        # view cheerfully reported "0 document(s) uploaded".
        if not cleaned and self.required:
            raise ValidationError(self.error_messages['required'], code='required')
        return cleaned


class CustomerDocumentForm(forms.Form):
    """Attach one or more documents to an existing customer."""
    title = forms.CharField(
        max_length=100, required=False,
        widget=forms.TextInput(attrs={'class': 'form-control',
                                      'placeholder': 'e.g. CNIC copy'}),
        help_text='Optional. Ignored when several files are selected.',
    )
    documents = CustomerDocumentMultiField(required=True, label='File(s)')
