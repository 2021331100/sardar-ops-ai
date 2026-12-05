# Owner: Sagor. Run from the repo root.
PY      ?= python3
VENV    := backend/.venv
BIN     := $(VENV)/bin
DB      ?= data/sardar.db
export PYTHONPATH := backend/src

.PHONY: setup hooks venv fixtures migrate api api-8001 api-8002 worker lb web test lint gen-api reset kill-8001 kill-worker chaos-db-lock test-chaos measure-latency up seed lock

setup: venv fixtures migrate  ## venv + deps + fixtures + migrations (+ npm install when frontend/ exists)
	@if [ -f frontend/package.json ]; then cd frontend && npm install; fi
	@[ -f .env ] || (cp .env.example .env && echo ".env created from .env.example - put your ANTHROPIC_API_KEY in it")

hooks:  ## opt in to the git hooks in .githooks/ (pre-commit: ruff, architecture, tsc; commit-msg: no AI attribution)
	git config core.hooksPath .githooks
	@echo "git hooks enabled from .githooks/ (Claude Code hooks are in .claude/settings.json and need no install)"

venv:
	@[ -x $(BIN)/python ] || $(PY) -m venv $(VENV)
	$(BIN)/pip install -q --upgrade pip
	$(BIN)/pip install -q -r backend/requirements.lock
	$(BIN)/pip install -q --no-deps -e 'backend[dev]'

lock:  ## re-pin backend/requirements.lock from the current venv (after changing pyproject.toml)
	@{ echo "# Owner: Sagor. Exact versions the team tested with (statement §14D). Regenerate: make lock"; \
	  $(BIN)/pip freeze --exclude-editable | grep -v '^-e'; } > backend/requirements.lock

fixtures:  ## copy organizer fixtures (pset_final is read-only, never edited)
	@[ -d pset_final/fixtures ] || (echo "pset_final/ missing: git clone https://github.com/LotifurShabbir/pset_final.git pset_final" && exit 1)
	rm -rf fixtures && cp -r pset_final/fixtures fixtures

migrate:
	$(BIN)/python -m sardar.adapters.store.migrate --db $(DB)

api-8001:
	SARDAR_INSTANCE=api-8001 $(BIN)/uvicorn sardar.app.main:app --port 8001
api-8002:
	SARDAR_INSTANCE=api-8002 $(BIN)/uvicorn sardar.app.main:app --port 8002
api:  ## two instances (R17)
	$(MAKE) -j2 api-8001 api-8002

up:  ## everything for the demo: two API instances, worker, web (+ nginx :8080 when installed). Ctrl+C stops all
	@if command -v nginx >/dev/null; then $(MAKE) -j5 api-8001 api-8002 worker lb web; else $(MAKE) -j4 api-8001 api-8002 worker web; fi

seed:  ## demo data: replay every scenario through the running API (SEED=7 regenerates fixtures first)
	$(BIN)/python infra/seed.py --api $$(command -v nginx >/dev/null && echo http://localhost:8080/api || echo http://localhost:8001/api) $(if $(SEED),--seed $(SEED),)

worker:
	$(BIN)/python -m sardar.app.worker

lb:  ## nginx on :8080 in front of 8001/8002 (needs: sudo apt install nginx)
	@command -v nginx >/dev/null || (echo "nginx not installed: sudo apt install nginx" && exit 1)
	mkdir -p var/nginx
	nginx -p $(CURDIR)/var/nginx -c $(CURDIR)/infra/nginx.conf -g 'daemon off;'

web:  ## vite :5173; proxies /api to nginx :8080, or straight to :8001 when nginx is not installed
	cd frontend && VITE_API_TARGET=$$(command -v nginx >/dev/null && echo http://localhost:8080 || echo http://localhost:8001) npm run dev

lint:
	$(BIN)/ruff check backend

test: lint
	cd backend && .venv/bin/pytest

gen-api:  ## regenerate frontend/src/api/types.ts from the running API's OpenAPI
	cd frontend && npm run gen:api

reset:  ## wipe local data (events, incidents) and re-migrate
	rm -f $(DB) $(DB)-wal $(DB)-shm
	$(MAKE) migrate

kill-8001:  ## R17 demo: kill one API instance
	-pkill -f 'uvicorn sardar.app.main:app --port 8001'

kill-worker:  ## R17 demo: SIGKILL the worker mid-job; `make worker` again takes the job over after its lease
	-pkill -9 -f 'python -m sardar.app.worker'

chaos-db-lock:  ## fail-closed demo (14C): hold the DB write lock; writes get DEGRADED_READ_ONLY, reads work
	$(BIN)/python infra/hold_db_lock.py $(DB) $(HOLD)

test-chaos:  ## real-process drills: worker killed mid-job, store lock, missing migrations
	cd backend && .venv/bin/pytest tests/core/test_chaos.py -v

measure-latency:  ## own SLO evidence: client-side p50/p95/p99 of GET /api/incidents (URL=, C=, SECS=)
	$(BIN)/python infra/measure_latency.py --url $(or $(URL),http://localhost:8080/api/incidents) --concurrency $(or $(C),8) --seconds $(or $(SECS),30)
