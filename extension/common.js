// Shared helpers for popup, options and background.
// Server + token come from the options page (chrome.storage.sync); default = the local desktop app.
const TERMSENSE_DEFAULT = "http://127.0.0.1:8765";

async function termsenseConfig() {
  const c = await chrome.storage.sync.get({ server: TERMSENSE_DEFAULT, token: "" });
  return { server: (c.server || TERMSENSE_DEFAULT).replace(/\/+$/, ""), token: c.token || "" };
}

async function termsenseFetch(path, opts = {}) {
  const { server, token } = await termsenseConfig();
  const headers = { ...(opts.headers || {}) };
  if (opts.method && opts.method !== "GET") headers["X-TermSense"] = "1";
  if (token) headers["Authorization"] = `Bearer ${token}`;
  return fetch(`${server}${path}`, { ...opts, headers, credentials: "omit" });
}

async function termsenseSubmit(text, title, source) {
  const r = await termsenseFetch("/api/jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text, title, source }),
  });
  if (r.status === 401) throw new Error("Sign-in needed: add an API token in the extension options.");
  if (!r.ok) {
    const d = await r.json().catch(() => ({}));
    throw new Error(d.detail || `TermSense returned ${r.status}`);
  }
  const { id } = await r.json();
  const { server } = await termsenseConfig();
  await chrome.tabs.create({ url: `${server}/r/${id}` });
}

// Runs inside the web page: prefer the main article. (innerText on the live element keeps line
// breaks; leftover menu words are removed later by the segmenter.)
function termsenseExtractPage() {
  const root = document.querySelector("main, article, [role=main]") || document.body;
  let text = root.innerText || "";
  // Some sites put the terms outside <main>; fall back to the whole page if main is tiny.
  if (text.length < 1500 && root !== document.body) text = document.body.innerText;
  return { text, title: document.title, url: location.href };
}
