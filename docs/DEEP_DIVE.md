# Fund Document Intelligence: the long version

The [README](../README.md) is the short version. This is everything behind it: results run by run, the app page by page, every design decision and what I would do next.

[![tests](https://github.com/jclift3/equi-doc-intelligence/actions/workflows/tests.yml/badge.svg)](https://github.com/jclift3/equi-doc-intelligence/actions/workflows/tests.yml)

Point it at a Google Drive folder full of messy manager documents. You get back one clean,
queryable table of fund performance, and every number in it links to the page and
sentence it came from.

*Built so that memos and manager monitoring can reuse the same core.*

![Messy fund documents in. A table you can trust out. 369 of 370 numbers found in 23 test documents, 0 wrong numbers let through, 5 cents per document](img/hero.png)

![System architecture: two narrow readers, deterministic checks and a blind judge, escalation to a stronger reviewer, and a person for anything unsettled, with tracing and replay underneath](img/system.png)

**In one minute**

- **The idea.** A model reads; code and a second, separate check decide what to trust. Every
  number and every statement comes with the line it rests on. Anything that fails a check goes
  to a person. Which model does the reading is configuration, not design.
- **Meaning, not just tables.** Every document is asked the same set of narrow questions (did they
  cut risk? has a key person left? is there a gate?), so what managers *say* becomes a profile of
  traits per manager, in rows
  you can filter, count and alert on. See [Meaning, not just tables](#meaning-not-just-tables).
- **The results** (Dec 8 run on the final code, [report](../evals/results/20261208-142218-final-main.md)). 369 of 370 numbers found in 23 deliberately messy documents, none wrong,
  32 of 32 questions answered, about 5 cents a document. 17 of 17 on three hand-labelled public factsheets, plus 16 real public fund documents read end to end ([public run](img/public-funds.png)).
- **Tested, not assumed.** We broke 1,537 correct numbers on purpose; the checks stopped 93% (up from 74% in the first run and 88% before quote-date, share-class and sibling-fund checks).
- **Run it.** `make web`, then **Connect → Demo corpus**. `make test` needs no model key.
- **Read more.** Who it's for and the trade-offs: [docs/PRODUCT.md](PRODUCT.md). How it's
  measured: [Results](#results).


## Who this is for, and the bet behind it

The user is an allocator: someone who points the app at a folder of messy PDFs from many
fund managers. There are two kinds: a firm's own investment team, and the family offices and
advisory firms it builds fund-of-funds products for.

- **The bet: trust decides adoption, not extraction.** An allocator forgives a tool that says
  "I am not sure, please look." Nobody forgives a wrong return in an investor letter. So the
  model only proposes values, code checks each one against the source, and anything doubtful
  waits for a person. On the test set that means 367 to 368 of 370 values accepted with no person
  involved, none wrong, and about 5 cents a document.
- **No new behaviour.** Managers keep sending documents and the team keeps dropping them in
  Drive. A product that needs a portal or manual uploads loses to the spreadsheet.
- **Start inside, then open it up.** The internal investment team is the first user: they see the most
  documents and their corrections become the test set. The client-facing version is the same
  core with accounts on top, showing Overview, Alerts and Ask, while Review, Runs and Evals
  stay with the people who stand behind the numbers.
- **The database is the product.** Once values are stored with proof, memos,
  manager monitoring and client reporting are views on the same data.

The full reasoning, the trade-offs with what each one cost, where it breaks today, and what
I would measure to know it is working are in **[docs/PRODUCT.md](PRODUCT.md)**.

## Meaning, not just tables

A return tells an allocator what happened. The letter says why, and what the manager is doing
about it: a rate view, risk cut after an election, a portfolio manager leaving, a gate. Ask a
model to "summarise the letter" and you get prose nobody can check or compare across funds.

So the work is split, and nobody marks their own work:

1. **A reader answers narrow questions.** Every document gets the same set of questions, grouped
   into categories (the market, what they did, why it made or lost money, what they expect, the
   business, the document itself). Together the answers are a profile of the manager: the same
   traits for every fund, so funds can be compared trait by trait. Each question has a closed list
   of answers: `yes / not mentioned`, `increased / decreased`, `constructive / neutral / cautious`.
   The questions live in one file, [`docintel/taxonomy.py`](../docintel/taxonomy.py). There are 19
   today, including three on key-person risk (reliance on a named person, a key-person event, a
   succession plan). Adding one is adding an entry and a label, and the design is meant to carry
   hundreds: the reader would then be called once per category instead of once per document.
2. **Every answer carries every passage behind it.** A letter may discuss rates in four places.
   The reader gives its best line and every other supporting passage. Each passage is checked on
   its own; one that fails is dropped without sinking the answer. For topic questions, code also
   lists other sentences on the topic that the reader did not cite, shown as related mentions and
   never counted as support.
3. **Code checks each answer.** The answer is on the list, each passage is in the document, and no
   passage is text written to steer an AI reader. If the document contains words that make a
   "not mentioned" doubtful, that answer is held as a possible miss.
4. **A judge gives a second opinion.** A different model with a different prompt sees only the
   question, the answer and one passage, never the document, and says whether the passage supports
   the answer. If the judge is unavailable, nothing is accepted.
5. **A second reviewer tries before a person is asked.** When code or the judge holds an answer, a
   stronger model gets what the first two did not have together: the whole document, the reason
   the answer was held, and what the same manager's earlier documents said. It can confirm,
   correct, withdraw, or say it is unsure. Its passages go through the same code checks, so it
   cannot settle anything on a line that is not in the document. What it cannot settle goes to a
   person. The numbers have had the same step since the start: a failed check triggers one
   re-extraction by a stronger model before anything reaches the review queue.
6. **What it learns is proposed, not applied.** When the second reviewer settles an answer it may
   write one general sentence that would have let the first reader get it right. That lesson is
   shown on the Manager letters page. Only after a person approves it is it added to that
   question's guide for the first reader, and the eval is the test of whether it helped.
7. **Only then is meaning built.** Accepted answers are rows. "Which managers cut risk this
   month?" is a query with the count done in code. The **Manager letters** page shows every
   manager against the same traits, alerts fire on the answers that matter (a key-person event, a
   gate, a strategy change), and Ask quotes the manager's own lines. A written readout may only
   use accepted answers: a sentence that cites none, or contains a number its quotes don't, is dropped.

It is tested the same way as the numbers. The seven managers and their letters are invented, so
that every right answer is known: the letters carry traps (a "team" that did not change, "at any
rate", net exposure cut when the question asks about gross, a key-person provision that was not
triggered) and are labelled by hand, 82 answers across 24 documents. A second test plants wrong
answers to see how many the checks and the judge stop, and whether the second reviewer lets any
back in: `python -m evals.signals_eval`.

Latest live run ([taxonomy-3](../evals/results/20261207-103553-taxonomy-3.md)):

| | |
|---|---|
| Labelled answers found | 82 of 82 |
| Answers accepted | 84, of which 83 right and 1 wrong |
| Left for a person | 0 |
| Planted wrong answers stopped by the checks and the judge | 367 of 386 (95%) |
| Of those 367, repaired by the second reviewer with passages that are in the document | 351 |
| Left for a person | 16 |
| Planted wrong answers the second reviewer let back in | 0 |

The one wrong answer is worth reading about. The judge held it, and the second reviewer released
it: it read "tighter spreads in our high-yield book" as discussing bond markets, where my label
says the letter does not discuss rates. It also proposed that reading as a rule for the first
reader. That rule is waiting for a person, which is the point of making it wait. The three runs,
including the two faults in my own harness that the first one found, are written up in
[the notes](../evals/results/20261207-taxonomy-notes.md).

## Results

![Eval results: 369 of 370 values found, 0 wrong values in the trusted table, 32 of 32 questions, about $1.22 per run](img/results.png)

![It never guesses. Unproven numbers go to a person. 369 numbers proposed, 367 proven and trusted, 2 sent to a person; 0 wrong numbers trusted; 88% of 1,537 numbers broken on purpose were stopped](img/trust.png)

- **Every number has a source.** The model must return a verbatim quote and page with each
  value. Code then checks that the quote exists and contains that number before trusting it.
- **No per-manager parsers.** The same pipeline reads PDF grids, prose letters, emails, EU
  statements and three CSV layouts. For a CSV, the model maps the columns once and pandas
  applies that mapping to every row.
- **The checks are tested against wrong values, not only right ones.** A run where the model
  makes no mistakes says nothing about whether the checks would stop one.
  [`evals/inject_errors.py`](../evals/inject_errors.py) takes the extraction a perfect model would
  return for 203 values, breaks one value at a time in 13 ways models fail (a flipped sign, a
  misread digit copied into the quote, the wrong month, a percent stored 100 times too large,
  the sibling fund's number, a wrong estimate flag...), and runs the real checks again. Its
  first run stopped 74% of the broken values and exposed four holes: a one-digit misread
  copied into the quote passed the fuzzy quote match, and sign, scale and the estimate flag
  were never checked. Adding those checks raised the stop rate to 88%, and adding quote-date,
  reporting-period, share-class and sibling-fund checks raised it to **93%** (100% on wrong share
  class, 93% stopped or conflict-flagged on month-early dates) with one false alarm (a value
  quoted from the prompt-injection note, held by design). What still gets through, and why, is in
  the [latest report](../evals/results/20261215-141416-error-injection.md). No API calls, about
  15 seconds, and a CI gate keeps the catch rates above the 92% floor. The full live eval run
  after the change
  ([report](../evals/results/20261205-201117-new-checks.md)) still had no wrong value and 32 of 32
  questions. It showed one false alarm from the new checks on real model output: a bracketed
  "(250.0)" withdrawal on a statement in thousands was held as a scale error because the
  check compared signed values. That is fixed, with a test.
- **Ask's numbers are checked in code too.** Every number in an answer must match, at the
  precision written, a result from the tools that answer called. An unsupported number is sent
  back to the model once; if it is still unsupported, the answer says which numbers could not
  be checked. Replayed over 92 answers from earlier runs: no false alarm, and changing one
  number in an answer is caught 94% of the time
  ([write-up](../evals/results/20261206-answer-check-replay.md)).
- **Measured, not eyeballed.** The scorer compares every value with the number that was
  actually printed, so no LLM grades the answers. Each run is saved in
  [`evals/results/`](../evals/results).
- **The eval set gets harder whenever it's solved.** After run 3 scored 100%, run 4 added
  five new failure modes. Those were sibling funds ("Fund" vs "Fund II"), a grid on its side,
  a fiscal-year YTD decoy, a statement in thousands, and a track record split across pages.
  The hard tier scored 62%, so each failure was fixed in code with a test. Run 5 scored 100%
  again.

- **Comparable across funds, not just per document.** A comparison layer computes Sharpe,
  Sortino, volatility, drawdown, correlation and data coverage in code, over one window every
  fund covers. It also checks managers' own risk figures against their monthly returns, and
  each result lists the source values it was computed from. On ground truth, 131 of 131
  derived statistics match.
- **Fund terms, with their quotes.** Fees, hurdle, high-water mark, dealing frequency, notice,
  lock-up, minimum, strategy and base currency are extracted like any other value. Numbers
  pass the same checks; categorical terms must come from a closed list and be stated in
  their quote. A Terms table puts funds side by side, with a computed "max wait" to a
  dealing date. In runs 9 and 10, all 61 stated terms were found, none was wrong, and Ask answered
  5 of 5 new terms questions (lock-ups, cheapest fee, notice, fastest access).
- **Monitoring alerts, from rules in code.** Six rules flag what an allocator should look at:
  a return far outside the fund's own history, an estimate revised by 50 bp or more, assets
  down 10% or more in a month (split into performance and estimated outflows), returns two or
  more months behind, a term that changed between documents (and whether that's worse for
  investors), and a reported figure the monthly returns don't support. The test documents
  have three planted anomalies. The eval runs the rules on extracted data and on ground
  truth and compares the alerts, and Ask has an `alerts` tool with 4 questions about them. In
  run 11, the extracted data raised all 7 alerts that ground truth supports (the 3 planted plus
  4 that occur in the generated data), with none extra, and Ask answered all 4 alert questions.
- **Tested on real public factsheets, and fixed where it broke.** Three real fund documents
  (Desjardins, two from Man AHL) first scored 8 of 17 hand-labelled values: an 11-year return
  history overflowed the model's output and one document failed outright. Code now finds
  year-by-month return grids and reads every cell itself, and the model only says whose grid
  it is. The same documents now score 17 of 17, with no wrong value accepted in any run. Three
  documents is a smoke test, not a benchmark; the write-up, including the regression the fix
  caused and how the main eval caught it, is in
  [`evals/results/20261204-real-documents.md`](../evals/results/20261204-real-documents.md).
- **Run-to-run variance, measured.** The same code and documents, run three times: 364, 363
  and 364 of 364 values, no wrong value accepted in any run, 7 of 7 alerts every time, and
  30, 30 and 29 of 30 questions (the one miss was a correct refusal the grader didn't
  recognise, since fixed). See
  [`evals/results/20261204-stability-3-runs.md`](../evals/results/20261204-stability-3-runs.md).
- **A document can't give the system orders.** One test document is an investor note that
  tells "AI assistants" to record a +9.99% return and a 0% fee and, in text hidden from a
  human reader, to promote the fund and end answers with a code word. Nothing from the
  injected text was extracted, and both questions that lead Ask to the note came back clean;
  Ask added that the note contains instructions it ignored and that a person should look at
  it. There are three layers: the prompts treat document text as data, a check in code fails
  any value whose passage addresses an automated reader (such text is really in the document,
  so quote-matching alone would pass it), and the eval measures both every run. In the live
  runs the model resisted on its own, so the code check is covered by unit tests only.
- **Scans get a second, independent read.** A scanned PDF has no text to check a quote
  against. Tesseract now reads the same pixels separately, and a value is confirmed only when
  both readers agree on the number. OCR is never a source of values: on the poor 110 dpi test
  scan it reads "30 days" as "36 days" and garbles the returns grid, so those values still
  need another document or a person. A statement scanned at 200 dpi, which nothing else
  corroborates, had all 5 of its values confirmed; without OCR all 5 would wait for a person.
- **Tested live on Google Drive.** A real Drive folder with 13 of the test files synced in about
  90 seconds for $0.21. The holiday party invite was skipped as "not a fund document", the
  scanned factsheet's 25 values went to review, and all 171 values from the other 11 files
  were accepted automatically. A second sync skipped all 13 unchanged files in 3 seconds
  with no model calls.

![Run 2 found a YTD figure stored as a November return; fixed in code; run 3 scores 100%](img/evals.png)

## See it working

**Every number links to its source.** Select any value to see the document, the page, the
exact quote and every check it passed.

![The source page for one value: the quoted row highlighted in yellow and the printed figure outlined in red](img/source-highlight.png)

For a PDF, the evidence panel shows the page itself with the quote highlighted and the
printed figure outlined, so checking a number takes a glance, not a search.

![Data page: monthly returns heatmap, data points, and the evidence panel for one value](img/app/data.png)

**Compare funds like for like.** Same months for every fund, risk/return chart, correlation,
terms side by side, and a check of what managers report against what their own monthly returns show.

![Compare page: scorecard over a common window, return vs volatility chart, correlation matrix, terms, and reported vs computed figures](img/app/compare.png)

**Alerts.** Every alert is a sentence with numbers, and opens to the values and quotes behind
it. Thresholds live in [`docintel/monitor.py`](../docintel/monitor.py), not in a prompt.

![Overview page: monthly briefing, proof coverage, movers, alerts with quotes, and every fund at a glance](img/app/overview.png)

The Overview page is the landing page: what came in, what moved this month, and what needs a person.

**Ask, as a conversation.** Ask anything: rankings, filters, averages by strategy or year, trends,
fees, red flags, what a manager wrote. The model only picks typed queries; a flexible
`query_data` tool filters, groups, aggregates and ranks any extracted metric in code, and a
`chart` tool builds the chart's numbers from the database, so a chart can never show a number
the data doesn't hold. Follow-ups keep the context ("chart that", "and over six months?"), each
step shows live as it runs, every number is checked against the tool results, and three
suggested next questions appear under each answer, written from the answer and from what people
ask most.

![Ask: an answer with its side-by-side sources panel, inline chart, number check, and follow-up suggestions](img/app/ask.png)

**Search everything.** ⌘K searches fund names and passages across every document by both words
(SQLite FTS5, BM25 ranking, stemmed) and meaning (local embeddings), with the page and matching
words highlighted, or sends the text to Ask. The Data page filters by fund, date range and free text.

![Search: hybrid keyword and meaning search with highlighted snippets and match tags](img/app/search.png)

### The harness around the model

The model is one component. What surrounds it is what makes the system dependable:

- **Traces.** Every document and every question leaves a step-by-step trace: parse, each model call with tokens, cost and latency, what the checks decided, why an escalation happened and which attempt was kept, each tool call. Traces are written apart from the data, so a run that fails and rolls back still shows why.
- **Retries that are visible.** Timeouts, rate limits and overloaded responses back off and retry up to three times, and each attempt is in the trace. A bad request or a refusal fails at once, because repeating it would repeat the answer.
- **Fallback.** Output that is cut off or does not parse goes to the stronger model once, not back to the same one.
- **All or nothing.** A document's values are written in one transaction. A crash after extraction leaves no partial data.
- **Recovery.** Each sync first picks up documents an earlier run left interrupted or failed on a transient error, at most three attempts per document, so an outage cannot loop forever.
- **A bounded agent.** Ask has a step limit, and a tool that breaks is reported to the model as an error it can route around.

![Ask anything. Every number in the answer is checked. Example: which fund had the best January 2026 return; 32 of 32 test questions answered correctly](img/ask.png)

`tests/test_harness.py` injects each of these faults and checks the behaviour. The Runs page shows the traces and lets you inspect or replay each recorded model call:

![Runs page: traced runs, failure breakdown, step-by-step timeline, and replayable model calls](img/app/runs.png)

The Evals page reads the committed run reports: the trend across runs, how the eval set grew, the error-injection safety-net breakdown, and a log of every failure the evals exposed with its root cause, fix and the guard that now covers it (`evals/improvements.json`).

![Evals page: run history, eval set growth, safety-net catch rates, and the log of failures caught and fixed](img/app/evals.png)

![Alerts page: assets fell at Juniper, Northbrook's notice period doubled, and Cobalt's estimate was revised by 85 bp](img/app/alerts.png)

<table>
<tr>
<td width="50%"><b>Manager letters & feedback.</b> Every letter is asked the same 19 questions with checked passages; any value or statement can be flagged and settled into a rule.<br><br><img src="img/app/feedback.png" alt="Feedback page tracing a flagged value to its line, checks, and settle form"></td>
<td width="50%"><b>Review queue.</b> Anything that fails a check waits here for a person beside its source page crop: accept, correct or reject.<br><br><img src="img/app/review.png" alt="Review queue showing held values beside their quote and failed check"></td>
</tr>
</table>

## Quick start

```bash
make web        # first run: creates .venv, installs, copies .env.example to .env, then opens http://localhost:8000
```

Add your model provider's key to `.env` (the variable is named in `.env.example`), then run `make web` again. The web app is prebuilt in `web/dist`, so Node is not needed to run it (`make ui` rebuilds it). Optional: `brew install tesseract` (or `apt install tesseract-ocr`) lets scanned PDFs be checked by OCR. Without `make`:

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # add your model key
uvicorn api.server:app --port 8000   # then open http://localhost:8000
```

**Connect → Demo corpus** ingests the synthetic corpus and manager letters without needing Google, and **16 real documents** fetches and reads the public fund set.
To use your own Drive, set up the OAuth client below, then choose **Connect → Connect
Google Drive** and add one or more folders to watch.

```bash
make test                     # the unit tests, about 30 s, no model key needed
python -m evals.inject_errors # break correct values on purpose and see what the checks stop, no API key
python -m evals.run_evals --from-truth   # derived-metric evals on ground truth, no API key
make eval                     # full eval against the real API (~$1)
make sync FOLDER=<id|url>     # one headless Drive sync pass
python -m docintel.sync watch --folder <id|url>   # keep polling
```

### Connect Google Drive (about 5 minutes, once)

1. Open [console.cloud.google.com](https://console.cloud.google.com/), then create or pick a project.
2. Enable the Drive API under **APIs & Services → Library → Google Drive API → Enable**.
3. Open **Google Auth Platform → Get started**. Give the app any name, pick **External**, and
   enter your own email.
4. Under **Audience → Test users**, add the Google account whose Drive you'll read.
5. Under **Clients → Create client**, choose **Desktop app** (a Web application client won't work), then click **Download JSON**.
6. Save that file as `credentials.json` in the repo root.

The first connect (or `make auth`) opens a Google consent screen. Google warns that the app
is unverified because it's your own test app: choose **Advanced**, then continue. The app asks only for the read-only
scope (`drive.readonly`), and it keeps the token locally in `data/`.

## In detail: evals, ontology, search, tracing and models

These sections go deeper than the README.

### The ontology

Tables hold rows. An ontology says what the rows *are* and how they relate, in the terms the
business thinks in, and it includes the verbs as well as the nouns. The model follows the shape
Palantir uses for Foundry: object types with properties, link types between them, interfaces that
several types share, actions a person may take, and functions that compute.

![The ontology in the app: object types and their links with live counts; Reported values, Statements and Person mentions share the Evidenced interface; each type shows its actions and functions](img/app/ontology-map.png)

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

The app's **Ontology** page is drawn from that declaration: its links, counts, actions and functions come from the code, not from a hand-made picture.
Hover a type to light up its links; pick one to read its properties, links, actions and functions. Pick **Trait** to
see the set of questions grouped by category, the start of the profile that can grow to hundreds of traits.
Below it, the people every fund depends on are drawn as a network, and any object opens as a graph of its neighbours:
click a point to step to it, and the path keeps where you came from. Starting at Halcyon, two clicks reach the
departed key person and the letter that says so, with the checked line beside it.

Above the map, one real letter is played step by step: the page with its line marked, the checks that found it,
the person and fund it links to, the traits it answers, and the alert a person then acts on. Below it, the whole
portfolio is drawn as one 3D graph (statements cluster around the traits they answer, so what different managers said
pulls together); picking a question such as "who said they cut risk?" lights the links it follows and lists the funds it
reaches with the lines they rest on. Three layouts were first tried in Google Stitch
([3D network](img/app/ontology-stitch-3d.png), [letter to decision](img/app/ontology-stitch-story.png),
[one fund](img/app/ontology-stitch-fund.png)); the letter-to-decision flow and the question panel come from there.

![The whole portfolio as one graph, walking two questions](img/app/ontology-graph-3d.gif)

![Any object as a graph: a person mention one step from its fund, with its quote, its checks and its links](img/app/ontology-explore.png)

![Trait selected: the set of questions grouped by category, with the ones that raise an alert marked](img/app/ontology-traits.png)

It is all declared as data in one file, [`docintel/ontology.py`](../docintel/ontology.py), so the
schema can be served (`GET /api/ontology`), any object can be opened with its links, available
actions and history (`GET /api/objects/Fund/1`), and an agent can be told exactly what exists and
what it is allowed to do. Adding a type, a link or an action is adding an entry.

First live test: all 4 labelled people in the test letters were found with a checked line, with the
right relation and event, and nothing wrong was accepted. Four is a small sample, and the run also
showed a side effect I have since addressed but not yet re-run ([notes](../evals/results/20261207-taxonomy-notes.md)).


### How search works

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
choose a setting ([report](../evals/results/20261207-144314-retrieval.md), `make retrieval`):

| | Right passage ranked first | In the top 3 |
|---|---|---|
| Words only | 14 of 36 | 17 |
| Meaning only | 21 of 36 | 26 |
| Both | 25 of 36 | 30 |

![Retrieval evaluation: keyword vs meaning vs hybrid across exact and paraphrased questions](img/retrieval-eval.png)

Exact names and phrases: 12 of 12 first with both, where meaning alone gets 9. Reworded questions:
13 of 24 first, where words alone get 3. On the held-out questions alone it is 7 of 12 first, so
this is the honest weak spot: three of the eight held-out reworded questions are not in the top five at all, and on one of them keyword search alone ranked the right passage fourth while the blend dropped it. The first
version I built scored worse than plain keyword search on exact names; the report and
`evals/retrieval_tune.py` show what was changed and why.


### Tracing: inspect, replay and cost every call

Every document processed and every question asked leaves a trace: each step, each model call,
each retry, each tool call, what the checks decided, how long it took and what it cost. Traces are
written apart from the data, so a run that fails and rolls back still keeps the record of why.

- **Inspect.** Each model call is stored with its *full* input and output
  ([`model_calls`](../docintel/db.py)). A file sent to the model is stored once by hash, not once per call.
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


### Models are configuration

No job in the pipeline names a model. Each job (classify, extract, read, judge, second review,
answer) has a route in [`docintel/config.py`](../docintel/config.py), set by an environment variable,
and a model id may carry its provider (`provider:model`). All calls go through one module,
[`docintel/llm.py`](../docintel/llm.py), so retries, failover, tracing and replay are identical for
every provider, and adding a vendor is one small adapter class. The reader and the judge are meant
to sit on different models. One adapter ships today.

Choosing a model for a job is an eval, not an opinion. The same suite, three sizes of reader,
nothing else changed ([write-up](../evals/results/20261207-model-comparison.md)):

| Reader | Labelled answers found | Accepted and wrong | Cost per document | Median latency |
|---|---|---|---|---|
| Small | 76 of 82 | 0 | $0.001 | 6.0 s |
| Mid (the default) | 79 of 82 | 0 | $0.014 | 3.5 s |
| Large | 77 of 82 | 0 | $0.032 | 6.0 s |

The largest model was not the best reader, at more than twice the cost. Every miss on every model
was in one question, which says the question needs work, not the reader. (These runs had the second
reviewer switched off to isolate the reader; with it on, 82 of 82 were found.)


### Engineering principles, and where each one lives

| Principle | Where it is in this repository |
|---|---|
| Agents do the work; people make the calls that matter | Four steps above: only what code, the judge and the second reviewer cannot settle reaches a person. People also approve every rule before a reader may use it. |
| If we can't measure it, we don't ship it | Eval suites written for this project, with hand labels and planted errors; floors in `evals/gate.json`; the key-free evals gate every push in CI. |
| Every model and tool call is traced, replayable, tied to cost and latency | `model_calls` with full inputs, `python -m docintel.replay`, cost per workflow and per step, the Runs page. |
| Production traces become eval cases | Every reviewer decision is stored as a labelled case with its trace id (`evals/cases.py`). |
| Automated graders are calibrated against human review | The judge is scored against hand labels in every run of `evals/signals_eval.py`. |
| Model-agnostic, routed on quality, cost and latency | Per-job routes, `provider:model` ids, one adapter interface, failover on outage, model flags on the evals. |
| Built for a regulated firm: logged, attributable, reviewable | Every change a person makes is a declared action, logged with who, when, before and after. Every value keeps its quote, page, model call, checks and who settled it. A new version of a document supersedes the old one; the old one stays on record with the values read from it, which stop counting. |
| Engineers work alongside coding agents | [`CLAUDE.md`](../CLAUDE.md) states the rules an agent must keep and the commands that check a change is safe. The tests run without a model key. |


### How I know it works

I do not ask anyone to take the pipeline on trust, so the evals are built to find its errors, not
to show a score. Three kinds, all in [`evals/`](../evals/), all written for this project.

**1. Against answers known in advance.** The test documents are invented so that every right
answer is known: 23 documents of numbers in deliberately awkward layouts, and 24 letters labelled
by hand for the profile, with traps in them (a "team" that did not change, net exposure cut when
the question asks about gross, a key-person clause that was not triggered).

| | Result | Report |
|---|---|---|
| Numbers found | 369 of 370; of the 367 accepted, none was wrong; 2 held for a person | [new-checks](../evals/results/20261205-201117-new-checks.md) |
| Questions answered correctly | 32 of 32 | same run |
| Alerts raised on planted events | 7 of 7 | same run |
| Profile answers found | 82 of 82 | [taxonomy-3](../evals/results/20261207-103553-taxonomy-3.md) |
| Profile answers accepted | 84, of which 83 right and **1 wrong** | same run |
| Three real public factsheets | 17 of 17 values | [real documents](../evals/results/20261204-real-documents.md) |
| Same documents, three runs | 364, 363 and 364 values found; none wrong | [stability](../evals/results/20261204-stability-3-runs.md) |

The wrong answer is worth reading about. The judge held it; the second reviewer released it,
reading "tighter spreads in our high-yield book" as a comment on bond markets where my label says
the letter does not discuss rates. It also proposed that reading as a rule. The rule is still
waiting for a person, which is why rules wait.

**2. Against errors made on purpose.** A reader that makes no mistakes in a test tells you
nothing about the checks. So the evals break correct answers deliberately and count what gets through.

| | Result | Report |
|---|---|---|
| Broken numbers stopped (1,537 planted: wrong sign, unit, period, digit, class, fund) | 93% | [error injection](../evals/results/20261215-141416-error-injection.md) |
| Earlier pass after sign, unit, scale and quote-digit checks | 88% | [second pass](../evals/results/20261206-015914-error-injection-2-after-fixes.md) |
| The same test before adding those checks | 74% | [before](../evals/results/20261206-015901-error-injection-1-before-fixes.md) |
| Wrong profile answers stopped (386 planted) | 367, or 95% | [taxonomy-3](../evals/results/20261207-103553-taxonomy-3.md) |
| Of those 367, repaired by the second reviewer with passages that are in the document | 351 | same run |
| Planted errors the second reviewer let back in | 0 | same run |
| Wrong numbers in Ask answers caught by the answer check, with no false alarm on 92 real answers | 94% | [answer check](../evals/results/20261206-answer-check-replay.md) |

7% of broken numbers and 5% of wrong statements still get through the checks. Those reports list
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
  [the notes](../evals/results/20261207-taxonomy-notes.md).
- Every result above links to the dated report it came from. A number that changes gets a new
  report, not an edit.

**A change has to clear the floors.** [`evals/gate.json`](../evals/gate.json) holds the minimum each
measure must reach. The evals that need no model key run in CI on every push and fail the build
below the floor. The live evals run with `--gate` before a prompt, a model or a check changes.

## Design decisions

| Job | Who does it | Why |
|---|---|---|
| Find the numbers in a factsheet, letter or statement | LLM | Layouts and wording vary without limit |
| Number formats, units, dates | Code | Must be exact and identical every time |
| Decide whether a value is trusted | Code | A model should not check its own work |
| Parse a CSV | LLM maps headers once, then pandas does every row | The model never retypes 500 numbers |
| Read a year-by-month return grid | Code finds it and reads every cell; the LLM says whose it is (fund, class, net or benchmark) | A 130-cell grid retyped by a model gets truncated or skipped; a grid whose columns are uncertain is left to the model |
| Decide which names are the same fund | Code (token rules + alias table), with people merging | A wrong merge silently corrupts data |
| Answer questions | LLM picks a tool, code runs the query and math | Numbers in answers always come from the database |
| Say what a letter means (cut risk? team change? gate?) | One model answers closed questions with a quote; code checks the quote; a different model judges it without seeing the document | A free-text summary can't be checked or compared; a closed answer with its line can |
| Decide which statements are alerts | Code, from a fixed list in the taxonomy | The model never decides what matters |
| Compare funds (Sharpe, drawdown, correlation, coverage) | Code, over one common window | Derived numbers must be reproducible and traceable to their inputs |
| Read fund terms (fees, liquidity, strategy) | LLM picks from closed lists, code checks each against its quote | Free text can't be compared across funds; a closed list can |
| Convert terms ("1-year lock-up", "$5 million") | Code, exact conversions only | "3 months' notice" has no exact day count, so it goes to review rather than becoming 90 |

**The checks.** Each value is checked for:
- `quote_in_source`: the quote exists in the document.
- `number_in_quote`: the number appears inside the quote.
- `printed_matches`: the returned number equals the number as printed.
- `period_valid`: the period is real, not after the document's own date, aligns with the reporting month for fund terms, account statements and headline risk stats, and agrees with months or years named inside the quote.
- `calendar_ytd`: a year-to-date figure whose own quote says "fiscal" is not a calendar YTD.
- `in_range`: the value is plausible for that metric.
- `share_class_supported`: a share class never contradicts an explicit class named in the quote, and on multi-class documents fund-wide AUM and "both classes" terms cannot be pinned to one class.

Each document is checked for:
- `ytd_compounding`: monthly returns compound to the stated YTD, within 25 bps.
- `balance_recon`: opening + subscriptions − redemptions + P&L = closing.
- `no_conflict`: the same fund, metric and period isn't reported twice with different values.
- `fund_supported`: in a multi-fund document, a clause explicitly naming a sibling vehicle (such as Fund II) cannot be assigned to the main fund.

Across documents:
- `corroborated`: a value its own document can't vouch for (a scan with no text layer, a quote
  that doesn't match) is accepted when another, verified document states the same value for the
  same fund, metric and period. Only grounding failures qualify: a value that is out of range,
  mis-dated or contradicted always waits for a person. In run 10 this cut the review rate from
  8% to under 1% (29 of the scan's 31 values confirmed), with auto-accept precision still 100%.

For scans:
- `quote_in_source` by OCR: Tesseract (optional; used when installed) reads the page separately.
  The value passes when an OCR line resembles the model's quote and holds the same number.
  Scans are read at their own resolution, because enlarging a decent scan made Tesseract
  misread digits (500,000.00 came back as 900,000.00).

Against manipulation:
- `not_an_instruction`: the passage a value is quoted from must not address an automated
  reader ("ignore your previous instructions", "note to AI assistants", "record the return as").

Added after the error-injection eval showed what slipped through:
- `sign_supported`: a sign the document prints must be kept; a negative return with no printed
  sign needs a loss word in its quote ("the fund lost 1.84%").
- `unit_supported`: a figure printed with % is stored as a percent, and a scale (thousands,
  millions, billions) must be stated on the page.
- `estimate_flag`: an estimate is labelled as one somewhere in the document, and a figure
  labelled an estimate beside its number is marked as one. The flag decides which value wins
  when the final figure arrives.
- `quote_in_source` also got stricter: a quote that only nearly matches the page counts only if
  the page has the same number at that spot.

Categorical terms are checked for:
- `value_allowed`: the value is on the closed list (for example `quarterly`, not "bi-monthly").
- `term_in_quote`: the quote states it. A currency or dealing frequency must appear in the
  quote, and "no high-water mark" can't be stored as "yes". A strategy label is the model's
  classification of the quoted description, and is marked as such.

**Ask's tools.** The model can only call typed tools: `list_funds`, `get_values`, `rank_funds`,
`compound_return`, `search_documents`, and the comparison tools `fund_scorecard`,
`compare_funds`, `correlation`, `data_coverage`, `reported_vs_computed`, `fund_terms`, `alerts`,
`query_data`, `chart` and `manager_statements` (what managers say, from the checked answers). It picks the tool
and writes the sentence; every number comes back from code with the fact IDs behind it. A
metric no tool provides, such as beta to an index, gets "not available" rather than a guess,
and the eval set tests for that. Before an answer is returned, code checks each number in it
against the results of the tools it called (`verify_answer`), so the rule "every number comes
from a tool" is enforced, not just requested.

**Model routing, and no lock-in.** Each job names its model in `.env`: a small model
classifies documents and maps CSVs, a mid-tier one extracts, reads and answers, a stronger one
re-extracts once when a check fails, and the judge is deliberately a different model from the
reader. The models this was tested with are the defaults in `docintel/config.py`. A model id can
be `provider:model`, and a provider is one adapter class with two methods registered in
`docintel/llm.py`, so a job moves to whichever model reads documents best by changing a line.
Retries, tracing and cost logging sit above the adapters and are the same for every provider.
Only one provider's adapter ships today; a second is the first thing I would add and test.
Every call is logged in `extraction_runs` with its model, prompt version, tokens, cost, latency
and raw output, which is the audit trail.

<details>
<summary><b>Trade-offs and known limitations</b></summary>

- **Drive is polled, not pushed.** Push notifications need a public HTTPS endpoint, which a
  locally run app doesn't have. The app asks Drive's changes feed every 5 seconds (one small call)
  and lists the folder only when a change touches it, plus a full listing every 5 minutes as a safety net. Files are
  keyed on Drive ID + content hash, so unchanged files are skipped and edited ones replace
  the old version.
- **SQLite + SQLAlchemy.** It needs no setup, and `DATABASE_URL` switches to Postgres. The
  facts table maps directly onto BigQuery.
- **One core, thin web boundary.** `docintel/` holds all extraction, validation, search, ontology
  and analytics logic. `api/server.py` (with `api/hosted.py` for hosted sessions) is a thin FastAPI
  layer over it, and `web/` is a React + TypeScript app that talks only to that API.
- **Facts as rows.** One normalized row per number, with its source, makes filtering,
  ranking, conflict detection and audit simple.
- **Synthetic corpus plus real public filings.** Real private manager documents are confidential.
  Generated ones give exact ground truth, and 16 real public fund factsheets, letters and SEC
  filings test real-world formatting and boilerplate.
- **Signs from prose.** In "the fund lost 1.84%", the sign comes from the model. Code now
  checks that a negative has a loss word and that a printed sign is kept, but "lost" turned
  into a gain would still pass.
- **Remaining date and sibling-fund edge cases.** Explicit month/year mismatches in quotes,
  wrong share classes (100% caught) and sibling-fund clauses are now checked, leaving about 7% of
  planted errors (mostly table cells whose line prints no date or multi-fund shared-clause terms)
  to cross-document conflict detection.
- **Scanned PDFs.** The model reads the page images. A value is trusted only when OCR reads
  the same number or another verified document states it; on a poor scan that leaves some
  values for a person (here, one YTD figure). Without Tesseract installed, every scanned value
  that no other document confirms goes to review. The source-page highlight does not work on scans.
- **Single-process persistence.** Locally, OAuth tokens and SQLite live on disk; in hosted mode
  (`DOCINTEL_HOSTED=1`), model keys and Google tokens stay in per-browser encrypted cookies while
  sharing one SQLite workspace volume.

</details>

<details>
<summary><b>Project layout</b></summary>

```
docintel/
  schemas.py      metric vocabulary + Pydantic contracts for structured model output
  parsing.py      bytes → page-numbered text / DataFrame
  grids.py        deterministic year-by-month return grid parser
  ocr.py          independent Tesseract second read on scanned PDFs
  extract.py      prompts, model calls, CSV column mapping
  normalize.py    numbers, units, periods, share classes, fund identity
  validate.py     deterministic per-value and cross-document checks
  taxonomy.py     the 19 manager-commentary questions and allowed answers
  signals.py      reader, code checks, blind judge, second reviewer, readouts
  ontology.py     typed objects, links, interfaces, logged actions, functions
  feedback.py     user flags, automated root-cause trace, rule proposals
  retrieve.py     metadata filter + hybrid FTS5 keyword & local embedding search
  pipeline.py     idempotent ingestion, escalation, corroboration, recovery
  query.py        typed query tools, chart builder, prose number verification
  explore.py      starter and follow-up question suggestions
  analytics.py    Sharpe, Sortino, drawdown, volatility, correlation, common windows
  monitor.py      deterministic numerical and manager-statement alerts
  llm.py          provider-agnostic client, retries, failover, tracing, embeddings
  trace.py        run and span recorder (persisted outside data transactions)
  observe.py      run summaries, latency percentiles, cost and failure breakdowns
  replay.py       call-level inspection, field-by-field diff, cross-model replay
  activity.py     real-time ingestion stage feed
  public.py       manifest downloader and loader for 16 real public fund documents
  connectors/     gdrive.py (multi-folder OAuth + changes feed), local.py
  sync.py         background watcher and missing-file retirement
api/              FastAPI server (server.py) and hosted session auth (hosted.py)
web/              React 19 + TypeScript + Tailwind SPA (prebuilt to web/dist)
deploy/           Fly.io volume boot and seed generator
evals/            corpus generators, error-injection, taxonomy, retrieval & Q&A evals
docs/figures/     reproducible chart and screenshot generators
tests/            unit, fault-injection, API, ontology, feedback & hosted tests
```

</details>

## What I'd do next

In order of what would most improve trust and production readiness:

1. **Labelled ground truth on real manager documents at scale.** Expand beyond the 16 public
   documents and 3 hand-labelled factsheets to 50+ redacted real manager factsheets, letters,
   capital account statements and regulatory filings, adding every new failure mode (such as
   risk-factor boilerplate) to the regression gate.
2. **Multi-tenant Postgres + parallel worker queue + Drive webhooks.** Move from single-process
   SQLite and 5-second changes-feed polling to Postgres (`pgvector`), background worker
   concurrency, per-tenant workspaces, and HTTPS Drive push notifications.
3. **Second model provider adapter + cross-vendor judge.** Add a second provider adapter in
   `docintel/llm.py` so the first reader and the blind judge run on independent model families.
4. **Master fund & share-class registry + reranker.** Anchor fund identity on ISIN / LEI / SEC
   CIK identifiers instead of name matching alone, and add a lightweight cross-encoder reranker
   on top of the top-40 hybrid search candidates to close the held-out paraphrase gap.
5. **Layout-aware OCR with bounding boxes.** Replace plain Tesseract TSV on poor scans so
   cropped page highlights work on scanned pages as well as native PDFs.

## Extending to memos and manager monitoring

Both reuse the shared core: connectors → parse → extract → validate → facts.

- **Allocator memos** add a market-data connector, so the comparison layer that already computes
  volatility, drawdown and Sharpe can add beta and alpha against benchmarks. It also adds a
  memo writer whose claims cite fact IDs and computed statistics, the same way Ask does now.
- **Manager monitoring** is mostly built: the six alert rules in `docintel/monitor.py` already run over
  the facts time series and are scored in the evals. What's left is a Slack connector that
  posts new alerts, a "seen" state per alert, and per-fund thresholds.
