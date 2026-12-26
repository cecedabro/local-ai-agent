// Bytes to base64 for a whole photo, not only for a key: too many arguments in one call is an error, on an iPhone first. Human-owned.
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { b64 } from "../../static/js/lock.js";

const JS = new URL("../../static/js/", import.meta.url);

test("b64 takes any size, and gives what everybody else gives", () => {
  for (const size of [0, 1, 2, 3, 8191, 8192, 8193, 65_537, 6_000_000]) {
    const bytes = Uint8Array.from({ length: size }, (_, i) => (i * 31) % 256);
    assert.equal(b64(bytes), Buffer.from(bytes).toString("base64"), `${size} bytes`);
    assert.equal(b64(bytes.buffer), Buffer.from(bytes).toString("base64"), `${size} bytes, as a buffer`);
  }
});

test("never more than a small piece at once", () => {
  const real = String.fromCharCode;
  let most = 0;
  String.fromCharCode = (...a) => { most = Math.max(most, a.length); return real(...a); };
  try { b64(new Uint8Array(1_000_000)); } finally { String.fromCharCode = real; }
  assert.ok(most <= 8192, `${most} arguments in one call`);
});

test("no script gives a whole buffer as arguments; webauthn.js may, for keys and signatures", () => {
  for (const name of readdirSync(JS).filter((n) => n.endsWith(".js") && n !== "webauthn.js"))
    assert.doesNotMatch(readFileSync(new URL(name, JS), "utf8"), /fromCharCode(\.apply\(null, |\(\.\.\.)new /, name);
});
