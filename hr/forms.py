import re

from django import forms
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from core.models import UserProfile
from core.forms_base import BlankNumericModelForm
from .models import (
    Department, Designation, SalaryComponent, Employee, EmployeeSalary,
    PayrollRun, Attendance, Leave,
    EMPLOYEE_DOCUMENT_EXTENSIONS, EMPLOYEE_DOCUMENT_MAX_BYTES,
    EMPLOYEE_PHOTO_MAX_BYTES,
)


class MultipleFileInput(forms.ClearableFileInput):
    """``<input type="file" multiple>``. Django ships no multi-file widget."""
    allow_multiple_selected = True


class MultiFileField(forms.FileField):
    """A ``FileField`` that cleans a list of uploads instead of one.

    Each file is validated individually (extension + size), so one bad
    attachment names itself in the error rather than failing the whole form
    anonymously.
    """

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('widget', MultipleFileInput(attrs={
            'class': 'form-control',
            'multiple': True,
            'accept': ','.join(f'.{ext}' for ext in EMPLOYEE_DOCUMENT_EXTENSIONS),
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
            if ext not in EMPLOYEE_DOCUMENT_EXTENSIONS:
                raise ValidationError(
                    f'"{name}" is a .{ext or "?"} file. Allowed types: '
                    f'{", ".join(EMPLOYEE_DOCUMENT_EXTENSIONS)}.'
                )
            # An empty upload never reaches here: FileField.to_python raises
            # "The submitted file is empty." first. Only the ceiling is ours.
            size = getattr(single, 'size', 0) or 0
            if size > EMPLOYEE_DOCUMENT_MAX_BYTES:
                limit_mb = EMPLOYEE_DOCUMENT_MAX_BYTES // (1024 * 1024)
                raise ValidationError(f'"{name}" is larger than {limit_mb} MB.')
            cleaned.append(single)
        # `required` has to be enforced here. The base class checks the raw
        # value, which for a multi-upload is a list it does not understand, so
        # submitting with nothing selected validated cleanly and
        # `employee_document_upload_view` reported "0 document(s) uploaded."
        # as a success — and wrote an audit entry saying the same.
        # `EmployeeForm.documents` is required=False and so is unaffected.
        if not cleaned and self.required:
            raise ValidationError(self.error_messages['required'], code='required')
        return cleaned


class DepartmentForm(BlankNumericModelForm):
    class Meta:
        model = Department
        fields = ['name', 'description', 'is_active']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': ' '}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class DesignationForm(BlankNumericModelForm):
    class Meta:
        model = Designation
        fields = ['title', 'is_active']
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class SalaryComponentForm(BlankNumericModelForm):
    class Meta:
        model = SalaryComponent
        fields = ['name', 'component_type', 'is_active']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'component_type': forms.Select(attrs={'class': 'form-control'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class EmployeeDocumentForm(forms.Form):
    """Upload documents against an existing employee, from the detail page."""
    title = forms.CharField(
        max_length=100, required=False,
        widget=forms.TextInput(attrs={'class': 'form-control',
                                      'placeholder': 'e.g. CNIC copy'}),
        help_text='Optional. Ignored when several files are selected.',
    )
    documents = MultiFileField(required=True, label='File(s)')


class EmployeeForm(BlankNumericModelForm):
    documents = MultiFileField(
        required=False,
        label='Documents',
        help_text=(
            'Optional. Attach CNIC scans, the signed contract, certificates. '
            f'Allowed: {", ".join(EMPLOYEE_DOCUMENT_EXTENSIONS)}. '
            f'Max {EMPLOYEE_DOCUMENT_MAX_BYTES // (1024 * 1024)} MB per file.'
        ),
    )

    class Meta:
        model = Employee
        fields = ['first_name', 'last_name', 'department', 'designation', 'manager',
                  'joining_date', 'photo', 'cnic', 'phone', 'email', 'address',
                  'status', 'notes']
        widgets = {
            'first_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'last_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'department': forms.Select(attrs={'class': 'form-control'}),
            'designation': forms.Select(attrs={'class': 'form-control'}),
            'manager': forms.Select(attrs={'class': 'form-control'}),
            'joining_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'cnic': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 3740502357224',
                                           'inputmode': 'numeric', 'autocomplete': 'off'}),
            'phone': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '+92-300-1234567'}),
            'email': forms.EmailInput(attrs={'class': 'form-control', 'placeholder': ' '}),
            'address': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': ' '}),
            'status': forms.Select(attrs={'class': 'form-control'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': ' '}),
            # FileInput, not ClearableFileInput. The clearable widget renders
            # a link to the stored file using `value.url`, and
            # `ProtectedFileSystemStorage.url()` raises on purpose — that is
            # the guard stopping protected files being linked publicly. The
            # page 500s the moment an employee has a photo. Removal is a
            # checkbox below instead.
            'photo': forms.FileInput(attrs={
                'class': 'form-control', 'accept': 'image/*'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['cnic'].required = False
        self.fields['phone'].required = False
        self.fields['email'].required = False
        self.fields['address'].required = False
        self.fields['notes'].required = False
        # Reporting manager: optional, and never selectable as oneself. Mirrors
        # the self-exclusion on AccountHeadForm.parent. Descendants are left in
        # the dropdown — Employee.clean() rejects a cycle with a clear message,
        # which is cheaper than walking the whole subtree to build this list.
        self.fields['manager'].required = False
        self.fields['manager'].empty_label = 'No reporting manager'
        manager_qs = Employee.objects.exclude(status__in=['resigned', 'terminated'])
        if self.instance and self.instance.pk:
            manager_qs = manager_qs.exclude(pk=self.instance.pk)
            # Keep the currently-saved manager selectable even if they have
            # since resigned, so an unrelated edit cannot silently clear it.
            if self.instance.manager_id:
                manager_qs = manager_qs | Employee.objects.filter(pk=self.instance.manager_id)
        self.fields['manager'].queryset = manager_qs.distinct()
        # Hard-cap the CNIC input at 13 digits (model stores the canonical
        # dashed form, 15 chars — override the model-derived maxlength).
        self.fields['cnic'].widget.attrs['maxlength'] = '13'
        self.fields['cnic'].widget.attrs['pattern'] = '[0-9]{13}'
        # When editing, pre-fill the raw 13-digit value (strip dashes).
        if self.instance and self.instance.pk and self.instance.cnic:
            raw = re.sub(r'\D', '', self.instance.cnic or '')
            self.initial['cnic'] = raw

    def clean_cnic(self):
        cnic = self.cleaned_data.get('cnic')
        if cnic:
            cnic = re.sub(r'\D', '', cnic)
            if len(cnic) != 13:
                raise forms.ValidationError('CNIC must be exactly 13 digits (numbers only, no dashes)')
            # Store in the canonical display format (XXXXX-XXXXXXX-X).
            return f'{cnic[:5]}-{cnic[5:12]}-{cnic[12:]}'
        return cnic


class EmployeeSalaryForm(BlankNumericModelForm):
    class Meta:
        model = EmployeeSalary
        fields = ['component', 'amount']
        widgets = {
            'component': forms.Select(attrs={'class': 'form-control'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'placeholder': ' '}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Only active components can be assigned. Keep an already-assigned one
        # selectable even if it has since been deactivated, so an unrelated
        # amount edit does not fail validation.
        qs = SalaryComponent.objects.filter(is_active=True)
        if self.instance and self.instance.pk and self.instance.component_id:
            qs = qs | SalaryComponent.objects.filter(pk=self.instance.component_id)
        self.fields['component'].queryset = qs.distinct()

        if self.instance and self.instance.pk:
            # On edit the component is fixed: (employee, component) is unique, so
            # re-pointing the row would collide with the employee's other row for
            # that component. Remove the component instead to change it.
            self.fields['component'].disabled = True
            self.fields['component'].help_text = (
                'Fixed. To use a different component, remove this row and add the other one.'
            )

    def clean_amount(self):
        amount = self.cleaned_data.get('amount')
        # Mirrors the employee_salary_amount_non_negative DB constraint, so the
        # user sees a field error rather than an IntegrityError.
        if amount is not None and amount < 0:
            raise forms.ValidationError('Amount cannot be negative.')
        return amount


class PayrollRunForm(BlankNumericModelForm):
    class Meta:
        model = PayrollRun
        fields = ['month', 'year', 'notes']
        widgets = {
            'month': forms.Select(attrs={'class': 'form-control'}),
            'year': forms.NumberInput(attrs={'class': 'form-control'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': ' '}),
        }


class AttendanceForm(BlankNumericModelForm):
    class Meta:
        model = Attendance
        fields = ['employee', 'date', 'status', 'notes']
        widgets = {
            'employee': forms.Select(attrs={'class': 'form-control'}),
            'date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'status': forms.Select(attrs={'class': 'form-control'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': ' '}),
        }


class LeaveForm(BlankNumericModelForm):
    class Meta:
        model = Leave
        fields = ['employee', 'leave_type', 'start_date', 'end_date', 'days', 'reason']
        widgets = {
            'employee': forms.Select(attrs={'class': 'form-control'}),
            'leave_type': forms.Select(attrs={'class': 'form-control'}),
            'start_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'end_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'days': forms.NumberInput(attrs={'class': 'form-control'}),
            'reason': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': ' '}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['reason'].required = False

    def clean(self):
        """HR-EC-10: the form accepted ``end < start`` and ``days = 0``.

        `LeaveSerializer.validate` already refused both, so the two surfaces
        disagreed about what a leave request even is. The serializer is the
        source of truth here — it was the only one stating the rules — and the
        messages are kept identical so the web and API say the same thing.
        """
        cleaned = super().clean()
        start = cleaned.get('start_date')
        end = cleaned.get('end_date')
        days = cleaned.get('days')
        if start and end and end < start:
            self.add_error('end_date', 'End date cannot be before the start date.')
        if days is not None and days <= 0:
            self.add_error('days', 'Leave days must be greater than 0.')
        return cleaned


class EmployeeProfileForm(forms.Form):
    """Create an ERP login linked to an existing Employee."""

    employee = forms.ModelChoiceField(
        queryset=Employee.objects.filter(status='active').exclude(user__isnull=False),
        label='Employee',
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
        if email and User.objects.filter(email=email).exists():
            raise ValidationError('Email is already in use')
        return email

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get('password')
        confirm = cleaned.get('confirm_password')
        if password and confirm and password != confirm:
            self.add_error('confirm_password', ValidationError('Passwords do not match'))
        return cleaned

    def save(self):
        employee = self.cleaned_data['employee']
        user = User(username=self.cleaned_data['username'], email=self.cleaned_data['email'])
        user.set_password(self.cleaned_data['password'])
        user.save()
        # Give the employee a staff-level ERP profile so they land on the
        # ERP dashboard (their own Leave portal) after logging in.
        UserProfile.objects.create(user=user, role='staff')
        employee.user = user
        employee.save(update_fields=['user'])
        return user


class AttendanceImportForm(forms.Form):
    """Upload a CSV or Excel attendance sheet.

    Mirrors `properties.forms.PlotImportForm`, including its 0-byte and 5 MB
    guards — a 0-byte upload would otherwise fail later with an opaque
    "no header row" error.
    """

    file = forms.FileField(
        label='CSV or Excel file',
        widget=forms.ClearableFileInput(
            attrs={'class': 'form-control', 'accept': '.csv,.xlsx'}),
        validators=[FileExtensionValidator(['csv', 'xlsx'])],
        help_text='Download the template below to see the expected columns. '
                  'Excel workbooks (.xlsx) are read from their first sheet.',
    )
    default_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
        label='Default date',
        help_text='Used for any row whose date cell is blank — handy when the '
                  'sheet covers a single day.',
    )

    def clean_file(self):
        upload = self.cleaned_data['file']
        if upload.size == 0:
            raise forms.ValidationError('The uploaded file appears to be empty.')
        if upload.size > 5 * 1024 * 1024:
            raise forms.ValidationError('The file is larger than 5 MB. Split it up.')
        return upload


class EmployeePhotoForm(forms.ModelForm):
    """Just the photo.

    Deliberately its own form rather than widening an existing one. The
    self-service `/profile/` page is `theme`-only because binding a broader
    form there let a user set their own `role` — the escalation documented in
    `core.views.profile_view`. A one-field ModelForm bound to an existing
    Employee cannot reach anything else.
    """
    class Meta:
        model = Employee
        fields = ['photo']
        widgets = {
            # See the note on EmployeeForm: a protected file has no public URL
            # for the clearable widget to link to.
            'photo': forms.FileInput(attrs={
                'class': 'form-control', 'accept': 'image/*'}),
        }

    remove = forms.BooleanField(
        required=False, label='Remove my photo',
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )

    def save(self, commit=True):
        employee = super().save(commit=False)
        if self.cleaned_data.get('remove'):
            employee.photo.delete(save=False)
            employee.photo = None
        if commit:
            employee.save()
        return employee

    def clean_photo(self):
        photo = self.cleaned_data.get('photo')
        # A falsy value is "unchanged" or "cleared"; neither needs checking.
        # `size` is absent on an already-stored file, hence the getattr.
        size = getattr(photo, 'size', None) if photo else None
        if size and size > EMPLOYEE_PHOTO_MAX_BYTES:
            limit = EMPLOYEE_PHOTO_MAX_BYTES // (1024 * 1024)
            raise ValidationError(f'The image is larger than {limit} MB.')
        return photo
