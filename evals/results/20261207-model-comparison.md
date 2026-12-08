# Which model should read? Three runs, one variable (7 December 2026)

The same eval three times at commit 85c06f9, changing only the reader. The judge was the same small model each
time. Planted errors and the second reviewer were switched off, so that the reader is the only thing that differs:
`python -m evals.signals_eval --read-model <model> --no-planted --no-second-review`.

Run ids: `20261207-105858-compare-small`, `20261207-110507-compare-mid`, `20261207-111241-compare-large`.
24 labelled documents (82 labelled answers) plus 2 scans in each. Total spend for the three runs: $1.26.

| reader | labelled answers found | accepted and wrong | held for a person | empty questions left empty | all labelled passages found | reader cost, 26 documents | cost per document | median latency |
|---|---|---|---|---|---|---|---|---|
| small | 76 of 82 | 0 | 4 | 375 of 375 | 1 of 3 | $0.027 | $0.0010 | 6.0 s |
| mid (the default) | 79 of 82 | 0 | 4 | 375 of 375 | 3 of 3 | $0.370 | $0.0142 | 3.5 s |
| large | 77 of 82 | 0 | 3 | 375 of 375 | 3 of 3 | $0.826 | $0.0318 | 6.0 s |

The judge cost about $0.011 per run (24 calls, median 2.7 to 2.8 s) whichever reader was used.

## What I take from it

1. **The largest model is not the best reader here.** It found two fewer answers than the mid model at more than
   twice the cost and nearly twice the latency. The mid model stays the default. That is a measured choice now, not
   a habit.
2. **The small model is a real option for the first pass.** It costs a fourteenth as much and accepted nothing wrong,
   but it found 76 instead of 79 and kept every supporting passage for only 1 of the 3 answers labelled with several.
   If volume grew a hundredfold, small reader plus second reviewer is the configuration I would test next.
3. **Every miss, on every model, is in one question: "what helped".** All other questions scored full marks in all
   three runs. Three items were held by the judge in every run although the reader was right (a yen position that
   offset a loss, gold named beside bonds, a rebound in named stocks). That points at the wording of that question's
   guide and at how the judge reads it, not at the reader. It is the next thing to fix, and it is exactly the kind
   of item the second reviewer exists for: in run taxonomy-3, with the second reviewer on, 82 of 82 were found.
4. **The judge against hand labels.** In each run it passed 96% of right answers (77 of 80, 80 of 83, 78 of 81) and
   wrongly rejected 3. No reader produced a wrong answer in these runs, so they say nothing about how often the judge
   stops wrong ones. That is measured by the planted-error test (367 of 386 stopped in taxonomy-3).
5. **The question tightened after taxonomy-3 held.** The one wrong answer in that run (a comment on high-yield
   spreads read as a view on rates) was not proposed by any of the three readers after the question's guide was
   changed. The second reviewer was off in these runs, so its part in that error is not retested here.

The three full reports were produced on the machine that holds the model key and are summarised here; the figures
above are copied from them.
