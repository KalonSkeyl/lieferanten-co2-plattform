"""Operator setup of 06 5.3 (03 PR-A E1, E2; AK-004 … AK-015, AK-735 … AK-738, AK-860 for the
configuration): exactly one setup time, SETUP for supplier invitations, banner, mails."""

from __future__ import annotations

import threading
from collections.abc import Iterator

import pytest
from django.core.mail import EmailMessage
from django.db import connections
from django.db.models.functions import Now
from django.test import Client
from django.test.utils import CaptureQueriesContext

from co2platform.accounts import services
from co2platform.accounts.models import (
    Configuration,
    Invitation,
    OperatorPublic,
    Organization,
    User,
)
from co2platform.accounts.setup import (
    COMMITMENTS_TEMPLATE,
    checklist,
    record_setup_step,
    save_operator_config,
)
from co2platform.audit.models import AuditEvent
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from co2platform.platform.db_roles import APP_ALIAS
from co2platform.platform.errors import Conflict, ValidationFailed
from tests import builders
from tests.probe.sessions import Session

pytestmark = pytest.mark.django_db(transaction=True)
BANNER = "Einrichtung unvollständig: Einladungen an Lieferanten"


@pytest.fixture
def operator() -> Organization:
    return builders.operator_org(set_up=False)


@pytest.fixture
def admin_user(operator: Organization) -> User:
    return builders.active_user(operator, role="operator_admin", email="betreiber@example.test")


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


def values(**changes: str) -> dict[str, str]:
    base = {
        "company_name": "Maschinenbau Test GmbH",
        "company_ids": "urn:pact:example.test:company:1",
        "company_domain": "example.test",
        "default_country": "DE",
        "contact_email": "co2@example.test",
        "privacy_url": "https://example.test/datenschutz",
        "commitments": COMMITMENTS_TEMPLATE,
        "confirm_commitments": "on",
        "contact_label": "CO2-Team",
        "top_supplier_n": "20",
        "deviation_threshold_percent": "30",
        "request_due_days_default": "42",
        "hotspot_n": "5",
    }
    return {**base, **changes}


def completed(actor: Actor) -> list[str]:
    with acting_as(actor):
        return list(
            AuditEvent.objects.filter(action="system.setup_completed").values_list(
                "action", flat=True
            )
        )


def test_ak_007_company_data_after_active_factor_set_completes_setup(admin: Actor) -> None:
    record_setup_step(admin, "E2")
    assert checklist(admin).complete is False
    save_operator_config(admin, values(), seen_version=0)
    state = checklist(admin)
    assert (state.company_data, state.factor_set, state.complete) == (True, True, True)
    save_operator_config(admin, values(top_supplier_n="25"), seen_version=1)
    assert completed(admin) == ["system.setup_completed"]


def test_e1_and_e2_at_the_same_time_set_the_time_exactly_once(
    admin: Actor, sessions: list[Session]
) -> None:
    first, second = sessions
    first.begin(admin)
    first.run(lambda: save_operator_config(admin, values(), seen_version=0))
    done: list[object] = []
    waiter = threading.Thread(
        target=lambda: done.append(second.run(lambda: record_setup_step(admin, "E2")))
    )
    second.begin(admin)
    waiter.start()  # waits for the row lock of the operator organization
    first.commit()
    waiter.join(timeout=30)
    second.commit()
    assert done == [None]
    assert completed(admin) == ["system.setup_completed"]
    assert Organization.objects.get(kind="operator").setup_completed_at is not None


def test_ak_736_supplier_invitation_before_setup_is_refused(admin: Actor) -> None:
    supplier = builders.supplier_org()
    with pytest.raises(Conflict) as caught:
        services.invite_supplier_user(
            admin, org_id=supplier.pk, email="lieferant@example.test", role="supplier_admin"
        )
    assert caught.value.code == "E_SETUP_INCOMPLETE"
    assert caught.value.text.startswith(BANNER)
    assert not Invitation.objects.exists()


