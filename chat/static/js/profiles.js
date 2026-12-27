// The profiles page (chat/coder/templates/profiles.html, chat/SPEC.md §12.5). ES module.
// Each function below is one task. Fill in only the one your task names; keep the others.
// Never set inline styles except the CSS variable --w on the budget segments.
import { fill, sure } from "./dialog.js";

const $ = (sel) => document.querySelector(sel);
const state = { profile: null, data: null, timers: {} };
const TYPES = [["systematic_review", "Systematic reviews"], ["meta_analysis", "Meta-analyses"], ["rct", "Randomised trials"],
  ["guideline", "Guidelines"], ["review", "Reviews"]];
const LANGS = [["english", "English"], ["dutch", "Dutch"]];
const PRESETS = [["strict", "Strict", "Reviews, meta-analyses and guidelines · last 10 years · humans"],
  ["balanced", "Balanced", "+ randomised trials · last 15 years · humans"], ["broad", "Broad", "All study types · any year"]];
const KIND = { pubmed: "PubMed", website: "Website", file: "Document" };
const GROUPS = [["guidelines", "Guidelines"], ["medicines", "Medicines"], ["research", "Research"], ["patients", "Patient information"], ["documents", "Your documents"],
  ["websites", "Other websites"]];

/** fetch() for /api with the CSRF header; on 401 go to /login. (done) */
async function api(path, opts = {}) {
  const headers = { "X-Coder": "1", ...(opts.json !== undefined ? { "Content-Type": "application/json" } : {}) };
  const res = await fetch(path, { method: opts.method || "GET", headers,
    body: opts.json !== undefined ? JSON.stringify(opts.json) : opts.body });
  if (res.status === 401) { location.href = "/login"; throw new Error("signed out"); }
  if (res.status === 423) { location.replace("/unlock"); throw new Error("locked"); }       // ENCRYPTION.md: the passkey lock
  return res;
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

/** "1.2k" for 1234, "950" for 950. (done) */
function fmt(n) {
  if (n < 1000) return String(n);
  const s = (n / 1000).toFixed(1);
  return (s.endsWith(".0") ? s.slice(0, -2) : s) + "k";
}

/** Show a short message under the sources (or clear it). (done) */
function say(text, bad = false) {
  const m = $("#pf-msg");
  m.textContent = text || "";
  m.classList.toggle("bad", bad);
}

/** Run fn after `ms` without new calls for the same key (typing in a note saves once you pause). (done) */
function later(key, fn, ms = 600) {
  clearTimeout(state.timers[key]);
  state.timers[key] = setTimeout(fn, ms);
}

/**
 * TODO (task B16). The context bar (SPEC §12.5): for budget = {used, max, parts: [{label, tokens}]}:
 *   #budget-bar: keep its span.half, then one <i> per part, each with the CSS variable --w = tokens / max (0–1),
 *     title "LABEL: N tokens"; class "over" on the bar when used > max / 2
 *   #budget-text: "USED of MAX tokens (P%)" with fmt() numbers and P = round(100 * used / max)
 *   #budget-legend: <li><b>LABEL</b> fmt(tokens)</li> per part
 *   #budget-hint: used > max / 2 -> "This profile takes more than half of the context: remove a document or shorten
 *     the notes so there is room for the conversation." ; else "Room left for the conversation: fmt(max - used) tokens."
 */
function drawBudget(budget) {
  const { used, max, parts } = budget;
  const bar = $("#budget-bar");
  // Clear existing <i> elements, keep span.half
  bar.querySelectorAll("i").forEach((i) => i.remove());
  for (const p of parts) {
    const i = document.createElement("i");
    i.style.setProperty("--w", (p.tokens / max).toFixed(3));
    i.title = `${p.label}: ${fmt(p.tokens)} tokens`;
    bar.appendChild(i);
  }
  bar.classList.toggle("over", used > max / 2);
  const pct = round(100 * used / max);
  $("#budget-text").textContent = `${fmt(used)} of ${fmt(max)} tokens (${pct}%)`;
  const legend = $("#budget-legend");
  // "Instructions" is the built-in rules plus yours: say so, so an empty box with 761 tokens makes sense (UI-5)
  const own = (state.data?.instructions || "").trim();
  const name = (p) => (p.label === "Instructions" ? (own ? "Built-in rules + your instructions" : "Built-in rules") : p.label);
  legend.innerHTML = parts.map((p) => `<li><b>${esc(name(p))}</b> ${fmt(p.tokens)}</li>`).join("");
  const hint = $("#budget-hint");
  if (used > max / 2) {
    hint.textContent = "This profile takes more than half of the context: remove a document or shorten the notes so there is room for the conversation.";
  } else {
    hint.textContent = `Room left for the conversation: ${fmt(max - used)} tokens.`;
  }
}

function round(n) { return Math.round(n); }

/**
 * TODO (task B16). One source card (SPEC §12.5):
 * <article class="src-card[ off]" data-source="ID" data-kind="KIND">
 *   <header><span class="src-kind">PubMed|Website|Document</span><b>TITLE</b>[<small>fmt(tokens) tokens</small> for files]
 *     <label class="switch" title="On or off"><input type="checkbox" data-enabled[ checked]><span class="track"></span></label>
 *     <button type="button" class="iconbtn trash" data-delete title="Remove">(bin)</button></header>
 *   for pubmed: <div class="filters"> per TYPES <label><input type="checkbox" data-type="KEY"[ checked]> LABEL</label>,
 *     <label>Last <select data-years> options "" (any), 5, 10, 15, 20 (selected = filters.years) </select> years</label>,
 *     <label><input type="checkbox" data-humans[ checked]> Humans only</label>,
 *     per LANGS <label><input type="checkbox" data-lang="KEY"[ checked]> LABEL</label> </div>
 *   <textarea data-note rows="2" maxlength="1000" placeholder="Note for the model, e.g. …">NOTE</textarea>
 * </article>
 * Placeholders: pubmed "Only use reliable studies: …", website "When to use this site…", file "What this document is…".
 */
function cardHtml(s) {
  const enabled = s.enabled ? " checked" : "";
  const off = s.enabled ? "" : " off";
  let h = `<article class="src-card${off}" data-source="${esc(s.id)}" data-kind="${s.kind}">`;
  const name = s.label || s.title;
  let desc;
  if (s.kind === "file") {
    desc = `${fmt(s.tokens || 0)} tokens`;
  } else if (s.kind === "pubmed") {
    const pkey = s.filters?.preset;
    const p = pkey ? PRESETS.find((x) => x[0] === pkey) : null;
    desc = p ? p[1] : "Custom filters";
  } else {
    desc = s.domain || "";
  }
  const bubble = s.kind === "file" ? "\uD83D\uDCD4" : esc(name.charAt(0).toUpperCase());
  const note = (s.note || "").trim();                 // the note under the name: what the source is for (UI-5)
  h += `<header><span class="bubble">${bubble}</span><div class="who"><b>${esc(name)}</b><small>${esc(desc)}</small>` +
    `${note ? `<small class="sub" title="${esc(note)}">${esc(note)}</small>` : ""}</div>`;
  h += `<label class="switch" title="${s.enabled ? "On" : "Off"}"><input type="checkbox" data-enabled${enabled}><span class="track"></span></label>`;
  h += `<button type="button" class="iconbtn trash" data-delete title="Remove" aria-label="Remove ${esc(name)}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3"/></svg></button></header>`;
  const isPubmed = s.kind === "pubmed";
  h += `<details class="more"${isPubmed ? " open" : ""}><summary>${isPubmed ? "Strictness and note" : "Note"}</summary>`;
  if (isPubmed) {
    const f = s.filters || {};
    const cur = f.preset || "custom";
    h += `<div class="presets">`;
    for (const [key, presetName, desc] of PRESETS) {
      h += `<button type="button" class="preset${cur === key ? " on" : ""}" data-preset="${key}"><b>${presetName}</b><small>${desc}</small></button>`;
    }
    h += `</div>`;
    h += `<details class="custom"${cur === "custom" ? " open" : ""}><summary>Customise</summary>`;
    h += `<div class="filters">`;
    for (const [key, label] of TYPES) {
      const on = (f.types && f.types.includes(key)) ? " checked" : "";
      h += `<label><input type="checkbox" data-type="${key}"${on}> ${label}</label>`;
    }
    const yr = f.years;
    h += `<label>Last <select data-years>`;
    for (const y of ["", 5, 10, 15, 20]) {         // 15: the Balanced preset (PR-3)
      h += `<option value="${y}"${String(y) === String(yr ?? "") ? " selected" : ""}>${y || "any"}</option>`;
    }
    h += `</select> years</label>`;
    const humans = f.humans ? " checked" : "";
    h += `<label><input type="checkbox" data-humans${humans}> Humans only</label>`;
    for (const [key, label] of LANGS) {
      const on = (f.languages && f.languages.includes(key)) ? " checked" : "";
      h += `<label><input type="checkbox" data-lang="${key}"${on}> ${label}</label>`;
    }
    h += `</div></details>`;
  }
  const placeholders = { pubmed: "Only use reliable studies: \u2026", website: "When to use this site\u2026", file: "What this document is\u2026" };
  h += `<textarea data-note rows="2" maxlength="1000" placeholder="${placeholders[s.kind]}">${esc(s.note || "")}</textarea>`;
  h += `</details></article>`;
  return h;
}

// Which groups are folded. On a phone the long default lists start folded; a group you open or close stays that way,
// and a source you just added opens its group.
const folds = { profile: null, seen: new Set() };
function groupOpen(g, list) {
  const old = document.querySelector(`.pf-group[data-group="${g}"]`);
  const same = folds.profile === state.profile;
  if (same && list.some((s) => !folds.seen.has(s.id))) return true;
  if (same && old) return old.open;
  return !(matchMedia("(max-width: 560px)").matches && (g === "guidelines" || g === "medicines"));
}

/** Draw the whole profile: tabs (aria-selected on the open one), instructions, web switch, cards, budget. (done) */
function draw() {
  const d = state.data;
  document.querySelectorAll(".pf-tab").forEach((t) => t.setAttribute("aria-selected", String(t.dataset.profile === state.profile)));
  const tab = document.querySelector(`.pf-tab[data-profile="${state.profile}"]`);
  if ($("#pf-name") && tab) { $("#pf-name").textContent = tab.textContent; $("#pf-desc").textContent = tab.dataset.desc || ""; }
  document.querySelector(".pf-about .orb")?.classList.toggle("eh", state.profile === "evidence");
  if ($("#pf-how")) $("#pf-how").hidden = state.profile !== "evidence";
  const add = $("#add-defaults");
  if (add) add.hidden = state.profile !== "evidence";
  if ($("#pf-web-hint")) $("#pf-web-hint").textContent = state.profile === "evidence"
    ? (d.web ? "On: open web pages can end up as sources. Off is safer." : "Off: only the trusted sources are used.")
    : "Searches the web when a question needs current or outside facts.";
  if (document.activeElement !== $("#pf-instructions")) $("#pf-instructions").value = d.instructions;
  $("#pf-web").checked = d.web;
  const sources = d.sources;
  if (sources.length === 0) {
    $("#pf-sources").innerHTML = '<p class="small muted">No sources yet.</p>';
  } else {
    let html = "";
    for (const [g, title] of GROUPS) {
      const list = sources.filter((s) => (s.group || "websites") === g);
      if (list.length === 0) continue;
      const on = list.filter((s) => s.enabled).length;
      html += `<details class="pf-group" data-group="${esc(g)}"${groupOpen(g, list) ? " open" : ""}><summary><span class="title">${esc(title)}</span><small>${on} of ${list.length} on</small></summary>`;
      html += `<div class="pf-list">${list.map(cardHtml).join("")}</div>`;
      html += `</details>`;
    }
    $("#pf-sources").innerHTML = html;
  }
  folds.profile = state.profile;
  folds.seen = new Set(sources.map((s) => s.id));
  $("#add-pubmed").hidden = d.sources.some((s) => s.kind === "pubmed");
  drawBudget(d.budget);
}

/** Load GET /api/profiles/PROFILE into state.data and draw it. (done) */
async function load(profile) {
  state.profile = profile;
  const res = await api(`/api/profiles/${profile}`);
  state.data = await res.json();
  try { localStorage.setItem("dewdrop-profile-tab", profile); } catch { /* ignore */ }
  draw();
}

/** Reload the profile after a change, keeping the cursor where it is. (done) */
async function refresh() {
  const res = await api(`/api/profiles/${state.profile}`);
  state.data = await res.json();
  const focus = document.activeElement?.closest("[data-source]") ? null : document.activeElement;
  if (!focus || !document.activeElement.matches("textarea")) draw();
  else drawBudget(state.data.budget);
}

/** The filters of a PubMed card from its checkboxes and select: {types, years, humans, languages}. (done) */
function readFilters(card) {
  const years = card.querySelector("[data-years]").value;
  return { types: [...card.querySelectorAll("[data-type]:checked")].map((x) => x.dataset.type),
    years: years ? Number(years) : null, humans: card.querySelector("[data-humans]").checked,
    languages: [...card.querySelectorAll("[data-lang]:checked")].map((x) => x.dataset.lang) };
}

/**
 * TODO (task B17). Wire the page once:
 *   .pf-tab click -> load(its profile)
 *   #pf-instructions input -> later("instr", PATCH /api/profiles/P {instructions}, then #pf-saved "Saved" and refresh())
 *   #pf-web change -> PATCH {web: checked}, refresh()
 *   #pf-sources: input on [data-note] -> later("note"+id, PATCH .../sources/ID {note}, refresh());
 *     change on [data-enabled] -> PATCH {enabled}; on a filter control -> PATCH {filters: readFilters(card)}; then refresh();
 *     click on [data-delete] -> sure("Remove this source?"), DELETE .../sources/ID, refresh()
 *   #add-pubmed -> POST .../sources {kind: "pubmed"}; #add-website -> url = enter("Add a website"),
 *     POST {kind: "website", url}; not ok -> say(the error, true); then refresh()
 *   #add-doc change -> for each file: FormData "file", POST .../documents; not ok -> say(error, true) else say("Added NAME.");
 *     clear the input; refresh()
 * Then load the tab from localStorage "dewdrop-profile-tab" if it exists on the page, else the first tab.
 */
async function start() {
  document.querySelectorAll(".pf-tab").forEach((t) => {
    t.addEventListener("click", () => load(t.dataset.profile));
  });
  const profileApi = (json) => api(`/api/profiles/${state.profile}`, { method: "PATCH", json });
  const sourceApi = (id, json) => api(`/api/profiles/${state.profile}/sources/${id}`, { method: "PATCH", json });
  $("#pf-instructions").addEventListener("input", () => {
    later("instr", async () => {
      try { await profileApi({ instructions: $("#pf-instructions").value }); } catch { /* ignore */ }
      const s = $("#pf-saved");
      s.textContent = "Saved";
      setTimeout(() => { s.textContent = ""; }, 1500);
      refresh();
    });
  });
  $("#pf-web").addEventListener("change", async () => {
    try { await profileApi({ web: $("#pf-web").checked }); } catch { /* ignore */ }
    refresh();
  });
  $("#pf-sources").addEventListener("input", (ev) => {
    const target = ev.target;
    if (target.matches("[data-note]") && target.closest("[data-source]")) {
      const card = target.closest("[data-source]");
      const id = card.dataset.source;
      later("note" + id, async () => {
        let ok = true;
        try { ok = (await sourceApi(id, { note: target.value })).ok; } catch { ok = false; }
        const sum = card.querySelector(".more > summary");       // a short "Saved ✓" next to Note (PR-1)
        if (sum) {
          sum.dataset.saved = ok ? "Saved ✓" : "Not saved";
          clearTimeout(sum._t);
          sum._t = setTimeout(() => { delete sum.dataset.saved; }, 1600);
        }
        const res = await api(`/api/profiles/${state.profile}`);      // only the budget changes: keep the cards
        state.data = await res.json();
        drawBudget(state.data.budget);
      });
    } else if (target.matches("[data-enabled]") && target.closest("[data-source]")) {
      const card = target.closest("[data-source]");
      const id = card.dataset.source;
      const enabled = target.checked;
      setTimeout(async () => {
        try { await sourceApi(id, { enabled }); } catch { /* ignore */ }
        refresh();
      }, 0);
    } else if ((target.matches("[data-type]") || target.matches("[data-years]") || target.matches("[data-humans]") || target.matches("[data-lang]")) && target.closest("[data-source]")) {
      const card = target.closest("[data-source]");
      const id = card.dataset.source;
      setTimeout(async () => {
        try { await sourceApi(id, { filters: { ...readFilters(card), preset: "custom" } }); } catch { /* ignore */ }
        refresh();
      }, 0);
    }
  });
  $("#pf-sources").addEventListener("click", (ev) => {
    const presetBtn = ev.target.closest("[data-preset]");
    if (presetBtn) {
      const card = presetBtn.closest("[data-source]");
      const id = card.dataset.source;
      const presets = [...card.querySelectorAll("[data-lang]:checked")].map((x) => x.dataset.lang);
      (async () => {
        try { await sourceApi(id, { filters: { preset: presetBtn.dataset.preset, languages: presets } }); } catch { /* ignore */ }
        refresh();
      })();
      return;
    }
    const del = ev.target.closest("[data-delete]");
    if (del) {
      const card = del.closest("[data-source]");
      const id = card.dataset.source;
      sure("Remove this source?", "You can add it again later.", "Remove").then((yes) => {
        if (!yes) return;
        const removeCard = () => card.remove();
        const restoreCard = () => {
          const container = $("#pf-sources");
          const msg = container.querySelector("p.small");
          if (msg) msg.remove();
          container.insertAdjacentHTML("beforeend", cardHtml({ id, kind: card.dataset.kind, title: "", enabled: true, note: "", filters: {}, tokens: 0 }));
          const newCard = container.querySelector(`[data-source="${id}"]`);
          if (newCard) {
            newCard.querySelectorAll("[data-note]").forEach((el) => { el.value = card.querySelector("[data-note]")?.value || ""; });
            newCard.querySelectorAll("[data-enabled]").forEach((el) => { el.checked = card.querySelector("[data-enabled]")?.checked || false; });
            newCard.querySelectorAll("[data-type]").forEach((el) => { el.checked = card.querySelector(`[data-type="${el.dataset.type}"]`)?.checked || false; });
            newCard.querySelectorAll("[data-lang]").forEach((el) => { el.checked = card.querySelector(`[data-lang="${el.dataset.lang}"]`)?.checked || false; });
            newCard.querySelectorAll("[data-humans]").forEach((el) => { el.checked = card.querySelector("[data-humans]")?.checked || false; });
            const yrs = newCard.querySelector("[data-years]");
            const oldYrs = card.querySelector("[data-years]");
            if (yrs && oldYrs) yrs.value = oldYrs.value;
          }
        };
        (async () => {
          try {
            await api(`/api/profiles/${state.profile}/sources/${id}`, { method: "DELETE" });
            removeCard();
          } catch {
            restoreCard();
          }
          refresh();
        })();
      });
    }
  });
  $("#add-pubmed").addEventListener("click", async () => {
    try {
      const res = await api(`/api/profiles/${state.profile}/sources`, { method: "POST", json: { kind: "pubmed" } });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ error: "Failed to add PubMed source" }));
        say(err.error || "Failed to add PubMed source", true);
        return;
      }
    } catch (e) {
      say(String(e), true);
      return;
    }
    refresh();
  });
  $("#add-website").addEventListener("click", async () => {
    const added = await fill("Add a website", [
      { name: "url", label: "Address", hint: "For example rivm.nl", max: 500, kind: "url", need: true },
      { name: "title", label: "Name (optional)", hint: "For example NHG-Standaarden", max: 120 },
      { name: "group", label: "Group", value: "websites", options: GROUPS.filter(([g]) => !["research", "documents"].includes(g)) },
      { name: "note", label: "When to use it (optional)", hint: "For example: first choice for primary care", max: 1000 },
    ], { yes: "Add", save: async (got) => {
      const res = await api(`/api/profiles/${state.profile}/sources`, { method: "POST", json: { kind: "website", url: got.url, note: got.note } });
      const made = await res.json().catch(() => null);
      if (!res.ok) throw new Error(made?.error || "Failed to add website");
      const extra = { ...(got.title ? { title: got.title } : {}), ...(got.group !== "websites" ? { group: got.group } : {}) };
      if (Object.keys(extra).length) {
        const more = await sourceApi(made.id, extra).catch(() => null);
        if (!more?.ok) say("The website was added, but not its name or group.", true);
      }
      return true;
    } });
    if (!added) return;
    refresh();
  });
  $("#add-defaults").addEventListener("click", async () => {
    try {
      const res = await api(`/api/profiles/${state.profile}/defaults`, { method: "POST" });
      if (!res.ok) {
        say("That did not work, try again.", true);
        return;
      }
      const data = await res.json();
      if (data.added > 0) {
        say(`Added ${data.added} source${data.added === 1 ? "" : "s"}.`);
      } else {
        say("You already have all the default sources.");
      }
    } catch (e) {
      say(String(e), true);
    }
    refresh();
  });
  $("#add-doc").addEventListener("change", async () => {
    const files = $("#add-doc").files;
    for (const file of files) {
      const fd = new FormData();
      fd.append("file", file);
      try {
        const res = await fetch(`/api/profiles/${state.profile}/documents`, {
          method: "POST", headers: { "X-Coder": "1" }, body: fd
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({ error: "Failed to add document" }));
          say(err.error || "Failed to add document", true);
        } else {
          say("Added " + file.name);
        }
      } catch (e) {
        say(String(e), true);
      }
    }
    $("#add-doc").value = "";
    refresh();
  });
  const saved = localStorage.getItem("dewdrop-profile-tab");
  if (saved) {
    await load(saved);
  } else {
    const first = document.querySelector(".pf-tab");
    if (first) await load(first.dataset.profile);
  }
}

start();
