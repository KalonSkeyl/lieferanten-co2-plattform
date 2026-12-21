from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("platform_db", "0009_supplier_imports"), ("suppliers", "0003_reviews")]

    operations = [
        migrations.RunSQL(
            sql=[
                "ALTER TABLE public.suppliers_comment ENABLE ROW LEVEL SECURITY;",
                "CREATE POLICY p_sel ON public.suppliers_comment FOR SELECT USING (supplier_org_id = public.co2p_ctx_org() OR public.co2p_ctx_kind() = 'operator');",
                "CREATE POLICY p_ins ON public.suppliers_comment FOR INSERT WITH CHECK (supplier_org_id = public.co2p_ctx_org() OR public.co2p_ctx_kind() = 'operator');",
                "CREATE POLICY p_upd ON public.suppliers_comment FOR UPDATE USING (supplier_org_id = public.co2p_ctx_org() OR public.co2p_ctx_kind() = 'operator') WITH CHECK (supplier_org_id = public.co2p_ctx_org() OR public.co2p_ctx_kind() = 'operator');",
                "CREATE POLICY p_del ON public.suppliers_comment FOR DELETE USING (supplier_org_id = public.co2p_ctx_org() OR public.co2p_ctx_kind() = 'operator');",
                "ALTER TABLE public.suppliers_review_decision ENABLE ROW LEVEL SECURITY;",
                "CREATE POLICY p_sel ON public.suppliers_review_decision FOR SELECT USING (supplier_org_id = public.co2p_ctx_org() OR public.co2p_ctx_kind() = 'operator');",
                "CREATE POLICY p_ins ON public.suppliers_review_decision FOR INSERT WITH CHECK (public.co2p_ctx_kind() = 'operator');",
                "CREATE POLICY p_upd ON public.suppliers_review_decision FOR UPDATE USING (public.co2p_ctx_kind() = 'operator') WITH CHECK (public.co2p_ctx_kind() = 'operator');",
                "CREATE POLICY p_del ON public.suppliers_review_decision FOR DELETE USING (public.co2p_ctx_kind() = 'operator');",
                "CREATE OR REPLACE FUNCTION public.co2p_45_insert_guard_suppliers_review_decision() RETURNS trigger LANGUAGE plpgsql\n  SET search_path = pg_catalog, public, pg_temp AS $$ BEGIN IF (public.co2p_ctx_kind() = 'operator' AND NEW.decided_by_id = public.co2p_ctx_user() AND public.co2p_dv_open(NEW.dataset_version_id)) IS NOT TRUE THEN RAISE EXCEPTION 'E_REVIEW_CONTEXT' USING ERRCODE = 'P0001', DETAIL = 'GW-37'; END IF; /* Betreiber; Version `submitted` */ RETURN NEW ; END $$;",
                "CREATE OR REPLACE FUNCTION public.co2p_45_insert_guard_suppliers_comment() RETURNS trigger LANGUAGE plpgsql\n  SET search_path = pg_catalog, public, pg_temp AS $$ BEGIN IF (NEW.author_id = public.co2p_ctx_user() AND (public.co2p_ctx_kind() = 'operator' OR NEW.kind = 'comment') AND (NEW.kind <> 'return' OR public.co2p_dv_open(NEW.dataset_version_id)) AND (NEW.kind <> 'revocation' OR public.co2p_ctx_role() = 'operator_admin')) IS NOT TRUE THEN RAISE EXCEPTION 'E_COMMENT_CONTEXT' USING ERRCODE = 'P0001', DETAIL = 'GW-40'; END IF; /* Lieferant nur `comment`; `return` an `submitted`; `revocation` nur `operator_admin` */ RETURN NEW ; END $$;",
                "CREATE OR REPLACE FUNCTION public.co2p_46_delete_guard_suppliers_comment() RETURNS trigger LANGUAGE plpgsql\n  SET search_path = pg_catalog, public, pg_temp AS $$ BEGIN IF (false) IS NOT TRUE THEN RAISE EXCEPTION 'E_DELETE_FORBIDDEN' USING ERRCODE = 'P0001', DETAIL = 'GW-41'; END IF; /* nie (Bereinigung als Eigentümer) */ RETURN OLD ; END $$;",
                "CREATE TRIGGER co2p_20_stamp_created_at BEFORE INSERT OR UPDATE OF created_at ON public.suppliers_comment FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('created_at', 'a');",
                "CREATE TRIGGER co2p_20_stamp_created_at BEFORE INSERT OR UPDATE OF created_at ON public.suppliers_review_decision FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('created_at', 'a');",
                "CREATE TRIGGER co2p_45_insert_guard_suppliers_review_decision BEFORE INSERT ON public.suppliers_review_decision FOR EACH ROW WHEN (current_user = 'co2p_app') EXECUTE FUNCTION public.co2p_45_insert_guard_suppliers_review_decision();",
                "CREATE TRIGGER co2p_45_insert_guard_suppliers_comment BEFORE INSERT ON public.suppliers_comment FOR EACH ROW WHEN (current_user = 'co2p_app') EXECUTE FUNCTION public.co2p_45_insert_guard_suppliers_comment();",
                "CREATE TRIGGER co2p_46_delete_guard_suppliers_comment BEFORE DELETE ON public.suppliers_comment FOR EACH ROW WHEN (current_user = 'co2p_app') EXECUTE FUNCTION public.co2p_46_delete_guard_suppliers_comment();",
            ],
            reverse_sql=[
                "DROP TRIGGER IF EXISTS co2p_46_delete_guard_suppliers_comment ON public.suppliers_comment;",
                "DROP TRIGGER IF EXISTS co2p_45_insert_guard_suppliers_comment ON public.suppliers_comment;",
                "DROP TRIGGER IF EXISTS co2p_45_insert_guard_suppliers_review_decision ON public.suppliers_review_decision;",
                "DROP TRIGGER IF EXISTS co2p_20_stamp_created_at ON public.suppliers_review_decision;",
                "DROP TRIGGER IF EXISTS co2p_20_stamp_created_at ON public.suppliers_comment;",
                "DROP FUNCTION IF EXISTS public.co2p_46_delete_guard_suppliers_comment();",
                "DROP FUNCTION IF EXISTS public.co2p_45_insert_guard_suppliers_comment();",
                "DROP FUNCTION IF EXISTS public.co2p_45_insert_guard_suppliers_review_decision();",
                "DROP POLICY IF EXISTS p_del ON public.suppliers_review_decision;",
                "DROP POLICY IF EXISTS p_upd ON public.suppliers_review_decision;",
                "DROP POLICY IF EXISTS p_ins ON public.suppliers_review_decision;",
                "DROP POLICY IF EXISTS p_sel ON public.suppliers_review_decision;",
                "ALTER TABLE public.suppliers_review_decision DISABLE ROW LEVEL SECURITY;",
                "DROP POLICY IF EXISTS p_del ON public.suppliers_comment;",
                "DROP POLICY IF EXISTS p_upd ON public.suppliers_comment;",
                "DROP POLICY IF EXISTS p_ins ON public.suppliers_comment;",
                "DROP POLICY IF EXISTS p_sel ON public.suppliers_comment;",
                "ALTER TABLE public.suppliers_comment DISABLE ROW LEVEL SECURITY;",
            ],
        ),
    ]
