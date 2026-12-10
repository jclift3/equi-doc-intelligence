# Fund Document Intelligence

[![tests](https://github.com/jclift3/equi-doc-intelligence/actions/workflows/tests.yml/badge.svg)](https://github.com/jclift3/equi-doc-intelligence/actions/workflows/tests.yml)

Connect a Google Drive folder of messy fund documents (factsheets,
statements, letters, scans, forwarded emails, spreadsheets) and get **one table of every fund's
numbers**, filterable by fund and date, that you can **ask questions of in plain English**. New
files dropped into the folder are read within seconds. Every value opens the page and line it came
from, and nothing is trusted because a model said so.

![Overview: a monthly briefing, proof coverage, movers and the alerts that need attention, each with its quote](docs/img/app/overview.png)

## Try it hosted

A hosted demo runs at **https://equi-docintel.fly.dev** (the login is sent separately). The workspace is preloaded
with 46 documents (the synthetic test set, manager letters and real public factsheets), so every page works with
no key. To ask questions or read new files, add your own model key under **Account**: it is kept only in your
session's encrypted cookie, never on disk. You can also connect your own Google Drive folder, read-only.
How it is deployed and secured: [docs/HOSTING.md](docs/HOSTING.md).

## Run it locally

```bash
make web     # first run: creates .venv, installs, copies .env.example to .env, opens http://localhost:8000
```

Put a model API key in `.env` (the variable is named in [`.env.example`](.env.example)) and run
`make web` again. Then either **Connect → Load the demo corpus** (no Google account needed), or
**Connect → Google Drive**, sign in read-only and pick a folder
([OAuth client setup, about five minutes, once](docs/DEEP_DIVE.md#connect-google-drive-about-5-minutes-once)).

```bash
make test                                         # about 225 tests, about 30 s, no model key
python -m evals.inject_errors --no-write --gate   # break correct numbers on purpose; no model key
make live-demo                                    # onboarding and the live feed with a stand-in Drive, no keys
make eval                                         # numbers, questions and alerts against ground truth, live, about $2
python -m evals.signals_eval --gate               # what managers wrote, against hand labels, live, about $2
```

## What it does, and where to see it

| What you need | Where to see it in 30 seconds |
|---|---|
| Connect a Google Drive folder and keep watching it | **Connect**: sign in (read-only scope), search for the folder, preview what it holds |
| Read messy PDFs, HTML emails and CSVs from many managers, with no parser per document | **Documents**: 23 test documents in different layouts, including two scans, an email and three CSVs |
| One table of all performance data, filtered by fund or date | **Data**: every value in one unit and sign convention; filters by fund, month and text; click a value to see its source page |
| Ask questions such as "Which fund had the best January return?" | **Ask**: the model picks query tools, code does the ranking, every number in the answer is checked against the tools' output |
| Read a new factsheet as soon as it lands in the folder | Drop a file into the Drive folder: the live feed shows it queued, read and checked, in about 20 seconds from upload |
| Know what managers *said*, not only what they reported | **Manager letters**: the same set of questions for every letter, key-person and team changes quoted in the manager's words |
| Ask which funds depend on someone who just left | **Ontology**: the model as a map, key people linked to their funds, and any object as a graph you can click through |
| Fix a wrong value where you see it, and stop it happening again | **Flag it** on any value or statement; **Feedback** traces the cause, the correction is logged, and a repeatable cause proposes a rule |

![Evidence for one value: the manager's sentence, the printed figure and every check it passed](docs/img/app/data-source.png)

*Click any value for its evidence: the sentence it was read from, the figure as printed, and each check run in code.
Here the sign came from the word "lost", and a check confirmed it.*

## Results, with their denominators

Measured on December 8, 2026: the live evals on the final code
([numbers, Ask and alerts](evals/results/20261208-142218-final-main.md),
[what managers wrote](evals/results/20261208-143818-final-main.md)), and onboarding with the real model and a real
Drive folder earlier that day ([audit report](evals/results/20261208-audit.md)). The test documents are invented so the right
answers are known; that also means I wrote them, so the misses below matter more than the hits.

| What was measured | Result |
|---|---|
| Values extracted, 23 documents, 8 managers | 369 of 370, 0 wrong; 1 value held for a person (a low-resolution scan). The miss is one fund term, which two earlier runs that day found, so it varies run to run |
| Questions answered (rankings, compounding, terms, alerts, a prompt-injection trap) | 32 of 32, none errored; no answer cited an id or a number that no tool returned |
| Alerts on planted events (outflows, a revised estimate, a doubled notice period) | 7 of 7, 0 extra |
| Onboarding a 13-file Drive folder | 3 min 34 s; a new file dropped in afterwards was read 12 s after it was seen |
| Broken numbers stopped by the checks (1,359 planted: wrong sign, unit, digit, period, fund) | 1,199, or 88%. Misses: a value dated one month early (64 of 178 get through), given to another share class (10 of 30), to another fund in the same document (3 of 11) |
| 16 real public fund documents (no answer key) | read end to end; a read-through found 2 of 96 accepted statements wrong and 4 weak ([read-through](evals/results/20261207-public-funds-readthrough.md)) |
| Cost | about 5 cents a demo document; about 16 cents a longer public one |

![Every measure from the December 8 morning audit run, with its denominator](docs/img/audit-20261208.png)

## Why an allocator can trust the table

A model proposes; code and a person decide.

1. **Read.** The model returns each value with the figure as printed, its page and its sentence.
   Tables that code can parse are read by code as a second opinion; scans get an independent OCR read.
2. **Check in code.** The quote is in the document; the number is in the quote; sign, unit and
   period agree with the sentence; monthly returns compound to the stated year to date; balances
   roll forward; a passage written to steer an AI reader is never taken as data.
3. **Escalate.** What fails goes to a stronger model with the whole document; its answer goes
   back through the same checks.
4. **A person.** What is still unsettled waits on the **Review** page beside its source, with the
   reason it was held. Every decision is logged and kept as a test case.
5. **Feedback.** Anyone who sees a wrong value or statement flags it where they see it. It is held
   at once, code gathers its line, checks, run and every value printed the same way, and a person
   settles it through a logged action. The decision becomes an eval case; a cause that could repeat
   proposes a rule for the reader or the checks, which changes nothing until a person approves it.

![Review queue: each held value beside its quote and the check that held it](docs/img/app/review.png)

![Feedback: a flagged value with the line it rests on, the code's first guess at the cause, and the settle form](docs/img/app/feedback.png)

Arithmetic (compounding, Sharpe, drawdown, rankings, counts) is always code, never a model.

## Beyond the numbers: what managers wrote

Every letter is also asked the same set of narrow questions, each with a fixed list of answers
(did they cut risk? did a key person leave? is there a gate? what helped and what hurt?), so what
managers *say* becomes rows you can filter, count and alert on. A blind judge checks each answer
against its passage; on 24 hand-labelled letters, 81 of 82 labelled answers were found and none
accepted wrong (the one miss was held for a person, and the reader was right), and 363 of 381 deliberately wrong
answers were stopped; a second reviewer repaired 351 of those and let none back in
([report](evals/results/20261208-143818-final-main.md)). The questions live in one file,
[`docintel/taxonomy.py`](docintel/taxonomy.py), so adding one is adding an entry and its labelled answers.

![Manager letters: checked answers, key-person and team changes in the manager's own words](docs/img/app/managers.png)

![Every manager, the same profile: managers against traits, with the answers that raise an alert marked](docs/img/profile.png)

### Follow the links

Managers, funds, people, letters, values and statements are one connected model, an ontology, so "which funds depend
on someone who just left?" is a walk along links rather than a text search. The **Ontology** page draws it: the model
itself with how many of each thing exist now, one real letter played step by step from page to decision, the whole
portfolio as a 3D graph where a question lights up the path it walks, the named people and the funds that depend on them
with each line's quote, and any object as a graph you can click through.

![From a letter to a decision: one real letter played step by step, from the quoted line and its checks to the person, the fund, the traits it answers and the alert a person acts on](docs/img/app/ontology-flow.gif)

![The whole portfolio as one graph: picking a question lights the links it follows and lists the funds it reaches with the lines they rest on](docs/img/app/ontology-graph-3d.gif)

![Key people: who each fund depends on and what happened to them, every line quoted from its letter](docs/img/app/ontology-people.png)

## What I would do next

- **Close the two weak checks**: compare a value's date with the month its sentence names, and
  require the share class in the quote when a page has several. Each fix gets its case in the error-injection eval.
- **Real documents with an answer key**, at scale: regulatory filings and published factsheets
  cover thousands of managers; private letters come through the allocator's inbox and data room.
- **Production hosting**: Postgres instead of SQLite, documents read in parallel, accounts with
  each client seeing only their own data, and Drive push notifications instead of polling.
- **The second reviewer drafts the rule** from a settled flag, so a person approves it instead of writing it.
- **A master list of funds and share classes**, so identity does not rest on names.

## Read more

- [The long version](docs/DEEP_DIVE.md): every result run by run, the app page by page, the
  ontology, how search works, tracing and replay of every model call, and models as configuration.
- [Who it is for and why](docs/PRODUCT.md): the user, the bet, what I chose not to build.
- [The hosted demo](docs/HOSTING.md): logins, per-session keys, deploy steps.
- [Eval reports](evals/results/): every run, dated, including the ones that found my own mistakes.
- [`CLAUDE.md`](CLAUDE.md): the rules a coding agent must keep in this repository.
