"""Seed (03 PR-A Nr. 6, AK-018, AK-019 in part; 06 11.10 seed_factors) and the change set of a
factor file against stored factors (AK-330, AK-331)."""

from __future__ import annotations

import io
import itertools
import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from django.core.management import CommandError, call_command

from co2platform.audit.models import AuditEvent
from co2platform.factors.changes import plan_changes, write_changes
from co2platform.factors.models import (
    EmissionFactor,
    EmissionFactorVersion,
    FactorSetEntry,
    FactorSetVersion,
    Material,
    MaterialAlias,
)
from co2platform.factors.rows import COLUMNS, check_rows
from co2platform.factors.services import load_seed, normalize_alias
from co2platform.platform import limits
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from co2platform.platform.csvio import read_table
from co2platform.platform.errors import Forbidden, ValidationFailed
from tests.builders import active_user, factor_file, factor_line, operator_org

pytestmark = pytest.mark.django_db(transaction=True)


def admin() -> Actor:
    user = active_user(operator_org(), role="operator_admin", email="admin@example.test")
    return Actor(
        user_id=user.pk, org_id=user.org_id, org_kind=OrgKind.OPERATOR, role=Role.OPERATOR_ADMIN
    )


def test_ak_018_seed_creates_a_draft_with_one_entry_per_factor() -> None:
    actor = admin()
    loaded = load_seed(actor)
    assert (loaded.factors, loaded.materials, loaded.draft_created) == (9, 4, True)
    with acting_as(actor):
        draft = FactorSetVersion.objects.get(factor_set_ref__factor_set_id="SEED")
        assert (draft.version, draft.status) == (1, "draft")
        assert FactorSetEntry.objects.filter(factor_set_version=draft).count() == 9
        assert MaterialAlias.objects.count() == 6
        actions = list(AuditEvent.objects.values_list("action", flat=True).order_by("occurred_at"))
    assert actions == ["factor_seed.loaded"]


def test_seed_loads_only_what_is_missing() -> None:
    actor = admin()
    load_seed(actor)
    again = load_seed(actor)
    assert (again.factors, again.materials, again.draft_created) == (0, 0, False)
    with acting_as(actor):
        assert EmissionFactorVersion.objects.count() == 9
        assert AuditEvent.objects.count() == 1


def test_k80_02_a_newer_operator_version_is_not_overwritten_by_the_seed() -> None:
    actor = admin()
    load_seed(actor)
    with acting_as(actor):
        corrected = changes_of(factor_file(factor_line(value="1,7", original_value="1,7")))
        write_changes(corrected, user_id=None, draft_id=None)  # type: ignore[arg-type]
    again = load_seed(actor)
    assert (again.factors, again.materials, again.draft_created) == (0, 0, False)
    with acting_as(actor):
        steel = list(
            EmissionFactorVersion.objects.filter(emission_factor__factor_id="F-STEEL-DE")
            .order_by("version")
            .values_list("version", "value")
        )
        assert [(number, str(value)) for number, value in steel] == [
            (1, "1.650000000"),
            (2, "1.700000000"),
        ]
        assert AuditEvent.objects.count() == 1


def test_k80_02_a_version_stored_before_the_first_load_stays_and_the_draft_lists_all() -> None:
    actor = admin()
    with acting_as(actor):
        corrected = changes_of(factor_file(factor_line(value="1,7", original_value="1,7")))
        write_changes(corrected, user_id=None, draft_id=None)  # type: ignore[arg-type]
    loaded = load_seed(actor)
    assert (loaded.factors, loaded.draft_created) == (8, True)
    with acting_as(actor):
        steel = EmissionFactorVersion.objects.filter(emission_factor__factor_id="F-STEEL-DE")
        assert [str(value) for value in steel.values_list("value", flat=True)] == ["1.700000000"]
        draft = FactorSetVersion.objects.get(factor_set_ref__factor_set_id="SEED")
        assert FactorSetEntry.objects.filter(factor_set_version=draft).count() == 9


def test_k80_02_a_seed_row_with_another_identity_stops_the_load_without_writes() -> None:
    actor = admin()
    with acting_as(actor):
        moved = changes_of(factor_file(factor_line(region="AT")))
        write_changes(moved, user_id=None, draft_id=None)  # type: ignore[arg-type]
    with pytest.raises(ValidationFailed) as stopped:
        load_seed(actor)
    assert stopped.value.status == 422
    assert stopped.value.text.startswith("Der mitgelieferte Seed wurde nicht geladen")
    assert "region weicht von der früheren Version von F-STEEL-DE ab" in stopped.value.text
    with acting_as(actor):
        assert EmissionFactor.objects.count() == 1
        assert EmissionFactorVersion.objects.count() == 1
        assert FactorSetVersion.objects.count() == 0
        assert AuditEvent.objects.count() == 0
    assert Material.objects.count() == 0


