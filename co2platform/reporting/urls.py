"""Routes of the reporting area (06 9.1); the prefix gate guards /operator/."""

from __future__ import annotations

from django.urls import URLPattern, path

from co2platform.reporting import views

app_name = "reporting"
urlpatterns: list[URLPattern] = [
    path("operator/dashboard/", views.dashboard, name="dashboard"),
    path("operator/suppliers/progress/", views.progress, name="progress"),
    path("operator/reports/scope3/", views.report, name="report"),
    path("operator/reports/scope3/report.csv", views.report_create, name="report-create"),
    path(
        "operator/runs/<uuid:run_id>/exports/pact/",
        views.pact_preview,
        name="pact-preview",
    ),
    path(
        "operator/runs/<uuid:run_id>/exports/pact.json",
        views.pact_create,
        name="pact-create",
    ),
    path(
        "operator/reports/scope3/<uuid:export_id>/report.csv",
        views.report_download,
        name="report-file",
    ),
]
