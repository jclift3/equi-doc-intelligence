# Product memo: who this is for, and what it would take to matter

*The engineering is in the [README](../README.md). This is the product thinking behind it.*

## The short version

Document Intelligence is a fund database that fills itself from the documents managers already send, and shows the sentence behind every number. It is built for an allocator: anyone who holds several managers and receives their documents every month. That is Equi's own investment team first, and then the family offices and advisory firms Equi serves.

The bet is that trust, not extraction, decides whether this gets used. An allocator will forgive a tool that says "I am not sure about this one, please look." It will not forgive a wrong return in an investor letter. So the model only proposes values. Code checks each one against the source, and anything that fails a check waits for a person.

On the test corpus of 23 documents that design accepts 367 to 368 of 370 values without a person across recent runs, gets none wrong, holds 2 for review, and costs about 5 cents a document.

The same design reads what managers say, not only what they report. Every letter is asked the same set of narrow questions with fixed answers (did they cut risk, has a key person left, is there a gate), each answer has to quote every line it rests on, and a second, separate check decides whether each line supports it. The answers add up to a profile of each manager: the same traits for every fund. What passes becomes rows, so "which of our managers cut risk this month" is a count and not a reading exercise. Which model does the reading is a setting. The questions and the checks are the product.

The second bet is that the database matters more than the chat box. Once returns, assets and terms are stored with proof, the memo builder (Option B) and manager monitoring (Option C) are views on the same data, and so is client reporting.

## Who uses it, and for what job

The brief names no user. It describes one: "I connect my Google Drive, point it at a folder with 20 messy PDFs from different fund managers." That person is an allocator, and there are two kinds of allocator around Equi.

Equi's postings describe Equi-branded funds and white-label fund-of-funds products for multi-family offices and advisory firms. They say this role builds "internal and external applications" and should "ingest multi-format investment data and parse it into both human- and machine-digestible formats." So the same product has an internal user and an external one.

|  | Equi's investment team | Equi's clients (family offices, advisors) |
| --- | --- | --- |
| Their documents | Factsheets, letters and statements from every manager Equi tracks or holds | Statements and reports from Equi's funds and from the other managers they hold |
| The job | "Keep our manager data current without retyping, and tell me what changed" | "Show me my whole alternatives book in one place, and let me answer my own client's question in a minute" |
| What they do today | An analyst retypes figures into a tracking spreadsheet | A spreadsheet, or nothing, and an email to Equi when a question comes up |
| Why they would use it | Hours back every month, and figures they can defend in an investor letter | A view no single manager gives them, and fewer emails to wait on |
| What it is worth to Equi | Each new white-label client adds reporting work without adding analysts | A reason to choose and stay with Equi: the client's data lives here |
| What it needs beyond this build | Shared sign-in, Postgres, a job queue | Accounts, each client seeing only their own data, a stricter bar before a number is shown, a simpler screen |

**Start inside, then open it up.** The internal team is the right first user because they see the most documents, can correct mistakes, and will tolerate a review queue. Their corrections become the test set that makes the product safe to put in front of a client. The client version is the larger prize, and it is the same core with accounts on top: the brief's own choice of per-user Google sign-in points that way.

The pages already map to both. Overview, Alerts and Ask are what a client would see. Review queue, Runs and Evals stay with Equi, because the people who stand behind the numbers should be the ones who check them.

## Why people would actually use it

Four things have to be true for an investment team to switch from a spreadsheet, and each one shaped the build.

1. **It asks for no new behaviour.** Managers keep sending PDFs, spreadsheets and emails. The team keeps dropping them in a Drive folder. The product watches the folder. A tool that needs managers to fill in a portal, or analysts to upload files one by one, loses to the spreadsheet.
2. **It is right, and it shows its work.** Every stored value carries the quoted sentence, the page and a link to the highlighted source. An analyst can check a number in five seconds instead of trusting it. Statistics such as Sharpe and drawdown are computed in code from accepted returns, never written by a model.
3. **It says when it is unsure.** Values that fail a check go to a review queue with the reason, and are kept out of answers, statistics and alerts until a person accepts them. The cost is a few minutes of review a month. The benefit is that the rest of the database can be used without re-checking.
4. **It gives something back on day one.** Before any history builds up, the Overview shows this month's movers and the alerts catch a fall in assets, a changed redemption term, a revised estimate or a drawdown breach. That is a reason to open it every month, which is how the habit forms.

The pull grows with use. Each accepted month makes comparisons longer, alerts sharper and questions more answerable, and each manager added costs cents rather than analyst hours.

## Trade-offs, and what was left out on purpose

Each choice below gave something up. The last column says what would make me change it.

