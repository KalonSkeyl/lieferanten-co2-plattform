from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("platform_db", "0004_factors"),
        ("platform", "0003_staged_upload"),
        ("factors", "0002_import_log"),
    ]

    operations = [
        migrations.RunSQL(
            sql=[
                "ALTER TABLE public.platform_staged_upload ENABLE ROW LEVEL SECURITY;",
                "CREATE POLICY p_all ON public.platform_staged_upload FOR ALL USING (created_by_id = public.co2p_ctx_user() AND ((public.co2p_ctx_kind() = 'supplier' AND supplier_org_id = public.co2p_ctx_org()) OR (public.co2p_ctx_kind() = 'operator' AND supplier_org_id IS NULL)))\n  WITH CHECK (created_by_id = public.co2p_ctx_user() AND ((public.co2p_ctx_kind() = 'supplier' AND supplier_org_id = public.co2p_ctx_org()) OR (public.co2p_ctx_kind() = 'operator' AND supplier_org_id IS NULL)));",
                "ALTER TABLE public.factors_import_log ENABLE ROW LEVEL SECURITY;",
                "CREATE POLICY p_all ON public.factors_import_log FOR ALL USING (public.co2p_ctx_kind() = 'operator') WITH CHECK (public.co2p_ctx_kind() = 'operator');",
                "CREATE TRIGGER co2p_20_stamp_created_at BEFORE INSERT OR UPDATE OF created_at ON public.platform_staged_upload FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('created_at', 'a');",
                "CREATE TRIGGER co2p_20_stamp_recorded_at BEFORE INSERT OR UPDATE OF recorded_at ON public.factors_import_log FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('recorded_at', 'a');",
            ],
            reverse_sql=[
                "DROP TRIGGER IF EXISTS co2p_20_stamp_recorded_at ON public.factors_import_log;",
                "DROP TRIGGER IF EXISTS co2p_20_stamp_created_at ON public.platform_staged_upload;",
                "DROP POLICY IF EXISTS p_all ON public.factors_import_log;",
                "ALTER TABLE public.factors_import_log DISABLE ROW LEVEL SECURITY;",
                "DROP POLICY IF EXISTS p_all ON public.platform_staged_upload;",
                "ALTER TABLE public.platform_staged_upload DISABLE ROW LEVEL SECURITY;",
            ],
        ),
    ]
