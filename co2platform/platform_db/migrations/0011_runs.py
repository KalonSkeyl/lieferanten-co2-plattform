from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("platform_db", "0010_supplier_reviews"), ("runs", "0001_initial")]

    operations = [
        migrations.RunSQL(
            sql=[
                "ALTER TABLE public.runs_run ENABLE ROW LEVEL SECURITY;",
                "CREATE POLICY p_all ON public.runs_run FOR ALL USING (public.co2p_ctx_kind() = 'operator') WITH CHECK (public.co2p_ctx_kind() = 'operator');",
                "ALTER TABLE public.runs_run_event ENABLE ROW LEVEL SECURITY;",
                "CREATE POLICY p_all ON public.runs_run_event FOR ALL USING (public.co2p_ctx_kind() = 'operator') WITH CHECK (public.co2p_ctx_kind() = 'operator');",
                "ALTER TABLE public.runs_run_snapshot ENABLE ROW LEVEL SECURITY;",
                "CREATE POLICY p_all ON public.runs_run_snapshot FOR ALL USING (public.co2p_ctx_kind() = 'operator') WITH CHECK (public.co2p_ctx_kind() = 'operator');",
                "ALTER TABLE public.runs_product_result ENABLE ROW LEVEL SECURITY;",
                "CREATE POLICY p_all ON public.runs_product_result FOR ALL USING (public.co2p_ctx_kind() = 'operator') WITH CHECK (public.co2p_ctx_kind() = 'operator');",
                "CREATE TRIGGER co2p_20_stamp_cutoff BEFORE INSERT OR UPDATE OF cutoff ON public.runs_run FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('cutoff', 'a');",
                "CREATE TRIGGER co2p_20_stamp_created_at BEFORE INSERT OR UPDATE OF created_at ON public.runs_run FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('created_at', 'a');",
                "CREATE TRIGGER co2p_40_immutable_runs_run BEFORE UPDATE OR DELETE ON public.runs_run FOR EACH ROW EXECUTE FUNCTION public.co2p_40_immutable();",
                "CREATE TRIGGER co2p_41_no_truncate_runs_run BEFORE TRUNCATE ON public.runs_run FOR EACH STATEMENT EXECUTE FUNCTION public.co2p_41_no_truncate();",
                "CREATE TRIGGER co2p_20_stamp_occurred_at BEFORE INSERT OR UPDATE OF occurred_at ON public.runs_run_event FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('occurred_at', 'a');",
                "CREATE TRIGGER co2p_40_immutable_runs_run_event BEFORE UPDATE OR DELETE ON public.runs_run_event FOR EACH ROW EXECUTE FUNCTION public.co2p_40_immutable();",
                "CREATE TRIGGER co2p_41_no_truncate_runs_run_event BEFORE TRUNCATE ON public.runs_run_event FOR EACH STATEMENT EXECUTE FUNCTION public.co2p_41_no_truncate();",
                "CREATE TRIGGER co2p_40_immutable_runs_run_snapshot BEFORE UPDATE OR DELETE ON public.runs_run_snapshot FOR EACH ROW EXECUTE FUNCTION public.co2p_40_immutable();",
                "CREATE TRIGGER co2p_41_no_truncate_runs_run_snapshot BEFORE TRUNCATE ON public.runs_run_snapshot FOR EACH STATEMENT EXECUTE FUNCTION public.co2p_41_no_truncate();",
                "CREATE TRIGGER co2p_40_immutable_runs_product_result BEFORE UPDATE OR DELETE ON public.runs_product_result FOR EACH ROW EXECUTE FUNCTION public.co2p_40_immutable();",
                "CREATE TRIGGER co2p_41_no_truncate_runs_product_result BEFORE TRUNCATE ON public.runs_product_result FOR EACH STATEMENT EXECUTE FUNCTION public.co2p_41_no_truncate();",
            ],
            reverse_sql=[
                "DROP TRIGGER IF EXISTS co2p_41_no_truncate_runs_product_result ON public.runs_product_result;",
                "DROP TRIGGER IF EXISTS co2p_40_immutable_runs_product_result ON public.runs_product_result;",
                "DROP TRIGGER IF EXISTS co2p_41_no_truncate_runs_run_snapshot ON public.runs_run_snapshot;",
                "DROP TRIGGER IF EXISTS co2p_40_immutable_runs_run_snapshot ON public.runs_run_snapshot;",
                "DROP TRIGGER IF EXISTS co2p_41_no_truncate_runs_run_event ON public.runs_run_event;",
                "DROP TRIGGER IF EXISTS co2p_40_immutable_runs_run_event ON public.runs_run_event;",
                "DROP TRIGGER IF EXISTS co2p_20_stamp_occurred_at ON public.runs_run_event;",
                "DROP TRIGGER IF EXISTS co2p_41_no_truncate_runs_run ON public.runs_run;",
                "DROP TRIGGER IF EXISTS co2p_40_immutable_runs_run ON public.runs_run;",
                "DROP TRIGGER IF EXISTS co2p_20_stamp_created_at ON public.runs_run;",
                "DROP TRIGGER IF EXISTS co2p_20_stamp_cutoff ON public.runs_run;",
                "DROP POLICY IF EXISTS p_all ON public.runs_product_result;",
                "ALTER TABLE public.runs_product_result DISABLE ROW LEVEL SECURITY;",
                "DROP POLICY IF EXISTS p_all ON public.runs_run_snapshot;",
                "ALTER TABLE public.runs_run_snapshot DISABLE ROW LEVEL SECURITY;",
                "DROP POLICY IF EXISTS p_all ON public.runs_run_event;",
                "ALTER TABLE public.runs_run_event DISABLE ROW LEVEL SECURITY;",
                "DROP POLICY IF EXISTS p_all ON public.runs_run;",
                "ALTER TABLE public.runs_run DISABLE ROW LEVEL SECURITY;",
            ],
        ),
    ]
