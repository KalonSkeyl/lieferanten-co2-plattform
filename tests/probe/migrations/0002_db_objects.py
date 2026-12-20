"""Database objects of the probe tables (06 13.6 Nr. 8, P02 D5): rights, same-org key, stamps,
the calc-input statement trigger and RLS. probe_parent uses the InitPlan policy form,
probe_record the direct form of 04 4.11, so ML-04-37 compares both without changing a policy."""

from django.db import migrations

from co2platform.platform.migration_ops import grant_app_rights, same_org_fk

SEARCH_PATH = "SET search_path = pg_catalog, public, pg_temp"
OWN = "supplier_org_id = public.co2p_ctx_org()"
SUP_OWN = f"public.co2p_ctx_kind() = 'supplier' AND {OWN}"
OP = "public.co2p_ctx_kind() = 'operator'"
OWN_ONCE = "supplier_org_id = (SELECT public.co2p_ctx_org())"
SUP_OWN_ONCE = f"(SELECT public.co2p_ctx_kind()) = 'supplier' AND {OWN_ONCE}"
OP_ONCE = "(SELECT public.co2p_ctx_kind()) = 'operator'"

FORWARD = [
    f"""CREATE FUNCTION public.probe_stamp_transaction_time() RETURNS trigger LANGUAGE plpgsql
  {SEARCH_PATH} AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    NEW.created_at := transaction_timestamp();
  ELSIF NEW.created_at IS DISTINCT FROM OLD.created_at THEN
    RAISE EXCEPTION 'E_STAMP_FIXED created_at' USING ERRCODE = 'P0001';
  END IF;
  RETURN NEW;
END $$;""",
    f"""CREATE FUNCTION public.probe_calc_input_lock() RETURNS trigger LANGUAGE plpgsql
  {SEARCH_PATH} AS $$
BEGIN
  PERFORM pg_advisory_xact_lock_shared(1, 0);
  RETURN NULL;
END $$;""",
    "CREATE TRIGGER co2p_20_stamp_recorded_at BEFORE INSERT OR UPDATE OF recorded_at"
    " ON public.probe_parent FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('recorded_at', 'a');",
    "CREATE TRIGGER probe_stamp_created_at BEFORE INSERT OR UPDATE OF created_at"
    " ON public.probe_parent FOR EACH ROW EXECUTE FUNCTION public.probe_stamp_transaction_time();",
    "CREATE TRIGGER co2p_20_stamp_recorded_at BEFORE INSERT OR UPDATE OF recorded_at"
    " ON public.probe_record FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('recorded_at', 'a');",
    "CREATE TRIGGER co2p_10_calc_input_lock BEFORE INSERT OR UPDATE OR DELETE"
    " ON public.probe_record FOR EACH STATEMENT EXECUTE FUNCTION public.probe_calc_input_lock();",
    "ALTER TABLE public.probe_parent ENABLE ROW LEVEL SECURITY;",
    f"CREATE POLICY p_sel ON public.probe_parent FOR SELECT USING (({OWN_ONCE}) OR ({OP_ONCE}));",
    f"CREATE POLICY p_ins ON public.probe_parent FOR INSERT WITH CHECK ({SUP_OWN_ONCE});",
    f"CREATE POLICY p_upd ON public.probe_parent FOR UPDATE USING ({OWN_ONCE}) WITH CHECK ({OWN_ONCE});",
    "ALTER TABLE public.probe_record ENABLE ROW LEVEL SECURITY;",
    f"CREATE POLICY p_sel ON public.probe_record FOR SELECT USING (({OWN}) OR ({OP}));",
    f"CREATE POLICY p_ins ON public.probe_record FOR INSERT WITH CHECK ({SUP_OWN});",
    f"CREATE POLICY p_lock ON public.probe_record FOR UPDATE USING (({OWN}) OR ({OP})) WITH CHECK (false);",
]
REVERSE = [
    "DROP POLICY IF EXISTS p_lock ON public.probe_record;",
    "DROP POLICY IF EXISTS p_ins ON public.probe_record;",
    "DROP POLICY IF EXISTS p_sel ON public.probe_record;",
    "ALTER TABLE public.probe_record DISABLE ROW LEVEL SECURITY;",
    "DROP POLICY IF EXISTS p_upd ON public.probe_parent;",
    "DROP POLICY IF EXISTS p_ins ON public.probe_parent;",
    "DROP POLICY IF EXISTS p_sel ON public.probe_parent;",
    "ALTER TABLE public.probe_parent DISABLE ROW LEVEL SECURITY;",
    "DROP TRIGGER IF EXISTS co2p_10_calc_input_lock ON public.probe_record;",
    "DROP TRIGGER IF EXISTS co2p_20_stamp_recorded_at ON public.probe_record;",
    "DROP TRIGGER IF EXISTS probe_stamp_created_at ON public.probe_parent;",
    "DROP TRIGGER IF EXISTS co2p_20_stamp_recorded_at ON public.probe_parent;",
    "DROP FUNCTION IF EXISTS public.probe_calc_input_lock();",
    "DROP FUNCTION IF EXISTS public.probe_stamp_transaction_time();",
]


class Migration(migrations.Migration):
    dependencies = [("probe", "0001_initial"), ("platform_db", "0001_policies")]

    operations = [
        grant_app_rights("probe_parent", ["SELECT", "INSERT", "UPDATE"]),
        grant_app_rights("probe_record", ["SELECT", "INSERT"], update_columns=["lock_anchor"]),
        same_org_fk(
            "probe_record", "parent_id", "probe_parent", name="probe_record_parent_same_org_fk"
        ),
        migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE),
    ]
