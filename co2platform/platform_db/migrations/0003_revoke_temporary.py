"""ML-04-8: co2p_app creates no temporary tables (06 8.2). The development database has the
right revoked by roles.sql already; the test database is new and grants it to PUBLIC."""

from django.db import migrations

REVOKE = (
    "DO $$ BEGIN EXECUTE format('REVOKE TEMPORARY ON DATABASE %I FROM PUBLIC',"
    " current_database()); END $$;"
)


class Migration(migrations.Migration):
    dependencies = [("platform_db", "0001_policies")]

    # No reverse: granting TEMPORARY to PUBLIC again would open the development database.
    operations = [migrations.RunSQL(sql=[REVOKE], reverse_sql=migrations.RunSQL.noop)]
