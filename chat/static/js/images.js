// Images in the app (chat/SPEC.md §22). ES module. Human-owned. app.js starts it; the chat stays where it is while Images is open. The text goes encrypted
// to Dewdrop's server (parcel), so Cloudflare in between can't read it. A job goes on when the page closes: the page only asks how far it is.
import { shrink } from "./photo.js";
import { lockInfo, parcel } from "./lock.js";
import { Glide, IMAGES, label, percent, pickModel, watchModel } from "./model.js";

const $ = (id) => document.getElementById(id);
const JSON_HEAD = { "Content-Type": "application/json", "X-Coder": "1" };
const DRAFT = "dewdrop-image-draft";            // sessionStorage: gone when the tab closes
const CHOICE = "dewdrop-image-form", CHOSEN = ["im-style", "im-model", "im-size", "im-count", "im-seconds"];      // localStorage: the last choices

/** The form as the server wants it: only what is filled in. */
export function form(v) {
  const out = { prompt: v.prompt.trim(), style: v.style, model: v.model, size: v.size, ...(v.seconds ? { seconds: Number(v.seconds) } : { count: Number(v.count) }) };
  for (const k of ["steps", "cfg", "seed"]) if (String(v[k]).trim() !== "") out[k] = Number(v[k]);
  if (v.photo) out.photo = v.photo;
  return out;
}

const STAGES = { loading: [1, "Loading the image model…"], preparing: [2, "Reading your text…"], sampling: [2, "Drawing…"], tiling: [2, "Turning it into a picture you can see…"],
  vae_decode: [2, "Turning it into a picture you can see…"], encoding: [2, "Finishing…"], saving: [3, "Encrypting and saving…"] };
const SWITCH = 4;                               // the part of the bar (%) for the PC changing models
/** What happens now: which of the four steps (sent, model, drawing, saved), the words, how far in all (0–100; null: nobody knows) and the seconds left
 * (null: not known). `st` is the server's estimate, made of the steps the engine really did; `model` is the last answer about the model on the PC. */
