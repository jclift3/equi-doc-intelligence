# Fund Document Intelligence

[![tests](https://github.com/jclift3/equi-doc-intelligence/actions/workflows/tests.yml/badge.svg)](https://github.com/jclift3/equi-doc-intelligence/actions/workflows/tests.yml)

Allocators receive what managers send: letters, factsheets, scans, spreadsheets, forwarded emails.
The numbers are buried in different places in every one, and the part that explains the numbers,
what the manager did and why and who just left the firm, is prose that nobody can query.

This reads a Google Drive folder of those documents and keeps two things up to date: **a table of
every fund's numbers**, and **a profile of every manager built from what they wrote**. Every item
in both opens the page and line it rests on. Nothing is trusted because a model said so.

*Equi take-home, Option A. Built so options B and C reuse the same core.*

![A model reads and never gets the last word. Four steps: two narrow readers, checks in code plus an independent judge, a stronger second reviewer for what fails, and a person for what is still unsettled. Two loops feed back: approved rules reach the first reader, and every human decision becomes a test case. Under every step: traced, replayable, recoverable, measured.](docs/img/system.png)

## Contents

- [What you get](#what-you-get)
- [New files are read within seconds](#new-files-are-read-within-seconds)
- [The ontology](#the-ontology)
- [How an item earns its place](#how-an-item-earns-its-place)
- [How search works](#how-search-works)
- [How I know it works](#how-i-know-it-works)
- [Tracing: inspect, replay and cost every call](#tracing-inspect-replay-and-cost-every-call)
- [Models are configuration](#models-are-configuration)
- [How this maps to how Equi builds](#how-this-maps-to-how-equi-builds)
- [See it](#see-it) · [Run it](#run-it) · [What I'd do next](#what-id-do-next)

## What you get

**The numbers.** Returns, assets, fees and terms from every document in one table, in one unit
and one sign convention, whichever of "(1.23)", "-123 bp" or "down 1.2%" the manager printed.
Share classes, restated figures and estimates are kept apart. Sharpe, drawdown and correlation
are computed in code from the stored returns, and a manager's own stated figure is shown beside
the computed one when they differ.

**The meaning.** Every document is asked the same set of narrow questions, grouped into
categories: the market, what they did, why it made or lost money, what they expect, the business.
Each question has a fixed list of answers, so what managers *say* becomes rows. "Which managers
cut risk this month?" is a query with the count done in code, not a summary someone has to believe.

![Every manager, the same profile: six managers against seventeen traits in five categories, with the answers that raise an alert marked](docs/img/profile.png)

The set of questions is one file, [`docintel/taxonomy.py`](docintel/taxonomy.py). There are 19
traits today, including three on key-person risk (reliance on a named person, a key-person event,
a succession plan). Adding a trait is adding an entry and its labelled test answers. The design is
meant to carry hundreds, read one category at a time. An answer keeps *every* passage that supports it, not
just the best one: a letter that discusses rates in four places shows all four.

**Three ways to use it.** *Alerts* when something changes (assets fall, a notice period doubles, a
key person leaves, a gate goes up). *Ask* in plain English, with charts, where every number in the
answer is checked against what the query tools returned. *Search* across every page.

## New files are read within seconds

Onboarding is three steps on one page: sign in with Google (read-only), search for the folder by
name or paste its link, and see what is inside before committing ("9 files the app can read, 1
folder inside it, 1 spreadsheet it will leave alone"). From then on there is nothing to run.

- **Drop a file, or a whole folder of files, into Drive.** The app asks Drive's changes feed every
  few seconds (one small call), and lists the folder again only when a change touches it or a
  folder inside it. New files are queued at once and read one after another.
- **Or drop files onto any page of the app.** Same pipeline, same checks, same feed. A file that
  is both uploaded and in the folder is read once.
- **Watch it happen.** A live feed shows every new file: queued, the step it is on ("checking
  every value against the page"), then what came out of it (values kept, values held for a person,
  answers to the questions) with a link to the evidence. It follows you round the app as a small
  panel while anything is in progress.

![The live feed while a new folder of letters is read: one file on its second pass, two waiting, the rest done with their counts](docs/img/live/4-new-subfolder-dock.png)

*A new subfolder, "Q4 letters", was dropped into the watched folder; the app picked it up within
seconds. Screenshot from `python -m docs.figures.live_demo`, which runs the real app and watcher
against a local stand-in for Drive and a scripted model, so it needs no Google account or key.*

Push notifications from Drive would remove even the few-second wait, but they need a public
HTTPS address, which an app on a laptop does not have. Hosted, the poll is swapped for them and
nothing else changes.

## The ontology

Tables hold rows. An ontology says what the rows *are* and how they relate, in the terms the
business thinks in, and it includes the verbs as well as the nouns. The model follows the shape
Palantir uses for Foundry: object types with properties, link types between them, interfaces that
several types share, actions a person may take, and functions that compute.

![The ontology: Manager runs Fund; Person is a key person of Fund; Documents describe funds; Reported values, Statements and Person mentions are each evidenced by a line in a document; actions and functions are declared alongside](docs/img/ontology.png)

- **Objects and links.** Manager, Fund, Person, Document, Reported value, Statement, Person mention,
  Rule, with Trait as the definition a statement answers. People are first-class: the reader names
  each individual, their role, whether they are a key person, and anything that happened to them,
  and a mention is accepted only if its line is in the document and names that person. So "which
  funds depend on someone who just left?" follows links instead of searching text.
- **One interface, `Evidenced`.** Values, statements and person mentions all carry the same three
  things: the passages they rest on, each check and its result, and who settled it.
- **Actions.** Accept, correct or reject a value or a statement; approve or reject a rule. An
  action is offered only when the object is waiting for it, is validated, and is written to an
  action log with who, when, before and after. There is no other way for a person to change an object.
- **Functions.** Compounded return, Sharpe, drawdown, correlation and counts across managers are
  code attached to the objects, never a model's arithmetic.

It is all declared as data in one file, [`docintel/ontology.py`](docintel/ontology.py), so the
schema can be served (`GET /api/ontology`), any object can be opened with its links, available
actions and history (`GET /api/objects/Fund/1`), and an agent can be told exactly what exists and
what it is allowed to do. Adding a type, a link or an action is adding an entry.

First live test: all 4 labelled people in the test letters were found with a checked line, with the
right relation and event, and nothing wrong was accepted. Four is a small sample, and the run also
showed a side effect I have since addressed but not yet re-run ([notes](evals/results/20261207-taxonomy-notes.md)).

## How an item earns its place

The work is split so that nobody marks their own work.

| Step | Who | What happens |
|---|---|---|
| **1. Read** | Model | Two narrow readers. One extracts numbers, each with the figure as printed, its page and its sentence. One answers the profile questions, each with its passages. Tables that code can read directly are read by code and used as a second opinion. Scans get an independent OCR read. |
| **2. Check** | Code, then a second model | Code: the quote is in the document; the number is in the quote; sign, unit and period agree with the sentence; months compound to the stated year; the answer is on the list; the passage is not text written to steer an AI reader. Then a judge on a different model sees only the question, the answer and one passage, never the document or the reader's reasoning, and says whether the passage supports the answer. If the judge is unavailable, nothing is accepted. |
| **3. Second look** | Stronger model, then code | Only for what failed. The reviewer gets what the first reader did not have: the whole document, the reason the item was held, and what this manager's earlier documents said. It confirms, corrects, withdraws, or says it is unsure. Whatever evidence it gives goes back through the code checks, so it cannot settle anything on a line that is not in the document. |
| **4. Person** | Reviewer | Only for what is still unsettled. The reviewer sees the value, the failed check and the highlighted source page together, and accepts, corrects or rejects. |

Two loops make it better over time, and both keep a person in charge of what changes:

- **Rules.** When the second reviewer settles an item, it may write the one general rule that
  would have let the first reader get it right. The rule is *proposed*. Only after a person
  approves it is it added to that question's guide for the first reader.
- **Test cases.** Every decision a reviewer makes is saved as a labelled case, with the trace of
  the run that produced the item. The items the system found hardest in real use become the
  regression set that later changes are scored against (`python -m evals.cases`).

Failure is handled the same deliberate way. A timeout or rate limit is retried with backoff, then
the job moves to a stand-in model. A refusal or unusable output is *not* retried on another model,
because that is a quality decision and not a recovery. A document that fails mid-run writes
nothing half-done, keeps its trace, and is picked up on the next sync.

## How search works

Search is staged, so the expensive step only ever looks at a short list.

1. **Narrow by what is already known.** A question about one fund, one kind of document or one
   period is cut down to those documents with a plain database filter before any text is searched.
   Questions about numbers do not search text at all: they go to the tables.
2. **Two searches over small passages.** One matches the words (good for a name, a ticker, an
   exact phrase). One matches the meaning, using embeddings from an open model that runs locally
   (good for "people leaving" when the letter says "our senior analyst departed").
3. **Blend, with floors.** The two scores are combined, and each hit is labelled *words*,
   *meaning* or both. A hit that shares one common word, or sits no closer in meaning than
   unrelated text, is dropped: a question nothing answers returns nothing.

The agent behind Ask can call this with any of the filters, alongside its query tools and the
profile, so a cross-fund question ("which managers mention gates?") reads the profile and a
one-off question falls back to search.

Measured on 36 labelled questions over 30 test documents, 12 of them held out and never used to
choose a setting ([report](evals/results/20261207-144314-retrieval.md), `make retrieval`):

| | Right passage ranked first | In the top 3 |
|---|---|---|
| Words only | 14 of 36 | 17 |
| Meaning only | 21 of 36 | 26 |
| Both | 25 of 36 | 30 |

Exact names and phrases: 12 of 12 first with both, where meaning alone gets 9. Reworded questions:
13 of 24 first, where words alone get 3. On the held-out questions alone it is 7 of 12 first, so
this is the honest weak spot: two of those reworded questions are not found at all. The first
version I built scored worse than plain keyword search on exact names; the report and
`evals/retrieval_tune.py` show what was changed and why.

## How I know it works

I do not ask anyone to take the pipeline on trust, so the evals are built to find its errors, not
to show a score. Three kinds, all in [`evals/`](evals/), all written for this project.

**1. Against answers known in advance.** The test documents are invented so that every right
answer is known: 23 documents of numbers in deliberately awkward layouts, and 24 letters labelled
by hand for the profile, with traps in them (a "team" that did not change, net exposure cut when
the question asks about gross, a key-person clause that was not triggered).

| | Result | Report |
|---|---|---|
| Numbers found | 369 of 370; of the 367 accepted, none was wrong; 2 held for a person | [new-checks](evals/results/20261205-201117-new-checks.md) |
| Questions answered correctly | 32 of 32 | same run |
| Alerts raised on planted events | 7 of 7 | same run |
| Profile answers found | 82 of 82 | [taxonomy-3](evals/results/20261207-103553-taxonomy-3.md) |
| Profile answers accepted | 84, of which 83 right and **1 wrong** | same run |
| Three real public factsheets | 17 of 17 values | [real documents](evals/results/20261204-real-documents.md) |
| Same documents, three runs | 364, 363 and 364 values found; none wrong | [stability](evals/results/20261204-stability-3-runs.md) |

The wrong answer is worth reading about. The judge held it; the second reviewer released it,
reading "tighter spreads in our high-yield book" as a comment on bond markets where my label says
the letter does not discuss rates. It also proposed that reading as a rule. The rule is still
waiting for a person, which is why rules wait.

**2. Against errors made on purpose.** A reader that makes no mistakes in a test tells you
nothing about the checks. So the evals break correct answers deliberately and count what gets through.

| | Result | Report |
|---|---|---|
| Broken numbers stopped (1,537 planted: wrong sign, unit, period, digit, fund) | 88% | [error injection](evals/results/20261206-015914-error-injection-2-after-fixes.md) |
| The same test before I added three checks it showed were missing | 74% | [before](evals/results/20261206-015901-error-injection-1-before-fixes.md) |
| Wrong profile answers stopped (386 planted) | 367, or 95% | [taxonomy-3](evals/results/20261207-103553-taxonomy-3.md) |
| Of those 367, repaired by the second reviewer with passages that are in the document | 351 | same run |
| Planted errors the second reviewer let back in | 0 | same run |
| Wrong numbers in Ask answers caught by the answer check, with no false alarm on 92 real answers | 94% | [answer check](evals/results/20261206-answer-check-replay.md) |

12% of broken numbers and 5% of wrong statements still get through the checks. Those reports list
which kinds, and that list is the work queue.

**3. Against the graders themselves.** How do I know the evals measure the right thing?

- The labels are written by hand before the run, with the traps recorded beside them. Where I
  judged a question ambiguous, it is marked not scored and left out of the totals.
- The judge is itself graded. Each run now reports the judge against the hand labels as a two-by-two
  table: right answers it passed, right answers it wrongly rejected, wrong answers it stopped, and
  wrong answers it supported. A right answer rejected costs a second look. A wrong one supported
  is the error that matters.
- The evals have been wrong, and the write-ups say so. The first profile run scored 45% found
  because my harness retired half the documents before scoring them; the judge's yes/no flag
  contradicted its own written reason until I replaced it with a named verdict. Both are in
  [the notes](evals/results/20261207-taxonomy-notes.md).
- Every result above links to the dated report it came from. A number that changes gets a new
  report, not an edit.

**A change has to clear the floors.** [`evals/gate.json`](evals/gate.json) holds the minimum each
measure must reach. The evals that need no model key run in CI on every push and fail the build
below the floor. The live evals run with `--gate` before a prompt, a model or a check changes.

## Tracing: inspect, replay and cost every call

Every document processed and every question asked leaves a trace: each step, each model call,
each retry, each tool call, what the checks decided, how long it took and what it cost. Traces are
written apart from the data, so a run that fails and rolls back still keeps the record of why.

- **Inspect.** Each model call is stored with its *full* input and output
  ([`model_calls`](docintel/db.py)). A file sent to the model is stored once by hash, not once per call.
- **Replay.** Any stored call can be sent again exactly as it was, or to a different model, and
  the two outputs are compared field by field with the cost and latency of each.
- **Cost.** Spend and latency are reported per workflow (a document read, a question answered)
  and per step and model, which is where the money and the waiting actually go.
- **Attribute.** Every stored value points to the model call that proposed it, the checks it
  passed, and whether code, the second reviewer or a person settled it.

```bash
python -m docintel.replay --list                     # recent model calls: step, model, latency, cost
python -m docintel.replay 412                        # send call 412 again as it was, and diff the output
python -m docintel.replay 412 --model <other-model>  # the same input on another model
python -m evals.cases export                         # reviewers' decisions as a regression set
```

The **Runs** page in the app shows the same traces, including the runs that recovered and the ones that failed.

## Models are configuration

No job in the pipeline names a model. Each job (classify, extract, read, judge, second review,
answer) has a route in [`docintel/config.py`](docintel/config.py), set by an environment variable,
and a model id may carry its provider (`provider:model`). All calls go through one module,
[`docintel/llm.py`](docintel/llm.py), so retries, failover, tracing and replay are identical for
every provider, and adding a vendor is one small adapter class. The reader and the judge are meant
to sit on different models. One adapter ships today.

Choosing a model for a job is an eval, not an opinion. The same suite, three sizes of reader,
nothing else changed ([write-up](evals/results/20261207-model-comparison.md)):

| Reader | Labelled answers found | Accepted and wrong | Cost per document | Median latency |
|---|---|---|---|---|
| Small | 76 of 82 | 0 | $0.001 | 6.0 s |
| Mid (the default) | 79 of 82 | 0 | $0.014 | 3.5 s |
| Large | 77 of 82 | 0 | $0.032 | 6.0 s |

The largest model was not the best reader, at more than twice the cost. Every miss on every model
was in one question, which says the question needs work, not the reader. (These runs had the second
reviewer switched off to isolate the reader; with it on, 82 of 82 were found.)

## How this maps to how Equi builds

| Equi's principle | Where it is in this repository |
|---|---|
| Agents do the work; people make the calls that matter | Four steps above: only what code, the judge and the second reviewer cannot settle reaches a person. People also approve every rule before a reader may use it. |
| If we can't measure it, we don't ship it | Eval suites written for this project, with hand labels and planted errors; floors in `evals/gate.json`; the key-free evals gate every push in CI. |
| Every model and tool call is traced, replayable, tied to cost and latency | `model_calls` with full inputs, `python -m docintel.replay`, cost per workflow and per step, the Runs page. |
| Production traces become eval cases | Every reviewer decision is stored as a labelled case with its trace id (`evals/cases.py`). |
| Automated graders are calibrated against human review | The judge is scored against hand labels in every run of `evals/signals_eval.py`. |
| Model-agnostic, routed on quality, cost and latency | Per-job routes, `provider:model` ids, one adapter interface, failover on outage, model flags on the evals. |
| Built for a regulated firm: logged, attributable, reviewable | Every change a person makes is a declared action, logged with who, when, before and after. Every value keeps its quote, page, model call, checks and who settled it. Nothing is overwritten: a new version of a document supersedes the old one, and the old one stays on record. |
| Engineers work alongside coding agents | [`CLAUDE.md`](CLAUDE.md) states the rules an agent must keep and the commands that prove a change is safe. 181 tests run without a model key. |

## See it

![The source page for one value: the quoted row highlighted and the printed figure outlined](docs/img/source-highlight.png)

*Every value opens its source page with the quoted line highlighted.*

![Ask: an average-by-strategy answer with an inline chart, the number check, sources and follow-up questions](docs/img/web-ask-chat.png)

*Ask: the model chooses query tools, code does the arithmetic, and each number in the answer is checked against what the tools returned.*

![Runs: five runs, two that recovered and one that failed, with the failed run's trace](docs/img/web-runs.png)

*Runs: the trace of every document and question, including the failures.*

```bash
python -m docs.figures.live_demo   # the onboarding and live feed with a stand-in Drive and model, no keys
```

More pages, with screenshots: [the long version](docs/DEEP_DIVE.md#see-it-working).

## Run it

```bash
make web     # first run: creates .venv, installs, copies .env.example to .env, opens http://localhost:8000
```

Add a model API key to `.env` (the adapter that ships reads `ANTHROPIC_API_KEY`) and run `make web`
again. Then **Connect → Load the demo corpus** ingests the test documents without Google. To read
your own Drive, follow [Connect Google Drive](docs/DEEP_DIVE.md#connect-google-drive-about-5-minutes-once), about five minutes, once.

```bash
make test                                         # 202 tests, about 20 seconds, no model key
python -m evals.inject_errors --no-write --gate   # break correct numbers on purpose, no model key
python -m evals.signals_eval --gate               # the profile against hand labels, live, about $2
make eval                                         # numbers, questions and alerts, live, about $1
```

## What I'd do next

- **Real documents at scale.** The test managers are invented so that answers are known. The same
  profile can be built for funds that publish: regulatory filings (Form ADV, Form PF aggregates,
  13F), UCITS and '40 Act factsheets and shareholder letters, and listed-fund reports are public
  and cover thousands of managers. Private letters arrive through the allocator's own inbox and
  data room. The plan is a source registry with one connector per source, the same pipeline behind all of them.
- **Search at a million documents.** The stages are built (below); what changes is the storage under them:
  Postgres with a vector index instead of SQLite and an in-memory scan, and a reranking model over the top
  fifty. The eval is already there to say whether each change helps.
- **A second provider adapter**, so the reader and the judge sit on different vendors, chosen by the evals.
- **Tighten the question the one wrong answer exposed**, and re-run.

## Read more

- [The long version](docs/DEEP_DIVE.md): every result run by run, the app page by page, each design decision and its trade-off.
- [Who it is for and why](docs/PRODUCT.md): the user, the bet, what I chose not to build.
- [Eval reports](evals/results/): every run, dated, including the ones that found my own mistakes.
