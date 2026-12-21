"""Forms of the supplier area; the services check the values, the forms only render them."""

from __future__ import annotations

from django import forms

from co2platform.suppliers.fields import KEYS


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


class SiteYearForm(forms.Form):
    """03 E.2 with finished site values (S2 `site_values`), S4 and no green power (P07a D4)."""

    use_required_attribute = False
    site_ref = forms.CharField(label="Standort", required=False)
    country = forms.CharField(
        label="Land des Standorts (zwei Buchstaben, etwa DE)",
        required=False,
        widget=forms.TextInput(attrs={"maxlength": 2}),
    )
    site_scope1 = forms.CharField(
        label="Scope 1 des Standorts in kg CO2e",
        required=False,
        widget=forms.TextInput(attrs={"inputmode": "decimal"}),
    )
    site_scope2_location = forms.CharField(
        label="Scope 2 des Standorts (standortbezogen) in kg CO2e",
        required=False,
        widget=forms.TextInput(attrs={"inputmode": "decimal"}),
    )
    allocation_key = forms.ChoiceField(
        label="Verteilungsschlüssel", required=False, choices=list(KEYS.items())
    )
    total_output = forms.CharField(
        label="Gesamte Produktionsmenge im Jahr",
        required=False,
        widget=forms.TextInput(attrs={"inputmode": "decimal"}),
    )
    scrap_allowance_percent = forms.CharField(
        label="Verschnittzuschlag in %",
        required=False,
        widget=forms.TextInput(attrs={"inputmode": "decimal"}),
    )
    lock_version = forms.CharField(required=False, widget=forms.HiddenInput)

    def focus(self) -> None:
        """Exactly one autofocus (07 2.2): the first field with an error, else the first."""
        names = [name for name in self.fields if name in self.errors] or ["site_ref"]
        for name, field in self.fields.items():
            field.widget.attrs.pop("autofocus", None)
            if name == names[0]:
                field.widget.attrs["autofocus"] = True