export function progress(st, model) {
  if (!STAGES[st.stage]) {                      // not with the engine yet
    const mine = model?.model === "image", busy = model && ["switching", "waiting"].includes(model.state);
    return { step: 1, text: (busy && label(model, IMAGES)) || "Waiting for the PC to start…", pct: mine && model.state === "switching" ? SWITCH * percent(model) / 100 : null, left: null };
  }
  let [step, text] = STAGES[st.stage];
  if (step < 3 && st.step > 0 && ["loading", "preparing", "sampling"].includes(st.stage)) [step, text] = [2, `Drawing: step ${st.step} of ${st.steps}`];
  if (st.video && step === 2) text += st.stage === "encoding" ? "" : " · you can close the page";
  return { step, text, pct: SWITCH + (100 - SWITCH) * (st.pct || 0) / 100, left: st.left_s ?? null };
}
/** Seconds in words: "1 min 20 s". */
export function time(s) {
  s = Math.max(0, Math.round(s));
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`;
}
/** The line under the bar. */
export function numbers(pct, left) {
  return [`${pct.toFixed(1)}%`, ...(left === null ? [] : [left >= 1.5 ? `about ${time(left)} left` : "almost there"])].join(" · ");
}
/** The PC's own meters in words; only what it told. */
export function meters(pc) {
  const out = [], has = (k) => typeof pc?.[k] === "number";
  if (has("gpu")) out.push(`Graphics card ${Math.round(pc.gpu)}%`);
  if (has("vram") && has("vram_total")) out.push(`${(pc.vram / 1024).toFixed(1)} of ${(pc.vram_total / 1024).toFixed(0)} GB`);
  if (has("watt")) out.push(`${Math.round(pc.watt)} W`);
  if (has("temp")) out.push(`${Math.round(pc.temp)} °C`);
  if (has("read") && pc.read >= 20) out.push(`reading ${pc.read >= 1000 ? `${(pc.read / 1000).toFixed(1)} GB` : `${Math.round(pc.read)} MB`}/s`);
  return out.join(" · ");
}
/** The model on the PC in a few words, for the top of the page: [kind, text]. */
export function pill(m) {
  if (m.state === "ready") return m.model === "image" ? ["ok", "Image model ready"] : ["idle", "Image model sleeps · Make wakes it"];
  if (m.state === "switching") return ["busy", m.model !== "image" ? "Chat model is coming back…" : typeof m.progress === "number" ? `Loading image model ${Math.round(percent(m))}%` : "Switching to the image model…"];
  if (m.state === "waiting") return ["busy", "Waiting for a chat answer…"];
  return ["bad", m.detail || "The PC can't be reached"];
}
/** The address of a picture for an <img>. It comes with fetch, so through the sealed channel (tunnel.js); an <img> by itself would ask outside it. */
export async function picture(id, part) {
  const r = await fetch(`/api/images/${id}/${part}`, { headers: { "X-Coder": "1" } });
  if (r.status === 423) { location.replace("/unlock"); throw new Error("locked"); }
  if (!r.ok) throw new Error("This image can't be opened.");
  return URL.createObjectURL(new Blob([await r.arrayBuffer()], { type: { image: "image/png", video: "video/mp4", thumb: "image/webp" }[part] }));
}
/** One line about an image. */
export function facts(image, options) {
  const s = image.settings, name = (list, id) => list.find((x) => x.id === id)?.label || id;
  return `${name(options.models, s.model)} · ${name(options.styles, s.style)} · ${s.edited ? "edited photo · " : ""}${s.video ? `${s.seconds} seconds · ` : ""}${s.width} × ${s.height} · ${s.steps} steps · cfg ${s.cfg} · seed ${s.seed}`;
}

async function api(path, opts = {}) {
  const r = await fetch(path, { ...opts, headers: opts.body ? JSON_HEAD : { "X-Coder": "1" } });
  if (r.status === 401) { location.href = "/login"; throw new Error("signed out"); }
  if (r.status === 423) { location.replace("/unlock"); throw new Error("locked"); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(data.error || "That did not work."), { status: r.status });
  return data;
}

/** Wire Images. `opened` and `closed` tell app.js to put the chat's colours and model bar away, and back. Returns {isOpen, open, close}, or null without it. */
export function setupImages({ opened, closed }) {
  const link = $("open-images");
  if (!link) return null;
  const body = document.body, isOpen = () => body.dataset.view === "images";
  const studio = $("im-form") ? make() : { opened() {}, closed() {} };
  const show = (on) => {
    if (on === isOpen()) return;
    if (on) body.dataset.view = "images"; else delete body.dataset.view;
    link.toggleAttribute("aria-current", on);
    if (on) opened();
    watchModel(on, IMAGES);
    if (on) studio.opened(); else { studio.closed(); closed(); }
  };
  const go = (on) => { if (on !== isOpen()) { history.pushState(null, "", on ? "/images" : "/"); show(on); } };
  IMAGES.heard = (m) => {
    studio.model = m;
    const [kind, text] = pill(m), p = $("im-pill");
    p.dataset.is = kind;
    if (p.textContent !== text) p.textContent = text;
    p.title = text;
  };
  link.addEventListener("click", (e) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey) return;            // a new tab, as with any link
    e.preventDefault();
    go(true);
  });
  addEventListener("popstate", () => show(location.pathname === "/images"));
  if (isOpen()) { delete body.dataset.view; show(true); }        // the address was /images
  return { isOpen, open: () => go(true), close: () => go(false) };
}

/** Everything inside the page. */
function make() {
  const options = JSON.parse($("images").dataset.options);
  const me = { model: null, opened, closed };
  const gone = new Set();                                               // deleted here: a list that was on its way can't bring them back
  let shown = [], loaded = false, open = null;
  let photo = "", before = null;                                        // the photo to edit (a data address), and the style and model of before it
  let filming = false;                                                  // the job is a video
  let timer = 0, tick = 0, round = 0, running = false, had = 0, count = 1, began = 0, sending = false;
  let glide = new Glide(), frame = 0, moved = 0, wrote = 0, ends = null, endsAt = 0, want = {}, shownNow = {};      // the moving bar and its numbers
  const calm = () => matchMedia("(prefers-reduced-motion:reduce)").matches;
  const visible = () => document.body.dataset.view === "images";
  const say = (text, bad = false) => { $("im-msg").textContent = text || ""; $("im-msg").classList.toggle("bad", bad); };

  // ---------------------------------------------------------------- the form
  /** Other choices in a menu; what was chosen stays, when it is there. */
  const fill = (id, list) => {
    const was = $(id).value;
    $(id).replaceChildren(...list.map(([value, text, title = ""]) => Object.assign(new Option(text, value), { title })));
    if (list.some(([v]) => v === was)) $(id).value = was;
  };
  /** Steps and cfg go to what the model needs, a video model has its own shapes and lengths, the style shows the text it adds. */
  const modelChosen = () => {
    const m = options.models.find((x) => x.id === $("im-model").value);
    $("im-model-about").textContent = $("im-model").title = `${m.label}: ${m.about}`;
    $("im-steps").value = m.steps;
    $("im-cfg").value = m.cfg;
    fill("im-size", (m.video ? m.sizes : options.sizes).map((s) => [s.id, s.id, `${s.width} × ${s.height}`]));
    if (m.video) fill("im-seconds", m.seconds.map((s) => [String(s), `${s} s`]));
    $("im-seconds").hidden = !m.video;
    $("im-count").hidden = m.video;
  };
  const styleChosen = () => {
    const s = options.styles.find((x) => x.id === $("im-style").value), added = s.text.replace("{prompt}", "").replace(/^[.,\s]+/, "").trim();
    $("im-style-text").textContent = added ? `This style adds: ${added}` : "This style adds nothing to your text.";
    $("im-model").disabled = !!s.model && !photo;
    if (s.model && s.model !== $("im-model").value) { $("im-model").value = s.model; modelChosen(); }
  };
  /** Edit this photo (a File, or an address), or none (null) again. Only some models can; the photo decides the shape. It stays for a next try. */
  const edit = async (from) => {
    const was = photo, can = (id) => options.models.find((m) => m.id === id)?.edit;
    photo = from ? await shrink(from) : "";
    if (photo && !was) {
      before = [$("im-style").value, $("im-model").value];
      $("im-style").value = options.styles.find((s) => !s.text.replace("{prompt}", "").trim())?.id || $("im-style").value;
      if (!can($("im-model").value)) $("im-model").value = options.models.find((m) => m.edit).id;
    } else if (!photo && was) [$("im-style").value, $("im-model").value] = before;
    for (const o of $("im-model").options) o.disabled = !!photo && !can(o.value);
    $("im-photo").hidden = !photo;
    if (photo) $("im-photo-img").src = photo; else $("im-photo-img").removeAttribute("src");
    $("im-size").hidden = !!photo;
    $("im-prompt").placeholder = photo ? "What should change? For example: give me a red hat" : words;
    styleChosen(); modelChosen();
    if (photo) $("im-prompt").focus();
  };
  const words = $("im-prompt").placeholder;
  const more = (on) => { $("im-more").hidden = !on; $("im-all").setAttribute("aria-expanded", String(on)); };
  const grow = () => { const t = $("im-prompt"); t.style.height = "auto"; t.style.height = `${Math.min(t.scrollHeight + 2, innerHeight * 0.3)}px`; };
  const keep = () => { try { sessionStorage.setItem(DRAFT, $("im-prompt").value); } catch { /* private mode */ } };

  const has = (id, v) => [...$(id).options].some((o) => o.value === v);
  const remember = () => { if (photo) return; try { localStorage.setItem(CHOICE, JSON.stringify(CHOSEN.map((id) => $(id).value))); } catch { /* private mode */ } };
  const recall = () => {
    try {
      const was = JSON.parse(localStorage.getItem(CHOICE)) || [];
      for (let twice = 0; twice < 2; twice++) { was.forEach((v, i) => { if (has(CHOSEN[i], v)) $(CHOSEN[i]).value = v; }); modelChosen(); }      // the model decides which shapes there are
    } catch { /* private mode */ }
  };

  // ---------------------------------------------------------------- the pictures
  const near = new IntersectionObserver((seen) => seen.filter((x) => x.isIntersecting).forEach(({ target: img }) => {
    near.unobserve(img);
    picture(img.dataset.id, "thumb").then((url) => { img.addEventListener("load", () => URL.revokeObjectURL(url), { once: true }); img.src = url; }).catch(() => {});
  }), { rootMargin: "400px" });
  const tile = (image, fresh) => {
    const b = document.createElement("button"), img = document.createElement("img");
    b.type = "button";
    b.className = fresh ? "fresh" : "";
    img.alt = image.prompt.slice(0, 200);
    img.addEventListener("load", () => b.classList.add("in"));
    img.dataset.id = image.id;
    b.append(img);
    if (image.settings.video) { b.dataset.video = `▶ ${image.settings.seconds} s`; b.setAttribute("aria-label", `Video: ${img.alt}`); }
    near.observe(img);
    b.addEventListener("click", () => view(image));
    return b;
  };
  const empty = () => { const d = document.createElement("div"); d.className = "making"; return d; };
  /** Only what changed: pictures that are there already don't blink. */
  const draw = () => {
    const have = new Map([...$("im-grid").children].filter((x) => x.dataset.id).map((x) => [Number(x.dataset.id), x]));
    const tiles = shown.map((image) => {
      const t = have.get(image.id) || tile(image, loaded);
      t.dataset.id = image.id;
      return t;
    });
    $("im-grid").replaceChildren(...Array.from({ length: running ? Math.max(0, count - had) : 0 }, empty), ...tiles);
    $("im-none").hidden = !loaded || shown.length > 0 || running;
    arrows();
  };
  async function load(older = false) {
    const d = await api(`/api/images${older && shown.length ? `?before=${shown.at(-1).id}` : ""}`);
    const rest = older || !shown.length ? [] : shown.filter((x) => d.images.length && x.id < d.images.at(-1).id);      // older ones that were opened stay
    shown = older ? [...shown, ...d.images] : [...d.images, ...rest];
    shown = shown.filter((x) => !gone.has(x.id));
    if (older || !rest.length) $("im-older").hidden = !d.more;
    draw();
    loaded = true;
    $("im-none").hidden = shown.length > 0 || running;
  }

  /** The question before deleting, in the place of the buttons: a phone's browser can hide or block its own pop-up. */
  const ask = (on) => {
    $("im-does").hidden = on;
    $("im-sure").hidden = !on;
    $("im-sure-text").textContent = on ? `Delete this ${open.settings.video ? "video" : "image"}? There is no backup: it is gone for good.` : "";
    $("im-gone").disabled = false;
    if (on) { $("im-keep").focus({ preventScroll: true }); $("im-sure").scrollIntoView({ block: "nearest" }); }
  };
  let big = "";                                                          // the address of the picture that is open
  const putAway = () => { $("im-big").removeAttribute("src"); if ($("im-play").hasAttribute("src")) { $("im-play").pause(); $("im-play").removeAttribute("src"); $("im-play").load(); } if (big) URL.revokeObjectURL(big); big = ""; };
  function view(image) {
    open = image;
    ask(false);
    const video = !!image.settings.video, part = video ? "video" : "image", at = $(video ? "im-play" : "im-big");
    putAway();
    $("im-play").hidden = !video;
    $("im-big").hidden = video;
    $("im-edit").hidden = video;
    $("im-view").setAttribute("aria-label", video ? "Video" : "Image");
    $("im-pic").classList.toggle("film", video);
    for (const [k, v] of [["--w", image.settings.width], ["--h", image.settings.height]]) $("im-pic").style.setProperty(k, String(Number(v) || 1024));      // its room, before it is there
    arrows();
    picture(image.id, part).then((blob) => {
      if (open !== image) { URL.revokeObjectURL(blob); return; }
      big = blob; at.src = blob;
      if (video && !calm()) at.play().catch(() => {});                   // you tapped it; where that isn't enough, the play button is there
    }).catch((e) => say(e.message, true));
    $("im-big").alt = image.prompt.slice(0, 200);
    $("im-play").setAttribute("aria-label", image.prompt.slice(0, 200));
    $("im-save").href = `/api/images/${image.id}/${part}`;
    $("im-save").download = `dewdrop-${image.id}.${video ? "mp4" : "png"}`;
    $("im-text").textContent = image.prompt;
    $("im-facts").textContent = facts(image, options);
    if (!$("im-view").open) $("im-view").showModal();
  }
  const close = () => $("im-view").close();
  const place = () => shown.findIndex((i) => i.id === open?.id);
  /** Which way you can go on; an arrow that goes away gives the keyboard to the other. */
  function arrows() {
    if (!open) return;
    const here = document.activeElement;
    $("im-prev").hidden = place() < 1;
    $("im-next").hidden = place() === shown.length - 1 && $("im-older").hidden;
    if (here?.hidden && here.classList.contains("im-go")) (here.id === "im-next" ? $("im-prev") : $("im-next")).focus();
  }
  async function next(by) {
    const from = open;
    if (by > 0 && place() === shown.length - 1 && !$("im-older").hidden) await load(true).catch(() => {});
    if (!open || open !== from) return;                                  // closed, or already further
    const x = shown[place() + by];
    if (!x) return;
    $("im-pic").dataset.from = by > 0 ? "right" : "left";
    view(x);
  }
  /** One finger sideways over the picture. Not while it is zoomed in, and not from a video's own controls. */
  function swipes(box) {
    let from = null;
    box.addEventListener("touchstart", (e) => {
      const t = e.touches[0], low = box.getBoundingClientRect().bottom - t.clientY < 64;
      from = e.touches.length > 1 || (visualViewport?.scale || 1) > 1.05 || (low && !$("im-play").hidden) ? null : [t.clientX, t.clientY];
    }, { passive: true });
    box.addEventListener("touchcancel", () => { from = null; });
    box.addEventListener("touchend", (e) => {
      if (!from) return;
      const t = e.changedTouches[0], x = t.clientX - from[0], y = t.clientY - from[1];
      from = null;
      if (Math.abs(x) > 45 && Math.abs(x) > 1.5 * Math.abs(y)) next(x < 0 ? 1 : -1);
    });
  }

  // ---------------------------------------------------------------- the job
  const STEPS = [...$("im-steps-list").children];
  /** The card: step 0–3 runs, all before it are done; 4 is finished. */
  const card = (step, text, pct, state = "busy", secs = null, pc = null) => {
    $("im-job").hidden = false;
    $("im-job").dataset.is = state;
    $("im-hide").hidden = state === "busy";
    $("im-orb").dataset.phase = state === "busy" ? "writing" : "idle";
    if ($("im-load-text").textContent !== text) $("im-load-text").textContent = text;
    STEPS.forEach((li, i) => { li.className = i < step ? "done" : i === step ? (state === "busy" ? "now" : "failed") : ""; });
    const bar = $("im-bar");
    bar.hidden = state !== "busy";
    bar.classList.toggle("unknown", pct === null);
    const t = performance.now() / 1000;
    if (state !== "busy" || pct === null) {
      cancelAnimationFrame(frame);
      frame = 0;
      bar.removeAttribute("aria-valuenow");
      $("im-num").textContent = "";
      $("im-live").textContent = state === "busy" ? meters(pc) : "";
      return;
    }
    glide.heard(pct, t, 99.5);
    if (secs === null) ends = null;
    else { const guess = ends === null ? secs : ends - (t - endsAt); ends = guess + (secs - guess) * 0.25; endsAt = t; }        // counts down; a new estimate bends it, never jumps
    want = pc || {};
    if (!frame) { moved = t; move(); }
  };
  /** One picture of the moving bar; the numbers under it ten times a second, or once for who wants less movement. */
  const move = () => {
    const t = performance.now() / 1000, dt = t - moved, at = glide.step(t, dt), bar = $("im-bar");
    moved = t;
    bar.firstElementChild.style.width = `${at.toFixed(2)}%`;
    for (const k of Object.keys(shownNow)) if (typeof want[k] !== "number") delete shownNow[k];
    for (const [k, v] of Object.entries(want)) if (typeof v === "number") shownNow[k] = k in shownNow ? shownNow[k] + (v - shownNow[k]) * Math.min(1, dt * 3) : v;
    if (t - wrote >= (calm() ? 1 : 0.1)) {
      wrote = t;
      bar.setAttribute("aria-valuenow", String(Math.round(at)));
      $("im-num").textContent = numbers(at, ends === null ? null : ends - (t - endsAt));
      $("im-live").textContent = meters(shownNow);
    }
    frame = requestAnimationFrame(move);
  };
  const clock = () => { $("im-time").textContent = `${Math.max(0, Math.round((performance.now() - began) / 1000))} s`; };
  const start = (elapsed = 0) => {
    glide = new Glide();
    ends = null;
    want = {};
    shownNow = {};
    $("im-bar").firstElementChild.style.width = "0%";
    began = performance.now() - elapsed * 1000;
    clock();
    clearInterval(tick);
    tick = setInterval(clock, 1000);
  };
  const button = () => {
    const b = $("im-make");
    b.disabled = sending;
    b.textContent = running ? "Stop" : "Make";
    b.classList.toggle("primary", !running);
    const side = $("im-side");
    if (running) { side.textContent = "making…"; side.dataset.is = "busy"; } else if (side.dataset.is === "busy") {
      side.textContent = visible() ? "" : "ready";
      side.dataset.is = visible() ? "" : "ready";
    }
  };

  /** How far the running job is. */
  async function follow() {
    clearTimeout(timer);
    const mine = ++round;                                              // the newest question is the only one that goes on
    let st;
    try { st = await api("/api/images/now"); } catch {
      if (mine !== round) return;
      if (running) { card(1, "No connection to Dewdrop. Trying again…", null); timer = setTimeout(follow, 2000); }
      return;
    }
    if (mine !== round || sending) return;
    const was = running, before = had;
    running = st.running;
    if (running) {
      count = st.count;
      had = st.made.length;
      if (!was) start(st.elapsed_s);                                   // the page was opened while it runs
      filming = !!st.video;
      const p = progress(st, me.model);
      card(p.step, p.text + (had ? ` · ${had} of ${count} ready` : ""), p.pct, "busy", p.left, st.pc || (me.model?.state === "switching" ? me.model.pc : null));
      if (!was || had > before) { if (had > before) await load().catch(() => {}); else draw(); }
      if (mine !== round) return;
      timer = setTimeout(follow, document.hidden || !visible() ? 2500 : 500);
    } else if (was) {
      clearInterval(tick);
      const made = st.made.length, took = Math.round(st.elapsed_s || 0);
      had = 0;
      await load().catch((e) => say(e.message, true));
      draw();
      if (st.error) card(Math.max(0, STEPS.findIndex((li) => li.className === "now")), st.error, null, st.error === "Stopped." ? "stopped" : "failed");
      else {
        $("im-job").hidden = true;
        say(`${made > 1 ? `${made} images` : filming ? "Your video is" : "Your image is"} ready, in ${took} seconds.`);
      }
      if (made) $("im-scroll").scrollTo({ top: 0, behavior: calm() ? "auto" : "smooth" });
    }
    button();
  }

  async function submit() {
    if (sending) return;
    if (running) { $("im-make").disabled = true; await api("/api/images/stop", { method: "POST" }).catch(() => {}); return follow(); }
    const wish = form({ prompt: $("im-prompt").value, style: $("im-style").value, model: $("im-model").value, size: $("im-size").value,
      count: $("im-count").value, seconds: $("im-seconds").hidden ? "" : $("im-seconds").value, steps: $("im-steps").value, cfg: $("im-cfg").value, seed: $("im-seed").value, photo: photo.split(",")[1] });
    if (!wish.prompt) { say(photo ? "Say what should change first." : "Describe it first.", true); $("im-prompt").focus(); return; }
    say("");
    more(false);
    remember();
    sending = true;
    count = wish.count || 1;
    filming = !!wish.seconds;
    had = 0;
    $("im-job-prompt").textContent = wish.prompt;
    start();
    card(0, photo ? "Encrypting and sending your photo…" : "Encrypting and sending your text…", null);
    $("im-scroll").scrollTo({ top: 0, behavior: calm() ? "auto" : "smooth" });
    button();
    try {
      for (let again = 0; ; again++) {
        const info = await lockInfo();
        try {
          await api("/api/images", { method: "POST", body: JSON.stringify({ sealed: await parcel(new TextEncoder().encode(JSON.stringify(wish)), info, "image prompt") }) });
          break;
        } catch (err) { if (err.status !== 400 || again) throw err.message === "resend" ? new Error("That did not arrive. Try again.") : err; }   // a restart: seal it again
      }
      running = true;
      sending = false;
      draw();
      button();
      if (visible()) pickModel();
      await follow();
    } catch (err) {                                                    // your text stays in the box
      sending = false;
      clearInterval(tick);
      $("im-job").hidden = true;
      say(err.message, true);
      if (err.status === 409) follow();                                // one is being made already, on another device
    }
    button();
  }

  // ---------------------------------------------------------------- wiring
  $("im-form").addEventListener("submit", (e) => { e.preventDefault(); submit(); });
  $("im-prompt").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !matchMedia("(pointer:coarse)").matches) { e.preventDefault(); if (!running) submit(); } });
  $("im-prompt").addEventListener("input", () => { keep(); grow(); });
  $("im-model").addEventListener("change", () => { modelChosen(); say($("im-model").title); });
  $("im-style").addEventListener("change", styleChosen);
  $("im-add").addEventListener("click", () => $("im-file").click());
  $("im-file").addEventListener("change", () => { const [f] = $("im-file").files; $("im-file").value = ""; if (f) edit(f).catch((e) => say(e.message, true)); });
  $("im-photo-off").addEventListener("click", () => edit(null));
  $("im-edit").addEventListener("click", async () => {
    if (!big) return;                                                  // it is still being opened
    try { await edit(big); $("im-prompt").value = ""; keep(); grow(); close(); $("im-prompt").focus(); } catch (e) { close(); say(e.message, true); }
  });
  $("im-all").addEventListener("click", () => more($("im-more").hidden));
  $("im-hide").addEventListener("click", () => { $("im-job").hidden = true; });
  $("im-older").addEventListener("click", () => load(true).catch((e) => say(e.message, true)));
  $("im-view").addEventListener("close", () => { open = null; putAway(); delete $("im-pic").dataset.from; });
  $("im-view").addEventListener("click", (e) => { if (e.target === $("im-view")) close(); });
  $("im-view").addEventListener("keydown", (e) => { if (e.key === "ArrowRight") next(1); else if (e.key === "ArrowLeft") next(-1); });
  $("im-close").addEventListener("click", close);
  $("im-prev").addEventListener("click", () => next(-1));
  $("im-next").addEventListener("click", () => next(1));
  swipes($("im-pic"));
  $("im-again").addEventListener("click", () => {
    const s = open.settings, needs = s.edited && !photo;
    if (photo && !s.edited) edit(null);
    $("im-prompt").value = open.prompt;
    for (const [id, v] of [["im-style", s.style], ["im-model", s.model]]) if (has(id, v)) $(id).value = v;
    styleChosen(); modelChosen();
    for (const [id, v] of [["im-size", s.size], ["im-seconds", String(s.seconds)]]) if (has(id, v)) $(id).value = v;
    $("im-steps").value = s.steps; $("im-cfg").value = s.cfg; $("im-seed").value = s.seed;
    close();
    keep(); grow(); more(true);
    say(needs ? "This was an edited photo: add the photo again, it is not kept." : "The seed is filled in too: empty it for a new variation.");
    $("im-prompt").focus();
  });
  $("im-delete").addEventListener("click", () => ask(true));
  $("im-keep").addEventListener("click", () => { ask(false); $("im-delete").focus({ preventScroll: true }); });
  $("im-gone").addEventListener("click", async () => {
    if (!open) return;
    const id = open.id;
    $("im-gone").disabled = true;
    try {
      await api(`/api/images/${id}`, { method: "DELETE" });
      gone.add(id);
      shown = shown.filter((x) => x.id !== id);
      draw();
      if (open?.id === id) close();
    } catch (e) {                                                      // still there: say so where you are looking
      if (open?.id === id) { $("im-sure-text").textContent = `Not deleted: ${e.message}`; $("im-gone").disabled = false; } else say(e.message, true);
    }
  });

  function opened() {
    const side = $("im-side");
    if (side.dataset.is === "ready") { side.textContent = ""; side.dataset.is = ""; }
    grow();
    load().catch((e) => say(e.message, true));                          // also the ones a chat made since the last time
    follow();
    if (matchMedia("(pointer:fine)").matches) $("im-prompt").focus();
  }
  function closed() { if ($("im-view").open) close(); }

  try { $("im-prompt").value = sessionStorage.getItem(DRAFT) || ""; } catch { /* private mode */ }
  recall();
  modelChosen(); styleChosen();
  button();                                                            // from here on Make works
  follow();                                                            // a job of before a reload shows in the sidebar too
  return me;
}
