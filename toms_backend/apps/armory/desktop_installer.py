"""Controlled distribution of the TOWEMS Armory Desktop installer.

The installer is a large Windows executable that must not be a public static
file. Distribution is deliberately unit-based:

* only the unit's Logistics Officer may download it;
* the first download creates the unit's installation record and locks the
  link;
* every download is recorded against the unit;
* a further download needs an Administrator's approval, requested from the
  same Armory Management screen;
* each newest download can issue one signed, single-use activation token,
  which a fresh desktop installation redeems before local setup.

The token is delivered separately from the executable. Copying the installer
alone therefore creates an installation that cannot be activated without an
unused token for that unit. The server stores only the token hash and consumes
it atomically on the first successful activation.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core import signing
from django.db import transaction

from apps.accounts.models import User
from apps.command.models import UnitAppointment
from apps.core import roles, timeutils
from apps.core.audit import snapshot
from apps.legacy.models import Unit
from apps.ops.notifications import complete_action, notify, notify_many

from .models import (
    ArmoryDesktopDownload,
    ArmoryDesktopEnrollmentToken,
    ArmoryDesktopInstallation,
)
from .services import _audit

STATUS_AVAILABLE = "available"
STATUS_DOWNLOADED = "downloaded"
STATUS_REQUEST_PENDING = "request_pending"
STATUS_APPROVED = "approved"
STATUS_DENIED = "denied"

STATUS_LABELS = {
    STATUS_AVAILABLE: "Ready to download",
    STATUS_DOWNLOADED: "Downloaded — link locked",
    STATUS_REQUEST_PENDING: "Re-download requested",
    STATUS_APPROVED: "Re-download approved",
    STATUS_DENIED: "Re-download declined",
}

INSTALLER_FALLBACK_NAME = "TOWEMS-Armory-Setup.exe"
NOTIFICATION_RELATED_TYPE = "armory_desktop_installation"
ARMORY_SCREEN_URL = "/armory?tab=desktop"
ENROLLMENT_SIGNING_SALT = "armory.desktop.enrollment"
ENROLLMENT_DEFAULT_TTL_DAYS = 30


class DesktopInstallerError(Exception):
    """A rule violation shown to the operator."""


class DesktopInstallerForbidden(DesktopInstallerError):
    """The caller does not hold the post required for this action."""


class DesktopInstallerUnavailable(DesktopInstallerError):
    """The published installer file is not present on this server."""


class DesktopEnrollmentError(DesktopInstallerError):
    """An activation token is invalid, expired, superseded or already used."""


# ---------------------------------------------------------------------------
# Viewer and package helpers
# ---------------------------------------------------------------------------


def logistics_appointment(user):
    """The caller's active Logistics Officer post, if any.

    The post - not ``user.unit`` - is authoritative: a detached-service
    appointment must register the installer to the unit the officer serves,
    and an account without the post cannot download it.
    """
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    return (
        UnitAppointment.objects.select_related("unit")
        .filter(
            user_id=user.id,
            role=roles.ROLE_LOGISTICS_OFFICER,
            is_active=True,
            unit__is_active=True,
        )
        .order_by("unit_id")
        .first()
    )


def logistics_unit(user):
    appointment = logistics_appointment(user)
    return appointment.unit if appointment else None


def is_administrator(user) -> bool:
    """Account administration is the Administrator's seat.

    The capability is not delegable and no unit post grants it, so it does not
    leak to a Logistics Officer or an acting commander.
    """
    return bool(
        user is not None
        and getattr(user, "is_authenticated", False)
        and roles.has_capability(user, roles.CAP_MANAGE_USERS)
    )


def installer_path() -> Path:
    return Path(settings.ARMORY_DESKTOP_INSTALLER_PATH)


def installer_info() -> dict:
    path = installer_path()
    try:
        stat = path.stat()
    except OSError:
        stat = None
    available = bool(stat is not None and path.is_file())
    return {
        "available": available,
        "filename": path.name or INSTALLER_FALLBACK_NAME,
        "version": str(settings.ARMORY_DESKTOP_INSTALLER_VERSION or ""),
        "size_bytes": stat.st_size if available else 0,
    }


def _display_name(user) -> str:
    if user is None:
        return ""
    getter = getattr(user, "get_full_name", None)
    if callable(getter):
        value = getter()
        if value:
            return value
    return str(getattr(user, "username", "") or "")


def _unit_label(unit) -> str:
    """The unit's display label without assuming a model method exists."""
    if unit is None:
        return ""
    name = str(getattr(unit, "name", "") or "").strip()
    acronym = str(getattr(unit, "acronym", "") or "").strip()
    return f"{acronym} — {name}" if acronym and name else (acronym or name)


