// The files tab: what the assistant can read, as folders. It only shows; changing a file happens in the terminal.
import { el, link, whole } from "./text.js";
const $ = (id) => document.getElementById(id);
let page = null,
  here = "",
  turn = 0,
  raw = false;
const places = new Map(); // path -> how far it was scrolled

// a path that is safe to put in a shell command
const quote = (path) => (/^[\w./-]+$/.test(path) ? path : "'" + path.replaceAll("'", "'\\''") + "'");

// The path at the top, with a button for each folder in it.
function crumbs(path) {
  const box = $("crumbs"),
    names = path ? path.split("/") : [];
  const all = [["files", ""], ...names.map((n, i) => [n, names.slice(0, i + 1).join("/")])];
  box.replaceChildren(
    ...all.flatMap(([name, to], n) => {
      const b = el("button", "", name);
      b.onclick = () => go(to);
      if (n === all.length - 1) b.setAttribute("aria-current", "page");
      return n ? [el("span", "", "/"), b] : [b];
    }),
  );
  box.scrollLeft = box.scrollWidth;
}

// The contents of a folder as buttons.
function folder(got) {
  const rows = got.entries.map((e) => {
    const b = el("button", e.folder ? "entry folder" : "entry");
    b.append(el("span", "name", e.name + (e.folder ? "/" : "")), el("span", "about", e.about || ""));
    b.onclick = () => go((got.path ? got.path + "/" : "") + e.name);
    return b;
  });
  if (!rows.length)
    rows.push(
      el(
        "p",
        "quiet-line",
        got.path === "repos"
          ? "No repos here yet. In the terminal: cd ~/repos, then git clone with the address of the repo."
          : "This folder is empty.",
      ),
    );
  $("file").replaceChildren(...rows);
}

// One file, with buttons to ask about it, edit it, or see it without formatting.
function file(got) {
  const bar = el("div", "file-bar"),
    body = el("div", "file-text");
  const button = (text, run) => {
    const b = el("button", "", text);
    b.onclick = run;
    bar.append(b);
    return b;
  };
  const repo = /^repos\/(.+)$/.exec(got.path)?.[1],
    pretty = got.url ? !got.path.startsWith("documentation/linux/") : /\.(md|mdx)$/.test(got.path);
  const show = () => {
    if (pretty && !raw) body.replaceChildren(...whole(got.text));
    else body.replaceChildren(el("pre", "raw", got.text));
  };
  button("ask assistant", () =>
    page?.askAbout(
      repo
        ? `About the file ${repo.split("/").slice(1).join("/")} in the repo ${repo.split("/")[0]}: `
        : `About "${got.title || got.path}": `,
    ),
  );
  if (repo) button("edit in terminal", () => page?.putInTerminal("nano ~/repos/" + quote(repo)));
  if (pretty) {
    const b = button(raw ? "formatted" : "plain", () => {
      raw = !raw;
      b.textContent = raw ? "formatted" : "plain";
      show();
    });
  }
  if (got.url) bar.append(link(got.url, "", "original page"));
  show();
  $("file").replaceChildren(bar, body);
}

// Opens a folder or file. turn: an answer that comes in after the next tap is thrown away.
async function go(path) {
  const mine = ++turn;
  places.set(here, $("file").scrollTop);
  $("files-note").textContent = "loading";
  $("files-note").hidden = false;
  try {
    const res = await fetch("/api/files?path=" + encodeURIComponent(path), { credentials: "same-origin" });
    if (mine !== turn || !page) return;
    if (res.status === 401) {
      const p = page;
      closeFiles();
      p.locked();
      return;
    }
    const got = await res.json().catch(() => ({}));
    if (mine !== turn || !page) return;
    if (!res.ok) {
      $("files-note").textContent = typeof got.detail === "string" ? got.detail : "that did not work";
      return;
    }
    here = path;
    crumbs(path);
    if (got.entries) folder(got);
    else file(got);
    $("file").scrollTop = got.entries ? places.get(path) || 0 : 0;
    $("files-note").hidden = true;
  } catch {
    if (mine === turn) $("files-note").textContent = "no connection";
  }
}

export function openFiles(hooks) {
  page = hooks;
  if (!$("file").childNodes.length || !$("file").querySelector(".file-text")) go(here);
}
export function closeFiles() {
  page = null;
  turn++;
}
export function clearFiles() {
  closeFiles();
  here = "";
  places.clear();
  $("file").replaceChildren();
  $("crumbs").replaceChildren();
  $("files-note").hidden = true;
}
