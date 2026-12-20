from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("platform", "0002_django_table_grants"),
        ("audit", "0001_initial"),
        ("accounts", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(
            sql=[
                "CREATE OR REPLACE FUNCTION public.co2p_ctx_org() RETURNS uuid LANGUAGE sql STABLE\n  SET search_path = pg_catalog, public, pg_temp AS $$ SELECT NULLIF(current_setting('app.org_id', true), '')::uuid $$;",
                "CREATE OR REPLACE FUNCTION public.co2p_ctx_user() RETURNS uuid LANGUAGE sql STABLE\n  SET search_path = pg_catalog, public, pg_temp AS $$ SELECT NULLIF(current_setting('app.user_id', true), '')::uuid $$;",
                "CREATE OR REPLACE FUNCTION public.co2p_ctx_kind() RETURNS text LANGUAGE sql STABLE\n  SET search_path = pg_catalog, public, pg_temp AS $$ SELECT NULLIF(current_setting('app.org_kind', true), '') $$;",
                "CREATE OR REPLACE FUNCTION public.co2p_ctx_role() RETURNS text LANGUAGE sql STABLE\n  SET search_path = pg_catalog, public, pg_temp AS $$ SELECT NULLIF(current_setting('app.role', true), '') $$;",
                "CREATE OR REPLACE FUNCTION public.co2p_20_stamp() RETURNS trigger LANGUAGE plpgsql\n  SET search_path = pg_catalog, public, pg_temp AS $$\nDECLARE c text := TG_ARGV[0]; art text := TG_ARGV[1]; n jsonb := to_jsonb(NEW); o jsonb;\nBEGIN\n  IF TG_OP = 'INSERT' THEN\n    IF art = 'b' THEN\n      IF n->>c IS NOT NULL THEN RAISE EXCEPTION 'E_STAMP_ON_INSERT %', c USING ERRCODE = 'P0001'; END IF;\n      RETURN NEW;\n    END IF;\n    RETURN jsonb_populate_record(NEW, jsonb_build_object(c, clock_timestamp()));\n  END IF;\n  o := to_jsonb(OLD);\n  IF art = 'u' THEN RETURN jsonb_populate_record(NEW, jsonb_build_object(c, clock_timestamp())); END IF;\n  IF n->c IS NOT DISTINCT FROM o->c THEN RETURN NEW; END IF;\n  IF art = 'b' AND o->>c IS NULL THEN RETURN jsonb_populate_record(NEW, jsonb_build_object(c, clock_timestamp())); END IF;\n  IF art = 'b' AND n->>c IS NULL AND TG_ARGV[2] = 'reset' THEN RETURN NEW; END IF;\n  RAISE EXCEPTION 'E_STAMP_FIXED %', c USING ERRCODE = 'P0001';\nEND $$;",
                "CREATE OR REPLACE FUNCTION public.co2p_40_immutable() RETURNS trigger LANGUAGE plpgsql\n  SET search_path = pg_catalog, public, pg_temp AS $$\nBEGIN\n  RAISE EXCEPTION 'E_IMMUTABLE %', TG_TABLE_NAME USING ERRCODE = 'P0001';\nEND $$;",
                "CREATE OR REPLACE FUNCTION public.co2p_41_no_truncate() RETURNS trigger LANGUAGE plpgsql\n  SET search_path = pg_catalog, public, pg_temp AS $$\nBEGIN\n  IF current_user = 'co2p_migrator' AND current_setting('co2p.test_flush', true) = 'on' THEN\n    RETURN NULL;\n  END IF;\n  RAISE EXCEPTION 'E_NO_TRUNCATE %', TG_TABLE_NAME USING ERRCODE = 'P0001';\nEND $$;",
                "CREATE TRIGGER co2p_20_stamp_link_shown_at BEFORE INSERT OR UPDATE OF link_shown_at ON public.accounts_invitation FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('link_shown_at', 'b');",
                "CREATE TRIGGER co2p_20_stamp_created_at BEFORE INSERT OR UPDATE OF created_at ON public.accounts_invitation FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('created_at', 'a');",
                "CREATE TRIGGER co2p_20_stamp_deactivated_at BEFORE INSERT OR UPDATE OF deactivated_at ON public.accounts_organization FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('deactivated_at', 'b', 'reset');",
                "CREATE TRIGGER co2p_20_stamp_setup_completed_at BEFORE INSERT OR UPDATE OF setup_completed_at ON public.accounts_organization FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('setup_completed_at', 'b');",
                "CREATE TRIGGER co2p_20_stamp_created_at BEFORE INSERT OR UPDATE OF created_at ON public.accounts_organization FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('created_at', 'a');",
                "CREATE TRIGGER co2p_20_stamp_activated_at BEFORE INSERT OR UPDATE OF activated_at ON public.accounts_user FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('activated_at', 'b');",
                "CREATE TRIGGER co2p_20_stamp_created_at BEFORE INSERT OR UPDATE OF created_at ON public.accounts_user FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('created_at', 'a');",
                "CREATE TRIGGER co2p_20_stamp_occurred_at BEFORE INSERT OR UPDATE OF occurred_at ON public.audit_event FOR EACH ROW EXECUTE FUNCTION public.co2p_20_stamp('occurred_at', 'a');",
                "CREATE TRIGGER co2p_40_immutable_audit_event BEFORE UPDATE OR DELETE ON public.audit_event FOR EACH ROW EXECUTE FUNCTION public.co2p_40_immutable();",
                "CREATE TRIGGER co2p_41_no_truncate_audit_event BEFORE TRUNCATE ON public.audit_event FOR EACH STATEMENT EXECUTE FUNCTION public.co2p_41_no_truncate();",
            ],
            reverse_sql=[
                "DROP TRIGGER IF EXISTS co2p_41_no_truncate_audit_event ON public.audit_event;",
                "DROP TRIGGER IF EXISTS co2p_40_immutable_audit_event ON public.audit_event;",
                "DROP TRIGGER IF EXISTS co2p_20_stamp_occurred_at ON public.audit_event;",
                "DROP TRIGGER IF EXISTS co2p_20_stamp_created_at ON public.accounts_user;",
                "DROP TRIGGER IF EXISTS co2p_20_stamp_activated_at ON public.accounts_user;",
                "DROP TRIGGER IF EXISTS co2p_20_stamp_created_at ON public.accounts_organization;",
                "DROP TRIGGER IF EXISTS co2p_20_stamp_setup_completed_at ON public.accounts_organization;",
                "DROP TRIGGER IF EXISTS co2p_20_stamp_deactivated_at ON public.accounts_organization;",
                "DROP TRIGGER IF EXISTS co2p_20_stamp_created_at ON public.accounts_invitation;",
                "DROP TRIGGER IF EXISTS co2p_20_stamp_link_shown_at ON public.accounts_invitation;",
                "DROP FUNCTION IF EXISTS public.co2p_41_no_truncate();",
                "DROP FUNCTION IF EXISTS public.co2p_40_immutable();",
                "DROP FUNCTION IF EXISTS public.co2p_20_stamp();",
                "DROP FUNCTION IF EXISTS public.co2p_ctx_role();",
                "DROP FUNCTION IF EXISTS public.co2p_ctx_kind();",
                "DROP FUNCTION IF EXISTS public.co2p_ctx_user();",
                "DROP FUNCTION IF EXISTS public.co2p_ctx_org();",
            ],
        ),
    ]
