# Fund Document Intelligence: the long version

The [README](../README.md) is the short version. This is everything behind it: results run by run, the app page by page, every design decision and what I would do next.

[![tests](https://github.com/jclift3/equi-doc-intelligence/actions/workflows/tests.yml/badge.svg)](https://github.com/jclift3/equi-doc-intelligence/actions/workflows/tests.yml)

Point it at a Google Drive folder full of messy manager documents. You get back one clean,
queryable table of fund performance, and every number in it links to the page and
sentence it came from.

*Equi take-home, Option A. Built so options B and C reuse the same core.*

![Messy fund documents in. A table you can trust out. 369 of 370 numbers found in 23 test documents, 0 wrong numbers let through, 5 cents per document](img/hero.png)

**In one minute**

- **The idea.** A model reads; code and a second, separate check decide what to trust. Every
  number and every statement comes with the line it rests on. Anything that fails a check goes
  to a person. Which model does the reading is configuration, not design.
- **Meaning, not just tables.** Every document is asked the same set of narrow questions (did they
  cut risk? has a key person left? is there a gate?), so what managers *say* becomes a profile of
  traits per manager, in rows
  you can filter, count and alert on. See [Meaning, not just tables](#meaning-not-just-tables).
- **The results.** 369 of 370 numbers found in 23 deliberately messy documents, none wrong,
  32 of 32 questions answered, about 5 cents a document. 17 of 17 on three real public factsheets.
- **Tested, not assumed.** We broke 1,537 correct numbers on purpose; the checks stopped 88%.
- **Run it.** `make web`, then **Connect → Load the demo corpus**. `make test` (178 tests) needs no API key.
- **Read more.** Who it's for and the trade-offs: [docs/PRODUCT.md](PRODUCT.md). How it's
  measured: [Results](#results).


## Who this is for, and the bet behind it

The brief describes its user as someone who points the app at "20 messy PDFs from different
fund managers." That is an allocator. Around Equi there are two: Equi's own investment team,
and the family offices and advisory firms that Equi builds fund-of-funds products for.

- **The bet: trust decides adoption, not extraction.** An allocator forgives a tool that says
  "I am not sure, please look." Nobody forgives a wrong return in an investor letter. So the
  model only proposes values, code checks each one against the source, and anything doubtful
  waits for a person. On the test set that means 367 to 368 of 370 values accepted with no person
  involved, none wrong, and about 5 cents a document.
- **No new behaviour.** Managers keep sending documents and the team keeps dropping them in
  Drive. A product that needs a portal or manual uploads loses to the spreadsheet.
- **Start inside, then open it up.** Equi's team is the first user: they see the most
  documents and their corrections become the test set. The client-facing version is the same
  core with accounts on top, showing Overview, Alerts and Ask, while Review, Runs and Evals
  stay with the people who stand behind the numbers.
- **The database is the product.** Once values are stored with proof, memos (Option B),
  monitoring (Option C) and client reporting are views on the same data.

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
  were never checked. Each now has a check and a test, and the second run stops 88% with one
  false alarm (a value quoted from the prompt-injection note, held by design). What still gets
  through, and why, is in the
  [report](../evals/results/20261206-015914-error-injection-2-after-fixes.md): mostly a value
  dated a month early or given to a sibling share class, where the number and quote are right.
  No API calls, about 12 seconds, and a test keeps the catch rates from slipping. The full
  live eval run after the change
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

![Data page: monthly returns heatmap, data points, and the evidence panel for one value](img/app-data.png)

**Compare funds like for like.** Same months for every fund, risk/return chart, correlation,
and a check of what managers report against what their own monthly returns show.

![Compare page: scorecard over a common window, return vs volatility chart, correlation matrix, and reported vs computed figures](img/app-compare.png)

**Terms side by side.** Fees and liquidity as each fund's documents state them. Fund-wide
terms fill in for every share class; select a row to see each term's quote.

![Terms table: strategy, currency, fees, hurdle, high-water mark, dealing, notice, lock-up, minimum and max wait for each fund](img/app-terms.png)

**Alerts.** Every alert is a sentence with numbers, and opens to the values and quotes behind
it. Thresholds live in [`docintel/monitor.py`](../docintel/monitor.py), not in a prompt.

![Overview page: counts, the month's movers, the alerts that need attention and every fund at a glance](img/web-overview.png)

The Overview page is the landing page: what came in, what moved this month, and what needs a person. The screenshot is the demo corpus loaded from ground truth.

**Ask, as a conversation.** Ask anything: rankings, filters, averages by strategy or year, trends,
fees, red flags, what a manager wrote. The model only picks typed queries; a flexible
`query_data` tool filters, groups, aggregates and ranks any extracted metric in code, and a
`chart` tool builds the chart's numbers from the database, so a chart can never show a number
the data doesn't hold. Follow-ups keep the context ("chart that", "and over six months?"), each
step shows live as it runs, every number is checked against the tool results, and three
suggested next questions appear under each answer, written from the answer and from what people
ask most.

![Ask: an average-by-strategy answer with an inline bar chart, number check, sources and follow-up suggestions](img/web-ask-chat.png)

**Search everything.** ⌘K searches fund names and the full text of every document (SQLite FTS5,
BM25 ranking, stemmed), with the page and the matching words highlighted, or sends the text to
Ask. The Data page filters by fund, date range and free text. Both screenshots use the demo
corpus loaded from ground truth with a scripted model, since they were taken without an API key.

![Search: a fund match and ranked document hits with highlighted snippets](img/web-search.png)

### The harness around the model

The model is one component. What surrounds it is what makes the system dependable:

- **Traces.** Every document and every question leaves a step-by-step trace: parse, each model call with tokens, cost and latency, what the checks decided, why an escalation happened and which attempt was kept, each tool call. Traces are written apart from the data, so a run that fails and rolls back still shows why.
- **Retries that are visible.** Timeouts, rate limits and overloaded responses back off and retry up to three times, and each attempt is in the trace. A bad request or a refusal fails at once, because repeating it would repeat the answer.
- **Fallback.** Output that is cut off or does not parse goes to the stronger model once, not back to the same one.
- **All or nothing.** A document's values are written in one transaction. A crash after extraction leaves no partial data.
- **Recovery.** Each sync first picks up documents an earlier run left interrupted or failed on a transient error, at most three attempts per document, so an outage cannot loop forever.
- **A bounded agent.** Ask has a step limit, and a tool that breaks is reported to the model as an error it can route around.

![Ask anything. Every number in the answer is checked. Example: which fund had the best January 2026 return; 32 of 32 test questions answered correctly](img/ask.png)

`tests/test_harness.py` injects each of these faults and proves the behaviour. The Runs page shows the traces:

![Runs page: five runs, two recovered and one failed, with the failed run's trace showing three attempts and the rollback](img/web-runs.png)

The screenshot is the fault-injection scenarios run through the real pipeline with a scripted model.

The Evals page reads the committed run reports: the trend across runs, how the eval set grew, and a log of every failure the evals exposed with its root cause, fix and the guard that now covers it (`evals/improvements.json`).

![Evals page: run history, eval set growth and the log of failures caught and fixed](img/web-evals.png)

![Alerts page: assets fell at Juniper, Northbrook's notice period doubled, and Cobalt's estimate was revised by 85 bp](img/app-alerts.png)

<table>
<tr>
<td width="50%"><b>Ask.</b> The model picks a query tool and code computes the answer. Every figure cites a data point.<br><br><img src="docs/img/app-ask.png" alt="Ask page answering which fund had the best January 2026 return, with cited sources"></td>
<td width="50%"><b>Review queue.</b> Anything that fails a check waits here for a person: accept, correct or reject.<br><br><img src="docs/img/app-review.png" alt="Review queue showing values from a scanned factsheet that could not be verified"></td>
</tr>
</table>

## Quick start

```bash
make web        # first run: creates .venv, installs, copies .env.example to .env, then opens http://localhost:8000
```

Add your `ANTHROPIC_API_KEY` to `.env`, then run `make web` again. The web app is prebuilt in `web/dist`, so Node is not needed to run it (`make ui` rebuilds it). `make app` opens the earlier Streamlit app over the same data. Optional: `brew install tesseract` (or `apt install tesseract-ocr`) lets scanned PDFs be checked by OCR. Without `make`:

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # add ANTHROPIC_API_KEY
uvicorn api.server:app --port 8000   # then open http://localhost:8000
```

**Connect → Load the demo corpus** ingests the 21 test documents without needing Google.
To use your own Drive, set up the OAuth client below, then choose **Connect → Connect
Google Drive** and pick a folder.

```bash
make test                     # 136 tests in ~20s, no API key needed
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

## Design decisions

| Job | Who does it | Why |
|---|---|---|
| Find the numbers in a factsheet, letter or statement | LLM | Layouts and wording vary without limit |
| Number formats, units, dates | Code | Must be exact and identical every time |
| Decide whether a value is trusted | Code | The model can't grade its own homework |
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
- `period_valid`: the period is real and not after the document's own date.
- `calendar_ytd`: a year-to-date figure whose own quote says "fiscal" is not a calendar YTD.
- `in_range`: the value is plausible for that metric.

Each document is checked for:
- `ytd_compounding`: monthly returns compound to the stated YTD, within 25 bps.
- `balance_recon`: opening + subscriptions − redemptions + P&L = closing.
- `no_conflict`: the same fund, metric and period isn't reported twice with different values.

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
- **One core, two front ends.** `docintel/` holds all the logic. `api/server.py` is a thin FastAPI
  layer over it, and `web/` is a React app that talks only to that API. The first UI was
  Streamlit (`app/`), kept because it proves the core does not depend on its front end. Options
  B and C would add endpoints and pages, not a second system.
- **Facts as rows.** One normalized row per number, with its source, makes filtering,
  ranking, conflict detection and audit simple.
- **Synthetic corpus.** Real manager documents are confidential. Generated ones give exact
  ground truth, and the corpus grows with each failure mode found.
- **Signs from prose.** In "the fund lost 1.84%", the sign comes from the model. Code now
  checks that a negative has a loss word and that a printed sign is kept, but "lost" turned
  into a gain would still pass.
- **Attribution.** A right number given to a sibling share class or fund in the same document
  passes about a third of the time in the error-injection eval, because the number, quote and
  date are all correct. It shows up as a source conflict when another document has the value.
- **Scanned PDFs.** The model reads the page images. A value is trusted only when OCR reads
  the same number or another verified document states it; on a poor scan that leaves some
  values for a person (here, one YTD figure). Without Tesseract installed, every scanned value
  that no other document confirms goes to review. The source-page highlight does not work on scans.
- **Single user, local.** The OAuth token and the database live on disk.

</details>

<details>
<summary><b>Project layout</b></summary>

```
docintel/
  schemas.py      metric vocabulary + the Pydantic contract the LLM fills
  parsing.py      bytes → page-numbered text / DataFrame
  extract.py      prompts, LLM calls, CSV mapping
  normalize.py    numbers, units, periods, fund identity
  validate.py     deterministic checks
  pipeline.py     orchestration, escalation, storage
  query.py        query tools + tool-using Q&A
  analytics.py    derived metrics: Sharpe, drawdown, correlation, common windows
  connectors/     gdrive.py, local.py (same interface)
  sync.py         polling worker
  trace.py        run traces (kept even when a run fails)
  observe.py      read side of the traces: runs, latency, cost, where things break
api/              FastAPI layer over docintel
web/              React + TypeScript + Tailwind app (built to web/dist)
app/              the earlier Streamlit UI, same data
evals/            corpus generator, ground truth, scorer, results
docs/figures/     make_figures.py and story_figures.py build the diagrams above from evals/results
tests/            unit + pipeline tests with a scripted LLM
```

</details>

## What I'd do next

In order of what would most improve trust in the numbers:

1. **More real documents.** Three public factsheets are in (see Results). Next is a few
   dozen real, redacted manager documents, including scans, capital statements and side
   letters, with every miss added to the eval set the same way run 4 added the hard tier.
2. **Better OCR for poor scans.** Tesseract confirms a clean scan fully but only part of a
   fax-quality one. A layout-aware OCR service (for example Textract) would confirm more, and
   its word boxes would let the source highlight work on scans too.
3. **Learn from review.** Store each correction a reviewer makes as an eval case, and track
   the review rate and correction rate per manager over time.
4. **Push instead of poll.** Deploy the API behind HTTPS and use Drive change notifications,
   with a queue so a burst of uploads is processed in parallel.
5. **Multi-user.** Postgres, per-user OAuth, row-level access by fund, and an API that is
   separate from the UI.
6. **Fee-adjusted comparison.** Use the extracted terms to put funds on one fee basis (for
   example net return at a common gross return), and add gates and side-pocket terms.
7. **Search by meaning.** Semantic (embedding) search next to the current full-text search, and
   the taxonomy answers as filters, so "letters that discuss refinancing risk" narrows by tag
   before any text is ranked.
8. **Attribution checks.** Check that the fund and share class a value is filed under are named
   near its quote, the largest remaining gap in the error-injection eval.

## Extending to options B and C

Options B and C reuse the shared core: connectors → parse → extract → validate → facts.

- **Option B** adds a market-data connector, so the comparison layer that already computes
  volatility, drawdown and Sharpe can add beta and alpha against benchmarks. It also adds a
  memo writer whose claims cite fact IDs and computed statistics, the same way Ask does now.
- **Option C** is mostly built: the six alert rules in `docintel/monitor.py` already run over
  the facts time series and are scored in the evals. What's left is a Slack connector that
  posts new alerts, a "seen" state per alert, and per-fund thresholds.
