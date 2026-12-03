# Fund Document Intelligence

Point it at a Google Drive folder full of messy manager documents. You get back one clean,
queryable table of fund performance, and every number in it links to the page and
sentence it came from.

*Equi take-home, Option A. Built so options B and C reuse the same core.*

![LLMs read the documents. Code decides what to trust.](docs/img/pipeline.png)

## Results

![Eval results: 301 of 301 values correct, 0 wrong values in the trusted table, 15 of 15 questions, $0.50 per run](docs/img/results.png)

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

![Run 2 found a YTD figure stored as a November return; fixed in code; run 3 scores 100%](docs/img/evals.png)

## See it working

**Every number links to its source.** Select any value to see the document, the page, the
exact quote and every check it passed.

![Data page: monthly returns heatmap, data points, and the evidence panel for one value](docs/img/app-data.png)

<table>
<tr>
<td width="50%"><b>Ask.</b> The model picks a query tool and code computes the answer. Every figure cites a data point.<br><br><img src="docs/img/app-ask.png" alt="Ask page answering which fund had the best January 2026 return, with cited sources"></td>
<td width="50%"><b>Review queue.</b> Anything that fails a check waits here for a person: accept, correct or reject.<br><br><img src="docs/img/app-review.png" alt="Review queue showing values from a scanned factsheet that could not be verified"></td>
</tr>
</table>

## Quick start

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # add ANTHROPIC_API_KEY
streamlit run app/streamlit_app.py
```

**Connect → Load the demo corpus** ingests the 21 test documents without needing Google.
To use your own Drive, set up the OAuth client below, then choose **Connect → Connect
Google Drive** and pick a folder.

```bash
pytest                                  # 60 tests, no API key needed
python -m evals.run_evals --qa          # full eval against the real API (~$0.50)
python -m docintel.sync watch --folder <id|url>   # headless Drive sync
```

### Connect Google Drive (about 5 minutes, once)

1. Open [console.cloud.google.com](https://console.cloud.google.com/), then create or pick a project.
2. Enable the Drive API under **APIs & Services → Library → Google Drive API → Enable**.
3. Open **Google Auth Platform → Get started**. Give the app any name, pick **External**, and
   enter your own email.
4. Under **Audience → Test users**, add the Google account whose Drive you'll read.
5. Under **Clients → Create client → Desktop app**, click **Download JSON**.
6. Save that file as `credentials.json` in the repo root.

The first connect opens a Google consent screen. The app asks only for the read-only
scope (`drive.readonly`), and it keeps the token locally in `data/`.

## Design decisions

| Job | Who does it | Why |
|---|---|---|
| Find the numbers in a factsheet, letter or statement | LLM | Layouts and wording vary without limit |
| Number formats, units, dates | Code | Must be exact and identical every time |
| Decide whether a value is trusted | Code | The model can't grade its own homework |
| Parse a CSV | LLM maps headers once, then pandas does every row | The model never retypes 500 numbers |
| Decide which names are the same fund | Code (token rules + alias table), with people merging | A wrong merge silently corrupts data |
| Answer questions | LLM picks a tool, code runs the query and math | Numbers in answers always come from the database |

**The checks.** Each value is checked for:
- `quote_in_source`: the quote exists in the document.
- `number_in_quote`: the number appears inside the quote.
- `printed_matches`: the returned number equals the number as printed.
- `period_valid`: the period is real and not after the document's own date.
- `in_range`: the value is plausible for that metric.

Each document is checked for:
- `ytd_compounding`: monthly returns compound to the stated YTD, within 25 bps.
- `balance_recon`: opening + subscriptions − redemptions + P&L = closing.
- `no_conflict`: the same fund, metric and period isn't reported twice with different values.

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
- **Streamlit.** The app is Python end to end. A production version would split the API from
  the UI.
- **Facts as rows.** One normalized row per number, with its source, makes filtering,
  ranking, conflict detection and audit simple.
- **Synthetic corpus.** Real manager documents are confidential. Generated ones give exact
  ground truth, and the corpus grows with each failure mode found.
- **Signs from prose.** In "the fund lost 1.84%", the sign comes from the model. The checks
  confirm the size of the number, not its sign.
- **Scanned PDFs.** The model reads the page images, but there is no text layer to verify
  quotes against, so their values always go to review.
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
  connectors/     gdrive.py, local.py (same interface)
  sync.py         polling worker
app/              Streamlit UI
evals/            corpus generator, ground truth, scorer, results
docs/figures/     make_figures.py builds the images above from evals/results
tests/            unit + pipeline tests with a scripted LLM
```

</details>

## Extending to options B and C

Options B and C reuse the shared core: connectors → parse → extract → validate → facts.

- **Option B** adds a market-data connector and metric functions (volatility, drawdown,
  Sharpe) over the same facts table. It also adds a memo writer whose claims cite fact IDs,
  the same way Ask does now.
- **Option C** adds anomaly rules over the facts time series, and a Slack connector to
  deliver them.
