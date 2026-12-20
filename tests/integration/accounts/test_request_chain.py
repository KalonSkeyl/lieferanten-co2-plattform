"""ActorMiddleware (06 8.1): status checks, session maximum, prefix gate, ML-15 (c)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import connections
from django.db.models.functions import Now
from django.test import Client

from co2platform.accounts.models import Organization, User
from co2platform.platform import limits
from co2platform.platform.db_roles import APP_ALIAS
from tests import builders

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def operator_admin() -> User:
    org = builders.operator_org()
    return builders.active_user(org, role="operator_admin", email="betreiber@example.test")


@pytest.fixture
def supplier_admin() -> User:
    org = builders.supplier_org()
    return builders.active_user(org, role="supplier_admin", email="lieferant@example.test")


def assert_sent_to_login(client: Client, path: str) -> None:
    response = client.get(path)
    assert response.status_code == 302
    assert response["Location"].startswith("/account/login/")
    assert "_auth_user_id" not in client.session


def test_anonymous_request_to_the_operator_area_goes_to_the_login(client: Client) -> None:
    response = client.get("/operator/organizations/")
    assert response.status_code == 302
    assert response["Location"] == "/account/login/?next=%2Foperator%2Forganizations%2F"


def test_anonymous_partial_request_gets_401_with_hx_redirect(client: Client) -> None:
    response = client.get("/supplier/", headers={"HX-Request": "true"})
    assert (response.status_code, response["HX-Redirect"]) == (
        401,
        "/account/login/?next=%2Fsupplier%2F",
    )


@pytest.mark.parametrize(
    ("who", "path"), [("operator", "/supplier/"), ("supplier", "/operator/organizations/")]
)
def test_the_other_area_answers_404(
    client: Client, operator_admin: User, supplier_admin: User, who: str, path: str
) -> None:
    builders.log_in(client, operator_admin if who == "operator" else supplier_admin)
    assert client.get(path).status_code == 404


def test_a_deactivated_organization_ends_the_session(client: Client, supplier_admin: User) -> None:
    builders.log_in(client, supplier_admin)
    Organization.objects.filter(pk=supplier_admin.org_id).update(
        status="deactivated", deactivated_at=Now(), deactivation_reason="other"
    )
    assert_sent_to_login(client, "/supplier/")


def test_a_locked_user_is_logged_out(client: Client, supplier_admin: User) -> None:
    builders.log_in(client, supplier_admin)
    User.objects.filter(pk=supplier_admin.pk).update(
        status="locked", locked_by_kind="operator", lock_reason="other"
    )
    assert_sent_to_login(client, "/supplier/")


@pytest.mark.parametrize("headers", [{}, {"HX-Request": "true"}])
def test_an_account_path_with_a_secret_is_not_put_into_next(
    client: Client, supplier_admin: User, headers: dict[str, str]
) -> None:
    token = "T" * 43
    builders.log_in(client, supplier_admin)
    User.objects.filter(pk=supplier_admin.pk).update(
        status="locked", locked_by_kind="operator", lock_reason="other"
    )
    response = client.get(f"/account/invitations/{token}/", headers=headers)
    target = response["HX-Redirect"] if headers else response["Location"]
    assert target == "/account/login/"
    assert token not in str(response.headers)


def test_the_absolute_session_maximum_logs_out(
    client: Client, supplier_admin: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    builders.log_in(client, supplier_admin)
    monkeypatch.setattr(limits, "SESSION_ABSOLUTE_MAX", timedelta(seconds=-1))
    assert_sent_to_login(client, "/supplier/")


@pytest.mark.urls("tests.probe.urls")
def test_c_two_requests_in_one_thread_do_not_share_the_actor(
    client: Client, supplier_admin: User
) -> None:
    builders.log_in(client, supplier_admin)
    first = client.get("/probe/context/")
    client.logout()
    second = client.get("/probe/context/")
    assert first.content == f"actor={supplier_admin.org_id} db=".encode()
    assert second.content == b"actor=- db="


def backend_pid() -> int:
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute("SELECT pg_backend_pid()")
        row = cursor.fetchone()
    assert row is not None
    return int(row[0])


@pytest.mark.urls("tests.probe.urls")
def test_c_a_reused_connection_carries_no_database_context(
    client: Client, supplier_admin: User
) -> None:
    # R3-07: the first request sets app.org_id through acting_as; the second one, on the same
    # backend connection (CONN_MAX_AGE), must see none (set_config is local to the transaction).
    builders.log_in(client, supplier_admin)
    before = backend_pid()
    first = client.get("/probe/context/?inside=1")
    middle = backend_pid()
    second = client.get("/probe/context/")
    after = backend_pid()
    org = supplier_admin.org_id
    assert first.content == f"actor={org} db={org}".encode()
    assert second.content == f"actor={org} db=".encode()
    assert before == middle == after, "the requests did not share one backend connection"


def test_supplier_home_shows_the_own_organization(client: Client, supplier_admin: User) -> None:
    builders.log_in(client, supplier_admin)
    response = client.get("/supplier/")
    assert response.status_code == 200
    page = response.content.decode()
    assert "Lieferant Test" in page
    assert 'id="logout"' in page


@pytest.mark.parametrize(
    ("who", "location"),
    [
        ("anonymous", "/account/login/"),
        ("operator", "/operator/organizations/"),
        ("supplier", "/supplier/"),
    ],
)
def test_root_sends_each_actor_home(
    client: Client, operator_admin: User, supplier_admin: User, who: str, location: str
) -> None:
    if who != "anonymous":
        builders.log_in(client, operator_admin if who == "operator" else supplier_admin)
    response = client.get("/")
    assert (response.status_code, response["Location"]) == (302, location)
