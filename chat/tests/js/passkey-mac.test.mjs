// Firefox on a Mac must hand passkeys to macOS (Touch ID) and not to its own security key window.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const JS = new URL("../../static/js/", import.meta.url);
const FIREFOX = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:162.0) Gecko/20100101 Firefox/162.0";
const SAFARI = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Safari/605.1.15";

async function asked(userAgent) {
  let seen;
  const opts = { challenge: "AAAA", user: { id: "AAAA" }, authenticatorSelection: { residentKey: "required", userVerification: "required" } };
  const window = { PublicKeyCredential: class {} };
  const navigator = { userAgent, credentials: { get() {}, create: async (o) => { seen = o.publicKey; throw new Error("stop"); } } };
  vm.runInNewContext(readFileSync(new URL("webauthn.js", JS), "utf8"), { window, navigator, atob, btoa, TextEncoder,
    PublicKeyCredential: window.PublicKeyCredential, document: { addEventListener() {} }, fetch: async () => ({ json: async () => opts }) });
  await window.dewdropPasskeys.addPasskey("Mac").catch(() => {});
  return seen;
}

test("a new passkey in Firefox on a Mac is one of the Mac itself", async () => {
  const o = await asked(FIREFOX);
  assert.equal(o.authenticatorSelection.authenticatorAttachment, "platform");
  assert.equal(o.authenticatorSelection.residentKey, "required");
  assert.ok(o.extensions.prf);
});
test("other browsers may still use every kind of passkey", async () => {
  assert.equal((await asked(SAFARI)).authenticatorSelection.authenticatorAttachment, undefined);
});
test("unlocking says a known passkey can be in the device itself", () => {
  const s = readFileSync(new URL("lock.js", JS), "utf8");
  assert.match(s, /ANYWHERE = \["internal", "hybrid"/);
  assert.match(s, /type: "public-key", id: unb64u\(id\), transports: ANYWHERE/);
});
