// The page as text, with a number for everything that can be used. Returns {text, nodes}. Changes nothing in the page.
(start) => {
  const nodes = [], out = [];
  const USE = "a[href],button,input:not([type=hidden]),select,textarea,summary,[contenteditable=''],[contenteditable=true],[role=button],[role=link],[role=tab]," +
    "[role=menuitem],[role=checkbox],[role=radio],[role=switch],[role=option],[role=combobox],[role=searchbox],[role=textbox]";
  const SKIP = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "SVG", "CANVAS", "IFRAME", "HEAD", "OBJECT", "EMBED", "VIDEO", "AUDIO"]);
  const clean = (s, n = 140) => (s || "").replace(/\s+/g, " ").replace(/[\[\]]/g, "").trim().slice(0, n);
  const about = INFO;
  const state = (el, i) => {
    const s = [];
    if (el.disabled || el.getAttribute("aria-disabled") === "true") s.push("off");
    if (el.checked || el.getAttribute("aria-checked") === "true") s.push("ticked");
    if (el.getAttribute("aria-selected") === "true") s.push("chosen");
    if (el.getAttribute("aria-expanded") === "false") s.push("folded");
    if (i.kind === "field" && el.value) s.push("filled in");
    if (i.kind === "select") s.push(`now "${clean(el.selectedOptions?.[0]?.text, 60)}", choices: ${[...el.options].slice(0, 30).map((o) => clean(o.text, 40)).join(" | ")}`);
    return s.length ? " (" + s.join(", ") + ")" : "";
  };
  const nl = () => { if (out.length && out[out.length - 1] !== "\n") out.push("\n"); };
  const walk = (node) => {
    if (out.length > 30000) return;
    if (node.nodeType === 3) { const t = node.data.replace(/\s+/g, " "); if (t.trim()) out.push(t); return; }
    if (node.nodeType !== 1 && node.nodeType !== 11) return;
    if (node.nodeType === 1) {
      if (SKIP.has(node.tagName.toUpperCase()) || node.getAttribute("aria-hidden") === "true") return;
      const style = getComputedStyle(node);
      if (style.display === "none" || style.opacity === "0" || parseFloat(style.fontSize) < 2) return;
      const box = node.getBoundingClientRect();
      if (node.matches(USE) && style.visibility !== "hidden" && (box.width > 1 || node.type === "checkbox" || node.type === "radio")) {
        const i = about(node);
        nodes.push(node);
        out.push(` [${start + nodes.length - 1} ${i.kind} "${clean(i.name) || "no name"}"${state(node, i)}] `);
        if (node.querySelector(USE)) for (const c of node.children) walk(c);
        return;
      }
      if (node.tagName === "IMG") { const a = clean(node.alt, 80); if (a) out.push(` (picture: ${a}) `); return; }
      if (/^H[1-6]$/.test(node.tagName)) { nl(); out.push("# "); }
      if (node.tagName === "SLOT") { for (const c of node.assignedNodes()) walk(c); return; }
      const block = !/^(inline|contents)/.test(style.display);
      if (block) nl();
      if (style.visibility === "hidden") { for (const c of node.children) walk(c); return; }
      for (const c of (node.shadowRoot || node).childNodes) walk(c);
      if (block) nl();
      if (node.tagName === "TD" || node.tagName === "TH") out.push(" · ");
      return;
    }
    for (const c of node.childNodes) walk(c);
  };
  if (document.body) walk(document.body);
  return { nodes, text: out.join("").replace(/[ \t]+/g, " ").replace(/ *\n[ \n]*/g, "\n").trim() };
}
