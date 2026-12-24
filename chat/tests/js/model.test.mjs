// The Uncensored profile's loading bar (SPEC §19). Run: node --test chat/tests/js/model.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { percent, label } from "../../static/js/model.js";

const sw = (elapsed_s, extra = {}) => ({ model: "uncensored", state: "switching", stage: "loading", elapsed_s, expected_s: 40, detail: "", ...extra });

test("the bar only grows and never claims to be done early", () => {
  const seen = [0, 10, 40, 60, 400].map((s) => percent(sw(s)));
  assert.deepEqual(seen, [...seen].sort((a, b) => a - b));
  assert.equal(seen[0], 0);
  assert.equal(seen[2], 90);
  assert.ok(seen[4] <= 99);
  assert.equal(percent({ ...sw(0), state: "ready" }), 100);
  assert.equal(percent({ ...sw(5), expected_s: 0 }), 0);
});

test("labels", () => {
  assert.match(label(sw(10)), /about 30 s left/);
  assert.match(label(sw(50)), /almost there/);
  assert.match(label(sw(1, { stage: "stopping" })), /Stopping/);
  assert.match(label(sw(1, { model: "coder" })), /normal model is coming back/);
  assert.equal(label({ model: "uncensored", state: "ready" }), "");
  assert.match(label({ model: "coder", state: "ready" }), /not loaded/);
  assert.equal(label({ model: "coder", state: "blocked", detail: "An agent job" }), "An agent job");
});
