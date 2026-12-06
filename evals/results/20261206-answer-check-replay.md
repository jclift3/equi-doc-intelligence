# Answer check: every number in an Ask answer must come from a tool result

Extraction had grounding checks in code; Ask had only a prompt rule ("get every number from a tool") and an eval
that checked cited ids. Now `verify_answer` in `docintel/query.py` reads every number in the answer (leaving out
citations, dates, years and small counts) and matches it, at the precision written, against the results of the tools
that answer called. A stored 0.0145 supports "1.45%" and "145 bp"; 1,284,500,000 supports "$1.3bn". When a number
has no support, the model gets one correction turn naming the numbers. If they are still unsupported, the answer is
returned with those numbers listed, the trace marks it as an error, and the Ask page says which numbers could not be
checked. The eval counts answers left with an unsupported number and drafts the check corrected.

## Replay over 92 answers from three committed runs

`python -m evals.answer_check evals/results/20261204-103341-ocr-1.md evals/results/20261204-095555-final-1.md evals/results/20261203-225123-run-11-alerts.md`

The reports keep the answers but not the tool results, so the replay rebuilds them from ground truth, two ways.

| tool results rebuilt from | answers | flagged (correct answers) | one number changed | caught |
|---|---|---|---|---|
| every tool | 92 | 1 | 155 | 123 (79%) |
| likely tools | 92 | 8 | 155 | 146 (94%) |

- **False alarms.** Against every tool's output, one answer is flagged: the report cut that answer off mid-number
  ("200,0"), so it is an artefact of the report, not of the check. The flags with the narrower "likely tools" are the
  replay's guess at the tools missing one Ask really called (the superseded +2.30% estimate, a Sharpe over a chosen
  window), which is why that column is used only for the catch rate.
- **Catch rate.** Changing one number in a correct answer is noticed 94% of the time with the tools that question
  would call, and 79% even when the number may match anything any tool returns for any fund. What slips through is a
  changed number that happens to equal another figure in the same results.
- **Arithmetic shows up.** In development, the check flagged a "6.6-point gap" the model had worked out itself; the
  tool already returns that difference, so "point" is now read as a percentage unit and the answer passes. A gap the
  model computes and no tool returns would be sent back.
