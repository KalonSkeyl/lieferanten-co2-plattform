"""Operator setup of 06 5.3 (03 PR-A, 02 SETUP): configuration with operator data (E1), setup
steps and the setup time, set exactly once under the row lock of the operator organization."""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from django.db.models.functions import Now
from django.utils import timezone

from co2platform.accounts.models import Configuration, OperatorPublic, Organization, SetupStep
from co2platform.accounts.policy import authorize, can
from co2platform.accounts.selectors import setup_complete
from co2platform.accounts.services import TEXTS as ACCOUNT_TEXTS
from co2platform.accounts.services import clean_email
from co2platform.audit import api as audit
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.csvio import has_control_character
from co2platform.platform.errors import Conflict, ValidationFailed
from co2platform.platform.locks import lock_rows

COMMITMENTS_TEMPLATE: Final = (
    "Zusagen zu Ihren Angaben\n\n"
    "1. Zweck: Wir verwenden Ihre Angaben ausschließlich, um den CO2-Fußabdruck unserer Produkte"
    " zu berechnen und darüber zu berichten.\n"
    "2. Keine Weitergabe: Wir geben Ihre Einzelangaben nicht an Dritte weiter, auch nicht an"
    " Berater, Prüfer oder Konzerngesellschaften. Nach außen gehen sie nur verrechnet im Wert"
    " eines Produkts.\n"
    "3. Wer die Rohdaten sieht: Bei uns sehen Ihre Rohdaten nur die Nutzer der Plattform, die"
    " für die CO2-Berechnung zuständig sind.\n"
    "4. Aufbewahrung: Ihre Angaben bleiben gespeichert, solange die Berechnungen aufbewahrt"
    " werden, in die sie eingegangen sind; Entwürfe und nicht verwendete Fassungen werden nach"
    " Ende der Zusammenarbeit gelöscht.\n"
    "5. Dauer: Diese Zusagen gelten, solange wir Daten von Ihnen aufbewahren, auch nach Ende der"
    " Zusammenarbeit.\n"
    "6. Ergänzend gelten die Nutzungsbedingungen der Plattform."
)
LABELS: Final = {
    "company_name": "Firmenname",
    "company_ids": "Unternehmenskennungen",
    "company_domain": "Internetdomäne",
    "default_country": "Land der eigenen Fertigung",
    "contact_email": "Kontaktadresse für Lieferanten",
    "privacy_url": "Link zu den Datenschutzhinweisen",
    "commitments": "Pflichttext der Zusagen",
    "contact_label": "Bezeichnung der Kontaktstelle",
    "top_supplier_n": "Anzahl Top-Lieferanten",
    "deviation_threshold_percent": "Abweichungsschwelle Prüfung",
    "request_due_days_default": "Standardfrist Datenanfrage",
    "hotspot_n": "Anzahl Hotspots",
}
RANGES: Final = {
    "top_supplier_n": (1, 150),
    "deviation_threshold_percent": (1, 100),
    "request_due_days_default": (7, 365),
    "hotspot_n": (1, 50),
}
TEXTS: Final = {
    "VAL_REQUIRED": "Füllen Sie \u201a{label}' aus.",
    "VAL_TEXT_LENGTH": "Geben Sie zwischen {min} und {max} Zeichen ein.",
    "VAL_TEXT_CONTROL_CHAR": "Unzulässiges Steuerzeichen im Text.",
    "VAL_RANGE": "Der Wert muss zwischen {min} und {max} liegen.",
    "VAL_DOMAIN": "Nur Kleinbuchstaben, Ziffern, Bindestriche und Punkte erlaubt.",
    "VAL_URN": "Jede Kennung muss mit urn: beginnen.",
    "VAL_URN_FORM": "Eine Kennung hat 5 bis 200 Zeichen ohne Leerzeichen.",
    "VAL_URN_COUNT": "Höchstens 5 Kennungen.",
    "VAL_URN_DUPLICATE": "Jede Kennung nur einmal.",
    "VAL_COUNTRY": "Geben Sie den Ländercode mit zwei Großbuchstaben an, zum Beispiel DE.",
    "VAL_PRIVACY_URL": (
        "Der Link beginnt mit https://, hat 12 bis 500 Zeichen und keine Leerzeichen."
    ),
    "VAL_CONFIRM": "Setzen Sie das Kästchen \u201aIch bestätige den Pflichttext der Zusagen'.",
    "E_CONCURRENT_UPDATE": (
        "Dieser Datensatz wurde inzwischen von {name} am {time} geändert. Ihre Eingaben auf"
        " dieser Seite sind unten noch sichtbar; laden Sie die aktuelle Fassung und übertragen"
        " Sie Ihre Änderungen."
    ),
}
DOMAIN: Final = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
URN: Final = re.compile(r"^urn:\S{1,196}$")
COUNTRY: Final = re.compile(r"^[A-Z]{2}$")
PRIVACY_URL: Final = re.compile(r"^https://\S{4,492}$")
STEPS: Final = ("E1", "E2")


