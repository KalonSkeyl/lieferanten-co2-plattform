"""Routes of the supplier area (06 9.1); the prefix gate guards /operator/ and /supplier/."""

from __future__ import annotations

from django.urls import URLPattern, path

from co2platform.suppliers import views

app_name = "suppliers"
urlpatterns: list[URLPattern] = [
    path("operator/suppliers/", views.ranking, name="ranking"),
    path("operator/products/", views.products, name="products"),
    path(
        "operator/products/<uuid:product_id>/data-requests/",
        views.product_requests,
        name="product-requests",
    ),
    path(
        "operator/data-requests/<uuid:data_request_id>/quantities/",
        views.quantities,
        name="quantities",
    ),
    path("operator/reviews/", views.reviews, name="reviews"),
    path("operator/reviews/<uuid:version_id>/", views.review, name="review"),
    path(
        "operator/reviews/<uuid:version_id>/<slug:action>/",
        views.review_decide,
        name="review-decide",
    ),
    path("supplier/data-requests/", views.supplier_requests, name="requests"),
    path(
        "supplier/data-requests/<uuid:data_request_id>/",
        views.request_start,
        name="request-start",
    ),
    path(
        "supplier/data-requests/<uuid:data_request_id>/site-year/",
        views.site_year,
        name="site-year",
    ),
    path(
        "supplier/data-requests/<uuid:data_request_id>/template.csv",
        views.request_template,
        name="request-template",
    ),
    path(
        "supplier/data-requests/<uuid:data_request_id>/imports/",
        views.request_import,
        name="imports",
    ),
    path(
        "supplier/data-requests/<uuid:data_request_id>/imports/<uuid:import_id>/",
        views.request_import_detail,
        name="import",
    ),
    path(
        "supplier/data-requests/<uuid:data_request_id>/imports/<uuid:import_id>/apply/",
        views.request_import_apply,
        name="import-apply",
    ),
    path(
        "supplier/data-requests/<uuid:data_request_id>/imports/<uuid:import_id>/discard/",
        views.request_import_discard,
        name="import-discard",
    ),
    path(
        "supplier/data-requests/<uuid:data_request_id>/parts/<uuid:item_id>/steps/<slug:step>/",
        views.entry_step,
        name="entry-step",
    ),
    path(
        "supplier/data-requests/<uuid:data_request_id>/parts/<uuid:item_id>/submit/",
        views.entry_submit,
        name="entry-submit",
    ),
    path(
        "supplier/data-requests/<uuid:data_request_id>/parts/<uuid:item_id>/retract/",
        views.entry_retract,
        name="entry-retract",
    ),
]
