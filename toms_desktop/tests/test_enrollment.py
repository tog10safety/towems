from __future__ import annotations

import pytest

from toms_armory import api_client, config, db, services


def test_fresh_install_uses_the_production_api_without_entry():
    assert config.DEFAULT_API_BASE == "https://project-towems.online/api"
    assert (
        api_client.validate_base_url(config.DEFAULT_API_BASE)
        == "https://project-towems.online/api"
    )


def test_a_cached_address_on_the_lapsed_domain_follows_the_new_origin(database):
    with db.session_scope() as session:
        db.set_setting(session, "api_base", "https://mrm-system.online/api")

    with db.session_scope() as session:
        assert db.get_setting(session, "api_base") == config.DEFAULT_API_BASE

    # A deliberate self-hosted deployment is left alone.
    with db.session_scope() as session:
        db.set_setting(session, "api_base", "https://armory.example.mil/api")
        assert (
            db.get_setting(session, "api_base")
            == "https://armory.example.mil/api"
        )


def test_a_fresh_install_requires_enrollment_until_the_token_is_recorded(database):
    assert services.enrollment_required() is True

    with db.session_scope() as session:
        services.record_enrollment(
            session,
            {
                "activated": True,
                "activated_at": "2026-11-30T10:00:00+08:00",
                "installation_id": 5,
                "download_id": 8,
                "unit": {"id": 10, "name": "Test Wing", "acronym": "TW"},
                "machine_name": "ARMORY-PC",
            },
            api_base="http://127.0.0.1:8000/api",
            machine_id="machine-guid",
            machine_name="ARMORY-PC",
        )

    assert services.enrollment_required() is False
    with db.session_scope() as session:
        assert db.get_setting(session, "enrollment_unit_id") == "10"
        assert db.get_setting(session, "enrollment_unit_acronym") == "TW"
        assert db.get_setting(session, "enrollment_installation_id") == "5"
        assert db.get_setting(session, "enrollment_machine_id") == "machine-guid"
        assert db.get_setting(session, "api_base") == "http://127.0.0.1:8000/api"


def test_existing_local_installation_is_not_locked_out_after_upgrade(base_data):
    assert services.enrollment_required() is False


def test_the_activated_unit_cannot_be_changed_during_local_setup(database):
    with db.session_scope() as session:
        services.record_enrollment(
            session,
            {
                "activated": True,
                "activated_at": "2026-11-30T10:00:00+08:00",
                "installation_id": 5,
                "download_id": 8,
                "unit": {"id": 10, "name": "Test Wing", "acronym": "TW"},
            },
        )
        services.create_initial_admin(
            session,
            username="admin",
            display_name="Test Administrator",
            password="StrongPass123",
            unit_name="A Different Unit",
            unit_acronym="OTHER",
        )

        unit = services.local_armory_unit(session)
        assert unit is not None
        assert unit.name == "Test Wing"
        assert unit.acronym == "TW"


class _Response:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self.ok = 200 <= status_code < 300
        self._payload = payload if payload is not None else {}
        self.content = b"{}"

    def json(self):
        return self._payload


def test_activate_enrollment_posts_the_token_and_machine_identity():
    client = api_client.TowemsClient("http://127.0.0.1:8000/api")
    calls = []

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return _Response(
            payload={
                "activated": True,
                "activated_at": "2026-11-30T10:00:00+08:00",
                "installation_id": 5,
                "download_id": 8,
                "unit": {"id": 10, "name": "Test Wing", "acronym": "TW"},
                "machine_name": "ARMORY-PC",
            }
        )

    client.session.post = fake_post
    result = client.activate_enrollment(
        "signed-token",
        machine_id="machine-guid",
        machine_name="ARMORY-PC",
        app_version="1.0.0",
    )

    assert result["activated"] is True
    assert result["unit"]["id"] == 10
    url, kwargs = calls[0]
    assert url == "http://127.0.0.1:8000/api/armory/desktop-installer/activate/"
    assert kwargs["json"] == {
        "token": "signed-token",
        "machine_id": "machine-guid",
        "machine_name": "ARMORY-PC",
        "app_version": "1.0.0",
    }


def test_activate_enrollment_surfaces_a_rejected_token():
    client = api_client.TowemsClient("http://127.0.0.1:8000/api")
    client.session.post = lambda *args, **kwargs: _Response(
        status_code=400,
        payload={"detail": "This activation token is invalid, expired, or has already been used."},
    )

    with pytest.raises(api_client.ApiError) as error:
        client.activate_enrollment("used-token", machine_id="machine-guid")

    assert "already been used" in str(error.value)
    assert error.value.status == 400
