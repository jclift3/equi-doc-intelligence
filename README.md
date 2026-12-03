# Fund Document Intelligence

Connect a Google Drive folder full of messy manager documents (factsheets, letters,
capital account statements, emails, CSV exports) and get one clean, queryable table of
fund performance, with every number traceable to the page and sentence it came from.

> Equi take-home, Option A. One core pipeline, designed so options B and C reuse it.

## What it does

- **Drive sync.** OAuth with a read-only scope, pick a folder, and a background worker polls
  it. New or edited files are picked up without re-uploading; unchanged files are skipped
  (keyed on Drive id + content hash).
- **Any layout, no per-manager parsers.** PDFs (including scanned), HTML emails, `.eml`,
  Google Docs/Sheets and CSVs in long or wide layouts.
- **Extraction against a fixed schema.** 18 canonical metrics (monthly/QTD/YTD/ITD returns,
  AUM, NAV, balances and flows, fees, risk stats). Every value carries a verbatim quote and
  page number.
- **Deterministic checks decide what is trusted.** Values that fail go to a review queue,
  not the table.
- **Browse, filter, ask.** A monthly-returns grid, filters by fund/metric/period, click any
  number to see its source, and a question box ("Which fund had the best January return?")
  whose answers cite the data points they used.

## Quick start

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env              # add ANTHROPIC_API_KEY
# put your Google OAuth client JSON at ./credentials.json (see below)
streamlit run app/streamlit_app.py
```

Then **Connect → Connect Google Drive**, choose a folder, and drop files in it. No Drive
handy? **Connect → Load the demo corpus** ingests 16 synthetic documents from 7 fictional
managers.

Other entry points:

```bash
python -m docintel.sync auth                       # OAuth consent from the terminal
python -m docintel.sync watch --folder <id|url>    # headless sync worker
python -m evals.generate_corpus                    # rebuild the synthetic corpus + ground truth
python -m evals.run_evals --qa                     # score extraction and Q&A
pytest                                             # 56 tests, no API key needed
```

### Google OAuth setup (about 5 minutes)

1. In [Google Cloud Console](https://console.cloud.google.com/) create (or pick) a project.
2. **APIs & Services → Library**: enable **Google Drive API**.
3. **Google Auth Platform → Branding**: set an app name and support email.
   **Audience**: External, status *Testing*, and add your Google account as a test user.
   **Data access**: add the scope `https://www.googleapis.com/auth/drive.readonly`.
4. **Clients → Create client → Desktop app**. Download the JSON and save it as
   `credentials.json` in the repo root (or point `GOOGLE_CLIENT_SECRETS` at it).

The first connect opens a browser consent screen; the token is stored in `data/`.

## How it works

```
 Drive / local folder / upload          (connectors/: one small interface)
            │ bytes
            ▼
 parse ──────────── code ── pdfplumber, BeautifulSoup, pandas; page-numbered text, PDF tables
            │                         re-emitted as rows that keep blank cells
            │
 classify ───────── LLM (small) ── is this a fund document? what kind?
            │
 extract ────────── LLM ── Pydantic schema via structured outputs; value as printed,
            │              unit, period, verbatim quote, page
            │       CSV: LLM maps columns once → pandas applies it to every row
            ▼
 normalize ──────── code ── "(1.23)", "1.234,56", "87 bps", "$1.3bn" → canonical values
 validate ───────── code ── quote exists in source? number in quote? plausible? period ok?
            │              YTD = compounded months? balance roll-forward? conflicts?
            │       fail → re-extract once with a stronger model → still failing → review queue
 resolve funds ──── code ── token-level name matching + alias table (reviewer merges stick)
            ▼
 SQLite via SQLAlchemy: documents, extraction_runs (audit), funds, aliases, facts
            ▼
 Streamlit UI  ·  Ask: LLM picks typed query tools; tools compute; answers cite fact ids
```

### Where the LLM is used, and where it is not

| Job | Who does it | Why |
|---|---|---|
| Reading a factsheet, letter or statement and finding the numbers | LLM | Layouts and terminology vary without limit; this is what models are good at |
| Unit conversion, number formats, dates | Code | Must be exact and identical every time |
| Deciding whether a value is trustworthy | Code | The model can't grade its own homework |
| CSV parsing | LLM maps headers once; pandas does every row | The model never retypes 500 numbers |
| Fund identity | Code (token rules + aliases), humans merge | A wrong merge silently corrupts data |
| Answering questions | LLM chooses tools; tools query and compute | Numbers in answers always come from the database |

### Model routing

Configurable in `.env`. Defaults: `claude-haiku-5-5` for classification and CSV column
mapping, `claude-sonnet-5-5` for extraction and Q&A, `claude-opus-5-5` as the escalation
model when a first extraction fails validation. Every call is logged in `extraction_runs`
with model, prompt version, tokens, cost, latency and raw output.

