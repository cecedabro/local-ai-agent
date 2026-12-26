"""From form to job, the answers of the gateway, and the encrypted files. Run: make image-test"""
from __future__ import annotations

import asyncio
import base64
import json
import sys
import tempfile
import unittest
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio import engine, store  # noqa: E402

P = engine.presets()
PNG = engine.PNG + b"zeepaardje"


class Job(unittest.TestCase):
    def test_defaults(self) -> None:
        body, keep = engine.job(P, {"prompt": " bread. "})
        self.assertEqual((body["prompt"], body["steps"], body["cfg"], body["count"], body["width"]), ("bread", 8, 1.0, 1, 1024))
        self.assertEqual(body["seed"], keep["seed"])
        self.assertNotIn("prompt", keep)

    def test_style_goes_around_the_text(self) -> None:
        body, keep = engine.job(P, {"prompt": "Bread and {prompt} cheese.", "style": "dutch-masters", "size": "Wide", "seed": 5, "count": 2})
        self.assertTrue(body["prompt"].startswith("Bread and {prompt} cheese. A 17th-century Dutch"))
        self.assertEqual((keep["seed"], keep["width"], keep["style"], body["count"]), (5, 1344, "dutch-masters", 2))

    def test_wrong_forms(self) -> None:
        for form in ({}, {"prompt": " "}, {"prompt": 5}, {"prompt": "x" * 4001}, {"prompt": "x", "size": "Huge"}, {"prompt": "x", "model": ["a"]}, {"prompt": "x", "count": 5},
                     {"prompt": "x", "steps": 51}, {"prompt": "x", "seed": -1}, {"prompt": "x", "seed": True}, {"prompt": "x", "cfg": "2"}, {"prompt": "x", "style": "no"}):
            with self.assertRaises(engine.Wrong):
                engine.job(P, form)

    def test_a_photo(self) -> None:
        body, keep = engine.job(P, {"prompt": "a red hat", "size": "Wide"}, (3000, 4000))
        self.assertEqual((body["width"], body["height"], keep["edited"]), (880, 1184, True))       # the shape of the photo, not the chosen one
        self.assertTrue(P["models"][keep["model"]]["edit"])
        self.assertNotIn("edited", engine.job(P, {"prompt": "x"})[1])
        for form, photo in (({"prompt": "x", "model": "z-image-turbo"}, (100, 100)), ({"prompt": "x"}, (100, 900))):
            with self.assertRaises(engine.Wrong):
                engine.job(P, form, photo)
        self.assertEqual([m["id"] for m in engine.options(P)["models"] if m["edit"]], ["flux2-klein", "flux3-klein"])

    def test_a_video(self) -> None:
        wan, keep = engine.job(P, {"prompt": "waves", "model": "wan22", "seconds": 3, "seed": 5})
        self.assertEqual((wan["frames"], wan["fps"], wan["width"], wan["height"], "count" in wan), (49, 16, 832, 480, False))
        self.assertEqual([x.get("high", False) for x in wan["loras"]], [False, True])
        self.assertEqual((keep["video"], keep["seconds"], keep["seed"]), (True, 3, 5))
        self.assertEqual((wan["steps"], wan["high_steps"]), (2, 2))
        fixed = {**P, "models": {**P["models"], "x": {**P["models"]["wan22"], "sigmas": [1.0, 0.5, 0.0]}}}      # noise levels that belong to a number of steps
        self.assertEqual(engine.job(fixed, {"prompt": "waves", "model": "x"})[0]["sigmas"], [1.0, 0.5, 0.0])
        self.assertNotIn("sigmas", engine.job(fixed, {"prompt": "waves", "model": "x", "steps": 12})[0])
        for form in ({"seconds": 60}, {"seconds": "3"}, {"seconds": True}, {"size": "Large"}):
            with self.assertRaises(engine.Wrong):
                engine.job(P, {"prompt": "x", "model": "wan22", **form})
        self.assertNotIn("video", engine.job(P, {"prompt": "x", "seconds": 5})[1])

    def test_every_preset_fits_what_the_gateway_takes(self) -> None:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "status"))
        import app as status
        files = (Path(__file__).resolve().parents[1] / "pc" / "models.txt").read_text()
        for style, s in P["styles"].items():
            for model in [s["model"]] if s.get("model") else P["models"]:
                video = P["models"][model].get("kind") == "video"
                for size in P["models"][model].get("sizes", P["sizes"]):
                    job = status.image_job(engine.job(P, {"prompt": "bread", "style": style, "model": model, "size": size})[0], video=video)
                    self.assertEqual("video_frames" in job, video)
                    for f in job["model"]["models"].values():
                        self.assertIn(f" {f} ", files)
                    for lora in job["lora"]:
                        self.assertIn(f" loras/{lora['path']} ", files)


