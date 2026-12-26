// The browser panel (chat/SPEC.md §21). Human-owned (security code). A picture of a browser that runs in the homelab: you see what the model does,
// and take over to log in. What you type goes encrypted to Dewdrop's server (parcel), so Cloudflare in between can't read a password.
import { lockInfo, parcel } from "./lock.js";
import { sure } from "./dialog.js";

const $ = (s) => document.querySelector(s);
const JSON_HEAD = { "Content-Type": "application/json", "X-Coder": "1" };
const has = (p) => ($("#web")?.dataset.profiles || "").split(" ").includes(p);   // which profiles have a browser
const KEYS = new Set(["Enter", "Tab", "Backspace", "Delete", "Escape", "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"]);
const HOLD = "\u200b\u200b";                          // always in the key catcher, so Backspace has something to take away

let profile = "general", now = null, info = null, looking = 0, queue = [], sending = false, frameNo = 0;

const url = (what) => `/api/browser/${what}?profile=${encodeURIComponent(profile)}`;
async function post(what, body = {}) {
  const r = await fetch(url(what), { method: "POST", headers: JSON_HEAD, body: JSON.stringify(body) });
  if (r.status === 423) { location.href = "/unlock"; throw new Error("locked"); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(data.error || "That did not work."), { status: r.status });
  return data;
}
const say = (text) => { $("#web-note").textContent = text || ""; };

/** Who has the browser, and what the buttons do then. */
function draw(state) {
  now = state;
  const mine = now?.control === "user";
  const web = $("#web");
  web.classList.toggle("mine", mine);
  $("#web-take").textContent = mine ? "Give back" : "Take over";
  $("#web-take").classList.toggle("primary", mine);
  $("#web-who").textContent = mine ? "You have the browser. The model sees nothing until you give it back." : "The model has the browser. Take over to click or log in yourself.";
  if (document.activeElement !== $("#web-url")) $("#web-url").value = now?.url || "";
  $("#web-blank").hidden = !!now?.url;
  $("#web-tip").hidden = !(mine && now.site === "accounts.google.com");
}
async function refresh() {
  const r = await fetch(url("now"), { headers: { "X-Coder": "1" } });
  if (!r.ok) return;
  const d = await r.json();
  draw(d.browser);
  const list = $("#web-sites");
  list.replaceChildren(...d.sites.map((s) => {
    const li = document.createElement("li"), b = document.createElement("button");
    li.append(s, b);
    b.type = "button"; b.textContent = "Remove"; b.setAttribute("aria-label", `Remove ${s}`);
    b.onclick = async () => { await post("forget", { site: s }); refresh(); };
    return li;
  }));
  $("#web-none").hidden = d.sites.length > 0;
}

/** Pictures as long as the panel is open. Each request waits on the server for a picture newer than `after`. A few wait at once, each for the next
 * number, so pictures follow each other without a trip to the server in between; a slow line just gets fewer of them. */
const AT_ONCE = 3;
function look() {
  const mine = ++looking;
  const canvas = $("#web-view"), ctx = canvas.getContext("2d"), asked = new Set();
  let tick = 0, drawn = 0;
  frameNo = 0;
  const on = () => mine === looking && !$("#web").hidden;
  const one = async () => {
    while (on()) {
      if (document.hidden) { await new Promise((r) => setTimeout(r, 500)); continue; }
      let after = frameNo, r = null;
      while (asked.has(after)) after++;
      asked.add(after);
      try { r = await fetch(`${url("frame")}&after=${after}`, { headers: { "X-Coder": "1" } }); } catch { /* network */ }
      if (!on()) return;
      if (r?.status === 200) {
        const n = Number(r.headers.get("X-Frame"));
        const blob = await r.blob();
        asked.delete(after);
        if (n > frameNo) {
          frameNo = n;
          const pic = await createImageBitmap(blob);
          if (!on()) return;
          if (n > drawn) {                                             // pictures can overtake each other
            drawn = n;
            if (canvas.width !== pic.width || canvas.height !== pic.height) { canvas.width = pic.width; canvas.height = pic.height; }
            ctx.drawImage(pic, 0, 0);
          }
          pic.close();
        }
      } else if (r?.status === 423) { location.href = "/unlock"; return; }
      else if (r?.status === 204) asked.delete(after);
      else {
        looking++;
        say("The browser is closed. It opens again when you or the model use it.");
        draw(null);
        return;
      }
      if (performance.now() - tick > 1500) { tick = performance.now(); refresh(); }
    }
  };
  for (let i = 0; i < AT_ONCE; i++) one();
}