### Validation checks

Per value: `quote_in_source`, `number_in_quote`, `printed_matches`, `period_valid` (parses,
not in the future, not after the document's own as-of date),
`in_range`. Per document: `ytd_compounding` (monthly figures must compound to the stated
YTD within 25 bps), `balance_recon` (opening + subscriptions − redemptions + P&L = closing),
`no_conflict`. Across documents, final figures beat estimates and newer documents beat
older ones, but disagreements are flagged in the UI rather than hidden.

Scanned PDFs are read by the model directly from the page images, but since there's no text
layer to check quotes against, everything from them goes to review.

## Evals

`evals/generate_corpus.py` writes a deliberately messy corpus with exact ground truth
(every printed number is recorded as it is printed): return grids with parenthesised
negatives, MTD/QTD/YTD tables with two share classes and a gross-return distractor, prose
letters that mention the S&P, returns in basis points, EUR statements with `1.234,56`
formatting, an estimate later replaced by a final, day-first dates, funds under three
different names, a scanned PDF, and a holiday-party flyer that should be ignored.

`evals/run_evals.py` ingests it into a fresh database and reports, with no LLM judge:

- **precision / recall / F1** of extracted facts (fund, metric, period, class, value)
- **auto-accept precision**: of the values that skipped review, how many were right. This is
  the number that matters for trusting the table.
- **review rate**, wrong values, routing accuracy, fund fragmentation, cost and latency
- **Q&A accuracy** on 12 questions whose answers are computed from ground truth, including
  one that must be answered "no data"

Runs are written to `evals/results/`. Compare models with
`--extract-model claude-haiku-5-5 --no-escalation` etc.

### Results so far

| run | F1 | accepted facts that were wrong | review rate | Q&A | cost |
|---|---|---|---|---|---|
| [first run](evals/results/20261202-202314-first-run.md) | 0.992 | 1 | 11% | 11/12 | $0.42 |
| [run 2](evals/results/20261202-202743-run-2.md) | 0.996 | 1 | 11% | 11/12 | $0.43 |
| [run 3](evals/results/20261202-203313-run-3.md) | 1.000 | 0 | 10% | 12/12 | $0.36 |

Run 2 caught a real failure: the October factsheet's 2026 grid row has blank Nov/Dec
cells, plain-text extraction collapsed them, and the YTD figure was stored as a November
return, which the Q&A then repeated. The fix was in code, not the prompt: PDF tables are
re-emitted with blank cells preserved, and `period_valid` now rejects any period that ends
after the document's own as-of date. The only facts still sent to review in run 3 are the 25
from the scanned PDF, by design.

## Project layout

```
docintel/
  schemas.py      metric vocabulary + the Pydantic contract the LLM fills
  parsing.py      bytes → page-numbered text / DataFrame
  extract.py      prompts, LLM calls, CSV mapping application
  normalize.py    numbers, units, periods, fund identity
  validate.py     deterministic checks
  pipeline.py     orchestration, escalation, storage
  query.py        query tools + tool-using Q&A
  connectors/     gdrive.py, local.py (same interface)
  sync.py         polling worker
app/streamlit_app.py
evals/            corpus generator, ground truth, runner
tests/            unit + pipeline tests with a scripted LLM
```

## Decisions and trade-offs

- **Polling, not Drive push notifications.** Push needs a public HTTPS endpoint; a locally
  run app doesn't have one. Listing one folder every 60 s is cheap and simple.
- **SQLite + SQLAlchemy.** Zero setup. `DATABASE_URL` switches to Postgres; the facts table
  is a natural BigQuery table.
- **Streamlit.** Python end to end and fast to build. A production version would split the
  API from the UI.
- **Facts as rows, not documents as blobs.** One normalized row per number, with provenance,
  makes filtering, ranking, conflict detection and audit straightforward.
- **Synthetic corpus.** Real manager documents are confidential; generating them gives exact
  ground truth and lets the evals grow with each failure mode we find.

## Known limitations

- Signs from prose ("the fund lost 1.84%") are taken from the model; the check confirms the
  magnitude, not the sign.
- No OCR of its own: scanned documents rely on the model reading the page and always go to review.
- Share classes are kept as free text, not their own entity.
- Single-user, local app: OAuth token and database live on disk.

## Extending to options B and C

The core (connectors → parse → extract → validate → facts) is shared. Option B adds a
market-data connector and metric functions (vol, drawdown, Sharpe) over the same facts
table, plus a memo writer whose claims cite fact ids, the same way Ask does now. Option C
adds anomaly rules over the facts time series and a Slack connector for delivery.
