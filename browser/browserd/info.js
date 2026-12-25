(el) => {
  const tag = el.tagName.toLowerCase(), role = (el.getAttribute("role") || "").toLowerCase(), type = (el.type || "").toLowerCase();
  const kind = tag === "a" || role === "link" ? "link" : tag === "select" ? "select" : type === "checkbox" || role === "checkbox" || role === "switch" ? "checkbox"
    : type === "radio" || role === "radio" ? "radio" : role === "tab" ? "tab" : role === "option" ? "option"
    : tag === "textarea" || el.isContentEditable || /^(searchbox|textbox|combobox)$/.test(role) && tag !== "button"
      || tag === "input" && !/^(button|submit|reset|image|file)$/.test(type) ? "field" : "button";
  const by = (el.getAttribute("aria-labelledby") || "").split(/\s+/).map((i) => i && document.getElementById(i)?.textContent).filter(Boolean).join(" ");
  const label = by || el.getAttribute("aria-label") || [...(el.labels || [])].map((l) => l.innerText).join(" ");
  const own = kind === "field" || kind === "select" ? el.placeholder || el.title || el.name : el.innerText || (tag === "input" ? el.value || el.alt : "");
  const name = label || own || el.title || el.querySelector?.("img[alt]")?.alt || "";
  const form = el.form || el.closest("form");
  const attr = ["name", "id", "placeholder", "aria-label", "autocomplete", "title"].map((a) => el.getAttribute(a) || "").join(" ");
  const inSearch = type === "search" || role === "searchbox" || !!el.closest("[role=search],search");
  return { kind, type, name: String(name).replace(/\s+/g, " ").trim().slice(0, 300), href: tag === "a" ? el.href : "", download: tag === "a" && el.hasAttribute("download"),
    method: form ? (el.getAttribute("formmethod") || form.getAttribute("method") || "get").toLowerCase() : "", action: form ? String(form.getAttribute("action") || "") : "",
    submits: !!form && (tag === "button" && type === "submit" || tag === "input" && /^(submit|image)$/.test(type)),
    search: inSearch, expands: el.hasAttribute("aria-expanded") || tag === "summary",
    hints: attr + " " + (kind === "field" ? label : "") + (kind === "button" && form ? " " + [...form.querySelectorAll("input[type=search]")].map(() => "search").join("") : "") };
}
