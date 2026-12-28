// The chat page (chat/coder/templates/chat.html). ES module. Hooks: chat/SPEC.md §9 and §11.
// Each function below is one task. Fill in only the one your task names; keep the others.
// Never set inline styles except the CSS variables named in the SPEC (style.setProperty("--x", v)).
import { readEvents, Typewriter, renderFade, placeTail, groupChats, metaText, Follow, codeBlocks, codeActions, sourcesHtml, citeLinks, sourceActions,
  orbHtml, startOrb, flyFrom, trailHtml, thoughtHtml, markVerify, animateTrail, langOf } from "./stream.js";
import { glitch, matrix } from "./matrix.js";
import { examples, greeting } from "./greet.js";
import { pickModel, watchModel } from "./model.js";
import { watchLock } from "./lock.js";
import { browserEvent, browserProfile, setupBrowser } from "./browser.js";
import { setupImages } from "./images.js";
import { comingBar, drawnHtml, makingBar, showDrawn } from "./drawn.js";
import { foundHtml } from "./found.js";
import { isPicture, smaller } from "./photo.js";
import { enter, sure } from "./dialog.js";

const $ = (sel) => document.querySelector(sel);
const md = window.markdownit({ html: false, linkify: true, breaks: false });
/** The model sometimes writes a quote inside a paragraph: `… text. > "quote" [1] More text.` Put it on its own line as a
 * blockquote, and end the blockquote after its [n], so it renders (and is checked and clickable) like the others. */
/** An answer that is only one ```markdown (or md) block is prose the model wrapped by mistake: show it as Markdown (CH-8). */
export function unwrapMarkdown(text) {
  const m = /^\s*```(?:markdown|md)[ \t]*\n([\s\S]*?)\n```\s*$/i.exec(String(text));
  return m && !/```/.test(m[1]) ? m[1] : text;
}
export function fixQuotes(text) {
  return String(text).split(/(```[\s\S]*?(?:```|$)|`[^`\n]*`)/).map((part, i) => (i % 2 ? part : part   // code stays as is
    .replace(/([^\n])[ \t]+>[ \t]*(["“])/g, "$1\n\n> $2")
    .replace(/(^|\n)(>[ \t]*["“][^\n]*?["”][ \t]*(?:\[\d+(?:\s*[,;]\s*\d+)*\][ \t]*)+)[ \t]+(?=\S)/g, "$1$2\n\n"))).join("");
}
// markdown-it writes style="text-align:…" on table cells; the CSP (style-src 'self') refuses it, so it becomes a class
for (const rule of ["th_open", "td_open"]) {
  md.renderer.rules[rule] = (tokens, i, opts, env, self) => {
    const st = tokens[i].attrGet("style");
    if (st) {
      tokens[i].attrs = tokens[i].attrs.filter(([k]) => k !== "style");
      const m = /text-align:\s*(left|center|right)/.exec(st);
      if (m) tokens[i].attrJoin("class", "al-" + m[1]);
    }
    return self.renderToken(tokens, i, opts);
  };
}
const mdRender = md.render.bind(md);
md.render = (src, env) => mdRender(fixQuotes(unwrapMarkdown(src)), env);

// A prompt you are typing stays with its chat: kept per chat in this browser, so switching chats, apps or tabs (or a
// reload) doesn't lose it.
const draftKey = () => "dewdrop-draft:" + (state.chatId || "new");
function saveDraft() {
  try {
    const v = $("#input").value;
    if (v.trim()) localStorage.setItem(draftKey(), v); else localStorage.removeItem(draftKey());
  } catch { /* private mode */ }
}
function loadDraft() {
  let v = "";
  try { v = localStorage.getItem(draftKey()) || ""; } catch { /* private mode */ }
  const input = $("#input");
  if (input.value === v) return;
  input.value = v;
  input.dispatchEvent(new Event("input"));
}
// links in answers open in a new tab
const defaultLink = md.renderer.rules.link_open || ((t, i, o, e, s) => s.renderToken(t, i, o));
md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
  tokens[idx].attrSet("target", "_blank");
  tokens[idx].attrSet("rel", "noopener noreferrer");
  return defaultLink(tokens, idx, options, env, self);
};
codeBlocks(md);                       // coloured code with a file name, Copy and Download (stream.js)

const state = { chats: [], folders: [], chatId: null, profile: "general", files: [], busy: false, follow: null,
  userPicked: false };   // the user chose a chat, a new chat or a profile before the page finished loading (CH-1)
const ORB = '<span class="orb" data-phase="idle"><i></i><i></i><i></i><i></i></span>';
const MARBLE = '<span class="orb marble" data-phase="idle"><i></i><i></i><i></i><i></i></span>';
const TINY = '<span class="orb tiny" data-phase="idle"><i></i><i></i><i></i><i></i></span>';

/** fetch() for /api with the CSRF header; on 401 go to /login. Returns the Response. (done) */
export async function api(path, opts = {}) {
  const headers = { "X-Coder": "1", ...(opts.json !== undefined ? { "Content-Type": "application/json" } : {}), ...(opts.headers || {}) };
  const res = await fetch(path, { method: opts.method || "GET", headers, signal: opts.signal,
    body: opts.json !== undefined ? JSON.stringify(opts.json) : opts.body });
  if (res.status === 401) { location.href = "/login"; throw new Error("signed out"); }
  if (res.status === 423) { location.replace("/unlock"); throw new Error("locked"); }       // ENCRYPTION.md: the passkey lock
  return res;
}

/** Escape text for innerHTML. (done) */
export function esc(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

/**
 * TODO (task R10). One sidebar item: <div class="conv[ on]" data-id="ID" draggable="true"><span>TITLE</span>
 * [<em class="tag">Clear Source</em> or <em class="tag un">Uncensored</em> in those profiles]<button class="more" data-chat-menu="ID" title="More"
 * aria-label="More">⋯</button></div>  ("on" when c.id === state.chatId; TITLE escaped with esc()).
 */
function convHtml(c) {
  const on = c.id === state.chatId ? " on" : "";
  let tag = "";
  if (c.profile === "evidence") {
    tag = '<em class="tag">Clear Source</em>';
  } else if (c.profile === "uncensored") {
    tag = '<em class="tag un">Uncensored</em>';
  }
  return `<div class="conv${on}" data-id="${c.id}" draggable="true"><span>${esc(c.title)}</span>${tag}<button class="more" data-chat-menu="${c.id}" title="More" aria-label="More">⋯</button></div>`;
}

/**
 * TODO (task R10). Load GET /api/chats into state.chats and GET /api/folders into state.folders (both with
 * api(), in parallel), then draw #convs (SPEC §11.5). Filter the chats by #search (case-insensitive substring
 * of the title) first. Then, in this order:
 *   per folder: <details class="folder" open data-folder="ID"><summary><span>NAME</span><small>COUNT</small>
 *     <button class="more" data-folder-menu="ID" title="More" aria-label="More">⋯</button></summary>
 *     + convHtml(c) for each shown chat with c.folder_id === folder id </details>   (COUNT = that number)
 *   then for the shown chats with folder_id == null: per group of groupChats(those): <h4>LABEL</h4> + convHtml each.
 */
async function loadChats() {
  const [chatsRes, foldersRes] = await Promise.all([
    api("/api/chats"),
    api("/api/folders"),
  ]);
  state.chats = await chatsRes.json();
  state.folders = await foldersRes.json();

  const search = ($("#search")?.value || "").toLowerCase();
  const shown = state.chats.filter((c) => !search || c.title.toLowerCase().includes(search));

  const convs = $("#convs");
  let html = "";

  // Folders first
  for (const folder of state.folders) {
    const folderChats = shown.filter((c) => c.folder_id === folder.id);
    const count = folderChats.length;
    html += `<details class="folder" open data-folder="${folder.id}"><summary><span>${esc(folder.name)}</span><small>${count}</small><button class="more" data-folder-menu="${folder.id}" title="More" aria-label="More">⋯</button></summary>`;
    for (const c of folderChats) {
      html += convHtml(c);
    }
    html += "</details>";
  }

  // Then date groups for chats without a folder
  const unfiled = shown.filter((c) => c.folder_id == null);
  const groups = groupChats(unfiled);
  for (const g of groups) {
    html += `<h4>${g.label}</h4>`;
    for (const c of g.chats) {
      html += convHtml(c);
    }
  }

  convs.innerHTML = html;
}

const PROFILE_NAMES = { general: "General", evidence: "Clear Source", uncensored: "Uncensored" };

/** Show which profile the chat is in: the profile button, html[data-profile] (strip, colours) and the placeholder. */
function setProfile(p) {
  state.profile = p;
  $("#profile-name").textContent = PROFILE_NAMES[p] || p;
  $("#profile").dataset.profile = p;
  document.documentElement.dataset.profile = p;
  document.querySelectorAll("#pmenu .opt[data-profile]").forEach((opt) => {
    opt.classList.toggle("on", opt.dataset.profile === p);
    opt.setAttribute("aria-current", String(opt.dataset.profile === p));
  });
  $("#input").placeholder = p === "evidence" ? "Ask Clear Source…" : p === "uncensored" ? "Message the uncensored model…" : "Message Dewdrop…";
  browserProfile(p);
  if (pics.isOpen()) return quiet();
  matrix(p === "uncensored");
  watchModel(p === "uncensored");
}

/** Images (images.js) lies over the chat: the chat keeps its profile, but its colours, falling code and model bar wait. */
let pics = { isOpen: () => false, open() {}, close() {} };
function quiet() {
  document.documentElement.dataset.profile = "general";
  matrix(false);
}

async function openChat(id) {
  const res = await api(`/api/chats/${encodeURIComponent(id)}`);
  const chat = await res.json();
  const switched = state.chatId !== chat.id;
  state.chatId = chat.id;
  if (switched) loadDraft();
  const show = () => {
    if (state.chatId !== chat.id) return;          // another chat was opened meanwhile
    setProfile(chat.profile);
    $("#chat-title").textContent = chat.title;
    const $messages = $("#messages");
    $messages.innerHTML = "";
    if (chat.messages.length === 0) drawWelcome();
    else chat.messages.forEach((m) => drawMessage(m));
    drawContext(chat.context);
    state.follow?.bottom();
  };
  if (switched && chat.profile === "uncensored") await glitch(show); else show();
  await loadChats();
  if (state.chatId !== chat.id) return;
  const last = chat.messages[chat.messages.length - 1];
  if (last && last.role === "user") followLive(chat.id);
}

let welcomeOrb = null;

function drawWelcome() {
  const $messages = $("#messages");
  const username = document.body.dataset.username;
  const hello = esc(greeting(state.profile, username));
  const chips = examples(state.profile).map((ex) => `<button data-example="${esc(ex)}">${esc(ex)}</button>`).join("");
  $messages.innerHTML =
    `<div class="welcome">${orbHtml("marble", "welcome")}<h2>${hello}</h2><div class="chips">${chips}</div></div>`;
  welcomeOrb?.stop();
  welcomeOrb = startOrb($messages.querySelector(".welcome .orb"), { range: 30, min: 3500, max: 6000 });
  $messages.querySelectorAll("button[data-example]").forEach((btn) => {
    btn.addEventListener("click", () => { $("#input").value = btn.dataset.example; send(); });
  });
}

/**
 * TODO (task R11). Fill the stats line `meta` of a finished answer:
 *   meta.innerHTML = TINY + `<span>${metaText(tokens, tps)}</span><button data-copy>Copy</button><button data-retry>Retry</button>`
 *   Copy -> navigator.clipboard.writeText(content).
 *   Retry -> if state.busy do nothing; else put retryText() in #input and send().
 *   if stopped: insert <div class="note stopped">Stopped</div> right after meta (meta.insertAdjacentHTML("afterend", ...)).
 */
function doneMeta(meta, content, tokens, tps, stopped, retryText, msgId) {
  meta.innerHTML = TINY + `<span>${esc(metaText(tokens, tps)).replace(/^Dewdrop · /, '<span class="m-who">Dewdrop · </span>')}</span>` +
    "<button data-copy>Copy</button><button data-retry>Retry</button>";
  dlMenu(meta, msgId);
  const copy = meta.querySelector("[data-copy]");
  copy.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(content); copy.textContent = "Copied ✓"; }
    catch { copy.textContent = "Couldn't copy"; }
    setTimeout(() => { copy.textContent = "Copy"; }, 1600);
  });
  meta.querySelector("[data-retry]").addEventListener("click", () => { if (state.busy) return; $("#input").value = retryText(); send(); });
  if (stopped) {
    meta.insertAdjacentHTML("afterend", '<div class="note stopped">Stopped</div>');
  }
  lastRetryOnly();
}

