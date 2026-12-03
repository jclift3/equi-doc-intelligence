# make app      set up on first run, then open the app
# make test     unit + pipeline tests (no API key needed)
# make eval     full eval against the real API (~$0.50)
# make sync FOLDER=<drive folder id or url>   one Drive sync pass

PY  := $(shell command -v python3.12 || command -v python3)
VENV := .venv
BIN := $(VENV)/bin

.PHONY: app test eval sync auth setup

$(BIN)/streamlit: requirements.txt
	$(PY) -m venv $(VENV)
	$(BIN)/pip install -q --upgrade pip
	$(BIN)/pip install -q -r requirements.txt
	@touch $@

.env:
	cp .env.example .env
	@echo "Created .env: add your ANTHROPIC_API_KEY to it."

setup: $(BIN)/streamlit .env

app: setup
	$(BIN)/streamlit run app/streamlit_app.py

test: $(BIN)/streamlit
	$(BIN)/pytest -q

eval: setup
	$(BIN)/python -m evals.run_evals --qa

auth: setup
	$(BIN)/python -m docintel.sync auth

sync: setup
	$(BIN)/python -m docintel.sync once --folder $(FOLDER)
