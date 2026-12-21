"""Forms of the supplier area; the services check the values, the forms only render them."""

from __future__ import annotations

from typing import Any

from django import forms

from co2platform.calc.allocation import AllocationKey
from co2platform.suppliers.fields import KEY_UNITS, KEYS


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

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        sent = self.data.get("allocation_key") if self.is_bound else None
        key = sent or self.initial.get("allocation_key") or AllocationKey.MASS.value
        unit = KEY_UNITS.get(str(key), KEY_UNITS[AllocationKey.MASS.value])
        self.fields["total_output"].label = f"Gesamte Produktionsmenge im Jahr in {unit}"
        self.fields["total_output"].help_text = (
            "Einheit je Verteilungsschlüssel: kg bei Gewicht, Stück bei Stückzahl,"
            " Maschinenstunden bei Maschinenstunden."
        )

    def focus(self) -> None:
        """Exactly one autofocus (07 2.2): the first field with an error, else the first."""
        names = [name for name in self.fields if name in self.errors] or ["site_ref"]
        for name, field in self.fields.items():
            field.widget.attrs.pop("autofocus", None)
            if name == names[0]:
                field.widget.attrs["autofocus"] = True


class SupplierImportForm(forms.Form):
    """03 F.3: one CSV file of the template "Rechenhilfe". A present file of 0 bytes is the
    check's CSV_EMPTY (P06b rule 7), so the field must not refuse it."""

    use_required_attribute = False
    file = forms.FileField(
        label="Datei (CSV der Vorlage \u201eRechenhilfe\u201c)",
        required=False,
        allow_empty_file=True,
        widget=forms.ClearableFileInput(attrs={"accept": ".csv,text/csv", "autofocus": True}),
    )
