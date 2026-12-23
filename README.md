# Fund Document Intelligence

[![tests](https://github.com/jclift3/equi-doc-intelligence/actions/workflows/tests.yml/badge.svg)](https://github.com/jclift3/equi-doc-intelligence/actions/workflows/tests.yml)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-194e3b)
![React 19 · TypeScript](https://img.shields.io/badge/web-React%2019%20%C2%B7%20TypeScript-23634c)
[![License: MIT](https://img.shields.io/badge/license-MIT-e0a920)](LICENSE)

Connect one or more Google Drive folders of messy fund documents (factsheets,
capital account statements, investor letters, scans, forwarded emails, spreadsheets) and get **one normalized table of every fund's
numbers** plus **a structured profile of what every manager wrote** — filterable by fund and date, searchable by words and meaning, and queryable in plain English. New
files dropped into a watched folder are picked up and read within seconds. Every value opens the page and line it came
from, and nothing is trusted because a model said so.

**Video walkthrough (5 min):** [Watch on Google Drive](https://drive.google.com/file/d/1XuuWgU_btYo51uFLH0eaKOoeyup1anAm/view) · **Hosted demo:** https://equi-docintel.fly.dev (login sent separately)

![Overview: a monthly briefing, proof coverage, movers and the alerts that need attention, each with its quote](docs/img/app/overview.png)

## Try it hosted

A hosted demo runs at **https://equi-docintel.fly.dev** (sign-in credentials shared separately). The workspace is preloaded
with 46 documents (the synthetic test set, manager letters and 16 real public fund documents), so every page works immediately with
no key. To ask new questions or read new files, add your own model key under **Account**: it stays inside your
browser's encrypted session cookie, never on disk. You can also connect your own Google Drive folders, read-only.
Deployment and session security: [docs/HOSTING.md](docs/HOSTING.md).

## Run it locally

```bash
make web     # first run: creates .venv, installs dependencies, copies .env.example to .env, opens http://localhost:8000
```

Put a model API key in `.env` (the variable is named in [`.env.example`](.env.example)) and run
`make web` again. Then either open **Connect → Demo corpus** (no Google account needed), or
**Connect → Google Drive**, sign in read-only and add one or more folders to watch
([OAuth client setup, about five minutes, once](docs/DEEP_DIVE.md#connect-google-drive-about-5-minutes-once)).

```bash
make test                                         # 238 unit & fault-injection tests, ~30 s, no model key
make check                                        # lint + tests + error-injection gate + TypeScript UI build
python -m evals.inject_errors --no-write --gate   # break 1,537 correct numbers on purpose (floor 92%), no model key
python -m evals.retrieval_eval --no-write         # hybrid keyword + local embedding search eval, no model key
make live-demo                                    # onboarding and live feed with a stand-in Drive, no keys
make eval                                         # numbers, questions and alerts against ground truth, live (~$2)
python -m evals.signals_eval --gate               # manager statements against hand labels & judge calibration (~$2)
```

## What it does, and where to see it

| What you need | Where to see it in 30 seconds |
|---|---|
| Watch chosen Google Drive folders (one, several or one per fund) | **Connect**: sign in (`drive.readonly`), preview each folder before adding, add or remove watched folders at any time |
| Read messy PDFs, HTML emails and CSVs across managers with no per-document parser | **Documents**: 23 synthetic documents in varied layouts (including two scans, an email and three CSVs) plus 16 real public filings |
| One table of all performance data and terms, filtered by fund or date | **Data** & **Compare**: one unit and sign convention; return heatmaps, common-window Sharpe/drawdown/correlation, CSV export; click any value for its highlighted source page |
| Ask questions such as *"Which fund had the best January return?"* | **Ask**: the model selects typed query tools, code runs the math and rankings, and every number in the prose is checked against tool outputs |
| Process new factsheets automatically when they land in Drive | Drop a file into any watched Drive folder (or onto any app page): the floating live dock shows each check in real time, ~15–20 s end to end |
| Query what managers *said*, not only what they reported | **Manager letters**: 19 closed questions per letter with blind judge verification, key-person links and team-change alerts |
| Ask which funds depend on someone who just left | **Ontology**: the model as a live map, animated letter-to-decision playback, key-person network, and a 3D portfolio graph you can walk by question |
| Trace, replay, flag and learn from mistakes | **Runs** inspects and replays any stored model call; **Flag it** on any item holds it immediately, traces the cause on **Feedback**, and proposes an approvable rule |

![Evidence for one value: the manager's sentence, the printed figure and every check it passed](docs/img/app/data-source.png)

*Click any value for its evidence: the sentence it was read from, the cropped PDF page highlight, the figure as printed, and each check run in code.
Here the sign came from the word "lost", and a deterministic check confirmed it.*

## Results, with their denominators

Measured on the live model and a real Google Drive folder ([numbers, Ask and alerts](evals/results/20261208-142218-final-main.md),
[what managers wrote](evals/results/20261208-143818-final-main.md), [end-to-end Drive audit](evals/results/20261208-audit.md)), plus the deterministic error-injection and hybrid retrieval suites ([latest safety-net report](evals/results/20261215-141416-error-injection.md), [retrieval report](evals/results/20261207-144314-retrieval.md)). Because the synthetic test corpus is self-authored so every right answer is known, the misses and real-document read-through below matter more than the hits.

| What was measured | Result |
|---|---|
| Values extracted, 23 documents, 8 managers | **369 of 370**, **0 wrong**; 1 value held for a person (a low-resolution scan). Earlier runs the same day hit 370 of 370, so 1 fund term varies run to run |
| Questions answered (rankings, compounding, terms, alerts, prompt-injection traps) | **32 of 32**, 0 errored; 0 answers cited an unreturned ID or an unchecked number |
| Alerts on planted events (outflows, revised estimate, doubled notice period, risk mismatch) | **7 of 7**, 0 extra |
| Onboarding a 13-file Google Drive folder | **3 min 34 s**; a new letter dropped into Drive afterwards was detected in 6 s and finished 12 s later |
| Broken numbers stopped by deterministic checks (1,359 harmful mutations across 1,537 planted) | **1,269 of 1,359 stopped (93.4%, CI floor 92%)**, 1 false alarm in 203 (the prompt-injection decoy). Wrong share class: **30 of 30 stopped (100%)**; month-early dates: **155 of 178 stopped + 10 conflict-flagged (13 missed)**; sibling fund: **9 of 11 stopped (2 missed)** |
| Hybrid search (FTS5 keywords + local embeddings, 36 questions, 12 held out) | **25 of 36** ranked first (30 of 36 in top 3); held-out **7 of 12** first (3 of 8 held-out paraphrases missed top 5) |
| 16 real public fund documents (no numeric answer key beyond 17/17 on 3 factsheets) | Read end to end; a manual read-through of 96 accepted statements found **2 wrong and 4 weak** ([read-through](evals/results/20261207-public-funds-readthrough.md)) |
| Cost | ~$0.05 per demo document; ~$0.16 per longer public filing |

![Every measure from the December 8 live audit run, with its denominator](docs/img/audit-20261208.png)

## Why an allocator can trust the table

A model proposes; code and a person decide.

1. **Read.** The model returns each value with the figure as printed, its page and its verbatim sentence.
   Year-by-month return grids are parsed directly in code as a second opinion; scanned PDFs get an independent Tesseract OCR read.
2. **Check in code.** The quote exists in the document; the number appears in the quote; sign, unit, share class, sibling fund and
   reporting period agree with the sentence and document as-of date; monthly returns compound to the stated year-to-date; balances
   roll forward; passages written to steer an automated reader are blocked.
3. **Escalate.** Failed items go once to a stronger model with the full document; its output must pass the exact same deterministic checks.
4. **A person.** Anything still unsettled waits on the **Review** page beside its cropped source page and failed check (`J`/`K` navigation, `A` accept, `R` reject). Every human change runs through a declared action in [`docintel/ontology.py`](docintel/ontology.py), writes an audit log entry, and saves a regression case.
5. **Feedback loop.** Anyone spotting an issue flags the value or statement in place. It is held immediately, [`docintel/feedback.py`](docintel/feedback.py) traces the quote, checks, model calls and matching patterns across the database, and settling a repeatable root cause proposes a rule that takes effect only after human approval.

![Review queue: each held value beside its quote and the check that held it](docs/img/app/review.png)

![Feedback: a flagged value with the line it rests on, the code's first guess at the cause, and the settle form](docs/img/app/feedback.png)

Arithmetic (compounding, Sharpe, Sortino, drawdown, volatility, correlation, rankings, counts) is always Python or SQL, never a model.

## Beyond the numbers: what managers wrote

Every letter is asked the same 19 narrow questions with closed answer lists
(did they cut risk? did a key person leave? is there a gate? what helped and what hurt?), turning prose into rows you can filter, count and alert on. A blind judge checks each answer
against its quoted passage without seeing the document; on 24 hand-labelled letters, **81 of 82** labelled answers were found with **0 wrong accepted**, and **363 of 381** planted wrong
answers were stopped — with a second reviewer repairing 351 of those and letting **0 wrong answers** back in
([report](evals/results/20261208-143818-final-main.md)). All traits live in
[`docintel/taxonomy.py`](docintel/taxonomy.py), so adding a trait is adding one declaration and its labelled test cases.

![Manager letters: checked answers, key-person and team changes in the manager's own words](docs/img/app/managers.png)

![Every manager, the same profile: managers against traits, with the answers that raise an alert marked](docs/img/profile.png)

### Follow the links

Managers, funds, people, letters, values and statements are one connected model, an ontology, so *"which funds depend
on someone who just left?"* is a walk along links rather than a text search. The **Ontology** page draws it: the model
itself with how many of each thing exist now, one real letter played step by step from page to decision, the whole
portfolio as a 3D graph where a question lights up the path it walks, the named people and the funds that depend on them
with each line's quote, and any object as a graph you can click through. Any letter, quote or statement opens the document itself, on its page,
with the line highlighted beside everything else read from it.

![A letter opened from the key-people list, on its page, with the line it rests on highlighted](docs/img/app/ontology-document.png)

![From a letter to a decision: one real letter played step by step, from the quoted line and its checks to the person, the fund, the traits it answers and the alert a person acts on](docs/img/app/ontology-flow.gif)

![The whole portfolio as one graph: picking a question lights the links it follows and lists the funds it reaches with the lines they rest on](docs/img/app/ontology-graph-3d.gif)

![Key people: who each fund depends on and what happened to them, every line quoted from its letter](docs/img/app/ontology-people.png)

## What comes next

- **Labelled ground truth on real documents at scale**: expand beyond the 16 public filings to 50+ hand-labelled real factsheets, letters, capital account statements and Form ADV / 13F filings, adding boilerplate-disclaimer checks to the gate.
- **Multi-tenant Postgres + parallel workers + Drive webhooks**: move from single-process SQLite and 5-second changes-feed polling to Postgres (`pgvector`), concurrent ingestion workers, per-client isolation, and HTTPS push notifications.
- **Versioned DB trait registry, cross-vendor judge & master fund registry**: promote the 19 code-defined traits in [`docintel/taxonomy.py`](docintel/taxonomy.py) into an immutable, versioned database catalog (`draft → shadow_eval → active` with historical backfill) while keeping core ledger math and mutating actions in tested code; add a second provider adapter in [`docintel/llm.py`](docintel/llm.py) so reader and judge sit on independent model families; anchor fund identity on ISIN / LEI / CIK identifiers; and add a cross-encoder reranker for paraphrased search queries.

## Read more

- [Architecture & deep dive](docs/DEEP_DIVE.md): every result run by run, the app page by page, the ontology, hybrid search staging, call-level tracing & replay, and model-routing benchmarks.
- [Product memo](docs/PRODUCT.md): target users, adoption thesis, explicit trade-offs, and roadmap.
- [Hosted demo guide](docs/HOSTING.md): per-browser encrypted session cookies, PKCE Drive OAuth, and Fly.io deployment.
- [Evaluation reports](evals/results/): every dated run report, including early failures and root-cause notes.
- [`CLAUDE.md`](CLAUDE.md): architectural invariants and verification gates for engineers and coding agents.
