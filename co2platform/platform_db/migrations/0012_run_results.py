from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("platform_db", "0011_runs"), ("runs", "0002_results")]

    operations = [
        migrations.RunSQL(
            sql=[
                "ALTER TABLE public.runs_position_result ENABLE ROW LEVEL SECURITY;",
                "CREATE POLICY p_all ON public.runs_position_result FOR ALL USING (public.co2p_ctx_kind() = 'operator') WITH CHECK (public.co2p_ctx_kind() = 'operator');",
                "ALTER TABLE public.runs_hotspot ENABLE ROW LEVEL SECURITY;",
                "CREATE POLICY p_all ON public.runs_hotspot FOR ALL USING (public.co2p_ctx_kind() = 'operator') WITH CHECK (public.co2p_ctx_kind() = 'operator');",
                "ALTER TABLE public.runs_scope3_result ENABLE ROW LEVEL SECURITY;",
                "CREATE POLICY p_all ON public.runs_scope3_result FOR ALL USING (public.co2p_ctx_kind() = 'operator') WITH CHECK (public.co2p_ctx_kind() = 'operator');",
                "ALTER TABLE public.runs_supplier_rank ENABLE ROW LEVEL SECURITY;",
                "CREATE POLICY p_all ON public.runs_supplier_rank FOR ALL USING (public.co2p_ctx_kind() = 'operator') WITH CHECK (public.co2p_ctx_kind() = 'operator');",
                "CREATE TRIGGER co2p_40_immutable_runs_position_result BEFORE UPDATE OR DELETE ON public.runs_position_result FOR EACH ROW EXECUTE FUNCTION public.co2p_40_immutable();",
                "CREATE TRIGGER co2p_41_no_truncate_runs_position_result BEFORE TRUNCATE ON public.runs_position_result FOR EACH STATEMENT EXECUTE FUNCTION public.co2p_41_no_truncate();",
                "CREATE TRIGGER co2p_40_immutable_runs_hotspot BEFORE UPDATE OR DELETE ON public.runs_hotspot FOR EACH ROW EXECUTE FUNCTION public.co2p_40_immutable();",
                "CREATE TRIGGER co2p_41_no_truncate_runs_hotspot BEFORE TRUNCATE ON public.runs_hotspot FOR EACH STATEMENT EXECUTE FUNCTION public.co2p_41_no_truncate();",
                "CREATE TRIGGER co2p_40_immutable_runs_scope3_result BEFORE UPDATE OR DELETE ON public.runs_scope3_result FOR EACH ROW EXECUTE FUNCTION public.co2p_40_immutable();",
                "CREATE TRIGGER co2p_41_no_truncate_runs_scope3_result BEFORE TRUNCATE ON public.runs_scope3_result FOR EACH STATEMENT EXECUTE FUNCTION public.co2p_41_no_truncate();",
                "CREATE TRIGGER co2p_40_immutable_runs_supplier_rank BEFORE UPDATE OR DELETE ON public.runs_supplier_rank FOR EACH ROW EXECUTE FUNCTION public.co2p_40_immutable();",
                "CREATE TRIGGER co2p_41_no_truncate_runs_supplier_rank BEFORE TRUNCATE ON public.runs_supplier_rank FOR EACH STATEMENT EXECUTE FUNCTION public.co2p_41_no_truncate();",
            ],
            reverse_sql=[
                "DROP TRIGGER IF EXISTS co2p_41_no_truncate_runs_supplier_rank ON public.runs_supplier_rank;",
                "DROP TRIGGER IF EXISTS co2p_40_immutable_runs_supplier_rank ON public.runs_supplier_rank;",
                "DROP TRIGGER IF EXISTS co2p_41_no_truncate_runs_scope3_result ON public.runs_scope3_result;",
                "DROP TRIGGER IF EXISTS co2p_40_immutable_runs_scope3_result ON public.runs_scope3_result;",
                "DROP TRIGGER IF EXISTS co2p_41_no_truncate_runs_hotspot ON public.runs_hotspot;",
                "DROP TRIGGER IF EXISTS co2p_40_immutable_runs_hotspot ON public.runs_hotspot;",
                "DROP TRIGGER IF EXISTS co2p_41_no_truncate_runs_position_result ON public.runs_position_result;",
                "DROP TRIGGER IF EXISTS co2p_40_immutable_runs_position_result ON public.runs_position_result;",
                "DROP POLICY IF EXISTS p_all ON public.runs_supplier_rank;",
                "ALTER TABLE public.runs_supplier_rank DISABLE ROW LEVEL SECURITY;",
                "DROP POLICY IF EXISTS p_all ON public.runs_scope3_result;",
                "ALTER TABLE public.runs_scope3_result DISABLE ROW LEVEL SECURITY;",
                "DROP POLICY IF EXISTS p_all ON public.runs_hotspot;",
                "ALTER TABLE public.runs_hotspot DISABLE ROW LEVEL SECURITY;",
                "DROP POLICY IF EXISTS p_all ON public.runs_position_result;",
                "ALTER TABLE public.runs_position_result DISABLE ROW LEVEL SECURITY;",
            ],
        ),
    ]