/** Retry sends the question again at the bottom, so it is only offered on the last answer (CH-2). */
function lastRetryOnly() {
  const all = [...document.querySelectorAll("#messages .ai [data-retry]")];
  all.forEach((b, i) => { b.hidden = i !== all.length - 1; });
}

/*
 * TODO (task B15): sources under answers (SPEC §12.4). Import sourcesHtml and citeLinks from ./stream.js.
 *   drawMessage, assistant: put sourcesHtml(m.sources) between the .bub and the .meta2 in its innerHTML, and after
 *     appending call citeLinks(its .bub, m.sources).
 *   send, on done: if data.sources is non-empty: bub.innerHTML = md.render(full); citeLinks(bub, data.sources);
 *     bub.insertAdjacentHTML("afterend", sourcesHtml(data.sources))  (before the stats line is drawn).
 */
/*
 * Notes (task E16): thinking, the search trail and the checker's marks (SPEC §13.3). Import trailHtml, thoughtHtml and
 * markVerify from ./stream.js. Judge: make chat-browser-test ("round 4: Clear Source…").
 *   drawMessage, assistant: put <div class="pre">${thoughtHtml(m.thinking, m.thought_s)}${trailHtml(m.trail)}</div> right
 *     before the .bub; after citeLinks: markVerify(the .bub, m.verify).
 *   send: the new div.ai gets an empty <div class="pre"></div> before its .bub. Keep thinking = "", th0 = null,
 *     thoughtSecs = null, report = null, steps = [] and drawPre(live) = pre.innerHTML = thoughtHtml(thinking, thoughtSecs)
 *     + trailHtml(steps, live). Events:
 *       thinking -> th0 = th0 ?? performance.now(); thinking += data.text; drawPre(true)
 *       trail    -> steps.push(data.step); drawPre(true)
 *       verify   -> report = data.report
 *       delta    -> the first time after thinking: thoughtSecs = (performance.now() - th0) / 1000; drawPre(true)
 *     done (after the sources and doneMeta): drawPre(false); markVerify(bub, report || data.verify)
 */
/**
 * TODO (task D11). A file size for people (SPEC §16.6): n < 1024 -> `${n} B`; n < 1024*1024 -> `${Math.round(n / 1024)} KB`;
 * else `${(n / 1024 / 1024).toFixed(1)} MB`.
 */
