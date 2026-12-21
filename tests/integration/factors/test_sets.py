"""Factor sets (03 L.2 Nr. 4, PR-A Nr. 6 and E2; AK-007 with E2, AK-008 … AK-011, AK-019, AK-341)
and the calc inputs built from the active set (05 2.10, 5.3)."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal
from html import unescape
from pathlib import Path

import pytest
from django.test import Client
from django.utils import timezone

from co2platform.accounts.models import Organization, User
from co2platform.accounts.setup import checklist
from co2platform.audit.models import AuditEvent
from co2platform.calc.selection import FactorQuery, pick_factor
from co2platform.calc.types import GwpBasis
from co2platform.factors import sets
from co2platform.factors.calc_inputs import factor_inputs
from co2platform.factors.changes import plan_changes, write_changes
from co2platform.factors.models import EmissionFactorVersion, FactorSetActivation, FactorSetVersion
from co2platform.factors.rows import COLUMNS, check_rows
from co2platform.factors.services import load_seed
from co2platform.factors.sets import (
    activate_factor_set,
    activation_page,
    publish_factor_set,
)
from co2platform.platform import limits
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from co2platform.platform.csvio import read_table
from co2platform.platform.errors import Conflict, ValidationFailed
from tests import builders
from tests.probe.sessions import Session

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def admin_user() -> User:
    org = builders.operator_org(set_up=False)
    return builders.active_user(org, role="operator_admin", email="betreiber@example.test")


@pytest.fixture
def admin(admin_user: User) -> Actor:
    return Actor(
        user_id=admin_user.pk,
        org_id=admin_user.org_id,
        org_kind=OrgKind.OPERATOR,
        role=Role.OPERATOR_ADMIN,
    )


@pytest.fixture
def sessions() -> Iterator[list[Session]]:
    opened = [Session(), Session()]
    yield opened
    for session in opened:
        session.close()


def seed_version(actor: Actor) -> FactorSetVersion:
    load_seed(actor)
    with acting_as(actor):
        return FactorSetVersion.objects.get(factor_set_ref__factor_set_id="SEED")


def steel_only(actor: Actor) -> FactorSetVersion:
    table = read_table(
        builders.factor_file(builders.factor_line()),
        columns=COLUMNS,
        delimiters=";",
        max_bytes=limits.FACTOR_IMPORT_MAX_BYTES,
        max_rows=limits.FACTOR_IMPORT_MAX_ROWS,
    )
    with acting_as(actor):
        draft = write_changes(plan_changes(check_rows(table)[0]), user_id=None, draft_id="STAHL")
    assert draft is not None
    return draft


def actions(actor: Actor) -> list[str]:
    with acting_as(actor):
        return list(AuditEvent.objects.order_by("occurred_at").values_list("action", flat=True))


def test_seed_publish_activate_records_e2(admin: Actor) -> None:
    version = seed_version(admin)
    publish_factor_set(admin, version.pk)
    assert activation_page(admin, version.pk).hints == []
    activate_factor_set(admin, version.pk, hints_checked=False)
    listed = sets.factor_sets(admin)
    assert [(r.factor_set_id, r.status_label, r.entries, r.active) for r in listed.rows] == [
        ("SEED", "veröffentlicht", 9, True)
    ]
    assert actions(admin) == ["factor_seed.loaded", "factor_set.published", "factor_set.activated"]
    state = checklist(admin)
    assert (state.company_data, state.factor_set, state.complete) == (False, True, False)


def test_ak_341_and_status_conflicts(admin: Actor) -> None:
    version = seed_version(admin)
    with pytest.raises(Conflict) as caught:
        activate_factor_set(admin, version.pk, hints_checked=True)
    assert caught.value.text == (
        "Diese Aktion ist im Status \u201aEntwurf' nicht möglich. Laden Sie die Seite neu."
    )
    publish_factor_set(admin, version.pk)
    with pytest.raises(Conflict) as caught:
        publish_factor_set(admin, version.pk)
    assert caught.value.code == "E_STATUS_CHANGED"


def test_ak_009_and_011_missing_electricity_needs_the_checkbox(admin: Actor) -> None:
    version = steel_only(admin)
    publish_factor_set(admin, version.pk)
    page = activation_page(admin, version.pk)
    assert page.hints == [
        "Für DE fehlt ein Stromfaktor. Die Rechenhilfe kann dann für Standorte in DE keine"
        " Werte berechnen."
    ]
    assert page.dialog.startswith("Neue Berechnungen verwenden ab jetzt STAHL v1.")
    with pytest.raises(ValidationFailed):
        activate_factor_set(admin, version.pk, hints_checked=False)
    assert "factor_set.activated" not in actions(admin)
    activate_factor_set(admin, version.pk, hints_checked=True)
    assert actions(admin)[-1] == "factor_set.activated"


def test_calc_inputs_of_the_active_set(admin: Actor) -> None:
    before = timezone.now()
    version = seed_version(admin)
    publish_factor_set(admin, version.pk)
    activate_factor_set(admin, version.pk, hints_checked=False)
    with acting_as(admin):
        assert factor_inputs(before) is None
        inputs = factor_inputs(timezone.now() + timedelta(seconds=1))
    assert inputs is not None
    factor_set, factors = inputs.factor_set, inputs.factors
    assert (factor_set.factor_set_id, factor_set.version, factor_set.published) == ("SEED", 1, True)
    assert [(e.activity_key, e.region) for e in factor_set.entries][:3] == [
        ("aluminium_primary", "DE"),
        ("copper_primary", "DE"),
        ("diesel", "GB"),
    ]
    steel = factors["F-STEEL-DE"]
    [only] = steel.versions
    assert (only.value, only.unit, only.reference_year, only.gwp) == (
        Decimal("1.650000000"),
        "KGM",
        2020,
        GwpBasis.UNKNOWN,
    )
    choice = pick_factor(
        factor_set,
        factors,
        FactorQuery(key="plastic_pp", country="DE", unit="KGM"),
        cutoff=timezone.now() + timedelta(seconds=1),
        run_year=2026,
    )
    assert choice is not None
    assert (choice.factor_id, choice.version.value, choice.includes_processing) == (
        "F-PP-GB",
        Decimal("2.575000000"),
        True,
    )


def test_k80_10_the_loader_takes_a_chosen_published_version_instead_of_the_active_one(
    admin: Actor,
) -> None:
    seed = seed_version(admin)
    steel = steel_only(admin)
    publish_factor_set(admin, seed.pk)
    activate_factor_set(admin, seed.pk, hints_checked=False)
    cutoff = timezone.now() + timedelta(seconds=1)
    with acting_as(admin):
        active = factor_inputs(cutoff)
        draft = factor_inputs(cutoff, version_id=steel.pk)
    assert active is not None and active.factor_set.factor_set_id == "SEED"
    assert draft is None  # a draft counts as not there (05 2.10)
    publish_factor_set(admin, steel.pk)
    with acting_as(admin):
        chosen = factor_inputs(cutoff, version_id=steel.pk)
        still_active = factor_inputs(cutoff)
        unknown = factor_inputs(cutoff, version_id=uuid.uuid7())
    assert chosen is not None
    assert (chosen.factor_set.factor_set_id, chosen.factor_set.published) == ("STAHL", True)
    assert [e.factor_id for e in chosen.factor_set.entries] == ["F-STEEL-DE"]
    assert list(chosen.factors) == ["F-STEEL-DE"]
    assert still_active is not None and still_active.factor_set.factor_set_id == "SEED"
    assert unknown is None


def test_k80_10_a_chosen_version_without_any_activation_is_loaded(admin: Actor) -> None:
    seed = seed_version(admin)
    publish_factor_set(admin, seed.pk)
    cutoff = timezone.now() + timedelta(seconds=1)
    with acting_as(admin):
        assert factor_inputs(cutoff) is None
        chosen = factor_inputs(cutoff, version_id=seed.pk)
    assert chosen is not None and len(chosen.factor_set.entries) == 9


def test_r6a_05_a_chosen_version_published_after_the_cutoff_counts_as_not_there(
    admin: Actor,
) -> None:
    version = steel_only(admin)
    before = timezone.now()
    publish_factor_set(admin, version.pk)
    with acting_as(admin):
        too_early = factor_inputs(before, version_id=version.pk)
        in_time = factor_inputs(timezone.now() + timedelta(seconds=1), version_id=version.pk)
    assert too_early is None  # still a draft at the cutoff (05 2.10)
    assert in_time is not None and in_time.factor_set.factor_set_id == "STAHL"


def test_r6a_07_a_factor_version_recorded_after_the_cutoff_is_left_out(admin: Actor) -> None:
    version = steel_only(admin)
    publish_factor_set(admin, version.pk)
    cutoff = timezone.now()  # version 2 is recorded after it; the database stamps recorded_at
    with acting_as(admin):
        first = EmissionFactorVersion.objects.get(emission_factor__factor_id="F-STEEL-DE")
        EmissionFactorVersion.objects.create(
            emission_factor=first.emission_factor,
            version=2,
            value=Decimal("1.7"),
            original_value=Decimal("1.7"),
            original_unit=first.original_unit,
            source_name=first.source_name,
            source_version=first.source_version,
            source_dataset_id=first.source_dataset_id,
            source_url=first.source_url,
            licence=first.licence,
            technology_representativeness=first.technology_representativeness,
        )
        inputs = factor_inputs(cutoff, version_id=version.pk)
        later = factor_inputs(timezone.now() + timedelta(seconds=1), version_id=version.pk)
    assert inputs is not None and later is not None
    assert [v.value for v in inputs.factors["F-STEEL-DE"].versions] == [Decimal("1.65")]
    assert [v.value for v in later.factors["F-STEEL-DE"].versions] == [
        Decimal("1.65"),
        Decimal("1.7"),
    ]


def test_k80_11_two_publications_at_once_one_wins_the_other_gets_e_status_changed(
    admin: Actor, sessions: list[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    version = steel_only(admin)
    first, second = sessions
    armed, read_draft = threading.Event(), threading.Event()
    checked = sets.is_draft

    def spy(found: FactorSetVersion) -> bool:
        result = checked(found)
        if armed.is_set() and result:
            read_draft.set()  # the loser has read `draft`; only the conditional UPDATE is left
        return result

    monkeypatch.setattr(sets, "is_draft", spy)
    first.begin(admin)
    first.run(lambda: publish_factor_set(admin, version.pk))  # uncommitted, row is locked
    outcome: list[BaseException] = []

    def lose() -> None:
        armed.set()
        try:
            second.run(lambda: publish_factor_set(admin, version.pk))
        except BaseException as error:  # noqa: BLE001
            outcome.append(error)

    second.begin(admin)
    loser = threading.Thread(target=lose)
    loser.start()
    assert read_draft.wait(timeout=30)
    first.commit()
    loser.join(timeout=30)
    second.rollback()
    assert [type(error) for error in outcome] == [Conflict]
    assert outcome[0].code == "E_STATUS_CHANGED"  # type: ignore[attr-defined]
    assert actions(admin).count("factor_set.published") == 1
    with acting_as(admin):
        stored = FactorSetVersion.objects.get(pk=version.pk)
    assert (stored.status, stored.lock_version) == ("published", 1)


def test_k80_11_two_activations_at_once_leave_two_events_and_exactly_one_active_set(
    admin: Actor, sessions: list[Session]
) -> None:
    seed, steel = seed_version(admin), steel_only(admin)
    publish_factor_set(admin, seed.pk)
    publish_factor_set(admin, steel.pk)
    first, second = sessions
    first.begin(admin)
    first.run(lambda: activate_factor_set(admin, seed.pk, hints_checked=True))
    done: list[object] = []
    waiter = threading.Thread(
        target=lambda: done.append(
            second.run(lambda: activate_factor_set(admin, steel.pk, hints_checked=True))
        )
    )
    second.begin(admin)
    waiter.start()  # waits for the row lock of the operator organization (step E2)
    first.commit()
    waiter.join(timeout=30)
    second.commit()
    assert done == [None]
    with acting_as(admin):
        events = list(
            FactorSetActivation.objects.order_by("activated_at").values_list(
                "factor_set_version__factor_set_ref__factor_set_id", flat=True
            )
        )
        active = factor_inputs(timezone.now() + timedelta(seconds=1))
    assert events == ["SEED", "STAHL"]
    assert active is not None and active.factor_set.factor_set_id == "STAHL"
    assert actions(admin).count("factor_set.activated") == 2


def test_k80_02_the_seed_page_shows_an_identity_conflict_instead_of_a_server_error(
    client: Client, admin: Actor, admin_user: User
) -> None:
    with acting_as(admin):
        moved = plan_changes(
            check_rows(
                read_table(
                    builders.factor_file(builders.factor_line(region="AT")),
                    columns=COLUMNS,
                    delimiters=";",
                    max_bytes=limits.FACTOR_IMPORT_MAX_BYTES,
                    max_rows=limits.FACTOR_IMPORT_MAX_ROWS,
                )
            )[0]
        )
        write_changes(moved, user_id=None, draft_id=None)
    builders.log_in(client, admin_user)
    response = client.post("/operator/factor-sets/seed/")
    page = unescape(response.content.decode())
    assert response.status_code == 422
    assert (
        'id="seed-error"' in page and 'id="seed-load"' in page
    )  # the form again, not an error page
    assert "Der mitgelieferte Seed wurde nicht geladen, es wurde nichts geändert." in page
    assert "region weicht von der früheren Version von F-STEEL-DE ab" in page
    with acting_as(admin):
        assert not FactorSetVersion.objects.exists()
        assert EmissionFactorVersion.objects.count() == 1


def test_ak_019_factor_list_names_source_version_and_licence(
    client: Client, admin: Actor, admin_user: User
) -> None:
    load_seed(admin)
    builders.log_in(client, admin_user)
    page = client.get("/operator/factors/").content.decode()
    assert page.count("<tr><td>F-") == 9
    assert "ProBas, Umweltbundesamt, Metall\\Stahl-Blech-DE-2020, Revision 2020-09-15 (v1)" in page
    assert "DESNZ/DEFRA, © Crown copyright; Open Government Licence v3.0;" in page
    assert page.count("Volltext NOTICE-factors.md") == 9
    assert "TESTWERT" not in page


def test_seed_page_counts_and_ak_008_without_seed(
    client: Client, admin_user: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    builders.log_in(client, admin_user)
    page = client.get("/operator/factor-sets/seed/").content.decode()
    assert "Der Seed enthält 9 Faktoren, 4 Materialien und 6 Aliasse." in page
    response = client.post("/operator/factor-sets/seed/")
    assert (response.status_code, response["Location"]) == (303, "/operator/factor-sets/")
    monkeypatch.setattr(sets, "SEED_FACTORS", Path("/nonexistent/factors.csv"))
    page = client.get("/operator/factor-sets/seed/").content.decode()
    assert "Kein Seed-Faktorsatz installiert. Laden Sie Faktoren als CSV hoch" in page
    assert 'id="seed-load"' not in page


def test_activation_page_flow(client: Client, admin: Actor, admin_user: User) -> None:
    version = steel_only(admin)
    publish_factor_set(admin, version.pk)
    builders.log_in(client, admin_user)
    url = f"/operator/factor-sets/{version.pk}/activate/"
    assert "Für DE fehlt ein Stromfaktor." in client.get(url).content.decode()
    response = client.post(url)
    assert response.status_code == 422
    assert "Setzen Sie das Kästchen \u201aHinweise geprüft'." in unescape(response.content.decode())
    response = client.post(url, {"hints_checked": "on"})
    assert (response.status_code, response["Location"]) == (303, "/operator/factor-sets/")
    assert (
        "STAHL</td><td>1</td><td>veröffentlicht, aktiv"
        in client.get("/operator/factor-sets/").content.decode()
    )


def test_member_reads_but_may_not_publish(client: Client, admin: Actor) -> None:
    version = seed_version(admin)
    member = builders.active_user(
        Organization.objects.get(kind="operator"), role="operator_member", email="m@example.test"
    )
    builders.log_in(client, member)
    page = client.get("/operator/factor-sets/").content.decode()
    assert "SEED" in page
    assert 'id="publish-SEED"' not in page
    assert client.post(f"/operator/factor-sets/{version.pk}/publish/").status_code == 403
