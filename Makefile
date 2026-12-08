# make web      set up on first run, then open the web app (http://localhost:8000)
# make app      the earlier Streamlit app, same data
# make ui       rebuild the web app after changing web/src (needs Node 20+)
# make test     unit + pipeline tests (no API key needed)
# make eval     full eval against the real API (~$1.30)
# make inject   error-injection eval of the checks (no API key)
# make retrieval  search eval: keyword vs meaning vs hybrid (no API key; downloads an open embedding model once)
# make live-demo  the onboarding and live feed with a stand-in Drive and model (no keys), http://localhost:8011
# make sync FOLDER=<drive folder id or url>   one Drive sync pass

PY  := $(shell command -v python3.12 || command -v python3)
VENV := .venv
BIN := $(VENV)/bin

.PHONY: web ui app test eval inject retrieval sync auth setup live-demo

$(BIN)/streamlit: requirements.txt
	$(PY) -m venv $(VENV)
	$(BIN)/pip install -q --upgrade pip
	$(BIN)/pip install -q -r requirements.txt
	@touch $@

.env:
	cp .env.example .env
	@echo "Created .env: add your ANTHROPIC_API_KEY to it."

setup: $(BIN)/streamlit .env

web: setup
	@(sleep 2; (open http://localhost:8000 || xdg-open http://localhost:8000) >/dev/null 2>&1) &
	$(BIN)/uvicorn api.server:app --port 8000

ui:
	cd web && npm install && npm run build

app: setup
	$(BIN)/streamlit run app/streamlit_app.py

test: $(BIN)/streamlit
	$(BIN)/pytest -q

eval: setup
	$(BIN)/python -m evals.run_evals --qa

inject: $(BIN)/streamlit
	$(BIN)/python -m evals.inject_errors

retrieval: $(BIN)/streamlit
	$(BIN)/python -m evals.retrieval_eval

auth: setup
	$(BIN)/python -m docintel.sync auth

sync: setup
	$(BIN)/python -m docintel.sync once --folder $(FOLDER)

live-demo: $(BIN)/streamlit
	$(BIN)/python -m docs.figures.live_demo
