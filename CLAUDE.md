# Working in this repository (for coding agents and the people reviewing them)

This file is read by coding agents before they change anything. It is short on purpose.

## What must stay true

1. **A model proposes; code and a person decide.** Nothing a model returns is stored as trusted until it has passed the
   checks in `docintel/validate.py` (numbers) or `docintel/signals.py` (statements). Never add a path that writes an
   `accepted` row without them.
2. **Every stored value keeps its evidence.** A number has its quote and page; a statement has its passages. A change
   that drops evidence is a bug even if every test passes.
3. **All model calls go through `docintel/llm.py`.** That is where retries, failover, tracing and the replay record
   live. Do not import a vendor SDK anywhere else, and do not name a model outside `docintel/config.py`.
4. **Arithmetic is code.** Compounding, comparisons, counts and rankings are done in Python or SQL, never by a model.
5. **No new behaviour without a measurement.** A new check needs a case in `evals/inject_errors.py` that it stops. A new
   question in `docintel/taxonomy.py` needs labelled answers in `evals/generate_narrative.py`.

6. **A person changes an object only through an action in `docintel/ontology.py`.** That is what writes the action log.
   A new object type, link or action is declared there first.

## How to check your work

| Command | Needs a model key | What it tells you |
|---|---|---|
| `make test` | no | 238 unit and fault-injection tests |
| `make check` | no | lint (`ruff`), tests, key-free error-injection gate, and TypeScript/Vite UI build |
| `python -m evals.inject_errors --no-write --gate` | no | the checks still stop the required share of broken numbers |
| `python -m evals.retrieval_eval` | no (open embedding model; keyword arm only without it) | search: the right passage ranked first, words vs meaning vs both |
| `python -m evals.signals_eval --gate` | yes | statements against hand labels, planted errors, judge calibration |
| `python -m evals.run_evals` | yes | numbers, questions and alerts against ground truth |

The first two run in CI on every push. Floors are in `evals/gate.json`: raise one when a run beats it, and never lower
one without saying why in the pull request.

## Safe ways to work

- Tests use a temporary database and never call a model (`tests/conftest.py`). Use `llm.set_client(fake)` for a new test.
- Change one prompt at a time and bump its `PROMPT_VERSION`, so runs before and after can be told apart in the traces.
- To see what a prompt change does to a real case, replay a stored call: `python -m docintel.replay --list`, then
  `python -m docintel.replay <id>`.
- `web/dist` is committed. After changing `web/src`, rebuild it (`make ui`) in the same commit.
- Do not commit anything under `data/`, a `.env`, or `credentials.json`.

## Where things are

`docintel/pipeline.py` ingestion steps · `extract.py` and `validate.py` numbers · `taxonomy.py` and `signals.py`
statements · `query.py` and `explore.py` Ask and its tools · `retrieve.py` search · `viewer.py` a document opened at the line something rests on · `monitor.py` alerts · `feedback.py` flags from people, traced and learned from · `llm.py`, `trace.py`, `observe.py`,
`replay.py` the harness · `api/server.py` the API · `web/src` the app · `evals/` everything that measures it.