@dataclass(frozen=True, slots=True)
class Checklist:
    company_data: bool
    factor_set: bool
    complete: bool


def current_config() -> Configuration | None:
    return Configuration.objects.order_by("-version").first()


@dataclass(frozen=True, slots=True, kw_only=True)
class CompanyData:
    """The company data a PACT file names (05 13.2, 13.3) from one configuration version."""

    configuration_id: uuid.UUID
    company_name: str
    company_ids: tuple[str, ...]
    company_domain: str
    default_country: str
    secondary_sources_checked: bool


def company_data_at(cutoff: datetime) -> CompanyData | None:
    """The configuration version valid at a cutoff (05 2.13, 13.2): the highest version recorded
    until then; None before the first version or for a deleted one. Inside acting_as."""
    config = Configuration.objects.filter(recorded_at__lte=cutoff).order_by("-version").first()
    if config is None or config.deleted:
        return None
    return CompanyData(
        configuration_id=config.pk,
        company_name=config.company_name,
        company_ids=tuple(config.company_ids),
        company_domain=config.company_domain,
        default_country=config.default_country,
        secondary_sources_checked=config.secondary_sources_checked,
    )


def default_country() -> str:
    """Country of own production (03 PR-A); the column default DE before the first version."""
    config = current_config()
    return "DE" if config is None else config.default_country


def _required(name: str) -> str:
    return TEXTS["VAL_REQUIRED"].format(label=LABELS[name])


def _text(values: Mapping[str, str], name: str, low: int, high: int, errors: dict[str, str]) -> str:
    value = values.get(name, "").strip()
    if not value:
        errors[name] = _required(name)
    elif not low <= len(value) <= high:
        errors[name] = TEXTS["VAL_TEXT_LENGTH"].format(min=low, max=high)
    elif has_control_character(value):
        errors[name] = TEXTS["VAL_TEXT_CONTROL_CHAR"]
    return value


def _ids(raw: str, errors: dict[str, str]) -> list[str]:
    ids = [line.strip() for line in raw.splitlines() if line.strip()]
    if not ids:
        errors["company_ids"] = _required("company_ids")
    elif len(ids) > 5:
        errors["company_ids"] = TEXTS["VAL_URN_COUNT"]
    elif any(has_control_character(i) for i in ids):
        errors["company_ids"] = TEXTS["VAL_TEXT_CONTROL_CHAR"]
    elif not all(i.startswith("urn:") for i in ids):
        errors["company_ids"] = TEXTS["VAL_URN"]
    elif not all(URN.match(i) and len(i) >= 5 for i in ids):
        errors["company_ids"] = TEXTS["VAL_URN_FORM"]
    elif len(set(ids)) != len(ids):
        errors["company_ids"] = TEXTS["VAL_URN_DUPLICATE"]
    return ids


def _number(values: Mapping[str, str], name: str, errors: dict[str, str]) -> int:
    low, high = RANGES[name]
    raw = values.get(name, "").strip()
    if not raw:
        errors[name] = _required(name)
        return 0
    if not raw.isdecimal() or not low <= int(raw) <= high:
        errors[name] = TEXTS["VAL_RANGE"].format(min=low, max=high)
        return 0
    return int(raw)


def _optional(value: str, name: str, locked: bool, errors: dict[str, str]) -> str | None:
    if not value:
        if locked:
            errors[name] = _required(name)
        return None
    return value


