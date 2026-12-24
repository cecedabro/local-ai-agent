// The gate's locked page (chat/SPEC.md §18). Switches to Dutch for a Dutch browser and, when the address carries a
// link token after the "#", takes it out of the address bar and hands it to POST /api/enter. Human-owned.
(function () {
  var T = {
    en: {
      locked: ["This page is private", "Dewdrop is invite only. Ask Cédric for an invite link.",
               "Got a link? Open it in the browser you want to use. Each link works once."],
      busy: ["Letting you in…", "One moment.", ""],
      failed: ["This link doesn’t work", "It was already used or has expired. Ask Cédric for a new one.", ""],
    },
    nl: {
      locked: ["Deze pagina is privé", "Dewdrop werkt alleen op uitnodiging. Vraag Cédric om een uitnodigingslink.",
               "Al een link gekregen? Open hem in de browser die je wilt gebruiken. Elke link werkt één keer."],
      busy: ["Even geduld…", "Je wordt binnengelaten.", ""],
      failed: ["Deze link werkt niet", "Hij is al gebruikt of verlopen. Vraag Cédric om een nieuwe.", ""],
    },
  };
  var lang = /^nl/i.test(navigator.language || "") ? "nl" : "en";
  function show(k) {
    document.documentElement.lang = lang;
    ["locked-title", "locked-text", "locked-hint"].forEach(function (id, i) {
      var el = document.getElementById(id);
      el.textContent = T[lang][k][i];
      el.hidden = !T[lang][k][i];
    });
  }
  show("locked");
  var token = location.hash.slice(1);
  if (!token) return;
  history.replaceState(null, "", location.pathname);
  if (token.length < 20 || token.length > 100 || /[^A-Za-z0-9_-]/.test(token)) { show("failed"); return; }
  show("busy");
  fetch("/api/enter", { method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-Coder": "1" }, body: JSON.stringify({ token: token }) })
    .then(function (r) { return r.ok ? r.json() : Promise.reject(r); })
    // An invite goes on to the invite page, which needs the token again to create the account. Changing only the
    // part after "#" does not load a page, so put it back and reload.
    .then(function (b) {
      if (b.kind === "invite") { history.replaceState(null, "", "/invite#" + token); location.reload(); }
      else location.replace("/");
    })
    .catch(function () { show("failed"); });
})();
