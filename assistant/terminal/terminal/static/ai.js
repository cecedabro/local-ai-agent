// The assistant's tab: the talk, the live view of its steps, and the card that asks for the owner's yes.
//
// How it works: refresh() asks the server for the whole chat, a few times a second while the assistant is busy, and draw() puts
// on the page what changed. The server is always right; this file only remembers how things are shown.
// Everything the assistant says is put on the page as text, never as HTML.
import { blocks, el, link } from "./text.js";
const $ = (id) => document.getElementById(id);
const post = (path, body) =>
  fetch(path, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
const calm = matchMedia("(prefers-reduced-motion: reduce)");
// tool name -> [while it runs, when it is done], followed by what it was asked
const DOING = {
  cluster_status: ["checking the cluster", "checked the cluster"],
  why_is_down: ["finding out what is wrong with", "checked what is wrong with"],
  app_commands: ["looking up the commands for", "looked up the commands for"],
  app_logs: ["reading the log of", "read the log of"],
  recent_changes: ["looking up recent changes", "looked up recent changes"],
  storage_status: ["checking the disks", "checked the disks"],
  backup_status: ["checking the backups", "checked the backups"],
  download_status: ["checking the downloads", "checked the downloads"],
  torrent_details: ["checking the torrent", "checked the torrent"],
  find_movie_releases: ["searching other torrents for", "searched other torrents for"],
  find_episode_releases: ["searching other torrents for", "searched other torrents for"],
  find_incident: ["searching earlier problems:", "searched earlier problems:"],
  list_files: ["listing the files in", "listed the files in"],
  search_files: ["searching the files for", "searched the files for"],
  read_file: ["reading the file", "read the file"],
  search_docs: ["searching the documentation:", "searched the documentation:"],
  web_search: ["searching the web:", "searched the web:"],
  read_page: ["reading the page", "read the page"],
};
// tools that search get the moving radar, the others the turning dots
const SEARCH = new Set([
  "find_movie_releases",
  "find_episode_releases",
  "search_docs",
  "web_search",
  "find_incident",
  "search_files",
]);
const EXAMPLES = [
  "Is everything ok?",
  "Which downloads are slow, and why?",
  "How do I see what fills up a disk?",
  "Restart radarr",
];
let page = null,
  timer = 0,
  busy = false,
  open = new Set(),
  shownCard = { id: "", at: 0 },
  feedDrawn = "",
  cardsDrawn = "";
const nodes = new Map(); // message id -> { json, node }
const typed = new Map(); // text id -> how many letters are on the page
let typing = []; // { key, text, paint }: texts that are still being typed

function note(text) {
  $("ai-note").textContent = text;
  $("ai-note").hidden = !text;
}

// ---- the moving parts: one clock for all of them, so they never jump when a part of the page is drawn again
const DOTS = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏";
const radar = (n) => {
  const at = n % 10 < 5 ? n % 10 : 10 - (n % 10);
  return "[" + " ".repeat(at) + "=" + " ".repeat(5 - at) + "]";
};
const frame = () => Math.floor(performance.now() / 90);
const spin = (kind) => {
  const s = el("span", "spin", calm.matches ? "*" : kind === "radar" ? radar(frame()) : DOTS[frame() % 10]);
  s.dataset.kind = kind;
  s.setAttribute("aria-hidden", "true");
  return s;
};
let clockwork = 0,
  lastTick = 0;
// Runs before every frame of the screen, only while something moves: the spinners, the seconds and the texts being typed.
function tick(now) {
  clockwork = 0;
  if (!page) return;
  const live = document.querySelectorAll("#ai .spin, #live .spin, #ai .secs, #live .secs");
  const talk = $("talk"),
    atEnd = talk.scrollHeight - talk.scrollTop - talk.clientHeight < 80;
  if (now - lastTick > 85) {
    lastTick = now;
    for (const s of live) {
      if (s.dataset.since) s.textContent = Math.max(0, Math.round(Date.now() / 1000 - s.dataset.since)) + "s";
      else if (!calm.matches) s.textContent = s.dataset.kind === "radar" ? radar(frame()) : DOTS[frame() % 10];
    }
  }
  typing = typing.filter((t) => {
    const at = typed.get(t.key) || 0,
      left = t.text.length - at;
    if (left <= 0) return false;
    // letter by letter, about 90 a second, and faster when the model is far ahead, so it never lags more than a second or so
    const next = calm.matches ? t.text.length : Math.min(t.text.length, at + Math.max(1, Math.ceil(left / 45)));
    typed.set(t.key, next);
    t.paint(t.text.slice(0, next), next < t.text.length);
    return next < t.text.length;
  });
  if (atEnd && (typing.length || busy)) talk.scrollTop = talk.scrollHeight;
  if (typing.length || live.length) run();
}
const run = () => {
  if (!clockwork) clockwork = requestAnimationFrame(tick);
};
// Shows a text letter by letter. paint(part, more) draws it; the text may grow while we type. live: false shows it at once.
function type(key, text, live, paint) {
  if (!typed.has(key)) typed.set(key, live && !calm.matches ? 0 : text.length);
  typed.set(key, Math.min(typed.get(key), text.length));
  typing = typing.filter((t) => t.key !== key);
  paint(text.slice(0, typed.get(key)), typed.get(key) < text.length);
  if (typed.get(key) < text.length) typing.push({ key, text, paint });
}
const since = (at) => {
  const s = el("span", "secs", "");
  s.dataset.since = at;
  s.textContent = Math.max(0, Math.round(Date.now() / 1000 - at)) + "s";
  return s;
};

// ---- one answer
// One step as a line: a thought or a tool. When it is done it can be opened to see the details.
function step(s, key, live) {
  if (s.kind === "thought" && s.ok === null) {
    const box = el("div"),
      line = el("div", "doing");
    line.append(spin("dots"), " thinking ", since(s.at));
    box.append(line);
    if (s.text.trim()) {
      const t = el("div", "thoughts"),
        span = el("span");
      t.append(span);
      box.append(t);
      type(key, s.text.trim(), live, (x) => {
        span.textContent = x;
      });
    }
    return box;
  }
  const about = Object.entries(s.arguments || {})
    .filter(([k]) => k !== "reason")
    .map(([, v]) => v)
    .join(", ")
    .slice(0, 80);
  const [now, then] =
    DOING[s.name] || (s.card ? ["waiting for your answer:", "asked you:"] : ["using " + s.name, "used " + s.name]);
  if (s.ok === null) {
    const line = el("div", "doing");
    line.append(spin(SEARCH.has(s.name) ? "radar" : "dots"), " " + now + (about ? " " + about : "") + " ", since(s.at));
    return line;
  }
  const box = el("details", "step"),
    sum = el("summary");
  if (s.kind === "thought") sum.append("thought for " + Math.max(1, Math.round(s.took)) + "s");
  else
    sum.append(
      el("span", s.ok ? "good" : "wrong", s.ok ? "✓ " : "✗ "),
      (s.ok ? then : "did not work: " + then) + (about ? " " + about : ""),
    );
  box.append(sum);
  if (s.text) box.append(el("pre", "", s.text.trim()));
  box.open = open.has(key);
  box.ontoggle = () => {
    if (box.open) open.add(key);
    else open.delete(key);
  };
  return box;
}

// The answer: text, commands with a button, and the sources under it. more: it is still being typed.
function said(box, text, more, m, sources) {
  const parts = [];
  text.split("```").forEach((part, n) => {
    if (n % 2 === 0) {
      parts.push(...blocks(part, sources));
      return;
    }
    const unsure = part.startsWith("unchecked\n"),
      command = part.replace(/^(unchecked|bash|sh|zsh|shell|console|text)?\n/, "").trim();
    if (!command) return;
    const c = el("div", "command");
    if (unsure) c.append(el("div", "unsure", "! not looked up, may be wrong: read it before you run it"));
    c.append(el("pre", "", command));
    if (m.done && !more && !command.includes("\n")) {
      const b = el("button", "", "put in terminal");
      b.onclick = () => page.putInTerminal(command);
      c.append(b);
    }
    parts.push(c);
  });
  if (more || !m.done) {
    const last = parts.at(-1) || parts[parts.push(el("p")) - 1];
    (last.className === "item" ? last.lastChild : last).classList.add("caret");
  }
  if (m.done && !more) {
    // without numbers in the answer: what it opened, said as such
    const cited = sources.filter((s) => text.includes("[" + s.n + "]")),
      used = cited.length ? cited : sources.slice(0, 4);
    if (used.length) {
      const list = el("div", "sources", cited.length ? "sources" : "looked at, but the answer does not say where it used them");
      for (const s of used) {
        let host = "";
        try {
          host = new URL(s.url).hostname;
        } catch {
          /* shown without it */
        }
        list.append(link(s.url, "", el("b", "", "[" + s.n + "] "), s.title + " · " + host));
      }
      parts.push(list);
    }
  }
  box.replaceChildren(...parts);
}

// A whole answer: its steps and then its text.
function answer(m, live) {
  const box = el("div", "theirs"),
    sources = m.steps.flatMap((s) => s.sources || []);
  m.steps.forEach((s, n) => box.append(step(s, m.id + ":" + n, live)));
  if (m.text.trim() || m.done) {
    const text = el("div");
    box.append(text);
    type(m.id + ":text", m.text, live, (t, more) => said(text, t, more, m, sources));
  }
  return box;
}

// ---- the live view
const clock = (t) => new Date(t * 1000).toLocaleTimeString("en-GB");
const plain = (v) => (typeof v === "string" ? JSON.stringify(v) : String(v));

// The live view: everything the assistant thought, asked and got, like the log of a terminal.
function feed(messages) {
  const box = $("feed"),
    atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 80 || !box.childNodes.length;
  const line = (time, cls, text) => {
    const d = el("div");
    d.append(el("span", "time", (time ? clock(time) : "        ") + " "), el("span", cls, text));
    return d;
  };
  const wait = (text, kind = "dots") => {
    const d = el("div", "time");
    d.append("         ", spin(kind), " " + text);
    return d;
  };
  const lines = [];
  for (const m of messages) {
    if (m.role === "user") {
      lines.push(line(m.at, "", "you: " + m.text));
      continue;
    }
    for (const s of m.steps) {
      if (s.kind === "thought") {
        lines.push(line(s.at, "thought", s.text.trim() ? "# " + s.text.trim() : "#"));
        if (s.ok === null) lines.push(wait("thinking"));
        continue;
      }
      lines.push(
        line(s.at, "cmd", "$ " + [s.name, ...Object.entries(s.arguments || {}).map(([k, v]) => k + "=" + plain(v))].join(" ")),
      );
      if (s.text) lines.push(el("div", s.ok === false ? "bad" : "out", s.text));
      lines.push(
        s.ok === null
          ? wait(s.card ? "waiting for your answer" : "running", SEARCH.has(s.name) ? "radar" : "dots")
          : line(0, s.ok ? "time" : "bad", (s.ok ? "done" : "refused or failed") + " in " + s.took + " s"),
      );
    }
    if (m.done) lines.push(line(0, "", "answer: " + m.text));
    else if (!m.steps.some((s) => s.ok === null)) lines.push(wait("writing the answer"));
  }
  box.replaceChildren(
    ...(lines.length
      ? lines
      : [
          el(
            "div",
            "out",
            "Nothing yet. Every thought and every tool of the assistant shows up here, with its exact input and output.",
          ),
        ]),
  );
  if (atEnd) box.scrollTop = box.scrollHeight;
}

// ---- the card
const ENDED = {
  done: "✓ done",
  failed: "✗ did not work",
  declined: "declined, nothing was done",
  expired: "too late, nothing was done",
  cancelled: "taken back, nothing was done",
  answered: "you answered:",
};
// Sends the owner's answer to a card.
async function decide(id, answer, text = "") {
  try {
    if (await result(await post("/api/ai/decide", { id, answer, text }))) $("question").blur();
  } catch {
    note("no connection");
  }
  await refresh();
}
// The card that waits or runs, or the last one for a minute and a half after it ended.
function card(cards) {
  const c =
    cards.find((x) => x.status === "waiting" || x.status === "running") ||
    (cards[0] && Date.now() / 1000 - cards[0].updated < 90 ? cards[0] : null);
  const now = c ? [c.id, c.status, c.note].join("|") : "";
  if (now === cardsDrawn) return;
  cardsDrawn = now;
  if (!c) {
    $("cards").replaceChildren();
    return;
  }
  const box = el("div", "card" + (c.status === "waiting" || c.status === "running" ? "" : " over " + c.status));
  if (c.status === "waiting") {
    box.append(el("p", "quiet-line", "The assistant wants to:"), el("h2", "", c.title), ...c.lines.map((x) => el("p", "", x)));
    if (c.reason) box.append(el("p", "quiet-line", "its own words: " + c.reason));
    const yes = el("button", "hot", "approve"),
      no = el("button", "", "decline"),
      row = el("div", "row"),
      other = el("form", "row"),
      text = el("input"),
      send = el("button", "send", "send");
    yes.id = "approve";
    no.id = "decline";
    yes.onclick = () => {
      yes.disabled = no.disabled = true;
      decide(c.id, "approve");
    };
    no.onclick = () => {
      yes.disabled = no.disabled = true;
      decide(c.id, "decline");
    };
    text.placeholder = "or say what to change";
    text.setAttribute("aria-label", text.placeholder);
    text.maxLength = 1000;
    other.onsubmit = (e) => {
      e.preventDefault();
      if (text.value.trim()) decide(c.id, "text", text.value);
    };
    if (shownCard.id !== c.id) shownCard = { id: c.id, at: Date.now() };
    yes.disabled = true; // a tap that was meant for something else must not hit a button that just appeared
    setTimeout(
      () => {
        yes.disabled = false;
      },
      Math.max(0, 700 - (Date.now() - shownCard.at)),
    );
    row.append(yes, no);
    other.append(text, send);
    box.append(row, other);
  } else {
    const p = el("p");
    if (c.status === "running") p.append(spin("radar"), " busy: " + c.title);
    else p.append((ENDED[c.status] || c.status) + (c.status === "answered" ? "" : ": " + c.title));
    box.append(p);
    if (c.note) box.append(el("p", "quiet-line", c.note));
  }
  $("cards").replaceChildren(box);
}

// Puts the chat on the page. Only messages that changed are made again, so an open step stays open.
function draw(chat) {
  const was = busy,
    first = !nodes.size && !was;
  busy = chat.busy;
  $("ai-send").textContent = busy ? "stop" : "ask";
  note(chat.model ? "" : "The model is off or still starting.");
  const at = $("talk"),
    end = at.scrollHeight - at.scrollTop - at.clientHeight < 80;
  card(chat.cards || []);
  if (end) at.scrollTop = at.scrollHeight; // the card takes room from the talk above it
  const all = JSON.stringify(chat.messages);
  if (all !== feedDrawn) {
    feedDrawn = all;
    feed(chat.messages);
  }
  const talk = $("talk"),
    atEnd = talk.scrollHeight - talk.scrollTop - talk.clientHeight < 80;
  if (!chat.messages.length) {
    nodes.clear();
    typed.clear();
    typing = [];
    const empty = el(
      "div",
      "empty",
      "It looks around in your homelab, the documentation and the web. Before it changes something, it asks you.",
    );
    for (const q of EXAMPLES) {
      const b = el("button", "", q);
      b.onclick = () => ask(q);
      empty.append(b);
    }
    if (!talk.querySelector(".empty")) talk.replaceChildren(empty);
    return;
  }
  const ids = new Set(chat.messages.map((m) => m.id));
  for (const [id, x] of nodes)
    if (!ids.has(id)) {
      x.node.remove();
      nodes.delete(id);
    }
  talk.querySelector(".empty")?.remove();
  for (const m of chat.messages) {
    const json = JSON.stringify(m),
      old = nodes.get(m.id);
    if (old?.json === json) continue;
    const live = old ? old.live : !m.done || !first; // what was already there is not typed again
    const node = m.role === "user" ? el("div", "mine", m.text) : answer(m, live);
    if (old) old.node.replaceWith(node);
    else talk.append(node);
    nodes.set(m.id, { json, node, live });
    if (m.role !== "user" && m.done && old) $("said").textContent = m.text.replaceAll("```", "");
  }
  if (atEnd || first) talk.scrollTop = talk.scrollHeight;
  run();
}

// The answer of the server, or null after an error. 401: the session is over, back to the sign-in page.
async function result(res) {
  if (res.status === 401) {
    const mine = page;
    closeAssistant();
    mine?.locked();
    return null;
  }
  const got = await res.json().catch(() => ({}));
  if (!res.ok) {
    note(typeof got.detail === "string" ? got.detail : "that did not work");
    return null;
  }
  return got;
}

// Asks for the chat again and plans the next time: often while it is busy, less often when nothing happens.
async function refresh() {
  clearTimeout(timer);
  const mine = page;
  if (!mine || document.hidden) return;
  try {
    const got = await result(await fetch("/api/ai", { credentials: "same-origin" }));
    if (page !== mine) return;
    if (got) draw(got);
  } catch {
    note("no connection");
  }
  if (page) {
    clearTimeout(timer);
    timer = setTimeout(refresh, busy ? 350 : $("cards").querySelector(".spin") ? 2000 : 5000);
  }
}

async function ask(text) {
  if (!text.trim() || busy) return;
  try {
    if (!(await result(await post("/api/ai/ask", { text, web: $("ai-web").getAttribute("aria-pressed") === "true" })))) return;
    $("question").value = "";
    grow();
    setWeb(false);
    busy = true;
    await refresh();
    $("talk").scrollTop = $("talk").scrollHeight;
  } catch {
    note("no connection");
  }
}

const setWeb = (on) => $("ai-web").setAttribute("aria-pressed", on);
$("ai-web").onclick = () => setWeb($("ai-web").getAttribute("aria-pressed") !== "true");
const grow = () => {
  const q = $("question");
  q.style.height = "auto";
  q.style.height = q.scrollHeight + "px";
};
$("question").addEventListener("input", grow);
$("question").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing && matchMedia("(hover: hover)").matches) {
    e.preventDefault();
    $("ask").requestSubmit();
  }
});
$("ask").onsubmit = async (e) => {
  e.preventDefault();
  if (busy) {
    try {
      await result(await post("/api/ai/stop"));
    } catch {
      note("no connection");
    }
  } else await ask($("question").value);
};
$("ai-new").onclick = async () => {
  try {
    if (await result(await post("/api/ai/new"))) {
      open.clear();
      await refresh();
    }
  } catch {
    note("no connection");
  }
};
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) refresh();
});

export function openAssistant(hooks) {
  page = hooks;
  run();
  refresh();
}
export function closeAssistant() {
  page = null;
  clearTimeout(timer);
}
export function clearAssistant() {
  closeAssistant();
  nodes.clear();
  typed.clear();
  typing = [];
  feedDrawn = cardsDrawn = "";
  busy = false;
  open.clear();
  note("");
  for (const id of ["talk", "feed", "cards", "said"]) $(id).replaceChildren();
  $("question").value = "";
  setWeb(false);
}
export function askAbout(text) {
  $("question").value = text;
  grow();
  $("question").focus();
}
