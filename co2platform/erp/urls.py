"""Routes of the ERP area (06 9.1); the prefix gate guards /operator/."""

from __future__ import annotations

from django.urls import URLPattern, path

from co2platform.erp import views

app_name = "erp"
urlpatterns: list[URLPattern] = [
    path(
        "operator/erp/suppliers/<uuid:org_id>/number/",
        views.supplier_number,
        name="supplier-number",
    ),
    path("operator/erp/imports/", views.import_upload, name="import-upload"),
    path("operator/erp/imports/<uuid:import_id>/", views.import_detail, name="import"),
    path("operator/erp/imports/<uuid:import_id>/apply/", views.import_apply, name="import-apply"),
    path(
        "operator/erp/imports/<uuid:import_id>/discard/",
        views.import_discard,
        name="import-discard",
    ),
    path("operator/invitations/imports/", views.invitations_upload, name="invitations-upload"),
    path(
        "operator/invitations/imports/<uuid:import_id>/",
        views.invitations_detail,
        name="invitations",
    ),
    path(
        "operator/invitations/imports/<uuid:import_id>/apply/",
        views.invitations_apply,
        name="invitations-apply",
    ),
    path(
        "operator/invitations/imports/<uuid:import_id>/discard/",
        views.invitations_discard,
        name="invitations-discard",
    ),
]