def _unit_payload(unit) -> dict | None:
    if unit is None:
        return None
    return {
        "id": unit.id,
        "name": unit.name,
        "acronym": unit.acronym,
        "label": _unit_label(unit),
    }


def _enrollment_ttl_days() -> int:
    try:
        value = int(
            getattr(
                settings,
                "ARMORY_DESKTOP_ENROLLMENT_TOKEN_TTL_DAYS",
                ENROLLMENT_DEFAULT_TTL_DAYS,
            )
        )
    except (TypeError, ValueError):
        value = ENROLLMENT_DEFAULT_TTL_DAYS
    return max(1, value)


def _enrollment_signing_key() -> str:
    """Use a dedicated key when configured, otherwise Django's SECRET_KEY."""
    return str(
        getattr(settings, "ARMORY_DESKTOP_ENROLLMENT_SIGNING_KEY", "")
        or settings.SECRET_KEY
    )


def _enrollment_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _latest_download(installation: ArmoryDesktopInstallation):
    return (
        installation.downloads.select_related("enrollment_token")
        .order_by("-downloaded_at", "-id")
        .first()
    )


def _activation_payload(installation: ArmoryDesktopInstallation | None) -> dict | None:
    if installation is None:
        return None
    download = _latest_download(installation)
    if download is None:
        return None
    token = getattr(download, "enrollment_token", None)
    if token is None:
        return {"status": "not_issued"}
    if token.used_at is not None:
        return {
            "status": "activated",
            "activated_at": token.used_at,
            "expires_at": token.expires_at,
            "machine_id": token.machine_id,
            "machine_name": token.machine_name,
            "app_version": token.app_version,
        }
    return {
        "status": "token_issued",
        "issued_at": token.issued_at,
        "expires_at": token.expires_at,
    }


def installation_status(installation: ArmoryDesktopInstallation | None) -> str:
    if installation is None or installation.downloaded_at is None:
        return STATUS_AVAILABLE
    requested = installation.redownload_requested_at
    approved = installation.redownload_approved_at
    denied = installation.redownload_denied_at
    if approved is not None and (requested is None or approved >= requested):
        return STATUS_APPROVED
    if requested is not None:
        if denied is not None and denied >= requested:
            return STATUS_DENIED
        if approved is None:
            return STATUS_REQUEST_PENDING
    return STATUS_DOWNLOADED


def _block_reason(
    status: str, *, is_logistics: bool, installer_available: bool
) -> str:
    if not is_logistics:
        return "Only the unit's Logistics Officer can download the desktop installer."
    if not installer_available:
        return (
            "The installer package has not been published on the server. "
            "Ask the Administrator to upload the current build."
        )
    if status == STATUS_DOWNLOADED:
        return (
            "This unit has already downloaded its installer. Ask the Administrator "
            "for approval to download it again."
        )
    if status == STATUS_REQUEST_PENDING:
        return "A re-download request is waiting for the Administrator."
    if status == STATUS_DENIED:
        return (
            "The last re-download request was declined. You may submit a new request "
            "with an explanation."
        )
    return ""


