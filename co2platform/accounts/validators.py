"""Third password validator of 08 M08-01 (Q-38, ASVS 6.1.2, 6.2.11): the documented list of
context words. Words: the company name of the operator, the product name
"Lieferanten-CO2-Plattform", "co2p", the name of the user's own organization and the domain of
the address. Word and password are compared in lower case without hyphens and white space, so
"Lieferanten-CO2-Plattform", "lieferantenco2plattform" and "Lieferanten CO2 Plattform" match
alike; a password that contains a word is refused. Words shorter than CONTEXT_WORD_MIN after
that are left out, so a short organization name does not forbid every password with its letters.
"""

from __future__ import annotations

import re
from typing import Final

from django.core.exceptions import ValidationError

from co2platform.accounts.models import User
from co2platform.accounts.selectors import operator_company_name

PRODUCT_WORDS: Final = ("Lieferanten-CO2-Plattform", "co2p")
CONTEXT_WORD_MIN: Final = 4
CONTEXT_WORD_FOUND: Final = (
    "Das Passwort enthält einen leicht zu erratenden Namen (Plattform, Firma, Organisation oder"
    " Domain). Wählen Sie ein anderes."
)
_SEPARATORS: Final = re.compile(r"[\s-]+")


def compact(value: str) -> str:
    return _SEPARATORS.sub("", value.casefold())


def context_words(user: User | None) -> frozenset[str]:
    names = [operator_company_name(), *PRODUCT_WORDS]
    if user is not None:
        names.append(user.email.rpartition("@")[2])
        if user.org_id is not None:
            names.append(user.org.name)
    return frozenset(word for word in map(compact, names) if len(word) >= CONTEXT_WORD_MIN)


class ContextWordsValidator:
    def validate(self, password: str, user: User | None = None) -> None:
        candidate = compact(password)
        if any(word in candidate for word in context_words(user)):
            raise ValidationError(CONTEXT_WORD_FOUND, code="password_context_word")

    def get_help_text(self) -> str:
        return "Kein Name der Plattform, der Firma, der Organisation oder der Domain."
