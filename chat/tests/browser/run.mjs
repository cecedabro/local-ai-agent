// Browser tests for Dewdrop: drive a real headless Chromium against the app (chat/tests/browser/serve.py).
// Protected (human-owned). Run: make chat-browser-test   (CHROME_BIN picks the browser)
//   smoke:   sign in with the password, send a message, wait for the finished answer, no console errors
//   round 2: phases, code blocks + download, scroll freeze + "Latest", stop, folders (chat/SPEC.md §11)
//   round 3: the profiles page (notes, filters, a website, a document, the budget bar), sources under answers
//   round 4: Clear Source's trail, thinking and checked quotes; PubMed strictness (C); the app icon picker
//   round 5: MeSH chips in the trail, study-type badges, the Dutch guideline sources and #add-defaults
//   round 6: files in and out: attach (chip with tokens, a refused file), a file the model made, "Download as" (§16)
//   round 15: the tidy-up: no fixed badge, menu tick, context bar, phone sizes, folded sources, sign out in settings
//   Uncensored look: the falling code (matrix.js) starts, stops and stands still with reduced motion; the glitch cleans up
//   passkey lock: /account and /unlock with a virtual passkey that can make a key (chat/ENCRYPTION.md)
//   browser panel: watch, take over, type (encrypted), give back; the question before a change (§21), with a stand-in service
//   images: below New chat, every step of a job on the page, look, use again, the rule, delete, back to the chat, phone width; the text leaves sealed (§22)
//   a picture in a chat that the model made: the bar, the picture, large, after a reload, on a phone (§26)
//   the wire: during all of the above nothing typed or answered was readable between the browser and the app (chat/ENCRYPTION.md)
//   passkey: add a passkey on /account (Chromium's virtual authenticator), sign out, sign in with it
import { execFileSync, spawn } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import net from "node:net";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const PORT = 8000 + Math.floor(Math.random() * 900);
const BASE = `http://localhost:${PORT}`;
const PY = process.env.PYTHON || join(HERE, "..", "..", ".venv", "bin", "python");
const CHROME = process.env.CHROME_BIN || ["/usr/bin/chromium", "/usr/bin/google-chrome", "/usr/bin/chromium-browser",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"].find(existsSync);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const failures = [];
const data = mkdtempSync(join(tmpdir(), "dewdrop-bt-"));
const profile = mkdtempSync(join(tmpdir(), "dewdrop-chrome-"));
const server = spawn(PY, [join(HERE, "serve.py"), String(PORT), data], { stdio: "inherit", env: { ...process.env, LISTEN: String(PORT + 1000) } });
// Where Cloudflare sits: everything between the browser and the app goes through here and is kept, to look for readable text at the end (ENCRYPTION.md, "On the way").
const wire = [];
const tap = net.createServer((a) => {
  const b = net.connect(PORT + 1000, "127.0.0.1");
  for (const [from, to] of [[a, b], [b, a]]) { from.on("data", (d) => { wire.push(d); to.write(d); }); from.on("end", () => to.end()); from.on("error", () => to.destroy()); }
}).listen(PORT);
let chrome;

async function waitFor(fn, ms, what) {
  const end = Date.now() + ms;
  for (;;) {
    try { const v = await fn(); if (v) return v; } catch { /* not yet */ }
    if (Date.now() > end) throw new Error("timed out waiting for " + what);
    await sleep(150);
  }
}

async function main() {
  if (!CHROME) throw new Error("no Chromium found; set CHROME_BIN");
  await waitFor(async () => (await fetch(BASE + "/healthz")).ok, 30000, "the app to start");
  const dport = 9400 + Math.floor(Math.random() * 500);
  chrome = spawn(CHROME, ["--headless=new", "--no-sandbox", "--disable-gpu", `--remote-debugging-port=${dport}`,
    `--user-data-dir=${profile}`, "about:blank"], { stdio: "ignore" });
  const target = await waitFor(async () => (await (await fetch(`http://127.0.0.1:${dport}/json`)).json())
    .find((t) => t.type === "page"), 60000, "Chromium");
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((r) => (ws.onopen = r));
  let id = 0; const pend = {}; const errors = [];
  ws.onmessage = (m) => {
    const j = JSON.parse(m.data);
    if (j.id && pend[j.id]) { pend[j.id](j); delete pend[j.id]; }
    if (j.method === "Runtime.exceptionThrown") errors.push(j.params.exceptionDetails.exception?.description || j.params.exceptionDetails.text);
    if (j.method === "Runtime.consoleAPICalled" && j.params.type === "error") errors.push(j.params.args.map((a) => a.value ?? a.description).join(" "));
    if (j.method === "Page.javascriptDialogOpening") {         // Dewdrop asks on its own page (dialog.js): a phone can block these
      errors.push("the browser's own pop-up: " + j.params.message);
      ws.send(JSON.stringify({ id: ++id, method: "Page.handleJavaScriptDialog", params: { accept: false } }));
    }
  };
  const cmd = (method, params = {}) => new Promise((r) => { pend[++id] = r; ws.send(JSON.stringify({ id, method, params })); })
    .then((j) => { if (j.error) throw new Error(method + ": " + j.error.message); return j.result; });
  const ev = async (expr) => (await cmd("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true })).result.value;
  /** Answer Dewdrop's own question: `re` is its title, `text` goes in its field, `yes` false is Cancel. */
  const reply = async (re, { text = null, yes = true } = {}) => {
    await waitFor(() => ev(`${re}.test(document.querySelector('dialog.say[open] h2')?.textContent)`), 5000, `the question ${re}`);
    if (text !== null) await ev(`document.querySelector('dialog.say input').value=${JSON.stringify(text)}`);
    await ev(`document.querySelector('dialog.say .say-row button:${yes ? "last" : "first"}-child').click()`);
  };
  const go = async (path) => { await cmd("Page.navigate", { url: BASE + path }); await sleep(700); await waitFor(() => ev("document.readyState==='complete'"), 15000, path); };
  /** As waitFor, for a new page: also until it is loaded. Before that tunnel.js has not run, and a fetch() from here would go outside the channel. */
  const arrived = async (fn, ms, what) => { await waitFor(fn, ms, what); await waitFor(() => ev("document.readyState==='complete'"), 15000, what); };
  await cmd("Runtime.enable"); await cmd("Page.enable"); await cmd("Network.enable");

  if (process.env.SLOW) await cmd("Emulation.setCPUThrottlingRate", { rate: Number(process.env.SLOW) });        // SLOW=6: as slow as GitHub's machine, or slower
  const only = process.env.ONLY && new RegExp(`^smoke|${process.env.ONLY}`);       // ONLY="wire|passkey": some of the checks, while working on one
  async function check(name, fn) {
    if (only && !only.test(name)) return;
    errors.length = 0;
    try { await fn(); if (errors.length) throw new Error("console errors: " + errors.join(" | ")); console.log("ok   " + name); }
    catch (e) { failures.push(name); console.log("FAIL " + name + ": " + e.message); }
  }

  const shot = async (name) => { if (process.env.SHOTS) (await import("node:fs")).writeFileSync(join(process.env.SHOTS, name), Buffer.from((await cmd("Page.captureScreenshot", { format: "png" })).data, "base64")); };
  await check("smoke: password sign-in, send a message, answer finishes", async () => {
    await go("/login");
    await ev(`(()=>{const f=document.getElementById('login-form');f.username.value='cedric';f.password.value='browser-test-password';f.requestSubmit()})()`);
    await arrived(() => ev(`location.pathname==='/' && !!document.getElementById('composer')`), 10000, "the chat page");
    await sleep(800);
    await ev(`(()=>{document.getElementById('input').value='And for an autocomplete?';document.getElementById('composer').requestSubmit()})()`);
    await waitFor(() => ev(`!!document.querySelector('.u .msg.user')`), 5000, "your message bubble (.u .msg.user)");
    await waitFor(() => ev(`[...document.querySelectorAll('.ai .meta2')].some(m=>/tokens/.test(m.textContent)&&/Copy/.test(m.textContent))`), 30000, "the finished answer's stats line");
    const text = await ev(`document.querySelector('.ai:last-of-type .bub')?.textContent||''`);
    if (!/150–200 ms/.test(text)) throw new Error("answer text missing: " + text.slice(0, 80));
    if (!(await ev(`!!document.querySelector('.ai .bub pre code')`))) throw new Error("markdown code block not rendered");
    if (await ev(`!!document.querySelector('.ai .bub .orb.tiny')`)) throw new Error("the tiny writing drop should be gone when done");
    await waitFor(() => ev(`document.querySelectorAll('#convs .conv').length>=1`), 3000, "the chat in the sidebar");
    if (!/autocomplete/.test(await ev(`document.getElementById('chat-title').textContent`))) throw new Error("the title at the top is not the chat's title");
    const gap = await ev(`document.getElementById('composer').getBoundingClientRect().right-document.getElementById('send').getBoundingClientRect().right`);
    if (gap > 30) throw new Error("the send button is not at the right end of the composer (" + Math.round(gap) + "px from it)");
  });

  const last = (sel) => `[...document.querySelectorAll('.ai')].pop()?.querySelector('${sel}')`;
  const sendText = (t) => ev(`(()=>{document.getElementById('input').value=${JSON.stringify(t)};document.getElementById('composer').requestSubmit()})()`);
  const idle = () => waitFor(() => ev(`!document.getElementById('send').classList.contains('stop')`), 40000, "the answer to finish");

  await check("round 2: reading phase shimmers, the tiny drop fills while writing", async () => {
    await sendText("hello again");
    await waitFor(() => ev(`${last(".orb")}?.dataset.phase==='reading'||${last(".orb")}?.dataset.phase==='thinking'`), 3000, "the reading phase on the orb");
    const label = await ev(`${last(".phase-label")}?.textContent||''`);
    if (!/Reading|Thinking/.test(label)) throw new Error("phase label: " + label);
    if ((await ev(`getComputedStyle(${last(".phase-label")}).animationName`)) !== "sweep") throw new Error("the phase label does not shimmer");
    await waitFor(() => ev(`${last(".orb.tiny")}?.dataset.phase==='writing'`), 8000, "the tiny drop filling (data-phase=writing)");
    await idle();
  });

  await check("round 2: code is coloured and downloads as its file", async () => {
    const dir = mkdtempSync(join(tmpdir(), "dewdrop-dl-"));
    await cmd("Page.setDownloadBehavior", { behavior: "allow", downloadPath: dir });
    await sendText("make me an html page");
    await idle();
    if ((await ev(`${last(".code-head .lang")}?.textContent`)) !== "page.html") throw new Error("the code block does not name page.html");
    if (!(await ev(`!!${last(".code .hljs-tag, .code .hljs-name")}`))) throw new Error("the code is not coloured (no .hljs-tag)");
    await ev(`${last("[data-download]")}.click()`);
    const file = join(dir, "page.html");
    await waitFor(() => existsSync(file), 5000, "page.html in the downloads");
    const got = (await import("node:fs")).readFileSync(file, "utf8");
    if (!got.includes('<p class="x">Hello</p>')) throw new Error("downloaded file: " + got.slice(0, 80));
    rmSync(dir, { recursive: true, force: true });
  });

  await check("round 2: scrolling up keeps your place; Latest and sending go back down", async () => {
    await sendText("a long one please");
    await waitFor(() => ev(`(()=>{const t=document.getElementById('thread');return t.scrollHeight>t.clientHeight*2})()`), 15000, "a long answer");
    const box = await ev(`(()=>{const r=document.getElementById('thread').getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]})()`);
    await cmd("Input.dispatchMouseEvent", { type: "mouseWheel", x: box[0], y: box[1], deltaX: 0, deltaY: -40 });
    await sleep(300);
    const a = await ev(`document.getElementById('thread').scrollTop`);
    await sleep(1500);
    const b = await ev(`document.getElementById('thread').scrollTop`);
    if (Math.abs(b - a) > 2) throw new Error(`the page kept scrolling while you read (${a} -> ${b})`);
    if (await ev(`document.getElementById('jump').hidden`)) throw new Error("#jump (↓ Latest) is not shown");
    await ev(`document.getElementById('jump').click()`);
    await sleep(400);
    const gap = await ev(`(()=>{const t=document.getElementById('thread');return t.scrollHeight-t.scrollTop-t.clientHeight})()`);
    if (gap > 60) throw new Error("Latest did not go to the bottom (" + gap + "px left)");
    await idle();
    await ev(`document.getElementById('thread').scrollTop=0`);
    await sleep(200);
    await sendText("hi");
    await sleep(500);
    const gap2 = await ev(`(()=>{const t=document.getElementById('thread');return t.scrollHeight-t.scrollTop-t.clientHeight})()`);
    if (gap2 > 60) throw new Error("after sending, the page did not scroll to your message (" + gap2 + "px from the bottom)");
    await idle();
  });

  await check("round 2: stop ends the answer and keeps what was written", async () => {
    await sendText("another long one");
    await waitFor(() => ev(`(${last(".bub")}?.textContent||'').length>200`), 15000, "some text");
    if (!(await ev(`document.getElementById('send').classList.contains('stop')`))) throw new Error("#send is not a stop button while writing");
    await ev(`document.getElementById('send').click()`);
    await waitFor(() => ev(`!!${last(".note.stopped")}`), 6000, "the Stopped note");
    await idle();
    const chats = await ev(`fetch('/api/chats').then(r=>r.json())`);
    const chat = await ev(`fetch('/api/chats/${chats[0].id}').then(r=>r.json())`);
    const m = chat.messages.filter((x) => x.role === "assistant").pop();
    if (!m.stopped || m.content.length < 50 || m.content.length > 2000) throw new Error("stored answer: stopped=" + m.stopped + ", " + m.content.length + " chars");
  });

  await check("Escape stops an answer, but not while a menu is open", async () => {
    const esc = () => ev(`document.getElementById('input').dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}))`);
    await sendText("a long one please");
    await waitFor(() => ev(`document.querySelector('#send').classList.contains('has-drop')&&(${last(".bub")}?.textContent||'').length>5`), 10000, "the answer being written");
    await ev(`document.getElementById('profile').click()`);
    await esc();
    await sleep(300);
    if (await ev(`!!${last(".note.stopped")}`)) throw new Error("Escape in an open menu stopped the answer");
    await ev(`document.getElementById('profile').click()`);
    await esc();
    await waitFor(() => ev(`!!${last(".note.stopped")}`), 5000, "the answer stopped");
    await idle();
  });

  await check("round 2: folders: new folder, move a chat with the menu, delete a chat", async () => {
    await ev(`document.getElementById('new-folder').click()`);
    await reply(/New folder/, { text: "  " });
    await waitFor(() => ev(`/Type something/.test(document.querySelector('.say .say-bad').textContent)`), 3000, "a word about the empty name");
    await reply(/New folder/, { text: "Work" });
    await waitFor(() => ev(`[...document.querySelectorAll('.folder summary span')].some(s=>s.textContent==='Work')`), 5000, "the folder Work");
    const before = await ev(`document.querySelectorAll('#convs .conv').length`);
    await ev(`document.querySelector('#convs .conv [data-chat-menu]').click()`);
    await waitFor(() => ev(`!document.getElementById('cmenu').hidden`), 3000, "the ⋯ menu");
    await ev(`document.querySelector('#cmenu button[data-act=move][data-folder]:not([data-folder=""])').click()`);
    await waitFor(() => ev(`!!document.querySelector('.folder .conv')`), 5000, "the chat inside the folder");
    await ev(`document.querySelector('.folder .conv [data-chat-menu]').click()`);
    await waitFor(() => ev(`!document.getElementById('cmenu').hidden`), 3000, "the ⋯ menu");
    await ev(`document.querySelector('#cmenu button[data-act=rename]').click()`);
    await reply(/Rename chat/, { text: "A new name" });
    await waitFor(() => ev(`/A new name/.test(document.querySelector('.folder .conv').textContent)&&!document.querySelector('dialog.say')`), 5000, "the new name");
    await ev(`document.querySelector('.folder .conv [data-chat-menu]').click()`);
    await ev(`document.querySelector('#cmenu button[data-act=delete]').click()`);
    if ((await ev(`document.activeElement.textContent`)) !== "Cancel") throw new Error("Enter would delete right away");
    await reply(/Delete this chat/, { yes: false });
    await sleep(300);
    if ((await ev(`document.querySelectorAll('#convs .conv').length`)) !== before) throw new Error("Cancel deleted it");
    await ev(`document.querySelector('.folder .conv [data-chat-menu]').click()`);
    await ev(`document.querySelector('#cmenu button[data-act=delete]').click()`);
    await reply(/Delete this chat/);
    await waitFor(() => ev(`document.querySelectorAll('#convs .conv').length===${before - 1}`), 5000, "the chat deleted");
  });

  await check("round 3: profiles page: note, filter, website, document, budget", async () => {
    await go("/profiles");
    await waitFor(() => ev(`document.querySelectorAll('.pf-tab').length===2`), 5000, "two profile tabs");
    await ev(`document.querySelector('.pf-tab[data-profile=evidence]').click()`);
    await waitFor(() => ev(`document.querySelectorAll('.src-card').length===17`), 5000, "the seeded PubMed and 16 guideline, medicine and patient cards");
    if (!(await ev(`document.querySelector('.pf-tab[data-profile=evidence]').getAttribute('aria-selected')==='true'`))) throw new Error("the open tab is not aria-selected");
    if (!(await ev(`document.querySelectorAll('#budget-bar i').length>=1 && /tokens/.test(document.getElementById('budget-text').textContent)`))) throw new Error("no budget bar");
    await ev(`(()=>{const t=document.querySelector('.src-card[data-kind=pubmed] [data-note]');t.value='Alleen RCTs en reviews';t.dispatchEvent(new Event('input',{bubbles:true}))})()`);
    await ev(`(()=>{const c=document.querySelector('.src-card[data-kind=pubmed] [data-type=review]');c.click()})()`);
    await sleep(1500);
    const p = await ev(`fetch('/api/profiles/evidence').then(r=>r.json())`);
    const pub = p.sources.find((s) => s.kind === "pubmed");
    if (pub.note !== "Alleen RCTs en reviews") throw new Error("the note was not saved: " + JSON.stringify(pub.note));
    if (!pub.filters.types.includes("review")) throw new Error("the filter was not saved: " + JSON.stringify(pub.filters));
    await ev(`document.getElementById('add-website').click()`);
    await waitFor(() => ev(`document.querySelectorAll('dialog.say[open] .say-fields :is(input,select)').length===4`), 5000, "address, name, group and note");
    await reply(/Add a website/, { text: "" });
    await waitFor(() => ev(`/type something/.test(document.querySelector('.say .say-bad').textContent)`), 3000, "a word about the empty address");
    await ev(`(()=>{const f=document.querySelectorAll('.say-fields :is(input,select)');f[1].value='Kinderartsen';f[2].value='guidelines';f[3].value='Eerste keus bij kinderen'})()`);
    await reply(/Add a website/, { text: "nvk.nl" });
    await waitFor(() => ev(`[...document.querySelectorAll('.pf-group[data-group=guidelines] .src-card')].some(c=>c.querySelector('b').textContent==='Kinderartsen'&&/nvk.nl/.test(c.textContent)&&/Eerste keus/.test(c.textContent))`), 5000, "the nvk.nl card");
    const doc = join(data, "richtlijn.md");
    (await import("node:fs")).writeFileSync(doc, "# Richtlijn\n" + "Vitamine D advies. ".repeat(300));
    const node = await cmd("DOM.querySelector", { nodeId: (await cmd("DOM.getDocument")).root.nodeId, selector: "#add-doc" });
    await cmd("DOM.setFileInputFiles", { nodeId: node.nodeId, files: [doc] });
    await waitFor(() => ev(`!!document.querySelector('.src-card[data-kind=file]')`), 8000, "the document card");
    await waitFor(() => ev(`/richtlijn\.md/.test(document.getElementById('budget-legend').textContent)`), 5000, "the document in the budget legend");
    // a profile document is read first in every Clear Source answer (SPEC §15.4): take it out again for the later rounds
    await ev(`fetch('/api/profiles/evidence').then(r=>r.json()).then(p=>Promise.all(p.sources.filter(s=>s.kind==='file')
      .map(s=>fetch('/api/profiles/evidence/sources/'+s.id,{method:'DELETE',headers:{'X-Coder':'1'}}))))`);
  });

  await check("round 3: a searched answer shows numbered sources and citation links", async () => {
    await go("/");
    await waitFor(() => ev(`!!document.getElementById('composer')`), 5000, "the chat page");
    await ev(`document.getElementById('new-chat').click()`);
    await sendText("search: do I need a flu shot?");
    await idle();
    if (!(await ev(`${last(".sources details.src .src-open")}?.href==='https://www.rivm.nl/griepprik'`))) throw new Error("no source card under the answer");
    if (!(await ev(`${last("a.cite")}?.textContent==='1'`))) throw new Error("[1] is not a citation link");
    await ev(`${last("a.cite")}.click()`);
    await waitFor(() => ev(`${last("details.src")}?.open===true`), 3000, "the source card to open when [1] is tapped");
    if (!/Wie krijgt hem/.test(await ev(`${last("details.src blockquote")}?.textContent||''`))) throw new Error("the source card has no quote");
  });

  await check("round 4: Clear Source: search trail, thinking, quotes checked against the source", async () => {
    await go("/");
    await waitFor(() => ev(`!!document.getElementById('composer')`), 5000, "the chat page");
    await ev(`document.getElementById('profile').click()`);
    await ev(`document.querySelector('#pmenu .opt[data-profile=evidence]').click()`);
    await waitFor(() => ev(`document.documentElement.dataset.profile==='evidence'`), 3000, "html[data-profile=evidence]");
    if ((await ev(`document.getElementById('input').placeholder`)) !== "Ask Clear Source…") throw new Error("placeholder is not 'Ask Clear Source…'");
    await sendText("Is apixaban veilig bij een eGFR onder 30?");
    await waitFor(() => ev(`!!${last(".trail .step.search")}`), 15000, "a live trail step while researching");
    await idle();
    const sum = await ev(`${last(".trail summary")}?.textContent||''`);
    if (!/^Researched · \d+ search/.test(sum)) throw new Error("trail summary: " + sum);
    if ((await ev(`${last(".trail")}.querySelectorAll('li.stage>.orb').length`)) !== 4) throw new Error("the trail has no four stages with a drop (§15.6)");
    if (!(await ev(`!!${last(".bub .short .lbl")}`))) throw new Error("the opening summary is not in its box");
    if (!(await ev(`!!${last("blockquote.q-ok p .q-mark")}`))) throw new Error("the ✓ is not right after the quote");
    if (!(await ev(`!!${last('.trail a[href^="https://pubmed.ncbi.nlm.nih.gov/?term="]')}`))) throw new Error("the PubMed search is not a link");
    if (!/Thought/.test(await ev(`${last(".thought summary")}?.textContent||''`))) throw new Error("no thinking block");
    if (!(await ev(`!!${last("blockquote.q-ok .q-mark")}`))) throw new Error("the real quote has no ✓");
    if (await ev(`!!${last("blockquote.q-bad")}`)) throw new Error("the made-up quote is still in the answer (SPEC §15.5 tidy)");
    const note = await ev(`${last(".verify-note summary")}?.textContent||''`);
    if (!/no source|geen bron/.test(note)) throw new Error("no note about sentences without a source");
    if (!/removed|verwijderd/.test(note)) throw new Error("no note about the removed quote: " + note);
  });

  await check("round 14: no Quick/Think in Clear Source, the quote opens its source, the send drop, a draft stays", async () => {
    if (await ev(`getComputedStyle(document.querySelector('.composer .seg[aria-label="Answer mode"]')).display!=='none'`)) throw new Error("Quick/Think shows in Clear Source");
    if (!(await ev(`!!${last("blockquote.q-ok.q-link[data-qn]")}`))) throw new Error("the checked quote is not a link to its source");
    await ev(`${last("blockquote.q-ok.q-link")}.click()`);
    await waitFor(() => ev(`!!${last("details.src[open]")}`), 3000, "the quote opens its source card");
    await sendText("Helpt paracetamol bij hoofdpijn?");
    await waitFor(() => ev(`!!document.querySelector('#send.has-drop .sd-orb') && /^Stop/.test(document.querySelector('#send').title) && !document.querySelector('.sd-label')`), 5000, "the stop button is a drop that names the phase in its title");
    await idle();
    await waitFor(() => ev(`!document.querySelector('#send .sd-orb')`), 3000, "the drop goes when the answer is done");
    await ev(`(()=>{const i=document.getElementById('input');i.value='a draft for later';i.dispatchEvent(new Event('input'))})()`);
    await go("/");
    await waitFor(() => ev(`document.getElementById('input').value==='a draft for later'`), 5000, "the draft is back after a reload");
    await ev(`(()=>{const i=document.getElementById('input');i.value='';i.dispatchEvent(new Event('input'))})()`);
  });

  await check("round 14: the style guide and the Clear Source explainer draw with the app's own code", async () => {
    await go("/static/styleguide.html");
    await waitFor(() => ev(`document.querySelectorAll('#sg-cs details.src').length===5 && !!document.querySelector('#sg-cs .q-link') && document.querySelectorAll('#sg-drops .orb').length===7`), 5000, "the guide's samples");
    await go("/static/clear-source.html");
    await waitFor(() => ev(`document.querySelectorAll('.fl-ribbon .orb.live').length===6 && document.querySelectorAll('.fl-step').length===6`), 5000, "the explainer's steps");
    await go("/");
    await waitFor(() => ev(`!!document.getElementById('composer')`), 5000, "back to the chat");
  });

  await check("round 5: Clear Source: MeSH headings in the trail, study types on the sources", async () => {
    const chips = await ev(`[...(${last(".trail")}?.querySelectorAll('.mesh i')||[])].map(i=>i.textContent)`);
    if (JSON.stringify(chips) !== '["Renal Insufficiency, Chronic"]') throw new Error("MeSH chips: " + JSON.stringify(chips));
    const href = await ev(`${last('.trail a[href^="https://pubmed.ncbi.nlm.nih.gov/?term="]')}?.href||''`);
    if (!href.includes("MeSH")) throw new Error("the PubMed link is not the exact search: " + href);
    const badge = await ev(`${last(".sources details.src .stype")}?.textContent||''`);
    if (!["Meta-analysis", "Meta-analyse"].includes(badge)) throw new Error("study type badge: " + JSON.stringify(badge));
  });

  await check("round 5: the Dutch guideline sources and the add-defaults button", async () => {
    await go("/profiles");
    await waitFor(() => ev(`document.querySelectorAll('.pf-tab').length===2`), 5000, "profile tabs");
    await ev(`document.querySelector('.pf-tab[data-profile=evidence]').click()`);
    await waitFor(() => ev(`!!document.querySelector('.src-card[data-kind=website]')`), 5000, "the website cards");
    const p = await ev(`fetch('/api/profiles/evidence').then(r=>r.json())`);
    const lareb = p.sources.find((x) => x.domain === "lareb.nl");
    if (!lareb || !p.sources.some((x) => x.domain === "richtlijnendatabase.nl")) throw new Error("the Dutch guideline sites are not there by default");
    const groups = await ev(`[...document.querySelectorAll('.pf-group')].map(g=>g.dataset.group)`);
    if (JSON.stringify(groups.slice(0, 3)) !== '["guidelines","medicines","research"]') throw new Error("source groups: " + JSON.stringify(groups));
    if ((await ev(`document.querySelector('.pf-group[data-group=medicines] .src-card b')?.textContent`)) !== "Farmacotherapeutisch Kompas") throw new Error("the sources do not show their names");
    await ev(`fetch('/api/profiles/evidence/sources/${lareb.id}',{method:'DELETE',headers:{'X-Coder':'1'}})`);
    await ev(`document.getElementById('add-defaults').click()`);
    await waitFor(() => ev(`/Added 1 source/.test(document.getElementById('pf-msg').textContent)`), 5000, "'Added 1 source.'");
    await waitFor(async () => (await ev(`fetch('/api/profiles/evidence').then(r=>r.json())`)).sources.some((x) => x.domain === "lareb.nl"), 5000, "lareb.nl back");
    await ev(`document.getElementById('add-defaults').click()`);
    await waitFor(() => ev(`/already have/.test(document.getElementById('pf-msg').textContent)`), 5000, "'You already have all the default sources.'");
  });

  await check("round 4: PubMed strictness (design C) and the app icon picker", async () => {
    await go("/profiles");
    await waitFor(() => ev(`document.querySelectorAll('.pf-tab').length===2`), 5000, "profile tabs");
    await ev(`document.querySelector('.pf-tab[data-profile=evidence]').click()`);
    await waitFor(() => ev(`!!document.querySelector('.src-card[data-kind=pubmed] .preset[data-preset=strict]')`), 5000, "the Strict choice");
    await ev(`document.querySelector('.src-card[data-kind=pubmed] .preset[data-preset=strict]').click()`);
    await waitFor(async () => (await ev(`fetch('/api/profiles/evidence').then(r=>r.json())`)).sources.find((x) => x.kind === "pubmed").filters.preset === "strict", 5000, "the preset saved");
    await waitFor(() => ev(`document.querySelector('.src-card[data-kind=pubmed] .preset.on')?.dataset.preset==='strict'`), 5000, "Strict marked as chosen");
    await ev(`document.querySelector('.src-card[data-kind=website] [data-enabled]').click()`);
    await waitFor(async () => (await ev(`fetch('/api/profiles/evidence').then(r=>r.json())`)).sources.find((x) => x.kind === "website").enabled === false, 5000, "the on/off switch saved");
    await go("/account");
    await waitFor(() => ev(`!!document.querySelector('#icon-pick button.on')`), 5000, "the current icon marked");
    await ev(`document.querySelector('#icon-pick button[data-icon=blossom]').click()`);
    await waitFor(() => ev(`/home screen/.test(document.getElementById('icon-msg').textContent)`), 5000, "the saved message");
    if ((await ev(`fetch('/api/me').then(r=>r.json())`)).icon !== "blossom") throw new Error("icon not saved");
  });

  await check("round 6: attach files, a file the model made, download an answer (SPEC §16)", async () => {
    await go("/");
    await waitFor(() => ev(`!!document.getElementById('composer')`), 5000, "the chat page");
    await ev(`document.getElementById('profile').click()`);
    await ev(`document.querySelector('#pmenu .opt[data-profile=general]').click()`);
    await waitFor(() => ev(`document.documentElement.dataset.profile==='general'`), 3000, "the general profile");
    await ev(`document.getElementById('new-chat').click()`);
    await sleep(400);
    const accept = await ev(`document.getElementById('file-input').accept`);
    if (!/\.pdf/.test(accept) || !/\.docx/.test(accept)) throw new Error("#file-input accept: " + accept);
    const pick = (name, body) => ev(`(()=>{const dt=new DataTransfer();dt.items.add(new File([${JSON.stringify(body)}],${JSON.stringify(name)}));` +
      `const i=document.getElementById('file-input');i.files=dt.files;i.dispatchEvent(new Event('change',{bubbles:true}))})()`);
    await pick("notes.md", "# Notes\nBring water and a towel to every practice.");
    await waitFor(() => ev(`!!document.querySelector('#file-chips .file:not(.err)')`), 5000, "the file chip");
    const chip = await ev(`document.querySelector('#file-chips .file:not(.err)').textContent`);
    if (!/notes\.md/.test(chip) || !/token/.test(chip)) throw new Error("the chip should show the name and its tokens: " + chip);
    if (await ev(`document.querySelector('#file-chips .file:not(.err)').dataset.kind`) !== "text") throw new Error("chip data-kind");
    await pick("old.doc", "x");
    await waitFor(() => ev(`!!document.querySelector('#file-chips .file.err')`), 5000, "a chip for the refused file (.file.err)");
    if (!/docx/.test(await ev(`document.querySelector('#file-chips .file.err').textContent`))) throw new Error("the refused chip has no reason");
    await waitFor(() => ev(`!document.querySelector('#file-chips .file.err')`), 9000, "the refused chip to go away after 6 s");
    await sendText("make a word file <b>please</b>");
    await idle();
    if (!(await ev(`!![...document.querySelectorAll('.u')].pop()?.querySelector('.file')`))) throw new Error("no file chip on your message");
    const card = last(".files-out a.file-card");
    await waitFor(() => ev(`!!${card}`), 5000, "the download card (.files-out a.file-card)");
    if ((await ev(`${card}.dataset.kind`)) !== "docx" || !(await ev(`${card}.hasAttribute('download')`))) throw new Error("card data-kind/download");
    if (!/^\/api\/files\/\d+$/.test(await ev(`${card}.getAttribute('href')`))) throw new Error("card href");
    if (!/Weekplan\.docx/.test(await ev(`${card}.textContent`))) throw new Error("card name");
    if ((await ev(`${card}.querySelector('.fi')?.textContent.trim().toLowerCase()`)) !== "docx") throw new Error("card .fi");
    if (!/KB|B$/.test(await ev(`${card}.querySelector('small')?.textContent||''`))) throw new Error("card size");
    const ct = await ev(`fetch(${card}.getAttribute('href')).then(r=>r.headers.get('content-type'))`);
    if (!/wordprocessingml/.test(ct)) throw new Error("download type " + ct);
    await ev(`${last(".meta2 .dl")}.click()`);
    await waitFor(() => ev(`!${last(".dl-menu")}?.hidden`), 3000, "the Download as menu (.dl-menu)");
    const links = await ev(`[...${last(".dl-menu")}.querySelectorAll('a')].map(a=>a.getAttribute('href'))`);
    if (links.length !== 4 || !links.every((h) => /^\/api\/messages\/\d+\/export\?format=(md|docx|pdf|html)$/.test(h)))
      throw new Error("menu links: " + JSON.stringify(links));
    const pdf = await ev(`fetch(${last(".dl-menu")}.querySelector('a[href$="pdf"]').getAttribute('href')).then(r=>r.headers.get('content-type'))`);
    if (pdf !== "application/pdf") throw new Error("export pdf type " + pdf);
    await cmd("Page.reload"); await sleep(1200); await waitFor(() => ev("document.readyState==='complete'"), 15000, "the page again");                          // the newest chat opens again
    await waitFor(() => ev(`!!document.querySelector('.ai .files-out a.file-card')`), 6000, "the card again after a reload");
    if (await ev(`!!document.querySelector('.u .msg.user b')`)) throw new Error("your own text is not escaped");
    if (!/<b>please<\/b>/.test(await ev(`[...document.querySelectorAll('.u .msg.user')].pop().textContent`))) throw new Error("typed text lost");
  });

  await check("a picture in a chat: smaller before it is sent, a thumbnail, in your message, large, again after a reload (SPEC §16.7)", async () => {
    await go("/");
    await waitFor(() => ev(`!!document.getElementById('composer')`), 5000, "the chat page");
    await ev(`document.getElementById('profile').click()`);
    await ev(`document.querySelector('#pmenu .opt[data-profile=general]').click()`);
    await ev(`document.getElementById('new-chat').click()`);
    await sleep(400);
    const add = (name) => ev(`(async()=>{const c=document.createElement('canvas');c.width=3000;c.height=2000;const g=c.getContext('2d');g.fillStyle='#2a7';g.fillRect(0,0,3000,2000);g.fillStyle='#fd4';g.fillRect(900,500,1200,900);
      const b=await new Promise(r=>c.toBlob(r,'image/png')),d=new DataTransfer();d.items.add(new File([b],'${name}',{type:'image/png'}));
      const i=document.getElementById('file-input');i.files=d.files;i.dispatchEvent(new Event('change',{bubbles:true}))})()`);
    const thumb = `document.querySelectorAll('#file-chips .file.photo img').length`;
    await add("a.png"); await waitFor(() => ev(`${thumb}===1`), 8000, "the thumbnail");
    await add("b.png"); await waitFor(() => ev(`${thumb}===2`), 8000, "the second thumbnail");
    await sleep(300); await shot("chat-photo-chip.png");
    await ev(`document.querySelector('#file-chips .photo button').click()`);
    await waitFor(() => ev(`${thumb}===1`), 3000, "one to be taken away");
    await sendText("what is on this picture?");
    await idle();
    const mine = `[...document.querySelectorAll('.u')].pop()`;
    await waitFor(() => ev(`${mine}.querySelectorAll('.pic img').length===1&&${mine}.querySelector('.pic img').naturalWidth===1536`), 5000, "the picture in your message, made smaller");
    if ((await ev(`${mine}.querySelector('.msg.user').textContent`)) !== "what is on this picture?") throw new Error("your text");
    await ev(`${mine}.scrollIntoView({block:"start"})`); await sleep(300); await shot("chat-photo.png");
    await ev(`${mine}.querySelector('.pic').click()`);
    await waitFor(() => ev(`!!document.querySelector('dialog.pic-view[open] img')?.naturalWidth`), 3000, "the picture, large");
    await ev(`document.querySelector('dialog.pic-view').click()`);
    await waitFor(() => ev(`!document.querySelector('dialog.pic-view')`), 3000, "it to close");
    await cmd("Page.reload"); await sleep(1200); await waitFor(() => ev("document.readyState==='complete'"), 15000, "the page again");
    await waitFor(() => ev(`${mine}?.querySelector('.pic img')?.naturalWidth===1536`), 6000, "the picture after a reload");
  });

  await check("round 15: honest top bar, menu tick, context bar, phone sizes, folded sources, sign out", async () => {
    await go("/");
    await waitFor(() => ev(`!!document.querySelector('#convs .conv')`), 5000, "the chats");
    await ev(`document.getElementById('new-chat').click()`);
    await sendText("html please");
    await idle();
    if (await ev(`!!document.getElementById('model')`)) throw new Error("the fixed 'model ready' badge is back");
    const on = await ev(`[...document.querySelectorAll('#pmenu .opt.on')].map(o=>o.dataset.profile+o.getAttribute('aria-current')).join()`);
    if (on !== (await ev(`document.documentElement.dataset.profile`)) + "true") throw new Error("the menu marks " + on);
    await waitFor(() => ev(`document.getElementById('compress').getBoundingClientRect().height>0&&/^Context [1-9]/.test(document.getElementById('ctx-text').textContent)`), 5000, "the context bar, also in a small chat");
    await cmd("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
    try {
      await go("/");
      await waitFor(() => ev(`!!${last(".dl")}`), 5000, "the last answer");
      const h = (sel) => ev(`Math.round(document.querySelector('${sel}').getBoundingClientRect().height)`);
      for (const sel of [".ai:last-of-type [data-copy]", ".ai:last-of-type .dl", "#menu", "#profile", "#send"])
        if ((await h(sel)) < 44) throw new Error(sel + " is smaller than 44 px on a phone");
      if ((await h(".ai:last-of-type>.orb")) !== 0) throw new Error("the drop still takes room next to a finished answer");
      await ev(`${last(".dl")}.click()`);
      if (await ev(`${last(".dl-menu")}.getBoundingClientRect().right>innerWidth||${last(".dl-menu")}.getBoundingClientRect().left<0`)) throw new Error("the Download menu falls off the screen");
      await sendText("a long one please");
      await waitFor(() => ev(`/Writing/.test(document.querySelector('#send').title)`), 8000, "the phase in the stop button's title");
      await idle();
      await go("/profiles");
      await ev(`document.querySelector('.pf-tab[data-profile=evidence]').click()`);
      await waitFor(() => ev(`!!document.querySelector('.pf-group[data-group=guidelines]')`), 5000, "the source groups");
      const isOpen = (g) => ev(`document.querySelector('.pf-group[data-group=${g}]').open`);
      if ((await isOpen("guidelines")) || (await isOpen("medicines"))) throw new Error("the long lists are not folded on a phone");
      if (!(await ev(`document.getElementById('pf-instructions').getBoundingClientRect().top<document.getElementById('pf-sources').getBoundingClientRect().top`))) throw new Error("instructions come after the sources");
      await ev(`document.querySelector('.pf-group[data-group=guidelines]>summary').click()`);
      await ev(`document.querySelector('.pf-group[data-group=guidelines] [data-enabled]').click()`);
      await waitFor(() => ev(`/^8 of|^9 of 10/.test(document.querySelector('.pf-group[data-group=guidelines] small').textContent)`), 5000, "the count after a switch");
      if (!(await isOpen("guidelines"))) throw new Error("an opened group folds again after a change");
      await ev(`document.querySelector('.pf-group[data-group=guidelines] [data-enabled]').click()`);
      await sleep(600);
    } finally { await cmd("Emulation.clearDeviceMetricsOverride"); }
    await go("/account");
    await ev(`document.getElementById('logout').click()`);
    await arrived(() => ev(`location.pathname==='/login'`), 5000, "the sign-in page after signing out");
    if ((await ev(`fetch('/api/me').then(r=>r.status)`)) !== 401) throw new Error("still signed in");
    errors.length = 0;                                                    // that 401 is ours
    await ev(`(()=>{const f=document.getElementById('login-form');f.username.value='cedric';f.password.value='browser-test-password';f.requestSubmit()})()`);
    await arrived(() => ev(`location.pathname==='/'`), 10000, "signing in again");
  });

  await check("thinking opens with one tap while the model still thinks, and stays open (SPEC §13.3)", async () => {
    await go("/");
    await waitFor(() => ev(`!!document.getElementById('composer')`), 5000, "the chat page");
    await ev(`document.documentElement.dataset.profile='uncensored'`);                    // where it was reported
    await ev(`(()=>{document.getElementById('mode-think').click();document.getElementById('input').value='ponder this';document.getElementById('composer').requestSubmit()})()`);
    const t = "[...document.querySelectorAll('.ai')].pop()?.querySelector('.thought')";
    await waitFor(() => ev(`/thought3 /.test(${t}?.textContent||'')`), 10000, "the thinking block");
    const where = () => ev(`${t}.querySelector('summary').getBoundingClientRect().y`);
    const tap = async () => {                                                             // a finger takes ~150 ms, and taps what it sees: in view and standing still
      await ev(`${t}.querySelector('summary').scrollIntoView({block:'center',behavior:'instant'})`);
      await waitFor(async () => { const y = await where(); await sleep(250); return y === (await where()); }, 5000, "the page to stand still");
      const [x, y, hit] = await ev(`(()=>{const s=${t}.querySelector('summary'),r=s.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2,e=document.elementFromPoint(x,y);
        return [x,y,s.contains(e)?'':e?e.outerHTML.slice(0,120):'nothing']})()`);
      if (hit) throw new Error(`the title can't be tapped at ${Math.round(x)},${Math.round(y)}: ${hit} is there`);
      for (const type of ["mousePressed", "mouseReleased"]) {
        await cmd("Input.dispatchMouseEvent", { type, x, y, button: "left", clickCount: 1 });
        if (type === "mousePressed") await sleep(150);
      }
    };
    await tap();
    await sleep(700);
    if (!(await ev(`${t}.open`))) throw new Error("it is shut again while the model thinks");
    const before = await ev(`${t}.querySelector('.thought-text').textContent.length`);
    await sleep(500);
    if (!((await ev(`${t}.querySelector('.thought-text').textContent.length`)) > before)) throw new Error("the open block does not grow");
    if (await ev(`[...document.querySelectorAll('.ai')].pop().querySelector('.bub').textContent.trim()!==''`)) throw new Error("the answer had already begun: the test is too late");
    await waitFor(() => ev(`/Copy/.test([...document.querySelectorAll('.ai .meta2')].pop()?.textContent||'')`), 30000, "the finished answer");
    if (!(await ev(`${t}.open`))) throw new Error("it shut when the answer was done");
    if (!/^Thought for \d+ s$/.test(await ev(`${t}.querySelector('summary').textContent`))) throw new Error("no thinking time in the title");
    const words = await ev(`${t}.querySelector('.thought-text').textContent.trim().split(/\\s+/)`);
    if (words.length !== 60 || words[0] !== "thought0" || words[59] !== "thought59") throw new Error("thinking lost or doubled: " + words.length);
    await tap();
    await waitFor(async () => !(await ev(`${t}.open`)), 2000, "a second tap to shut it");
  });

  await check("home-screen app on a phone: the page itself is full height, the message box sits at the bottom edge", async () => {
    await cmd("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
    try {
      const root = `document.documentElement.getBoundingClientRect().height`;
      await go("/");
      await waitFor(() => ev(`!!document.getElementById('composer')`), 5000, "the chat page");
      await ev(`document.documentElement.style.minHeight='0'`);                            // leaves only the height rule
      if ((await ev(root)) >= 844) throw new Error("the rule also applies in a browser tab");
      // Chromium can't imitate a home-screen app here, so the app's own rule is told to apply to any phone
      const found = await ev(`[...document.styleSheets].flatMap(s=>[...s.cssRules]).filter(r=>r.media&&/display-mode: ?standalone/.test(r.media.mediaText)&&` +
        `/^html:has\\(body\\.app\\)/.test(r.cssRules[0]?.selectorText||'')).map(r=>{r.media.mediaText='(max-width:760px)';return 1}).length`);
      if (found !== 1) throw new Error("no full-height rule for the home-screen app");
      if ((await ev(root)) !== 844) throw new Error("the page is not 100vh tall, so iOS keeps the app short: " + (await ev(root)));
      await ev(`document.documentElement.style.minHeight=''`);
      const gap = () => ev(`innerHeight-document.querySelector('.dock').getBoundingClientRect().bottom`);
      if ((await gap()) !== 0) throw new Error("a gap under the message box: " + (await gap()));
      await cmd("Emulation.setDeviceMetricsOverride", { width: 390, height: 782, deviceScaleFactor: 1, mobile: true });   // short, then grown
      await sleep(300);
      if ((await gap()) !== 0) throw new Error("a gap in the short app");
      await cmd("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
      await sleep(300);
      if ((await gap()) !== 0 || (await ev(`document.documentElement.classList.contains('kb-open')`))) throw new Error("it does not follow when the app grows");
      if (await ev(`(scrollTo(0,200),scrollY)`)) throw new Error("the page scrolls behind the app");
    } finally {
      await cmd("Emulation.clearDeviceMetricsOverride");
    }
  });

  await check("browser panel: open, take over, type, give back; the model asks before a site and a change (SPEC §21)", async () => {
    await cmd("Emulation.setDeviceMetricsOverride", { width: 1400, height: 850, deviceScaleFactor: 1, mobile: false });
    try {
      await go("/");
      await waitFor(() => ev(`!!document.getElementById('web-open')`), 5000, "the browser button");
      await ev(`(document.getElementById('new-chat').click(),document.querySelector('#pmenu .opt[data-profile=general]').click())`);
      await ev(`document.getElementById('web-open').click()`);
      await waitFor(() => ev(`document.getElementById('web-view').width===800 && /Click in the page/.test(document.getElementById('web-who').textContent)`), 8000, "a picture of the page");
      await sleep(400);                                             // it slides in
      const box = await ev(`(()=>{const w=document.getElementById('web').getBoundingClientRect(),m=document.querySelector('.main').getBoundingClientRect();return w.left>=m.right-2&&w.right<=innerWidth+1&&w.bottom<=innerHeight+1&&m.width>=330})()`);
      if (!box) throw new Error("the panel is not beside the chat");
      await ev(`window.sent=[];(f=>{window.fetch=(u,o)=>{if(String(u).includes('/input'))sent.push(o.body);return f(u,o)}})(window.fetch)`);
      await ev(`(document.getElementById('web-start').value='griep prik',document.getElementById('web-blank').requestSubmit())`);
      await waitFor(() => ev(`document.getElementById('web').dataset.at==='search'&&document.getElementById('web-url').value==='griep prik'`), 5000, "a search from the address bar");
      await ev(`document.getElementById('web-take').click()`);
      await waitFor(() => ev(`!document.getElementById('web').classList.contains('mine')`), 5000, "giving it back again");
      const spot = JSON.parse(await ev(`JSON.stringify(document.getElementById('web-view').getBoundingClientRect())`));
      for (const type of ["mousePressed", "mouseReleased"]) await cmd("Input.dispatchMouseEvent", { type, x: spot.x + spot.width / 2, y: spot.y + 60, button: "left", clickCount: 1 });
      await waitFor(() => ev(`document.getElementById('web').classList.contains('mine')`), 5000, "having the browser after a click in the page");
      await waitFor(() => ev(`sent.length>1`), 5000, "the click itself");
      await ev(`sent.length=0`);
      await ev(`document.getElementById('web-keys').focus()`);
      await cmd("Input.insertText", { text: "geheim" });
      await waitFor(() => ev(`sent.length>0`), 5000, "the typed text being sent");
      if (await ev(`sent.some(b=>b.includes('geheim'))||!JSON.parse(sent[0]).sealed`)) throw new Error("typed text is sent readable");
      if ((await ev(`document.getElementById('web-note').textContent`)) !== "") throw new Error("a complaint after typing");
      await ev(`document.getElementById('web-take').click()`);
      await waitFor(() => ev(`!document.getElementById('web').classList.contains('mine')`), 5000, "giving it back");
      await ev(`document.getElementById('web-close').click()`);
      const bid = () => ev(`(()=>{document.getElementById('input').value='place a bid';document.getElementById('composer').requestSubmit()})()`);
      const idle = () => waitFor(() => ev(`!document.getElementById('send').classList.contains('stop')`), 30000, "the answer being done");
      await bid();
      await waitFor(() => ev(`!document.getElementById('ask').hidden && /Use shop.example/.test(document.getElementById('ask').textContent)`), 20000, "the question about the site");
      const free = await ev(`(()=>{const r=(q)=>document.querySelector(q).getBoundingClientRect(),a=r('#ask');return a.bottom<=r('#composer').top&&a.right<=r('#web').left&&a.top>=r('#thread').bottom-1})()`);
      if (!free) throw new Error("the question covers the message box, the chat or the browser");
      await waitFor(() => ev(`!document.getElementById('web').hidden&&document.getElementById('web').classList.contains('works')&&!document.getElementById('web-take').hidden`), 5000, "the panel opening by itself while the model works");
      await ev(`document.querySelector('#ask [data-yes=true]').click()`);
      await waitFor(() => ev(`!document.getElementById('web-cursor').hasAttribute('hidden')&&/translate/.test(document.getElementById('web-cursor').style.transform)`), 8000, "the cursor of the model");
      await shot("browser-panel.png");
      await idle();
      await bid();                                                  // the site is allowed now, the change is not
      await waitFor(() => ev(`!document.getElementById('ask').hidden && /Click “Plaats bod” on shop.example/.test(document.getElementById('ask').textContent)`), 10000, "the question about the change");
      await ev(`document.querySelector('#ask [data-yes=false]').click()`);
      await waitFor(() => ev(`document.getElementById('ask').hidden`), 5000, "the question closing");
      await idle();
      await waitFor(() => ev(`/shop.example/.test(document.getElementById('web-sites').textContent)`), 8000, "the site in the list");
      await ev(`document.querySelector('.web-more').open=true`);                 // the choice to be asked about any address is kept
      await ev(`document.getElementById('web-any').click()`);
      const kept = () => ev(`fetch('/api/browser/now?profile=general',{headers:{'X-Coder':'1'}}).then(r=>r.json()).then(d=>d.any)`);
      for (let i = 0; i < 20 && !(await kept()); i++) await sleep(150);
      if (!(await kept()) || !(await ev(`document.getElementById('web-any').checked`))) throw new Error("the choice about addresses is not kept");
      await shot("browser-settings.png");
      await ev(`document.querySelector('.web-more').open=false`);
      await cmd("Emulation.setDeviceMetricsOverride", { width: 390, height: 800, deviceScaleFactor: 2, mobile: true });
      await sleep(600);
      const phone = await ev(`(()=>{const w=document.getElementById('web').getBoundingClientRect();return w.left===0&&w.width===innerWidth&&document.documentElement.scrollWidth<=innerWidth})()`);
      if (!phone) throw new Error("on a phone the panel does not cover the screen");
      await ev(`document.getElementById('web-close').click()`);
      if (!(await ev(`document.getElementById('web').hidden`))) throw new Error("it does not close");
      await bid();
      await waitFor(() => ev(`document.getElementById('web').classList.contains('mini')&&!document.getElementById('ask').hidden`), 10000, "a card on a phone while the model works");
      const card = await ev(`(()=>{const w=document.getElementById('web').getBoundingClientRect(),a=document.getElementById('ask').getBoundingClientRect();return w.right<=innerWidth&&w.width>250&&w.bottom<a.top})()`);
      if (!card) throw new Error("the card on a phone covers the question or runs off the screen");
      await shot("browser-card.png");
      await ev(`document.querySelector('#ask [data-yes=false]').click()`);
      await idle();
      if (!(await ev(`document.getElementById('web').hidden`))) throw new Error("the card stays after the answer");
      await ev(`(()=>{document.getElementById('input').value='the timetable';document.getElementById('composer').requestSubmit()})()`);
      await waitFor(() => ev(`!document.getElementById('ask').hidden&&/Open this page on trains.example/.test(document.getElementById('ask').textContent)&&document.getElementById('ask').textContent.includes('https://trains.example/planner?from=Utrecht&to=Groningen&date=2026-12-30')`), 10000, "the question with the whole address");
      await shot("browser-address.png");
      await ev(`document.querySelector('#ask [data-yes=false]').click()`);
      await idle();
    } finally { await cmd("Emulation.clearDeviceMetricsOverride"); }
  });

  await check("Uncensored look: the falling code comes and goes, your own theme returns, less motion is respected (SPEC §19)", async () => {
    await go("/");
    await waitFor(() => ev(`!!document.getElementById('composer')`), 5000, "the chat page");
    await ev(`import(new URL("matrix.js",document.querySelector("script[type=module]").src)).then(m=>{window.mx=m.matrix})`);          // the same module app.js uses
    const theme = await ev(`document.documentElement.dataset.theme`);
    const lit = `(()=>{const c=document.querySelector('canvas.rain');if(!c)return -1;const d=c.getContext('2d').getImageData(0,0,c.width,c.height).data;let s=0;for(let i=3;i<d.length;i+=4)s+=d[i];return s})()`;
    await ev(`(document.documentElement.dataset.profile='uncensored',mx(true),mx(true))`);
    if ((await ev(`document.querySelectorAll('canvas.rain').length`)) !== 1) throw new Error("not one canvas");
    await sleep(1200);
    const a = await ev(lit); await sleep(500); const b = await ev(lit);
    if (!(a > 0) || a === b) throw new Error(`the code does not fall (${a}, ${b})`);
    if ((await ev(`getComputedStyle(document.querySelector('.seg.theme')).display`)) !== "none") throw new Error("the theme switch still shows");
    await ev(`(document.documentElement.dataset.profile='general',mx(false))`);
    if ((await ev(lit)) !== -1 || (await ev(`document.documentElement.dataset.theme`)) !== theme) throw new Error("the look stays after leaving the profile");
    await cmd("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "reduce" }] });
    try {
      await ev(`mx(true)`);
      await sleep(300);
      const c = await ev(lit); await sleep(500);
      if (!(c > 0) || c !== (await ev(lit))) throw new Error("the code moves although the device asks for less motion");
      await ev(`mx(false)`);
    } finally { await cmd("Emulation.setEmulatedMedia", { features: [] }); }
  });

  await check("glitch: every way to open an Uncensored chat has it, other chats don't (SPEC §19)", async () => {
    const rights = (sql) => execFileSync(PY, ["-c", "import sqlite3,sys;d=sqlite3.connect(sys.argv[1],timeout=10);d.execute(sys.argv[2]);d.commit()", join(data, "coder.db"), sql]);
    rights("UPDATE users SET rights = rights || ',uncensored' WHERE username = 'cedric'");              // only here: the other checks count profiles
    const mk = (p) => ev(`fetch('/api/chats',{method:'POST',headers:{'X-Coder':'1','Content-Type':'application/json'},body:JSON.stringify({profile:'${p}'})}).then(r=>r.json()).then(c=>c.id)`);
    await go("/");
    await waitFor(() => ev(`!!document.getElementById('composer')`), 5000, "the chat page");
    const normal = await mk("general"), a = await mk("uncensored"), b = await mk("uncensored");
    if (!normal || !a || !b) throw new Error("no test chats");
    // counts the glitches from the very first moment of a page
    const count = (await cmd("Page.addScriptToEvaluateOnNewDocument", { source: `window.gls=0;document.addEventListener('DOMContentLoaded',()=>new MutationObserver(l=>l.forEach(m=>m.addedNodes.forEach(n=>{if(n.className==='glitch-bars')gls++}))).observe(document.body,{childList:true}))` })).identifier;
    const is = async (n, what) => { await waitFor(() => ev(`gls===${n}`), 4000, `${what}: glitch ${n}`); await sleep(150); if ((await ev(`gls`)) !== n) throw new Error(`${what}: glitched more than once`); };
    const open = (id) => ev(`document.querySelector('.conv[data-id="${id}"]').click()`);
    try {
      await go("/");
      await is(1, "starting in an Uncensored chat");
      await waitFor(() => ev(`!!document.querySelector('.conv[data-id="${a}"]')`), 5000, "the sidebar");
      await open(a); await is(2, "from one Uncensored chat to another");
      await open(normal);
      await waitFor(() => ev(`document.documentElement.dataset.profile==='general'`), 4000, "the normal chat");
      await is(2, "a normal chat");
      await ev(`document.getElementById('new-chat').click()`); await is(2, "a new normal chat");
      await open(b); await is(3, "from a normal chat to an Uncensored one");
      if (!(await ev(`document.documentElement.dataset.profile==='uncensored'&&!!document.querySelector('.welcome')`))) throw new Error("the chat did not open");
      await ev(`document.getElementById('new-chat').click()`); await is(4, "a new Uncensored chat");
      if ((await ev(`document.getElementById('chat-title').textContent`)) !== "New chat") throw new Error("no new chat");
      await open(b);
      await ev(`document.querySelector('.conv[data-id="${normal}"]').click()`);          // quickly on: the last click wins
      await sleep(900);
      if (!(await ev(`document.documentElement.dataset.profile==='general'&&!document.querySelector('canvas.rain')`))) throw new Error("the wrong chat is open after two quick clicks");
    } finally {
      await cmd("Page.removeScriptToEvaluateOnNewDocument", { identifier: count });
      for (const id of [normal, a, b]) await ev(`fetch('/api/chats/${id}',{method:'DELETE',headers:{'X-Coder':'1'}}).then(r=>r.status)`);
      rights("UPDATE users SET rights = replace(rights, ',uncensored', '') WHERE username = 'cedric'");
    }
  });

  await check("glitch: it does the change, cleans up after itself, and is skipped with less motion (SPEC §19)", async () => {
    await go("/");
    await waitFor(() => ev(`!!document.getElementById('composer')`), 5000, "the chat page");
    await ev(`import(new URL("matrix.js",document.querySelector("script[type=module]").src)).then(m=>{window.gl=m.glitch;window.did=0})`);
    const bars = `document.querySelectorAll('.glitch-bars').length`, busy = `document.documentElement.classList.contains('glitch')`;
    await ev(`gl(()=>{did++})`);
    await waitFor(() => ev(`did===1&&${bars}===1&&${busy}`), 3000, "the glitch");
    await waitFor(() => ev(`document.getAnimations().some(a=>a.animationName==='gl-old')`), 600, "the old page tearing");
    await waitFor(() => ev(`${bars}===0&&!${busy}`), 3000, "the end of the glitch");
    await ev(`(gl(()=>{did++}),gl(()=>{did++}))`);                                      // twice at once: both changes, one glitch
    await waitFor(() => ev(`did===3&&${bars}===1`), 3000, "both changes");
    await waitFor(() => ev(`${bars}===0&&!${busy}`), 3000, "the end of the second glitch");
    await cmd("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "reduce" }] });
    try {
      if (!(await ev(`(gl(()=>{did++}),did===4&&${bars}===0&&!${busy})`))) throw new Error("it glitches although the device asks for less motion");
    } finally { await cmd("Emulation.setEmulatedMedia", { features: [] }); }
  });

  let first;                                                         // the first virtual authenticator's id
  await check("passkey: add one on /account, sign out, sign in with it", async () => {
    await cmd("WebAuthn.enable");
    first = (await cmd("WebAuthn.addVirtualAuthenticator", { options: { protocol: "ctap2", transport: "internal",
      hasResidentKey: true, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true } })).authenticatorId;
    await go("/account");
    await waitFor(() => ev(`!!document.getElementById('passkey-list') && !document.getElementById('passkey-add').hidden`), 5000, "the account page");
    await ev(`document.getElementById('passkey-add').click()`);
    await waitFor(() => ev(`/added/i.test(document.getElementById('passkey-msg').textContent)`), 10000, "'Passkey added.'");
    await waitFor(() => ev(`document.querySelectorAll('#passkey-list li [data-remove]').length===1`), 5000, "the passkey in the list");
    await ev(`fetch('/api/logout',{method:'POST',headers:{'X-Coder':'1'}})`);
    await cmd("Network.clearBrowserCookies");
    await go("/login");
    await waitFor(() => ev(`!document.getElementById('passkey-signin').hidden`), 5000, "the passkey button");
    await ev(`document.getElementById('passkey-signin').click()`);
    await arrived(() => ev(`location.pathname==='/'`), 10000, "being signed in");
    const me = await ev(`fetch('/api/me').then(r=>r.json())`);
    if (me.username !== "cedric") throw new Error("signed in as " + JSON.stringify(me));
  });
  /** Images (SPEC §22), while the lock is on: from the sidebar to a picture, every step on the page, the rule, use again, delete, and back to the chat. */
  const images = async (click, says, bodies) => {
    const want = async (expr, what) => { if (!(await ev(expr))) throw new Error(what); };
    const seen = (sel) => `!!document.querySelector('${sel}')?.offsetParent`;
    await want(`document.querySelector('#open-images').getBoundingClientRect().top>document.querySelector('#new-chat').getBoundingClientRect().bottom-1&&document.querySelector('#open-images').getBoundingClientRect().bottom<document.querySelector('#search').getBoundingClientRect().top+1`, "Images is not right below New chat");
    const old = (await ev(`performance.getEntriesByType('resource').map(r=>r.name)`)).filter((n) => /\/static\/.*\.(js|css)/.test(n) && !/\/v-[0-9a-f]{12}\/static\//.test(n));
    if (old.length) throw new Error("loaded without the release in the address: " + old);
    await ev(`window.same=1`);
    await click("open-images");
    await want(`location.pathname==='/images'&&window.same===1&&${seen("#im-form")}&&!${seen("#composer")}&&!${seen("#profile")}`, "Images did not open in the app");
    await waitFor(() => ev(seen("#im-none")), 5000, "the empty page");
    await says("im-pill", /Image model ready/);
    const make = (text) => ev(`(document.getElementById('im-prompt').value=${JSON.stringify(text)},document.getElementById('im-prompt').dispatchEvent(new Event('input')),document.getElementById('im-form').requestSubmit())`);
    const model = (id) => ev(`(()=>{const m=document.getElementById('im-model');m.value='${id}';m.dispatchEvent(new Event('change'))})()`);
    await want(seen("#im-model"), "the model can't be chosen without opening all settings");
    await model("z-image");
    await says("im-msg", /^Z-Image, full: Slow/);
    await want(`document.getElementById('im-steps').value==='25'&&document.getElementById('im-cfg').value==='4'`, "the settings of the chosen model");
    await model("z-image-turbo");
    await click("im-all");
    await ev(`(()=>{const s=document.getElementById('im-style');s.value='dutch-masters';s.dispatchEvent(new Event('change'))})()`);
    await says("im-style-text", /17th-century/);
    await sleep(300);
    await shot("images-empty.png");
    await ev(`document.getElementById('im-count').value='2'`);
    await ev(`(()=>{window.log=[];new MutationObserver(()=>{const t=document.getElementById('im-load-text').textContent;if(log.at(-1)!==t)log.push(t)}).observe(document.getElementById('im-load-text'),{childList:true})})()`);
    await make("kabeljauw on pewter");
    await want(`${seen("#im-job")}&&document.getElementById('im-job-prompt').textContent==='kabeljauw on pewter'&&document.getElementById('im-prompt').value==='kabeljauw on pewter'`, "nothing to see right after Make, or the text is gone");
    await says("im-load-text", /Drawing: step \d+ of 16/);
    await want(`document.getElementById('im-make').textContent==='Stop'&&document.querySelectorAll('.making').length===2&&document.querySelector('#im-steps-list .now').textContent==='Drawing'&&document.querySelectorAll('#im-steps-list .done').length===2`, "the steps, the empty frames or Stop are not there");
    await want(`document.getElementById('im-side').textContent==='making…'`, "the sidebar does not say that it works");
    await shot("images-drawing.png");
    await want(`/^\\d+\\.\\d%/.test(document.getElementById('im-num').textContent)&&/Graphics card \\d+% · 11\\.1 of 12 GB/.test(document.getElementById('im-live').textContent)`, "no numbers, or no meters of the PC, under the bar");
    const went = await ev(`(async()=>{const i=document.querySelector('#im-bar i'),w=[];for(let n=0;n<20;n++){w.push(parseFloat(i.style.width));await new Promise(r=>setTimeout(r,30))}return w})()`);
    if (new Set(went).size < 12 || went.some((w, n) => n && w < went[n - 1]) || went.some((w, n) => n && w - went[n - 1] > 12)) throw new Error(`the bar jumps, stands still or goes back: ${went}`);
    await says("im-msg", /2 images ready, in \d+ seconds/);
    const log = (await ev(`window.log`)).join(" | ");
    for (const part of ["Encrypting and sending", "Loading the image model", "Drawing: step"]) if (!log.includes(part)) throw new Error(`"${part}" was never shown: ${log}`);
    await waitFor(() => ev(`[...document.querySelectorAll('#im-grid img')].filter(i=>i.complete&&i.naturalWidth===512).length===2&&!document.querySelector('.making')`), 5000, "two thumbnails");
    await sleep(500);
    await shot("images.png");
    await ev(`document.querySelector('#im-grid button').click()`);
    await waitFor(() => ev(`document.getElementById('im-big').naturalWidth===640`), 5000, "the large picture");
    await says("im-facts", /Z-Image Turbo · Dutch master, painting · 1024 × 1024 · 8 steps/);
    await sleep(300);
    await shot("image.png");
    await click("im-again");
    await want(`document.getElementById('im-prompt').value==='kabeljauw on pewter'&&!!document.getElementById('im-seed').value`, "the settings were not filled in");
    await ev(`(async()=>{const c=document.createElement('canvas');c.width=2688;c.height=4032;const g=c.getContext('2d'),n=g.createImageData(2688,4032),w=new Uint32Array(n.data.buffer);
      for(let i=0,x=7;i<w.length;i++){x^=x<<13;x^=x>>>17;x^=x<<5;w[i]=x|0xff000000}g.putImageData(n,0,0);                   /* noise: as heavy as a photo can be */
      const b=await new Promise(r=>c.toBlob(r,'image/jpeg',.95)),d=new DataTransfer();if(b.size<5e6)return;                 /* too light to prove anything: the next line then fails */d.items.add(new File([b],'zeepaardje.jpg',{type:'image/jpeg'}));
      const f=document.getElementById('im-file');f.files=d.files;f.dispatchEvent(new Event('change'))})()`);
    await waitFor(() => ev(`${seen("#im-photo")}&&document.getElementById('im-photo-img').naturalHeight===1536`), 20000, "the photo above the text");
    await want(`!${seen("#im-size")}&&document.getElementById('im-model').value==='flux2-klein'&&document.getElementById('im-style').value==='none'`, "a photo did not choose a model that can edit, without a style");
    await want(`[...document.getElementById('im-model').options].filter(o=>!o.disabled).map(o=>o.value).join()==='flux2-klein,flux3-klein'`, "models that can't edit are still there");
    await sleep(300);
    await shot("images-edit.png");
    await make("remove her clothes");
    await says("im-msg", /of a photo/);
    await make("give it a red hat");
    await waitFor(() => ev(`!${seen("#im-job")}&&document.querySelectorAll('#im-grid button').length===4&&!document.querySelector('.making')`), 10000, "the edited pictures");
    await want(seen("#im-photo"), "the photo is gone after one try");
    await click("im-photo-off");
    await want(`!${seen("#im-photo")}&&${seen("#im-size")}&&document.getElementById('im-model').value==='z-image-turbo'&&document.getElementById('im-style').value==='dutch-masters'`, "removing the photo did not bring the old choices back");
    await ev(`document.querySelector('#im-grid button').click()`);
    await says("im-facts", /edited photo · 832 × 1248/);
    await waitFor(() => ev(`document.getElementById('im-big').naturalWidth===640`), 5000, "the edited picture, large");
    await click("im-edit");
    await waitFor(() => ev(`${seen("#im-photo")}&&!document.getElementById('im-view').open&&document.getElementById('im-photo-img').naturalWidth===640`), 5000, "an own picture to edit");
    await click("im-photo-off");
    await model("wan22");                                                         // a video: other shapes, a length, a player
    await want(`${seen("#im-seconds")}&&!${seen("#im-count")}&&[...document.getElementById('im-seconds').options].map(o=>o.value).join()==='3,5'&&document.getElementById('im-size').options.length===3`, "a video model has no length, or the shapes of an image");
    await ev(`document.getElementById('im-seconds').value='3'`);
    await make("waves, zeepaardje");
    await says("im-load-text", /Drawing: step \d of 4 · you can close the page/);
    await says("im-msg", /Your video is ready/, 15000);
    await waitFor(() => ev(`document.querySelector('#im-grid button').dataset.video==='▶ 3 s'&&document.querySelector('#im-grid img').naturalWidth===320`), 5000, "the tile of the video");
    await ev(`document.querySelector('#im-grid button').click()`);
    await waitFor(() => ev(`(v=>v.videoWidth===320&&v.duration>.9&&v.duration<1.2&&v.src.startsWith('blob:'))(document.getElementById('im-play'))`), 8000, "the video in the player");
    await want(`${seen("#im-play")}&&!${seen("#im-big")}&&!${seen("#im-edit")}&&document.getElementById('im-save').download.endsWith('.mp4')`, "a video looks like an image");
    await says("im-facts", /Wan 2\.2 · .* · 3 seconds · 640 × 640/);
    await shot("video.png");
    await click("im-delete");
    await says("im-sure-text", /Delete this video/);
    await click("im-gone");
    await waitFor(() => ev(`document.querySelectorAll('#im-grid button').length===4&&!document.getElementById('im-view').open&&!document.getElementById('im-play').hasAttribute('src')`), 5000, "the video gone");
    await model("z-image-turbo");
    await want(`!${seen("#im-seconds")}&&${seen("#im-count")}&&document.getElementById('im-size').options.length===6`, "an image model kept the choices of a video");
    await make("nude child");
    await says("im-msg", /under 18/);
    await want(`document.getElementById('im-prompt').value==='nude child'&&!${seen("#im-job")}`, "a refusal took the text away, or the card stayed");
    await make("herring");                                                        // it goes on while you chat
    await says("im-load-text", /Drawing/);
    await click("new-chat");
    await want(`location.pathname==='/'&&${seen("#composer")}&&!${seen("#im-form")}&&document.getElementById('im-side').textContent==='making…'`, "New chat did not go back to the chat");
    await says("im-side", /^ready$/, 15000);
    await ev(`history.back()`);
    await arrived(() => ev(`location.pathname==='/images'&&${seen("#im-form")}&&document.querySelectorAll('#im-grid button').length===6`), 5000, "Images with the new pictures after Back");
    await make("mackerel, slowly");
    await says("im-load-text", /Drawing/);
    await go("/images");                                                          // a reload in the middle: the job and the text are still there
    await says("im-load-text", /Drawing/);
    await want(`document.getElementById('im-prompt').value==='mackerel, slowly'`, "the text is gone after a reload");
    await click("im-make");
    await says("im-load-text", /Stopped/);
    await want(`document.getElementById('im-make').textContent==='Make'`, "still Stop after stopping");
    await click("im-hide");
    const kept = await ev(`fetch('/api/images',{headers:{'X-Coder':'1'}}).then(r=>r.json()).then(d=>d.images.length)`);
    if (kept !== 6) throw new Error(`${kept} pictures after Stop`);
    await waitFor(() => ev(`document.querySelectorAll('#im-grid button').length===${kept}`), 5000, "the pictures the server has, on the page");
    if (/kabeljauw|mackerel|zeepaardje/.test(bodies.join("")) || !bodies.join("").includes("sealed")) throw new Error("the text was sent readable, or nothing was watched");
    await cmd("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
    await sleep(300);
    await want(`document.documentElement.scrollWidth<=innerWidth&&document.getElementById('im-make').getBoundingClientRect().right<=innerWidth`, "the page is wider than a phone");
    await want(`Math.abs(document.getElementById('im-make').getBoundingClientRect().y-document.getElementById('im-size').getBoundingClientRect().y)<20`, "Make fell to a line of its own on a phone");
    await shot("images-phone.png");
    // delete on an upright phone, with real taps: the question is on the page, never the browser's own pop-up
    const tap = async (i) => {
      const at = await ev(`(()=>{const e=document.getElementById('${i}');e.scrollIntoView({block:'nearest'});const r=e.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;return document.elementFromPoint(x,y)===e?[x,y]:null})()`);
      if (!at) throw new Error(`#${i} can't be tapped`);
      for (const type of ["mousePressed", "mouseReleased"]) await cmd("Input.dispatchMouseEvent", { type, x: at[0], y: at[1], button: "left", clickCount: 1 });
      return at;
    };
    const left = (n) => `document.querySelectorAll('#im-grid button').length===${n}`;
    await ev(`(window.asked=0,window.confirm=()=>{window.asked++;return false},document.querySelector('#im-grid button').click())`);
    await waitFor(() => ev(`document.getElementById('im-big').naturalWidth===640`), 5000, "the large picture on a phone");
    await sleep(300);
    const at = await tap("im-delete");
    await sleep(250);
    await want(`${seen("#im-sure")}&&!${seen("#im-does")}&&window.asked===0`, "no question on the page after Delete");
    await want(`document.elementFromPoint(${at}).id!=='im-gone'`, "a double tap on Delete deletes");
    await shot("image-phone-delete.png");
    await tap("im-keep");
    await want(`${seen("#im-does")}&&!${seen("#im-sure")}&&${left(kept)}`, "Keep it did not go back to the buttons");
    await tap("im-delete");
    await ev(`(window.real=window.fetch,window.fetch=(u,o)=>o?.method==='DELETE'?Promise.reject(new Error('no connection')):window.real(u,o))`);
    await tap("im-gone");
    await says("im-sure-text", /^Not deleted/);
    await ev(`(window.fetch=window.real)`);
    await tap("im-gone");
    await waitFor(() => ev(`${left(kept - 1)}&&!document.getElementById('im-view').open`), 5000, "one picture less");
    await ev(`document.querySelector('#im-grid button').click()`);
    await want(`${seen("#im-does")}&&!${seen("#im-sure")}`, "the next picture opens with the question");
    // on to the next picture with a finger, and with the arrows
    const swipe = async (dx, dy = 0) => {
      const [x, y] = await ev(`(()=>{const r=document.getElementById('im-pic').getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/3]})()`);
      await cmd("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x: x - dx / 2, y }] });
      await cmd("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x: x + dx / 2, y: y + dy }] });
      await cmd("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
      await sleep(400);
    };
    const which = () => ev(`Number(document.getElementById('im-save').href.match(/images\\/(\\d+)/)[1])`);
    const ids = await ev(`[...document.querySelectorAll('#im-grid button')].map(b=>Number(b.dataset.id))`);
    await want(`${seen("#im-next")}&&!${seen("#im-prev")}`, "the arrows of the first picture");
    await swipe(-160);
    if ((await which()) !== ids[1]) throw new Error("a swipe to the left does not go on");
    await swipe(-60, 120);
    if ((await which()) !== ids[1]) throw new Error("scrolling changes the picture");
    await shot("image-phone-next.png");
    await swipe(160);
    if ((await which()) !== ids[0]) throw new Error("a swipe to the right does not go back");
    for (let i = 1; i < ids.length; i++) await click("im-next");
    if ((await which()) !== ids.at(-1)) throw new Error("the arrow does not go on");
    await want(`!${seen("#im-next")}&&document.activeElement.id!=='im-next'`, "an arrow after the last picture");
    await click("im-close");
    await make("eel, on a dark oak table with bread, a wedge of old cheese and a pewter jug, soft window light from the left");
    await says("im-load-text", /Drawing/);
    await want(`['im-job','im-grid','im-bar','im-time','im-steps-list'].every(i=>document.getElementById(i).getBoundingClientRect().right<=innerWidth-10)`, "making an image runs off a phone's screen");
    await shot("images-phone-drawing.png");
    await says("im-msg", /ready, in/);
    await cmd("Emulation.clearDeviceMetricsOverride");
    await go("/");
  };

  /** A picture made in a chat (SPEC §26), while the lock is on: the bar, the picture, large, after a reload, and what deleting the chat says. */
  const drawn = async () => {
    const want = async (expr, what) => { if (!(await ev(expr))) throw new Error(what); };
    await go("/");
    await ev(`document.getElementById('new-chat').click()`);
    await ev(`(()=>{window.bars=[];new MutationObserver(()=>{const b=document.querySelector('.drawbar b')?.textContent;if(b&&bars.at(-1)!==b)bars.push(b)}).observe(document.getElementById('messages'),{childList:true,subtree:true,characterData:true})})()`);
    await sendText("draw me a tree with grapes, slowly");
    await waitFor(() => ev(`/Drawing: step \\d+ of 8/.test(document.querySelector('.drawbar b')?.textContent)&&/^\\d+\\.\\d%/.test(document.querySelector('.drawbar .im-nums span').textContent)`), 15000, "the bar of the picture in the chat");
    await shot("chat-drawing.png");
    await waitFor(() => ev(`document.querySelector('.drawn img')?.naturalWidth===640`), 20000, "the picture in the chat");
    await idle();
    await want(`!document.querySelector('.drawbar')&&document.querySelectorAll('.drawn figure').length===1`, "the bar stayed, or the picture is there twice");
    const bars = (await ev(`bars`)).join(" | ");
    if (!bars.includes("The chat model is coming back")) throw new Error("never said that the chat model comes back: " + bars);
    await ev(`document.querySelector('.drawn summary').click()`);
    await want(`/kweepeer/.test(document.querySelector('.drawn details p').innerText)&&/Z-Image Turbo · 1152 × 896/.test(document.querySelector('.drawn small').innerText)`, "what the image model was asked is not there");
    await sleep(400);
    await shot("chat-drawn.png");
    await ev(`document.querySelector('.drawn .pic').click()`);
    await waitFor(() => ev(`document.querySelector('dialog.pic-view[open] img')?.naturalWidth===640`), 3000, "the picture, large");
    await ev(`document.querySelector('dialog.pic-view').click()`);
    await go(await ev(`location.pathname+location.hash`));
    await waitFor(() => ev(`document.querySelector('.drawn img')?.naturalWidth===640`), 8000, "the picture after a reload");
    await cmd("Emulation.setDeviceMetricsOverride", { width: 390, height: 780, deviceScaleFactor: 2, mobile: true });
    await sleep(300);
    await want(`document.querySelector('.drawn figure').getBoundingClientRect().right<=innerWidth&&document.documentElement.scrollWidth<=innerWidth`, "the picture runs off a phone's screen");
    await shot("chat-drawn-phone.png");
    await cmd("Emulation.clearDeviceMetricsOverride");
  };

  await check("passkey lock: on with a code typed back, locked without the passkey, open with it or the code, off again", async () => {
    const api = (path, o = "") => ev(`fetch('${path}',{headers:{'X-Coder':'1','Content-Type':'application/json'}${o}}).then(async r=>[r.status,await r.text()])`);
    const click = (i) => ev(`document.getElementById('${i}').click()`);
    const says = (i, re, ms = 10000) => waitFor(() => ev(`${re}.test(document.getElementById('${i}').textContent)`), ms, `${re} in #${i}`);
    const signOut = async () => { await ev(`fetch('/api/logout',{method:'POST',headers:{'X-Coder':'1'}})`); await cmd("Network.clearBrowserCookies"); };
    const bodies = [];
    const old = ws.onmessage;
    // what the page gives to fetch(), before the sealed channel: this server may not see these secrets either
    await cmd("Runtime.addBinding", { name: "gaveToFetch" });
    await cmd("Page.addScriptToEvaluateOnNewDocument", { source: `{const R=Request;window.Request=class extends R{constructor(u,o){super(u,o);if(o&&typeof o.body==='string')gaveToFetch(o.body)}}}` });
    ws.onmessage = (m) => { const j = JSON.parse(m.data); if (j.method === "Runtime.bindingCalled" && j.params.name === "gaveToFetch") bodies.push(j.params.payload); old(m); };
    await go("/account");
    await waitFor(() => ev(`!document.getElementById('lock').hidden`), 5000, "the lock's card");
    await click("lock-on");
    await says("lock-msg", /can't make a key/);                                  // the older passkey has none
    await cmd("WebAuthn.removeVirtualAuthenticator", { authenticatorId: first });
    await cmd("WebAuthn.addVirtualAuthenticator", { options: { protocol: "ctap2", ctap2Version: "ctap2_1", transport: "usb",
      hasResidentKey: true, hasUserVerification: true, hasPrf: true, isUserVerified: true, automaticPresenceSimulation: true } });
    await click("passkey-add");
    await says("passkey-msg", /added/i);
    await click("lock-on");
    await waitFor(() => ev(`!document.getElementById('lock-step').hidden`), 10000, "the recovery code");
    const code = await ev(`document.getElementById('lock-new-code').textContent`);
    if (!/^([0-9A-HJKMNP-TV-Z]{4}-){7}[0-9A-HJKMNP-TV-Z]{4}$/.test(code)) throw new Error("not a recovery code");
    const type = (v) => ev(`(document.getElementById('lock-typed').value=${JSON.stringify(v)},document.getElementById('lock-form').requestSubmit())`);
    await type("0000" + code.slice(4) + "x");
    await says("lock-msg", /not the same/);
    if (JSON.parse((await api("/api/lock"))[1]).on) throw new Error("on before the code was typed back");
    await type(code.toLowerCase().replace(/-/g, " "));
    await says("lock-msg", /locked with your passkey/);
    const mine = await api("/api/chats");
    if (mine[0] !== 200) throw new Error("locked in the session that switched it on");
    const cid = JSON.parse(mine[1])[0].id;
    if ((await api(`/api/chats/${cid}`))[0] !== 200) throw new Error("the chat does not open while unlocked");
    await signOut();
    await go("/login");                                                         // the password alone
    await ev(`(()=>{const f=document.getElementById('login-form');f.username.value='cedric';f.password.value='browser-test-password';f.requestSubmit()})()`);
    await arrived(() => ev(`location.pathname==='/unlock'`), 10000, "the unlock page");
    for (const p of ["/api/chats", "/api/profiles/general", `/api/chats/${cid}`, `/api/chats/${cid}/live`]) {
      const got = (await api(p))[0];
      if (got !== 423) throw new Error(`${p} is not locked (${got})`);
    }
    const tryCode = (v) => ev(`(document.getElementById('unlock-code').value=${JSON.stringify(v)},document.getElementById('unlock-form').requestSubmit())`);
    await tryCode("0000-0000-0000-0000-0000-0000-0000-0000");
    await says("unlock-msg", /not right/);
    await tryCode(code);
    await arrived(() => ev(`location.pathname==='/' && !!document.querySelector('#convs .conv')`), 10000, "the chats after the recovery code");
    await signOut();
    await go("/login");                                                         // the password, then the unlock page's button
    await ev(`(()=>{const f=document.getElementById('login-form');f.username.value='cedric';f.password.value='browser-test-password';f.requestSubmit()})()`);
    await arrived(() => ev(`location.pathname==='/unlock' && document.getElementById('unlock-passkey').offsetHeight>20`), 10000, "a visible unlock button");
    await click("unlock-passkey");
    await arrived(() => ev(`location.pathname==='/' && !!document.querySelector('#convs .conv')`), 10000, "the chats after the unlock button");
    await signOut();
    await go("/login");                                                         // one passkey prompt signs in and unlocks
    await click("passkey-signin");
    await arrived(() => ev(`location.pathname==='/' && !!document.querySelector('#convs .conv')`), 10000, "the chats after the passkey");
    await sendText("html please"); await idle();                                 // writing works too
    await images(click, says, bodies);
    await drawn();
    await go("/account");
    await waitFor(() => ev(`!document.getElementById('lock-is-on').hidden`), 5000, "the card says it is on");
    await click("lock-off");
    await reply(/Switch the passkey lock off/);
    await says("lock-msg", /lock is off/);
    if ((await api("/api/chats"))[0] !== 200 || JSON.parse((await api("/api/lock"))[1]).on) throw new Error("not off");
    ws.onmessage = old;
    const sent = bodies.join("\n"), bare = code.replace(/-/g, "");
    if (!sent.includes('"main"') || /"prf"/.test(sent) || sent.includes(code) || sent.includes(bare)) throw new Error("a secret was sent, or nothing was watched");
    errors.length = 0;                                                          // "locked" and "signed out" leave the page
  });

  await check("password: the eye shows it, change it on /account, sign in with the new one (SPEC §17)", async () => {
    await go("/account");
    await waitFor(() => ev(`!!document.getElementById('pw-form')`), 5000, "the password form");
    const f = `document.getElementById('pw-form')`;
    await ev(`${f}.current.value='browser-test-password'`);
    await ev(`${f}.current.parentElement.querySelector('.pw-eye').click()`);
    if ((await ev(`${f}.current.type`)) !== "text") throw new Error("the eye does not show the password");
    if ((await ev(`${f}.current.parentElement.querySelector('.pw-eye').getAttribute('aria-pressed')`)) !== "true") throw new Error("aria-pressed");
    await ev(`${f}.new.value='changed-in-browser-1';${f}.again.value='changed-in-browser-2';${f}.requestSubmit()`);
    await waitFor(() => ev(`/not the same/.test(document.getElementById('pw-msg').textContent)`), 3000, "the mismatch message");
    await ev(`${f}.again.value='changed-in-browser-1';${f}.requestSubmit()`);
    await waitFor(() => ev(`/Password changed/.test(document.getElementById('pw-msg').textContent)`), 5000, "'Password changed.'");
    if ((await ev(`${f}.current.type`)) !== "password" || (await ev(`${f}.current.value`)) !== "") throw new Error("the form is not reset");
    await ev(`fetch('/api/logout',{method:'POST',headers:{'X-Coder':'1'}})`);
    await cmd("Network.clearBrowserCookies");
    await go("/login");
    const lf = `document.getElementById('login-form')`;
    await ev(`${lf}.password.parentElement.querySelector('.pw-eye').click()`);
    if ((await ev(`${lf}.password.type`)) !== "text") throw new Error("the eye on the sign-in page");
    const eye = await ev(`(()=>{const i=${lf}.password.getBoundingClientRect(),b=${lf}.querySelector('.pw-eye').getBoundingClientRect();return b.right<=i.right&&b.left>i.left&&b.top>=i.top-1&&b.bottom<=i.bottom+1})()`);
    if (!eye) throw new Error("the eye is not inside the password field");
    await ev(`${lf}.username.value='cedric';${lf}.password.value='changed-in-browser-1';${lf}.requestSubmit()`);
    await arrived(() => ev(`location.pathname==='/'`), 10000, "being signed in with the new password");
  });

  await check("the wire: a file and a picture come back whole, and none of it, nor anything above, could be read on the way (ENCRYPTION.md)", async () => {
    const secret = "zeepaardjekaas";
    const got = await ev(`(async()=>{const h={'X-Coder':'1'},f=new FormData();f.append('file',new Blob(['${secret} in a file']),'${secret}.txt');
      const up=await fetch('/api/files',{method:'POST',headers:h,body:f});
      const chat=await (await fetch('/api/chats',{method:'POST',headers:{...h,'Content-Type':'application/json'},body:'{}'})).json();
      await fetch('/api/chats/'+chat.id,{method:'PATCH',headers:{...h,'Content-Type':'application/json'},body:JSON.stringify({title:'${secret}'})});
      const title=(await (await fetch('/api/chats/'+chat.id,{headers:h})).json()).title;
      const list=await (await fetch('/api/images',{headers:h})).json(),first=(list.images||list)[0];
      const pic=first?new Uint8Array(await (await fetch('/api/images/'+first.id+'/image',{headers:h})).arrayBuffer()):null;
      return {up:up.status,title,pic:pic&&[...pic.slice(-60,-20)],size:pic&&pic.length}})()`);
    if (got.up >= 300 || got.title !== secret) throw new Error("the file or the title did not work: " + JSON.stringify(got).slice(0, 200));
    const all = Buffer.concat(wire);
    if (!all.includes("POST /api/sealed") || !all.includes("tunnel.js") || all.length < 1e6) throw new Error("nothing was watched, so this proves nothing");
    const asked = [...new Set([...all.toString("latin1").matchAll(/(?:GET|POST|PUT|PATCH|DELETE) (\/api\/[^ ?]*)[^ ]* HTTP\/1/g)].map((m) => m[1]))].sort();
    if (asked.join() !== "/api/channel,/api/sealed") throw new Error("outside the channel: " + asked);
    for (const word of [secret, "browser-test-password", "changed-in-browser-1", "And for an autocomplete?", "Zeewierwafel", "kabeljauw on pewter", "mackerel, slowly", "ponder this", "place a bid", "Weekplan", "Alleen RCTs en reviews"])
      if (all.includes(word) || all.includes(encodeURIComponent(word)) || all.includes(Buffer.from(word).toString("base64").replace(/=+$/, "").slice(0, -1))) throw new Error("readable on the way: " + word + (all.indexOf(word) < 0 ? "" : ", in: …" + all.subarray(Math.max(0, all.indexOf(word) - 80), all.indexOf(word) + 80)));
    if (got.pic && all.includes(Buffer.from(got.pic))) throw new Error("a picture is readable on the way");
    console.log(`     ${(all.length / 1e6).toFixed(1)} MB watched, picture ${got.size || "none"} bytes`);
  });
  ws.close();
}

main().catch((e) => { failures.push("setup"); console.log("FAIL setup: " + e.message); }).finally(async () => {
  const gone = (p) => (p && p.exitCode === null ? new Promise((r) => { p.once("exit", r); setTimeout(r, 3000); }) : null);
  chrome?.kill(); server.kill();
  await Promise.all([gone(chrome), gone(server)]);
  for (const d of [data, profile]) { try { rmSync(d, { recursive: true, force: true }); } catch { /* left in tmp */ } }
  console.log(failures.length ? `${failures.length} failed` : "all browser tests passed");
  process.exit(failures.length ? 1 : 0);
});