export async function openPanel() {
  const web = $("#web");
  if (!web || !has(profile)) return;
  const was = !web.hidden;
  web.hidden = false;
  document.body.classList.add("with-web");
  $("#web-open").setAttribute("aria-expanded", "true");
  if (was && now) return;
  say("Opening the browser…");
  try {
    draw(await post("open"));
    say("");
    await fit();
    refresh();
    look();
  } catch (e) { say(e.message); }
}
function closePanel() {
  if (now?.control === "user") post("save").catch(() => {});      // a login you just made is kept, also when you only hide the panel
  looking++;
  $("#web").hidden = true;
  document.body.classList.remove("with-web");
  $("#web-open").setAttribute("aria-expanded", "false");
}
async function fit() {
  const box = $("#web-screen").getBoundingClientRect();
  const w = Math.round(box.width), h = Math.round(box.height);
  if (w > 50 && h > 50 && (w !== now?.width || h !== now?.height)) draw(await post("size", { width: w, height: h }));
}
async function take(to) {
  if (to === "model") await flush();
  say("");
  try { draw(await post("control", { to })); } catch (e) { say(e.message); }
  if (to === "user") $("#web-keys").focus({ preventScroll: true });
  refresh();
}

// ---------------------------------------------------------------- mouse and keys, only while you have the browser
function push(e) {
  if (now?.control !== "user") return;
  const last = queue[queue.length - 1];
  if (e.t === "move" && last?.t === "move") queue.pop();
  if (e.t === "text" && last?.t === "text") last.text += e.text;
  else if (e.t === "wheel" && last?.t === "wheel") { last.dx += e.dx; last.dy += e.dy; }
  else queue.push(e);
  flush();
}
async function flush() {
  while (sending) await new Promise((r) => setTimeout(r, 20));
  sending = true;
  try {
    while (queue.length) {
      const events = queue.splice(0, 100);
      for (let again = 0; again < 2; again++) {
        info ??= await lockInfo();
        try {
          await post("input", { sealed: await parcel(new TextEncoder().encode(JSON.stringify(events)), info, "browser input") });
          say("");
          break;
        } catch (e) {
          if (e.status === 400 && !again) { info = null; continue; }     // the server restarted and has a new key
          say(e.message);
          break;
        }
      }
    }
  } finally { sending = false; }
}
const at = (e) => {
  const c = $("#web-view"), b = c.getBoundingClientRect();
  return { x: Math.round((e.clientX - b.left) * (now?.width || b.width) / b.width), y: Math.round((e.clientY - b.top) * (now?.height || b.height) / b.height) };
};
function setupInput() {
  const c = $("#web-view"), keys = $("#web-keys");
  let finger = null, moved = 0;
  c.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    if (now?.control !== "user") { say("Press “Take over” first."); return; }
    keys.focus({ preventScroll: true });
    c.setPointerCapture(e.pointerId);
    if (e.pointerType === "touch") { finger = { x: e.clientX, y: e.clientY, far: false }; return; }
    push({ t: "down", ...at(e) });
  });
  c.addEventListener("pointermove", (e) => {
    if (e.pointerType === "touch") {                     // a finger that moves scrolls, one that doesn't clicks
      if (!finger) return;
      const dx = finger.x - e.clientX, dy = finger.y - e.clientY;
      if (!finger.far && Math.hypot(dx, dy) < 8) return;
      finger = { x: e.clientX, y: e.clientY, far: true };
      push({ t: "wheel", ...at(e), dx: dx * 1.5, dy: dy * 1.5 });
      return;
    }
    if (performance.now() - moved > 60) { moved = performance.now(); push({ t: "move", ...at(e) }); }
  });
  c.addEventListener("pointerup", (e) => {
    if (e.pointerType === "touch") {
      if (finger && !finger.far) { push({ t: "down", ...at(e) }); push({ t: "up", ...at(e) }); }
      finger = null;
      return;
    }
    push({ t: "up", ...at(e) });
  });
  c.addEventListener("wheel", (e) => { e.preventDefault(); push({ t: "wheel", ...at(e), dx: e.deltaX, dy: e.deltaY }); }, { passive: false });
  // Letters come in through a field you don't see: that also opens the keyboard on a phone.
  const reset = () => { keys.value = HOLD; keys.setSelectionRange(HOLD.length, HOLD.length); };
  const read = () => {
    const v = keys.value;
    if (v.length < HOLD.length) push({ t: "key", key: "Backspace" });
    else { const text = v.replaceAll("\u200b", ""); if (text) push({ t: "text", text }); }
    reset();
  };
  keys.addEventListener("focus", reset);
  keys.addEventListener("input", (e) => { if (!e.isComposing) read(); });
  keys.addEventListener("compositionend", read);
  keys.addEventListener("keydown", (e) => {
    if (e.isComposing || !KEYS.has(e.key) || e.metaKey || e.ctrlKey || e.altKey) return;
    e.preventDefault();
    push({ t: "key", key: e.key });
  });
}

