// The assistant's tab. Everything it says is put on the page as text, never as HTML.
const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
const post = (path, body) => fetch(path, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
const LOOKED = { cluster_status: "the cluster", why_is_down: "what is wrong with", app_logs: "the log of", recent_changes: "recent changes",
  storage_status: "the disks", backup_status: "the backups", download_status: "the downloads", torrent_details: "the torrent",
  find_movie_releases: "other torrents for", find_episode_releases: "other torrents for", find_incident: "earlier problems:",
  list_files: "the files in", search_files: "files with", read_file: "the file" };
const EXAMPLES = ["Is everything ok?", "Which downloads are slow, and why?", "What changed since yesterday?"];
let page = null, timer = 0, drawn = "", busy = false, open = new Set();

function note(text) { $("ai-note").textContent = text; $("ai-note").hidden = !text; }

function step(s, key) {
  const box = el("details", "step"), about = Object.values(s.arguments || {}).join(", ").slice(0, 80);
  const what = (LOOKED[s.name] || "a tool that does not exist: " + s.name) + (about ? " " + about : "");
  box.append(el("summary", s.ok === null ? "working" : "", (s.ok === null ? "looking at " : s.ok ? "looked at " : "could not look at ") + what));
  if (s.text) box.append(el("pre", "", s.text));
  box.open = open.has(key);
  box.ontoggle = () => { if (box.open) open.add(key); else open.delete(key); };
  return box;
}

function answer(m) {
  const box = el("div", "theirs");
  m.steps.forEach((s, n) => box.append(step(s, m.id + ":" + n)));
  m.text.split("```").forEach((part, n) => {
    if (n % 2 === 0) { if (part.trim()) box.append(el("p", "", part.trim().replace(/\*\*/g, ""))); return; }
    const command = part.replace(/^(bash|sh|zsh|shell|console|text)?\n/, "").trim();
    if (!command) return;
    const c = el("div", "command");
    c.append(el("pre", "", command));
    if (!command.includes("\n")) { const b = el("button", "", "put in terminal"); b.onclick = () => page.putInTerminal(command); c.append(b); }
    box.append(c);
  });
  if (!m.done && !m.steps.some((s) => s.ok === null)) box.append(el("p", "working", ""));
  return box;
}

const clock = (t) => new Date(t * 1000).toLocaleTimeString("en-GB");
const plain = (v) => typeof v === "string" ? JSON.stringify(v) : String(v);

function feed(messages) {
  const box = $("feed"), atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 80 || !box.childNodes.length;
  const line = (time, cls, text) => { const d = el("div"); d.append(el("span", "time", (time ? clock(time) : "        ") + " "), el("span", cls, text)); return d; };
  const lines = [];
  for (const m of messages) {
    if (m.role === "user") { lines.push(line(m.at, "", "you: " + m.text)); continue; }
    for (const s of m.steps) {
      lines.push(line(s.at, "cmd", "$ " + [s.name, ...Object.entries(s.arguments || {}).map(([k, v]) => k + "=" + plain(v))].join(" ")));
      if (s.text) lines.push(el("div", s.ok ? "out" : "bad", s.text));
      lines.push(s.ok === null ? el("div", "working", "") : line(0, s.ok ? "time" : "bad", (s.ok ? "done" : "refused or failed") + " in " + s.took + " s"));
    }
    if (m.done) lines.push(line(0, "", "answer: " + m.text));
    else if (!m.steps.some((s) => s.ok === null)) lines.push(el("div", "working time", m.text ? "writing the answer " : "the model is thinking "));
  }
  box.replaceChildren(...(lines.length ? lines : [el("div", "out", "Nothing yet. Every tool the assistant uses shows up here, with its exact input and output.")]));
  if (atEnd) box.scrollTop = box.scrollHeight;
}

function draw(chat) {
  busy = chat.busy;
  $("ai-send").textContent = busy ? "stop" : "ask";
  note(chat.model ? "" : "The model is off or still starting.");
  const now = JSON.stringify(chat.messages);
  if (now === drawn) return;
  drawn = now;
  feed(chat.messages);
  const talk = $("talk"), atEnd = talk.scrollHeight - talk.scrollTop - talk.clientHeight < 80;
  talk.replaceChildren(...chat.messages.map((m) => m.role === "user" ? el("div", "mine", m.text) : answer(m)));
  if (!chat.messages.length) {
    const empty = el("div", "empty", "It can look at your homelab, not change it.");
    for (const q of EXAMPLES) { const b = el("button", "", q); b.onclick = () => ask(q); empty.append(b); }
    talk.append(empty);
  }
  if (atEnd) talk.scrollTop = talk.scrollHeight;
}

async function result(res) {
  if (res.status === 401) { closeAssistant(); page.locked(); return null; }
  const got = await res.json().catch(() => ({}));
  if (!res.ok) { note(typeof got.detail === "string" ? got.detail : "that did not work"); return null; }
  return got;
}

async function refresh() {
  clearTimeout(timer);
  const mine = page;
  if (!mine || document.hidden) return;
  try {
    const got = await result(await fetch("/api/ai", { credentials: "same-origin" }));
    if (page !== mine) return;
    if (got) draw(got);
  } catch { note("no connection"); }
  if (page) { clearTimeout(timer); timer = setTimeout(refresh, busy ? 700 : 5000); }
}

async function ask(text) {
  if (!text.trim() || busy) return;
  try {
    if (!await result(await post("/api/ai/ask", { text }))) return;
    $("question").value = ""; grow(); busy = true;
    await refresh();
    $("talk").scrollTop = $("talk").scrollHeight;
  } catch { note("no connection"); }
}

const grow = () => { const q = $("question"); q.style.height = "auto"; q.style.height = q.scrollHeight + "px"; };
$("question").addEventListener("input", grow);
$("question").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && matchMedia("(hover: hover)").matches) { e.preventDefault(); $("ask").requestSubmit(); } });
$("ask").onsubmit = async (e) => {
  e.preventDefault();
  if (busy) { try { await result(await post("/api/ai/stop")); } catch { note("no connection"); } } else await ask($("question").value);
};
$("ai-new").onclick = async () => { try { if (await result(await post("/api/ai/new"))) { open.clear(); await refresh(); } } catch { note("no connection"); } };
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });

export function openAssistant(hooks) { page = hooks; refresh(); }
export function closeAssistant() { page = null; clearTimeout(timer); }
export function clearAssistant() { closeAssistant(); $("talk").replaceChildren(); $("feed").replaceChildren(); $("question").value = ""; drawn = ""; busy = false; open.clear(); note(""); }
export function askAbout(text) { $("question").value = "What does this mean?\n\n" + text.slice(-6000); grow(); $("question").focus(); }
