# Lieferanten-CO2-Plattform

University project: a web platform on which a manufacturer collects CO2 data from its suppliers, calculates product carbon footprints (GHG Protocol Scope 3 category 1), shows hotspots and exports footprints in the PACT format.

Stack: Python 3.14, Django 6.1, htmx, PostgreSQL 18.

## Prerequisites

- uv 0.13.14
- Docker with Compose v2
- GNU Make
- git

Python itself does not have to be installed: uv downloads Python 3.14 on the first run.

## Setup

Step by step for a machine that has never run the project. On Windows use WSL2 with Docker
Desktop and run every command inside the WSL shell.

1. Install the tools.
   - git and GNU Make: on macOS `xcode-select --install`, on Debian or Ubuntu
     `sudo apt install git make`.
   - Docker: Docker Desktop (macOS, Windows) or Docker Engine with the Compose plugin (Linux).
     Start it and check with `docker compose version`.
   - uv: follow https://docs.astral.sh/uv/getting-started/installation/ and check with
     `uv --version`.
2. Get the code. The repository is private, so the owner has to add your GitHub account as a
   collaborator first.

       git clone https://github.com/KalonSkeyl/lieferanten-co2-plattform.git
       cd lieferanten-co2-plattform

3. Prepare the project.

       make setup

   This installs the locked dependencies into `.venv`, writes `.env` and random local secrets
   under `secrets/` (both are ignored by git and stay on your machine), starts the PostgreSQL
   container and applies the migrations.
4. Start the mail server and load the demo data.

       make mail-up
       make seed-demo

5. Start the application and leave the terminal open.

       make run

6. Set your password. Nobody has a password after the demo is loaded; accounts start with an
   invitation mail. Open the local inbox at http://127.0.0.1:8025, open the invitation to
   `admin@example.test` (operator) or `stahl@example.test` (supplier), follow the link and set
   a password. Then log in at http://127.0.0.1:8000/account/login/. If you forget the password,
   use "Passwort vergessen" on the login page; the reset mail arrives in the same inbox.
7. When you are done, stop the server with Ctrl+C and the containers with `make down`. The data
   stays; next time `make mail-up` and `make run` are enough.

After `git pull`, run `make setup` again; it installs new dependencies and applies new
migrations.

If something does not work:

- "Cannot connect to the Docker daemon": Docker is not running. Start it and repeat the command.
- "port is already allocated" or "Address already in use": another program uses one of the
  ports 8000 (application), 8025 and 1025 (Mailpit) or 55432 (PostgreSQL). Stop it and repeat
  the command.
- `make seed-demo` says the platform already has an operator: the demo is already loaded; go on
  with `make run`. To start from an empty database see step 3 of the quick start.
- The invitation link says "Link nicht gültig": it was already used. Log in, or use "Passwort
  vergessen".
- The page is reachable only from your own machine; `make run` binds to 127.0.0.1 on purpose.

## Quick start

    make setup
    make mail-up
    make seed-demo
    make run

1. `make setup` installs the locked dependencies, creates `secrets/` and `.env`, starts the
   database container and applies the migrations as the owner role.
2. `make mail-up` starts Mailpit, the local mail server; its inbox is at http://127.0.0.1:8025.
3. `make seed-demo` fills the empty development database with the demo: the operator
   "Beispiel Maschinenbau GmbH" with its company data, the active seed factor set, one ERP
   import (product PG-4711 with four purchased parts and three suppliers), a data request to
   Stahl S GmbH with one submitted and approved dataset, own manufacturing of PG-4711, one
   product run and one Scope 3 run. It refuses a platform that already has an operator, does
   not run with `APP_ENV=production` and stops if the mail server is not reachable; in all
   three cases it changes nothing. If the mail server is not reachable, start `make mail-up`
   and run it again. If it already has an operator, start again with `make db-reset`,
   `make setup`, `make mail-up` and `make seed-demo`. If it stops after the operator was
   created, it says so and names the cause: that is a half demo, and the same four commands
   start it again.
