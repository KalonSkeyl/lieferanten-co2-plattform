"""Routes of the reporting area (06 9.1); the prefix gate guards /operator/."""

from __future__ import annotations

from django.urls import URLPattern, path

from co2platform.reporting import views

app_name = "reporting"
urlpatterns: list[URLPattern] = [
    path("operator/dashboard/", views.dashboard, name="dashboard"),
    path("operator/suppliers/progress/", views.progress, name="progress"),
]
