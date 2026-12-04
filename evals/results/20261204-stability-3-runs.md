# Stability: the full eval, three times, same code and corpus

Commit 7e2290c, 23 documents, 364 expected values, 30 questions. Nothing changed between runs; the spread below is the model's run-to-run variance.

| run | value recall | wrong values accepted | auto-accept precision | sent to review | alerts (planted) | questions | cost |
|---|---|---|---|---|---|---|---|
| stab-1 | 364/364 | 0 | 1.000 | 1 (Cobalt minimum investment) | 7/7 (3/3) | 30/30 | $1.10 to $1.14 |
| stab-2 | 363/364 | 0 | 1.000 | 0 | 7/7 (3/3) | 30/30 | $1.10 to $1.14 |
| stab-3 | 364/364 | 0 | 1.000 | 0 | 7/7 (3/3) | 29/30 | $1.10 to $1.14 |

What varied:

- **stab-2** missed one Halcyon September value (not extracted, so absent rather than wrong).
- **stab-3**'s one failed question was "What is Aster's beta to the S&P 500?". The answer was a correct refusal ("isn't available... holds no S&P 500 return series"); the grader's phrase list did not recognise that wording. The grader is fixed and tested, so this was a grading miss, not an answer miss.

What did not vary: no wrong value was auto-accepted in any run, and every monitoring alert, including the three planted anomalies, was raised each time with no extras.

Three runs bound the variance loosely, not tightly: the honest claim is "misses are rare and show up as absent or in review, not as wrong numbers", not a confidence interval.
