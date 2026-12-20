-- Roles and database of the platform (06 8.2, 11.6); run once as superuser:
--   psql -v ON_ERROR_STOP=1 -v secrets_dir=<directory> -f docker/db/roles.sql
-- Passwords come from files via psql backquotes and never appear on a command line.
\set app_password `cat :'secrets_dir'/db_app_password`
\set migrator_password `cat :'secrets_dir'/db_migrator_password`

SET log_min_error_statement = panic;
CREATE ROLE co2p_migrator LOGIN NOSUPERUSER NOCREATEROLE NOBYPASSRLS CREATEDB PASSWORD :'migrator_password';
CREATE ROLE co2p_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD :'app_password';
GRANT co2p_app TO co2p_migrator;

CREATE DATABASE co2platform OWNER co2p_migrator;
REVOKE ALL ON DATABASE co2platform FROM PUBLIC;
GRANT CONNECT ON DATABASE co2platform TO co2p_app;
