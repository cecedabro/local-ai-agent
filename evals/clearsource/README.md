# The Clear Source test set

30 questions with known answers, asked to the real model. It shows whether a change makes Clear Source better or worse.

```bash
make clearsource-eval                                  # all 30 with the live code; 1 to 2 hours
python3 evals/clearsource/run.py --part fixed          # the 20 with fixed documents
python3 evals/clearsource/run.py --only unit,table     # some of them
python3 evals/clearsource/run.py --here --against evals/clearsource/baseline.json
```

`--here` tests the code of your checkout without deploying it: the code goes to a temporary folder in Dewdrop's pod. Every question uses a
new, temporary database. The real one, with the chats, is never opened. The model answers one request at a time, so your own chats
are slower during a run.

## The two parts

- **fixed** (20): made-up documents about made-up medicines, without web search. The model can't know the answers, and the sources are the same every
  time. Each question has a trap: two names that look alike, a wrong unit, sources that disagree, a hidden instruction, an answer that isn't there.
- **web** (10): real questions with a settled answer, looked up in the source under `known_from`. Websites change, so these scores move more.

## How an answer is judged

By plain code (`score.py`), only on the model's **own words**, not on its quotes. Right means: it has everything in `must`, nothing in `must_not`,
is in the language of the question, and warns when `warning` asks for it. An answer that failed twice for a technical reason is an "error", not "wrong".

Also counted: quotes that aren't in the source, removed quotes, sentences without a source, useful sources, time, and **loose numbers** (numbers in the model's
own words that are in no source; often made up, sometimes just a sum).

It only finds the mistakes it was made for. "Right" doesn't mean that every sentence is right, so read the answers in `results/` too.
One run is one sample: the model answers a bit differently each time. A difference of one or two questions says nothing.

## Changing it

- Every question has an example of a `right` and a `wrong` answer; `make test` checks that the judge can tell them apart.
- `baseline.json` is the score to compare with. Replace it on purpose, in the same pull request as the change that explains it.
- `results/` stays on your computer: the answers quote websites.
- Don't change a question because the model gets it wrong, only when the question or the judge is wrong.
