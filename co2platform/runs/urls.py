"""Routes of the runs area (06 9.1); the prefix gate guards /operator/."""

from __future__ import annotations

from django.urls import URLPattern, path

from co2platform.runs import views

app_name = "runs"
urlpatterns: list[URLPattern] = [
    path("operator/products/<uuid:product_id>/runs/", views.start, name="start"),
    path("operator/runs/", views.runs, name="runs"),
    path("operator/runs/<uuid:run_id>/", views.run, name="run"),
]