def clean_config(values: Mapping[str, str], *, previous: Configuration | None) -> dict[str, object]:
    """Field checks of 03 PR-A (GR-01 order per field); 422 with every violation at once.

    privacy_url and the commitments may stay empty until the first confirmation; afterwards they
    cannot be emptied (RZ-93, AK-737). A changed text needs the checkbox again (AK-738).
    """
    errors: dict[str, str] = {}
    locked = previous is not None and previous.commitments_confirmed_at is not None
    clean: dict[str, object] = {
        "company_name": _text(values, "company_name", 1, 200, errors),
        "company_ids": _ids(values.get("company_ids", ""), errors),
        "contact_label": _text(values, "contact_label", 1, 100, errors),
    }
    domain = values.get("company_domain", "").strip()
    if not domain:
        errors["company_domain"] = _required("company_domain")
    elif not DOMAIN.match(domain):
        errors["company_domain"] = TEXTS["VAL_DOMAIN"]
    country = values.get("default_country", "").strip()
    if not COUNTRY.match(country):
        errors["default_country"] = TEXTS["VAL_COUNTRY"]
    try:
        clean["contact_email"] = clean_email(values.get("contact_email", ""))
    except ValidationFailed:
        errors["contact_email"] = ACCOUNT_TEXTS["E_EMAIL_INVALID"]
    privacy = _optional(values.get("privacy_url", "").strip(), "privacy_url", locked, errors)
    if privacy is not None and not PRIVACY_URL.match(privacy):
        errors["privacy_url"] = TEXTS["VAL_PRIVACY_URL"]
    elif privacy is not None and has_control_character(privacy):
        errors["privacy_url"] = TEXTS["VAL_TEXT_CONTROL_CHAR"]
    text = _optional(values.get("commitments", "").strip(), "commitments", locked, errors)
    if text is not None and not 200 <= len(text) <= 4000:
        errors["commitments"] = TEXTS["VAL_TEXT_LENGTH"].format(min=200, max=4000)
    elif text is not None and has_control_character(text, allow="\t\n\r"):
        errors["commitments"] = TEXTS["VAL_TEXT_CONTROL_CHAR"]
    confirmed = values.get("confirm_commitments") == "on"
    unchanged = previous is not None and locked and previous.commitments_text == text
    if text is not None and not confirmed and not unchanged:
        errors["confirm_commitments"] = TEXTS["VAL_CONFIRM"]
    numbers = {name: _number(values, name, errors) for name in RANGES}
    if errors:
        raise ValidationFailed(errors)
    confirmed_at = previous.commitments_confirmed_at if unchanged and previous else None
    return {
        **clean,
        **numbers,
        "company_domain": domain,
        "default_country": country,
        "privacy_url": privacy,
        "commitments_text": text,
        "commitments_confirmed_at": timezone.now() if confirmed and text else confirmed_at,
    }


def _concurrent(previous: Configuration | None, seen_version: int) -> Conflict | None:
    """Change number of GR-06 Nr. 1 (AK-860): saving on an outdated page stores nothing."""
    current = 0 if previous is None else previous.version
    if seen_version == current or previous is None:
        return None
    author = previous.recorded_by
    name = author.display_name if author is not None else ""
    when = timezone.localtime(previous.recorded_at).strftime("%d.%m.%Y %H:%M")
    text = TEXTS["E_CONCURRENT_UPDATE"].format(name=name or "einem anderen Nutzer", time=when)
    return Conflict("E_CONCURRENT_UPDATE", text=text)


def _company_data_done(config: Configuration | None) -> bool:
    """E1: all fields of SETUP stored, privacy link given, commitments confirmed (02 SETUP)."""
    return bool(config and config.privacy_url and config.commitments_confirmed_at)


def _audit_values(config: Configuration | None) -> dict[str, str | int | bool | None]:
    if config is None:
        return {}
    return {
        "company_name": config.company_name,
        "company_ids": " ".join(config.company_ids),
        "company_domain": config.company_domain,
        "default_country": config.default_country,
        "contact_label": config.contact_label,
        "privacy_url": config.privacy_url,
        "commitments_text": config.commitments_text,
        "top_supplier_n": config.top_supplier_n,
        "hotspot_n": config.hotspot_n,
        "deviation_threshold_percent": config.deviation_threshold_percent,
        "request_due_days_default": config.request_due_days_default,
    }


def _operator_org(actor: Actor) -> Organization:
    """06 5.3 lock: the operator row first, so two steps set the setup time exactly once."""
    return lock_rows(Organization.objects.filter(pk=actor.org_id), no_key=True)[0]


