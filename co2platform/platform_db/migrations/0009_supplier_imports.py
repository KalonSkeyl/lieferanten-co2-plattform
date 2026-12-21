from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("platform_db", "0008_suppliers"), ("suppliers", "0002_import_log")]

    operations = [
        migrations.RunSQL(
            sql=[
                "ALTER TABLE public.suppliers_import_log ENABLE ROW LEVEL SECURITY;",
                "CREATE POLICY p_all ON public.suppliers_import_log FOR ALL USING (public.co2p_ctx_kind() = 'supplier' AND supplier_org_id = public.co2p_ctx_org()) WITH CHECK (public.co2p_ctx_kind() = 'supplier' AND supplier_org_id = public.co2p_ctx_org());",
                "CREATE TRIGGER co2p_20_stamp_recorded_at BEFORE INSERT OR UPDATE OF recorded_at ON public.suppliers_import_log FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('recorded_at', 'a');",
            ],
            reverse_sql=[
                "DROP TRIGGER IF EXISTS co2p_20_stamp_recorded_at ON public.suppliers_import_log;",
                "DROP POLICY IF EXISTS p_all ON public.suppliers_import_log;",
                "ALTER TABLE public.suppliers_import_log DISABLE ROW LEVEL SECURITY;",
            ],
        ),
    ]
