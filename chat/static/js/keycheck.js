// The passkey check on the settings page (chat/ENCRYPTION.md, step 1): can this passkey make an encryption key, and is it
// the same key on every device? Human-owned. Nothing is sent to the server and nothing is stored: the page shows two short
// codes to compare by eye. Its salt is only for this check, so the codes say nothing about a real key.
const $ = (id) => document.getElementById(id);
const enc = new TextEncoder();
const SALT = enc.encode("dewdrop/passkey-check/v1");

/** "123 456" from a label and secret bytes (HKDF, so the bytes can't be worked out from it). */
export async function shortCode(bytes, label) {
  const key = await crypto.subtle.importKey("raw", bytes, "HKDF", false, ["deriveBits"]);
  const bits = await crypto.subtle.deriveBits({ name: "HKDF", hash: "SHA-256", salt: SALT, info: enc.encode(label) }, key, 32);
  const n = String(new DataView(bits).getUint32(0) % 1000000).padStart(6, "0");
  return `${n.slice(0, 3)} ${n.slice(3)}`;
}

/** Lock and open a made-up sentence with a key made from `bytes`; true when it comes back the same. */
export async function roundTrip(bytes) {
  const base = await crypto.subtle.importKey("raw", bytes, "HKDF", false, ["deriveKey"]);
  const key = await crypto.subtle.deriveKey({ name: "HKDF", hash: "SHA-256", salt: SALT, info: enc.encode("round trip") }, base,
    { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
  const iv = crypto.getRandomValues(new Uint8Array(12)), text = "a made-up sentence";
  const locked = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, enc.encode(text));
  return new TextDecoder().decode(await crypto.subtle.decrypt({ name: "AES-GCM", iv }, key, locked)) === text;
}

/** Ask for the passkey once. Resolves to {ok, key, passkey} or {ok: false} when it can't make a key. */
export async function check() {
  const cred = await navigator.credentials.get({ publicKey: { challenge: crypto.getRandomValues(new Uint8Array(32)),
    allowCredentials: [], userVerification: "required", extensions: { prf: { eval: { first: SALT } } } } });
  const secret = cred.getClientExtensionResults().prf?.results?.first;
  if (!secret || secret.byteLength < 32 || !(await roundTrip(secret))) return { ok: false };
  return { ok: true, key: await shortCode(secret, "key"), passkey: await shortCode(cred.rawId, "passkey") };
}

const button = $("keycheck");
if (button) {
  const msg = $("keycheck-msg"), out = $("keycheck-out");
  if (!window.PublicKeyCredential || !window.crypto?.subtle) {
    button.hidden = true;
    msg.textContent = "This browser does not support passkeys.";
  }
  button.addEventListener("click", async () => {
    button.disabled = true;
    out.hidden = true;
    msg.textContent = "";
    try {
      const r = await check();
      if (r.ok) {
        $("keycheck-key").textContent = r.key;
        $("keycheck-passkey").textContent = r.passkey;
        out.hidden = false;
        msg.textContent = "This passkey can make a key here. Now do the same on your other device and compare both codes.";
      } else msg.textContent = "This passkey signed you in, but it can't make a key on this device.";
    } catch (e) {
      msg.textContent = e?.name === "NotAllowedError" ? "No passkey was used." : `The check did not work (${e?.name || "error"}).`;
    } finally { button.disabled = false; }
  });
}
