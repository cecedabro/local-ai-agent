// The sealed channel (chat/ENCRYPTION.md, "On the way"; the other side is coder/channel.py). Human-owned (security code). A classic script, the first of every
// page: from here on fetch() sends everything for /api encrypted to Dewdrop's own server, inside HTTPS. Cloudflare in between sees /api/sealed and noise.
// Nothing else in the app has to know. The server refuses /api without it, so a call that slips past here fails instead of leaking its answer.
(function () {
  "use strict";
  var plain = globalThis.fetch.bind(globalThis), OPEN = "/api/channel", SEALED = "/api/sealed", PLAIN = [OPEN, SEALED, "/api/enter"], STEP = 256;
  var enc = new TextEncoder(), dec = new TextDecoder(), H = { "X-Coder": "1" }, now = null;             // now: a promise of the channel of this page
  var b64 = function (buf) {                                           // in pieces: too many arguments at once is an error, on an iPhone first
    var bytes = new Uint8Array(buf), out = "";
    for (var i = 0; i < bytes.length; i += 8192) out += String.fromCharCode.apply(null, bytes.subarray(i, i + 8192));
    return btoa(out);
  };
  var unb64 = function (s) { return Uint8Array.from(atob(s), function (c) { return c.charCodeAt(0); }); };
  var aad = function (way, id) { return enc.encode(JSON.stringify(["dewdrop/v1", "channel", way, id])); };
  function nonce(n, frame) { var v = new DataView(new ArrayBuffer(12)); v.setUint32(0, frame); v.setBigUint64(4, BigInt(n)); return new Uint8Array(v.buffer); }

  async function make() {
    if (!globalThis.crypto || !crypto.subtle) throw new TypeError("Dewdrop needs an encrypted (https) address.");
    var curve = { name: "ECDH", namedCurve: "P-256" }, mine = await crypto.subtle.generateKey(curve, false, ["deriveBits"]);
    var r = await plain(OPEN, { method: "POST", headers: { "Content-Type": "application/json", "X-Coder": "1" },
      body: JSON.stringify({ key: b64(await crypto.subtle.exportKey("raw", mine.publicKey)) }) });
    if (!r.ok) return { refused: r };                                             // the locked page, for a device that is no longer let in
    var got = await r.json(), theirs = await crypto.subtle.importKey("raw", unb64(got.key), curve, false, []);
    var base = await crypto.subtle.importKey("raw", await crypto.subtle.deriveBits({ name: "ECDH", public: theirs }, mine.privateKey, 256), "HKDF", false, ["deriveKey"]);
    var key = function (way, use) {
      return crypto.subtle.deriveKey({ name: "HKDF", hash: "SHA-256", salt: enc.encode("dewdrop/v1"), info: enc.encode("channel " + way + " " + got.id) }, base,
        { name: "AES-GCM", length: 256 }, false, [use]);
    };
    return { id: got.id, n: 0, up: await key("up", "encrypt"), down: await key("down", "decrypt") };
  }
  function channel() {
    if (!now) {
      var mine = now = make();
      mine.then(function (c) { if (c.refused && now === mine) now = null; }, function () { if (now === mine) now = null; });
    }
    return now;
  }

  function pack(head, body) {
    var h = enc.encode(JSON.stringify(head)), size = 8 + h.length + body.byteLength, out = new Uint8Array(Math.ceil(size / STEP) * STEP), v = new DataView(out.buffer);
    v.setUint32(0, h.length);
    v.setUint32(4, body.byteLength);
    out.set(h, 8);
    out.set(new Uint8Array(body), 8 + h.length);
    return out;
  }

  /** The frames of an answer, one per call: {kind, data}. Throws when one is missing, changed, or not ours. */
  function frames(c, n, reader) {
    var have = new Uint8Array(0), i = 0;
    async function need(size) {
      var parts = [have], total = have.length;
      while (total < size) {
        var got = await reader.read();
        if (got.done) throw new TypeError("The answer was cut off on the way.");
        parts.push(got.value);
        total += got.value.length;
      }
      if (parts.length > 1) { have = new Uint8Array(total); var at = 0; parts.forEach(function (p) { have.set(p, at); at += p.length; }); }
    }
    return async function () {
      await need(4);
      var size = new DataView(have.buffer, have.byteOffset, 4).getUint32(0);
      await need(4 + size);
      var box = have.subarray(4, 4 + size);
      have = have.subarray(4 + size);
      var text = new Uint8Array(await crypto.subtle.decrypt({ name: "AES-GCM", iv: nonce(n, i++), additionalData: aad("down", c.id) }, c.down, box));
      return { kind: text[0], data: text.subarray(5, 5 + new DataView(text.buffer).getUint32(1)) };
    };
  }

  async function sealed(req, path) {
    var body = await req.arrayBuffer(), headers = {};
    req.headers.forEach(function (v, k) { headers[k] = v; });
    for (var again = 0; ; again++) {
      var used = channel(), c = await used;
      if (c.refused) return c.refused.clone();
      var n = c.n++, number = nonce(n, 0);
      var box = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv: number, additionalData: aad("up", c.id) }, c.up, pack({ m: req.method, p: path, h: headers }, body)));
      var out = new Uint8Array(8 + box.length);
      out.set(number.subarray(4));
      out.set(box, 8);
      var r = await plain(SEALED, { method: "POST", headers: Object.assign({ "Content-Type": "application/octet-stream", "X-Channel": c.id }, H), body: out, signal: req.signal });
      if (r.status === 409 && !again) { if (now === used) now = null; continue; }         // the server started again, or forgot us: nothing was done, so ask again
      if (r.status !== 200) return r;
      var reader = r.body.getReader(), next = frames(c, n, reader), first = await next(), head = JSON.parse(dec.decode(first.data));
      if (first.kind !== 0) throw new TypeError("The answer is not in order.");
      var none = head.status === 204 || head.status === 205 || head.status === 304;
      if (none) { reader.cancel().catch(function () {}); return new Response(null, head); }
      return new Response(new ReadableStream({
        pull: async function (to) {
          try {
            var f = await next();
            if (f.kind === 2) { to.close(); reader.cancel().catch(function () {}); } else if (f.data.length) to.enqueue(f.data.slice()); else return this.pull(to);
          } catch (e) { to.error(e); }
        },
        cancel: function (why) { return reader.cancel(why); },
      }), head);
    }
  }

  globalThis.fetch = function (input, opts) {
    var req, url;
    try { req = new Request(input, opts); url = new URL(req.url); } catch (e) { return Promise.reject(e); }
    if (url.origin !== location.origin || url.pathname.indexOf("/api/") !== 0 || PLAIN.indexOf(url.pathname) >= 0) return plain(input, opts);
    return sealed(req, url.pathname + url.search);
  };

  if (typeof document === "undefined") return;
  /** A link to a file (<a href="/api/…">): fetched through the channel, then saved. Always as a plain file, so a web page in it is never opened here. */
  document.addEventListener("click", async function (e) {
    var a = e.target.closest && e.target.closest('a[href^="/api/"]');
    if (!a || e.defaultPrevented) return;
    e.preventDefault();
    try {
      var r = await fetch(a.getAttribute("href"), { headers: H });
      if (r.status === 423) { location.replace("/unlock"); return; }
      if (!r.ok) throw new Error("That file can't be downloaded.");
      var said = /filename\*=UTF-8''([^;]+)/i.exec(r.headers.get("content-disposition") || ""), short = /filename="([^"]*)"/i.exec(r.headers.get("content-disposition") || "");
      var link = document.createElement("a");
      link.href = URL.createObjectURL(new Blob([await r.arrayBuffer()], { type: "application/octet-stream" }));
      link.download = (said && decodeURIComponent(said[1])) || (short && short[1]) || a.getAttribute("download") || "file";
      link.click();
      setTimeout(function () { URL.revokeObjectURL(link.href); }, 60000);
    } catch (err) { alert(err.message); }
  });
})();
