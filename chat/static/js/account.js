// Signing out, on the settings page (chat/SPEC.md §8). ES module.
const button = document.getElementById("logout");
button.addEventListener("click", async () => {
  const msg = document.getElementById("logout-msg");
  button.disabled = true;
  msg.textContent = "";
  try {
    const res = await fetch("/api/logout", { method: "POST", headers: { "X-Coder": "1" } });
    if (!res.ok && res.status !== 401) throw new Error(String(res.status));   // 401: already signed out
    location.href = "/login";
  } catch {
    msg.textContent = "That did not work. Try again.";
    button.disabled = false;
  }
});