function fmtSize(n) {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

/**
 * TODO (task D11). The download cards of files the model made (SPEC §16.6). Empty or no list -> "". Else
 *   '<div class="files-out">' + per file f: ext = the part of f.name after its last "." (or f.kind), max 4 characters;
 *   `<a class="file-card" data-kind="KIND" href="/api/files/ID" download><span class="fi">EXT</span><span><b>NAME</b>` +
 *   `<small>SIZE</small></span></a>` (KIND, EXT, NAME escaped with esc(); ID = Number(f.id); SIZE = fmtSize(f.size)) + "</div>"
 */
function filesOutHtml(list) {
  if (!list || !list.length) return "";
  let html = '<div class="files-out">';
  for (const f of list) {
    const ext = f.name.includes(".") ? f.name.slice(f.name.lastIndexOf(".") + 1) : f.kind;
    const shortExt = ext.slice(0, 4);
    const id = Number(f.id);
    html += `<a class="file-card" data-kind="${esc(f.kind)}" href="/api/files/${id}" download><span class="fi">${esc(shortExt)}</span><span><b>${esc(f.name)}</b><small>${fmtSize(f.size)}</small></span></a>`;
  }
  return html + "</div>";
}

/**
 * TODO (task D11). Add one made file's card to an answer while it streams (SPEC §16.6): box = the .files-out inside
 *   bub.parentElement; when there is none, insert '<div class="files-out"></div>' right after bub (afterend) and use it;
 *   then add the card (the <a class="file-card"> of filesOutHtml([f]), without the wrapping div) at its end.
 */
function addFileCard(bub, f) {
  let box = bub.parentElement.querySelector(".files-out");
  if (!box) {
    box = document.createElement("div");
    box.className = "files-out";
    bub.insertAdjacentHTML("afterend", '<div class="files-out"></div>');
    box = bub.parentElement.querySelector(".files-out");
  }
  const ext = f.name.includes(".") ? f.name.slice(f.name.lastIndexOf(".") + 1) : f.kind;
  const shortExt = ext.slice(0, 4);
  const id = Number(f.id);
  const card = `<a class="file-card" data-kind="${esc(f.kind)}" href="/api/files/${id}" download><span class="fi">${esc(shortExt)}</span><span><b>${esc(f.name)}</b><small>${fmtSize(f.size)}</small></span></a>`;
  box.insertAdjacentHTML("beforeend", card);
}

/**
 * TODO (task D11). The "Download" button and its menu in a finished answer's stats line `meta` (SPEC §16.5, §16.6).
 *   No msgId -> nothing. Else add at the end of meta: <span class="dl-wrap"><button class="dl" type="button">Download</button>
 *   <span class="dl-menu" hidden> + four links <a href="/api/messages/ID/export?format=F" download>LABEL</a> for
 *   md Markdown, docx Word, pdf PDF, html HTML + </span></span>.
 *   Clicking .dl toggles the menu's hidden (stopPropagation); any other click on the document hides it.
 */
function dlMenu(meta, msgId) {
  if (!msgId) return;
  const html = `<span class="dl-wrap"><button class="dl" type="button">Download</button><span class="dl-menu" hidden><a href="/api/messages/${msgId}/export?format=md" download>Markdown</a><a href="/api/messages/${msgId}/export?format=docx" download>Word</a><a href="/api/messages/${msgId}/export?format=pdf" download>PDF</a><a href="/api/messages/${msgId}/export?format=html" download>HTML</a></span></span>`;
  meta.insertAdjacentHTML("beforeend", html);
  meta.querySelector(".dl").addEventListener("click", (e) => {
    e.stopPropagation();
    meta.querySelector(".dl-menu").hidden = !meta.querySelector(".dl-menu").hidden;
  });
  document.addEventListener("click", () => {
    meta.querySelector(".dl-menu").hidden = true;
  });
}

/** The user text the page shows: the content without the file blocks the server added (SPEC §11.1). (done) */
function typedText(content) { return content.split("\n\nFile ")[0]; }

/**
 * TODO (task R11). Draw one stored message at the end of #messages:
 *   summary:   <div class="note summary">Earlier messages summarised</div>
 *   user:      <div class="u">CHIPS<div class="msg user">TEXT</div></div>, CHIPS = <span class="file">NAME</span> per
 *              m.files, TEXT = typedText(m.content) when it has files, else m.content (escaped)
 *   assistant: a div.ai with innerHTML = ORB + `<div class="content"><div class="bub">${md.render(m.content)}</div>
 *              <div class="meta2"></div></div>`, appended; then
 *              doneMeta(its .meta2, m.content, m.tokens, m.tps, m.stopped, () => the text of the last
 *              ".u .msg.user" in #messages at this moment, or "")
 */
const pictures = new Map();                       // file id -> its address in this page: once fetched, a picture is not fetched again
/** The files of your message (SPEC §16.7): a picture is shown, another file is its name. Then call showPictures(). */
function sentFiles(files) {
  return (files || []).map((f) => (f.kind === "image" ? `<button type="button" class="pic" data-pic="${Number(f.id)}" title="${esc(f.name)}"><img alt="${esc(f.name)}"></button>`
    : `<span class="file">${esc(f.name)}</span>`)).join("");
}
/** An <img> by itself would ask outside the sealed channel, so the pictures come with fetch. */
function showPictures(root) {
  root.querySelectorAll(".pic:not([data-on])").forEach(async (b) => {
    b.dataset.on = "1";
    const id = Number(b.dataset.pic);
    try {
      if (!pictures.has(id)) {
        const r = await api(`/api/files/${id}`);
        if (!r.ok) throw new Error("gone");
        pictures.set(id, URL.createObjectURL(new Blob([await r.arrayBuffer()], { type: "image/jpeg" })));
      }
      const img = b.querySelector("img");
      img.addEventListener("load", () => state.follow?.stick());                  // it takes room once it is there
      img.src = pictures.get(id);
    } catch { const name = document.createElement("span"); name.className = "file"; name.textContent = b.title; b.replaceWith(name); }
  });
}
/** A picture in the chat, large; a tap or Esc closes it. */
function openPicture(src) {
  const d = document.createElement("dialog");
  d.className = "pic-view";
  d.innerHTML = '<img alt="">';
  d.firstChild.src = src;
  d.addEventListener("click", () => d.close());
  d.addEventListener("close", () => d.remove());
  document.body.append(d);
  d.showModal();
}

function drawMessage(m) {
  if (m.role === "summary") {
    $("#messages").insertAdjacentHTML("beforeend", '<div class="note summary">Earlier messages summarised</div>');
    return;
  }
  if (m.role === "user") {
    const text = esc(m.files && m.files.length ? typedText(m.content) : m.content);   // always escaped
    $("#messages").insertAdjacentHTML("beforeend", `<div class="u">${sentFiles(m.files)}<div class="msg user">${text}</div></div>`);
    showPictures($("#messages").lastElementChild);
    return;
  }
  // assistant
  const div = document.createElement("div");
  div.className = "ai";
  div.innerHTML = ORB + `<div class="content"><div class="pre">${thoughtHtml(m.thinking, m.thought_s)}${trailHtml(m.trail)}</div>${foundHtml(m.found)}<div class="bub">${md.render(m.content)}</div>${drawnHtml(m.pictures)}${filesOutHtml(m.files)}${sourcesHtml(m.sources, langOf(m.content))}<div class="meta2"></div></div>`;
  $("#messages").appendChild(div);
  showDrawn(div);
  showPictures(div);
  citeLinks(div.querySelector(".bub"), m.sources);
  markVerify(div.querySelector(".bub"), m.verify);
  const meta2 = div.querySelector(".meta2");
  doneMeta(meta2, m.content, m.tokens, m.tps, m.stopped, () => {
    const lastU = $("#messages").querySelectorAll(".u .msg.user").item(-1);
    return lastU ? lastU.textContent : "";
  }, m.id);
}

/**
  * TODO (task R12). Mark the page busy or not: state.busy = on; #send gets class "stop" while on
  * (classList.toggle("stop", on)), its title and aria-label become "Stop" while on, else "Send".
  */
function setBusy(on) {
  state.busy = on;
  const sendBtn = $("#send");
  sendBtn.classList.toggle("stop", on);
  sendBtn.title = on ? "Stop" : "Send";
  sendBtn.setAttribute("aria-label", on ? "Stop" : "Send");
}

/** TODO (task R12). If state.busy and there is an open chat: POST /api/chats/ID/stop with api() (SPEC §11.2). */
async function stopAnswer() {
  if (!state.busy || !state.chatId) return;
  setBusy(false);
  await api(`/api/chats/${encodeURIComponent(state.chatId)}/stop`, { method: "POST" });
}

/**
  * TODO (task R12). Send #input's text (and state.files) and write the answer as it streams in (SPEC §5, §11).
  *   0. text = #input value trimmed; nothing to send when !text && !state.files.length, or when state.busy.
  *   1. setBusy(true); everything below in try { ... } finally { setBusy(false) }.
  *   2. No open chat -> POST /api/chats {profile: state.profile}, state.chatId = its id.
  *      mode = the checked input[name=mode] value, or "quick".
  *   3. Remove .welcome; draw <div class="u">CHIPS<div class="msg user">TEXT</div></div> (escaped); then a div.ai with
  *      innerHTML = ORB + `<div class="content"><div class="bub"></div><div class="meta2"><span class="phase-label"></span></div></div>`.
  *      Keep bub, meta (.meta2), orb (.orb) and tiny = an element made from TINY (not in the page yet).
  *      Clear #input, #file-chips and state.files. Then state.follow.bottom()  (the page goes down to your message).
  *   4. full = ""; writeStart = performance.now();
  *      const typewriter = new Typewriter((shown, pieces) => {
  *        renderFade(bub, md.render(shown), pieces); placeTail(bub, tiny);
  *        fill = (0.82 * (1 - Math.exp(-((performance.now() - writeStart) / 1000) / 2.6))).toFixed(3);
  *        orb.style.setProperty("--fill", fill); tiny.dataset.phase = "writing"; tiny.style.setProperty("--fill", fill);
  *        meta.innerHTML = `<span class="live">${Math.round(shown.length / 4)} tokens</span>`;
  *        state.follow.stick();
  *      });
  *   5. res = POST /api/chats/ID/messages {content: text, mode, files: ids}. Not res.ok -> orb idle, meta empty,
  *      append <div class="note error">(the JSON error or "Something went wrong.")</div> to .content, return.
  *   6. await readEvents(res, (event, data) => ...):
  *        phase -> orb.dataset.phase = data.phase; meta.innerHTML = <span class="phase-label">LABEL</span>;
  *                 for "writing": writeStart = performance.now()
  *        delta -> full += data.text; typewriter.push(data.text)
  *        done / error -> remember it (finished = {event, data}); handle it after reading ends
  *   7. await typewriter.finish(); tiny.remove(); orb.dataset.phase = "idle".
  *      done: if !full && data.stopped: meta.innerHTML = "" else doneMeta(meta, full, data.tokens, data.tps, false, () => text);
  *            if data.stopped: <div class="note stopped">Stopped</div> after meta;
  *            if data.title: #chat-title text = data.title; drawContext(data.context); await loadChats()
  *      error or nothing: meta.innerHTML = ""; <div class="note error">(data.error or "The connection was lost.")</div>
  *      Last: state.follow.stick().
  */
async function send() {
  // 0. text = #input value trimmed; nothing to send when !text && !state.files.length, or when state.busy.
  if (state.busy) return;
  while (state.uploads) await state.uploads;            // a photo that is still on its way goes along
  const text = $("#input").value.trim();
  if (!text && !state.files.length) return;
  if (state.busy) return;
  state.userPicked = true;
  try { localStorage.removeItem(draftKey()); } catch { /* private mode */ }

  // 1. setBusy(true); everything below in try { ... } finally { setBusy(false) }.
  setBusy(true);
  if (state.profile === "uncensored") pickModel();      // the bar follows the model while the message waits (§19)
  try {
    // 2. No open chat -> POST /api/chats {profile: state.profile}, state.chatId = its id.
    let mode = document.querySelector('input[name="mode"]:checked')?.value || "quick";
    if (!state.chatId) {
      const res = await api("/api/chats", { method: "POST", json: { profile: state.profile } });
      state.chatId = (await res.json()).id;
      loadChats();                                         // the new chat shows in the sidebar straight away (CH-6)
    }

    // 3. Remove .welcome; draw user message; then a div.ai with ORB, bub, meta, orb, tiny.
    const welcome = $("#messages").querySelector(".welcome");
    if (welcome) welcome.remove();

    // Draw user message
    const userChips = sentFiles(state.files);
    const userText = state.files.length ? esc(typedText(text)) : esc(text);
    $("#messages").insertAdjacentHTML("beforeend", `<div class="u">${userChips}<div class="msg user">${userText}</div></div>`);
    showPictures($("#messages").lastElementChild);
    flyFrom($("#messages").lastElementChild, $("#send"));

    // Clear #input, #file-chips and state.files (the ids go with the message)
    const fileIds = state.files.map((f) => f.id);
    $("#input").value = "";
    saveDraft();
    $("#file-chips").innerHTML = "";
    state.files = [];

    // 5. res = POST /api/chats/ID/messages {content: text, mode, files: ids}
    const chatId = state.chatId;
    await streamAnswer(chatId, (signal) => api(`/api/chats/${encodeURIComponent(chatId)}/messages`, {
      method: "POST", signal,
      json: { content: text, mode, files: fileIds },
    }), () => text);
  } finally {
    setBusy(false);
  }
}

/**
 * Draw an answer block and fill it from an answer's event stream: `open(signal)` returns the Response (the POST
 * that sends a message, or GET …/live to follow an answer that is still being written, SPEC §5.1). A phone that
 * locks or switches apps drops the connection while the server keeps writing; then the chat is opened again as
 * soon as the page is visible, which shows the stored answer or follows the running one.
 */
let current = null;   // the stream being read: {chatId, ctrl}

async function streamAnswer(chatId, open, retryText) {
  // Draw assistant message placeholder
  const aiDiv = document.createElement("div");
  aiDiv.className = "ai";
  aiDiv.innerHTML = orbHtml() + `<div class="content"><div class="pre"></div><div class="bub"></div><div class="meta2"><span class="phase-label"></span></div></div>`;
  $("#messages").appendChild(aiDiv);

  const bub = aiDiv.querySelector(".bub");
  const meta = aiDiv.querySelector(".meta2");
  const orb = aiDiv.querySelector(".orb");
  const liveOrb = startOrb(orb);
  const tiny = document.createElement("span");
  tiny.innerHTML = orbHtml("tiny");
  const tinyEl = tiny.firstElementChild;

  // E16: thinking, trail, and verify tracking
  const pre = aiDiv.querySelector(".pre");
  let thinking = "", th0 = null, thoughtSecs = null, report = null, steps = [];
  let trailAnim = { stop() {} }, trailDrawn = "";
  // Thinking is drawn in place: rebuilding the block for every word would lose the tap that opens it, or shut it again.
  const drawThought = () => {
    const box = pre.querySelector(":scope > .thought");
    if (!box) { pre.insertAdjacentHTML("afterbegin", thoughtHtml(thinking, thoughtSecs)); return; }
    const title = thoughtSecs == null ? "Thought" : `Thought for ${Math.max(1, Math.round(thoughtSecs))} s`;
    const sum = box.querySelector("summary"), text = box.querySelector(".thought-text");
    if (sum.textContent !== title) sum.textContent = title;
    const atEnd = text.scrollHeight - text.scrollTop - text.clientHeight < 30;
    text.firstChild.appendData(thinking.slice(text.firstChild.length));   // only the new words: a selection stays too
    if (atEnd) text.scrollTop = text.scrollHeight;                        // follow, unless you scrolled up to read
  };
  const drawPre = (live) => {                     // §15.6: the current stage's drop moves while it researches
    drawThought();
    const key = `${live}:${steps.length}`;
    if (key !== trailDrawn) {
      trailDrawn = key;
      trailAnim.stop();
      pre.querySelector(":scope > .trail")?.remove();
      pre.insertAdjacentHTML("beforeend", trailHtml(steps, live));
      trailAnim = live ? animateTrail(pre) : { stop() {} };
    }
    if (live) state.follow.glide();               // the page glides down with the research, like with the text
  };

  state.follow.bottom();

  // 4. full = ""; writeStart = performance.now(); Typewriter
  let full = "";
  let liveSources = null;                          // Clear Source sends its sources before it writes
  let writeStart = performance.now();
  const typewriter = new Typewriter((shown, pieces) => {
    renderFade(bub, md.render(shown), pieces);
    if (liveSources) citeLinks(bub, liveSources);   // [n] become clickable pills while the answer is written
    placeTail(bub, tinyEl);
    const fill = (0.82 * (1 - Math.exp(-((performance.now() - writeStart) / 1000) / 2.6))).toFixed(3);
    orb.style.setProperty("--fill", fill);
    tinyEl.dataset.phase = "writing";
    tinyEl.style.setProperty("--fill", fill);
    meta.innerHTML = `<span class="live">${Math.round(shown.length / 4)} tokens</span>`;
    state.follow.stick();
  });

  const drop = sendDrop();
  const ctrl = new AbortController();
  current = { chatId, ctrl };
  let res;
  try {
    res = await open(ctrl.signal);
  } catch {
    res = null;
  }
  if (!res || !res.ok) {
    drop.done();
    orb.dataset.phase = "idle";
    liveOrb.stop();
    meta.innerHTML = "";
    const errObj = res ? await res.json().catch(() => null) : null;
    const errMsg = errObj?.error || "Something went wrong.";
    bub.insertAdjacentHTML("beforeend", `<div class="note error">${esc(errMsg)}</div>`);
    if (!res) reopenWhenVisible(chatId, aiDiv);
    return;
  }

  // 6. await readEvents(res, (event, data) => ...)
  let finished = null;
  let replaced = null;
  // A phase that takes a while shows how long it has been, so a slow step doesn't look stuck.
  let phaseLabel = "", phaseAt = 0, phaseName = "";
  const fmtSecs = (n) => (n < 90 ? `${n} s` : `${Math.floor(n / 60)} min ${String(n % 60).padStart(2, "0")} s`);
  const drawPhase = () => {
    const secs = Math.round((performance.now() - phaseAt) / 1000);
    const slow = secs >= 25 && !full && !thinking && !steps.length ? " · the model may still be starting up"
      // Clear Source thinks for minutes before it writes: say so, so the wait doesn't look stuck (CS-9)
      : phaseName === "writing" && !full && steps.length && secs >= 15 ? " · this usually takes 2–4 minutes" : "";
    meta.innerHTML = `<span class="phase-label">${esc(phaseLabel)}${secs >= 5 ? ` · ${fmtSecs(secs)}` : ""}${slow}</span>`;
  };
  let load = null;                                // the bar while a picture is made, or while the chat model comes back (SPEC §26)
  const loading = (make) => { load?.end(); load = make ? make(aiDiv.querySelector(".content")) : null; if (load) state.follow.stick(); };
  const ticker = setInterval(() => { if (phaseLabel && meta.querySelector(".phase-label")) drawPhase(); }, 1000);
  try {
  await readEvents(res, (event, data) => {
    browserEvent(event, data);
    if (event === "phase") {
      loading(data.loading ? comingBar : null);
      orb.dataset.phase = data.phase;
      drop.phase(data.phase);
      phaseLabel = data.label || data.phase;
      phaseName = data.phase;
      phaseAt = performance.now();
      drawPhase();
      if (data.phase === "writing") {
        writeStart = performance.now();
        if (full || !steps.length) phaseLabel = "";        // Clear Source: the label keeps counting until the text comes
      }
    } else if (event === "thinking") {
      th0 = th0 ?? performance.now();
      thinking += data.text;
      drawPre(true);
    } else if (event === "trail") {
      steps.push(data.step);
      drawPre(true);
    } else if (event === "sources") {
      liveSources = data.sources;
    } else if (event === "replace") {
      replaced = data.text;                     // the answer made true to its sources (quotes fixed or taken out)
    } else if (event === "verify") {
      report = data.report;
    } else if (event === "drawing") {
      loading(data.error ? null : makingBar);
      if (data.error) bub.insertAdjacentHTML("afterend", `<div class="note error">${esc(data.error)}</div>`);
    } else if (event === "drawn") {
      loading(null);
      aiDiv.querySelector(".drawn")?.remove();
      bub.insertAdjacentHTML("afterend", drawnHtml(data.pictures));
      showDrawn(aiDiv);
      state.follow.glide();
    } else if (event === "found") {
      bub.insertAdjacentHTML("beforebegin", foundHtml(data.pictures));
      showPictures(aiDiv);
      state.follow.glide();
    } else if (event === "file") {
      addFileCard(bub, data);
    } else if (event === "delta") {
      if (!full && phaseName === "writing") phaseLabel = "";
      full += data.text;
      typewriter.push(data.text);
      if (th0 != null && thoughtSecs == null) {
        thoughtSecs = (performance.now() - th0) / 1000;
        drawPre(true);
      }
    } else if (event === "done" || event === "error") {
      finished = { event, data };
    }
  });
  } catch {
    // the connection broke (phone locked, app switched, network changed); the server keeps writing
  }
  clearInterval(ticker);
  loading(null);
  drop.done();
  if (current?.ctrl === ctrl) current = null;

  // 7. await typewriter.finish(); tiny.remove(); orb.dataset.phase = "idle".
  await typewriter.finish();
  tinyEl.remove();
  orb.dataset.phase = "idle";
  liveOrb.stop();

  if (finished && finished.event === "done") {
    const data = finished.data;
    if (replaced != null) {
      full = replaced;
      bub.innerHTML = md.render(full);
    }
    if (!full && data.stopped) {
      meta.innerHTML = "";
    } else {
      if (data.sources && data.sources.length) {
        bub.innerHTML = md.render(full);
        citeLinks(bub, data.sources);
        bub.insertAdjacentHTML("afterend", sourcesHtml(data.sources, langOf(full)));
      }
      doneMeta(meta, full, data.tokens, data.tps, false, retryText, data.message_id);
    }
    drawPre(false);
    if (report || data.verify) {
      markVerify(bub, report || data.verify);
    }
    if (data.stopped) {
      meta.insertAdjacentHTML("afterend", '<div class="note stopped">Stopped</div>');
    }
    if (data.title) {
      $("#chat-title").textContent = data.title;
      drawContext(data.context);
      await loadChats();
    }
  } else if (finished) {
    meta.innerHTML = "";
    bub.insertAdjacentHTML("beforeend", `<div class="note error">${esc(finished.data?.error || "Something went wrong.")}</div>`);
  } else {
    // no end event: the answer goes on without us; show it again as soon as we can
    meta.innerHTML = `<span class="phase-label">Still working… the answer keeps going while you're away</span>`;
    drawPre(false);
    reopenWhenVisible(chatId, aiDiv);
  }

  state.follow.stick();
}

const DROP_WORDS = { thinking: "Thinking", searching: "Searching", reading: "Reading", writing: "Writing",
  waiting: "Waiting", compressing: "Compressing" };
/**
 * While an answer is made the stop button *is* a dewdrop: the drop fills the button and shows what it is doing (the
 * same phase animations as the big drop: clouds while thinking, radar while searching, lines while reading, water
 * while writing) and the stop square sits on top. The phase is named only in the button's title and aria-label.
 * Returns {phase(name), done()}; done() lets the drop sink away and the button turn back into send.
 */
function sendDrop() {
  const btn = $("#send");
  if (!btn) return { phase() {}, done() {} };
  btn.querySelector(".sd-orb")?.remove();
  const tmp = document.createElement("span");
  tmp.innerHTML = orbHtml("", "thinking");
  const o = tmp.firstElementChild;
  o.classList.add("sd-orb");
  o.setAttribute("aria-hidden", "true");
  btn.prepend(o);
  btn.classList.add("has-drop");
  const name = (w) => { btn.title = `Stop · ${w}`; btn.setAttribute("aria-label", `Stop (${w.toLowerCase()})`); };
  name(DROP_WORDS.thinking);
  const motion = startOrb(o);
  let gone = false;
  return {
    phase(phase) {
      if (gone) return;
      o.dataset.phase = phase;
      name(DROP_WORDS[phase] || phase);
    },
    done() {
      if (gone) return;
      gone = true;
      btn.classList.add("drop-out");
      const plain = state.busy ? "Stop" : "Send";
      btn.title = plain;
      btn.setAttribute("aria-label", plain);
      setTimeout(() => { motion.stop(); o.remove(); btn.classList.remove("has-drop", "drop-out"); }, 380);
    },
  };
}

/** Open the chat again (stored answer, or follow the running one) once the page is visible. */
function reopenWhenVisible(chatId, aiDiv) {
  const go = () => {
    if (document.visibilityState !== "visible") return;
    document.removeEventListener("visibilitychange", go);
    if (state.chatId === chatId && !state.busy && aiDiv.isConnected) openChat(chatId);
  };
  document.addEventListener("visibilitychange", go);
  setTimeout(go, 1500);
}

/** Follow the answer this chat is still writing, if any (after a reload, reopening the app, or another device). */
async function followLive(chatId) {
  if (state.busy) return;
  const res = await api(`/api/chats/${encodeURIComponent(chatId)}/live`).catch(() => null);
  if (!res || res.status !== 200 || state.chatId !== chatId) { res?.body?.cancel?.(); return; }
  const last = [...$("#messages").querySelectorAll(".msg.user")].pop()?.textContent || "";
  setBusy(true);
  try {
    await streamAnswer(chatId, async () => res, () => last);
  } finally {
    setBusy(false);
  }
}

// Back from the lock screen or another app: drop a stream iOS may have frozen; the chat then opens again.
let hiddenAt = 0;
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden") { hiddenAt = Date.now(); return; }
  if (Date.now() - hiddenAt < 5000 || !current || current.chatId !== state.chatId) return;
  const c = current;
  current = null;
  c.ctrl.abort();
});

