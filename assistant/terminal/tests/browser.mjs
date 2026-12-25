// The whole path in a real Chromium with a virtual passkey: set up the device, unlock, type, lock, unlock again.
// Run: make -C assistant terminal-browser-test   (CHROME_BIN picks the browser)
import { spawn, spawnSync } from "node:child_process";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const PORT = 8200 + Math.floor(Math.random() * 700), DPORT = 9300 + Math.floor(Math.random() * 600);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(what, fn, ms = 20000) {
  for (const end = Date.now() + ms; Date.now() < end; await sleep(150)) {
    try { const v = await fn(); if (v) return v; } catch { /* not yet */ }
  }
  throw new Error("timed out: " + what);
}

let out = "";
// Its own shell settings, so no question at startup eats what is typed: Ubuntu's /etc/zsh/zshrc runs compinit, which asks
// about folder permissions on GitHub's machines, and zsh without a .zshrc opens a first-run menu.
const ZDOTDIR = mkdtempSync(join(tmpdir(), "terminal-zsh-"));
writeFileSync(join(ZDOTDIR, ".zshenv"), "skip_global_compinit=1\n");
writeFileSync(join(ZDOTDIR, ".zshrc"), "PROMPT='ready %# '\n");
const app = spawn(join(HERE, "..", ".venv", "bin", "python"), [join(HERE, "dev.py"), String(PORT)],
  { env: { ...process.env, ZDOTDIR } });
app.stdout.on("data", (d) => (out += d)); app.stderr.on("data", (d) => (out += d));
const chrome = spawn(process.env.CHROME_BIN || "/usr/bin/google-chrome", ["--headless=new", "--no-sandbox", "--disable-gpu",
  `--remote-debugging-port=${DPORT}`, `--user-data-dir=${mkdtempSync(join(tmpdir(), "terminal-"))}`, "about:blank"], { stdio: "ignore" });
