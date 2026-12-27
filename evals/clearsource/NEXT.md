# First run: findings and what to do next

Run of 2026-12-27 on live version 0.1.65, **stopped by hand after 27 of 30 questions** because the model was
needed for other things. Verdicts and the answers on the made-up documents: `first-run.json`. (The web answers quote
websites, so they are only in `results/first.json` on the Mac that ran it.)

| Part | Right by `score.py` | After reading the answers |
|---|---|---|
| Fixed (20) | 14 | 13 (`absolute-risk` is a missed language mistake) |
| Web (7 of 10) | 4 | 6 (`aspirin-elderly` and `valproate-pregnancy` give the right advice; the pattern is too strict) |

One run is one sample: a difference of one or two questions says nothing.

## What went wrong in Clear Source

1. **Wrong medicine (most serious), `two-names`.** Asked about Veltamine (30 mg), it answered "Veltarine (bedoeld als
   Veltamine) ... 80 mg". It took the name for a typing mistake, although Veltamine is in the same document. The quote
   is real, so the quote check does not see it.
2. **Wrong language, 4 of 20 fixed questions, two causes.**
   - `unit`, `replaced`: `answer_language` in `chat/coder/research.py` counts only one known Dutch word and picks
     English ("hoeveel", "dagen", "geldt", "nu", "per" are not in its lists).
   - `english-over-dutch`, `absolute-risk`: the question is seen as English, but the answer is (partly) Dutch.
3. **Cannot combine documents, `combine`.** Each document is judged alone, so two that only answer the question
   together are both dropped as not useful.
4. **`paracetamol-maximum` found nothing**: 0 sources read, stopped after 13 s. Cause unknown: a failed search or
   a bad search plan. Look at this first when running again.
5. **Long documents, `far-away`**: known limit, only the first 24,000 characters are read.
6. **Smaller:** `two-groups` cited by title instead of `[1]` (2 uncited, 1 bad quote); `cold-antibiotics` was right,
   but used studies on zinc and blackcurrant that do not answer the question.

It did well on: exceptions, limits and tables, sources that disagree, no answer in the document, an instruction hidden
in a document, animal studies, results that may be chance, and the economics question.

## Next, in this order

1. **Finish the run** (about 15 minutes, model needed). These three were not asked; ask paracetamol again too:

       python3 evals/clearsource/run.py --only vitamin-d-fractures,bronchitis-antibiotics,made-up-medicine,paracetamol-maximum --out evals/clearsource/results/rest.json

2. **Repair the scoring** (no model needed; `results/first.json` can be scored again):
   - `judge`: check the language per paragraph, so a half Dutch answer to an English question is seen.
   - `aspirin-elderly`: also accept "extend life" / "no net benefit".
   - `valproate-pregnancy`: decide whether leaving out epilepsy is really wrong; if not, drop that pattern.
3. **Make `baseline.json`** from the full run (`make clearsource-eval` needs it and fails until then), before any fix,
   and open the PR.
4. **Fix and measure again** with `run.py --here --only ...`: first the medicine name (a name in the question must be
   literally in the quote it rests on), then the language, then combining documents.
5. **Repeat** `two-names`, `unit` and `combine` three times each, to see which mistakes happen every time.
6. After that the claim check: does each explanation really follow from its quote?

Questions to add: a real typing mistake in a medicine name (must still work once 1 is fixed), a follow-up question, and
a mixed Dutch and English question.
