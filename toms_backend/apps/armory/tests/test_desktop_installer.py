"""The desktop installer is issued once per armory unit.

These tests exercise the real armory API with a small stand-in build file. The
point of the workflow is that the Logistics Officer's download is registered to
the unit, then locked until an Administrator approves another release.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.conf import settings
from django.core import signing
from django.test import Client
from rest_framework.test import APIClient

from apps.armory import desktop_installer
from apps.armory.models import (
    ArmoryAuditLog,
    ArmoryDesktopDownload,
    ArmoryDesktopEnrollmentToken,
    ArmoryDesktopInstallation,
)
from apps.command.models import UnitAppointment
from apps.core import timeutils
from apps.core.factories import make_user
from apps.ops.models import AuditLog, Notification

pytestmark = pytest.mark.django_db

METADATA_URL = "/api/armory/desktop-installer/"
DOWNLOAD_URL = "/api/armory/desktop-installer/download/"
TOKEN_URL = "/api/armory/desktop-installer/enrollment-token/"
ACTIVATE_URL = "/api/armory/desktop-installer/activate/"
REQUEST_URL = "/api/armory/desktop-installer/request/"
DECIDE_URL = "/api/armory/desktop-installer/decide/"


@pytest.fixture()
def installer_file(tmp_path, settings):
    path = tmp_path / "TOWEMS-Armory-Setup.exe"
    path.write_bytes(b"MZ-sample-armory-installer")
    settings.ARMORY_DESKTOP_INSTALLER_PATH = path
    settings.ARMORY_DESKTOP_INSTALLER_VERSION = "9.9.9"
    return path


def _download(client):
    # POST, not GET: fetching the file has side effects (it consumes the
    # unit's entitlement) and must pass the same CSRF check as other writes.
    return client.post(DOWNLOAD_URL)


def _issue_token(client):
    response = client.post(TOKEN_URL, {}, format="json")
    assert response.status_code == 200, response.content
    return response.json()["token"]


def _activate(token, *, machine_id="workstation-01"):
    return APIClient().post(
        ACTIVATE_URL,
        {
            "token": token,
            "machine_id": machine_id,
            "machine_name": "Armory Workstation 01",
            "app_version": "1.0.0",
        },
        format="json",
    )


def test_download_response_is_a_browser_streamed_attachment(
    as_user, logistics, installer_file
):
    response = _download(as_user(logistics))

    assert response.status_code == 200
    assert response["Content-Type"] == "application/octet-stream"
    assert response["Content-Disposition"] == (
        'attachment; filename="TOWEMS-Armory-Setup.exe"'
    )
    assert response["Cache-Control"] == "private, no-store"
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response["Content-Length"] == str(installer_file.stat().st_size)
    assert response.streaming is True
    assert b"".join(response.streaming_content) == installer_file.read_bytes()


def test_download_accepts_a_form_csrf_token_and_stays_locked(
    logistics, installer_file, settings
):
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(logistics)

    without_token = strict.post(DOWNLOAD_URL)
    assert without_token.status_code == 403

    assert strict.get("/api/auth/csrf/").status_code == 200
    token = strict.cookies[settings.CSRF_COOKIE_NAME].value
    # The native form posts multipart data, which is the body DRF's session
    # authentication parses before enforcing the CSRF token.
    allowed = strict.post(DOWNLOAD_URL, {"csrfmiddlewaretoken": token})
    assert allowed.status_code == 200, allowed.content
    assert b"".join(allowed.streaming_content) == installer_file.read_bytes()

    relocked = strict.post(DOWNLOAD_URL, {"csrfmiddlewaretoken": token})
    assert relocked.status_code == 403
    assert "already downloaded" in relocked.json()["detail"].lower()


def test_logistics_download_is_registered_to_the_unit(
    as_user, logistics, unit, installer_file
):
    client = as_user(logistics)
    response = client.get(METADATA_URL)
    assert response.status_code == 200
    body = response.json()
    assert body["viewer"]["is_logistics_officer"] is True
    assert body["viewer"]["unit"]["id"] == unit.id
    assert body["installer"]["available"] is True
    assert body["installer"]["version"] == "9.9.9"
    assert body["installation"]["status"] == "available"
    assert body["installation"]["can_download"] is True

    # A GET must not be able to consume the unit's entitlement (prefetch,
    # embedded image, shared link).
    assert client.get(DOWNLOAD_URL).status_code == 405

    download = _download(client)
    assert download.status_code == 200
    assert download["Content-Disposition"].startswith("attachment;")
    assert b"".join(download.streaming_content) == b"MZ-sample-armory-installer"

    installation = ArmoryDesktopInstallation.objects.get(unit=unit)
    assert installation.downloaded_by_id == logistics.id
    assert installation.download_count == 1
    assert installation.downloaded_at is not None
    download_row = ArmoryDesktopDownload.objects.get()
    assert download_row.unit_id == unit.id
    assert download_row.downloaded_by_id == logistics.id
    assert download_row.kind == ArmoryDesktopDownload.KIND_FIRST
    assert download_row.installer_version == "9.9.9"
    assert ArmoryAuditLog.objects.filter(
        action="desktop_installer_downloaded",
        entity_type="armory_desktop_installation",
        actor_id=logistics.id,
    ).exists()

    after = client.get(METADATA_URL).json()
    assert after["installation"]["status"] == "downloaded"
    assert after["installation"]["can_download"] is False
    assert after["installation"]["can_request"] is True
    assert "already downloaded" in after["installation"]["block_reason"].lower()

    locked = _download(client)
    assert locked.status_code == 403
    assert "already downloaded" in locked.json()["detail"].lower()


def test_only_the_logistics_officer_can_download(
    as_user, admin, commander, safety, creator, installer_file
):
    for user in (commander, safety, creator):
        assert as_user(user).get(METADATA_URL).status_code == 403
        assert _download(as_user(user)).status_code == 403

    admin_client = as_user(admin)
    metadata = admin_client.get(METADATA_URL)
    assert metadata.status_code == 200
    assert metadata.json()["viewer"]["is_administrator"] is True
    assert metadata.json()["viewer"]["can_download"] is False
    assert _download(admin_client).status_code == 403
    assert not ArmoryDesktopInstallation.objects.exists()


def test_redownload_needs_an_administrator_and_is_consumed_once(
    as_user, logistics, admin, unit, installer_file
):
    officer = as_user(logistics)
    assert _download(officer).status_code == 200

    request = officer.post(
        REQUEST_URL,
        {"reason": "The armory workstation was replaced after a hardware failure."},
        format="json",
    )
    assert request.status_code == 200
    body = request.json()
    assert body["installation"]["status"] == "request_pending"
    assert body["installation"]["can_download"] is False
    assert body["installation"]["can_request"] is False
    assert "waiting for the administrator" in body["installation"]["block_reason"].lower()
    assert _download(officer).status_code == 403

    admin_client = as_user(admin)
    admin_metadata = admin_client.get(METADATA_URL).json()
    pending = admin_metadata["pending_requests"]
    assert len(pending) == 1
    assert pending[0]["unit"]["id"] == unit.id
    assert pending[0]["requested_by_id"] == logistics.id
    assert "hardware failure" in pending[0]["reason"]
    assert Notification.objects.filter(
        recipient_id=admin.id,
        related_type="armory_desktop_installation",
        action_status=Notification.ACTION_OPEN,
    ).exists()

    decision = admin_client.post(
        DECIDE_URL,
        {
            "installation": pending[0]["id"],
            "approve": True,
            "note": "Replacement workstation confirmed.",
        },
        format="json",
    )
    assert decision.status_code == 200
    assert decision.json()["pending_requests"] == []
    assert decision.json()["installations"][0]["status"] == "approved"
    assert Notification.objects.filter(
        recipient_id=logistics.id,
        title__icontains="re-download approved",
    ).exists()
    assert not Notification.objects.filter(
        recipient_id=admin.id,
        related_type="armory_desktop_installation",
        action_status=Notification.ACTION_OPEN,
    ).exists()

    approved = officer.get(METADATA_URL).json()
    assert approved["installation"]["status"] == "approved"
    assert approved["installation"]["can_download"] is True
    assert approved["installation"]["can_request"] is False

    second = _download(officer)
    assert second.status_code == 200
    installation = ArmoryDesktopInstallation.objects.get(unit=unit)
    assert installation.download_count == 2
    assert installation.redownload_approved_at is None
    assert installation.redownload_requested_at is None
    assert ArmoryDesktopDownload.objects.filter(
        kind=ArmoryDesktopDownload.KIND_REDOWNLOAD
    ).exists()

    relocked = officer.get(METADATA_URL).json()
    assert relocked["installation"]["status"] == "downloaded"
    assert relocked["installation"]["can_download"] is False
    assert _download(officer).status_code == 403


def test_a_declined_request_can_be_submitted_again(
    as_user, logistics, admin, installer_file
):
    officer = as_user(logistics)
    assert _download(officer).status_code == 200
    assert (
        officer.post(
            REQUEST_URL, {"reason": "Replacement laptop required."}, format="json"
        ).status_code
        == 200
    )
    installation = ArmoryDesktopInstallation.objects.get()
    decision = as_user(admin).post(
        DECIDE_URL,
        {
            "installation": installation.id,
            "approve": False,
            "note": "Use the existing workstation until the next quarter.",
        },
        format="json",
    )
    assert decision.status_code == 200
    denied = officer.get(METADATA_URL).json()
    assert denied["installation"]["status"] == "denied"
    assert denied["installation"]["can_request"] is True
    assert "declined" in denied["installation"]["block_reason"].lower()
    assert _download(officer).status_code == 403

    again = officer.post(
        REQUEST_URL,
        {"reason": "The existing workstation no longer powers on."},
        format="json",
    )
    assert again.status_code == 200
    assert again.json()["installation"]["status"] == "request_pending"


def test_only_an_administrator_can_decide(as_user, logistics, admin, installer_file):
    officer = as_user(logistics)
    assert _download(officer).status_code == 200
    assert (
        officer.post(
            REQUEST_URL, {"reason": "Replacement needed."}, format="json"
        ).status_code
        == 200
    )
    installation = ArmoryDesktopInstallation.objects.get()
    denied = officer.post(
        DECIDE_URL,
        {"installation": installation.id, "approve": True},
        format="json",
    )
    assert denied.status_code == 403

    approved = as_user(admin).post(
        DECIDE_URL,
        {"installation": installation.id, "approve": True},
        format="json",
    )
    assert approved.status_code == 200


def test_the_token_issue_audit_fits_the_action_column(
    as_user, logistics, installer_file
):
    """``core_audit_log.action`` is 40 characters; a longer value aborts the
    transaction on PostgreSQL and loses the token row it was auditing."""
    officer = as_user(logistics)
    assert _download(officer).status_code == 200
    _issue_token(officer)

    action = "desktop_installer_token_issued"
    assert len(action) <= AuditLog._meta.get_field("action").max_length
    assert ArmoryAuditLog.objects.filter(action=action).exists()
    assert AuditLog.objects.filter(action=action).exists()


def test_approving_locks_only_the_installation_row(
    as_user, logistics, admin, installer_file, monkeypatch
):
    """PostgreSQL refuses FOR UPDATE on the nullable side of an outer join.

    ``redownload_requested_by`` is nullable, so the decision must lock only the
    installation row instead of every table the query joins.
    """
    officer = as_user(logistics)
    assert _download(officer).status_code == 200
    assert (
        officer.post(
            REQUEST_URL, {"reason": "Replacement needed."}, format="json"
        ).status_code
        == 200
    )
    installation = ArmoryDesktopInstallation.objects.get()

    calls: list[dict] = []
    real = ArmoryDesktopInstallation.objects.select_for_update

    def spy(*args, **kwargs):
        calls.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(
        ArmoryDesktopInstallation.objects, "select_for_update", spy
    )
    approved = as_user(admin).post(
        DECIDE_URL,
        {"installation": installation.id, "approve": True},
        format="json",
    )

    assert approved.status_code == 200, approved.content
    assert calls == [{"of": ("self",)}]


def test_an_administrator_cannot_approve_their_own_request(
    as_user, admin, unit, installer_file
):
    UnitAppointment.objects.create(
        unit=unit, user=admin, role="logistics_officer", is_active=True
    )
    client = as_user(admin)
    assert _download(client).status_code == 200
    assert (
        client.post(
            REQUEST_URL, {"reason": "Replacement needed."}, format="json"
        ).status_code
        == 200
    )
    installation = ArmoryDesktopInstallation.objects.get()
    decision = client.post(
        DECIDE_URL,
        {"installation": installation.id, "approve": True},
        format="json",
    )
    assert decision.status_code == 403
    assert "another administrator" in decision.json()["detail"].lower()


def test_a_missing_published_build_is_refused_without_recording(
    as_user, logistics, unit, tmp_path, settings
):
    settings.ARMORY_DESKTOP_INSTALLER_PATH = tmp_path / "missing-setup.exe"
    client = as_user(logistics)
    metadata = client.get(METADATA_URL)
    assert metadata.status_code == 200
    assert metadata.json()["installer"]["available"] is False
    assert metadata.json()["installation"]["can_download"] is False
    assert "not been published" in metadata.json()["installation"]["block_reason"]

    response = _download(client)
    assert response.status_code == 503
    assert not ArmoryDesktopInstallation.objects.exists()
    assert not ArmoryDesktopDownload.objects.exists()


def test_a_logistics_officer_only_manages_their_own_unit(
    as_user, logistics, other_unit, installer_file
):
    other = make_user(unit=other_unit, authority="Creator")
    UnitAppointment.objects.create(
        unit=other_unit, user=other, role="logistics_officer", is_active=True
    )
    other_client = as_user(other)
    metadata = other_client.get(METADATA_URL).json()
    assert metadata["viewer"]["unit"]["id"] == other_unit.id
    assert metadata["viewer"]["can_download"] is True

    assert _download(other_client).status_code == 200
    registration = ArmoryDesktopInstallation.objects.get()
    assert registration.unit_id == other_unit.id
    assert not ArmoryDesktopInstallation.objects.filter(
        unit_id=logistics.unit_id
    ).exists()


def test_enrollment_token_is_signed_and_redeemed_exactly_once(
    as_user, logistics, unit, installer_file
):
    officer = as_user(logistics)
    assert _download(officer).status_code == 200

    issued = officer.post(TOKEN_URL, {}, format="json")
    assert issued.status_code == 200
    assert issued["Cache-Control"] == "no-store"
    body = issued.json()
    token = body["token"]
    assert body["unit"]["id"] == unit.id
    assert body["installation_id"] == ArmoryDesktopInstallation.objects.get().id
    assert body["expires_at"]

    payload = signing.loads(
        token,
        salt=desktop_installer.ENROLLMENT_SIGNING_SALT,
        key=settings.SECRET_KEY,
    )
    assert payload["unit"] == unit.id
    assert payload["installation"] == body["installation_id"]
    assert payload["download"] == body["download_id"]
    token_row = ArmoryDesktopEnrollmentToken.objects.get()
    assert token_row.token_hash != token
    assert len(token_row.token_hash) == 64

    # The fresh desktop app has no TOWEMS session yet. The signed bearer token
    # is the whole authorization for this request.
    activated = _activate(token)
    assert activated.status_code == 200, activated.content
    activated_body = activated.json()
    assert activated_body["activated"] is True
    assert activated_body["unit"]["id"] == unit.id
    assert activated_body["installation_id"] == body["installation_id"]
    token_row.refresh_from_db()
    assert token_row.used_at is not None
    assert token_row.machine_id == "workstation-01"
    assert token_row.machine_name == "Armory Workstation 01"
    assert token_row.app_version == "1.0.0"
    assert ArmoryAuditLog.objects.filter(
        action="desktop_installer_enrolled",
        entity_type="armory_desktop_installation",
    ).exists()

    replay = _activate(token)
    assert replay.status_code == 400
    assert "already been used" in replay.json()["detail"].lower()

    after = officer.get(METADATA_URL).json()
    assert after["installation"]["activation"]["status"] == "activated"
    assert after["installation"]["activation"]["machine_name"] == (
        "Armory Workstation 01"
    )
    refused = officer.post(TOKEN_URL, {}, format="json")
    assert refused.status_code == 400
    assert "already been activated" in refused.json()["detail"].lower()


def test_tampered_and_expired_tokens_are_rejected(
    as_user, logistics, installer_file
):
    officer = as_user(logistics)
    assert _download(officer).status_code == 200
    token = _issue_token(officer)

    tampered = token[:-1] + ("A" if token[-1] != "A" else "B")
    rejected = _activate(tampered)
    assert rejected.status_code == 400
    assert not ArmoryDesktopEnrollmentToken.objects.get().used_at

    token_row = ArmoryDesktopEnrollmentToken.objects.get()
    token_row.expires_at = timeutils.now() - timedelta(seconds=1)
    token_row.save(update_fields=["expires_at"])
    expired = _activate(token)
    assert expired.status_code == 400
    assert "expired" in expired.json()["detail"].lower()
    assert not ArmoryDesktopEnrollmentToken.objects.get().used_at


def test_issuing_a_new_token_replaces_the_previous_unused_token(
    as_user, logistics, installer_file
):
    officer = as_user(logistics)
    assert _download(officer).status_code == 200
    first = _issue_token(officer)
    second = _issue_token(officer)

    assert first != second
    assert _activate(first).status_code == 400
    assert _activate(second).status_code == 200


def test_a_new_download_supersedes_the_previous_token(
    as_user, logistics, admin, unit, installer_file
):
    officer = as_user(logistics)
    assert _download(officer).status_code == 200
    first = _issue_token(officer)

    assert (
        officer.post(
            REQUEST_URL, {"reason": "Replacement workstation required."}, format="json"
        ).status_code
        == 200
    )
    installation = ArmoryDesktopInstallation.objects.get()
    assert (
        as_user(admin)
        .post(
            DECIDE_URL,
            {"installation": installation.id, "approve": True},
            format="json",
        )
        .status_code
        == 200
    )
    assert _download(officer).status_code == 200
    second = _issue_token(officer)

    superseded = _activate(first)
    assert superseded.status_code == 400
    assert "superseded" in superseded.json()["detail"].lower()
    assert _activate(second).status_code == 200


def test_activation_requires_a_valid_token_and_machine_id(
    as_user, logistics, installer_file
):
    officer = as_user(logistics)
    assert _download(officer).status_code == 200
    token = _issue_token(officer)

    missing = APIClient().post(
        ACTIVATE_URL,
        {"token": token, "machine_id": ""},
        format="json",
    )
    assert missing.status_code == 400

    malformed = APIClient().post(
        ACTIVATE_URL,
        {"token": "not-a-signed-token", "machine_id": "workstation-01"},
        format="json",
    )
    assert malformed.status_code == 400
    assert not ArmoryDesktopEnrollmentToken.objects.get().used_at


def test_only_the_logistics_officer_can_issue_an_enrollment_token(
    as_user, admin, commander, creator, installer_file
):
    for user in (admin, commander, creator):
        response = as_user(user).post(TOKEN_URL, {}, format="json")
        assert response.status_code == 403
    assert not ArmoryDesktopEnrollmentToken.objects.exists()


def test_an_enrollment_token_cannot_be_issued_before_download(
    as_user, logistics
):
    response = as_user(logistics).post(TOKEN_URL, {}, format="json")
    assert response.status_code == 400
    assert "download the installer" in response.json()["detail"].lower()
    assert not ArmoryDesktopEnrollmentToken.objects.exists()
