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
        "supplier/data-requests/<uuid:data_request_id>/parts/<uuid:item_id>/steps/<slug:step>/",
        views.entry_step,
        name="entry-step",
    ),
]
