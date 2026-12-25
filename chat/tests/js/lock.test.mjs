import test from "node:test";
import assert from "node:assert/strict";
import { codeText, codeBytes, makeBox, openBox } from "../../static/js/lock.js";

test("a recovery code reads back, also typed carelessly", () => {
  for (let i = 0; i < 200; i++) {
    const b = crypto.getRandomValues(new Uint8Array(20)), t = codeText(b);
    assert.match(t, /^([0-9A-HJKMNP-TV-Z]{4}-){7}[0-9A-HJKMNP-TV-Z]{4}$/);
    assert.deepEqual(codeBytes(t), b);
    assert.deepEqual(codeBytes(" " + t.toLowerCase().replace(/-/g, " ").replace(/0/g, "o").replace(/1/g, "l")), b);
  }
  for (const bad of ["", "abc", "U".repeat(32), "0".repeat(31), "0".repeat(33)]) assert.equal(codeBytes(bad), null);
});

test("a box opens only with its own secret, kind and person", async () => {
  const r = (n) => crypto.getRandomValues(new Uint8Array(n)), secret = r(32), part = r(32);
  const box = await makeBox(secret, "passkey", "anna", part);
  assert.equal(Buffer.from(box, "base64").length, 60);
  assert.deepEqual(await openBox(secret, "passkey", "anna", box), part);
  assert.equal(await openBox(r(32), "passkey", "anna", box), null);
  assert.equal(await openBox(secret, "recovery", "anna", box), null);
  assert.equal(await openBox(secret, "passkey", "piet", box), null);
});
