"""Forms of the supplier area; the services check the values, the forms only render them."""

from __future__ import annotations

from django import forms


class ProductRequestForm(forms.Form):
    """03 C.4 Nr. 2: data year, due date and message apply to every request."""

    use_required_attribute = False
    data_year = forms.CharField(
        label="Datenjahr",
        required=False,
        widget=forms.TextInput(attrs={"inputmode": "numeric", "autofocus": True}),
    )
    due_date = forms.CharField(label="Frist (TT.MM.JJJJ)", required=False)
    message = forms.CharField(
        label="Nachricht an die Lieferanten",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
