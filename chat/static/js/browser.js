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
let works = false, doing = "", closed = false, taking = null;      // the model uses it in this answer; its last step; the user hid it in this answer; taking over
const wide = () => matchMedia("(min-width:1101px)").matches;
const mini = () => $("#web").classList.contains("mini");

const url = (what) => `/api/browser/${what}?profile=${encodeURIComponent(profile)}`;
async function post(what, body = {}) {
  const r = await fetch(url(what), { method: "POST", headers: JSON_HEAD, body: JSON.stringify(body) });
  if (r.status === 423) { location.href = "/unlock"; throw new Error("locked"); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(data.error || "That did not work."), { status: r.status });
  return data;
}
const say = (text) => { $("#web-note").textContent = text || ""; };

/** Where a point of the page is on the screen: the picture keeps its shape, at the top and in the middle. */
export function place(box, page) {
  const scale = Math.min(box.width / page.width, box.height / page.height) || 1;
  return { scale, left: (box.width - page.width * scale) / 2 };
}
/** How large the page is made for this much room. Beside a chat there is too little for most sites, which then fall off at the right: the page is laid
 * out wider and shown smaller. On a phone sites have a layout of their own. */
export function pageSize(box) {
  const width = box.width < 560 ? box.width : Math.max(box.width, 960);
  return { width: Math.round(width), height: Math.round(box.height * width / box.width) };
}
/** What the address bar shows: the words of a search, or the address without https:// and www. */
export const shownAddress = (b) => (b?.query || (b?.url || "").replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, ""));

/** Who has the browser, where it is, and what the buttons do then. */
function draw(state) {
  const before = now?.cursor?.n;
  now = state;
  const mine = now?.control === "user", web = $("#web");
  web.classList.toggle("mine", mine);
  web.classList.toggle("works", works && !mine);
  web.dataset.at = now?.query ? "search" : now?.url ? "site" : "";
  $("#web-take").textContent = mine ? "Give back" : "Take over";
  $("#web-take").classList.toggle("primary", mine && works);
  $("#web-take").hidden = !works && !mine;
  const who = mine ? "You have the browser. Dewdrop sees nothing until you give it back." : works ? doing || "Dewdrop is using the browser" : "Click in the page to use it yourself, or ask Dewdrop in the chat.";
  if ($("#web-who").textContent !== who) $("#web-who").textContent = who;
  if (document.activeElement !== $("#web-url")) $("#web-url").value = shownAddress(now);
  $("#web-blank").hidden = !!now?.url || !!now?.loading || mini();
  $("#web-load").hidden = !now?.loading;
  $("#web-tip").hidden = !(mine && now.site === "accounts.google.com");
  point(now?.cursor, before);
}
let rest = 0;
/** The model's cursor glides to what it clicks. */
function point(c, before) {
  const cursor = $("#web-cursor"), spot = $("#web-spot");
  if (!c || now.control === "user") { cursor.setAttribute("hidden", ""); spot.hidden = true; return; }
  if (c.n === before && !cursor.hasAttribute("hidden")) return;
  const { scale, left } = place($("#web-screen").getBoundingClientRect(), now), move = `translate(${left + c.x * scale}px,${c.y * scale}px)`;
  cursor.removeAttribute("hidden");
  cursor.classList.remove("gone");
  cursor.style.transform = move;
  spot.hidden = false;
  spot.style.transform = move;
  spot.classList.remove("now");
  void spot.offsetWidth;                                               // starts the ring again
  spot.classList.add("now");
  clearTimeout(rest);
  rest = setTimeout(() => cursor.classList.add("gone"), 2600);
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
  $("#web-any").checked = d.any === true;
}

/** Is the line too slow for full pictures? From how fast the last ones came in, in bytes a second; it changes back only when there is plenty. */
export class Line {
  constructor() { this.slow = false; this.speeds = []; }
  took(bytes, ms) {
    if (bytes < 20000) return;                                         // too small to say anything
    this.speeds = [...this.speeds.slice(-4), bytes / Math.max(ms, 1) * 1000];
    if (this.speeds.length < 3) return;
    const middle = [...this.speeds].sort((a, b) => a - b)[this.speeds.length >> 1];
    this.slow = this.slow ? middle < 2_500_000 : middle < 900_000;
  }
}
const line = new Line();

/** Pictures as long as the panel is open. Each request waits on the server for something newer than `after`. A few wait at once, each for the next
 * number, so pictures follow each other without a trip to the server in between; a slow line gets smaller ones. While the page moves they are quick
 * and rough, and once it stands still there comes one as sharp as this screen. */
