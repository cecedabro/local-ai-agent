// The passkey lock in the browser (chat/ENCRYPTION.md). Human-owned (security code).
//   device part  32 random bytes made here. The server only stores it encrypted, once per passkey and once for the recovery code.
//   box          the device part encrypted with a key that only the passkey (WebAuthn PRF) or the recovery code can make.
//   parcel       the device part encrypted to the server's key of this moment: unlocking hands it over, Cloudflare can't read it.
// What a passkey makes, and the recovery code, never leave this page.
import { sure } from "./dialog.js";
const enc = new TextEncoder();
const SALT = enc.encode("dewdrop/v1");
const PRF = { eval: { first: enc.encode("dewdrop/passkey-lock/v1") } };
const ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";                      // no I, L, O or U: easy to copy by hand
const JSON_HEAD = { "Content-Type": "application/json", "X-Coder": "1" };

/** In pieces: one call with every byte of a photo as an argument is "Maximum call stack size exceeded", on an iPhone already from 65 thousand. */
export const b64 = (buf) => {
  const bytes = new Uint8Array(buf);
  let out = "";
  for (let i = 0; i < bytes.length; i += 8192) out += String.fromCharCode(...bytes.subarray(i, i + 8192));
  return btoa(out);
};
const unb64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
const b64u = (buf) => b64(buf).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const unb64u = (s) => unb64(s.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((s.length + 3) % 4));
const random = (n) => crypto.getRandomValues(new Uint8Array(n));
const join = (...parts) => {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.byteLength, 0));
  let at = 0;
  for (const p of parts) { out.set(new Uint8Array(p), at); at += p.byteLength; }
  return out;
};
/** The same bytes as vault.py's _aad: JSON without spaces. */
const aad = (...parts) => enc.encode(JSON.stringify(["dewdrop/v1", ...parts]));

async function aesKey(secret, info) {
  const base = await crypto.subtle.importKey("raw", secret, "HKDF", false, ["deriveKey"]);
  return crypto.subtle.deriveKey({ name: "HKDF", hash: "SHA-256", salt: SALT, info: enc.encode(info) }, base,
    { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
}

export async function makeBox(secret, kind, username, part) {
  const iv = random(12);
  return b64(join(iv, await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: aad("box", kind, username) }, await aesKey(secret, `box ${kind}`), part)));
}
/** The device part, or null when this secret does not open the box. */
export async function openBox(secret, kind, username, box) {
  const raw = unb64(box);
  try {
    return new Uint8Array(await crypto.subtle.decrypt({ name: "AES-GCM", iv: raw.slice(0, 12), additionalData: aad("box", kind, username) },
      await aesKey(secret, `box ${kind}`), raw.slice(12)));
  } catch { return null; }
}

/** Bytes encrypted to the server's key of this moment. label: what they are, as in vault.py's Courier. */
export async function parcel(part, info, label = "device part") {
  const curve = { name: "ECDH", namedCurve: "P-256" };
  const theirs = await crypto.subtle.importKey("raw", unb64(info.server_key), curve, false, []);
  const mine = await crypto.subtle.generateKey(curve, false, ["deriveBits"]);
  const shared = await crypto.subtle.deriveBits({ name: "ECDH", public: theirs }, mine.privateKey, 256);
  const iv = random(12);
  const box = await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: aad(label, info.username) },
    await aesKey(shared, `${label} to server`), part);
  return b64(join(await crypto.subtle.exportKey("raw", mine.publicKey), iv, box));
}

/** 20 random bytes as "XXXX-XXXX-…" (8 groups). */
export function codeText(bytes) {
  let bits = 0, n = 0, out = "";
  for (const b of bytes) {
    bits = (bits << 8) | b; n += 8;
    while (n >= 5) { n -= 5; out += ALPHABET[(bits >> n) & 31]; }
    bits &= (1 << n) - 1;
  }
  return out.match(/.{4}/g).join("-");
}
/** The bytes of a typed code, or null. Small letters, spaces, and O for 0 or I and L for 1 are fine. */
export function codeBytes(text) {
  const t = String(text).toUpperCase().replace(/[\s-]/g, "").replace(/O/g, "0").replace(/[IL]/g, "1");
  if (t.length !== 32 || [...t].some((c) => !ALPHABET.includes(c))) return null;
  const out = [];
  let bits = 0, n = 0;
  for (const c of t) {
    bits = (bits << 5) | ALPHABET.indexOf(c); n += 5;
    if (n >= 8) { n -= 8; out.push((bits >> n) & 255); bits &= (1 << n) - 1; }
  }
  return new Uint8Array(out);
}

