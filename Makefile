# Make targets of 06 13.4 (P01-P03). The database starts on demand; stop it with `make down`.
.DEFAULT_GOAL := check

UV_RUN := uv run --env-file .env
UV_TEST := uv run --env-file .env --env-file .env.test
UV_MIGRATE := uv run --env-file .env --env-file .env.migrate
BUILD_ENV := env APP_ENV=production uv run --env-file deploy/build.env

# CI provides PostgreSQL as a service container (06 13.5).
ifndef CI
DB_UP := up
endif

.PHONY: setup env up down migrate migrations migrations-check fmt fmt-check lint typecheck \
	lint-imports vendor-check test check check-all audit secrets deploy-check db-reset \
	run e2e e2e-setup bootstrap mail-up seed-demo

setup:
	uv sync --locked
	$(MAKE) env migrate

env:
	uv run python tools/make_env.py --write

up:
	docker compose up -d --wait db

down:
	docker compose --profile mail stop

migrate: $(DB_UP)
	$(UV_MIGRATE) python manage.py migrate

migrations:
	$(UV_MIGRATE) python manage.py makemigrations $(APP) $(if $(NAME),--name $(NAME))
	$(if $(APP),uv run ruff format co2platform/$(APP)/migrations)

migrations-check:
	$(UV_TEST) python manage.py makemigrations --check --dry-run

fmt:
	uv run ruff format .
	uv run ruff check --fix .

fmt-check:
	uv run ruff format --check .

lint:
	uv run ruff check .

typecheck:
	$(UV_TEST) mypy co2platform tests

lint-imports:
	uv run lint-imports

vendor-check:
	uv run python tools/vendor.py check

test: $(DB_UP)
	$(UV_TEST) coverage run -m pytest
	uv run coverage report
	uv run coverage report --fail-under=95 --include=co2platform/accounts/policy.py
	uv run coverage report --fail-under=95 --include='co2platform/calc/*'

check: fmt-check lint typecheck lint-imports vendor-check test

check-all: check audit secrets migrations-check deploy-check

audit:
	mkdir -p build
	uv export --locked --no-dev --no-emit-project --output-file build/requirements.txt
	uvx pip-audit@2.10.1 --strict --require-hashes --disable-pip --requirement build/requirements.txt

secrets:
	docker run --rm -v "$(CURDIR):/repo" zricethezav/gitleaks:v8.30.1 git /repo --redact --no-banner

deploy-check:
	uv run python tools/make_env.py --write --build-secrets
	$(BUILD_ENV) python manage.py collectstatic --noinput --verbosity 0 && \
	$(BUILD_ENV) python manage.py check --deploy --fail-level WARNING; \
	status=$$?; rm -rf build/secrets; exit $$status

db-reset:
	@test "$(APP_ENV)" != production || { echo "db-reset: refused for APP_ENV=production" >&2; exit 1; }
	@! grep -qx 'APP_ENV=production' .env 2>/dev/null || { echo "db-reset: refused for APP_ENV=production" >&2; exit 1; }
	@printf 'Datenbank-Volume löschen? [ja/nein] '; read answer; test "$$answer" = ja
	docker compose --profile mail down --volumes

run: $(DB_UP)
	$(UV_RUN) python manage.py runserver 127.0.0.1:8000

bootstrap: $(DB_UP)
	$(UV_RUN) python manage.py bootstrap_operator --company-name "Betreiber (lokal)" --email admin@example.test --skip-existing

seed-demo: $(DB_UP)
	$(UV_RUN) python manage.py seed_demo --email admin@example.test --supplier-email stahl@example.test

e2e-setup:
	uv run playwright install chromium

e2e: $(DB_UP)
	$(UV_TEST) pytest -m e2e

mail-up:
	docker compose --profile mail up -d --wait mailpit
