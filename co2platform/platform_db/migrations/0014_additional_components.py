from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("platform_db", "0013_reports"), ("suppliers", "0004_additional_components")]

    operations = [
        migrations.RunSQL(
            sql=[
                "ALTER TABLE public.suppliers_additional_component ENABLE ROW LEVEL SECURITY;",
                "CREATE POLICY p_all ON public.suppliers_additional_component FOR ALL USING (public.co2p_ctx_kind() = 'operator') WITH CHECK (public.co2p_ctx_kind() = 'operator');",
                "ALTER TABLE public.suppliers_additional_component_version ENABLE ROW LEVEL SECURITY;",
                "CREATE POLICY p_all ON public.suppliers_additional_component_version FOR ALL USING (public.co2p_ctx_kind() = 'operator') WITH CHECK (public.co2p_ctx_kind() = 'operator');",
                "CREATE OR REPLACE FUNCTION public.co2p_syv_org(p uuid) RETURNS uuid LANGUAGE sql SECURITY DEFINER\n  SET search_path = pg_catalog, public, pg_temp AS $$ SELECT x.supplier_org_id FROM public.suppliers_site_year_version x WHERE x.id = p AND (public.co2p_ctx_kind() = 'operator' OR x.supplier_org_id = public.co2p_ctx_org()) $$;",
                "CREATE OR REPLACE FUNCTION public.co2p_45_insert_guard_suppliers_additional_component_version() RETURNS trigger LANGUAGE plpgsql\n  SET search_path = pg_catalog, public, pg_temp AS $$ BEGIN IF (NEW.own_site_year_version_id IS NULL OR public.co2p_org_kind(public.co2p_syv_org(NEW.own_site_year_version_id)) = 'operator') IS NOT TRUE THEN RAISE EXCEPTION 'E_ADDITIONAL_CONTEXT' USING ERRCODE = 'P0001', DETAIL = 'GW-48'; END IF; /* eigener Standort gehört dem Betreiber */ RETURN NEW ; END $$;",
                "REVOKE ALL ON FUNCTION public.co2p_syv_org(uuid) FROM PUBLIC;",
                "GRANT EXECUTE ON FUNCTION public.co2p_syv_org(uuid) TO co2p_app;",
                "CREATE TRIGGER co2p_20_stamp_created_at BEFORE INSERT OR UPDATE OF created_at ON public.suppliers_additional_component FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('created_at', 'a');",
                "CREATE TRIGGER co2p_20_stamp_recorded_at BEFORE INSERT OR UPDATE OF recorded_at ON public.suppliers_additional_component_version FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('recorded_at', 'a');",
                "CREATE TRIGGER co2p_45_insert_guard_suppliers_additional_component_version BEFORE INSERT ON public.suppliers_additional_component_version FOR EACH ROW WHEN (current_user = 'co2p_app') EXECUTE FUNCTION public.co2p_45_insert_guard_suppliers_additional_component_version();",
            ],
            reverse_sql=[
                "DROP TRIGGER IF EXISTS co2p_45_insert_guard_suppliers_additional_component_version ON public.suppliers_additional_component_version;",
                "DROP TRIGGER IF EXISTS co2p_20_stamp_recorded_at ON public.suppliers_additional_component_version;",
                "DROP TRIGGER IF EXISTS co2p_20_stamp_created_at ON public.suppliers_additional_component;",
                "DROP FUNCTION IF EXISTS public.co2p_45_insert_guard_suppliers_additional_component_version();",
                "DROP FUNCTION IF EXISTS public.co2p_syv_org(uuid);",
                "DROP POLICY IF EXISTS p_all ON public.suppliers_additional_component_version;",
                "ALTER TABLE public.suppliers_additional_component_version DISABLE ROW LEVEL SECURITY;",
                "DROP POLICY IF EXISTS p_all ON public.suppliers_additional_component;",
                "ALTER TABLE public.suppliers_additional_component DISABLE ROW LEVEL SECURITY;",
            ],
        ),
    ]