class Draw(unittest.TestCase):
    def go(self, body: bytes, code: int = 200) -> list[dict]:
        async def all_() -> list[dict]:
            return [e async for e in engine.draw("http://g/v1", "k", {"prompt": "x"}, httpx.MockTransport(lambda r: httpx.Response(code, content=body)))]
        return asyncio.run(all_())

    @staticmethod
    def lines(*events: dict) -> bytes:
        return b"".join(f"data: {json.dumps(e)}\n\n".encode() for e in events)

    def test_a_video(self) -> None:
        got = self.go(self.lines({"stage": "sampling", "at": 1, "of": 4}, {"image": 0, "of": 1, "mp4": base64.b64encode(b"film").decode()}, {"done": True}))
        self.assertEqual(got[-1], {"mp4": b"film", "n": 0})

    def test_progress_and_pictures(self) -> None:
        got = self.go(self.lines({"stage": "sampling", "pass": 1, "at": 3, "of": 8}, {"image": 0, "of": 1, "png": base64.b64encode(PNG).decode()}, {"done": True}))
        self.assertEqual(got, [{"stage": "sampling", "at": 3, "of": 8, "pass": 1, "pc": None}, {"png": PNG, "n": 0}])

    def test_reasons(self) -> None:
        for body, code, text in ((b'{"error": {"message": "An agent job is using the model."}}', 503, "An agent job"), (b"<html>", 502, "can't be reached"),
                                 (self.lines({"error": "Too big"}), 200, "Too big"), (self.lines({"stage": "x"}), 200, "broke off"),
                                 (self.lines({"image": 0, "png": "aGk="}), 200, "not an image"), (b"data: {\n\n", 200, "can't be reached")):
            with self.assertRaisesRegex(engine.Failed, text):
                self.go(body, code)


class Files(unittest.TestCase):
    def setUp(self) -> None:
        self.d = Path(tempfile.mkdtemp())
        self.s = store.Store(str(self.d))

    def test_there_and_back(self) -> None:
        name, key = self.s.save("anna", {"image": PNG, "thumb": b"small zeepaardje"})
        self.assertEqual((self.s.open("anna", name, key), self.s.open("anna", name, key, "thumb")), (PNG, b"small zeepaardje"))
        for f in self.d.iterdir():
            self.assertNotIn(b"zeepaardje", f.read_bytes())
            self.assertNotIn(b"PNG", f.read_bytes())
        self.assertNotEqual(key, self.s.save("anna", {"image": PNG})[1])
        self.s.delete(name)
        self.assertEqual(len(list(self.d.iterdir())), 1)

    def test_only_the_right_one_opens(self) -> None:
        a, ka = self.s.save("anna", {"image": PNG, "thumb": b"t"})
        b, kb = self.s.save("anna", {"image": PNG})
        for args in (("anna", a, kb), ("piet", a, ka), ("anna", "../etc", ka), ("anna", a, ka, "other"), ("anna", "0" * 32, ka)):
            with self.assertRaises(store.Damaged):
                self.s.open(*args)
        (self.d / f"{a}.image").write_bytes((self.d / f"{a}.thumb").read_bytes())       # the parts swapped
        with self.assertRaises(store.Damaged):
            self.s.open("anna", a, ka)
        box = bytearray((self.d / f"{b}.image").read_bytes())
        box[20] ^= 1
        (self.d / f"{b}.image").write_bytes(box)
        with self.assertRaises(store.Damaged):
            self.s.open("anna", b, kb)

    def test_all_or_nothing(self) -> None:
        with self.assertRaises(TypeError):
            self.s.save("anna", {"image": PNG, "thumb": None})
        self.assertEqual(list(self.d.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