@pytest.mark.parametrize(
    ("field", "value", "text"),
    [
        (
            "company_domain",
            "Maschinenbau_M.de",
            "Nur Kleinbuchstaben, Ziffern, Bindestriche und Punkte erlaubt.",
        ),
        ("company_ids", "pact:abc", "Jede Kennung muss mit urn: beginnen."),
        ("company_ids", "\n".join(f"urn:x:{n}" for n in range(6)), "Höchstens 5 Kennungen."),
        ("top_supplier_n", "151", "Der Wert muss zwischen 1 und 150 liegen."),
        ("hotspot_n", "51", "Der Wert muss zwischen 1 und 50 liegen."),
        ("request_due_days_default", "6", "Der Wert muss zwischen 7 und 365 liegen."),
        (
            "confirm_commitments",
            "",
            "Setzen Sie das Kästchen \u201aIch bestätige den Pflichttext der Zusagen'.",
        ),
        ("top_supplier_n", "\u00b2", "Der Wert muss zwischen 1 und 150 liegen."),
        ("hotspot_n", "\u2075", "Der Wert muss zwischen 1 und 50 liegen."),
        ("company_name", "Muster\nGmbH", "Unzulässiges Steuerzeichen im Text."),
        (
            "company_name",
            "Muster\r\nBcc: spion@example.test",
            "Unzulässiges Steuerzeichen im Text.",
        ),
        ("company_name", "Muster\x00GmbH", "Unzulässiges Steuerzeichen im Text."),
        ("contact_label", "CO2-Team\x07", "Unzulässiges Steuerzeichen im Text."),
        ("company_ids", "urn:pact:example.test:\x00", "Unzulässiges Steuerzeichen im Text."),
        (
            "privacy_url",
            "https://example.test/\x00datenschutz",
            "Unzulässiges Steuerzeichen im Text.",
        ),
        ("commitments", COMMITMENTS_TEMPLATE + "\x00", "Unzulässiges Steuerzeichen im Text."),
    ],
)
def test_ak_005_to_015_and_735_field_errors_store_nothing(
    admin: Actor, field: str, value: str, text: str
) -> None:
    with pytest.raises(ValidationFailed) as caught:
        save_operator_config(admin, values(**{field: value}), seen_version=0)
    assert caught.value.violations[field] == text
    with acting_as(admin):
        assert not Configuration.objects.exists()


def test_k80_03_a_line_break_in_the_company_name_never_reaches_a_mail_header(
    admin: Actor, mailoutbox: list[EmailMessage]
) -> None:
    with pytest.raises(ValidationFailed):
        save_operator_config(
            admin,
            values(company_name="Maschinenbau\r\nBcc: spion@example.test"),
            seen_version=0,
        )
    with acting_as(admin):
        assert not Configuration.objects.exists()
        assert not OperatorPublic.objects.exists()
    save_operator_config(admin, values(), seen_version=0)
    record_setup_step(admin, "E2")
    services.invite_supplier_user(
        admin,
        org_id=builders.supplier_org().pk,
        email="lieferant@example.test",
        role="supplier_admin",
    )
    [mail] = mailoutbox
    message = mail.message()  # raises BadHeaderError for a line break in any header
    assert "\n" not in mail.subject and "\r" not in mail.subject
    assert message["Bcc"] is None


def test_k80_03_tab_and_line_breaks_stay_allowed_in_the_commitments(admin: Actor) -> None:
    text = COMMITMENTS_TEMPLATE.replace("1. ", "1.\t")
    save_operator_config(admin, values(commitments=text), seen_version=0)
    with acting_as(admin):
        assert Configuration.objects.get().commitments_text == text


def test_ak_736_saving_without_privacy_link_before_confirmation(admin: Actor) -> None:
    save_operator_config(
        admin, values(privacy_url="", commitments="", confirm_commitments=""), seen_version=0
    )
    assert checklist(admin).company_data is False


def test_ak_737_and_738_confirmed_fields_stay(admin: Actor) -> None:
    save_operator_config(admin, values(), seen_version=0)
    with pytest.raises(ValidationFailed) as caught:
        save_operator_config(admin, values(privacy_url=""), seen_version=1)
    assert caught.value.violations["privacy_url"] == (
        "Füllen Sie \u201aLink zu den Datenschutzhinweisen' aus."
    )
    changed = COMMITMENTS_TEMPLATE.replace("ausschließlich", "nur")
    with pytest.raises(ValidationFailed) as caught:
        save_operator_config(
            admin, values(commitments=changed, confirm_commitments=""), seen_version=1
        )
    assert list(caught.value.violations) == ["confirm_commitments"]
    save_operator_config(admin, values(confirm_commitments=""), seen_version=1)


