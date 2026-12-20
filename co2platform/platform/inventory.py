"""Inventory of the public schema (06 8.2, 13.1): every table is in exactly one of
RLS_TABLES and NO_RLS_TABLES."""

from __future__ import annotations

from typing import Final

DJANGO_TABLES: Final = frozenset(
    {
        "django_migrations",
        "django_content_type",
        "django_session",
        "auth_permission",
        "auth_group",
        "auth_group_permissions",
    }
)
ACCOUNT_TABLES: Final = frozenset({"accounts_organization", "accounts_user", "accounts_invitation"})
RLS_TABLES: Final = frozenset({"audit_event"})
NO_RLS_TABLES: Final = DJANGO_TABLES | ACCOUNT_TABLES
INSERT_ONLY_TABLES: Final = frozenset({"audit_event"})

# Spec packages whose tables exist; platform_db migrations and test_db_objects cover exactly these.
SPEC_PACKAGES: Final = frozenset({"0"})
