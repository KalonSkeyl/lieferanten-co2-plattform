from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("platform_db", "0014_additional_components"),
        ("reporting", "0002_pact_export"),
    ]

    operations = [
        migrations.RunSQL(
            sql=[
                "ALTER TABLE public.reporting_pact_export ENABLE ROW LEVEL SECURITY;",
                "CREATE POLICY p_all ON public.reporting_pact_export FOR ALL USING (public.co2p_ctx_kind() = 'operator') WITH CHECK (public.co2p_ctx_kind() = 'operator');",
                "CREATE TRIGGER co2p_20_stamp_created_at BEFORE INSERT OR UPDATE OF created_at ON public.reporting_pact_export FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('created_at', 'a');",
            ],
            reverse_sql=[
                "DROP TRIGGER IF EXISTS co2p_20_stamp_created_at ON public.reporting_pact_export;",
                "DROP POLICY IF EXISTS p_all ON public.reporting_pact_export;",
                "ALTER TABLE public.reporting_pact_export DISABLE ROW LEVEL SECURITY;",
            ],
        ),
    ]
