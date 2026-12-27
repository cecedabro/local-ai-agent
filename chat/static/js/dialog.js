// Dewdrop's own questions, in place of the browser's pop-ups (chat/SPEC.md §9). ES module. Human-owned.
// A phone's browser can hide or block its own pop-ups, and they don't look like Dewdrop.

const make = (tag, cls, text) => { const x = document.createElement(tag); if (cls) x.className = cls; if (text) x.textContent = text; return x; };

const first = (field) => (field.matches("input") ? field : field.querySelector("input"));

/** One dialog with buttons. `submit` gives the answer, or throws an Error whose text is shown while the dialog stays open. */
function show(title, more, yes, danger, field, submit) {
  return new Promise((resolve) => {
    const d = make("dialog", "say"), f = make("form"), row = make("div", "say-row"), bad = make("p", "say-bad");
    const no = make("button", "", "Cancel"), ok = make("button", danger ? "danger" : "primary", yes);
    no.type = "button";
    bad.setAttribute("role", "alert");
    const head = make("h2", "", title);
    head.id = "say-title";
    d.setAttribute("aria-labelledby", head.id);
    row.append(no, ok);
    f.append(head, ...(more ? [make("p", "say-more", more)] : []), ...(field ? [field] : []), bad, row);
    d.append(f);
    const end = (answer) => { resolve(answer); d.close(); };              // at once, so a passkey may still follow the tap
    let down = false, busy = false;
    d.addEventListener("pointerdown", (e) => { down = e.target === d; });
    d.addEventListener("click", (e) => { e.stopPropagation(); if (e.target === d && down) end(null); });
    no.addEventListener("click", () => end(null));
    d.addEventListener("close", () => { resolve(null); d.remove(); });    // Escape
    f.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (busy) return;
      busy = ok.disabled = true;
      bad.textContent = "";
      try { end(submit ? await submit() : true); } catch (err) { bad.textContent = err.message; busy = ok.disabled = false; if (field) first(field).focus(); }
    });
    document.body.append(d);
    d.showModal();
    if (field) { first(field).focus(); first(field).select(); } else no.focus();
  });
}

/** "Delete this?": true or false. */
export const sure = async (title, more = "", yes = "Delete", danger = true) => (await show(title, more, yes, danger)) === true;

/** Ask for one line. Gives what `save(text)` returns (the text itself without it), or null after Cancel. */
export function enter(title, { value = "", hint = "", yes = "Save", max = 200, kind = "text", more = "", save = (v) => v } = {}) {
  const field = make("input");
  field.type = "text";
  field.value = value;
  field.placeholder = hint;
  field.maxLength = max;
  field.autocomplete = "off";
  if (kind === "url") { field.inputMode = "url"; field.autocapitalize = "off"; field.spellcheck = false; }
  field.setAttribute("aria-labelledby", "say-title");
  return show(title, more, yes, false, field, async () => {
    const v = field.value.trim();
    if (!v) throw new Error("Type something first.");
    return save(v);
  });
}

/** Ask for a few things at once: [{name, label, value, hint, max, kind, need, options: [[value, label], …]}], options make a list to
 *  choose from. The first is a text field. Gives what `save({name: text, …})` returns, or null after Cancel. */
export function fill(title, fields, { yes = "Save", save = (v) => v } = {}) {
  const box = make("div", "say-fields"), inputs = {};
  for (const f of fields) {
    const label = make("label", "", f.label), x = make(f.options ? "select" : "input");
    for (const [value, text] of f.options || []) { const o = make("option", "", text); o.value = value; x.append(o); }
    if (!f.options) { x.type = "text"; x.placeholder = f.hint || ""; x.maxLength = f.max || 200; x.autocomplete = "off"; }
    if (f.kind === "url") { x.inputMode = "url"; x.autocapitalize = "off"; x.spellcheck = false; }
    x.value = f.value || "";
    label.append(x);
    box.append(label);
    inputs[f.name] = x;
  }
  return show(title, "", yes, false, box, async () => {
    const got = Object.fromEntries(Object.entries(inputs).map(([name, x]) => [name, x.value.trim()]));
    const empty = fields.find((f) => f.need && !got[f.name]);
    if (empty) throw new Error(`${empty.label}: type something first.`);
    return save(got);
  });
}
