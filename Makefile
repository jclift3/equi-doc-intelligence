# make web        set up on first run, then open the web app (http://localhost:8000)
# make ui         rebuild the web app after changing web/src (needs Node 20+)
# make test       unit + fault-injection tests (no API key needed)
# make check      lint + tests + key-free error-injection gate + UI typecheck/build
# make eval       full eval against the real API (~$2)
# make inject     error-injection eval of the checks (no API key)
# make retrieval  search eval: keyword vs meaning vs hybrid (no API key; downloads an open embedding model once)
# make live-demo  onboarding and live feed with a stand-in Drive and model (no keys), http://localhost:8011
# make sync FOLDER=<drive folder id or url>   one Drive sync pass

PY   := $(shell command -v python3.12 || command -v python3)
VENV := .venv
BIN  := $(VENV)/bin

.PHONY: web ui test lint check eval inject retrieval sync auth setup live-demo

$(BIN)/.installed: requirements.txt
	$(PY) -m venv $(VENV)
	$(BIN)/pip install -q --upgrade pip
	$(BIN)/pip install -q -r requirements.txt
	@touch $@

.env:
	cp .env.example .env
	@echo "Created .env: add your model provider API key to it (see .env.example)."

setup: $(BIN)/.installed .env

web: setup
	@(sleep 2; (open http://localhost:8000 || xdg-open http://localhost:8000) >/dev/null 2>&1) &
	$(BIN)/uvicorn api.server:app --port 8000

ui:
	npm --prefix web install && npm --prefix web run build

test: $(BIN)/.installed
	$(BIN)/pytest -q

lint: $(BIN)/.installed
	@command -v ruff >/dev/null 2>&1 && ruff check docintel api deploy evals tests || $(BIN)/python -m ruff check docintel api deploy evals tests

check: lint test
	$(BIN)/python -m evals.inject_errors --no-write --gate
	npm --prefix web run build

eval: setup
	$(BIN)/python -m evals.run_evals --qa

inject: $(BIN)/.installed
	$(BIN)/python -m evals.inject_errors

retrieval: $(BIN)/.installed
	$(BIN)/python -m evals.retrieval_eval

auth: setup
	$(BIN)/python -m docintel.sync auth

sync: setup
	$(BIN)/python -m docintel.sync once --folder $(FOLDER)

live-demo: $(BIN)/.installed
	$(BIN)/python -m docs.figures.live_demo
