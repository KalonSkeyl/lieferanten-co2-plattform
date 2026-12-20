"""Routes of the accounts area (06 9.1); the prefix gate guards /operator/ and /supplier/."""

from __future__ import annotations

from django.urls import URLPattern, path

from co2platform.accounts import views

app_name = "accounts"
urlpatterns: list[URLPattern] = [
    path("", views.home, name="home"),
    path("account/login/", views.login_view, name="login"),
    path("account/logout/", views.logout_view, name="logout"),
    path("operator/", views.operator_home, name="operator-home"),
    path("supplier/", views.supplier_home, name="supplier-home"),
]
