# Lieferanten-CO2-Plattform

University project: a web platform on which a manufacturer collects CO2 data from its suppliers, calculates product carbon footprints (GHG Protocol Scope 3 category 1), shows hotspots and exports footprints in the PACT format.

Stack: Python 3.14, Django 6.1, htmx, PostgreSQL 18.

## Prerequisites

- uv 0.13.14
- Docker with Compose v2
- GNU Make
- git

## Setup

    make setup

`make setup` installs the locked dependencies, creates `secrets/` and `.env`, starts the
database container and applies the migrations as the owner role. `tools/make_env.py` only lists
the files it would create unless it is called with `--write`, and it never overwrites existing
files; `--build-secrets` writes throwaway secrets for `make deploy-check` to `build/secrets/`.

## Everyday commands

| Command | Purpose |
|---|---|
| `make check` | format check, lint, type check, import contracts, tests |
| `make check-all` | `make check` plus dependency audit, secret scan, migration check, deploy check |
| `make up` / `make down` | start / stop the database container |
| `make migrate` | apply migrations as `co2p_migrator` |
| `make db-reset` | delete the local database volume after confirmation |

The database container runs only while needed; stop it with `make down`.

## Database roles

The application and every test connect as `co2p_app`, which owns no database object and is
subject to row-level security. Migrations run as `co2p_migrator`, the owner of the schema.

License: not yet decided; all rights reserved until a license file is added.
