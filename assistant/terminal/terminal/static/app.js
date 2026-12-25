import { openAssistant, closeAssistant, clearAssistant, askAbout } from "./ai.js";
import { openFiles, closeFiles, clearFiles } from "./files.js";

// The phone side of the terminal: passkey sign-in, xterm.js, the key row, and reconnecting.
const $ = (id) => document.getElementById(id);
const post = (path, body) =>
  fetch(path, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });

// ---------- passkeys
// Passkeys work with raw bytes, JSON with text. These two translate (base64url).
const toBuf = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
const toB64 = (b) =>
  btoa(String.fromCharCode(...new Uint8Array(b)))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");

// What the phone signed, in the shape the server expects.
function credentialJSON(c) {
  const r = c.response,
    out = { clientDataJSON: toB64(r.clientDataJSON) };
  for (const k of ["attestationObject", "authenticatorData", "signature", "userHandle"]) if (r[k]) out[k] = toB64(r[k]);
  return { id: c.id, rawId: toB64(c.rawId), type: c.type, response: out, clientExtensionResults: {} };
}

// The JSON of an answer, or an error with the reason the server gave.
async function answer(res) {
  if (res.ok) return res.json();
  let detail = "";
  try {
    detail = (await res.json()).detail;
  } catch {
    /* plain text */
  }
  throw new Error(typeof detail === "string" && detail ? detail : "the server refused (" + res.status + ")");
}

async function login() {
  const o = await answer(await post("/api/login/options"));
  const c = await navigator.credentials.get({ publicKey: { ...o, challenge: toBuf(o.challenge), allowCredentials: [] } });
  await answer(await post("/api/login/verify", { credential: credentialJSON(c) }));
}

function deviceName() {
  const ua = navigator.userAgent;
  return /iPhone/.test(ua)
    ? "iPhone"
    : /iPad/.test(ua)
      ? "iPad"
      : /Android/.test(ua)
        ? "Android"
        : /Mac/.test(ua)
          ? "Mac"
          : "Device";
}

// Makes a passkey on this device. It needs the one-time code from the server.
async function setUp(code) {
  const o = await answer(await post("/api/register/options", { code }));
  const c = await navigator.credentials.create({
    publicKey: {
      ...o,
      challenge: toBuf(o.challenge),
      user: { ...o.user, id: toBuf(o.user.id) },
      excludeCredentials: (o.excludeCredentials || []).map((e) => ({ ...e, id: toBuf(e.id) })),
    },
  });
  await answer(await post("/api/register/verify", { code, name: deviceName(), credential: credentialJSON(c) }));
}

// Back to the sign-in page, and everything readable is wiped.
function showSignIn(text = "") {
  $("app").hidden = true;
  $("copybox").hidden = true;
  $("signin").hidden = false;
  $("copytext").textContent = "";
  $("message").textContent = text;
  term.reset(); // nothing readable stays behind the sign-in page
  clearAssistant();
  clearFiles();
}

// Signs in with `work`, and says in plain words when that fails.
async function attempt(button, work) {
  button.disabled = true;
  $("message").textContent = "";
  try {
    await work();
    showTerminal();
  } catch (e) {
    $("message").textContent = e.name === "NotAllowedError" ? "Cancelled." : "That did not work: " + e.message;
  } finally {
    button.disabled = false;
  }
}
$("login").onclick = () => attempt($("login"), login);
$("show-setup").onclick = () => {
  $("setup").hidden = false;
  $("show-setup").hidden = true;
  $("code").focus();
};
$("setup").onsubmit = (ev) => {
  ev.preventDefault();
  attempt($("setup").querySelector("button"), async () => {
    await setUp($("code").value.trim());
    $("code").value = "";
    await login();
  });
};

// ---------- terminal
let size = 13;
try {
  size = Number(localStorage.getItem("size")) || 13;
} catch {
  /* private mode */
}
const term = new Terminal({
  fontSize: size,
  cursorBlink: true,
  scrollback: 0,
  macOptionIsMeta: true,
  fontFamily: 'ui-monospace, "SF Mono", Menlo, Consolas, monospace',
  theme: { background: "#0b0f0d", foreground: "#d5e0d8", cursor: "#7ee2a8", selectionBackground: "#2f5a45" },
});
const fit = new FitAddon.FitAddon();
term.loadAddon(fit);
let ws = null,
  opened = false,
  wanted = false,
  retry = 0,
  timer = 0;
