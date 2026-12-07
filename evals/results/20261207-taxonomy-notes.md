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