function fmt(n) {
  if (n < 1000) return String(n);
  const s = (n / 1000).toFixed(1);
  return s.endsWith(".0") ? s.slice(0, -2) + "k" : s + "k";
}

function drawContext(ctx) {
  state.ctx = ctx;
  const { used, max, compress_at } = ctx;
  const barI = document.querySelector(".ctx .bar > i");
  const line = document.querySelector(".ctx .line");
  if (barI) barI.style.setProperty("--used", (used / max).toFixed(4));
  if (line) line.style.setProperty("--at", (compress_at / max).toFixed(4));
  const ctxText = $("#ctx-text");
  if (ctxText) ctxText.textContent = `Context ${fmt(used)} / ${fmt(max)}`;
  const compressBtn = $("#compress");
  if (compressBtn) {
    compressBtn.onclick = async () => {
      const id = state.chatId;
      if (!id) return;
      const before = state.ctx?.used;
      compressBtn.disabled = true;
      compressBtn.textContent = "Compressing…";
      try {
        await api(`/api/chats/${id}/compress`, { method: "POST" });
        await openChat(id);
        const after = state.ctx?.used;
        compressBtn.textContent = before != null && after != null ? `Compressed ✓ ${fmt(before)} → ${fmt(after)}` : "Compressed ✓";
      } catch {
        compressBtn.textContent = "Couldn't compress";
      }
      setTimeout(() => { compressBtn.textContent = "Compress now"; compressBtn.disabled = false; }, 2500);
    };
  }
}