const bytes = new TextEncoder();
const send = (text) => {
  if (ws && ws.readyState === 1) ws.send(bytes.encode(text));
};
const sendSize = () => {
  if (ws && ws.readyState === 1) ws.send(JSON.stringify({ cols: term.cols, rows: term.rows }));
};
const notice = (text) => {
  $("notice").textContent = text;
  $("notice").hidden = !text;
};

// The connection to the shell. When it breaks it comes back by itself, each time after a longer wait, up to 5 seconds.
// The codes 44xx are ours: locked, wrong address, too many terminals. After those it does not try again.
function connect() {
  clearTimeout(timer);
  if (!wanted || (ws && ws.readyState < 2)) return;
  const sock = (ws = new WebSocket(location.origin.replace(/^http/, "ws") + "/ws"));
  sock.binaryType = "arraybuffer";
  sock.onopen = () => {
    retry = 0;
    notice("");
    sendSize();
  };
  sock.onmessage = (m) => term.write(new Uint8Array(m.data));
  sock.onclose = (e) => {
    if (sock !== ws) return;
    if (e.code === 4401) {
      wanted = false;
      showSignIn("Locked after a while without typing. Your session is still running.");
      return;
    }
    if (e.code === 4403) {
      wanted = false;
      showSignIn("This address is not allowed.");
      return;
    }
    if (e.code === 4429) {
      wanted = false;
      notice("Too many open terminals");
      return;
    }
    if (!wanted) return;
    if (!document.hidden) {
      notice("Reconnecting...");
      timer = setTimeout(connect, Math.min(5000, 300 * 2 ** retry++));
    }
  };
}

function showTerminal() {
  $("signin").hidden = true;
  $("app").hidden = false;
  if (!opened) {
    term.open($("screen"));
    opened = true;
  }
  wanted = true;
  pick("terminal");
  connect();
}

// ---------- the tabs
// Shows one tab. The others stop asking the server for news.
function pick(name) {
  for (const n of ["terminal", "ai", "files", "live"]) {
    $(n).hidden = n !== name;
    $("tab-" + n).setAttribute("aria-selected", n === name);
  }
  layout();
  if (name === "ai" || name === "live") openAssistant({ locked, putInTerminal });
  else closeAssistant();
  if (name === "files")
    openFiles({
      locked,
      putInTerminal,
      askAbout: (text) => {
        pick("ai");
        askAbout(text);
      },
    });
  else closeFiles();
  if (name === "terminal") term.focus();
  else term.blur();
}
$("tab-terminal").onclick = () => pick("terminal");
$("tab-ai").onclick = () => pick("ai");
$("tab-files").onclick = () => pick("files");
$("tab-live").onclick = () => pick("live");
const locked = () => {
  wanted = false;
  if (ws) ws.close();
  showSignIn("Locked.");
};
// One line, without Enter: the owner reads it and presses Enter. paste() keeps the shell from running it by itself.
const putInTerminal = (command) => {
  pick("terminal");
  term.paste(command.replace(/[\x00-\x1f\x7f-\x9f]+/g, " ").trim());
};

document.addEventListener("visibilitychange", () => {
  if (!document.hidden && wanted) {
    retry = 0;
    connect();
  }
});
addEventListener("online", connect);

// keep the terminal exactly in the part of the page above the phone keyboard
function layout() {
  const v = window.visualViewport,
    root = document.documentElement.style;
  if (v) {
    root.setProperty("--vh", v.height + "px");
    root.setProperty("--top", v.offsetTop + "px");
    root.setProperty("--safe", innerHeight - v.height > 100 ? "0px" : "env(safe-area-inset-bottom)");
  }
  if (opened && !$("app").hidden && !$("terminal").hidden) fit.fit();
}
term.onResize(sendSize);
addEventListener("resize", layout);
if (window.visualViewport) {
  visualViewport.addEventListener("resize", layout);
  visualViewport.addEventListener("scroll", layout);
}

// ---------- keys
// The row of keys that a phone keyboard does not have. Ctrl stays on for one key.
let ctrl = false;
const setCtrl = (on) => {
  ctrl = on;
  $("ctrl").setAttribute("aria-pressed", on);
};
term.onData((d) => {
  if (ctrl && d.length === 1) {
    const c = d.toUpperCase().charCodeAt(0);
    if (d === " ") d = "\x00";
    else if (c >= 64 && c < 96) d = String.fromCharCode(c & 31);
  }
  if (ctrl) setCtrl(false);
  send(d);
});
term.onBinary((d) => {
  if (ws && ws.readyState === 1) ws.send(Uint8Array.from(d, (c) => c.charCodeAt(0)));
});

