// The Uncensored profile's loading bar (SPEC §19). Run: node --test chat/tests/js/model.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { Glide, label, numbers, percent, secondsLeft } from "../../static/js/model.js";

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

test("real progress goes before the estimate", () => {
  assert.equal(percent(sw(39, { progress: 0.4 })), 40);
  assert.equal(percent(sw(5, { progress: 1 })), 99);                 // only "ready" is 100
  assert.equal(percent(sw(20, { progress: null })), 45);             // an older PC service: the estimate
  const st = sw(20, { progress: 0.4, mb: 6349, total_mb: 22118 });
  assert.equal(secondsLeft(st), 30);
  assert.equal(numbers(st, 40.123, 6349, 29.6), "40.1% · 6.2 of 21.6 GB · about 30 s left");
  assert.equal(numbers({ ...st, total_mb: null }, 45, 6349, 0), "45.0% · 6.2 GB · almost there");
  assert.equal(numbers(sw(38, { progress: 0.85, stage: "starting" }), 85, 22118, 5), "85.0%");
  assert.equal(numbers({ ...st, model: "coder" }, 40, 1, 1), "");
  assert.match(label(sw(38, { progress: 0.85, stage: "starting" })), /starting it up/);
});

test("labels", () => {
  assert.match(label(sw(10)), /Loading the uncensored model/);
  assert.equal(percent(sw(9, { stage: "stopping" })), 2);             // nothing is loaded yet, so no big jump
  assert.match(label(sw(1, { stage: "stopping" })), /Stopping/);
  assert.match(label(sw(1, { model: "coder" })), /normal model is coming back/);
  assert.equal(label({ model: "uncensored", state: "ready" }), "");
  assert.match(label({ model: "coder", state: "ready" }), /not loaded/);
  assert.equal(label({ model: "coder", state: "blocked", detail: "An agent job" }), "An agent job");
});

test("the number glides: every step is small, it never goes back, and it follows the speed of the load", () => {
  const g = new Glide(), seen = [];
  const told = [[0, 0], [1, 5], [2, 10], [3, 12], [4, 22], [5, 32], [6, 42], [7, 42], [8, 42], [9, 60], [10, 75]];
  for (let i = 0; i <= 600; i++) {
    const t = i / 60;
    const news = told.find(([at]) => at * 60 === i);
    if (news) g.heard(news[1], t, 99);
    seen.push(g.step(t, 1 / 60));
  }
  for (let i = 1; i < seen.length; i++) {
    assert.ok(seen[i] >= seen[i - 1], "back");
    assert.ok(seen[i] - seen[i - 1] < 0.6, `a jump of ${seen[i] - seen[i - 1]} at ${i / 60} s`);
  }
  for (let i = 120; i < seen.length; i++) assert.ok(seen[i] > seen[i - 1], `still at ${i / 60} s`);
  assert.ok(Math.abs(seen[180] - 12) < 7 && Math.abs(seen[360] - 42) < 9 && Math.abs(seen[600] - 75) < 18, `${seen[180]} ${seen[360]} ${seen[600]}`);
  assert.ok(seen[360] - seen[300] > seen[180] - seen[120], "faster when the load is faster");
});

test("without news it slows down and never passes the end", () => {
  const g = new Glide();
  g.heard(80, 0, 99); g.heard(90, 1, 99);
  let last = 0;
  for (let i = 1; i < 6000; i++) last = g.step(1 + i / 60, 1 / 60);
  assert.ok(last <= 99 && last > 90);
});