/**
 * TODO (task D10). Upload one file and show it as a chip until sent (SPEC §16.6).
 *   res = await api("/api/files", {method: "POST", body: a FormData with "file" = file}); f = await res.json() (error -> {})
 *   not res.ok -> add `<span class="file err">NAME: ERROR</span>` to #file-chips (NAME = file.name, ERROR = f.error or
 *     "could not upload", both escaped) and remove that chip after 6000 ms; stop.
 *   else state.files.push(f); tokens = f.tokens >= 1000 ? `${Math.round(f.tokens / 1000)}k tokens` : `${f.tokens} tokens`;
 *     add `<span class="file" data-kind="KIND">NAME <small>TOKENS</small><button class="x" data-remove="ID">×</button></span>`
 *     to #file-chips (KIND, NAME escaped).
 */
function uploadFile(file) {
  const mine = (state.uploads || Promise.resolve()).then(() => uploadOne(file)).finally(() => { if (state.uploads === mine) state.uploads = null; });
  state.uploads = mine;
  return mine;
}
function refused(name, why) {
  const chip = document.createElement("span");
  chip.className = "file err";
  chip.textContent = name + ": " + why;
  $("#file-chips").appendChild(chip);
  setTimeout(() => chip.remove(), 6000);
}
async function uploadOne(file) {
  let f;
  let wait = null;
  if (isPicture(file)) {                                // SPEC §16.7
    if (state.profile === "evidence") { refused(file.name, "Clear Source can't look at pictures. Start a General chat for that."); return; }
    wait = document.createElement("span");
    wait.className = "file";
    wait.textContent = "Adding your photo…";
    $("#file-chips").appendChild(wait);
    try { file = await smaller(file); } catch (e) { wait.remove(); refused(file.name, e.message); return; }
  }
  let res;
  try {
    const fd = new FormData();
    fd.set("file", file);
    res = await api("/api/files", { method: "POST", body: fd });
    f = await res.json();
  } catch { if (wait) refused(file.name, "could not upload"); return; } finally { wait?.remove(); }
  if (!res.ok) { refused(file.name, f?.error || "could not upload"); return; }
  state.files.push(f);
  const tokens = f.tokens >= 1000 ? Math.round(f.tokens / 1000) + "k tokens" : f.tokens + " tokens";
  const kind = esc(f.kind);
  const name = esc(file.name);
  const id = f.id;
  const chip = document.createElement("span");
  chip.className = "file";
  chip.dataset.kind = kind;
  if (f.kind === "image") {
    pictures.set(id, URL.createObjectURL(file));
    chip.classList.add("photo");
    chip.innerHTML = `<img alt="${name}"><button class="x" type="button" title="Remove" aria-label="Remove ${name}" data-remove="${Number(id)}">&times;</button>`;
    chip.firstChild.src = pictures.get(id);
  } else chip.innerHTML = name + " <small>" + tokens + "</small><button class=\"x\" data-remove=\"" + id + "\">&times;</button>";
  $("#file-chips").appendChild(chip);
}

