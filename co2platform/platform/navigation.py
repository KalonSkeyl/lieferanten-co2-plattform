"""Main navigation of the page frame (07 5.1, 6.2): entries per organization kind and role.

The navigation only mirrors the access rules: every entry names a URL that the policy of its
module opens for the listed roles (02 7, accounts/matrix.toml), and the policy stays the only
authority. Targets are URL names resolved with reverse(), so this module imports no domain
module (contract module-layers: platform is the lowest layer above calc). The current entry
follows the longest path prefix of the request; no database access.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

from django.urls import reverse

from co2platform.platform.access import Actor, OrgKind, Role

Current = Literal["page", "true", ""]

OPERATORS: Final = frozenset({Role.OPERATOR_ADMIN, Role.OPERATOR_MEMBER})
OPERATOR_ADMIN: Final = frozenset({Role.OPERATOR_ADMIN})
SUPPLIERS: Final = frozenset({Role.SUPPLIER_ADMIN, Role.SUPPLIER_MEMBER})

KIND_LABELS: Final = {OrgKind.OPERATOR: "Betreiber", OrgKind.SUPPLIER: "Lieferant"}
ROLE_LABELS: Final = {
    Role.OPERATOR_ADMIN: "Administrator",
    Role.OPERATOR_MEMBER: "Mitglied",
    Role.SUPPLIER_ADMIN: "Administrator",
    Role.SUPPLIER_MEMBER: "Mitglied",
}


@dataclass(frozen=True, slots=True)
class Entry:
    """One target: label, URL name, the roles it is shown to and the paths it stands for.

    `prefixes` are extra path prefixes of the section besides the URL itself; `exact` limits the
    match to the URL (the supplier start page would else swallow every /supplier/ path).
    `tabs` are the pages of the section, shown as tabs on these pages instead of in the menu.
    """

    label: str
    url_name: str
    roles: frozenset[Role]
    prefixes: tuple[str, ...] = ()
    exact: bool = False
    tabs: tuple[Entry, ...] = ()


@dataclass(frozen=True, slots=True)
class Group:
    title: str
    entries: tuple[Entry, ...]


@dataclass(frozen=True, slots=True)
class Link:
    label: str
    url: str
    current: Current


@dataclass(frozen=True, slots=True)
class LinkGroup:
    title: str
    links: tuple[Link, ...]


@dataclass(frozen=True, slots=True)
class Navigation:
    """What the frame renders: the groups of the menu, the tabs of the current section, the
    account line and the target of the site name."""

    kind: str
    groups: tuple[LinkGroup, ...]
    tabs: tuple[Link, ...]
    tabs_label: str
    home_url: str
    account_label: str


OPERATOR_MENU: Final = (
    Group("", (Entry("Übersicht", "reporting:dashboard", OPERATORS),)),
    Group(
        "Daten",
        (
            Entry(
                "Lieferanten",
                "accounts:organization-list",
                OPERATORS,
                prefixes=("/operator/invitations/",),
                tabs=(
                    Entry(
                        "Alle Lieferanten",
                        "accounts:organization-list",
                        OPERATORS,
                        prefixes=("/operator/invitations/",),
                    ),
                    Entry("Rangfolge", "suppliers:ranking", OPERATORS, exact=True),
                    Entry("Zielverfolgung", "reporting:progress", OPERATORS),
                ),
            ),
            Entry("Prüfliste", "suppliers:reviews", OPERATORS),
            Entry(
                "Produkte", "suppliers:products", OPERATORS, prefixes=("/operator/data-requests/",)
            ),
            Entry("Läufe", "runs:runs", OPERATORS),
            Entry("Bericht", "reporting:report", OPERATORS),
        ),
    ),
    Group(
        "Stammdaten",
        (
            Entry(
                "Faktoren",
                "factors:factors",
                OPERATORS,
                tabs=(
                    Entry("Faktor-Datenbank", "factors:factors", OPERATORS),
                    Entry("Faktorsätze", "factors:sets", OPERATORS),
                ),
            ),
            Entry("ERP-Import", "erp:import-upload", OPERATORS, prefixes=("/operator/erp/",)),
        ),
    ),
    Group(
        "Verwaltung",
        (
            Entry("Einstellungen", "accounts:settings", OPERATORS),
            Entry("Nutzer", "accounts:operator-users", OPERATOR_ADMIN),
            Entry("Einrichtung", "accounts:setup", OPERATOR_ADMIN),
        ),
    ),
)

SUPPLIER_MENU: Final = (
    Group(
        "",
        (
            Entry("Start", "accounts:supplier-home", SUPPLIERS, exact=True),
            Entry("Anfragen", "suppliers:requests", SUPPLIERS),
            Entry("Nutzer", "accounts:supplier-users", SUPPLIERS),
        ),
    ),
)


def _match(entry: Entry, path: str) -> int:
    """Length of the longest prefix of `entry` that `path` starts with; -1 for none."""
    url = reverse(entry.url_name)
    if entry.exact:
        return len(url) if path == url else -1
    found = [len(prefix) for prefix in (url, *entry.prefixes) if path.startswith(prefix)]
    return max(found, default=-1)


def _section_match(entry: Entry, path: str) -> int:
    return max((_match(e, path) for e in (entry, *entry.tabs)), default=-1)


def _best(entries: tuple[Entry, ...], path: str) -> Entry | None:
    """The entry whose section has the longest prefix of `path`; None if no section matches."""
    scored = [(_section_match(entry, path), entry) for entry in entries]
    length, entry = max(scored, key=lambda pair: pair[0], default=(-1, None))
    return entry if length >= 0 else None


def _link(entry: Entry, current: Entry | None, path: str) -> Link:
    url = reverse(entry.url_name)
    state: Current = ""
    if entry is current:
        state = "page" if path == url else "true"
    return Link(entry.label, url, state)


def main_nav(actor: Actor | None, path: str) -> Navigation | None:
    """The navigation for `actor` on the page at `path`; None for anonymous visitors."""
    if actor is None:
        return None
    menu = OPERATOR_MENU if actor.org_kind is OrgKind.OPERATOR else SUPPLIER_MENU
    groups = tuple(
        Group(group.title, tuple(e for e in group.entries if actor.role in e.roles))
        for group in menu
    )
    visible = tuple(entry for group in groups for entry in group.entries)
    current = _best(visible, path)
    tabs: tuple[Link, ...] = ()
    tabs_label = ""
    if current is not None and current.tabs:
        allowed = tuple(tab for tab in current.tabs if actor.role in tab.roles)
        tab = _best(allowed, path)
        tabs = tuple(_link(t, tab, path) for t in allowed)
        tabs_label = current.label
    return Navigation(
        kind=actor.org_kind.value,
        groups=tuple(
            LinkGroup(group.title, tuple(_link(e, current, path) for e in group.entries))
            for group in groups
            if group.entries
        ),
        tabs=tabs,
        tabs_label=tabs_label,
        home_url=reverse(visible[0].url_name),
        account_label=f"{KIND_LABELS[actor.org_kind]} · {ROLE_LABELS[actor.role]}",
    )
