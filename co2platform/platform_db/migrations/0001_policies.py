from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("platform_db", "0002_triggers")]

    operations = [
        migrations.RunSQL(
            sql=[
                "ALTER TABLE public.audit_event ENABLE ROW LEVEL SECURITY;",
                "CREATE POLICY p_ins ON public.audit_event FOR INSERT WITH CHECK (public.co2p_ctx_kind() = 'operator' OR (public.co2p_ctx_kind() = 'supplier' AND actor_org_id = public.co2p_ctx_org()\n  AND supplier_org_id = public.co2p_ctx_org() AND actor_user_id = public.co2p_ctx_user()));",
                "CREATE POLICY p_sel ON public.audit_event FOR SELECT USING (public.co2p_ctx_kind() = 'operator' AND public.co2p_ctx_role() = 'operator_admin');",
            ],
            reverse_sql=[
                "DROP POLICY IF EXISTS p_sel ON public.audit_event;",
                "DROP POLICY IF EXISTS p_ins ON public.audit_event;",
                "ALTER TABLE public.audit_event DISABLE ROW LEVEL SECURITY;",
            ],
        ),
    ]
