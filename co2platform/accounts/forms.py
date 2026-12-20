"""Forms of the accounts pages (07 2.6): no browser validation, texts come from the server."""

from __future__ import annotations

from django import forms


class LoginForm(forms.Form):
    use_required_attribute = False
    email = forms.CharField(
        label="E-Mail-Adresse",
        required=False,
        widget=forms.EmailInput(attrs={"autocomplete": "username", "autofocus": True}),
    )
    password = forms.CharField(
        label="Passwort",
        required=False,
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )
