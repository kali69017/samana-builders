"""A ModelForm base that starts numeric inputs empty instead of showing `0`.

Why this exists: a number input pre-filled with ``0`` puts the caret *before*
the zero, so somebody typing "5000" over it submits **50000**. On a salary
deduction, an expense, or a booking amount that is an order of magnitude, and
it looks like a correct entry. It happened during a production walkthrough on
``EmployeeSalary.amount``.

The ``0`` comes from the model, not the form: 58 numeric fields across the ERP
carry ``default=0`` so the database column can stay NOT NULL. Those defaults
are right and are left alone — this changes only what a human sees in a blank
*create* form.

Two halves, and the second is what makes it safe:

1. **Blank the initial** on an unbound form for a new object, so the box is
   empty rather than showing a zero to type over.
2. **Put the default back when the box is submitted empty.** Django's
   ``construct_instance`` skips a field only when it is *absent* from the POST
   data; an empty input is present with ``''``, which cleans to ``None`` and
   would hit a NOT NULL column. So an optional numeric left blank is restored
   to its model default before the instance is built.

Editing an existing row is untouched — the real saved value is shown, zero
included, because there a ``0`` is a fact rather than a placeholder.
"""
from decimal import Decimal

from django import forms
from django.db import models

#: Model field types whose empty input would otherwise read as a stray zero.
NUMERIC_FIELDS = (
    models.DecimalField,
    models.FloatField,
    models.IntegerField,      # covers Positive/Big/Small subclasses
)

#: Values that mean "nothing has been entered yet", whatever the column type.
ZERO_DEFAULTS = (0, 0.0, Decimal('0'), Decimal('0.00'))


def _zero_defaulted_numeric(model_field):
    """True when this model field is a number that defaults to zero."""
    if not isinstance(model_field, NUMERIC_FIELDS):
        return False
    if isinstance(model_field, models.AutoField):
        return False
    default = model_field.default
    if default is models.NOT_PROVIDED:
        return False
    if callable(default):
        return False
    # Deliberately `==` and not `is`: a DecimalField's default is
    # `Decimal('0.00')`, an IntegerField's is `0`, and both mean the same
    # "nothing entered yet" that this is looking for.
    return any(default == zero for zero in ZERO_DEFAULTS)


class BlankNumericModelForm(forms.ModelForm):
    """ModelForm whose zero-defaulted number inputs render empty on create."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._zero_default_fields = {}

        model = getattr(self._meta, 'model', None)
        if model is None:
            return

        for name in self.fields:
            try:
                model_field = model._meta.get_field(name)
            except Exception:
                continue                      # a plain form field, not a column
            if not _zero_defaulted_numeric(model_field):
                continue
            self._zero_default_fields[name] = model_field

            # Leaving it blank must stay legal. Every one of these columns is
            # `blank=False` with `default=0`, so the prefilled zero was the only
            # reason the form ever validated without the user touching it.
            # Emptying the box without this would turn charge fields, fees and
            # discounts into mandatory typing — a worse trap than the one being
            # fixed. `clean` puts the default back.
            self.fields[name].required = False

            # Editing shows the stored value — a zero there is real data.
            if self.instance and self.instance.pk:
                continue
            # Never clobber an initial the caller supplied deliberately.
            if name in (self.initial or {}):
                continue
            self.initial[name] = None
            self.fields[name].initial = None

    def clean(self):
        """Restore the model default where an optional number was left empty."""
        cleaned = super().clean()
        if not isinstance(cleaned, dict):
            return cleaned
        for name, model_field in getattr(self, '_zero_default_fields', {}).items():
            if cleaned.get(name) is not None:
                continue
            if model_field.null:
                continue                      # NULL is a legitimate value here
            cleaned[name] = model_field.default
            # `_post_clean` builds the instance from cleaned_data, but the
            # field has already been written to the instance as None by then on
            # some paths, so set it directly as well.
            if self.instance is not None:
                setattr(self.instance, name, model_field.default)
        return cleaned
