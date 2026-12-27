"""The judge itself: python3 -m unittest discover -s evals/clearsource. No model and no network."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run
import score


class Questions(unittest.TestCase):
    def test_every_question_knows_right_from_wrong(self):
        for q in run.questions():
            with self.subTest(q["id"]):
                self.assertEqual(score.judge(q, q["right"]), [])
                self.assertTrue(score.judge(q, q["wrong"]))

    def test_the_set(self):
        qs = run.questions()
        self.assertEqual(len({q["id"] for q in qs}), len(qs))
        for q in qs:
            self.assertTrue(q["docs"] if q["part"] == "fixed" else q["known_from"], q["id"])

    def test_the_pod_does_not_get_the_answer(self):
        q = next(q for q in run.questions() if q["part"] == "web")
        for here in (False, True):
            text = run.script(q, here)
            compile(text, "probe", "exec")
            self.assertNotIn(q["right"], text)


class Score(unittest.TestCase):
    q = {"id": "x", "part": "fixed", "lang": "nl", "question": "Hoeveel bij 42 jaar?", "must": ["250 mg"], "must_not": ["500 mg"]}

    def test_quotes_do_not_count_as_the_models_words(self):
        self.assertEqual(score.judge(self.q, '> "500 mg" [1]\nHet is 250 mg [1].'), [])
        self.assertEqual(score.judge(self.q, '> "250 mg" [1]\nDat klopt.'), ["missing: 250 mg"])

    def test_the_language_of_the_answer(self):
        self.assertEqual(score.judge(self.q, "The dose for the patient is 250 mg, not less [1]."), ["answers in another language (en)"])

    def test_loose_numbers(self):
        src = [{"title": "T", "meta": "2019", "text": "0,50 en 12"}]
        self.assertEqual(score.loose_numbers("## Deel 7\n1. Bij 42 is het 0.5 of 12 in 2019 [3], niet 99.", "42?", src), ["99"])

    def test_result_and_totals(self):
        raw = {"seconds": 5, "answer": "250 mg [1]", "sources": [{"title": "T", "url": "", "text": "250 mg"}],
               "trail": [{"kind": "read", "status": "used"}, {"kind": "read", "status": "not relevant"}],
               "verify": {"quotes": [{"ok": True}, {"ok": False}], "uncited": ["a"], "removed": 2}}
        rows = [score.result(self.q, raw), score.result(self.q, {"error": "busy", "seconds": 1})]
        t = score.totals(rows)["fixed"]
        self.assertEqual((t["questions"], t["right"], t["errors"], t["bad_quotes"], t["removed_quotes"], t["read"], t["useful"]), (2, 1, 1, 1, 2, 2, 1))
        self.assertNotIn("answer", json.dumps(run.small(rows)))


if __name__ == "__main__":
    unittest.main()
