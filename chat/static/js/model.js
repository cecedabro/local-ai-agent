// The loading bar of the Uncensored profile and of Images (chat/SPEC.md §19, §22). ES module; the texts and the maths have no DOM, for the tests.

/** Which model a view waits for: its name in the gateway, where to ask, the words, and the id of the loading bar. Without a bar, `heard` gets every
 * answer and draws it itself. */
export const UNCENSORED = { model: "uncensored", url: "/api/model", box: "model-load", name: "uncensored model", idle: "The uncensored model is not loaded. Your next message here loads it." };
export const IMAGES = { model: "image", url: "/api/images/model", name: "image model", idle: "The image model is not loaded. Making an image loads it.", box: "", heard: null };

const real = (st) => typeof st.progress === "number";

/** How far the load is (0–100) by the last message: the PC's real progress, else an estimate from earlier switches that slows down near the end. */
export function percent(st) {
  if (st.state === "ready") return 100;
  if (st.state !== "switching") return 0;
  if (real(st)) return Math.min(Math.max(st.progress, 0), 0.99) * 100;
  if (st.stage === "stopping") return Math.min(2, Math.max(0, st.elapsed_s) * 0.5);        // nothing is loaded yet
  if (!(st.expected_s > 0)) return 0;
  const r = Math.max(0, st.elapsed_s) / st.expected_s;
  return r <= 1 ? r * 90 : 90 + 9 * (1 - Math.exp(-(r - 1)));
}

/** A number that glides after a value that comes in jumps. It learns the speed from the jumps, so it moves all the time, faster when the load is
 * faster, and it is never more than a moment ahead. It never goes back. */
export class Glide {
  constructor() { this.at = null; this.want = 0; this.rate = 0; this.speed = 0; this.t = 0; }
  /** A message: the value is `value` at time `t` (seconds), and it can't pass `max`. */
  heard(value, t, max) {
    this.max = max;
    if (this.at === null) { this.at = this.want = value; this.t = t; return; }
    if (value <= this.want) return;
    const rate = (value - this.want) / Math.max(0.2, t - this.t);
    this.rate = this.rate ? this.rate * 0.6 + rate * 0.4 : rate;
    this.want = value;
    this.t = t;
  }
  /** Move on to time `t`, `dt` seconds after the last time. */
  step(t, dt) {
    if (this.at === null) return 0;
    if (dt > 1) this.at = Math.max(this.at, this.want);                      // the page was in the background
    dt = Math.min(dt, 0.25);
    const goal = Math.min(this.max, this.want + this.rate * Math.min(t - this.t, 2));
    const speed = Math.max(this.rate + (goal - this.at) / 1.5, (this.max - this.at) * 0.002);   // no news: slowly on, never still
    this.speed += (speed - this.speed) * Math.min(1, dt * 3);
    this.at = Math.min(this.max, this.at + Math.max(0, this.speed) * dt);
    return this.at;
  }
}

/** Seconds left: at the speed of this load once that says something, else from earlier switches. */
export function secondsLeft(st) {
  if (real(st) && st.progress >= 0.15) return st.elapsed_s * (1 - st.progress) / st.progress;
  return st.expected_s - st.elapsed_s;
}

/** What is happening, or "" when there is nothing to show. */
export function label(st, about = UNCENSORED) {
  const mine = st.model === about.model;
  if (st.state === "ready") return mine ? "" : about.idle;
  if (st.state === "waiting") return "Waiting for the current answer to finish…";
  if (st.state === "switching") {
    if (!mine) return st.model === "coder" ? "The normal model is coming back…" : "Another model is being loaded…";
    if (st.stage === "stopping") return "Stopping the other model…";
    if (st.stage === "starting") return "Model loaded, starting it up…";
    return `Loading the ${about.name}…`;
  }
  return st.detail || `The ${about.name} is not available right now.`;
}

const gb = (mb) => (mb / 1024).toFixed(1);
/** The numbers behind it: they change all the time, so a screen reader doesn't get them (the bar has the same value). */
export function numbers(st, pct, mb, left, about = UNCENSORED) {
  if (st.state !== "switching" || st.model !== about.model) return "";
  const out = [`${pct.toFixed(1)}%`];
  if (st.stage !== "starting" && mb >= 100) out.push(st.total_mb ? `${gb(mb)} of ${gb(st.total_mb)} GB` : `${gb(mb)} GB`);
  if (st.stage === "loading" && st.pc?.read >= 50) out.push(`${(st.pc.read / 1000).toFixed(1)} GB/s`);
  if (st.stage === "loading") out.push(left >= 1 ? `about ${Math.round(left)} s left` : "almost there");
  return out.join(" · ");
}