export const lockInfo = async () => {
  const r = await fetch("/api/lock", { headers: { "X-Coder": "1" } });
  if (r.status === 401) { location.href = "/login"; throw new Error("signed out"); }
  return r.json();
};
async function post(action, body) {
  const r = await fetch(`/api/lock/${action}`, { method: "POST", headers: JSON_HEAD, body: JSON.stringify(body) });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || "That did not work.");
}

// Where a passkey may be. Without this, Firefox on a Mac takes a known passkey for a security key and shows its own
// window instead of Touch ID. All kinds are listed, so a real security key keeps working.
const ANYWHERE = ["internal", "hybrid", "usb", "nfc", "ble"];
/** Face ID, Touch ID or a security key: {credential, secret}. Says so when the passkey can't make a key. */
async function askPasskey(only = []) {
  const cred = await navigator.credentials.get({ publicKey: { challenge: random(32), userVerification: "required",
    allowCredentials: only.map((id) => ({ type: "public-key", id: unb64u(id), transports: ANYWHERE })), extensions: { prf: PRF } } });
  const secret = cred.getClientExtensionResults().prf?.results?.first;
  if (!secret) throw new Error("This passkey can't make a key on this device. Use your recovery code, or another passkey.");
  return { credential: b64u(cred.rawId), secret };
}
async function partFromPasskey(info, { credential, secret }) {
  for (const l of info.locks.filter((x) => x.kind === "passkey" && x.credential === credential)) {
    const part = await openBox(secret, "passkey", info.username, l.box);
    if (part) return part;
  }
  throw new Error("This passkey does not open your chats on this device. Use your recovery code.");
}
async function partFromCode(info, text) {
  const secret = codeBytes(text), l = info.locks.find((x) => x.kind === "recovery");
  const part = secret && l && await openBox(secret, "recovery", info.username, l.box);
  if (!part) throw new Error("That recovery code is not right.");
  return part;
}
/** The device part, from the passkey, or from the recovery code when one is typed. */
async function getPart(info, code) {
  if (code) return partFromCode(info, code);
  return partFromPasskey(info, await askPasskey([...new Set(info.locks.filter((l) => l.kind === "passkey").map((l) => l.credential))]));
}
const said = (e) => (e?.name === "NotAllowedError" ? "No passkey was used." : e?.message || "That did not work.");

/** Right after signing in with a passkey: unlock with the same Face ID. Quietly does nothing when that is not possible. */
export async function unlockAfterSignIn(credential, secret) {
  try {
    const info = await lockInfo();
    if (info.on && secret) await post("open", { main: await parcel(await partFromPasskey(info, { credential, secret }), info) });
  } catch { /* the unlock page asks again */ }
}

/** On a page with chats: go to the unlock page once the server has locked this session. */
export function watchLock() {
  let timer = 0;
  const look = async () => {
    try {
      const info = await lockInfo();
      if (!info.on) return false;
      if (!info.unlocked) location.replace("/unlock");
    } catch { /* offline: try again later */ }
    return true;
  };
  look().then((on) => {
    if (!on) return;
    timer = setInterval(look, 60000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) look(); });
  });
  return () => clearInterval(timer);
}

const $ = (id) => document.getElementById(id);

function unlockPage() {
  const msg = $("unlock-msg"), go = async (code) => {
    msg.textContent = "";
    try {
      const info = await lockInfo();
      if (info.on && !info.unlocked) await post("open", { main: await parcel(await getPart(info, code), info) });
      location.replace("/");
    } catch (e) { msg.textContent = said(e); }
  };
  $("unlock-passkey").addEventListener("click", () => go());
  $("unlock-form").addEventListener("submit", (e) => { e.preventDefault(); if ($("unlock-code").value.trim()) go($("unlock-code").value); });
  $("unlock-out").addEventListener("click", async () => {
    await fetch("/api/logout", { method: "POST", headers: { "X-Coder": "1" } });
    location.href = "/login";
  });
}

