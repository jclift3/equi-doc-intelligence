# Fund Document Intelligence

[![tests](https://github.com/jclift3/equi-doc-intelligence/actions/workflows/tests.yml/badge.svg)](https://github.com/jclift3/equi-doc-intelligence/actions/workflows/tests.yml)

Equi take-home, Option A. Connect a Google Drive folder of messy fund documents (factsheets,
statements, letters, scans, forwarded emails, spreadsheets) and get **one table of every fund's
numbers**, filterable by fund and date, that you can **ask questions of in plain English**. New
files dropped into the folder are read within seconds. Every value opens the page and line it came
from, and nothing is trusted because a model said so.

## Run it

```bash
make web     # first run: creates .venv, installs, copies .env.example to .env, opens http://localhost:8000
```

Put a model API key in `.env` (the variable is named in [`.env.example`](.env.example)) and run
`make web` again. Then either **Connect → Load the demo corpus** (no Google account needed), or
**Connect → Google Drive**, sign in read-only and pick a folder
([OAuth client setup, about five minutes, once](docs/DEEP_DIVE.md#connect-google-drive-about-5-minutes-once)).

```bash
make test                                         # 211 tests, about 30 s, no model key
python -m evals.inject_errors --no-write --gate   # break correct numbers on purpose; no model key
make live-demo                                    # onboarding and the live feed with a stand-in Drive, no keys
make eval                                         # numbers, questions and alerts against ground truth, live, about $2
python -m evals.signals_eval --gate               # what managers wrote, against hand labels, live, about $2
```

## The brief, and where to see it

| Equi asked for | Where to see it in 30 seconds |
|---|---|
| Connect Google Drive with OAuth and watch a folder | **Connect**: sign in (read-only scope), search for the folder, preview what it holds |
| 20 messy PDFs, HTML emails and CSVs from different managers, no parser per document | **Documents**: 23 test documents in different layouts, including two scans, an email and three CSVs |
| A table of all extracted performance data, filtered by fund or date | **Data**: every value in one unit and sign convention; filters by fund, month and text; click a value to see its source page |
| Ask "Which fund had the best January return?" | **Ask**: the model picks query tools, code does the ranking, every number in the answer is checked against the tools' output |
| A new factsheet lands in the folder and is processed automatically | Drop a file into the Drive folder: the live feed shows it queued, read and checked, in about 20 seconds from upload |

![The source page for one value: the quoted row highlighted and the printed figure outlined](docs/img/source-highlight.png)

*Every value opens its source page with the quoted line highlighted and the printed figure outlined.*

## Results, with their denominators

Measured on December 8, 2026 on the merged code, with the real model and a real Drive folder
([audit report](evals/results/20261208-audit.md)). The test documents are invented so the right
answers are known; that also means I wrote them, so the misses below matter more than the hits.

| What was measured | Result |
|---|---|
| Values extracted, 23 documents, 8 managers | 370 of 370, 0 wrong; 1 document held for a person (a low-resolution scan) |
| Questions answered (rankings, compounding, terms, alerts, a prompt-injection trap) | 32 of 32 |
| Alerts on planted events (outflows, a revised estimate, a doubled notice period) | 7 of 7, 0 extra |
| Onboarding a 13-file Drive folder | 3 min 34 s; a new file dropped in afterwards was read 12 s after it was seen |
| Broken numbers stopped by the checks (1,359 planted: wrong sign, unit, digit, period, fund) | 1,199, or 88%. Misses: a value dated one month early (64 of 178 get through), given to another share class (10 of 30), to another fund in the same document (3 of 11) |
| 16 real public fund documents (no answer key) | read end to end; a read-through found 2 of 96 accepted statements wrong and 4 weak ([read-through](evals/results/20261207-public-funds-readthrough.md)) |
| Cost | about 5 cents a demo document; about 16 cents a longer public one |

![Every measure from the December 8 run, with its denominator](docs/img/audit-20261208.png)

## Why an allocator can trust the table

A model proposes; code and a person decide.

1. **Read.** The model returns each value with the figure as printed, its page and its sentence.
   Tables that code can parse are read by code as a second opinion; scans get an independent OCR read.
2. **Check in code.** The quote is in the document; the number is in the quote; sign, unit and
   period agree with the sentence; monthly returns compound to the stated year to date; balances
   roll forward; a passage written to steer an AI reader is never taken as data.
3. **Escalate.** What fails goes to a stronger model with the whole document; its answer goes
   back through the same checks.
4. **A person.** What is still unsettled waits on the **Review** page beside its highlighted
   source. Every decision is logged and kept as a test case.

Arithmetic (compounding, Sharpe, drawdown, rankings, counts) is always code, never a model.

## Beyond the numbers: what managers wrote

Every letter is also asked the same set of narrow questions, each with a fixed list of answers
(did they cut risk? did a key person leave? is there a gate? what helped and what hurt?), so what
managers *say* becomes rows you can filter, count and alert on. A blind judge checks each answer
against its passage; on 24 hand-labelled letters, 82 of 82 labelled answers were found and none
accepted wrong, and 366 of 386 deliberately wrong answers were stopped
([report](evals/results/20261208-094934-main-audit.md)). The questions live in one file,
[`docintel/taxonomy.py`](docintel/taxonomy.py), so adding one is adding an entry and its labelled answers.

![Every manager, the same profile: managers against traits, with the answers that raise an alert marked](docs/img/profile.png)

## What I would do next

- **Close the two weak checks**: compare a value's date with the month its sentence names, and
  require the share class in the quote when a page has several. Each fix gets its case in the error-injection eval.
- **Real documents with an answer key**, at scale: regulatory filings and published factsheets
  cover thousands of managers; private letters come through the allocator's inbox and data room.
- **Hosted**: Postgres instead of SQLite, documents read in parallel, a web OAuth flow, sign-in on
  the API, and Drive push notifications instead of polling.
- **A master list of funds and share classes**, so identity does not rest on names.

## Read more

- [The long version](docs/DEEP_DIVE.md): every result run by run, the app page by page, the
  ontology, how search works, tracing and replay of every model call, models as configuration,
  and how this maps to how Equi builds.
- [Who it is for and why](docs/PRODUCT.md): the user, the bet, what I chose not to build.
- [Eval reports](evals/results/): every run, dated, including the ones that found my own mistakes.
- [`CLAUDE.md`](CLAUDE.md): the rules a coding agent must keep in this repository.
