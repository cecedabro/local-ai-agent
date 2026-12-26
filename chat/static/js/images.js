// The Images page (chat/SPEC.md §22). ES module. Human-owned. The text goes encrypted to Dewdrop's server (parcel), so Cloudflare in between can't
// read it. A job goes on when this page closes: the page only asks how far it is.
import { lockInfo, parcel, watchLock } from "./lock.js";
import { IMAGES, pickModel, watchModel } from "./model.js";

const $ = (id) => document.getElementById(id);
const JSON_HEAD = { "Content-Type": "application/json", "X-Coder": "1" };

/** The form as the server wants it: only what is filled in. */
export function form(v) {
  const out = { prompt: v.prompt.trim(), style: v.style, model: v.model, size: v.size, count: Number(v.count) };
  for (const k of ["steps", "cfg", "seed"]) if (String(v[k]).trim() !== "") out[k] = Number(v[k]);
  return out;
}
const STAGES = { waiting: "Waiting for the image model…", queued: "Starting…", generating: "Starting…", sampling: "Drawing…", encoding: "Finishing…", saving: "Encrypting and saving…" };
/** {text, pct} for the bar under the button. pct null: no number to show. */
export function progress(st) {
  const known = st.stage === "sampling" && st.of > 0;
  return { text: (STAGES[st.stage] || "Working…") + (known ? ` step ${st.at} of ${st.of}` : ""), pct: known ? Math.min(100, (100 * st.at) / st.of) : null };
}
/** One line about an image. */
export function facts(image, options) {
  const s = image.settings, name = (list, id) => list.find((x) => x.id === id)?.label || id;
  return `${name(options.models, s.model)} · ${name(options.styles, s.style)} · ${s.width} × ${s.height} · ${s.steps} steps · cfg ${s.cfg} · seed ${s.seed}`;
}

async function api(path, opts = {}) {
  const r = await fetch(path, { ...opts, headers: opts.body ? JSON_HEAD : { "X-Coder": "1" } });
  if (r.status === 401) { location.href = "/login"; throw new Error("signed out"); }
  if (r.status === 423) { location.replace("/unlock"); throw new Error("locked"); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(data.error || "That did not work."), { status: r.status });
  return data;
}

