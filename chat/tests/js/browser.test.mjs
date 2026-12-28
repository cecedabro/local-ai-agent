import assert from "node:assert/strict";
import { test } from "node:test";
import { Line, pageSize, place, shownAddress } from "../../static/js/browser.js";

test("the address bar shows words or a short address", () => {
  assert.equal(shownAddress({ query: "red cars", url: "https://search.dewdrop/?q=red+cars" }), "red cars");
  assert.equal(shownAddress({ url: "https://www.nos.nl/" }), "nos.nl");
  assert.equal(shownAddress(null), "");
});
test("a point of the page and the room it is shown in", () => {
  assert.deepEqual(place({ width: 500, height: 400 }, { width: 1000, height: 500 }), { scale: 0.5, left: 0 });
  assert.deepEqual(place({ width: 500, height: 200 }, { width: 1000, height: 500 }), { scale: 0.4, left: 50 });
  assert.deepEqual(pageSize({ width: 672, height: 700 }), { width: 960, height: 1000 });
  assert.deepEqual(pageSize({ width: 390, height: 650 }), { width: 390, height: 650 });
});
test("only a line that stays slow gets smaller pictures", () => {
  const line = new Line();
  line.took(5000, 900); line.took(100000, 500); line.took(100000, 20);
  assert.equal(line.slow, false);
  for (let i = 0; i < 4; i++) line.took(100000, 500);
  assert.equal(line.slow, true);
  for (let i = 0; i < 2; i++) line.took(100000, 20);
  assert.equal(line.slow, true, "it doesn't jump back at once");
  for (let i = 0; i < 3; i++) line.took(100000, 20);
  assert.equal(line.slow, false);
});
