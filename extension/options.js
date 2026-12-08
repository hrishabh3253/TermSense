const $ = (id) => document.getElementById(id);
function say(text, cls = "") { $("msg").textContent = text; $("msg").className = cls; }

termsenseConfig().then(({ server, token }) => { $("server").value = server; $("token").value = token; });

async function save(server, token) {
  let url;
  try { url = new URL(server); } catch { return say("That doesn't look like a web address.", "err"); }
  const local = ["127.0.0.1", "localhost"].includes(url.hostname);
  if (url.protocol !== "https:" && !local) return say("Use https:// for a hosted site.", "err");
  const origin = url.origin;
  // Ask Chrome for access to this server (only needed for anything except the default local app).
  if (origin !== TERMSENSE_DEFAULT) {
    const granted = await chrome.permissions.request({ origins: [origin + "/*"] });
    if (!granted) return say("Permission to contact that server was not granted.", "err");
  }
  await chrome.storage.sync.set({ server: origin, token: token.trim() });
  say("Testing…");
  try {
    const h = await (await termsenseFetch("/api/health")).json();
    if (h.auth_enabled) {
      const r = await termsenseFetch("/api/history?limit=1");
      if (r.status === 401) return say("Connected, but the token is missing or wrong.", "err");
    }
    say(`Saved. Connected to TermSense${h.demo ? " (demo mode)" : ""}${h.auth_enabled ? " with your account" : ""}.`, "ok");
  } catch { say("Saved, but couldn't reach that server right now.", "err"); }
}
$("save").onclick = () => save($("server").value.trim() || TERMSENSE_DEFAULT, $("token").value);
$("reset").onclick = () => { $("server").value = TERMSENSE_DEFAULT; $("token").value = ""; save(TERMSENSE_DEFAULT, ""); };
