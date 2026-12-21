"""URL configuration (06 9.1); the error handlers render without a query (06 9.6)."""

from __future__ import annotations

from django.urls import URLPattern, URLResolver, include, path

from co2platform.platform import health

urlpatterns: list[URLPattern | URLResolver] = [
    path("healthz/", health.healthz),
    path("readyz/", health.readyz),
    path("", include("co2platform.accounts.urls")),
    path("", include("co2platform.factors.urls")),
    path("", include("co2platform.erp.urls")),
    path("", include("co2platform.suppliers.urls")),
    path("", include("co2platform.runs.urls")),
    path("", include("co2platform.reporting.urls")),
]

handler400 = "co2platform.platform.views.bad_request"
handler403 = "co2platform.platform.views.permission_denied"
handler404 = "co2platform.platform.views.page_not_found"
handler500 = "co2platform.platform.views.server_error"
