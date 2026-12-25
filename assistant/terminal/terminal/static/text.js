// Turns markdown from the assistant or a file into page parts. Only text nodes and fixed tags: never HTML from the text itself.
export const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
};

// Only https addresses can be clicked; anything else stays text.
export function link(url, cls, ...inside) {
  const a = el("a", cls);
  if (/^https:\/\//.test(url)) {
    a.href = url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
  }
  a.append(...inside);
  return a;
}

// the pieces inside a line: `code`, **bold**, *italic*, [1] for a source, and [text](address)
const PARTS = /(`[^`\n]+`|\*\*[^\n]+?\*\*|\*[^\s*][^*\n]*\*|\[\d{1,2}\]|!?\[[^\]\n]*\]\([^)\s]+\))/;

// One line of text with those pieces in it.
function inline(text, sources) {
  const out = document.createDocumentFragment();
  text.split(PARTS).forEach((part, n) => {
    if (n % 2 === 0) {
      out.append(part);
      return;
    }
    if (part[0] === "`") {
      out.append(el("code", "", part.slice(1, -1)));
      return;
    }
    if (part.startsWith("**")) {
      const b = el("strong");
      b.append(inline(part.slice(2, -2), sources));
      out.append(b);
      return;
    }
    if (part[0] === "*") {
      out.append(el("em", "", part.slice(1, -1)));
      return;
    }
    const cite = sources.find((s) => "[" + s.n + "]" === part);
    if (cite) {
      out.append(link(cite.url, "cite", part));
      return;
    }
    const m = /^!?\[([^\]]*)\]\(([^)]+)\)$/.exec(part);
    out.append(m ? link(m[2], "", m[1] || m[2]) : part);
  });
  return out;
}

// the cells of one row of a table; \| is a real | and not a border
const cells = (line) =>
  line
    .trim()
    .replace(/^\||\|$/g, "")
    .split(/(?<!\\)\|/)
    .map((c) => c.trim().replaceAll("\\|", "|"));

// Everything except ``` blocks, which the caller handles (a command has a button in the chat, and none in a file).
export function blocks(text, sources = []) {
  const out = [],
    lines = text.split("\n");
  let para = null;
  const add = (node, line) => {
    node.append(inline(line, sources));
    out.push(node);
    para = null;
  };
  for (let n = 0; n < lines.length; n++) {
    const line = lines[n];
    let m;
    if (!line.trim()) {
      para = null;
      continue;
    }
    if ((m = /^ {0,3}(#{1,6}) +(.+?) *#*$/.exec(line))) {
      add(el(m[1].length < 2 ? "h2" : "h3"), m[2]);
      continue;
    }
    if (/^ {0,3}([-*_])( *\1){2,} *$/.test(line)) {
      out.push(el("hr"));
      para = null;
      continue;
    }
    if (line.includes("|") && /^ *\|?( *:?-+:? *\|)+ *:?-*:? *$/.test(lines[n + 1] || "")) {
      const table = el("table"),
        wide = el("div", "wide");
      const row = (l, tag) => {
        const r = el("tr");
        for (const c of cells(l)) {
          const d = el(tag);
          d.append(inline(c, sources));
          r.append(d);
        }
        table.append(r);
      };
      row(line, "th");
      for (n += 2; n < lines.length && lines[n].includes("|"); n++) row(lines[n], "td");
      n--;
      wide.append(table);
      out.push(wide);
      para = null;
      continue;
    }
    if ((m = /^(\s*)([-*+]|\d{1,3}[.)]) +(.*)$/.exec(line))) {
      const item = el("div", "item"),
        body = el("div");
      item.style.marginLeft = Math.min(4, Math.floor(m[1].replaceAll("\t", "  ").length / 2)) * 1.2 + "em";
      body.append(inline(m[3], sources));
      item.append(el("span", "mark", /\d/.test(m[2]) ? m[2] : "•"), body);
      out.push(item);
      para = body;
      continue;
    }
    if ((m = /^ {0,3}> ?(.*)$/.exec(line))) {
      add(el("blockquote"), m[1]);
      continue;
    }
    if (para) {
      para.append(para.className === "p" ? "\n" : " ", inline(para.className === "p" ? line : line.trim(), sources));
      continue;
    }
    para = el("p", "p");
    para.append(inline(line, sources));
    out.push(para);
  }
  return out;
}

// A complete file, with its ``` blocks as plain code.
export function whole(text) {
  const out = [];
  text.split(/^ *```/m).forEach((part, n) => {
    if (n % 2) out.push(el("pre", "code", part.replace(/^[^\n]*\n/, "").trimEnd()));
    else out.push(...blocks(part));
  });
  return out;
}
