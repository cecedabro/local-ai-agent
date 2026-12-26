// The browser's side of the sealed channel (static/js/tunnel.js) against a small server that speaks the same. Human-owned. Run: node --test chat/tests/js/tunnel.test.mjs
import assert from "node:assert/strict";
import test from "node:test";

const { subtle } = globalThis.crypto, enc = new TextEncoder(), dec = new TextDecoder();
const curve = { name: "ECDH", namedCurve: "P-256" }, b64 = (b) => Buffer.from(b).toString("base64");
const channels = new Map(), seen = [];
let forget = false, cut = false, mix = false, made = 0;

async function server(url, opts) {
  const path = new URL(url, "https://dewdrop.test").pathname;
  seen.push({ path, body: opts.body });
  if (path === "/api/channel") {
    const mine = await subtle.generateKey(curve, false, ["deriveBits"]), id = `id${++made}`;
    const theirs = await subtle.importKey("raw", Buffer.from(JSON.parse(opts.body).key, "base64"), curve, false, []);
    const base = await subtle.importKey("raw", await subtle.deriveBits({ name: "ECDH", public: theirs }, mine.privateKey, 256), "HKDF", false, ["deriveKey"]);
    const key = (way, use) => subtle.deriveKey({ name: "HKDF", hash: "SHA-256", salt: enc.encode("dewdrop/v1"), info: enc.encode(`channel ${way} ${id}`) }, base, { name: "AES-GCM", length: 256 }, false, [use]);
    channels.set(id, { up: await key("up", "decrypt"), down: await key("down", "encrypt") });
    return Response.json({ id, key: b64(await subtle.exportKey("raw", mine.publicKey)) });
  }
  if (path !== "/api/sealed") return new Response("plain");
  const id = opts.headers["X-Channel"], ch = channels.get(id);
  if (forget || !ch) { forget = false; channels.clear(); return Response.json({ error: "channel" }, { status: 409 }); }
  const raw = opts.body, iv = new Uint8Array(12);
  iv.set(raw.subarray(0, 8), 4);
  const text = new Uint8Array(await subtle.decrypt({ name: "AES-GCM", iv, additionalData: enc.encode(JSON.stringify(["dewdrop/v1", "channel", "up", id])) }, ch.up, raw.subarray(8)));
  const v = new DataView(text.buffer), a = v.getUint32(0), b = v.getUint32(4), head = JSON.parse(dec.decode(text.subarray(8, 8 + a))), body = dec.decode(text.subarray(8 + a, 8 + a + b));
  assert.equal(text.length % 256, 0);
  let i = 0;
  const frame = async (kind, data) => {
    const p = new Uint8Array(Math.ceil((5 + data.length) / 256) * 256), n = iv.slice();
    p[0] = kind; new DataView(p.buffer).setUint32(1, data.length); p.set(data, 5);
    new DataView(n.buffer).setUint32(0, i++);
    const box = new Uint8Array(await subtle.encrypt({ name: "AES-GCM", iv: n, additionalData: enc.encode(JSON.stringify(["dewdrop/v1", "channel", "down", id])) }, ch.down, p));
    const out = new Uint8Array(4 + box.length); new DataView(out.buffer).setUint32(0, box.length); out.set(box, 4); return out;
  };
  const none = head.p === "/api/nothing";
  const parts = [await frame(0, enc.encode(JSON.stringify({ status: none ? 204 : 201, headers: [["x-frame", "7"], ["content-type", "text/plain"]] }))),
    await frame(1, enc.encode(`${head.m} ${head.p} `)), await frame(1, enc.encode(body)), await frame(2, new Uint8Array(0))];
  if (cut) parts.pop();
  if (mix) [parts[1], parts[2]] = [parts[2], parts[1]];
  const all = Buffer.concat(parts);                               // arrives in pieces that have nothing to do with the frames
  return new Response(new ReadableStream({ start(c) { for (let at = 0; at < all.length; at += 100) c.enqueue(new Uint8Array(all.subarray(at, at + 100))); c.close(); } }));
}

globalThis.location = { origin: "https://dewdrop.test", href: "https://dewdrop.test/" };
const NodeRequest = globalThis.Request;                            // a browser knows its own address, node doesn't
globalThis.Request = class extends NodeRequest { constructor(u, o) { super(typeof u === "string" ? new URL(u, location.origin) : u, o); } };
globalThis.fetch = server;
await import("../../static/js/tunnel.js");

test("a call goes in sealed and comes back as a normal Response", async () => {
  const r = await fetch("/api/chats/7?x=1", { method: "POST", headers: { "X-Coder": "1" }, body: "zeepaardjekaas" });
  assert.equal(r.status, 201);
  assert.equal(r.headers.get("X-Frame"), "7");
  assert.equal(await r.text(), "POST /api/chats/7?x=1 zeepaardjekaas");
  assert.deepEqual(seen.map((s) => s.path), ["/api/channel", "/api/sealed"]);
  assert.ok(!Buffer.from(seen[1].body).includes("zeepaardje") && !Buffer.from(seen[1].body).includes("chats"));
});
test("many at once share one channel, and none has the number of another", async () => {
  seen.length = 0;
  const all = await Promise.all(Array.from({ length: 20 }, (_, i) => fetch(`/api/x/${i}`).then((r) => r.text())));
  assert.deepEqual(all, Array.from({ length: 20 }, (_, i) => `GET /api/x/${i} `));
  assert.equal(new Set(seen.map((s) => Buffer.from(s.body.subarray(0, 8)).toString("hex"))).size, 20);
});
test("the server forgot the channel: a new one, and the same question again", async () => {
  forget = true;
  const was = made;
  assert.equal(await (await fetch("/api/again", { method: "POST", body: "b" })).text(), "POST /api/again b");
  assert.equal(made, was + 1);
});
test("an answer that was cut off or shuffled is an error, not a short answer", async () => {
  cut = true;
  await assert.rejects(async () => (await fetch("/api/cut")).text(), /cut off/);
  cut = false; mix = true;
  await assert.rejects(async () => (await fetch("/api/mixed")).text());
  mix = false;
});
test("no body for 204, a form keeps its file, and other addresses are left alone", async () => {
  assert.equal((await fetch("/api/nothing", { method: "DELETE" })).status, 204);
  const f = new FormData();
  f.append("file", new Blob(["zeepaardjekaas"]), "a.txt");
  assert.match(await (await fetch("/api/files", { method: "POST", body: f })).text(), /filename="a.txt"[\s\S]*zeepaardjekaas/);
  seen.length = 0;
  for (const u of ["/static/x.js", "/api/enter", "https://elsewhere.test/api/x"]) await fetch(u, { method: "POST", body: "x" });
  assert.deepEqual(seen.map((s) => s.path), ["/static/x.js", "/api/enter", "/api/x"]);
});
