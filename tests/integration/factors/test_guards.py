"""ML-04-9, factor set part (04 1.5): guards GW-49 to GW-54 and GW-58 refuse changes to a
published factor set version for co2p_app; the owner is not bound by them (WHEN co2p_app).
RLS K1 and K10: everyone reads, only operator_admin writes factors (02 IS-15)."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from django.db import DatabaseError, connections
from django.db.models.functions import Now

from co2platform.factors.models import (
    EmissionFactor,
    FactorSet,
    FactorSetActivation,
    FactorSetEntry,
    FactorSetVersion,
    Material,
    MaterialAlias,
    MaterialAliasVersion,
)
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from co2platform.platform.db_roles import OWNER_ALIAS

pytestmark = pytest.mark.django_db(transaction=True)

ADMIN = Actor(
    user_id=uuid.uuid7(), org_id=uuid.uuid7(), org_kind=OrgKind.OPERATOR, role=Role.OPERATOR_ADMIN
)
MEMBER = Actor(
    user_id=uuid.uuid7(), org_id=uuid.uuid7(), org_kind=OrgKind.OPERATOR, role=Role.OPERATOR_MEMBER
)


def factor() -> EmissionFactor:
    with acting_as(ADMIN):
        return EmissionFactor.objects.create(
            factor_id="F-STEEL-DE",
            activity_key="steel_unalloyed",
            unit_denominator="KGM",
            region="DE",
            valid_from=dt.date(2020, 1, 1),
            includes_processing=False,
            includes_upstream=True,
        )


def draft_version() -> FactorSetVersion:
    with acting_as(ADMIN):
        factor_set = FactorSet.objects.create(factor_set_id="TEST-2026")
        return FactorSetVersion.objects.create(factor_set_ref=factor_set, version=1)


def published_version() -> FactorSetVersion:
    version = draft_version()
    with acting_as(ADMIN):
        FactorSetVersion.objects.filter(pk=version.pk).update(
            status="published", published_at=Now()
        )
    return version


def entry(version: FactorSetVersion, ef: EmissionFactor) -> FactorSetEntry:
    return FactorSetEntry(
        factor_set_version=version,
        activity_key=ef.activity_key,
        region=ef.region,
        includes_processing=False,
        emission_factor=ef,
    )


def test_entry_into_a_published_version_is_refused() -> None:
    version, ef = published_version(), factor()
    with pytest.raises(DatabaseError, match="E_FACTOR_SET_PUBLISHED"), acting_as(ADMIN):
        entry(version, ef).save(force_insert=True)


def test_published_version_cannot_be_deleted() -> None:
    version = published_version()
    with pytest.raises(DatabaseError, match="E_FACTOR_SET_PUBLISHED"), acting_as(ADMIN):
        FactorSetVersion.objects.filter(pk=version.pk).delete()


def test_published_version_cannot_be_changed() -> None:
    version = published_version()
    with pytest.raises(DatabaseError, match="E_FACTOR_SET_PUBLISHED"), acting_as(ADMIN):
        FactorSetVersion.objects.filter(pk=version.pk).update(lock_version=1)


def published_entry() -> FactorSetEntry:
    """An entry written while the version was a draft; the version is published afterwards."""
    version, ef = draft_version(), factor()
    with acting_as(ADMIN):
        written = entry(version, ef)
        written.save(force_insert=True)
        FactorSetVersion.objects.filter(pk=version.pk).update(
            status="published", published_at=Now()
        )
    return written


def test_gw_53_entry_of_a_published_version_cannot_be_changed() -> None:
    written = published_entry()
    with pytest.raises(DatabaseError, match="E_FACTOR_SET_PUBLISHED"), acting_as(ADMIN):
        FactorSetEntry.objects.filter(pk=written.pk).update(region="GB")


def test_gw_54_entry_of_a_published_version_cannot_be_deleted() -> None:
    written = published_entry()
    with pytest.raises(DatabaseError, match="E_FACTOR_SET_PUBLISHED"), acting_as(ADMIN):
        FactorSetEntry.objects.filter(pk=written.pk).delete()
    with acting_as(ADMIN):
        assert FactorSetEntry.objects.filter(pk=written.pk).exists()


def test_entries_of_a_draft_can_be_written_and_removed() -> None:
    version, ef = draft_version(), factor()
    with acting_as(ADMIN):
        entry(version, ef).save(force_insert=True)
        assert FactorSetEntry.objects.filter(factor_set_version=version).delete()[0] == 1


def test_only_published_versions_can_be_activated() -> None:
    version = draft_version()
    with pytest.raises(DatabaseError, match="E_FACTOR_SET_NOT_PUBLISHED"), acting_as(ADMIN):
        FactorSetActivation.objects.create(factor_set_version=version)


def test_alias_version_keeps_the_origin_of_the_alias() -> None:
    with acting_as(ADMIN):
        material = Material.objects.create(material_key="steel_unalloyed")
        alias = MaterialAlias.objects.create(
            material=material, alias_text="S235JR", alias_normalized="s235jr", origin="curated"
        )
    with pytest.raises(DatabaseError, match="E_ALIAS_ORIGIN"), acting_as(ADMIN):
        MaterialAliasVersion.objects.create(alias=alias, version=1, origin="from_supplier_text")


def test_the_owner_is_not_bound_by_the_guards() -> None:
    version = published_version()
    with connections[OWNER_ALIAS].cursor() as cursor:
        cursor.execute("DELETE FROM public.factors_factor_set_version WHERE id = %s", [version.pk])
        assert cursor.rowcount == 1


def test_operator_member_reads_but_does_not_write_factors() -> None:
    factor()
    with acting_as(MEMBER):
        assert EmissionFactor.objects.count() == 1
    with pytest.raises(DatabaseError, match="row-level security"), acting_as(MEMBER):
        Material.objects.create(material_key="copper_primary")
