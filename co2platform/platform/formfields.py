"""Form helper of 07 2.6: the texts of a ValidationFailed go onto their fields."""

from __future__ import annotations

from django import forms

from co2platform.platform.errors import ValidationFailed


def add_violations(form: forms.Form, error: ValidationFailed) -> None:
    for field, text in error.violations.items():
        form.add_error(field if field in form.fields else None, text)
