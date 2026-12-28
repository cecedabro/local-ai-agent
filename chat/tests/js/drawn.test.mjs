// Pictures made in a chat (chat/SPEC.md §26). Human-owned. Run: node --test chat/tests/js/drawn.test.mjs
import assert from "node:assert/strict";
import test from "node:test";
import { coming, drawnHtml, making } from "../../static/js/drawn.js";
import { progress } from "../../static/js/images.js";

test("the bar of a job says what the Images page says", () => {
  const st = { stage: "sampling", step: 3, steps: 8, pct: 40, left_s: 5, count: 2, made: [7], pc: { gpu: 98 } };
  const p = progress(st, null);
  assert.deepEqual(making(st, null), { text: "Drawing: step 3 of 8 · 1 of 2 ready", pct: p.pct, left: p.left, pc: { gpu: 98 } });
  assert.equal(making({ stage: "waiting", count: 1 }, { model: "image", state: "switching", stage: "loading", progress: 0.5, pc: { gpu: 3 } }).pc.gpu, 3);
});
test("the bar of the chat model counts only its own load", () => {
  const on = coming({ model: "coder", state: "switching", stage: "loading", progress: 0.4, elapsed_s: 8, expected_s: 20 });
  assert.ok(on.pct > 0 && on.pct < 100 && on.text);
  for (const m of [{ model: "image", state: "ready" }, { model: "image", state: "switching", progress: 0.9 }]) {
    const c = coming(m);
    assert.equal(c.pct, null);
    assert.equal(c.line(0), "");
  }
});
test("texts can't become html, and a deleted picture says so", () => {
  const html = drawnHtml([{ id: 3, prompt: '<img src=x onerror="a()">', width: 1152, height: 896, by: "Z" }, { id: 4, gone: true }]);
  assert.ok(!html.includes("<img src=x") && !html.includes('"a()"') && html.includes("deleted") && html.includes('data-drawn="3"'));
  assert.equal(drawnHtml([]) + drawnHtml(undefined), "");
});
