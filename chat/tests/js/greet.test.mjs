// The greeting and the examples of an empty chat (chat/SPEC.md §9).
import test from "node:test";
import assert from "node:assert/strict";
import { examples, greeting, partOfDay } from "../../static/js/greet.js";

const at = (h, day = 22) => new Date(2026, 11, day, h, 30);          // 22 December 2026 is a Tuesday
const PROFILES = ["general", "uncensored", "evidence"];

test("the parts of the day meet without a gap", () => {
  assert.deepEqual([4, 5, 11, 12, 17, 18, 22, 23, 0].map((h) => partOfDay(at(h))),
    ["night", "morning", "morning", "afternoon", "afternoon", "evening", "evening", "night", "night"]);
});

test("every hour of a week: a whole greeting, never the same twice in a row, three new examples each time", () => {
  for (const p of PROFILES) {
    let last = "", old = [];
    for (let i = 0; i < 24 * 7 * 6; i++) {
      const when = at(i % 24, 21 + Math.floor(i / 24) % 7), hi = greeting(p, "sam", when), ex = examples(p, when);
      assert.ok(hi && !/[{}]|undefined/.test(hi), hi);
      assert.notEqual(hi, last);
      assert.equal(new Set(ex).size, 3);
      assert.ok(!ex.some((e) => old.includes(e)), "an example came back at once");
      last = hi; old = ex;
    }
  }
});

test("what belongs to one moment is not said at another", () => {
  const all = (h, day) => { const s = new Set(); for (let i = 0; i < 400; i++) { s.add(greeting("general", "sam", at(h, day))); examples("general", at(h, day)).forEach((e) => s.add(e)); } return [...s].join("\n"); };
  const morning = all(8), night = all(1), monday = all(8, 21), saturday = all(8, 26);
  assert.match(morning, /Good morning/); assert.doesNotMatch(morning, /evening|night owl|weekend|new week/i);
  assert.match(night, /night owl/); assert.doesNotMatch(night, /Good morning|breakfast/);
  assert.match(monday, /A new week/); assert.match(saturday, /Happy weekend/);
});

test("a name is only text: no pattern of replace() works in it", () => {
  for (let i = 0; i < 50; i++) assert.doesNotMatch(greeting("evidence", "$&", at(1)), /\{name\}/);
});

test("an unknown profile gets the normal ones", () => assert.equal(examples("new", at(9)).length, 3));
