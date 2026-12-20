#!/bin/sh
# First start of an empty volume: create roles and database from roles.sql (06 11.6).
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v secrets_dir=/run/secrets -f /co2p-db/roles.sql
