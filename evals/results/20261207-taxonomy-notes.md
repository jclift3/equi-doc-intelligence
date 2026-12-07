# Taxonomy layer: what the first two live runs showed (7 December 2026)

**Run 1 (`taxonomy-1`, $0.31):** 35 answers accepted, 0 wrong, but only 35 of 77 labelled answers found.
Two faults, neither in the reader:

1. *The eval discarded half its documents.* It synced two folders one after the other under the same source,
   and the second sync retired the first folder's documents as "removed". Every answer from the main corpus
   was hidden before scoring (36 of the 42 misses). Fixed by syncing one combined folder.
2. *The judge's flag was ambiguous.* One true/false field meant "the quote supports the answer" for one kind
   of item and "nothing in the passages answers the question" for the other. A small model wrote "this clearly
   supports yes" and then set the flag to false on 5 answers, including a real gate. Fixed by asking for the
   reason first and a named verdict (`supported`, `not_supported`, `passages_answer_it`,
   `nothing_answers_it`); a verdict of the wrong kind for the item is never an acceptance.

Both failures were in the safe direction: correct answers were held or hidden, and nothing wrong was accepted.

**Run 2 (`taxonomy-2`, $0.31):** 74 accepted, 0 wrong, 73 of 77 labelled answers found, 311 of 311 empty
questions left empty, 4 held for a person (the reader was right on all 4). Of 344 planted wrong answers, 328
were stopped (95%). The weakest check is a deleted answer (60 of 73 noticed): spotting that a document does
say something the reader skipped depends on cue words, and that is where more work would go.

One of the 4 held answers was the judge's mistake: it said "neutral" was not an allowed outlook. The judge was
not shown the list of allowed answers. It is now (after run 2, so the numbers above do not include that change).

Run 1's report was not kept in the repository; its numbers are above.

**Run 3 (`taxonomy-3`, about $2.24 in all: $0.55 for the documents and $1.69 for the second reviewer on the
planted answers).** Three changes since run 2: every passage behind an answer is kept and checked, three
key-person questions were added (19 questions, 82 labelled answers), and a second reviewer on a stronger model
looks at anything the checks hold before a person does.

- All 82 labelled answers found. 84 accepted, 83 right. Nothing left for a person.
- **The one that is wrong is the second reviewer's.** Halcyon's November letter says "tighter spreads in our
  high-yield book". The reader answered that it discusses "interest rates, bond markets or central bank policy",
  the judge held it, and the second reviewer released it, reasoning that high-yield spreads are a bond market. My
  label says not mentioned. The disagreement is with the wording of my question, which says "bond markets" when I
  meant government bonds and rates. The reviewer also proposed that reading as a lesson for the first reader. It
  has not been approved, and this is why lessons wait for a person: approved as written, it would have taught
  the first reader the same thing. The fix is to tighten the question, not to approve the lesson.
- The second reviewer settled 5 held answers in the main run: 4 right and that 1 wrong.
- Planted wrong answers: 367 of 386 stopped (95%). Given those 367, the second reviewer repaired 351 to the right
  answer with passages that are in the document, left 16 for a person, and let no planted wrong answer back in.
- Where the labels expect several passages behind one answer, all were kept (3 of 3). 10 accepted answers rest
  on more than one passage.
- The report header's cost left out the second reviewer's work on the planted answers; fixed in the eval after
  this run.

What I take from it: the second reviewer removes almost all of the work a person would have done, and it did
not undo the safety net on planted errors. But it is a model with judgement, it made the only wrong call in the
run, and so its decisions are marked as "settled on second review" wherever they are shown.

## Run ontology-1 (20261207-143006): people as objects

First live run after the reader was asked to name people (commit 65116bb). Second reviewer on, no planted errors, $0.55.

| measure | value |
|---|---|
| labelled people found with a checked line | 4 of 4 |
| relation right / event right | 4 / 4 |
| labelled answers found | 81 of 82 |
| accepted and wrong | 0 |
| held for a person | 1 (a right answer: Northbrook September, "what helped" = fx) |
| second reviewer settled | 5, all right |
| judge against hand labels | 78 of 79 right answers passed; no wrong answers arose to test it on |
| cost by step | reader $0.41, second reviewer $0.13, judge $0.01 |

Four people is a small sample: it shows the path works end to end, not how it behaves across many letters.

One thing got worse. Where the labels expect two passages behind an answer, both were kept for 1 of 3, against 3 of 3
in the previous runs. Both misses are in the Halcyon letter (team change, key-person event), the same letter whose
people are now also listed. My reading is that the reader put the second sentence under the person and no longer
repeated it under the answer. The reader's rules now say that listing a person does not replace listing every
supporting passage (prompt version 2026-12-07.7). That fix has not been run live yet.

The second reviewer proposed six rules in this run, five of them for "what helped". None is in use: they wait for a
person. One of them ("bond positions count as discussing rates") cuts against the wording I tightened after run 3,
which is a good example of why they wait.