def _download_payload(row: ArmoryDesktopDownload) -> dict:
    return {
        "id": row.id,
        "kind": row.kind,
        "kind_label": row.get_kind_display(),
        "downloaded_at": row.downloaded_at,
        "downloaded_by": _display_name(row.downloaded_by),
        "installer_version": row.installer_version,
        "installer_filename": row.installer_filename,
    }


def installation_payload(
    installation: ArmoryDesktopInstallation | None,
    *,
    unit,
    is_logistics: bool,
    installer_available: bool,
) -> dict | None:
    if unit is None:
        return None
    status = installation_status(installation)
    can_download = bool(
        is_logistics
        and installer_available
        and status in {STATUS_AVAILABLE, STATUS_APPROVED}
    )
    can_request = bool(
        is_logistics and status in {STATUS_DOWNLOADED, STATUS_DENIED}
    )
    return {
        "id": installation.id if installation else None,
        "unit": _unit_payload(unit),
        "status": status,
        "status_label": STATUS_LABELS.get(status, status),
        "can_download": can_download,
        "can_request": can_request,
        "block_reason": _block_reason(
            status,
            is_logistics=is_logistics,
            installer_available=installer_available,
        ),
        "downloaded_at": installation.downloaded_at if installation else None,
        "downloaded_by": _display_name(installation.downloaded_by)
        if installation
        else "",
        "download_count": installation.download_count if installation else 0,
        "last_downloaded_at": installation.last_downloaded_at
        if installation
        else None,
        "last_downloaded_by": _display_name(installation.last_downloaded_by)
        if installation
        else "",
        "redownload_requested_at": installation.redownload_requested_at
        if installation
        else None,
        "redownload_requested_by": _display_name(
            installation.redownload_requested_by
        )
        if installation
        else "",
        "redownload_request_reason": installation.redownload_request_reason
        if installation
        else "",
        "redownload_approved_at": installation.redownload_approved_at
        if installation
        else None,
        "redownload_approved_by": _display_name(installation.redownload_approved_by)
        if installation
        else "",
        "redownload_approval_note": installation.redownload_approval_note
        if installation
        else "",
        "redownload_denied_at": installation.redownload_denied_at
        if installation
        else None,
        "redownload_denied_by": _display_name(installation.redownload_denied_by)
        if installation
        else "",
        "redownload_denial_note": installation.redownload_denial_note
        if installation
        else "",
        "activation": _activation_payload(installation),
    }


def _admin_request_payload(installation: ArmoryDesktopInstallation) -> dict:
    status = installation_status(installation)
    return {
        "id": installation.id,
        "unit": _unit_payload(installation.unit),
        "status": status,
        "status_label": STATUS_LABELS.get(status, status),
        "requested_at": installation.redownload_requested_at,
        "requested_by": _display_name(installation.redownload_requested_by),
        "requested_by_id": installation.redownload_requested_by_id,
        "reason": installation.redownload_request_reason,
        "downloaded_at": installation.downloaded_at,
        "last_downloaded_at": installation.last_downloaded_at,
        "last_downloaded_by": _display_name(installation.last_downloaded_by),
        "download_count": installation.download_count,
    }


def _admin_installation_payload(installation: ArmoryDesktopInstallation) -> dict:
    status = installation_status(installation)
    return {
        "id": installation.id,
        "unit": _unit_payload(installation.unit),
        "status": status,
        "status_label": STATUS_LABELS.get(status, status),
        "downloaded_at": installation.downloaded_at,
        "downloaded_by": _display_name(installation.downloaded_by),
        "download_count": installation.download_count,
        "last_downloaded_at": installation.last_downloaded_at,
        "last_downloaded_by": _display_name(installation.last_downloaded_by),
    }


def metadata(user) -> dict:
    """Everything the Armory Management Desktop App panel needs.

    A Logistics Officer sees only their own unit. An Administrator sees the
    approval queue and every registered unit installation. A caller holding
    neither is refused rather than shown an empty page.
    """
    appointment = logistics_appointment(user)
    administrator = is_administrator(user)
    if appointment is None and not administrator:
        raise DesktopInstallerForbidden(
            "Only the Logistics Officer or an Administrator may manage the "
            "desktop installer."
        )

    unit = appointment.unit if appointment else None
    info = installer_info()
    installation = None
    if unit is not None:
        installation = (
            ArmoryDesktopInstallation.objects.select_related(
                "unit",
                "downloaded_by",
                "last_downloaded_by",
                "redownload_requested_by",
                "redownload_approved_by",
                "redownload_denied_by",
            )
            .filter(unit=unit)
            .first()
        )
    payload = installation_payload(
        installation,
        unit=unit,
        is_logistics=bool(appointment),
        installer_available=info["available"],
    )

    downloads = []
    if installation is not None:
        downloads = [
            _download_payload(row)
            for row in installation.downloads.select_related("downloaded_by").all()[:20]
        ]
    elif administrator:
        downloads = [
            {
                **_download_payload(row),
                "unit": _unit_payload(row.unit),
            }
            for row in ArmoryDesktopDownload.objects.select_related(
                "unit", "downloaded_by"
            ).all()[:50]
        ]

    pending_requests: list[dict] = []
    installations: list[dict] = []
    if administrator:
        rows = list(
            ArmoryDesktopInstallation.objects.select_related(
                "unit",
                "downloaded_by",
                "last_downloaded_by",
                "redownload_requested_by",
            ).all()
        )
        pending_requests = [
            _admin_request_payload(row)
            for row in rows
            if installation_status(row) == STATUS_REQUEST_PENDING
        ]
        pending_requests.sort(
            key=lambda item: item["requested_at"] or timeutils.now()
        )
        installations = [_admin_installation_payload(row) for row in rows]

    return {
        "viewer": {
            "is_logistics_officer": bool(appointment),
            "is_administrator": administrator,
            "unit": _unit_payload(unit) if unit else None,
            "can_download": bool(payload and payload["can_download"]),
            "can_request": bool(payload and payload["can_request"]),
        },
        "installer": info,
        "installation": payload,
        "downloads": downloads,
        "pending_requests": pending_requests,
        "installations": installations,
    }


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------


def _request_ip(request) -> str:
    if request is None:
        return ""
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return (
        forwarded.split(",")[0].strip()
        or request.META.get("REMOTE_ADDR", "")
        or ""
    )[:64]


def _request_agent(request) -> str:
    if request is None:
        return ""
    return str(request.META.get("HTTP_USER_AGENT", ""))[:400]


def _audit_fields(installation: ArmoryDesktopInstallation) -> list[str]:
    return [
        "unit_id",
        "downloaded_at",
        "downloaded_by_id",
        "download_count",
        "last_downloaded_at",
        "last_downloaded_by_id",
        "redownload_requested_at",
        "redownload_requested_by_id",
        "redownload_request_reason",
        "redownload_approved_at",
        "redownload_approved_by_id",
        "redownload_approval_note",
        "redownload_denied_at",
        "redownload_denied_by_id",
        "redownload_denial_note",
    ]


def _notify_administrators(
    installation: ArmoryDesktopInstallation, requester, reason: str
) -> None:
    administrators = User.objects.filter(
        authority=roles.BASE_ADMIN, is_active=True
    ).only("id")
    unit = installation.unit
    notify_many(
        administrators,
        title="Desktop installer re-download requested",
        message=(
            f"{_unit_label(unit)} requested another TOWEMS Armory Desktop installer. "
            f"Reason: {reason}"
        ),
        level="warning",
        category="armory",
        related=(NOTIFICATION_RELATED_TYPE, installation.pk),
        actor=requester,
        priority="normal",
        requires_action=True,
        action_label="Review re-download request",
        action_url=ARMORY_SCREEN_URL,
    )


def _notify_requester(
    installation: ArmoryDesktopInstallation,
    *,
    approved: bool,
    note: str,
    actor,
) -> None:
    requester = installation.redownload_requested_by
    if requester is None:
        return
    unit = installation.unit
    if approved:
        title = "Desktop installer re-download approved"
        message = (
            f"{_unit_label(unit)} may download the TOWEMS Armory Desktop installer once. "
            "Open Armory Management → Desktop App."
        )
        level = "info"
    else:
        title = "Desktop installer re-download declined"
        message = (
            f"The re-download request for {_unit_label(unit)} was declined."
            + (f" Note: {note}" if note else "")
        )
        level = "warning"
    notify(
        requester,
        title=title,
        message=message,
        level=level,
        category="armory",
        related=(NOTIFICATION_RELATED_TYPE, installation.pk),
        actor=actor,
        priority="normal",
        action_url=ARMORY_SCREEN_URL,
    )


def request_redownload(user, reason: str, request=None) -> ArmoryDesktopInstallation:
    appointment = logistics_appointment(user)
    if appointment is None:
        raise DesktopInstallerForbidden(
            "Only a unit's Logistics Officer may request a desktop installer."
        )
    reason = str(reason or "").strip()
    if not reason:
        raise DesktopInstallerError("Give the reason for the re-download request.")

    with transaction.atomic():
        unit = Unit.objects.select_for_update().get(pk=appointment.unit_id)
        installation = (
            ArmoryDesktopInstallation.objects.select_for_update()
            .filter(unit=unit)
            .first()
        )
        if installation is None or installation.downloaded_at is None:
            raise DesktopInstallerError(
                "This unit has not downloaded the desktop installer yet."
            )
        status = installation_status(installation)
        if status == STATUS_REQUEST_PENDING:
            raise DesktopInstallerError(
                "A re-download request is already waiting for the Administrator."
            )
        if status == STATUS_APPROVED:
            raise DesktopInstallerError(
                "A re-download is already approved. Download it before requesting again."
            )
        before = snapshot(installation, _audit_fields(installation))
        now = timeutils.now()
        installation.redownload_requested_at = now
        installation.redownload_requested_by = user
        installation.redownload_request_reason = reason
        installation.redownload_approved_at = None
        installation.redownload_approved_by = None
        installation.redownload_approval_note = ""
        installation.redownload_denied_at = None
        installation.redownload_denied_by = None
        installation.redownload_denial_note = ""
        installation.save()
        _audit(
            action="desktop_installer_redownload_requested",
            entity_type="armory_desktop_installation",
            entity_id=installation.pk,
            actor=user,
            before=before,
            after=snapshot(installation, _audit_fields(installation)),
            reference=_unit_label(unit),
            note=reason,
            request=request,
        )

    _notify_administrators(installation, user, reason)
    return installation