def test_ak_010_new_version_and_audit_of_the_change(admin: Actor) -> None:
    save_operator_config(admin, values(), seen_version=0)
    save_operator_config(admin, values(top_supplier_n="25", confirm_commitments=""), seen_version=1)
    with acting_as(admin):
        versions = list(
            Configuration.objects.order_by("version").values_list("version", "top_supplier_n")
        )
        last = AuditEvent.objects.filter(action="config.changed").order_by("-occurred_at").first()
    assert versions == [(1, 20), (2, 25)]
    assert last is not None
    assert (last.old, last.new) == (
        {"top_supplier_n": 20},
        {"top_supplier_n": 25, "contact_email_changed": False, "commitments_confirmed": False},
    )


def test_ak_860_outdated_page_stores_nothing(admin: Actor, admin_user: User) -> None:
    User.objects.filter(pk=admin_user.pk).update(display_name="Anna Admin")
    save_operator_config(admin, values(), seen_version=0)
    with pytest.raises(Conflict) as caught:
        save_operator_config(admin, values(hotspot_n="7"), seen_version=0)
    assert caught.value.code == "E_CONCURRENT_UPDATE"
    assert caught.value.text.startswith("Dieser Datensatz wurde inzwischen von Anna Admin am ")
    with acting_as(admin):
        assert Configuration.objects.count() == 1


def test_mails_carry_reply_to_contact_and_privacy_line(
    admin: Actor, mailoutbox: list[EmailMessage]
) -> None:
    save_operator_config(admin, values(), seen_version=0)
    record_setup_step(admin, "E2")
    services.invite_supplier_user(
        admin,
        org_id=builders.supplier_org().pk,
        email="lieferant@example.test",
        role="supplier_admin",
    )
    [mail] = mailoutbox
    assert mail.subject.startswith("[Maschinenbau Test GmbH] ")
    assert mail.reply_to == ["co2@example.test"]
    body = str(mail.body)
    assert "Fragen beantwortet CO2-Team: co2@example.test\nWenn Sie mit" in body
    assert body.rstrip().endswith("\n\nDatenschutzhinweise: https://example.test/datenschutz")


def test_ak_004_banner_on_every_operator_page_without_extra_query(
    client: Client, admin_user: User
) -> None:
    builders.log_in(client, admin_user)
    with CaptureQueriesContext(connections[APP_ALIAS]) as open_setup:
        page = client.get("/operator/organizations/").content.decode()
    assert BANNER in page
    Organization.objects.filter(pk=admin_user.org_id).update(setup_completed_at=None)
    Organization.objects.filter(pk=admin_user.org_id).update(setup_completed_at=Now())
    with CaptureQueriesContext(connections[APP_ALIAS]) as done:
        page = client.get("/operator/organizations/").content.decode()
    assert BANNER not in page
    assert len(open_setup.captured_queries) == len(done.captured_queries)


def test_settings_page_and_checklist(client: Client, admin_user: User) -> None:
    builders.log_in(client, admin_user)
    page = client.get("/operator/settings/").content.decode()
    assert "Zusagen zu Ihren Angaben" in page
    response = client.post("/operator/settings/", values(version="0", hotspot_n="51"))
    assert response.status_code == 422
    assert "Der Wert muss zwischen 1 und 50 liegen." in response.content.decode()
    response = client.post("/operator/settings/", values(version="0"))
    assert (response.status_code, response["Location"]) == (303, "/operator/settings/")
    page = client.get("/operator/setup/").content.decode()
    assert '<td id="setup-e1">erledigt</td>' in page
    assert '<td id="setup-e2">offen</td>' in page


def test_r6a_04_a_superscript_digit_as_version_is_an_outdated_page(
    client: Client, admin_user: User
) -> None:
    """str.isdigit() is true for '²' but int() refuses it: that was a 500."""
    builders.log_in(client, admin_user)
    assert client.post("/operator/settings/", values(version="0")).status_code == 303
    assert client.post("/operator/settings/", values(version="²")).status_code == 409


def test_member_sees_settings_but_may_not_save(client: Client, operator: Organization) -> None:
    member = builders.active_user(operator, role="operator_member", email="m@example.test")
    builders.log_in(client, member)
    assert 'id="settings-save"' not in client.get("/operator/settings/").content.decode()
    assert client.post("/operator/settings/", values(version="0")).status_code == 403


def test_reset_mail_ends_with_the_privacy_line(
    admin: Actor, admin_user: User, mailoutbox: list[EmailMessage]
) -> None:
    save_operator_config(admin, values(), seen_version=0)
    services.request_password_reset(admin_user.email, send_mail=True)
    [mail] = mailoutbox
    assert mail.reply_to == ["co2@example.test"]
    assert str(mail.body).rstrip().endswith("Datenschutzhinweise: https://example.test/datenschutz")
