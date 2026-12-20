"""URLs of the probe routes; the error handlers are those of config.urls."""

from __future__ import annotations

from django.urls import URLPattern, path

from co2platform.config import urls as config_urls
from tests.probe import views

urlpatterns: list[URLPattern] = [
    path("probe/current-user/", views.current_user),
    path("probe/conflict/<uuid:org_id>/", views.conflict),
    path("probe/invalid/<uuid:org_id>/", views.invalid),
    path("probe/nested/<uuid:org_a>/<uuid:org_b>/", views.nested),
    path("probe/login-then-fail/<uuid:user_id>/", views.login_then_fail),
    path("probe/records/<uuid:org_id>/<uuid:record_id>/", views.record),
    path("probe/own/<uuid:org_id>/", views.own),
    path("probe/context/", views.context),
]

handler400 = config_urls.handler400
handler403 = config_urls.handler403
handler404 = config_urls.handler404
handler500 = config_urls.handler500
