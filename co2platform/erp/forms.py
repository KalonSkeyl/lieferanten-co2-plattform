"""Forms of the ERP area; the services check the values, the forms only render them."""

from __future__ import annotations

from django import forms

CSV_INPUT = {"accept": ".csv,text/csv"}


class ErpImportForm(forms.Form):
    use_required_attribute = False
    parts = forms.FileField(
        label="Teilestamm (parts.csv)",
        required=False,
        widget=forms.ClearableFileInput(attrs={**CSV_INPUT, "autofocus": True}),
    )
    bom = forms.FileField(
        label="Stückliste (bom.csv)",
        required=False,
        widget=forms.ClearableFileInput(attrs=CSV_INPUT),
    )


class InvitationImportForm(forms.Form):
    use_required_attribute = False
    file = forms.FileField(
        label="Datei (CSV mit ERP-Lieferantennummer und E-Mail-Adresse)",
        required=False,
        widget=forms.ClearableFileInput(attrs={**CSV_INPUT, "autofocus": True}),
    )
