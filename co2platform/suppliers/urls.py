"""Routes of the supplier area (06 9.1); the prefix gate guards /operator/ and /supplier/."""

from __future__ import annotations

from django.urls import URLPattern, path

from co2platform.suppliers import views

app_name = "suppliers"
urlpatterns: list[URLPattern] = [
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
]