| Decision | What I chose | What it costs | When I would revisit |
| --- | --- | --- | --- |
| Who decides a value | The model proposes with a quote; code checks the quote is in the source, the number is in the quote, the range is sane and monthly returns compound to the stated year-to-date | Some correct values get held for review | Never for numbers that reach a client |
| Precision or coverage | Hold anything doubtful | 1 of 370 values needed a person in the Dec 8 run | If review time passes about 10 minutes a month per analyst |
| How questions are answered | Numbers go through typed database queries and every number in the answer is checked; commentary goes through the set of questions and passage search | A commentary question is only as good as the search: the right passage is ranked first for 25 of 36 test questions | When reworded questions miss: add a reranker over the top passages |
| Scanned documents | A vision read plus an independent OCR read that must agree | Slower, and the source highlight does not work on scans | When scans are more than a small share of volume |
| Models | A cheaper model first, with one fallback to a stronger model when the output is unusable | A little extra latency on hard documents | When evals show the cheaper model costing accuracy |
| Failure handling | Retry transient errors with backoff, cap attempts at 3 per document, keep the trace when the data rolls back | A document can sit failed until the next sync | When volume needs a real job queue |
| Storage and stack | SQLite behind SQLAlchemy, Python core, FastAPI, React | Not Equi's stack of Postgres, TypeScript and Next.js | Day one in production: the database is a connection string, and the React pages port to Next.js |
| Drive connection | Desktop sign-in; Drive's changes feed asked every 5 seconds | One user, and a few seconds of delay | Before a second user: web sign-in, push notifications, per-user access |
| Fund identity | Match by name, with a remembered alias when a person merges two | A renamed fund needs one manual merge | When the fund list passes a few dozen: stable identifiers |
| Test data | A synthetic corpus with planted traps and known answers, plus 16 real public fund documents read end to end (no answer key; a read-through found 2 of 96 accepted statements wrong), of which 3 factsheets were checked by hand (17 of 17 values) | Synthetic documents are cleaner than real ones | First week with real documents: label 50 and add them to the eval set |

**Left out on purpose:** user accounts and permissions, email and manager-portal ingestion, holdings and position data, benchmark and market data, and any write-back to Drive. Each is real work that a production version needs. None of them changes whether the core idea works, and that was the thing to prove in a week.

## Where it breaks today

These are the limits a reviewer would find, stated before they find them.

- **Reworded questions.** "What did Meridian say about its short book?" is answered from the set of questions and from passage search. Search ranks the right passage first for 25 of 36 test questions; reworded ones are the weak spot (7 of 12 held-out questions first).
- **One user.** There are no accounts and no sign-in on the API. One Drive is connected through a desktop sign-in, and new files are found by asking Drive's changes feed every few seconds.
- **Fund identity by name.** A fund that changes its name needs a person to merge it once.
- **Scans.** Values from scanned pages are double-read but cannot be highlighted on the page.
- **Synthetic test set.** All 23 scored test documents are ones I wrote. 16 real public fund documents are loaded too, but only 3 factsheets among them have hand-checked values. The synthetic set includes traps (a fiscal year-to-date, an estimate later revised, an instruction hidden in a document), but real documents will be messier.
- **Scale.** Documents are processed one at a time in a background thread, which is fine for hundreds a month and not for thousands a day.
- **What it does not read.** Holdings, exposures by position and fee calculations are out of scope.

## The path to product-market fit

Fit here has a plain test: two months after the team starts using it, has the tracking spreadsheet stopped being updated by hand? If analysts keep both, the product has not earned trust and more features will not fix that.

**What to measure, in order of importance**

| Measure | Today on the test set | Target in use |
| --- | --- | --- |
| Wrong values accepted | 0 of 370 | Stays at zero; one is an incident with a written cause and a new test |
| Values accepted with no person involved | 367 to 368 of 370 | Above 95% on real documents |
| Review time per analyst | 2 items | Under 10 minutes a month |
| Time from a file landing to its values being usable | About a minute | Under 5 minutes |
| Cost per document | About 5 cents | Under 25 cents |
| Monthly use of Overview and Alerts by the portfolio manager | Not yet measured | Every month without being asked |
| Share of investor-report figures taken from the system | Not yet measured | Most of them within a quarter |

**What to build, in order**

1. **Weeks 1 to 2: real documents.** Run Equi's last three months of manager documents through it. Label 50 by hand, add them to the eval set, and fix what fails. Move to Postgres and shared sign-in.
2. **Weeks 3 to 6: replace the spreadsheet.** Add email ingestion, since many manager documents arrive as attachments. Add export to the formats the team already reports in. Add stable fund identifiers.
3. **Weeks 6 to 10: monitoring and memos on the same data.** Option C is mostly here already: six alert rules run on stored values, and what remains is Slack delivery and alerts set in plain English. Option B adds market data and a memo draft where every figure links to its source, using the same evidence model.
4. **After that: the client version.** Accounts, per-client data, and a read-only view of Overview, Alerts and Ask. This ships only once the wrong-value rate has held at zero on real documents for a full quarter.

The order matters. Each step is useful alone, and each one produces the labelled data and the trust that the next one depends on.

## Risks, and how the design answers them

| Risk | Why it matters | What is in place | What is still needed |
| --- | --- | --- | --- |
| A wrong number reaches a client | It ends trust in the product and embarrasses the firm | Quote grounding, range and compounding checks, a second read on scans, a review queue, statistics computed in code | A sign-off step before any figure leaves the firm |
| A document carries instructions aimed at the model | Manager documents are outside content | Extracted values must be found in the source; a test document with a planted instruction is in the eval set | Keep the model without any ability to act, only to propose |
| A model update quietly changes behaviour | Accuracy can fall with no code change | Every eval run is saved and compared; 13 past failures each have a recorded cause, fix and guard | Run the eval set on a schedule and before any model change |
| Confidential manager documents | Managers share under confidentiality terms | Documents stay in the firm's Drive and database; read-only Drive access | A vendor agreement with no retention or training on the data, and per-client separation |
| Something fails at 2 a.m. | Nobody is watching | Retries with backoff, a cap on attempts, a saved trace for every run including failed ones | Alerting on failed runs |
| Analysts do not adopt it | The best pipeline is worth nothing unused | No new behaviour needed; value on the first sync | Sit with the team for the first month and fix what annoys them |
| Managers change their layouts | Fixed parsers break | No per-manager parsers exist; the model reads each document fresh and code checks the result | Watch the review rate per manager as an early signal |