/** The file input #file-input, dropping files on #composer and pasting them (SPEC §16.6). */
function setupFiles() {
  $("#file-input").addEventListener("change", async () => {
    for (const file of [...$("#file-input").files]) await uploadFile(file);
    $("#file-input").value = "";
  });
  const composer = $("#composer");
  composer.addEventListener("dragover", (e) => { e.preventDefault(); composer.classList.add("drop"); });
  composer.addEventListener("dragleave", () => composer.classList.remove("drop"));
  composer.addEventListener("drop", async (e) => {
    e.preventDefault();
    composer.classList.remove("drop");
    for (const file of [...(e.dataTransfer?.files || [])]) await uploadFile(file);
  });
  $("#input").addEventListener("paste", async (e) => {
    const list = [...(e.clipboardData?.files || [])];
    if (!list.length) return;
    e.preventDefault();
    for (const file of list) await uploadFile(file);
  });
  $("#messages").addEventListener("click", (e) => {
    const src = e.target.closest(".pic")?.querySelector("img").src;
    if (src) openPicture(src);
  });
  $("#file-chips").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-remove]");
    if (!btn) return;
    const id = Number(btn.dataset.remove);
    state.files = state.files.filter((ff) => ff.id !== id);
    btn.closest("span.file").remove();
    api(`/api/files/${id}`, { method: "DELETE" }).catch(() => {});                  // not sent, so not kept
  });
}

