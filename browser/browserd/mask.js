// Before the model gets a picture of the page: what the user typed becomes dots. Returns how many fields; called again with false it puts them back.
(on) => {
  let n = 0;
  for (const el of document.querySelectorAll("input,textarea,[contenteditable=''],[contenteditable=true]")) {
    if (!on) { if (el.__dots) { el.style.webkitTextSecurity = ""; delete el.__dots; } continue; }
    if (/^(button|submit|reset|checkbox|radio|range|color|hidden|image|file|search)$/.test(el.type || "") || el.readOnly) continue;
    const value = "value" in el ? el.value : el.textContent;
    if (!value || el.__model === value || el.closest("[role=search],search")) continue;
    el.style.webkitTextSecurity = "disc"; el.__dots = true; n++;
  }
  return n;
}
