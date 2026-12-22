API := cd api &&
export DATABASE_URL ?= postgresql+asyncpg://resy:resy@localhost:5433/resy_booker
export TEST_DATABASE_URL ?= postgresql+asyncpg://resy:resy@localhost:5433/resy_booker_test

WEB := cd web &&

.PHONY: install db up down migrate seed geocode worker api web web-build test test-unit test-web lint fmt typecheck stats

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
