// The words of the Images page (chat/SPEC.md §22). Human-owned. Run: node --test chat/tests/js/images.test.mjs
import assert from "node:assert/strict";
import test from "node:test";
import { form, meters, numbers, pill, progress, time } from "../../static/js/images.js";

const ready = { model: "image", state: "ready" }, chat = { model: "coder", state: "ready" };

test("every stage of a job has words, and the bar never goes back", () => {
  let far = 0;
  for (const st of [{ stage: "loading", pct: 1 }, { stage: "preparing", pct: 5, step: 1, steps: 8 }, { stage: "sampling", pct: 20, step: 2, steps: 8 }, { stage: "loading", pct: 30, step: 3, steps: 8 },
    { stage: "vae_decode", pct: 80, step: 8, steps: 8 }, { stage: "tiling", pct: 85 }, { stage: "encoding", pct: 98 }, { stage: "saving", pct: 99 }]) {
    const p = progress(st, ready);
    assert.ok(p.text && p.pct >= far && p.pct < 100, JSON.stringify([st, p]));
    far = p.pct;
  }
  assert.equal(progress({ stage: "sampling", step: 3, steps: 8 }).text, "Drawing: step 3 of 8");
  assert.equal(progress({ stage: "loading", step: 3, steps: 4, video: true, left_s: 50 }).text, "Drawing: step 3 of 4 · you can close the page");
  assert.equal(progress({ stage: "sampling", step: 3, steps: 4, left_s: 50 }).left, 50);
});
test("while the PC changes models the bar follows the real load", () => {
  const at = (p) => progress({ stage: "waiting" }, { model: "image", state: "switching", stage: "loading", progress: p }).pct;
  assert.ok(at(0.1) < at(0.8) && at(0.99) < progress({ stage: "loading", pct: 1 }).pct);
});
test("the numbers and the meters in words", () => {
  assert.equal(numbers(43.21, 80), "43.2% · about 1 min 20 s left");
  assert.equal(numbers(99, 0.4), "99.0% · almost there");
  assert.equal(numbers(2, null), "2.0%");
  assert.equal(time(59.6), "1 min 0 s");
  assert.equal(meters({ gpu: 98, vram: 11366, vram_total: 12288, watt: 325, temp: 65, read: 2443 }), "Graphics card 98% · 11.1 of 12 GB · 325 W · 65 °C · reading 2.4 GB/s");
  assert.equal(meters({ gpu: 3, read: 5 }), "Graphics card 3%");
  assert.equal(meters(null), "");
});
test("a video sends its length, not how many", () => {
  assert.deepEqual(form({ prompt: "x", style: "s", model: "wan22", size: "Wide", count: "2", seconds: "5", steps: "", cfg: "", seed: "" }), { prompt: "x", style: "s", model: "wan22", size: "Wide", seconds: 5 });
});
test("before the engine starts it says what the PC does", () => {
  assert.match(progress({ stage: "waiting" }, { model: "image", state: "switching", stage: "stopping" }).text, /Stopping the other model/);
  assert.match(progress({ stage: "waiting" }, { model: "coder", state: "waiting" }).text, /current answer/);
  for (const m of [null, chat, ready]) assert.deepEqual(progress({ stage: "waiting" }, m), { step: 1, text: "Waiting for the PC to start…", pct: null, left: null });
  assert.equal(progress({ stage: "something new" }, ready).step, 1);
});
test("the pill", () => {
  assert.equal(pill(ready)[0], "ok");
  assert.equal(pill(chat)[0], "idle");
  assert.deepEqual(pill({ model: "image", state: "switching", progress: 0.5 }), ["busy", "Loading image model 50%"]);
  assert.deepEqual(pill({ model: "coder", state: "unavailable", detail: "The PC is off." }), ["bad", "The PC is off."]);
});
test("only what is filled in is sent", () => {
  assert.deepEqual(form({ prompt: " bread ", style: "s", model: "m", size: "Square", count: "2", steps: "8", cfg: "", seed: " " }),
    { prompt: "bread", style: "s", model: "m", size: "Square", count: 2, steps: 8 });
});
