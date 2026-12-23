API := cd api &&
export DATABASE_URL ?= postgresql+asyncpg://resy:resy@localhost:5433/resy_booker
export TEST_DATABASE_URL ?= postgresql+asyncpg://resy:resy@localhost:5433/resy_booker_test

WEB := cd web &&

.PHONY: install db up down migrate seed geocode worker api web web-build test test-unit test-web lint fmt typecheck stats \
	prod-db prod-down prod-migrate prod-copy-from-dev prod-backup prod-psql prod-api prod-worker render-url render-psql render-copy

install:        ## Install Python + web deps
	$(API) uv sync
	$(WEB) npm install

db:             ## Start Postgres only (for local dev)
	docker compose up -d db

up:             ## Start db + api + worker in Docker
	docker compose up -d --build

down:
	docker compose down

migrate:
	$(API) uv run alembic upgrade head

seed: migrate   ## Import Pearl's CC BY 4.0 release-window dataset, then place map pins
	$(API) uv run python -m scripts.seed ../data/restaurant-release-windows.csv
	$(API) uv run python -m scripts.geocode

geocode:        ## Approximate map pins (offline city-level fallback; no third-party calls)
	$(API) uv run python -m scripts.geocode

worker:
	$(API) uv run python -m app.infra.worker

api:
	$(API) uv run uvicorn app.main:app --reload --port 8000

web:            ## Frontend dev server on http://localhost:5174 (needs `make api`)
	$(WEB) npm run dev

web-build:
	$(WEB) npm run build

test:           ## Unit + integration (needs `make db`), then the web unit tests
	$(API) uv run pytest -q
	$(WEB) npm test

test-web:
	$(WEB) npm test

test-unit:
	$(API) uv run pytest -q tests/unit

lint:
	$(API) uv run ruff check . && uv run ruff format --check .

fmt:
	$(API) uv run ruff check --fix . && uv run ruff format .

typecheck:
	$(API) uv run mypy app

stats:
	curl -s localhost:8000/v1/stats | python3 -m json.tool

# ---- Production (the Cloudflare-hosted copy) ---------------------------------------------
# Its own Postgres container (docker-compose.prod.yml) on 127.0.0.1:5434; password in .env.prod.
# Every prod target takes DATABASE_URL from .env.prod, so none can touch the dev database.
PROD_ENV := set -a && . ../.env.prod && set +a && export DATABASE_URL="$$PROD_DATABASE_URL" &&
PROD_COMPOSE := docker compose -f docker-compose.prod.yml
PROD_SQL := docker exec resy-booker-prod-db psql -U resy_prod -d resy_booker

prod-db:        ## Start the production Postgres (separate container and data)
	$(PROD_COMPOSE) up -d --wait

prod-down:      ## Stop the production Postgres (its data stays in its volume)
	$(PROD_COMPOSE) down

prod-migrate:   ## Bring the production schema up to date
	$(API) $(PROD_ENV) uv run alembic upgrade head

prod-copy-from-dev: ## One-time: copy dev into prod (refuses if prod already has accounts, unless FORCE=1)
	@n=$$($(PROD_SQL) -Atc "select count(*) from users" 2>/dev/null || echo 0); \
	if [ "$$n" != "0" ] && [ "$(FORCE)" != "1" ]; then \
	  echo "Prod already has $$n accounts; not overwriting. Run make prod-backup first, then FORCE=1."; exit 1; fi
	docker exec resy-booker-db-1 pg_dump -U resy -d resy_booker -Fc --no-owner \
	  | docker exec -i resy-booker-prod-db pg_restore -U resy_prod -d resy_booker --no-owner --clean --if-exists

prod-backup:    ## Save a dated dump of prod to backups/ (gitignored)
	mkdir -p backups
	docker exec resy-booker-prod-db pg_dump -U resy_prod -d resy_booker -Fc > backups/prod-$$(date +%Y%m%d-%H%M%S).dump

prod-psql:      ## Open psql on prod
	docker exec -it resy-booker-prod-db psql -U resy_prod -d resy_booker

prod-api:       ## API against prod on 127.0.0.1:8010 (no reload); the tunnel points here
	$(API) $(PROD_ENV) uv run uvicorn app.main:app --host 127.0.0.1 --port 8010

prod-worker:    ## Background worker against prod
	$(API) $(PROD_ENV) uv run python -m app.infra.worker

# ---- Render (the hosted copy) ------------------------------------------------------------
# Put Render's *External* Database URL in .env.prod as RENDER_DATABASE_URL=... (never in chat or git).
PG_CLIENT := docker run --rm -i -e PGCONNECT_TIMEOUT=15 postgres:16

render-url:     ## Save Render's External Database URL from the clipboard into .env.prod (never printed)
	@u="$$(pbpaste)"; case "$$u" in postgres://*|postgresql://*) ;; *) echo "The clipboard doesn't hold a database address. Click the copy icon on Render's External Database URL first."; exit 1;; esac; \
	grep -v '^RENDER_DATABASE_URL=' .env.prod > .env.prod.tmp; printf 'RENDER_DATABASE_URL=%s\n' "$$u" >> .env.prod.tmp; \
	mv .env.prod.tmp .env.prod; chmod 600 .env.prod; echo "Saved RENDER_DATABASE_URL to .env.prod"

render-psql:    ## psql into Render's database (first add your IP under the database's Networking settings)
	@set -a && . ./.env.prod && set +a && test -n "$$RENDER_DATABASE_URL" || { echo "Run make render-url first"; exit 1; }; \
	docker run --rm -it -e PGCONNECT_TIMEOUT=15 postgres:16 psql "$$RENDER_DATABASE_URL" \
	  || echo "Couldn't connect: is your IP ($$(curl -s -m 5 https://api.ipify.org)) in the database's PostgreSQL Inbound IP Rules?"

render-copy:    ## One-time: copy the local prod database into Render (refuses if Render has accounts, unless FORCE=1)
	@set -a && . ./.env.prod && set +a && test -n "$$RENDER_DATABASE_URL" || { echo "Add RENDER_DATABASE_URL to .env.prod first"; exit 1; }; \
	n=$$($(PG_CLIENT) psql "$$RENDER_DATABASE_URL" -Atc "select count(*) from users" 2>/dev/null || echo 0); \
	if [ "$$n" != "0" ] && [ "$(FORCE)" != "1" ]; then echo "Render already has $$n accounts; not overwriting (FORCE=1 to replace)."; exit 1; fi; \
	docker exec resy-booker-prod-db pg_dump -U resy_prod -d resy_booker -Fc --no-owner --no-privileges \
	  | $(PG_CLIENT) pg_restore -d "$$RENDER_DATABASE_URL" --no-owner --no-privileges --clean --if-exists; \
	$(PG_CLIENT) psql "$$RENDER_DATABASE_URL" -Atc "select 'venues='||(select count(*) from venues)||' users='||(select count(*) from users)||' schema='||(select version_num from alembic_version)"