def test_k80_02_the_seed_factors_command_reports_an_identity_conflict() -> None:
    actor = admin()
    with acting_as(actor):
        moved = changes_of(factor_file(factor_line(region="AT")))
        write_changes(moved, user_id=None, draft_id=None)  # type: ignore[arg-type]
    with pytest.raises(CommandError, match="nicht geladen"):
        call_command("seed_factors")


def test_k80_05_every_seed_source_has_a_section_in_the_notice_file() -> None:
    load_seed(admin())
    notice = Path(__file__).parents[3].joinpath("NOTICE-factors.md").read_text(encoding="utf-8")
    # a section is a line with an underline of dashes (Setext heading)
    sections = {
        title
        for title, under in itertools.pairwise(notice.splitlines())
        if under == "-" * len(title)
    }
    rows = list(EmissionFactorVersion.objects.values_list("source_name", "licence"))
    assert {name for name, _licence in rows} <= sections
    assert len({name for name, _licence in rows}) == 3
    assert all("NOTICE-factors.md" in licence for _name, licence in rows)
    assert all(len(licence) <= 200 for _name, licence in rows)


def test_ak_019_every_seed_factor_names_source_version_and_licence() -> None:
    load_seed(admin())
    rows = list(
        EmissionFactorVersion.objects.values_list(
            "source_name", "source_version", "source_dataset_id", "source_url", "licence"
        )
    )
    assert len(rows) == 9
    assert all(all(cells) for cells in rows)
    assert all("Abruf 2026-12-21" in row[4] for row in rows)
    assert not any("TESTWERT" in row[0] for row in rows)
    plastic = EmissionFactorVersion.objects.get(emission_factor__factor_id="F-PP-GB")
    assert (plastic.original_value, plastic.original_unit, str(plastic.value)) == (
        Decimal(2575),
        "kg CO2e/t",
        "2.575000000",
    )


def test_seed_needs_operator_admin() -> None:
    member = Actor(
        user_id=uuid.uuid7(),
        org_id=uuid.uuid7(),
        org_kind=OrgKind.OPERATOR,
        role=Role.OPERATOR_MEMBER,
    )
    with pytest.raises(Forbidden):
        load_seed(member)
    assert Material.objects.count() == 0


def changes_of(content: bytes) -> object:
    table = read_table(
        content,
        columns=COLUMNS,
        delimiters=";",
        max_bytes=limits.FACTOR_IMPORT_MAX_BYTES,
        max_rows=limits.FACTOR_IMPORT_MAX_ROWS,
    )
    rows, findings = check_rows(table)
    assert findings == []
    return plan_changes(rows)


def test_ak_330_changed_value_is_a_new_version() -> None:
    actor = admin()
    with acting_as(actor):
        first = changes_of(factor_file(factor_line()))
        write_changes(first, user_id=None, draft_id=None)  # type: ignore[arg-type]
        second = changes_of(factor_file(factor_line(value="1,7", original_value="1,7")))
        assert second.counts() == {"new": 0, "version": 1, "unchanged": 0}  # type: ignore[attr-defined]
        write_changes(second, user_id=None, draft_id=None)  # type: ignore[arg-type]
        values = list(
            EmissionFactorVersion.objects.order_by("version").values_list("version", "value")
        )
    assert [(number, str(value)) for number, value in values] == [
        (1, "1.650000000"),
        (2, "1.700000000"),
    ]
    assert EmissionFactor.objects.count() == 1


def test_ak_331_changed_region_is_refused() -> None:
    with acting_as(admin()):
        write_changes(changes_of(factor_file(factor_line())), user_id=None, draft_id=None)  # type: ignore[arg-type]
        changed = changes_of(factor_file(factor_line(region="AT")))
    assert [(f.code, f.text) for f in changed.findings] == [  # type: ignore[attr-defined]
        (
            "FAC_IMMUTABLE_CHANGED",
            "Zeile 2: region weicht von der früheren Version von F-STEEL-DE ab. Legen Sie für"
            " geänderte Grunddaten eine neue factor_id an.",
        )
    ]


def test_alias_normalization_of_the_material_search() -> None:
    assert normalize_alias("s235 jr") == normalize_alias("S235-JR") == "S235JR"


def test_seed_factors_command_needs_an_operator() -> None:
    with pytest.raises(CommandError, match="bootstrap_operator"):
        call_command("seed_factors")


def test_seed_factors_command_acts_as_system() -> None:
    user = active_user(operator_org(), role="operator_admin", email="admin@example.test")
    out = io.StringIO()
    call_command("seed_factors", stdout=out)
    assert out.getvalue() == (
        "Seed geladen: 9 Faktoren, 4 Materialien und den Faktorsatz-Entwurf SEED.\n"
    )
    reader = Actor(
        user_id=user.pk, org_id=user.org_id, org_kind=OrgKind.OPERATOR, role=Role.OPERATOR_ADMIN
    )
    with acting_as(reader):
        events = list(AuditEvent.objects.values_list("action", "actor_kind", "actor_user_id"))
    assert events == [("system.seed", "system", None)]
    assert not EmissionFactorVersion.objects.exclude(recorded_by=None).exists()
