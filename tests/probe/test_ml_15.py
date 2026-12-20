"""ML-15 (06 13.7): one transaction per request, error answers, the own_transactions route."""

from __future__ import annotations

import pytest
from django.conf import settings
from django.contrib.sessions.models import Session
from django.test import Client, RequestFactory
from pytest_django import DjangoAssertNumQueries

from co2platform.accounts.models import User
from co2platform.platform.access import acting_as
from co2platform.platform.errors import Conflict, DomainError, NotFound, Unavailable
from co2platform.platform.rendering import render_error
from tests.probe.helpers import Tenants, add_record, visible_records
from tests.probe.models import ProbeRecord

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.urls("tests.probe.urls")]


def test_a_conflict_answers_409_and_writes_nothing(client: Client, tenants: Tenants) -> None:
    response = client.post(f"/probe/conflict/{tenants.org_a.pk}/")
    assert response.status_code == 409
    assert visible_records(tenants.actor_a) == 0


def test_b_a_rendered_422_commits(client: Client, tenants: Tenants) -> None:
    response = client.post(f"/probe/invalid/{tenants.org_a.pk}/")
    assert response.status_code == 422
    assert visible_records(tenants.actor_a) == 1


def test_d_nested_acting_as_inside_a_request(client: Client, tenants: Tenants) -> None:
    response = client.post(f"/probe/nested/{tenants.org_a.pk}/{tenants.org_b.pk}/")
    assert response.status_code == 200
    assert response.content == b"outer=1 inner=0 after=1"


def test_e_a_500_after_login_leaves_no_session(tenants: Tenants) -> None:
    user = User.objects.create(
        org=tenants.org_a, email="probe-login@example.test", role="supplier_admin"
    )
    client = Client(raise_request_exception=False)
    response = client.post(f"/probe/login-then-fail/{user.pk}/")
    assert response.status_code == 500
    assert settings.SESSION_COOKIE_NAME not in response.cookies
    assert not Session.objects.exists()


def test_f_a_supplier_does_not_see_the_record_of_another(client: Client, tenants: Tenants) -> None:
    record = add_record(tenants.actor_b, tenants.org_b, "b")
    assert client.get(f"/probe/records/{tenants.org_a.pk}/{record.pk}/").status_code == 404
    assert client.get(f"/probe/records/{tenants.org_b.pk}/{record.pk}/").status_code == 200


def test_g_own_transactions_route_commits_each_transaction(
    client: Client, tenants: Tenants
) -> None:
    response = client.post(f"/probe/own/{tenants.org_a.pk}/")
    assert response.status_code == 200
    with acting_as(tenants.actor_a):
        labels = sorted(ProbeRecord.objects.values_list("label", flat=True))
    assert labels == ["t1", "t3"]


@pytest.mark.parametrize(
    "error", [NotFound(), Conflict(), Unavailable()], ids=["404", "409", "503"]
)
def test_h_error_pages_render_without_queries(
    error: DomainError, django_assert_num_queries: DjangoAssertNumQueries
) -> None:
    request = RequestFactory().get("/")
    with django_assert_num_queries(0):
        response = render_error(request, error)
    assert response.status_code == error.status
    assert error.title in response.content.decode()