const KEYS = { esc: "\x1b", tab: "\t", take: "\x05", ctrlc: "\x03", newwin: "\x02c", nextwin: "\x02n" };
const ARROWS = { up: "A", down: "B", right: "C", left: "D" };
const press = (b) => {
  if (b.dataset.text) return send(b.dataset.text);
  const k = b.dataset.key;
  if (ARROWS[k]) send(ctrl ? "\x1b[1;5" + ARROWS[k] : (term.modes.applicationCursorKeysMode ? "\x1bO" : "\x1b[") + ARROWS[k]);
  else send(KEYS[k]);
  setCtrl(false);
};
for (const b of $("keys").querySelectorAll("button")) {
  b.addEventListener("mousedown", (e) => e.preventDefault()); // keep the phone keyboard open
  if (!b.dataset.key && !b.dataset.text) continue;
  b.addEventListener("click", () => press(b));
  if ("repeat" in b.dataset) {
    let wait = 0,
      rep = 0;
    const stop = () => {
      clearTimeout(wait);
      clearInterval(rep);
    };
    b.addEventListener("pointerdown", () => {
      stop();
      wait = setTimeout(() => {
        rep = setInterval(() => press(b), 60);
      }, 400);
    });
    for (const e of ["pointerup", "pointercancel", "pointerleave"]) b.addEventListener(e, stop);
    b.addEventListener("contextmenu", (e) => e.preventDefault());
  }
}
$("ctrl").onclick = () => setCtrl(!ctrl);
$("paste").onclick = async () => {
  try {
    term.paste(await navigator.clipboard.readText());
  } catch {
    notice("Paste was not allowed");
    setTimeout(() => notice(""), 2000);
  }
};
const zoom = (d) => {
  size = Math.max(8, Math.min(24, size + d));
  term.options.fontSize = size;
  layout();
  try {
    localStorage.setItem("size", size);
  } catch {
    /* private mode */
  }
};
$("smaller").onclick = () => zoom(-1);
$("larger").onclick = () => zoom(1);
$("lock").onclick = async () => {
  wanted = false;
  try {
    await post("/api/logout");
  } catch {
    /* offline */
  }
  if (ws) ws.close();
  showSignIn("Locked.");
};

// ---------- copy: the last lines as normal text, for the phone's own selection
$("copy").onclick = async () => {
  const res = await fetch("/api/screen", { credentials: "same-origin" });
  if (res.status === 401) {
    wanted = false;
    if (ws) ws.close();
    showSignIn("Locked.");
    return;
  }
  $("copytext").textContent = (await res.text()).trimEnd();
  $("copybox").hidden = false;
  $("copytext").scrollTop = $("copytext").scrollHeight;
};
$("copy-all").onclick = async () => {
  try {
    await navigator.clipboard.writeText($("copytext").textContent);
    $("copy-close").click();
  } catch {
    /* select by hand */
  }
};
$("copy-ask").onclick = () => {
  const chosen = String(getSelection()).trim() || $("copytext").textContent.split("\n").slice(-40).join("\n").trim();
  $("copybox").hidden = true;
  $("copytext").textContent = "";
  pick("ai");
  askAbout("What does this mean?\n\n" + chosen.slice(-6000));
};
$("copy-close").onclick = () => {
  $("copybox").hidden = true;
  $("copytext").textContent = "";
  term.focus();
};

// ---------- a finger that drags scrolls tmux's history (as mouse wheel steps)
let y0 = null,
  moved = false;
$("screen").addEventListener(
  "touchstart",
  (e) => {
    y0 = e.touches.length === 1 ? e.touches[0].clientY : null;
    moved = false;
  },
  { passive: true },
);
$("screen").addEventListener(
  "touchmove",
  (e) => {
    if (y0 === null) return;
    const step = 18,
      n = Math.trunc((e.touches[0].clientY - y0) / step);
    if (!n) return;
    y0 += n * step;
    moved = true;
    if (term.modes.mouseTrackingMode !== "none") send(`\x1b[<${n > 0 ? 64 : 65};1;1M`.repeat(Math.abs(n)));
  },
  { passive: true },
);
$("screen").addEventListener("touchend", (e) => {
  if (moved) e.preventDefault();
}); // a drag is not a tap

// ---------- start
const me = await fetch("/api/me", { credentials: "same-origin" })
  .then((r) => r.json())
  .catch(() => ({}));
if (me.signed_in) showTerminal();
else showSignIn();