let what = UNCENSORED;
let timer = null, on = false, busy = false, run = 0;
let last = null, frame = 0, before = 0, wrote = 0, pct = null, mb = null, left = null, leftAt = 0;

const secs = () => performance.now() / 1000;
const el = (id) => document.getElementById(id);

function show(p, m, all) {
  const bar = el("model-load").querySelector(".bar");
  bar.firstElementChild.style.width = `${p.toFixed(2)}%`;
  if (!all) return;
  bar.setAttribute("aria-valuenow", String(Math.round(p)));
  el("model-load-num").textContent = numbers(last, p, m, left ?? 0, what);
}

/** One picture of the moving bar; the numbers ten times a second. */
function move() {
  const t = secs(), dt = t - before;
  before = t;
  const p = pct.step(t, dt), m = mb.step(t, dt), all = t - wrote >= 0.1;
  if (all) wrote = t;
  show(p, m, all);
  frame = requestAnimationFrame(move);
}
function still() { cancelAnimationFrame(frame); frame = 0; pct = mb = left = null; }

function draw(st) {
  what.heard?.(st);
  const box = el(what.box);
  if (!box) return;
  const was = last;
  last = st;
  const bar = box.querySelector(".bar"), text = label(st, what);
  const moving = st.state === "switching" || st.state === "waiting";
  if (!moving) {
    if (st.state === "ready" && st.model === what.model && frame && was?.state === "switching") {      // done: fill up, then go
      still();
      last = was;                                                    // the texts stay while it fills
      bar.classList.add("full");
      show(100, 0, false);
      el("model-load-num").textContent = "100%";
      const mine = run;
      setTimeout(() => { bar.classList.remove("full"); if (mine === run || last === was) { last = st; box.hidden = true; } }, 450);
      return;
    }
    still();
  }
  box.hidden = !text;
  if (el("model-load-text").textContent !== text) el("model-load-text").textContent = text;
  bar.hidden = !moving;
  if (!moving) { el("model-load-num").textContent = ""; return; }
  const t = secs();
  if (was && (was.model !== st.model || was.elapsed_s > st.elapsed_s + 2)) still();          // another load
  pct ??= new Glide(); mb ??= new Glide();
  pct.heard(percent(st), t, 99);
  if (st.mb > 0) mb.heard(st.mb, t, st.total_mb || st.mb * 1.02);
  const now = secondsLeft(st), guess = left === null ? now : left - (t - leftAt);           // counts down; a new estimate bends it, never jumps
  left = guess + (now - guess) * 0.3;
  leftAt = t;
  if (!frame) { before = t; bar.classList.remove("full"); move(); }
}

async function poll(pick) {
  clearTimeout(timer);
  const mine = ++run;
  let next = 15000;
  try {
    const res = await fetch(what.url, { method: pick ? "POST" : "GET", headers: { "X-Coder": "1" } });
    if (!on || mine !== run) return;             // another profile, or a newer question, meanwhile
    if (res.ok) {
      const st = await res.json();
      if (!on || mine !== run) return;
      draw(st);
      busy = st.state === "switching" || st.state === "waiting";
    }
  } catch { /* offline: try again below */ }
  if (busy) next = 1000;
  if (on && mine === run) timer = setTimeout(() => poll(false), document.hidden ? 15000 : next);
}

/** Follow the model while the Uncensored profile or Images is open (looking never loads it). */
export function watchModel(want, about = UNCENSORED) {
  if (on && (!want || about !== what)) {                       // stop, or go on with the other one
    on = false;
    run++;
    clearTimeout(timer);
    still();
    last = null;
    const box = el(what.box);
    if (box) box.hidden = true;
  }
  if (!want || on) return;
  what = about;
  on = true;
  busy = false;
  poll(false);
}

/** The person picked the profile, or sent a message there: load the model now. */
export function pickModel() {
  on = true;
  poll(true);
}
