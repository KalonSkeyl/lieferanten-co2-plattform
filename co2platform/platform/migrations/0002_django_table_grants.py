from django.db import migrations

from co2platform.platform.migration_ops import grant_app_rights


class Migration(migrations.Migration):
    dependencies = [
        ("platform", "0001_initial"),
        ("contenttypes", "__latest__"),
        ("auth", "__latest__"),
        ("sessions", "__latest__"),
    ]

    operations = [
        grant_app_rights("django_migrations", ["SELECT"]),
        grant_app_rights("django_content_type", ["SELECT"]),
        grant_app_rights("auth_permission", ["SELECT"]),
        grant_app_rights("auth_group", ["SELECT"]),
        grant_app_rights("auth_group_permissions", ["SELECT"]),
        grant_app_rights("django_session", ["SELECT", "INSERT", "UPDATE", "DELETE"]),
    ]