let failed = 0;
try {
  const code = await until("the app", () => /setup code: (\w+)/.exec(out)?.[1]);
  await until("healthz", async () => (await fetch(`http://localhost:${PORT}/healthz`)).ok);
  const target = await until("Chromium", async () => (await (await fetch(`http://127.0.0.1:${DPORT}/json`)).json()).find((t) => t.type === "page"));
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((r) => (ws.onopen = r));
  let id = 0; const waiting = {}, errors = [];
  ws.onmessage = (m) => {
    const j = JSON.parse(m.data);
    if (waiting[j.id]) waiting[j.id](j);
    if (j.method === "Runtime.exceptionThrown") errors.push(j.params.exceptionDetails.exception?.description || j.params.exceptionDetails.text);
    if (j.method === "Log.entryAdded" && j.params.entry.level === "error") errors.push(j.params.entry.text);
  };
  const cmd = (method, params = {}) => new Promise((r) => { waiting[++id] = r; ws.send(JSON.stringify({ id, method, params })); })
    .then((j) => { if (j.error) throw new Error(method + ": " + j.error.message); return j.result; });
  const ev = async (expression) => (await cmd("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true, userGesture: true })).result.value;
  const screen = () => ev("fetch('/api/screen').then((r) => r.text())");
  const visible = (el) => ev(`!document.getElementById("${el}").hidden`);

  for (const d of ["Runtime", "Page", "Log", "WebAuthn"]) await cmd(d + ".enable");
  await cmd("WebAuthn.addVirtualAuthenticator", { options: { protocol: "ctap2", transport: "internal", hasResidentKey: true,
    hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true } });
  await cmd("Page.navigate", { url: `http://localhost:${PORT}/` });
  await until("the sign-in page", () => visible("signin"));
  console.log("ok   locked at first");
  await ev(`document.getElementById("show-setup").click(); document.getElementById("code").value="${code}"; document.querySelector("#setup button").click()`);
  await until("the terminal after setup", () => visible("app"));
  console.log("ok   passkey added and unlocked");
  await until("a prompt", async () => (await screen()).includes("ready"));
  await cmd("Input.insertText", { text: "echo $((40+2))x" });
  await cmd("Input.dispatchKeyEvent", { type: "keyDown", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, text: "\r" });
  await until("the answer", async () => (await screen()).includes("42x"));
  console.log("ok   typed a command");
  // every column and row is inside the page, at the widths and heights of real phones, upright and on their side
  for (const [width, height] of [[375, 600], [390, 664], [393, 760], [402, 874], [430, 350], [844, 390]]) {
    await cmd("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 2, mobile: true });
    await sleep(300);
    const over = await ev(`(() => { const a = document.querySelector(".xterm-screen").getBoundingClientRect(),
      b = document.getElementById("screen").getBoundingClientRect(); return [a.right - b.right, a.bottom - b.bottom, a.width]; })()`);
    if (over[0] > 0 || over[1] > 0 || over[2] < width * 0.9) throw new Error(`does not fit at ${width}x${height}: ${over}`);
  }
  await cmd("Emulation.clearDeviceMetricsOverride");
  console.log("ok   fits the page");
  // the assistant: a question, its answer, the live view, a command back into the terminal without Enter
  const text = (id) => ev(`document.getElementById("${id}").innerText`);
  const click = (id) => ev(`document.getElementById("${id}").click()`);
  const ask = (q) => ev(`document.getElementById("question").value = ${JSON.stringify(q)}; document.getElementById("ask").requestSubmit()`);
  await click("tab-ai");
  await until("the examples", async () => (await text("talk")).includes("Is everything ok?"));
  await ask("why is Dune slow?");
  await click("tab-live");
  await until("the running tool", async () => (await text("feed")).includes('$ torrent_details title="Dune"'));
  await until("its output", async () => (await text("feed")).includes("done in 1.2 s"));
  await click("tab-ai");
  await until("the answer", async () => (await text("talk")).includes("no seeders") && (await text("talk")).includes("Safely Drain"));
  if (!await ev(`document.querySelector("a.cite")?.href === "https://kubernetes.io/docs/tasks/drain/" && document.querySelector(".step summary").innerText === "thought for 1s"`)) throw new Error("no source or thought");
  if (!await ev(`(() => { const t = [...document.querySelectorAll(".theirs")].at(-1); return t.querySelector("strong")?.innerText === "no seeders" && t.querySelector("h3")?.innerText === "What you can do"
    && t.querySelectorAll(".item").length === 3 && t.querySelectorAll("td").length === 2 && !/[*#|]/.test(t.innerText); })()`)) throw new Error("markdown is not shown as text with form");
  await ev(`[...document.querySelectorAll(".command button")].at(-1).click()`);
  await until("the command in the terminal", async () => visible("terminal") && (await screen()).includes("kubectl -n media get pod"));
  if (/kubectl -n media get pod[^]*\n[^\n]*ready/.test(await screen())) throw new Error("the command ran by itself");
  await cmd("Input.dispatchKeyEvent", { type: "keyDown", key: "c", code: "KeyC", windowsVirtualKeyCode: 67, modifiers: 2 });
  await cmd("Input.dispatchKeyEvent", { type: "keyUp", key: "c", code: "KeyC", windowsVirtualKeyCode: 67, modifiers: 2 });
  console.log("ok   assistant: question, live view, command in the terminal");
  // letters come one by one, with something moving while it thinks
  await click("tab-ai"); await click("ai-new"); await sleep(300); await ask("why is Dune slow?");
  await until("thinking", async () => (await text("talk")).includes("thinking") && ev(`!!document.querySelector("#talk .spin")`));
  const spins = new Set(), sizes = new Set();
  for (let n = 0; n < 40; n++) { spins.add(await ev(`document.querySelector("#talk .spin")?.textContent`)); sizes.add(await ev(`document.querySelector(".theirs > div:last-child")?.innerText.length`)); await sleep(100); }
  if (spins.size < 5 || sizes.size < 12) throw new Error(`nothing moves: ${spins.size} ${sizes.size}`);
  console.log("ok   assistant: thinks, types letter by letter, names its source");
  // a change: the card, and no approval by a tap that came too early
  await ask("restart evil radarr");
  await until("the card", () => ev(`document.querySelector("#cards h2")?.innerText === "restart radarr"`));
  if (await ev(`(() => { const b = document.getElementById("approve"); b.click(); return !b.disabled; })()`)) throw new Error("approve worked at once");
  await until("the button", () => ev(`!document.getElementById("approve").disabled`));
  await click("approve");
  await until("the result", async () => (await text("cards")).includes("done: restart radarr") && (await text("talk")).includes("Radarr runs again."));
  console.log("ok   assistant: card, approve, result");
  // files: into a folder, a file with a quote in its name, back into the terminal without Enter
  const open = (name) => ev(`[...document.querySelectorAll("#file .entry")].find((b) => b.querySelector(".name").innerText.startsWith(${JSON.stringify(name)})).click()`);
  await click("tab-files");
  for (const name of ["repos", "homelab", "it's"]) { await until(name, () => ev(`[...document.querySelectorAll("#file .entry .name")].some((x) => x.innerText.startsWith(${JSON.stringify(name)}))`)); await open(name); }
  await until("the file", async () => (await text("file")).includes("Title"));
  if (!await ev(`document.querySelector("#file h2")?.innerText === "Title" && document.querySelector("#file pre.code")?.innerText === "ls" && [...document.querySelectorAll("#file .file-text a")].map((a) => a.href).join() === ",https://example.org/"`)) throw new Error("the file is not shown right");
  await ev(`[...document.querySelectorAll(".file-bar button")].find((b) => b.innerText === "edit in terminal").click()`);
  await until("the editor command", async () => visible("terminal") && (await screen()).includes("nano ~/repos/'homelab/it'\\''s here.md'"));
  await cmd("Input.dispatchKeyEvent", { type: "keyDown", key: "c", code: "KeyC", windowsVirtualKeyCode: 67, modifiers: 2 });
  await cmd("Input.dispatchKeyEvent", { type: "keyUp", key: "c", code: "KeyC", windowsVirtualKeyCode: 67, modifiers: 2 });
  await click("tab-files");
  await ev(`document.querySelectorAll("#crumbs button")[2].click()`);
  await until("the folder again", () => ev(`document.querySelectorAll("#file .entry").length === 2`));
  await open("evil");
  await until("the hostile file", async () => (await text("file")).split("onerror").length > 3);
  if (await ev(`document.title === "HACKED" || !!document.querySelector("#file img, #file script")`)) throw new Error("HTML from a file was used");
  console.log("ok   files: folders, a file, edit in terminal, hostile text stays text");
  await click("tab-ai");
  await click("ai-web");
  await ask("evil");
  if (await ev(`document.getElementById("ai-web").getAttribute("aria-pressed")`) !== "true") throw new Error("the web button does not stay on until the question is sent");
  await until("the hostile answer", async () => (await text("talk")).split("onerror").length > 3);
  await click("tab-live");
  if (await ev(`document.title === "HACKED" || !!document.querySelector("#ai img, #ai script, #live img, #live script, a[href^=javascript]")`)) throw new Error("HTML from the agent was used");
  console.log("ok   assistant: hostile text stays text");
  await click("tab-terminal");
  await ev(`document.getElementById("lock").click()`);
  await until("an empty talk after lock", () => ev(`!document.getElementById("app").checkVisibility() && document.getElementById("talk").childNodes.length + document.getElementById("feed").childNodes.length + document.getElementById("file").childNodes.length === 0`));
  await until("the lock", () => visible("signin"));
  if ((await ev("fetch('/api/screen').then((r) => r.status)")) !== 401) throw new Error("still open after lock");
  const expected = errors.splice(0).filter((e) => !e.includes("401"));
  if (expected.length) throw new Error("console errors: " + expected.join(" | "));
  await ev(`document.getElementById("login").click()`);
  await until("the terminal again", () => visible("app"));
  await until("the same session", async () => (await screen()).includes("42x"));
  console.log("ok   locked, unlocked, same session");
  if (errors.length) throw new Error("console errors: " + errors.join(" | "));
} catch (e) {
  failed = 1;
  const shown = spawnSync("tmux", ["-L", "terminal-dev", "capture-pane", "-p", "-t", "main"], { encoding: "utf8" });
  console.log("FAIL " + e.message + "\n--- screen\n" + (shown.stdout || shown.stderr || "") + "\n--- app\n"
    + out.split("\n").filter((l) => !l.includes("GET /api/screen")).join("\n"));
}
chrome.kill(); app.kill();
spawn("tmux", ["-L", "terminal-dev", "kill-server"]).on("error", () => {}).on("close", () => process.exit(failed));
