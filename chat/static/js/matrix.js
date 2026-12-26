// The Uncensored profile's falling code (chat/SPEC.md §19, css/matrix.css). ES module.
// Kept light on purpose: one small canvas at 12 frames a second, nothing while the page is hidden, and one still
// picture for people who asked their device for less motion.
const GLYPHS = "ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄﾅﾆﾇﾈﾉﾊﾋﾌﾍﾎﾏﾐﾑﾒﾓﾔﾕﾖﾗﾘﾙﾚﾛﾜﾝ0123456789:.=*+<>";
const CELL = 18, FRAME = 1000 / 12;
const still = matchMedia("(prefers-reduced-motion: reduce)");
const root = document.documentElement;
let canvas = null, ctx = null, drops = [], raf = 0, last = 0;

const glyph = () => GLYPHS[Math.floor(Math.random() * GLYPHS.length)];

function size() {
  if (!canvas || (canvas.width === innerWidth && canvas.height === innerHeight)) return;
  canvas.width = innerWidth;
  canvas.height = innerHeight;
  ctx.font = `${CELL - 4}px ui-monospace, Menlo, monospace`;
  const rows = innerHeight / CELL;
  drops = Array.from({ length: Math.ceil(innerWidth / CELL) },
    (_, i) => drops[i] || { y: Math.random() * rows * 1.6 - rows * 0.6, v: 0.25 + Math.random() * 0.45 });
  if (still.matches) for (let i = 0; i < 90; i++) step();
}

function step() {
  ctx.globalCompositeOperation = "destination-out";       // older letters fade to nothing: the page shows through
  ctx.fillStyle = "rgba(0,0,0,.075)";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.globalCompositeOperation = "source-over";
  drops.forEach((d, i) => {
    const row = Math.floor(d.y);
    d.y += d.v;
    if (Math.floor(d.y) === row) return;                  // each letter is drawn once
    ctx.fillStyle = Math.random() < 0.12 ? "#d8ffe6" : "#3df07f";
    ctx.fillText(glyph(), i * CELL + 3, (row + 1) * CELL);
    if (row * CELL > canvas.height) { d.y = -Math.random() * 40; d.v = 0.25 + Math.random() * 0.45; }
  });
}

function tick(now) {
  raf = requestAnimationFrame(tick);                      // the browser itself pauses this in a hidden page
  if (now - last < FRAME) return;
  last = now;
  step();
}

function play() {
  cancelAnimationFrame(raf);
  if (canvas && !still.matches) raf = requestAnimationFrame(tick);
}

function paint() { if (canvas && root.dataset.theme !== "dark") root.dataset.theme = "dark"; }

/** Turn the look on or off (app.js setProfile). The theme you chose comes back when you leave the profile. */
export function matrix(on) {
  if (on === !!canvas) return;
  if (on) {
    canvas = document.createElement("canvas");
    canvas.className = "rain";
    canvas.setAttribute("aria-hidden", "true");
    document.body.append(canvas);
    ctx = canvas.getContext("2d");
    drops = [];
    size();
    const mine = canvas;
    setTimeout(() => mine.classList.add("on"), 30);
    paint();
    play();
  } else {
    cancelAnimationFrame(raf);
    canvas.remove();
    canvas = ctx = null;
    window.setTheme(root.dataset.themePref || "auto", false);
  }
}

const GLITCH = 950;                                      // ms, the longest animation of the glitch in matrix.css
let bars = null, over = 0;

/** Strips of broken code over the page, other ones every time. */
function strips() {
  const box = document.createElement("div");
  box.className = "glitch-bars";
  box.setAttribute("aria-hidden", "true");
  for (let i = 0; i < 9; i++) {
    const bar = document.createElement("i");
    bar.textContent = Array.from({ length: 90 }, glyph).join("");
    bar.style.top = `${(i + Math.random()) * 11}%`;
    bar.style.left = `${Math.random() * 70 - 20}%`;
    bar.style.width = `${25 + Math.random() * 60}%`;
    bar.style.height = `${3 + Math.random() ** 2 * 26}px`;
    bar.style.animationDelay = `${Math.round(Math.random() * 480)}ms`;
    box.append(bar);
  }
  return box;
}

function calm() {
  clearTimeout(over);
  bars?.remove();
  bars = null;
  root.classList.remove("glitch");
}

/** Do `change` (it opens an Uncensored chat) with a glitch: the old page tears away in strips. The promise is done when
 * `change` is. A browser that can't keep a picture of the old page only shakes the new one. Nothing extra with reduced
 * motion or in a hidden page. */
export function glitch(change) {
  if (still.matches || document.hidden) { change(); return Promise.resolve(); }
  const go = () => {
    calm();
    change();
    bars = strips();
    document.body.append(bars);
    root.classList.add("glitch");
    over = setTimeout(calm, GLITCH);
  };
  if (!document.startViewTransition) { go(); return Promise.resolve(); }
  const t = document.startViewTransition(go);
  t.ready.catch(() => {});                                // skipped (hidden meanwhile, another one started): `go` still runs
  return t.updateCallbackDone;
}

addEventListener("resize", size);
still.addEventListener("change", play);
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => setTimeout(paint, 0));   // after theme.js
