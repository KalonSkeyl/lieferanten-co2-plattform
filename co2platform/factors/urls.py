"""Routes of the factor area (06 9.1); the prefix gate guards /operator/."""

from __future__ import annotations

from django.urls import URLPattern, path

from co2platform.factors import views

app_name = "factors"
urlpatterns: list[URLPattern] = [
    path("operator/factors/imports/", views.import_upload, name="import-upload"),
    path("operator/factors/imports/<uuid:import_id>/", views.import_detail, name="import"),
    path(
        "operator/factors/imports/<uuid:import_id>/apply/",
        views.import_apply,
        name="import-apply",
    ),
    path(
        "operator/factors/imports/<uuid:import_id>/discard/",
        views.import_discard,
        name="import-discard",
    ),
]