function page() {
  const options = JSON.parse(document.body.dataset.options);
  let shown = [], open = null, timer = 0, running = false, had = 0;
  const say = (text, bad = false) => { $("im-msg").textContent = text || ""; $("im-msg").classList.toggle("bad", bad); };

  /** Steps and cfg go to what the model needs, the style shows the text it adds. */
  const modelChosen = () => {
    const m = options.models.find((x) => x.id === $("im-model").value);
    $("im-model-about").textContent = m.about;
    $("im-steps").value = m.steps;
    $("im-cfg").value = m.cfg;
  };
  const styleChosen = () => {
    const s = options.styles.find((x) => x.id === $("im-style").value), added = s.text.replace("{prompt}", "").replace(/^[.,\s]+/, "").trim();
    $("im-style-text").textContent = added ? `Adds: ${added}` : "";
    $("im-model").disabled = !!s.model;
    if (s.model && s.model !== $("im-model").value) { $("im-model").value = s.model; modelChosen(); }
  };

  const tile = (image) => {
    const b = document.createElement("button"), img = document.createElement("img");
    b.type = "button";
    img.loading = "lazy";
    img.alt = image.prompt.slice(0, 200);
    img.src = `/api/images/${image.id}/thumb`;
    b.append(img);
    b.addEventListener("click", () => view(image));
    return b;
  };
  const draw = () => {
    $("im-grid").replaceChildren(...shown.map(tile));
    $("im-none").hidden = shown.length > 0;
  };
  async function load(older = false) {
    const d = await api(`/api/images${older && shown.length ? `?before=${shown.at(-1).id}` : ""}`);
    shown = older ? [...shown, ...d.images] : d.images;
    $("im-older").hidden = !d.more;
    draw();
  }

  function view(image) {
    open = image;
    const url = `/api/images/${image.id}/image`;
    $("im-big").src = url;
    $("im-big").alt = image.prompt.slice(0, 200);
    $("im-save").href = url;
    $("im-save").download = `dewdrop-${image.id}.png`;
    $("im-text").textContent = image.prompt;
    $("im-facts").textContent = facts(image, options);
    if (!$("im-view").open) $("im-view").showModal();
  }
  const close = () => $("im-view").close();
  $("im-view").addEventListener("close", () => { open = null; $("im-big").removeAttribute("src"); });
  $("im-view").addEventListener("click", (e) => { if (e.target === $("im-view")) close(); });
  $("im-close").addEventListener("click", close);
  $("im-again").addEventListener("click", () => {
    const s = open.settings, has = (el, v) => [...el.options].some((o) => o.value === v);
    $("im-prompt").value = open.prompt;
    if (has($("im-style"), s.style)) $("im-style").value = s.style;
    if (has($("im-model"), s.model)) $("im-model").value = s.model;
    styleChosen(); modelChosen();
    $("im-steps").value = s.steps; $("im-cfg").value = s.cfg; $("im-seed").value = s.seed;
    const size = [...document.getElementsByName("size")].find((x) => x.value === s.size);
    if (size) size.checked = true;
    close();
    say("The seed is filled in too: empty it for a new variation.");
    $("im-prompt").focus();
  });
  $("im-delete").addEventListener("click", async () => {
    if (!open || !confirm("Delete this image? There is no backup: it is gone for good.")) return;
    const id = open.id;
    try {
      await api(`/api/images/${id}`, { method: "DELETE" });
      shown = shown.filter((x) => x.id !== id);
      draw();
      close();
    } catch (e) { say(e.message, true); }
  });

  /** How far the running job is, once a second. */
  async function follow() {
    clearTimeout(timer);
    let st;
    try { st = await api("/api/images/now"); } catch { timer = setTimeout(follow, 4000); return; }
    const bar = $("im-load").querySelector(".bar"), p = progress(st);
    $("im-load").hidden = !st.running;
    $("im-load-text").textContent = st.running ? p.text : "";
    bar.hidden = p.pct === null;
    bar.firstElementChild.style.width = `${p.pct ?? 0}%`;
    bar.setAttribute("aria-valuenow", String(Math.round(p.pct ?? 0)));
    $("im-make").textContent = st.running ? "Stop" : "Make";
    $("im-make").classList.toggle("primary", !st.running);
    if (st.made.length > had || (running && !st.running && st.made.length)) await load().catch(() => {});
    had = st.running ? st.made.length : 0;
    if (running && !st.running) say(st.error || (st.made.length > 1 ? "Your images are ready." : "Your image is ready."), !!st.error && st.error !== "Stopped.");
    if (running && !st.running && st.made.length) $("im-grid").scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion:reduce)").matches ? "auto" : "smooth" });
    running = st.running;
    if (running) timer = setTimeout(follow, 1000);
  }

  $("im-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (running) { await api("/api/images/stop", { method: "POST" }).catch(() => {}); return follow(); }
    const wish = form({ prompt: $("im-prompt").value, style: $("im-style").value, model: $("im-model").value, size: document.querySelector("[name=size]:checked").value,
      count: $("im-count").value, steps: $("im-steps").value, cfg: $("im-cfg").value, seed: $("im-seed").value });
    if (!wish.prompt) { say("Describe the image first.", true); $("im-prompt").focus(); return; }
    say("");
    $("im-make").disabled = true;
    try {
      for (let again = 0; ; again++) {
        const info = await lockInfo();
        try {
          await api("/api/images", { method: "POST", body: JSON.stringify({ sealed: await parcel(new TextEncoder().encode(JSON.stringify(wish)), info, "image prompt") }) });
          break;
        } catch (err) { if (err.status !== 400 || again) throw err.message === "resend" ? new Error("That did not arrive. Try again.") : err; }   // a restart: seal it again
      }
      running = true;
      had = 0;
      pickModel();
      await follow();
    } catch (err) { say(err.message, true); }
    $("im-make").disabled = false;
  });
  $("im-model").addEventListener("change", modelChosen);
  $("im-style").addEventListener("change", styleChosen);
  $("im-older").addEventListener("click", () => load(true).catch((e) => say(e.message, true)));

  modelChosen(); styleChosen();
  watchLock();
  watchModel(true, IMAGES);
  if (location.hash === "#load") { history.replaceState(null, "", "/images"); pickModel(); }      // chosen from the menu, like Uncensored
  load().catch((e) => say(e.message, true));
  follow();
}

if (typeof document !== "undefined" && $("im-form")) page();