// ------------------------------------------------------------------ folders and the ⋯ menu (SPEC §11.3, §11.5)
/** TODO (task R13). PATCH /api/chats/CHAT {folder_id} (null = no folder), then loadChats(). */
async function moveChat(chatId, folderId) {
  await api(`/api/chats/${encodeURIComponent(chatId)}`, { method: "PATCH", json: { folder_id: folderId } });
  await loadChats();
}

/** PATCH, or an Error with the reason for the dialog that asked. */
async function patch(path, json) {
  const res = await api(path, { method: "PATCH", json });
  if (!res.ok) throw new Error((await res.json().catch(() => null))?.error || "That did not work. Try again.");
}

/** Ask a chat's new title and save it. */
async function renameChat(id, value) {
  const title = await enter("Rename chat", { value, save: async (t) => { await patch(`/api/chats/${encodeURIComponent(id)}`, { title: t }); return t; } });
  if (!title) return;
  if (state.chatId === id) $("#chat-title").textContent = title;
  await loadChats();
}

/** Ask a name and make the folder: its id, or null. */
async function newFolder() {
  return enter("New folder", { hint: "Name", yes: "Make folder", max: 60, save: async (name) => {
    const res = await api("/api/folders", { method: "POST", json: { name } });
    if (!res.ok) throw new Error("That did not work. Try again.");
    return (await res.json()).id;
  } });
}

/**
 * TODO (task R13). Show #cmenu with `html` under `button`: menu.innerHTML = html; r = button.getBoundingClientRect();
 * set the CSS variables --x = `${Math.min(r.left, innerWidth - 210)}px` and --y = `${Math.min(r.bottom + 4, innerHeight - 260)}px`
 * (style.setProperty); menu.hidden = false.  closeMenu(): #cmenu hidden = true.
 */
function openMenu(button, html) {
  const menu = $("#cmenu");
  menu.innerHTML = html;
  const r = button.getBoundingClientRect();
  menu.style.setProperty("--x", `${Math.min(r.left, innerWidth - 210)}px`);
  menu.style.setProperty("--y", `${Math.min(r.bottom + 4, innerHeight - 260)}px`);
  menu.hidden = false;
}

function closeMenu() { $("#cmenu").hidden = true; }

/**
 * TODO (task R13). The ⋯ menu of a chat (SPEC §11.5): openMenu(button,
 *   <button data-act="rename">Rename</button><small>Move to</small>
 *   + per folder <button data-act="move" data-folder="ID">NAME</button>
 *   + <button data-act="move" data-folder="">No folder</button> only when the chat is in a folder now
 *   + <button data-act="newfolder">New folder…</button><hr><button data-act="delete" class="danger">Delete</button>)
 * then #cmenu.dataset.chat = chatId and delete #cmenu.dataset.folder.
 */
function chatMenu(button, chatId) {
  const chat = state.chats.find((c) => c.id === chatId);
  const chatInFolder = chat ? chat.folder_id : null;
  let html = `<button data-act="rename">Rename</button><small>Move to</small>`;
  for (const f of state.folders) {
    html += `<button data-act="move" data-folder="${f.id}">${esc(f.name)}</button>`;
  }
  if (chatInFolder !== null) {
    html += `<button data-act="move" data-folder="">No folder</button>`;
  }
  html += `<button data-act="newfolder">New folder…</button><hr><button data-act="delete" class="danger">Delete</button>`;
  openMenu(button, html);
  $("#cmenu").dataset.chat = String(chatId);
  delete $("#cmenu").dataset.folder;
}

/**
 * TODO (task R13). The ⋯ menu of a folder: openMenu(button, <button data-act="rename-folder">Rename</button><hr>
 * <button data-act="delete-folder" class="danger">Delete folder</button>); #cmenu.dataset.folder = folderId; delete dataset.chat.
 */
function folderMenu(button, folderId) {
  openMenu(button, `<button data-act="rename-folder">Rename</button><hr><button data-act="delete-folder" class="danger">Delete folder</button>`);
  $("#cmenu").dataset.folder = String(folderId);
  delete $("#cmenu").dataset.chat;
}

/**
 * TODO (task R13). Run a menu choice. chatId = Number(#cmenu.dataset.chat), folderId = Number(#cmenu.dataset.folder); closeMenu(); then
 *   rename        -> renameChat(chatId, its title)
 *   move          -> moveChat(chatId, btn.dataset.folder ? Number(btn.dataset.folder) : null)
 *   newfolder     -> id = await newFolder(); if id: moveChat(chatId, id)
 *   delete        -> sure("Delete this chat?", …) or stop; DELETE /api/chats/ID; when it was the
 *                    open chat: state.chatId = null, #chat-title "New chat", drawWelcome(); loadChats()
 *   rename-folder -> enter("Rename folder", …): PATCH /api/folders/ID {name}; loadChats()
 *   delete-folder -> sure("Delete this folder?", …) or stop; DELETE /api/folders/ID; loadChats()
 */
async function menuAction(act, btn) {
  const menu = $("#cmenu");
  const chatId = Number(menu.dataset.chat);
  const folderId = Number(menu.dataset.folder);
  closeMenu();

  if (act === "rename" && chatId) {
    const chat = state.chats.find((c) => c.id === chatId);
    await renameChat(chatId, chat?.title || "");
  } else if (act === "move" && chatId) {
    const folderVal = btn.dataset.folder;
    await moveChat(chatId, folderVal ? Number(folderVal) : null);
  } else if (act === "newfolder" && chatId) {
    const id = await newFolder();
    if (id) await moveChat(chatId, id);
  } else if (act === "delete" && chatId) {
    if (!await sure("Delete this chat?", $("#open-images") ? "This cannot be undone. Pictures that were made in it stay in Images." : "This cannot be undone.")) return;
    const wasOpen = state.chatId === chatId;
    await api(`/api/chats/${encodeURIComponent(chatId)}`, { method: "DELETE" });
    if (wasOpen) {
      state.chatId = null;
      $("#chat-title").textContent = "New chat";
      drawWelcome();
    }
    await loadChats();
  } else if (act === "rename-folder" && folderId) {
    const folder = state.folders.find((f) => f.id === folderId);
    const name = await enter("Rename folder", { value: folder?.name || "", max: 60,
      save: async (n) => { await patch(`/api/folders/${encodeURIComponent(folderId)}`, { name: n }); return n; } });
    if (name) await loadChats();
  } else if (act === "delete-folder" && folderId) {
    if (!await sure("Delete this folder?", "Its chats are kept.")) return;
    await api(`/api/folders/${encodeURIComponent(folderId)}`, { method: "DELETE" });
    await loadChats();
  }
}

