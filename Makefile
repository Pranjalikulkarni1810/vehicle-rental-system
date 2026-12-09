# Short commands for macOS / Linux (and Windows with Git Bash + make).
# Windows PowerShell users: run the matching scripts\*.ps1 files instead (see README).
SHELL := bash
PY := $(shell if [ -x backend/.venv/bin/python ]; then echo .venv/bin/python; else echo .venv/Scripts/python; fi)

.PHONY: up down ps setup db seed seed-small run dev test test-backend test-frontend verify demo demo-reset train nightly e2e

up:            ## start MySQL + MongoDB containers
	docker compose up -d

down:
	docker compose down

ps:            ## show container health
	docker compose ps

setup:         ## install everything and create the database objects
	bash scripts/setup.sh

db:            ## (re)apply db/*.sql (safe to re-run)
	cd backend && $(PY) -m app.db.init

seed:          ## load the team dataset (data/dataset), train, nightly job, demo scenario, report
	bash scripts/seed.sh

seed-small:
	bash scripts/seed.sh --small

run dev:       ## start the API (8000) and the web app (5173)
	bash scripts/run.sh

train:
	cd backend && $(PY) -m app.ml.train --all
	cd backend && $(PY) -m app.ml.recommender

nightly:
	cd backend && $(PY) -m app.jobs.nightly --force

test: test-backend test-frontend

test-backend:
	cd backend && $(PY) -m pytest -q

test-frontend:
	cd frontend && npm run test

e2e:
	cd frontend && npx playwright test

verify:
	bash scripts/verify_all.sh

demo demo-reset:  ## rebuild the deterministic demo scenario of docs/DEMO.md
	cd backend && $(PY) -m app.seed.scenario_demo