function settingsCard() {
  const msg = $("lock-msg"), step = $("lock-step"), form = $("lock-form"), buttons = ["lock-on", "lock-add", "lock-code", "lock-off"].map($);
  let info = null, finish = null;
  const draw = async () => {
    info = await lockInfo();
    $("lock").hidden = !info.available;
    $("lock-is-on").hidden = !info.on;
    $("lock-is-off").hidden = info.on;
  };
  /** Show a new recovery code and wait until it is typed back; then `done(box of the device part)`. */
  const withNewCode = (part, done) => {
    const secret = random(20), text = codeText(secret);
    $("lock-new-code").textContent = text;
    $("lock-typed").value = "";
    step.hidden = false;
    buttons.forEach((b) => (b.hidden = true));
    finish = async () => {
      const typed = codeBytes($("lock-typed").value);
      if (!typed || codeText(typed) !== text) throw new Error("That is not the same code. Look again.");
      await done(await makeBox(secret, "recovery", info.username, part));
    };
  };
  const close = () => {
    finish = null;
    step.hidden = true;
    $("lock-new-code").textContent = $("lock-typed").value = "";
    buttons.forEach((b) => (b.hidden = false));
  };
  const act = (fn) => async (e) => {
    e?.preventDefault();
    msg.textContent = "";
    buttons.forEach((b) => (b.disabled = true));
    try { await draw(); await fn(); } catch (err) { msg.textContent = said(err); }
    buttons.forEach((b) => (b.disabled = false));
  };
  $("lock-on").addEventListener("click", act(async () => {
    const { credential, secret } = await askPasskey(), part = random(32);
    const box = await makeBox(secret, "passkey", info.username, part);
    withNewCode(part, async (recovery) => {
      await post("on", { main: await parcel(part, info), credential, box, recovery });
      msg.textContent = "Your chats are locked with your passkey now. Keep the recovery code safe.";
    });
  }));
  $("lock-code").addEventListener("click", act(async () => {
    const part = await getPart(info);
    withNewCode(part, async (box) => {
      await post("add", { main: await parcel(part, info), box });
      msg.textContent = "The new recovery code works. The old one no longer does.";
    });
  }));
  let opened = null;                                    // two clicks: Safari asks for one passkey per tap
  $("lock-add").addEventListener("click", act(async () => {
    if (!opened) {
      opened = await getPart(info, $("lock-with-code").value.trim());
      $("lock-add").textContent = "Now choose the new passkey";
      return;
    }
    const part = opened;
    opened = null;
    $("lock-add").textContent = "Add that passkey";
    const { credential, secret } = await askPasskey();
    await post("add", { main: await parcel(part, info), credential, box: await makeBox(secret, "passkey", info.username, part) });
    $("lock-with-code").value = "";
    msg.textContent = "That passkey can unlock your chats too.";
  }));
  $("lock-off").addEventListener("click", act(async () => {
    if (!await sure("Switch the passkey lock off?", "The server can then open your chats on its own again.", "Switch off")) return;
    await post("off", { main: await parcel(await getPart(info), info) });
    msg.textContent = "The passkey lock is off. Your chats are still encrypted with the server's key.";
    await draw();
  }));
  form.addEventListener("submit", act(async () => {
    if (!finish) return;
    await finish();
    close();
    await draw();
  }));
  $("lock-cancel").addEventListener("click", () => { close(); msg.textContent = "Nothing was changed."; });
  $("lock-copy").addEventListener("click", async () => {
    await navigator.clipboard.writeText($("lock-new-code").textContent);
    msg.textContent = "Copied. Paste it into your password manager.";
  });
  if (!window.PublicKeyCredential || !window.crypto?.subtle) { buttons.forEach((b) => (b.disabled = true)); msg.textContent = "This browser does not support passkeys."; }
  draw();
}

if (typeof document !== "undefined") {
  if ($("unlock-passkey")) unlockPage();
  if ($("lock")) settingsCard();
}
