"""Forms of the factor area; the services check the values, the forms only render them."""

from __future__ import annotations

from django import forms


class ImportForm(forms.Form):
    use_required_attribute = False
    file = forms.FileField(
        label="Faktor-CSV",
        required=False,
        widget=forms.ClearableFileInput(attrs={"autofocus": True, "accept": ".csv,text/csv"}),
    )
    factor_set_id = forms.CharField(
        label="Faktorsatz-Entwurf aus dieser Datei anlegen, Kennung",
        required=False,
        help_text="Leer lassen, wenn kein Entwurf entstehen soll. Beispiel: TEST-2026",
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )
