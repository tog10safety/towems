"""Download, approval, and enrollment endpoints for the desktop installer."""

from __future__ import annotations

from django.http import FileResponse
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import desktop_installer
from .serializers import (
    DesktopEnrollmentActivationSerializer,
    DesktopRedownloadDecisionSerializer,
    DesktopRedownloadRequestSerializer,
)


def _installer_metadata(user) -> Response:
    try:
        return Response(desktop_installer.metadata(user))
    except desktop_installer.DesktopInstallerForbidden as exc:
        raise PermissionDenied(str(exc)) from exc


class DesktopInstallerView(APIView):
    """Status of this unit's installer and the Administrator's queue."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return _installer_metadata(request.user)


class DesktopInstallerDownloadView(APIView):
    """Serve the installer once, after recording the unit's entitlement.

    The file is opened before the database action: if the build is missing
    from the server, the request is refused without marking the unit as
    downloaded. The response is streamed straight from the private build; the
    file never becomes a static URL.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        info = desktop_installer.installer_info()
        if not info["available"]:
            return Response(
                {
                    "detail": (
                        "The desktop installer has not been published on this server. "
                        "Ask the Administrator to upload the current build."
                    )
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        path = desktop_installer.installer_path()
        try:
            handle = path.open("rb")
        except OSError:
            return Response(
                {"detail": "The desktop installer could not be opened."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        try:
            desktop_installer.register_download(request.user, request)
        except desktop_installer.DesktopInstallerForbidden as exc:
            handle.close()
            raise PermissionDenied(str(exc)) from exc
        except desktop_installer.DesktopInstallerUnavailable as exc:
            handle.close()
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except desktop_installer.DesktopInstallerError as exc:
            handle.close()
            raise PermissionDenied(str(exc)) from exc
        except Exception:
            handle.close()
            raise

        response = FileResponse(handle, as_attachment=True, filename=path.name)
        response["Content-Type"] = "application/octet-stream"
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class DesktopEnrollmentTokenView(APIView):
    """Issue the one-time activation token for this unit's latest download."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            payload = desktop_installer.issue_enrollment_token(
                request.user, request
            )
        except desktop_installer.DesktopInstallerForbidden as exc:
            raise PermissionDenied(str(exc)) from exc
        except desktop_installer.DesktopInstallerError as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )
        response = Response(payload)
        response["Cache-Control"] = "no-store"
        return response


class DesktopEnrollmentActivateView(APIView):
    """Redeem a signed enrollment token on a fresh desktop installation.

    No session or bearer credential is required: the fresh app has no TOWEMS
    account yet, and the signed single-use token is the authorization. The
    response is not cacheable because it contains the activated unit binding.
    """

    authentication_classes: list = []
    permission_classes = [AllowAny]

    def post(self, request):
        payload = DesktopEnrollmentActivationSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        try:
            result = desktop_installer.activate_enrollment(
                payload.validated_data["token"],
                machine_id=payload.validated_data["machine_id"],
                machine_name=payload.validated_data.get("machine_name", ""),
                app_version=payload.validated_data.get("app_version", ""),
                request=request,
            )
        except desktop_installer.DesktopEnrollmentError as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )
        response = Response(result)
        response["Cache-Control"] = "no-store"
        return response


class DesktopInstallerRequestView(APIView):
    """Ask the Administrator to unlock one more download for this unit."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        payload = DesktopRedownloadRequestSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        try:
            desktop_installer.request_redownload(
                request.user,
                payload.validated_data["reason"],
                request,
            )
        except desktop_installer.DesktopInstallerForbidden as exc:
            raise PermissionDenied(str(exc)) from exc
        except desktop_installer.DesktopInstallerError as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )
        return _installer_metadata(request.user)


class DesktopInstallerDecisionView(APIView):
    """An Administrator approves or declines a pending request."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        payload = DesktopRedownloadDecisionSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        try:
            desktop_installer.decide_redownload(
                request.user,
                payload.validated_data["installation"],
                approve=payload.validated_data["approve"],
                note=payload.validated_data.get("note", ""),
                request=request,
            )
        except desktop_installer.DesktopInstallerForbidden as exc:
            raise PermissionDenied(str(exc)) from exc
        except desktop_installer.DesktopInstallerError as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST
            )
        return _installer_metadata(request.user)
