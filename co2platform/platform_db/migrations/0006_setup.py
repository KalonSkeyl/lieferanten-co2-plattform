from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("platform_db", "0005_imports"), ("accounts", "0003_setup")]

    operations = [
        migrations.RunSQL(
            sql=[
                "ALTER TABLE public.accounts_configuration ENABLE ROW LEVEL SECURITY;",
                "CREATE POLICY p_sel ON public.accounts_configuration FOR SELECT USING (public.co2p_ctx_kind() = 'operator');",
                "CREATE POLICY p_ins ON public.accounts_configuration FOR INSERT WITH CHECK (public.co2p_ctx_kind() = 'operator' AND public.co2p_ctx_role() = 'operator_admin');",
                "ALTER TABLE public.accounts_operator_public ENABLE ROW LEVEL SECURITY;",
                "CREATE POLICY p_sel ON public.accounts_operator_public FOR SELECT USING (true);",
                "CREATE POLICY p_ins ON public.accounts_operator_public FOR INSERT WITH CHECK (public.co2p_ctx_kind() = 'operator' AND public.co2p_ctx_role() = 'operator_admin');",
                "CREATE POLICY p_upd ON public.accounts_operator_public FOR UPDATE USING (public.co2p_ctx_kind() = 'operator' AND public.co2p_ctx_role() = 'operator_admin') WITH CHECK (public.co2p_ctx_kind() = 'operator' AND public.co2p_ctx_role() = 'operator_admin');",
                "CREATE POLICY p_del ON public.accounts_operator_public FOR DELETE USING (public.co2p_ctx_kind() = 'operator' AND public.co2p_ctx_role() = 'operator_admin');",
                "ALTER TABLE public.accounts_setup_step ENABLE ROW LEVEL SECURITY;",
                "CREATE POLICY p_sel ON public.accounts_setup_step FOR SELECT USING (public.co2p_ctx_kind() = 'operator');",
                "CREATE POLICY p_ins ON public.accounts_setup_step FOR INSERT WITH CHECK (public.co2p_ctx_kind() = 'operator' AND public.co2p_ctx_role() = 'operator_admin');",
                "CREATE TRIGGER co2p_20_stamp_recorded_at BEFORE INSERT OR UPDATE OF recorded_at ON public.accounts_configuration FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('recorded_at', 'a');",
                "CREATE TRIGGER co2p_20_stamp_updated_at BEFORE INSERT OR UPDATE ON public.accounts_operator_public FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('updated_at', 'u');",
                "CREATE TRIGGER co2p_20_stamp_recorded_at BEFORE INSERT OR UPDATE OF recorded_at ON public.accounts_setup_step FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('recorded_at', 'a');",
            ],
            reverse_sql=[
                "DROP TRIGGER IF EXISTS co2p_20_stamp_recorded_at ON public.accounts_setup_step;",
                "DROP TRIGGER IF EXISTS co2p_20_stamp_updated_at ON public.accounts_operator_public;",
                "DROP TRIGGER IF EXISTS co2p_20_stamp_recorded_at ON public.accounts_configuration;",
                "DROP POLICY IF EXISTS p_ins ON public.accounts_setup_step;",
                "DROP POLICY IF EXISTS p_sel ON public.accounts_setup_step;",
                "ALTER TABLE public.accounts_setup_step DISABLE ROW LEVEL SECURITY;",
                "DROP POLICY IF EXISTS p_del ON public.accounts_operator_public;",
                "DROP POLICY IF EXISTS p_upd ON public.accounts_operator_public;",
                "DROP POLICY IF EXISTS p_ins ON public.accounts_operator_public;",
                "DROP POLICY IF EXISTS p_sel ON public.accounts_operator_public;",
                "ALTER TABLE public.accounts_operator_public DISABLE ROW LEVEL SECURITY;",
                "DROP POLICY IF EXISTS p_ins ON public.accounts_configuration;",
                "DROP POLICY IF EXISTS p_sel ON public.accounts_configuration;",
                "ALTER TABLE public.accounts_configuration DISABLE ROW LEVEL SECURITY;",
            ],
        ),
    ]
