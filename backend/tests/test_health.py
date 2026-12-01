from unittest import mock

import pytest
from django.db import DatabaseError
from django.test import Client
from django.urls import reverse


@pytest.mark.django_db
def test_health_reports_ok_when_database_answers(client: Client) -> None:
    response = client.get(reverse("v1:health"))

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_health_reports_unavailable_when_database_fails(client: Client) -> None:
    with mock.patch("config.health.connection.cursor", side_effect=DatabaseError("down")):
        response = client.get(reverse("v1:health"))

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "database": "unreachable"}


def test_health_lives_under_the_versioned_api_prefix() -> None:
    assert reverse("v1:health") == "/api/v1/health/"


def test_health_rejects_writes(client: Client) -> None:
    assert client.post(reverse("v1:health")).status_code == 405
