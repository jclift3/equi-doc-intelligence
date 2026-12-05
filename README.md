# Fund Document Intelligence

[![tests](https://github.com/jclift3/equi-doc-intelligence/actions/workflows/tests.yml/badge.svg)](https://github.com/jclift3/equi-doc-intelligence/actions/workflows/tests.yml)

Point it at a Google Drive folder full of messy manager documents. You get back one clean,
queryable table of fund performance, and every number in it links to the page and
sentence it came from.

*Equi take-home, Option A. Built so options B and C reuse the same core.*

![LLMs read the documents. Code decides what to trust.](docs/img/pipeline.png)

## Who this is for, and the bet behind it

The brief describes its user as someone who points the app at "20 messy PDFs from different
fund managers." That is an allocator. Around Equi there are two: Equi's own investment team,
and the family offices and advisory firms that Equi builds fund-of-funds products for.

- **The bet: trust decides adoption, not extraction.** An allocator forgives a tool that says
  "I am not sure, please look." Nobody forgives a wrong return in an investor letter. So the
  model only proposes values, code checks each one against the source, and anything doubtful
  waits for a person. On the test set that means 368 of 370 values accepted with no person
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
I would measure to know it is working are in **[docs/PRODUCT.md](docs/PRODUCT.md)**.

## Results

![Eval results: 370 of 370 values correct, 0 wrong values in the trusted table, 32 of 32 questions, about $1.27 per run](docs/img/results.png)

- **Every number has a source.** The model must return a verbatim quote and page with each
  value. Code then checks that the quote exists and contains that number before trusting it.
- **No per-manager parsers.** The same pipeline reads PDF grids, prose letters, emails, EU
  statements and three CSV layouts. For a CSV, the model maps the columns once and pandas
  applies that mapping to every row.
- **Measured, not eyeballed.** The scorer compares every value with the number that was
  actually printed, so no LLM grades the answers. Each run is saved in
  [`evals/results/`](evals/results).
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
  [`evals/results/20261204-real-documents.md`](evals/results/20261204-real-documents.md).
- **Run-to-run variance, measured.** The same code and documents, run three times: 364, 363
  and 364 of 364 values, no wrong value accepted in any run, 7 of 7 alerts every time, and
  30, 30 and 29 of 30 questions (the one miss was a correct refusal the grader didn't
  recognise, since fixed). See
  [`evals/results/20261204-stability-3-runs.md`](evals/results/20261204-stability-3-runs.md).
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

![Run 2 found a YTD figure stored as a November return; fixed in code; run 3 scores 100%](docs/img/evals.png)

## See it working

**Every number links to its source.** Select any value to see the document, the page, the
exact quote and every check it passed.

![The source page for one value: the quoted row highlighted in yellow and the printed figure outlined in red](docs/img/source-highlight.png)

For a PDF, the evidence panel shows the page itself with the quote highlighted and the
printed figure outlined, so checking a number takes a glance, not a search.

![Data page: monthly returns heatmap, data points, and the evidence panel for one value](docs/img/app-data.png)

**Compare funds like for like.** Same months for every fund, risk/return chart, correlation,
and a check of what managers report against what their own monthly returns show.

![Compare page: scorecard over a common window, return vs volatility chart, correlation matrix, and reported vs computed figures](docs/img/app-compare.png)

**Terms side by side.** Fees and liquidity as each fund's documents state them. Fund-wide
terms fill in for every share class; select a row to see each term's quote.

![Terms table: strategy, currency, fees, hurdle, high-water mark, dealing, notice, lock-up, minimum and max wait for each fund](docs/img/app-terms.png)

**Alerts.** Every alert is a sentence with numbers, and opens to the values and quotes behind
it. Thresholds live in [`docintel/monitor.py`](docintel/monitor.py), not in a prompt.

![Overview page: counts, the month's movers, the alerts that need attention and every fund at a glance](docs/img/web-overview.png)

The Overview page is the landing page: what came in, what moved this month, and what needs a person. The screenshot is the demo corpus loaded from ground truth.

### The harness around the model

The model is one component. What surrounds it is what makes the system dependable:

- **Traces.** Every document and every question leaves a step-by-step trace: parse, each model call with tokens, cost and latency, what the checks decided, why an escalation happened and which attempt was kept, each tool call. Traces are written apart from the data, so a run that fails and rolls back still shows why.
- **Retries that are visible.** Timeouts, rate limits and overloaded responses back off and retry up to three times, and each attempt is in the trace. A bad request or a refusal fails at once, because repeating it would repeat the answer.
- **Fallback.** Output that is cut off or does not parse goes to the stronger model once, not back to the same one.
- **All or nothing.** A document's values are written in one transaction. A crash after extraction leaves no partial data.
- **Recovery.** Each sync first picks up documents an earlier run left interrupted or failed on a transient error, at most three attempts per document, so an outage cannot loop forever.
- **A bounded agent.** Ask has a step limit, and a tool that breaks is reported to the model as an error it can route around.

`tests/test_harness.py` injects each of these faults and proves the behaviour. The Runs page shows the traces:

![Runs page: five runs, two recovered and one failed, with the failed run's trace showing three attempts and the rollback](docs/img/web-runs.png)

The screenshot is the fault-injection scenarios run through the real pipeline with a scripted model.

The Evals page reads the committed run reports: the trend across runs, how the eval set grew, and a log of every failure the evals exposed with its root cause, fix and the guard that now covers it (`evals/improvements.json`).

![Evals page: run history, eval set growth and the log of failures caught and fixed](docs/img/web-evals.png)

![Alerts page: assets fell at Juniper, Northbrook's notice period doubled, and Cobalt's estimate was revised by 85 bp](docs/img/app-alerts.png)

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
make test                     # 121 tests in ~10s, no API key needed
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

Categorical terms are checked for:
- `value_allowed`: the value is on the closed list (for example `quarterly`, not "bi-monthly").
- `term_in_quote`: the quote states it. A currency or dealing frequency must appear in the
  quote, and "no high-water mark" can't be stored as "yes". A strategy label is the model's
  classification of the quoted description, and is marked as such.

**Ask's tools.** The model can only call typed tools: `list_funds`, `get_values`, `rank_funds`,
`compound_return`, `search_documents`, and the comparison tools `fund_scorecard`,
`compare_funds`, `correlation`, `data_coverage`, `reported_vs_computed`, `fund_terms` and `alerts`. It picks the tool
and writes the sentence; every number comes back from code with the fact IDs behind it. A
metric no tool provides, such as beta to an index, gets "not available" rather than a guess,
and the eval set tests for that.

**Model routing.** Haiku classifies documents and maps CSVs, Sonnet extracts and answers,
and Opus re-extracts once when a check fails. Models are set in `.env`. Every call is
logged in `extraction_runs` with its model, prompt version, tokens, cost, latency and raw
output, which is the audit trail.

<details>
<summary><b>Trade-offs and known limitations</b></summary>

- **Drive is polled, not pushed.** Push notifications need a public HTTPS endpoint, which a
  locally run app doesn't have. Listing one folder every 60 seconds is cheap. Files are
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
- **Signs from prose.** In "the fund lost 1.84%", the sign comes from the model. The checks
  confirm the size of the number, not its sign.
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
docs/figures/     make_figures.py builds the images above from evals/results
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
7. **Sign checks.** Cross-check signs from prose against tables or YTD compounding where both
   exist, since signs are the one thing the checks don't confirm today.

## Extending to options B and C

Options B and C reuse the shared core: connectors → parse → extract → validate → facts.

- **Option B** adds a market-data connector, so the comparison layer that already computes
  volatility, drawdown and Sharpe can add beta and alpha against benchmarks. It also adds a
  memo writer whose claims cite fact IDs and computed statistics, the same way Ask does now.
- **Option C** is mostly built: the six alert rules in `docintel/monitor.py` already run over
  the facts time series and are scored in the evals. What's left is a Slack connector that
  posts new alerts, a "seen" state per alert, and per-fund thresholds.