def decide_redownload(
    administrator,
    installation_id: int,
    *,
    approve: bool,
    note: str = "",
    request=None,
) -> ArmoryDesktopInstallation:
    if not is_administrator(administrator):
        raise DesktopInstallerForbidden(
            "Only an Administrator may decide a desktop installer request."
        )
    note = str(note or "").strip()

    with transaction.atomic():
        # ``redownload_requested_by`` is nullable, so joining it with
        # ``select_related`` produces a LEFT OUTER JOIN. PostgreSQL refuses to
        # lock the nullable side of an outer join, so lock only this row.
        installation = (
            ArmoryDesktopInstallation.objects.select_for_update(of=("self",))
            .select_related("unit", "redownload_requested_by")
            .filter(pk=installation_id)
            .first()
        )
        if installation is None:
            raise DesktopInstallerError("That installer request no longer exists.")
        if installation_status(installation) != STATUS_REQUEST_PENDING:
            raise DesktopInstallerError("That request is no longer pending.")
        if installation.redownload_requested_by_id == administrator.id:
            raise DesktopInstallerForbidden(
                "Another Administrator must decide your own installer request."
            )
        before = snapshot(installation, _audit_fields(installation))
        now = timeutils.now()
        if approve:
            installation.redownload_approved_at = now
            installation.redownload_approved_by = administrator
            installation.redownload_approval_note = note
            installation.redownload_denied_at = None
            installation.redownload_denied_by = None
            installation.redownload_denial_note = ""
            action = "desktop_installer_redownload_approved"
        else:
            installation.redownload_denied_at = now
            installation.redownload_denied_by = administrator
            installation.redownload_denial_note = note
            installation.redownload_approved_at = None
            installation.redownload_approved_by = None
            installation.redownload_approval_note = ""
            action = "desktop_installer_redownload_denied"
        installation.save()
        _audit(
            action=action,
            entity_type="armory_desktop_installation",
            entity_id=installation.pk,
            actor=administrator,
            before=before,
            after=snapshot(installation, _audit_fields(installation)),
            reference=_unit_label(installation.unit),
            note=note,
            request=request,
        )

    complete_action(
        related_type=NOTIFICATION_RELATED_TYPE,
        related_ids=installation.pk,
        actor=administrator,
        note=note or ("Approved" if approve else "Declined"),
    )
    _notify_requester(
        installation, approved=approve, note=note, actor=administrator
    )
    return installation


def register_download(user, request=None) -> tuple[Path, ArmoryDesktopInstallation, str]:
    """Authorise and record one installer download for the caller's unit.

    The file is opened by the view only after this function returns, so a
    failed authorisation never opens the private path.
    """
    appointment = logistics_appointment(user)
    if appointment is None:
        raise DesktopInstallerForbidden(
            "Only a unit's Logistics Officer may download the desktop installer."
        )
    info = installer_info()
    if not info["available"]:
        raise DesktopInstallerUnavailable(
            "The installer package has not been published on the server."
        )
    path = installer_path()

    with transaction.atomic():
        unit = Unit.objects.select_for_update().get(pk=appointment.unit_id)
        installation, _created = (
            ArmoryDesktopInstallation.objects.select_for_update().get_or_create(
                unit=unit
            )
        )
        status = installation_status(installation)
        if installation.downloaded_at is not None and status != STATUS_APPROVED:
            raise DesktopInstallerError(
                _block_reason(
                    status,
                    is_logistics=True,
                    installer_available=True,
                )
            )
        first = installation.downloaded_at is None
        before = snapshot(installation, _audit_fields(installation))
        now = timeutils.now()
        if first:
            installation.downloaded_at = now
            installation.downloaded_by = user
        installation.last_downloaded_at = now
        installation.last_downloaded_by = user
        installation.download_count = (installation.download_count or 0) + 1
        installation.redownload_requested_at = None
        installation.redownload_requested_by = None
        installation.redownload_request_reason = ""
        installation.redownload_approved_at = None
        installation.redownload_approved_by = None
        installation.redownload_approval_note = ""
        installation.redownload_denied_at = None
        installation.redownload_denied_by = None
        installation.redownload_denial_note = ""
        installation.save()
        kind = (
            ArmoryDesktopDownload.KIND_FIRST
            if first
            else ArmoryDesktopDownload.KIND_REDOWNLOAD
        )
        download = ArmoryDesktopDownload.objects.create(
            installation=installation,
            unit=unit,
            downloaded_by=user,
            downloaded_at=now,
            kind=kind,
            installer_version=info["version"],
            installer_filename=info["filename"],
            ip_address=_request_ip(request),
            user_agent=_request_agent(request),
        )
        _audit(
            action="desktop_installer_downloaded",
            entity_type="armory_desktop_installation",
            entity_id=installation.pk,
            actor=user,
            before=before,
            after={
                **snapshot(installation, _audit_fields(installation)),
                "download_id": download.id,
                "kind": kind,
                "installer_version": info["version"],
            },
            reference=_unit_label(unit),
            note=(
                "First download registered to the unit."
                if first
                else "Administrator-approved re-download."
            ),
            request=request,
        )

    return path, installation, kind


