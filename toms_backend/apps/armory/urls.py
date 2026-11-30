"""Armory API routing."""

from django.urls import path
from rest_framework.routers import DefaultRouter

from . import desktop_views, views

router = DefaultRouter()
router.register("armory/firearms", views.FirearmViewSet, basename="armory-firearm")
router.register("armory/ammunition", views.AmmunitionViewSet, basename="armory-ammunition")
router.register("armory/assignments", views.AssignmentViewSet, basename="armory-assignment")
router.register("armory/transactions", views.TransactionViewSet, basename="armory-transaction")

urlpatterns = [
    path("armory/dashboard/", views.DashboardView.as_view(), name="armory-dashboard"),
    path("armory/my/", views.MyArmoryView.as_view(), name="armory-my"),
    path("armory/personnel/", views.PersonnelLookupView.as_view(), name="armory-personnel"),
    path(
        "armory/personnel/<int:pk>/armory-card/",
        views.ArmoryCardView.as_view(),
        name="armory-card",
    ),
    path(
        "armory/sync/snapshot/",
        views.ArmorySyncSnapshotView.as_view(),
        name="armory-sync-snapshot",
    ),
    path("armory/missions/", views.ApprovedMissionView.as_view(), name="armory-missions"),
    path(
        "armory/mission-eligibility/",
        views.MissionEligibilityView.as_view(),
        name="armory-mission-eligibility",
    ),
    path("armory/issuances/", views.IssueView.as_view(), name="armory-issue"),
    path("armory/returns/", views.ReturnView.as_view(), name="armory-return"),
    path("armory/receipts/<int:pk>/", views.ReceiptView.as_view(), name="armory-receipt"),
    path(
        "armory/reports/<slug:report_slug>/",
        views.ReportView.as_view(),
        name="armory-report",
    ),
    path(
        "armory/desktop-installer/",
        desktop_views.DesktopInstallerView.as_view(),
        name="armory-desktop-installer",
    ),
    path(
        "armory/desktop-installer/download/",
        desktop_views.DesktopInstallerDownloadView.as_view(),
        name="armory-desktop-installer-download",
    ),
    path(
        "armory/desktop-installer/enrollment-token/",
        desktop_views.DesktopEnrollmentTokenView.as_view(),
        name="armory-desktop-enrollment-token",
    ),
    path(
        "armory/desktop-installer/activate/",
        desktop_views.DesktopEnrollmentActivateView.as_view(),
        name="armory-desktop-enrollment-activate",
    ),
    path(
        "armory/desktop-installer/request/",
        desktop_views.DesktopInstallerRequestView.as_view(),
        name="armory-desktop-installer-request",
    ),
    path(
        "armory/desktop-installer/decide/",
        desktop_views.DesktopInstallerDecisionView.as_view(),
        name="armory-desktop-installer-decide",
    ),
]
urlpatterns += router.urls