const AT_ONCE = 3;
function look() {
  const mine = ++looking;
  const canvas = $("#web-view"), ctx = canvas.getContext("2d"), asked = new Set();
  let drawn = 0;
  frameNo = 0;
  const on = () => mine === looking && !$("#web").hidden;
  const one = async () => {
    while (on()) {
      if (document.hidden) { await new Promise((r) => setTimeout(r, 500)); continue; }
      let after = frameNo, r = null;
      while (asked.has(after)) after++;
      asked.add(after);
      const { scale } = place($("#web-screen").getBoundingClientRect(), now || { width: 1100, height: 760 });
      const dots = Math.min(3, Math.max(1, Math.round((window.devicePixelRatio || 1) * scale * 4) / 4));
      try { r = await fetch(`${url("frame")}&after=${after}&have=${drawn}&light=${line.slow || mini() ? 1 : 0}&dots=${dots}`, { headers: { "X-Coder": "1" } }); } catch { await new Promise((ok) => setTimeout(ok, 800)); }
      if (!on()) return;
      if (r?.status === 200) {
        const n = Number(r.headers.get("X-Frame")), page = JSON.parse(atob(r.headers.get("X-Page")));
        const t = performance.now(), blob = await r.blob();
        line.took(blob.size, performance.now() - t);
        asked.delete(after);
        if (n > frameNo) { frameNo = n; draw(page); }
        if (blob.size && page.picture > drawn) {
          const pic = await createImageBitmap(blob);
          if (!on()) return;
          if (page.picture > drawn) {                                  // pictures can overtake each other
            drawn = page.picture;
            if (canvas.width !== pic.width || canvas.height !== pic.height) { canvas.width = pic.width; canvas.height = pic.height; }
            ctx.drawImage(pic, 0, 0);
          }
          pic.close();
        }
      } else if (r?.status === 423) { location.href = "/unlock"; return; }
      else if (!r || r.status === 204) asked.delete(after);
      else {
        looking++;
        draw(null);
        say("The browser closed because nobody used it. It opens again when you or Dewdrop use it.");
        return;
      }
    }
  };
  for (let i = 0; i < AT_ONCE; i++) one();
}

/** small: as a card at the top of a phone, while the model works. */
export async function openPanel(small = false) {
  const web = $("#web");
  if (!web || !has(profile)) return;
  const was = !web.hidden, shape = mini();
  web.classList.toggle("mini", small && (web.hidden || shape));
  web.hidden = false;
  document.body.classList.add("with-web");
  $("#web-open").setAttribute("aria-expanded", "true");
  if (was && now) { if (shape !== mini()) { draw(now); fit().catch(() => {}); } return; }
  say("");
  $("#web-load").hidden = false;
  try {
    draw(await post("open"));
    await fit();
    refresh();
    look();
  } catch (e) { say(e.message); $("#web-load").hidden = true; web.classList.remove("mini"); }
}
function closePanel() {
  if (now?.control === "user") post("save").catch(() => {});      // a login you just made is kept, also when you only hide the panel
  looking++;
  closed = works;
  $("#web").hidden = true;
  $("#web").classList.remove("mini");
  document.body.classList.remove("with-web");
  $("#web-open").setAttribute("aria-expanded", "false");
}
async function fit() {
  const box = $("#web-screen").getBoundingClientRect();
  const { width: w, height: h } = mini() ? { width: 1100, height: 700 } : pageSize(box);                 // a card shows a whole page, small
  if (box.width > 50 && box.height > 50 && (w !== now?.width || h !== now?.height)) draw(await post("size", { width: w, height: h }));
}
async function take(to) {
  if (to === "model") await flush();
  say("");
  try { draw(await post("control", { to })); } catch (e) { say(e.message); }
  if (to === "user") $("#web-keys").focus({ preventScroll: true });
  else refresh();
}
/** Before you do something in the page: it becomes yours. While the model works only the button does that, so a stray click never stops it. */
async function mineNow() {
  if (now?.control === "user") return true;
  if (!now) await openPanel();
  taking ??= take("user").finally(() => { taking = null; });
  await taking;
  return now?.control === "user";
}