def _record(actor: Actor, step: str, org: Organization) -> None:
    if not SetupStep.objects.filter(step=step).exists():
        SetupStep.objects.create(step=step, recorded_by_id=actor.user_id)
    done = set(SetupStep.objects.filter(step__in=STEPS).values_list("step", flat=True))
    if done != set(STEPS):
        return
    changed = Organization.objects.filter(pk=org.pk, setup_completed_at__isnull=True).update(
        setup_completed_at=Now()
    )
    if changed == 1:
        audit.record(
            action="system.setup_completed",
            object_type="organization",
            object_id=org.pk,
            actor_user_id=actor.user_id,
            actor_org_id=actor.org_id,
            new={"step": step},
        )


def record_setup_step(actor: Actor, step: str) -> None:
    """A setup step of another module (factors: E2 on activation, 06 5.3); inside its txn."""
    with acting_as(actor):
        _record(actor, step, _operator_org(actor))


def save_operator_config(actor: Actor, values: Mapping[str, str], *, seen_version: int) -> int:
    """RZ-93: new configuration version, public copy, audit config.changed, then E1."""
    authorize(actor, "RZ-93")
    with acting_as(actor):
        org = _operator_org(actor)
        previous = current_config()
        if refusal := _concurrent(previous, seen_version):
            raise refusal
        clean = clean_config(values, previous=previous)
        config = Configuration.objects.create(
            version=(previous.version if previous else 0) + 1,
            recorded_by_id=actor.user_id,
            **clean,
        )
        public = {
            "company_name": config.company_name,
            "contact_label": config.contact_label,
            "contact_email": config.contact_email,
            "privacy_url": config.privacy_url,
            "commitments_text": config.commitments_text
            if config.commitments_confirmed_at
            else None,
        }
        if not OperatorPublic.objects.update(**public):
            OperatorPublic.objects.create(**public)
        old, new = _audit_values(previous), _audit_values(config)
        changed = {key for key in new if old.get(key) != new[key]}
        confirmed = config.commitments_confirmed_at != (
            previous and previous.commitments_confirmed_at
        )
        audit.record(
            action="config.changed",
            object_type="configuration",
            object_id=config.pk,
            actor_user_id=actor.user_id,
            actor_org_id=actor.org_id,
            old={key: old[key] for key in sorted(changed) if key in old},
            new={
                **{key: new[key] for key in sorted(changed)},
                "contact_email_changed": previous is None
                or previous.contact_email != config.contact_email,
                "commitments_confirmed": bool(confirmed and config.commitments_confirmed_at),
            },
        )
        if _company_data_done(config):
            _record(actor, "E1", org)
    return config.version


def checklist(actor: Actor) -> Checklist:
    """RZ-112: tasks E1 and E2 of 03 PR-A with their state (E3, E4: Plan P06a D-list)."""
    authorize(actor, "RZ-112")
    with acting_as(actor):
        done = set(SetupStep.objects.filter(step__in=STEPS).values_list("step", flat=True))
        complete = setup_complete()
    return Checklist("E1" in done, "E2" in done, complete)


@dataclass(frozen=True, slots=True)
class SettingsPage:
    values: dict[str, str]
    version: int
    may_change: bool


def settings_page(actor: Actor) -> SettingsPage:
    """RZ-92: the stored values for the form, or the defaults of 03 PR-A before version 1."""
    authorize(actor, "RZ-92")
    with acting_as(actor):
        config = current_config()
    if config is None:
        values = {
            "default_country": "DE",
            "commitments": COMMITMENTS_TEMPLATE,
            "top_supplier_n": "20",
            "deviation_threshold_percent": "30",
            "request_due_days_default": "42",
            "hotspot_n": "5",
        }
        return SettingsPage(values, 0, can(actor, "RZ-93"))
    values = {
        "company_name": config.company_name,
        "company_ids": "\n".join(config.company_ids),
        "company_domain": config.company_domain,
        "default_country": config.default_country,
        "contact_email": config.contact_email,
        "privacy_url": config.privacy_url or "",
        "commitments": config.commitments_text or COMMITMENTS_TEMPLATE,
        "contact_label": config.contact_label,
        **{name: str(getattr(config, name)) for name in RANGES},
    }
    return SettingsPage(values, config.version, can(actor, "RZ-93"))
