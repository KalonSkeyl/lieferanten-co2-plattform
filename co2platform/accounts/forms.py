"""Forms of the accounts pages (07 2.6): no browser validation, texts come from the server."""

from __future__ import annotations

from typing import Any

from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from co2platform.accounts.models import Organization, User
from co2platform.platform import limits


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


ROLE_CHOICES = [("supplier_admin", "Administrator"), ("supplier_member", "Mitglied")]
BREACHED = "Dieses Passwort ist aus Datenlecks bekannt. Wählen Sie ein anderes."


class OrganizationForm(forms.Form):
    use_required_attribute = False
    name = forms.CharField(
        label="Name",
        required=False,
        widget=forms.TextInput(attrs={"autofocus": True, "autocomplete": "organization"}),
    )


class InviteForm(forms.Form):
    """The service checks the values; the form only renders them (role fixed under FIRST)."""

    use_required_attribute = False
    email = forms.CharField(
        label="E-Mail-Adresse",
        required=False,
        widget=forms.EmailInput(attrs={"autofocus": True, "autocomplete": "off"}),
    )

    def __init__(self, *args: Any, admin_required: bool, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        choices = ROLE_CHOICES[:1] if admin_required else ROLE_CHOICES
        self.fields["role"] = forms.CharField(
            label="Rolle", required=False, widget=forms.Select(choices=choices)
        )


class SetupForm(forms.Form):
    """Name and password of 03 D.2 Nr. 3, 4; length in code points, no composition rules."""

    use_required_attribute = False
    display_name = forms.CharField(
        label="Ihr Name",
        required=False,
        widget=forms.TextInput(attrs={"autofocus": True, "autocomplete": "name"}),
    )
    password = forms.CharField(
        label="Passwort",
        required=False,
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def __init__(self, *args: Any, email: str, org_name: str, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.email = email
        self.org_name = org_name

    def clean_display_name(self) -> str:
        value = " ".join(str(self.cleaned_data["display_name"]).split())
        if not value:
            raise ValidationError("Geben Sie Ihren Namen ein.")
        if len(value) > limits.DISPLAY_NAME_MAX:
            raise ValidationError(f"Höchstens {limits.DISPLAY_NAME_MAX} Zeichen.")
        return value

    def clean_password(self) -> str:
        probe = password_probe(
            email=self.email,
            display_name=str(self.data.get("display_name", "")),
            org_name=self.org_name,
        )
        return check_new_password(str(self.cleaned_data["password"]), probe)


def password_probe(*, email: str, display_name: str, org_name: str) -> User:
    """An unsaved user with the attributes the validators compare (address, name, organization)."""
    return User(email=email, display_name=display_name, org=Organization(name=org_name))


def check_new_password(value: str, probe: User) -> str:
    """Rules of 03 D.2 Nr. 4 for every new password (setup, reset, change): length in code
    points, not the address, then the validators of AUTH_PASSWORD_VALIDATORS."""
    if len(value) < limits.PASSWORD_MIN_LENGTH:
        raise ValidationError(
            f"Das Passwort hat {len(value)} Zeichen; nötig sind mindestens"
            f" {limits.PASSWORD_MIN_LENGTH}."
        )
    if len(value) > limits.PASSWORD_MAX_LENGTH:
        raise ValidationError(f"Höchstens {limits.PASSWORD_MAX_LENGTH} Zeichen.")
    if value.casefold() == probe.email.casefold():
        raise ValidationError("Das Passwort darf nicht Ihre E-Mail-Adresse sein.")
    try:
        validate_password(value, user=probe)
    except ValidationError as error:
        if any(item.code == "password_too_common" for item in error.error_list):
            raise ValidationError(BREACHED) from error
        raise
    return value


class PasswordResetRequestForm(forms.Form):
    """03 D.5 Nr. 1: only the address; the answer is the same for every address."""

    use_required_attribute = False
    email = forms.CharField(
        label="E-Mail-Adresse",
        required=False,
        widget=forms.EmailInput(attrs={"autofocus": True, "autocomplete": "username"}),
    )


class NewPasswordForm(forms.Form):
    """03 D.5 Nr. 5: the password field of D.2 with the same rules."""

    use_required_attribute = False
    password = forms.CharField(
        label="Neues Passwort",
        required=False,
        strip=False,
        widget=forms.PasswordInput(attrs={"autofocus": True, "autocomplete": "new-password"}),
    )

    def __init__(self, *args: Any, probe: User, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.probe = probe

    def clean_password(self) -> str:
        return check_new_password(str(self.cleaned_data["password"]), self.probe)


class ChangePasswordForm(NewPasswordForm):
    """03 D.5 Nr. 5, profile: the current password, then the new one with the rules of D.2."""

    current_password = forms.CharField(
        label="Aktuelles Passwort",
        required=False,
        strip=False,
        widget=forms.PasswordInput(attrs={"autofocus": True, "autocomplete": "current-password"}),
    )
    field_order = ("current_password", "password")

    def __init__(self, *args: Any, probe: User, **kwargs: Any) -> None:
        super().__init__(*args, probe=probe, **kwargs)
        self.fields["password"].widget.attrs.pop("autofocus", None)


class StatusChangeForm(forms.Form):
    """Confirmation of 03 M.1 and M.2: the status the page showed (GR-06 Stufe S) and, for locking
    and deactivating, the reason from the fixed list (FL-01, F02-06; no free text, 02 PF-08)."""

    use_required_attribute = False
    seen_status = forms.CharField(required=False, widget=forms.HiddenInput)

    def __init__(self, *args: Any, reasons: dict[str, str] | None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if reasons is not None:
            choices = [("", "Bitte wählen"), *reasons.items()]
            self.fields["reason"] = forms.CharField(
                label="Grund", required=False, widget=forms.Select(choices=choices)
            )


class SettingsForm(forms.Form):
    """Company data of 03 PR-A (E1); help texts verbatim from the form table."""

    use_required_attribute = False
    version = forms.CharField(required=False, widget=forms.HiddenInput)
    company_name = forms.CharField(
        label="Firmenname",
        required=False,
        help_text=(
            "Name Ihres Unternehmens, wie er im PACT-Export und in E-Mails an Lieferanten"
            " erscheint."
        ),
        widget=forms.TextInput(attrs={"autofocus": True, "autocomplete": "organization"}),
    )
    company_ids = forms.CharField(
        label="Unternehmenskennungen",
        required=False,
        help_text=(
            "Kennungen Ihres Unternehmens als URN, eine je Zeile. Fragen Sie Ihren Kunden,"
            " welche Form er erwartet."
        ),
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    company_domain = forms.CharField(
        label="Internetdomäne",
        required=False,
        help_text=(
            "Ihre Domäne; sie bildet die Produktkennung im Export:"
            " urn:pact:{Domäne}:supplier-id:{Produktnummer}."
        ),
    )
    default_country = forms.CharField(
        label="Land der eigenen Fertigung",
        required=False,
        help_text="Gilt für Produkte ohne eigenes Land und für Teile ohne Lieferanten.",
    )
    contact_email = forms.CharField(
        label="Kontaktadresse für Lieferanten",
        required=False,
        help_text=(
            "Erscheint in Einladungen und Hinweisseiten. Verwenden Sie ein Funktionspostfach,"
            " keine persönliche Adresse."
        ),
        widget=forms.EmailInput(attrs={"autocomplete": "off"}),
    )
    privacy_url = forms.CharField(
        label="Link zu den Datenschutzhinweisen",
        required=False,
        help_text=(
            "Seite mit Ihren Datenschutzhinweisen für Lieferanten; der Link steht in jeder"
            " E-Mail und vor jeder ersten Eingabe."
        ),
    )
    commitments = forms.CharField(
        label="Pflichttext der Zusagen",
        required=False,
        help_text=(
            "Lieferanten sehen diesen Text vor ihrer ersten Eingabe. Er nennt Zweck, Weitergabe,"
            " wer die Rohdaten sieht, Aufbewahrung und die Nutzungsbedingungen."
        ),
        widget=forms.Textarea(attrs={"rows": 12}),
    )
    confirm_commitments = forms.BooleanField(
        label="Ich bestätige den Pflichttext der Zusagen.", required=False
    )
    contact_label = forms.CharField(
        label="Bezeichnung der Kontaktstelle",
        required=False,
        help_text="Wird Lieferanten als Absender und Ansprechstelle gezeigt.",
    )
    top_supplier_n = forms.CharField(
        label="Anzahl Top-Lieferanten",
        required=False,
        help_text=(
            "Wie viele Lieferanten die Zielverfolgung als wichtigste ausweist (Exposé: 20)."
        ),
    )
    deviation_threshold_percent = forms.CharField(
        label="Abweichungsschwelle Prüfung",
        required=False,
        help_text=(
            "Ab dieser Abweichung zum Vorjahr oder zum Durchschnittswert wird eine Einreichung"
            " in der Prüfliste markiert."
        ),
    )
    request_due_days_default = forms.CharField(
        label="Standardfrist Datenanfrage",
        required=False,
        help_text="Vorschlag für die Frist neuer Datenanfragen in Tagen.",
    )
    hotspot_n = forms.CharField(
        label="Anzahl Hotspots",
        required=False,
        help_text=(
            "Wie viele größte Beiträge die Hotspot-Ansicht einzeln zeigt; der Rest erscheint"
            " als eine Zeile \u201aÜbrige'."
        ),
    )
