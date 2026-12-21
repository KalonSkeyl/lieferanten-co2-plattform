"""Domain errors of 06 9.6: status, title and text of the answer; the middleware renders them."""

from __future__ import annotations

from collections.abc import Mapping
from typing import ClassVar, Final

from django.db import OperationalError

TEXTS: Final[Mapping[str, str]] = {
    "E_BAD_REQUEST": "Die Anfrage war fehlerhaft.",
    "E_FORBIDDEN": "Für diese Aktion fehlt Ihnen die Berechtigung.",
    "E_NOT_FOUND": "Diese Seite gibt es nicht oder Sie haben keinen Zugriff darauf.",
    "E_CONFLICT": "Die Aktion ist gerade nicht möglich. Laden Sie die Seite neu.",
    "E_INVALID": "Bitte prüfen Sie Ihre Eingaben.",
    "E_TIMEOUT": "Die Anfrage hat zu lange gedauert. Versuchen Sie es in einer Minute erneut.",
    "E_UNAVAILABLE": "Die Plattform ist gerade nicht erreichbar. Versuchen Sie es später erneut.",
    "E_SERVER": "Ein Fehler ist aufgetreten. Versuchen Sie es später erneut.",
    "E_SETUP_INCOMPLETE": (
        "Einrichtung unvollständig: Einladungen an Lieferanten, Rechenhilfe und Berechnungen"
        " sind gesperrt, bis Unternehmensdaten und ein aktiver Faktorsatz vorliegen."
    ),
    "CALC_RUNNING": (
        "Gerade läuft eine Berechnung oder ein Speichervorgang. Versuchen Sie es in einigen"
        " Sekunden erneut."
    ),
    "RUN_ENGINE_CHANGED": (
        "Diese Berechnung stammt von einer älteren Version der Rechenregeln und kann nicht mehr"
        " nachgerechnet werden. Berechnen Sie das Produkt neu."
    ),
    "E_IMPORT_RUNNING": (
        "Gerade wird eine andere Datei dieser Art geprüft oder übernommen. Versuchen Sie es in"
        " einer Minute erneut."
    ),
}
# SQLSTATE of statement_timeout (query_canceled) and lock_timeout (lock_not_available).
TIMEOUT_STATES: Final = frozenset({"57014", "55P03"})


class DomainError(Exception):
    """An expected refusal; `text` is shown to the user, `code` goes to tests and logs."""

    status: ClassVar[int] = 400
    title: ClassVar[str] = "Fehlerhafte Anfrage"
    default_code: ClassVar[str] = "E_BAD_REQUEST"

    def __init__(self, code: str | None = None, *, text: str | None = None) -> None:
        self.code = code or self.default_code
        super().__init__(self.code)
        self.text = text or TEXTS.get(self.code, TEXTS[self.default_code])


class Forbidden(DomainError):
    status = 403
    title = "Keine Berechtigung"
    default_code = "E_FORBIDDEN"


class NotFound(DomainError):
    status = 404
    title = "Nicht gefunden"
    default_code = "E_NOT_FOUND"


class Conflict(DomainError):
    """409 with a code of 03 (06 9.6)."""

    status = 409
    title = "Nicht möglich"
    default_code = "E_CONFLICT"


class ValidationFailed(DomainError):
    """422 with one text per field; views put the texts on their form."""

    status = 422
    title = "Eingaben prüfen"
    default_code = "E_INVALID"

    def __init__(self, violations: Mapping[str, str]) -> None:
        super().__init__(text=" ".join(violations.values()))
        self.violations = dict(violations)


class TimedOut(DomainError):
    status = 503
    title = "Zeitüberschreitung"
    default_code = "E_TIMEOUT"


class Unavailable(DomainError):
    status = 503
    title = "Nicht erreichbar"
    default_code = "E_UNAVAILABLE"


class ServerError(DomainError):
    status = 500
    title = "Fehler"
    default_code = "E_SERVER"


def from_db_error(error: BaseException) -> DomainError | None:
    """A timeout of the database becomes TimedOut (503); every other error stays a 500."""
    state = getattr(error.__cause__, "sqlstate", None)
    if isinstance(error, OperationalError) and state in TIMEOUT_STATES:
        return TimedOut()
    return None