// ---------------------------------------------------------------- mouse and keys, only while you have the browser
function push(e) {
  if (now?.control !== "user" && !taking) return;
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
    if (taking) await taking;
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
  const b = $("#web-view").getBoundingClientRect(), { scale, left } = place(b, now?.width ? now : b);
  return { x: Math.round((e.clientX - b.left - left) / scale), y: Math.round((e.clientY - b.top) / scale) };
};
function setupInput() {
  const c = $("#web-view"), keys = $("#web-keys");
  let finger = null, moved = 0;
  c.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    if (!now) return;
    if (now.control !== "user") {
      if (works) { say("Dewdrop is using it. Press “Take over” to click yourself."); return; }
      mineNow();
    }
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
  c.addEventListener("wheel", (e) => { e.preventDefault(); if (now && !works && now.control !== "user") mineNow(); push({ t: "wheel", ...at(e), dx: e.deltaX, dy: e.deltaY }); }, { passive: false });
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
  if (q.kind === "site") body.push(p("ask-what", `Use ${q.site} in the browser?`), p("ask-more", "Dewdrop can then read and use this site, also when you are logged in there. You can remove it again in the browser's menu."));
  else if (q.kind === "address") body.push(p("ask-what", `Open this page on ${q.site}?`), p("ask-text", q.text), p("ask-more", "Dewdrop came up with this address itself. Say no when there is something in it about you or this chat."));
  else if (q.kind === "back") body.push(p("ask-what", "Dewdrop needs the browser"), p("ask-more", "You have it now. Give it back so Dewdrop can go on? It then sees the page that is open."));
  else if (q.kind === "login") body.push(p("ask-what", "The model asks you to take over the browser"), p("ask-more", q.text || "To log in."));
  else {
    body.push(p("ask-what", q.do === "click" ? `Click “${q.name}” on ${q.site}?` : `${q.do === "fill" ? "Type in" : "Choose in"} “${q.name}” on ${q.site}?`));
    if (q.text) body.push(p("ask-text", q.text));
    if (q.enter) body.push(p("ask-more", "And press Enter after it, which may send it."));
    if (q.do === "click") body.push(p("ask-more", "This could send, buy or change something."));
  }
  const row = document.createElement("div");
  row.className = "ask-row";
  for (const [yes, text] of [[true, q.kind === "login" ? "Take over" : q.kind === "back" ? "Give back" : `Yes, ${DO[q.do] || "allow"}`], [false, "No"]]) {
    const b = document.createElement("button");
    b.type = "button"; b.textContent = text; b.dataset.yes = yes;
    if (yes) b.className = "primary";
    b.onclick = async () => {
      card.hidden = true;
      try { await post("answer", { id: q.id, yes }); } catch { say("That question was already closed."); }
      if (yes && q.kind === "login") { closed = false; await openPanel(); setTimeout(refresh, 800); }
      else if (yes) setTimeout(refresh, 800);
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
  else if (event === "browser") {                  // you watch along: beside the chat, or as a card on a phone. Not when you just hid it.
    if (!works) { works = true; doing = ""; $("#web-open").classList.add("busy"); }
    if (!closed && ($("#web").hidden || !now)) openPanel(!wide()); else if (now) draw(now);
  } else if (event === "phase") {
    if (works) { doing = data.label?.startsWith("Browser: ") ? `Dewdrop is ${data.label.slice(9)}` : data.phase === "thinking" || data.phase === "writing" ? "Dewdrop is looking at the page" : /your answer|You have/.test(data.label || "") ? "Dewdrop waits for you" : doing; if (now) draw(now); }
  } else if (event === "done" || event === "error") {
    $("#ask").hidden = true; $("#web-open").classList.remove("busy");
    works = closed = false; doing = "";
    if (mini()) closePanel(); else if (now) draw(now);
  }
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
  $("#web-open").addEventListener("click", () => ($("#web").hidden || mini() ? openPanel() : closePanel()));
  $("#web-grow").addEventListener("click", () => openPanel());
  $("#web-close").addEventListener("click", closePanel);
  $("#web-take").addEventListener("click", async () => { if (!now) await openPanel(); take(now?.control === "user" ? "model" : "user"); });
  const user = async (e) => { if (await mineNow()) push(e); };
  $("#web-back").addEventListener("click", () => user({ t: "back" }));
  $("#web-reload").addEventListener("click", () => user({ t: "reload" }));
  // Words are searched for, an address is opened: the server knows which it is.
  const visit = (input) => (e) => { e.preventDefault(); const u = input.value.trim(); input.blur(); if (u) { $("#web-load").hidden = false; user({ t: "go", url: u }); } };
  $("#web-bar").addEventListener("submit", visit($("#web-url")));
  $("#web-blank").addEventListener("submit", visit($("#web-start")));
  $("#web-url").addEventListener("focus", () => { if (now?.url && !now.query) $("#web-url").value = now.url; $("#web-url").select(); });
  $("#web-url").addEventListener("blur", () => { $("#web-url").value = shownAddress(now); });
  $(".web-more").addEventListener("toggle", () => { if ($(".web-more").open) refresh(); });
  $("#web-any").addEventListener("change", async (e) => {
    const on = e.target.checked;
    try { await post("any", { on }); e.target.checked = on; }                // a refresh that was under way can have put it back
    catch { e.target.checked = !on; say("That was not saved. Try again."); }
  });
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