// ---------------------------------------------------------------- questions of the model's browser
const DO = { click: "click", fill: "type", select: "choose" };
function ask(q) {
  const card = $("#ask");
  const p = (cls, text) => { const x = document.createElement("p"); x.className = cls; x.textContent = text; return x; };
  const body = [];
  if (q.kind === "site") body.push(p("ask-what", `Use ${q.site} in the browser?`), p("ask-more", "The model can then read this site, also when you are logged in there. You can remove it again in the browser's menu."));
  else if (q.kind === "login") body.push(p("ask-what", "The model asks you to take over the browser"), p("ask-more", q.text || "To log in."));
  else {
    body.push(p("ask-what", q.do === "click" ? `Click “${q.name}” on ${q.site}?` : `${q.do === "fill" ? "Type in" : "Choose in"} “${q.name}” on ${q.site}?`));
    if (q.text) body.push(p("ask-text", q.text));
    if (q.enter) body.push(p("ask-more", "And press Enter after it, which may send it."));
    if (q.do === "click") body.push(p("ask-more", "This could send, buy or change something."));
  }
  const row = document.createElement("div");
  row.className = "ask-row";
  for (const [yes, text] of [[true, q.kind === "login" ? "Take over" : `Yes, ${DO[q.do] || "allow"}`], [false, "No"]]) {
    const b = document.createElement("button");
    b.type = "button"; b.textContent = text; b.dataset.yes = yes;
    if (yes) b.className = "primary";
    b.onclick = async () => {
      card.hidden = true;
      try { await post("answer", { id: q.id, yes }); } catch { say("That question was already closed."); }
      if (yes && q.kind === "login") { await openPanel(); setTimeout(refresh, 800); }
    };
    row.append(b);
  }
  card.replaceChildren(...body, row);
  card.dataset.id = q.id;
  const t = $("#thread"), low = t.scrollHeight - t.scrollTop - t.clientHeight < 120;
  card.hidden = false;                                                    // it takes room from the chat: stay at the end
  if (low) t.scrollTop = t.scrollHeight;
}

/** The events of an answer that are about the browser. */
export function browserEvent(event, data) {
  if (!$("#web")) return;
  if (event === "ask") ask(data);
  else if (event === "asked") { if ($("#ask").dataset.id === data.id) $("#ask").hidden = true; }
  else if (event === "browser") { $("#web-open").classList.add("busy"); if (!$("#web").hidden) openPanel(); }     // it never opens by itself: the button shows that it works
  else if (event === "done" || event === "error") { $("#ask").hidden = true; $("#web-open").classList.remove("busy"); }
}
/** General and Uncensored each have their own browser; Clear Source has none. */
export function browserProfile(p) {
  if (!$("#web") || p === profile) return;
  closePanel();
  profile = p; now = null;
  $("#web-open").hidden = !has(p);
}

export function setupBrowser() {
  if (!$("#web")) return;
  $("#web-open").hidden = !has(profile);
  $("#web-open").addEventListener("click", () => ($("#web").hidden ? openPanel() : closePanel()));
  $("#web-close").addEventListener("click", closePanel);
  $("#web-take").addEventListener("click", async () => { if (!now) await openPanel(); take(now?.control === "user" ? "model" : "user"); });
  const user = async (e) => { if (!now) await openPanel(); if (now?.control !== "user") await take("user"); push(e); };
  $("#web-back").addEventListener("click", () => user({ t: "back" }));
  $("#web-reload").addEventListener("click", () => user({ t: "reload" }));
  $("#web-bar").addEventListener("submit", (e) => { e.preventDefault(); const u = $("#web-url").value.trim(); $("#web-url").blur(); if (u) user({ t: "go", url: u }); });
  $("#web-forget").addEventListener("click", async () => {
    if (!await sure("Forget every login in this browser?", "You are then logged out here on all sites.", "Forget all")) return;
    await post("forget", { logins: true });
    closePanel(); now = null;
    say("");
  });
  let timer = 0;
  new ResizeObserver(() => { clearTimeout(timer); timer = setTimeout(() => { if (now && !$("#web").hidden) fit().catch(() => {}); }, 400); }).observe($("#web-screen"));
  setupInput();
}