4. `make run` serves the application at http://127.0.0.1:8000 until you stop it with Ctrl+C.
5. `seed-demo` creates no password and prints no link. It invites `admin@example.test`
   (operator administrator) and `stahl@example.test` (administrator of Stahl S GmbH); with the
   server running, open the invitation mail in Mailpit, set a password and log in at
   http://127.0.0.1:8000/account/login/. Invitations are valid for 14 days; after that only the
   way back through `make db-reset` helps.

What you see as operator: "Übersicht" (`/operator/dashboard/`) with Scope 3 of 123,097 t CO2e,
a supplier data share of 48,4 % and PG-4711 with a PCF of 59,13 kg CO2e per piece; the target
tracking of the top suppliers; the Scope 3 report as page and CSV (`/operator/reports/scope3/`);
on the run page of PG-4711 the link "Exportieren (PACT-Datenmodell 3.0.3)" to the preview and
the JSON file. As supplier you see the data request and the approved part.

Stop the containers with `make down` when you are done.

## Checks

| Command | Purpose |
|---|---|
| `make check` | format check, lint, type check, import contracts, tests |
| `make check-all` | `make check` plus dependency audit, secret scan, migration check, deploy check |
| `make e2e-setup` | install Chromium for Playwright (once) |
| `make e2e` | browser tests with Playwright and Chromium |

`tools/make_env.py` only lists the files it would create unless it is called with `--write`, and
it never overwrites existing files; `--build-secrets` writes throwaway secrets for
`make deploy-check` to `build/secrets/`.

## Everyday commands

| Command | Purpose |
|---|---|
| `make up` / `make down` | start the database container / stop it and Mailpit |
| `make migrate` | apply migrations as `co2p_migrator` |
| `make bootstrap` | create only the operator and invite its first administrator (no demo data) |
| `make seed-demo` | demo data on an empty platform (see Quick start) |
| `make db-reset` | delete the local database volume after confirmation |

The database container runs only while needed; stop it with `make down`.

## Structure

The Django project `co2platform` has one app per module, in layers from top to bottom:
`reporting` (dashboard, target tracking, Scope 3 report, PACT export), `runs` (product and
Scope 3 runs, results, `seed_demo`), `suppliers` (data requests, supplier entry by form and CSV,
review, own manufacturing, demo generator), `erp` (parts, bills of materials, purchases and
suppliers from ERP files), `factors` (emission factors, factor sets, material catalogue),
`accounts` (organizations, users, invitations, setup, rights matrix) and `audit`; below them
`platform` (database context, row-level security, locks, errors, mail) and `calc`, the pure
calculation core without Django. A layer imports only from layers below it; `make lint-imports`
checks the layers and the models of `accounts`, `audit`, `runs` and `reporting`, which only the
owning app imports.

## Database roles

The application and every test connect as `co2p_app`, which owns no database object and is
subject to row-level security. Migrations run as `co2p_migrator`, the owner of the schema.

## Known limitations

- The demo is small (one product, four purchased parts, three suppliers); the platform has not
  been measured with the planned size of 150 suppliers and 3,000 parts.
- Suppliers enter data only as site totals with material inputs or as trade goods; there is no
  way to enter a supplier PCF, so the primary data share (PACT) of the demo stays 0 %.
- One open data request per supplier and year; no mail except the invitation.
- Own manufacturing is a single value per product, set by a service (`seed_demo` does it); there
  is no page for it. The PACT export blocks every product without own manufacturing, so a
  product created through the pages cannot be exported; only the demo product can.
- The PACT export holds one footprint per file, checks the schema with a hand-written check
  against a copy of the PACT OpenAPI file that is not in the repository, and uses a fixed
  platform default for excluded emissions (5 %) and missing processing (2 %).
- Report and PACT files are rebuilt from the stored run on every download; only the export
  protocol (and for PACT the checksum) is stored.
- The report CSV uses the export form with a decimal point; a German Excel may read some figures
  as dates (not checked).
- Runs are calculated one product at a time ("calculate all" is missing); there is no filter,
  no paging and no comparison of two runs.
- No study with test persons: the 30-minute entry goal, use without training and the SUS score
  are not measured.
- The seed emission factors are a small subset; see `NOTICE-factors.md` for sources and open
  points of their terms of use.

License: not yet decided; all rights reserved until a license file is added.
