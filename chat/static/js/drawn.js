// Pictures made in a chat (chat/SPEC.md §26): the bar while one is made or while the chat model comes back, and the pictures in an answer. ES module. Human-owned.
// The numbers come from where the Images page gets them, so both show the same.
import { meters, numbers, picture, progress } from "./images.js";
import { Glide, label, numbers as loadNumbers, percent, secondsLeft } from "./model.js";

const CHAT = { model: "coder", name: "chat model", idle: "" };
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const ask = async (path) => { const r = await fetch(path, { headers: { "X-Coder": "1" } }); if (!r.ok) throw new Error(String(r.status)); return r.json(); };

/** What the bar of a job shows: {text, pct (null: nobody knows), left, pc}. */
export function making(st, model) {
  const p = progress(st, model), n = st.made?.length || 0;
  return { text: p.text + (n && st.count > 1 ? ` · ${n} of ${st.count} ready` : ""), pct: p.pct, left: p.left, pc: st.pc || (model?.state === "switching" ? model.pc : null) };
}
/** What the bar of the chat model shows. When the PC still has to begin with it there is nothing to count. */
export function coming(m) {
  const mine = m.model === "coder" && m.state === "switching";
  return { text: mine ? label(m, CHAT) : "The chat model is coming back…", pct: mine ? percent(m) : null, left: null, line: (at) => (mine ? loadNumbers(m, at, m.mb || 0, secondsLeft(m), CHAT) : ""), pc: null };
}

/** A bar inside an answer, asked twice a second; `next()` answers what it shows, `first` is there until then. Returns {end}. */
function bar(box, first, next) {
  const el = document.createElement("div");
  el.className = "drawbar";
  el.innerHTML = '<b role="status"></b><div class="im-bar unknown" role="progressbar" aria-label="How far it is" aria-valuemin="0" aria-valuemax="100"><i></i></div><div class="im-nums" aria-hidden="true"><span></span><span></span></div>';
  el.firstChild.textContent = first;
  box.append(el);
  const [text, track] = el.children, [num, live] = el.lastChild.children, glide = new Glide(), secs = () => performance.now() / 1000;
  let on = true, now = null, at = 0, frame = 0, before = secs(), wrote = 0, ends = 0;
  const move = () => {
    if (!on) return;
    const t = secs();
    at = glide.step(t, t - before);
    before = t;
    track.firstChild.style.width = `${at.toFixed(2)}%`;
    if (t - wrote >= 0.1) {
      wrote = t;
      track.setAttribute("aria-valuenow", String(Math.round(at)));
      num.textContent = now.line ? now.line(at) : numbers(at, now.left === null ? null : ends - t);
    }
    frame = requestAnimationFrame(move);
  };
  const poll = async () => {
    const got = await next().catch(() => null);
    if (!on) return;
    if (got) {
      now = got;
      if (text.textContent !== got.text) text.textContent = got.text;
      live.textContent = meters(got.pc);
      track.classList.toggle("unknown", got.pct === null && !frame);
      if (got.pct !== null) {
        const t = secs();
        glide.heard(got.pct, t, 99.5);
        if (got.left !== null) ends = ends ? ends + (t + got.left - ends) * 0.25 : t + got.left;        // a new estimate bends it, never jumps
        if (!frame) { before = t; move(); }
      }
    }
    setTimeout(poll, document.hidden ? 2500 : 500);
  };
  poll();
  return { end() { on = false; cancelAnimationFrame(frame); el.remove(); } };
}

/** The bar while a picture is made. The model on the PC only matters until the engine began. */
export const makingBar = (box) => bar(box, "Starting…", async () => {
  const st = await ask("/api/images/now");
  return making(st, st.stage === "waiting" ? await ask("/api/images/model").catch(() => null) : null);
});
/** The bar while the chat model is loaded again. */
export const comingBar = (box) => bar(box, "The chat model is coming back…", async () => coming(await ask("/api/images/model")));

/** The pictures of an answer; then call showDrawn(). */
export function drawnHtml(list) {
  if (!list?.length) return "";
  return `<div class="drawn">${list.map((p) => (p.gone ? '<p class="note">This picture was deleted.</p>'
    : `<figure><button type="button" class="pic" data-drawn="${Number(p.id)}"><img width="${Number(p.width) || 1024}" height="${Number(p.height) || 1024}" alt="${esc(p.prompt.slice(0, 200))}"></button>
<figcaption><a class="drawn-save" download="dewdrop-${Number(p.id)}.png" href="/api/images/${Number(p.id)}/image">Save</a><details><summary>What the image model was asked</summary><p>${esc(p.prompt)}</p><small>${esc(p.by)} · ${Number(p.width)} × ${Number(p.height)}</small></details></figcaption></figure>`)).join("")}</div>`;
}
const have = new Map();                         // id -> its address in this page
export function showDrawn(root) {
  root.querySelectorAll("[data-drawn]:not([data-on])").forEach(async (b) => {
    b.dataset.on = "1";
    const id = Number(b.dataset.drawn);
    try {
      if (!have.has(id)) have.set(id, await picture(id, "image"));
      b.querySelector("img").src = have.get(id);
    } catch (e) { const p = document.createElement("p"); p.className = "note"; p.textContent = e.message; b.closest("figure").replaceWith(p); }
  });
}