def issue_enrollment_token(user, request=None) -> dict:
    """Issue one signed activation token for the unit's newest download.

    Only hashes are stored. Re-issuing for the same download replaces the
    previous token; a download that has already been activated cannot issue
    another token until the Administrator approves and the officer performs a
    replacement download.
    """
    appointment = logistics_appointment(user)
    if appointment is None:
        raise DesktopInstallerForbidden(
            "Only a unit's Logistics Officer may issue a desktop enrollment token."
        )

    with transaction.atomic():
        unit = Unit.objects.select_for_update().get(pk=appointment.unit_id)
        installation = (
            ArmoryDesktopInstallation.objects.select_for_update()
            .select_related("unit")
            .filter(unit=unit)
            .first()
        )
        if installation is None or installation.downloaded_at is None:
            raise DesktopEnrollmentError(
                "Download the installer before requesting an activation token."
            )
        download = (
            installation.downloads.select_for_update()
            .order_by("-downloaded_at", "-id")
            .first()
        )
        if download is None:
            raise DesktopEnrollmentError(
                "No installer download is available for this unit."
            )

        token_row = (
            ArmoryDesktopEnrollmentToken.objects.select_for_update()
            .filter(download=download)
            .first()
        )
        if token_row is not None and token_row.used_at is not None:
            raise DesktopEnrollmentError(
                "This installer has already been activated. Request a re-download "
                "from the Administrator before activating another workstation."
            )

        now = timeutils.now()
        expires_at = now + timedelta(days=_enrollment_ttl_days())
        nonce = secrets.token_urlsafe(24)

        if token_row is None:
            token_row = ArmoryDesktopEnrollmentToken(
                installation=installation,
                download=download,
                token_hash=_enrollment_token_hash(nonce),
                expires_at=expires_at,
            )
        # The row ID is part of the signed payload, so it must exist before
        # signing. A new row receives its primary key on this save, then the
        # token is signed with that stable ID and saved again.
        token_row.issued_at = now
        token_row.expires_at = expires_at
        token_row.save()

        token = signing.dumps(
            {
                "v": 1,
                "token_id": token_row.pk,
                "installation": installation.pk,
                "unit": unit.pk,
                "download": download.pk,
                "installer_version": download.installer_version,
                "nonce": nonce,
            },
            salt=ENROLLMENT_SIGNING_SALT,
            key=_enrollment_signing_key(),
            compress=True,
        )
        token_row.token_hash = _enrollment_token_hash(token)
        token_row.save(update_fields=["token_hash", "updated_at"])

        _audit(
            # Keep this within core_audit_log.action's 40 characters.
            action="desktop_installer_token_issued",
            entity_type="armory_desktop_installation",
            entity_id=installation.pk,
            actor=user,
            after={
                "download_id": download.pk,
                "token_id": token_row.pk,
                "expires_at": expires_at.isoformat(),
            },
            reference=_unit_label(unit),
            note="Signed one-time enrollment token issued.",
            request=request,
        )

    return {
        "token": token,
        "expires_at": expires_at,
        "installation_id": installation.pk,
        "download_id": download.pk,
        "unit": _unit_payload(unit),
        "installer_version": download.installer_version,
    }


