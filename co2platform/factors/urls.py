"""Routes of the factor area (06 9.1); the prefix gate guards /operator/."""

from __future__ import annotations

from django.urls import URLPattern, path

from co2platform.factors import views

app_name = "factors"
urlpatterns: list[URLPattern] = [
    path("operator/factors/", views.factor_overview, name="factors"),
    path("operator/factor-sets/", views.set_overview, name="sets"),
    path("operator/factor-sets/seed/", views.seed, name="seed"),
    path("operator/factor-sets/<uuid:version_id>/publish/", views.set_publish, name="set-publish"),
    path(
        "operator/factor-sets/<uuid:version_id>/activate/",
        views.set_activate,
        name="set-activate",
    ),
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
