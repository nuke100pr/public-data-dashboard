# Common tasks. `make help` lists them.
.PHONY: help install up down migrate probe ingest worker api web test test-unit test-db test-spark lint typecheck schema-test explain bench
PY ?= python3
TEST_DATABASE_URL ?= postgresql://pdd:pdd@localhost:5432/postgres

help:            ## show this help
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'
install:         ## install Python package (editable, with dev + spark extras) and frontend deps
	$(PY) -m pip install -e ".[dev,spark]" && cd frontend && npm ci
up:              ## start the core stack in Docker
	docker compose up -d --build
down:            ## stop everything
	docker compose --profile "*" down
migrate:         ## apply database migrations
	pdd migrate
probe:           ## verify the data.gov.in resource (needs OGD_API_KEY, OGD_RESOURCE_ID)
	pdd probe
ingest:          ## run one incremental ingestion now
	pdd ingest
worker:          ## run the scheduler worker
	pdd worker
api:             ## run the API with reload
	uvicorn pdd_api.main:app --reload --port 8000
web:             ## run the frontend dev server
	cd frontend && npm run dev
test: test-unit test-db test-spark  ## run every test suite
test-unit:       ## tests that need nothing external
	$(PY) -m pytest -q -m "not db and not spark"
test-db:         ## tests against PostgreSQL (TEST_DATABASE_URL)
	TEST_DATABASE_URL=$(TEST_DATABASE_URL) $(PY) -m pytest -q -m "db and not spark"
test-spark:      ## PySpark parity, Spark job and streaming tests (needs Java)
	TEST_DATABASE_URL=$(TEST_DATABASE_URL) $(PY) -m pytest -q -m spark
schema-test:     ## throw-away cluster schema smoke test (run as non-root)
	databases/postgresql/tests/run_schema_tests.sh
lint:            ## ruff
	ruff check .
typecheck:       ## mypy + tsc
	mypy common ingestion pipelines backend statistics && cd frontend && npx tsc -b --noEmit
explain:         ## PostgreSQL optimisation experiment (before/after plans)
	$(PY) -m pdd_bench.pg_explain --out benchmarks/results
bench:           ## analytical benchmark harness (see benchmarks/README.md)
	$(PY) -m pdd_bench.run --engines postgresql --out benchmarks/results
