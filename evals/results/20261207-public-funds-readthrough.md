# Real public documents: a read-through of what was accepted

Run [20261207-160141-public-funds](20261207-160141-public-funds.md): 16 documents published by 10 managers, exchange news
services and the SEC, read by the same pipeline as the demo corpus. No answer key exists for them, so the counts in that
report say what passed the checks, not how much of it is right. This page is one person-style pass over the 96 accepted
answers, reading each quote against its question. It is not a labelled eval: I read the quotes, not every full document.

## What looks right

- **Attribution reads like an allocator's notes.** BH Macro September: rates hurt, equities hurt, FX helped; October:
  rates helped, equities, FX and commodities hurt. Two months of the same fund, opposite rate calls, each with its line.
- **Rates are picked up from real manager language**: "the Federal Reserve raised rates for the first time since 2023"
  (BCRED 8-K), "the new Chair of the Federal Reserve, Kevin Warsh" (Ruffer, July), "as the Fed started cutting interest
  rates" (Third Point).
- **Stated "no change" is captured as an answer, with its line**: Man AHL's factsheet says "There have been no changes
  to the primary investment personnel" and "no changes to the Fund's risk profile and strategy".
- **Estimates are flagged** wherever a manager says so (BH Macro, Pershing Square, Third Point, Man AHL, Desjardins).
- **People**: Daniel S. Loeb (CEO, Third Point), Tommy Nguyen and Philippe Martel (Desjardins) accepted; Bill Ackman
  and Ruffer's three fund managers held for a person to confirm.
- **Two numbers held, both for a stated reason**: a Cliffwater 2019 monthly return whose sign the quote does not show,
  and a Tetragon base currency read from a line that does not name it as the base currency.

## What looks wrong or weak (accepted anyway)

| document | answer | why it looks wrong |
|---|---|---|
| Ruffer, April | What helped: equity longs | The quote says the derivatives "were the largest drag on performance". |
| Third Point, Q4 2025 | What helped: hedges | The quote is about asking a chatbot which companies AI could disrupt, not a hedge. |
| Ruffer, July | Cut risk: yes | "We also further reduced the position" is one position, not the portfolio's risk. |
| Tetragon, March | Elections / politics: yes | The quote is a metals selloff; nothing political is visible in it. |
| Cliffwater | Rates / central banks: yes | Standard risk-factor wording, not a view on rates. |
| BH Macro, September | Key-person reliance: yes | Standard risk-factor wording. True, but every fund has it. |

So 2 of 96 look plainly wrong and 4 more are weak. Every accepted answer still shows its line, so a reader can see
each of these at a glance. The synthetic eval never had two of these patterns:

1. **One sentence used for several answers.** "Gains in FX... and by small [gains in credit]" was split into three
   "helped" answers from one cut-off quote. Next step: the judge should see the whole sentence, not the reader's cut.
2. **Boilerplate.** Risk-factor and disclaimer paragraphs answer "yes" to rates and key-person questions. Next step:
   mark disclaimer pages in parsing, and have a check hold answers whose only support is boilerplate.

Both go into the eval as labelled cases before any prompt changes, per CLAUDE.md rule 5.

## What the numbers show, unchecked

- The BH Macro reports print the fund's full monthly NAV history for two share classes, so code read about 490
  cells from each 4-page report. These cells were not checked by hand in this run.
  `evals/real_docs` has hand labels for the Man AHL and Desjardins factsheets: 17 of 17 correct on 4 December.
- RIT, Ruffer and Pershing Square give a handful of headline figures (NAV, monthly and YTD return, AUM) each.