/**
 * TODO (task R14). Wire the sidebar once (start() calls this):
 *   #convs click: a [data-chat-menu] -> preventDefault + stopPropagation, chatMenu(it, Number(its dataset.chatMenu));
 *                 a [data-folder-menu] -> the same with folderMenu; else a .conv -> openChat(Number(id)) unless state.busy
 *   drag and drop: dragstart on a .conv -> e.dataTransfer.setData("text/plain", its id);
 *                 dragover -> preventDefault, remove class "drop" everywhere, add it to the .folder under the pointer (or #convs);
 *                 drop -> preventDefault, remove "drop", moveChat(id, the .folder's Number(dataset.folder) or null)
 *   #cmenu click on a button[data-act] -> menuAction(its data-act, the button)
 *   a click anywhere outside #cmenu while it is open, or Escape -> closeMenu()
 *   #new-folder click -> if (await newFolder()) loadChats()
 */
function setupSidebar() {
  const convs = $("#convs");
  const cmenu = $("#cmenu");

  // Click handling on sidebar
  convs.addEventListener("click", async (e) => {
    const chatMenuBtn = e.target.closest("[data-chat-menu]");
    if (chatMenuBtn) {
      e.preventDefault();
      e.stopPropagation();
      chatMenu(chatMenuBtn, Number(chatMenuBtn.dataset.chatMenu));
      return;
    }
    const folderMenuBtn = e.target.closest("[data-folder-menu]");
    if (folderMenuBtn) {
      e.preventDefault();
      e.stopPropagation();
      folderMenu(folderMenuBtn, Number(folderMenuBtn.dataset.folderMenu));
      return;
    }
    const conv = e.target.closest(".conv");
    if (conv) {
      pics.close();
      const id = Number(conv.dataset.id);
      if (!state.busy) { state.userPicked = true; openChat(id); }
    }
  });

  // Drag and drop on sidebar
  convs.addEventListener("dragstart", (e) => {
    const conv = e.target.closest(".conv");
    if (conv) {
      e.dataTransfer.setData("text/plain", String(conv.dataset.id));
    }
  });

  convs.addEventListener("dragover", (e) => {
    e.preventDefault();
    document.querySelectorAll(".drop").forEach((el) => el.classList.remove("drop"));
    const folder = e.target.closest(".folder");
    if (folder) {
      folder.classList.add("drop");
    } else {
      convs.classList.add("drop");
    }
  });

  convs.addEventListener("drop", (e) => {
    e.preventDefault();
    document.querySelectorAll(".drop").forEach((el) => el.classList.remove("drop"));
    const chatId = Number(e.dataTransfer.getData("text/plain"));
    const folder = e.target.closest(".folder");
    const folderId = folder ? Number(folder.dataset.folder) : null;
    moveChat(chatId, folderId);
  });

  // Context menu click handling
  cmenu.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-act]");
    if (btn) {
      menuAction(btn.dataset.act, btn);
    }
  });

  // Close menu when clicking outside
  document.addEventListener("click", (e) => {
    if (!cmenu.hidden && !cmenu.contains(e.target)) {
      closeMenu();
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !cmenu.hidden) {
      closeMenu();
    }
  });

  // New folder button
  $("#new-folder").addEventListener("click", async () => {
    const id = await newFolder();
    if (id) await loadChats();
  });
}

/** Wire everything once at start. */
async function start() {
  state.follow = new Follow($("#thread"), (on) => { $("#jump").hidden = on; });
  new ResizeObserver(() => state.follow.stick()).observe($("#thread"));          // the browser opens beside the chat: the end stays in sight
  $("#jump").addEventListener("click", () => state.follow.bottom(true));
  codeActions($("#messages"));
  sourceActions($("#messages"));
  $("#composer").addEventListener("submit", (e) => {
    e.preventDefault();
    if (state.busy) stopAnswer(); else send();
  });
  $("#input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
  });
  document.addEventListener("keydown", (e) => {            // Escape stops the answer being written (CH-6)
    if (e.key === "Escape" && state.busy && !e.defaultPrevented && $("#cmenu").hidden && $("#pmenu").classList.contains("hidden") &&
      !document.body.dataset.view && !document.querySelector("dialog[open]")) stopAnswer();   // not for a menu, a question, Images or a key for the browser
  });
  $("#new-chat").addEventListener("click", () => {
    pics.close();
    if (state.busy) return;
    state.userPicked = true;
    state.chatId = null;
    loadDraft();
    const show = () => {
      if (state.chatId !== null) return;           // another chat was opened meanwhile
      $("#chat-title").textContent = "New chat";
      if (state.ctx) drawContext({ ...state.ctx, used: 0 });
      drawWelcome();
    };
    if (state.profile === "uncensored") glitch(show); else show();
    loadChats();
  });
  $("#chat-title").addEventListener("dblclick", () => { if (state.chatId) renameChat(state.chatId, $("#chat-title").textContent); });
  $("#search").addEventListener("input", () => loadChats());
  $("#profile").addEventListener("click", () => $("#pmenu").classList.toggle("hidden"));
  $("#pmenu").querySelectorAll(".opt").forEach((opt) => {
    opt.addEventListener("click", () => {
      if (!opt.dataset.profile) return;           // the settings link
      state.userPicked = true;
      const pick = () => {
        setProfile(opt.dataset.profile);
        if (opt.dataset.profile === "uncensored") pickModel();
        $("#pmenu").classList.add("hidden");
        state.chatId = null;
        $("#chat-title").textContent = "New chat";
        if (state.ctx) drawContext({ ...state.ctx, used: 0 });
        drawWelcome();
      };
      if (opt.dataset.profile === "uncensored") glitch(pick);
      else pick();
    });
  });
  document.querySelectorAll('input[name="theme"]').forEach((radio) => {
    if (radio.value === document.documentElement.dataset.themePref) radio.checked = true;
    radio.addEventListener("input", () => window.setTheme(radio.value));
  });
  let savedMode = null;
  try { savedMode = localStorage.getItem("coder-mode"); } catch { /* private mode */ }
  if (savedMode) {
    const el = document.querySelector(`input[name="mode"][value="${savedMode}"]`);
    if (el) el.checked = true;
  }
  document.querySelectorAll('input[name="mode"]').forEach((radio) => {
    radio.addEventListener("input", () => { try { localStorage.setItem("coder-mode", radio.value); } catch { /* ignore */ } });
  });
  $("#input").addEventListener("input", saveDraft);
  watchLock();
  setupBrowser();
  setupFiles();
  setupSidebar();
  pics = setupImages({ opened: quiet, closed: () => setProfile(state.profile) }) || pics;
  setProfile(state.profile);
  await loadChats();
  if (state.userPicked || state.chatId) return;            // the user already chose while the list was loading
  if (state.chats.length > 0) await openChat(state.chats[0].id);
  else { loadDraft(); drawWelcome(); }
}

start();
