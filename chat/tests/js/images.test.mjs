// The words of the Images page (chat/SPEC.md §22). Human-owned. Run: node --test chat/tests/js/images.test.mjs
import assert from "node:assert/strict";
import test from "node:test";
import { form, pill, progress } from "../../static/js/images.js";

const ready = { model: "image", state: "ready" }, chat = { model: "coder", state: "ready" };

test("every stage of a job has words, and the bar never goes back", () => {
  let far = 0;
  for (const st of [{ stage: "loading" }, { stage: "preparing" }, { stage: "sampling" }, { stage: "sampling", at: 1, of: 8 }, { stage: "sampling", at: 8, of: 8 },
    { stage: "vae_decode" }, { stage: "encoding" }, { stage: "saving" }]) {
    const p = progress(st, ready);
    assert.ok(p.text && p.pct >= far && p.pct < 100, JSON.stringify([st, p]));
    far = p.pct;
  }
  assert.deepEqual(progress({ stage: "sampling", at: 3, of: 8 }).text, "Drawing: step 3 of 8");
});
test("before the engine starts it says what the PC does", () => {
  assert.match(progress({ stage: "waiting" }, { model: "image", state: "switching", stage: "stopping" }).text, /Stopping the other model/);
  assert.match(progress({ stage: "waiting" }, { model: "coder", state: "waiting" }).text, /current answer/);
  for (const m of [null, chat, ready]) assert.deepEqual(progress({ stage: "waiting" }, m), { step: 1, text: "Waiting for the PC to start…", pct: null });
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