def activate_enrollment(
    token: str,
    *,
    machine_id: str,
    machine_name: str = "",
    app_version: str = "",
    request=None,
) -> dict:
    """Redeem a signed enrollment token exactly once.

    This endpoint is intentionally unauthenticated: the token is the bearer
    credential that activates a fresh desktop install before it has any TOWEMS
    account. It is bound to one unit, one download and one latest installer and
    is invalidated by the first successful activation.
    """
    token = str(token or "").strip()
    if not token:
        raise DesktopEnrollmentError("Enter the activation token.")

    try:
        payload = signing.loads(
            token,
            salt=ENROLLMENT_SIGNING_SALT,
            key=_enrollment_signing_key(),
            max_age=_enrollment_ttl_days() * 86400,
        )
    except signing.SignatureExpired as exc:
        raise DesktopEnrollmentError(
            "This activation token has expired. Ask the Logistics Officer for a new one."
        ) from exc
    except signing.BadSignature as exc:
        raise DesktopEnrollmentError(
            "This activation token is invalid, expired, or has already been used."
        ) from exc

    if not isinstance(payload, dict) or payload.get("v") != 1:
        raise DesktopEnrollmentError(
            "This activation token is invalid, expired, or has already been used."
        )
    try:
        token_id = int(payload["token_id"])
        installation_id = int(payload["installation"])
        unit_id = int(payload["unit"])
        download_id = int(payload["download"])
    except (KeyError, TypeError, ValueError) as exc:
        raise DesktopEnrollmentError(
            "This activation token is invalid, expired, or has already been used."
        ) from exc

    with transaction.atomic():
        # Lock in the same order as download and token issuance: installation,
        # then token. This serializes activation against a concurrent approved
        # re-download or token rotation without a lock-order deadlock.
        installation = (
            ArmoryDesktopInstallation.objects.select_for_update()
            .select_related("unit")
            .filter(pk=installation_id)
            .first()
        )
        if installation is None:
            raise DesktopEnrollmentError(
                "This activation token is invalid, expired, or has already been used."
            )
        token_row = (
            ArmoryDesktopEnrollmentToken.objects.select_for_update()
            .select_related("download")
            .filter(pk=token_id)
            .first()
        )
        if token_row is None:
            raise DesktopEnrollmentError(
                "This activation token is invalid, expired, or has already been used."
            )
        if not hmac.compare_digest(
            token_row.token_hash, _enrollment_token_hash(token)
        ):
            raise DesktopEnrollmentError(
                "This activation token is invalid, expired, or has already been used."
            )
        if (
            token_row.used_at is not None
            or token_row.installation_id != installation_id
            or installation.unit_id != unit_id
            or token_row.download_id != download_id
        ):
            raise DesktopEnrollmentError(
                "This activation token is invalid, expired, or has already been used."
            )
        now = timeutils.now()
        if token_row.expires_at <= now:
            raise DesktopEnrollmentError(
                "This activation token has expired. Ask the Logistics Officer for a new one."
            )
        unit = installation.unit
        if not bool(getattr(unit, "is_active", False)):
            raise DesktopEnrollmentError(
                "The unit for this installer is no longer active."
            )
        latest = (
            installation.downloads.order_by("-downloaded_at", "-id").first()
        )
        if latest is None or latest.pk != token_row.download_id:
            raise DesktopEnrollmentError(
                "This activation token has been superseded by a newer installer download."
            )

        token_row.used_at = now
        token_row.machine_id = str(machine_id or "").strip()[:128]
        token_row.machine_name = str(machine_name or "").strip()[:255]
        token_row.app_version = str(app_version or "").strip()[:40]
        token_row.ip_address = _request_ip(request)
        token_row.user_agent = _request_agent(request)
        token_row.save(
            update_fields=[
                "used_at",
                "machine_id",
                "machine_name",
                "app_version",
                "ip_address",
                "user_agent",
                "updated_at",
            ]
        )
        _audit(
            action="desktop_installer_enrolled",
            entity_type="armory_desktop_installation",
            entity_id=installation.pk,
            after={
                "download_id": token_row.download_id,
                "token_id": token_row.pk,
                "machine_id": token_row.machine_id,
                "machine_name": token_row.machine_name,
                "app_version": token_row.app_version,
            },
            reference=_unit_label(unit),
            note="Desktop installation activated with its one-time unit token.",
            request=request,
        )

    return {
        "activated": True,
        "activated_at": now,
        "installation_id": installation.pk,
        "download_id": token_row.download_id,
        "unit": _unit_payload(unit),
        "machine_name": token_row.machine_name,
    }
