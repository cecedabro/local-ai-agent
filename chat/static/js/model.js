// The Uncensored profile's loading bar (chat/SPEC.md §19). ES module; the texts and the maths have no DOM, for the tests.

const real = (st) => typeof st.progress === "number";

/** How full the bar is (0–100): the PC's real progress, else an estimate from earlier switches that slows down near the end. */
export function percent(st) {
  if (st.state === "ready") return 100;
  if (st.state !== "switching") return 0;
  if (real(st)) return Math.round(Math.min(Math.max(st.progress, 0), 0.99) * 100);
  if (!(st.expected_s > 0)) return 0;
  const r = Math.max(0, st.elapsed_s) / st.expected_s;
  return Math.round(r <= 1 ? r * 90 : 90 + 9 * (1 - Math.exp(-(r - 1))));
}

/** Seconds left: at the speed of this load once that says something, else from earlier switches. */
function secondsLeft(st) {
  if (real(st) && st.progress >= 0.15) return Math.round(st.elapsed_s * (1 - st.progress) / st.progress);
  return Math.round(st.expected_s - st.elapsed_s);
}

/** What the bar says, or "" when there is nothing to show. */
export function label(st) {
  const un = st.model === "uncensored";
  if (st.state === "ready") return un ? "" : "The uncensored model is not loaded. Your next message here loads it.";
  if (st.state === "waiting") return "Waiting for the current answer to finish…";
  if (st.state === "switching") {
    if (!un) return "The normal model is coming back…";
    if (st.stage === "stopping") return "Stopping the normal model…";
    if (st.stage === "starting") return "Model loaded, starting it up…";
    const left = secondsLeft(st);
const gb = (mb) => (mb / 1024).toFixed(1);
    const read = st.mb >= 100 ? `${gb(st.mb)}${st.total_mb ? ` of ${gb(st.total_mb)}` : ""} GB read, ` : "";
    return `Loading the uncensored model… ${read}${left > 0 ? `about ${left} s left` : "almost there"}`;
  }
  return st.detail || "The uncensored model is not available right now.";
}

let timer = null, on = false, busy = false, run = 0;

function draw(st) {
  const box = document.getElementById("model-load");
  if (!box) return;
  const text = label(st);
  box.hidden = !text;
  document.getElementById("model-load-text").textContent = text;
  const moving = st.state === "switching" || st.state === "waiting";
  const bar = box.querySelector(".bar");
  bar.hidden = !moving;
  bar.setAttribute("aria-valuenow", String(percent(st)));
  bar.firstElementChild.style.width = `${percent(st)}%`;
}

async function poll(pick) {
  clearTimeout(timer);
  const mine = ++run;
  let next = 15000;
  try {
    const res = await fetch("/api/model", { method: pick ? "POST" : "GET", headers: { "X-Coder": "1" } });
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

/** Follow the model while the Uncensored profile is open (looking never loads it). */
export function watchModel(want) {
  if (want === on) return;
  on = want;
  busy = false;
  clearTimeout(timer);
  if (on) poll(false);
  else { run++; const box = document.getElementById("model-load"); if (box) box.hidden = true; }
}

/** The person picked the profile, or sent a message there: load the model now. */
export function pickModel() {
  on = true;
  poll(true);
}
