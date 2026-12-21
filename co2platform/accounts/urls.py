"""Routes of the accounts area (06 9.1); the prefix gate guards /operator/ and /supplier/."""

from __future__ import annotations

from django.urls import URLPattern, path

from co2platform.accounts import views

app_name = "accounts"
urlpatterns: list[URLPattern] = [
    path("", views.home, name="home"),
    path("account/login/", views.login_view, name="login"),
    path("account/logout/", views.logout_view, name="logout"),
    path("account/password/", views.password_change, name="password-change"),
    path("operator/", views.operator_home, name="operator-home"),
    path("supplier/", views.supplier_home, name="supplier-home"),
    path("account/invitations/setup/", views.invitation_setup, name="invitation-setup"),
    path("account/invitations/<str:token>/", views.invitation_open, name="invitation-open"),
    path("account/password-reset/", views.password_reset_request, name="password-reset"),
    path("account/password-reset/set/", views.password_reset_set, name="password-reset-set"),
    path(
        "account/password-reset/<str:uidb64>/<str:token>/",
        views.password_reset_open,
        name="password-reset-open",
    ),
    path("operator/organizations/", views.organization_list, name="organization-list"),
    path("operator/organizations/new/", views.organization_create, name="organization-create"),
    path("operator/organizations/<uuid:org_id>/invite/", views.user_invite, name="user-invite"),
    path("operator/users/", views.operator_users, name="operator-users"),
    path(
        "operator/organizations/<uuid:org_id>/users/",
        views.organization_users,
        name="organization-users",
    ),
    path(
        "operator/organizations/<uuid:org_id>/<str:action>/",
        views.org_status_change,
        name="organization-status",
    ),
    path(
        "operator/users/<uuid:user_id>/<str:action>/",
        views.user_status_change,
        name="operator-user-status",
    ),
    path("supplier/users/", views.supplier_users, name="supplier-users"),
    path("operator/settings/", views.operator_settings, name="settings"),
    path("operator/setup/", views.setup_checklist, name="setup"),
    path(
        "supplier/users/<uuid:user_id>/<str:action>/",
        views.user_status_change,
        name="supplier-user-status",
    ),
]
