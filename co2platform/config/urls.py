"""URL configuration (06 9.1); the error handlers render without a query (06 9.6)."""

from __future__ import annotations

from django.urls import URLPattern, URLResolver

urlpatterns: list[URLPattern | URLResolver] = []

handler400 = "co2platform.platform.views.bad_request"
handler403 = "co2platform.platform.views.permission_denied"
handler404 = "co2platform.platform.views.page_not_found"
handler500 = "co2platform.platform.views.server_error"
