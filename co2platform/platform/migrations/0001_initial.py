from django.db import migrations

from co2platform.platform.migration_ops import grant_schema_usage


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [grant_schema_usage()]
