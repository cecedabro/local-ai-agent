// Pictures from the web in an answer (chat/SPEC.md §27). ES module. Human-owned. Dewdrop fetched them, so a website never sees who looks;
// only the link under a picture goes to its website.
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const web = (u) => (/^https?:\/\//i.test(u || "") ? u : "");

/** The pictures of an answer; then call showPictures() of app.js, which fetches them. */
export function foundHtml(list) {
  if (!list?.length) return "";
  return `<div class="found${list.length === 1 ? " one" : ""}">${list.map((p) => `<figure><button type="button" class="pic" data-pic="${Number(p.id)}" title="${esc(p.title || p.site)}"><img alt="${esc(p.title || p.site)}"></button>
<figcaption>${web(p.url) ? `<a href="${esc(p.url)}" target="_blank" rel="noopener noreferrer" title="${esc(p.title)}">${esc(p.site)} ↗</a>` : esc(p.site)}</figcaption></figure>`).join("")}</div>`;
}
