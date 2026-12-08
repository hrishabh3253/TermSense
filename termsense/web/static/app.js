"use strict";
/* TermSense web app: tiny client-side router + views. Document text is untrusted: it is only ever
   inserted with textContent / text nodes, never innerHTML. (svg() only receives the constant icons below.) */

const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const ICON = {
  red: '<path d="M12 8v5M12 16.5v.5"/><path d="M10.3 3.9L2.6 17.2A2 2 0 0 0 4.3 20h15.4a2 2 0 0 0 1.7-2.8L13.7 3.9a2 2 0 0 0-3.4 0z"/>',
  yellow: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 7.5v.5"/>',
  green: '<path d="M12 3l7 3v6c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V6z"/><path d="M9 12l2 2 4-4"/>',
  neutral: '<path d="M5 12h14"/>',
  chev: '<path d="M6 9l6 6 6-6"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  moon: '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/>',
  spark: '<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z"/>',
  upload: '<path d="M12 16V4M7 9l5-5 5 5M5 20h14"/>',
  swap: '<path d="M7 4L3 8l4 4M3 8h14M17 20l4-4-4-4M21 16H7"/>',
  monitor: '<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8"/>',
  chat: '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"/>',
  shield: '<path d="M12 3l7 3v6c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V6z"/><path d="M9 12l2 2 4-4"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>',
  link: '<path d="M10 14a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1"/><path d="M14 10a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1"/>',
  download: '<path d="M12 4v12M7 11l5 5 5-5M5 20h14"/>',
  print: '<path d="M7 9V3h10v6M7 18H5a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect x="7" y="14" width="10" height="7"/>',
  trash: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
  copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h8"/>',
  send: '<path d="M4 12l16-8-6 16-2.5-6.5z"/>',
  logout: '<path d="M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3M10 16l-4-4 4-4M6 12h10"/>',
  key: '<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M17 6l3 3"/>',
};
function svg(name) {
  const t = document.createElement("template");
  t.innerHTML = `<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICON[name]}</svg>`;
  return t.content.firstChild;
}
const LABELS = {
  data_collection: "Data they collect", data_sharing: "Who gets your data", tracking_ads: "Tracking & ads",
  payments_renewal: "Payments & renewal", cancellation_refunds: "Cancelling & refunds",
  dispute_resolution: "If you have a dispute", content_license: "Your content", account_termination: "Your account",
  liability_warranty: "Their responsibility", terms_changes: "Changes to the terms", permissions_access: "Device permissions",
  user_obligations: "Your obligations", age_restrictions: "Age limits", other: "Other",
};
const SEV = { red: "Red flags", yellow: "Worth knowing", green: "Good for you" };
const SEV1 = { red: "Red flag", yellow: "Worth knowing", green: "Good for you" };
const VERDICT = { red: "RISKY", yellow: "CAUTION", green: "FRIENDLY" };
const band = (s) => (s >= 60 ? "red" : s >= 30 ? "yellow" : "green");
const nameOf = (r) => (r.service_name && !/^(unknown|demo)$/i.test(r.service_name) ? r.service_name : r.title);

const state = { health: {}, me: null, view: null };

/* ---------------------------------------------------------------- api */
class ApiError extends Error { constructor(status, msg) { super(msg); this.status = status; } }
async function api(path, opts = {}) {
  const o = { ...opts, headers: { ...(opts.headers || {}) } };
  if (o.method && o.method !== "GET") o.headers["X-TermSense"] = "1";
  if (o.json !== undefined) { o.headers["Content-Type"] = "application/json"; o.body = JSON.stringify(o.json); delete o.json; }
  let r;
  try { r = await fetch(path, o); } catch { throw new ApiError(0, "Can't reach TermSense. Is it still running?"); }
  const data = await r.json().catch(() => ({}));
  if (r.status === 401 && state.health.auth_enabled && !path.startsWith("/api/auth/")) {
    state.me = null; go("/login"); throw new ApiError(401, "Please sign in.");
  }
  if (!r.ok) {
    let msg = data.detail;
    if (Array.isArray(msg)) msg = msg.map((d) => d.msg).join(", ");
    throw new ApiError(r.status, msg || `Something went wrong (${r.status}).`);
  }
  return data;
}

/* ---------------------------------------------------------------- ui helpers */
function toast(msg) { const t = $("toast"); t.textContent = msg; t.classList.add("show"); clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("show"), 1900); }
function showError(id, msg) { const e = $(id); e.textContent = msg || ""; e.classList.toggle("hidden", !msg); }
function ago(ts) {
  const s = Date.now() / 1000 - ts;
  if (s < 60) return "just now"; if (s < 3600) return Math.floor(s / 60) + " min ago";
  if (s < 86400) return Math.floor(s / 3600) + " h ago"; if (s < 7 * 86400) return Math.floor(s / 86400) + " d ago";
  return new Date(ts * 1000).toLocaleDateString();
}
async function copyText(text, what = "Copied") {
  try { await navigator.clipboard.writeText(text); return toast(what); } catch { /* fall back below */ }
  const ta = el("textarea"); ta.value = text; ta.setAttribute("readonly", ""); ta.style.cssText = "position:fixed;opacity:0";
  document.body.append(ta); ta.select();
  let ok = false; try { ok = document.execCommand("copy"); } catch { ok = false; }
  ta.remove(); toast(ok ? what : "Couldn't copy — select the text and press Ctrl+C");
}
function confirmBox(title, text, yes = "Delete") {
  return new Promise((resolve) => {
    $("confirm-title").textContent = title; $("confirm-text").textContent = text; $("confirm-yes").textContent = yes;
    const d = $("confirm-dlg");
    const done = (v) => { d.close(); resolve(v); };
    $("confirm-yes").onclick = () => done(true); $("confirm-no").onclick = () => done(false);
    d.oncancel = () => resolve(false);
    d.showModal();
  });
}
const tip = $("tip");
function attachTip(node, textFn) {
  const move = (e) => { tip.style.left = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8) + "px"; tip.style.top = (e.clientY + 14) + "px"; };
  node.addEventListener("mouseenter", (e) => { tip.textContent = textFn(); tip.classList.remove("hidden"); move(e); });
  node.addEventListener("mousemove", move);
  node.addEventListener("mouseleave", () => tip.classList.add("hidden"));
}
function fillIcons(root = document) {
  root.querySelectorAll("[data-icon]").forEach((n) => { if (!n._iconed) { n.prepend(svg(n.dataset.icon)); n._iconed = true; } });
}

/* ---------------------------------------------------------------- theme */
function applyTheme(t) { document.documentElement.dataset.theme = t; $("theme").replaceChildren(svg(t === "dark" ? "sun" : "moon")); }
applyTheme(localStorage.getItem("ts-theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
$("theme").onclick = () => { const t = document.documentElement.dataset.theme === "dark" ? "light" : "dark"; localStorage.setItem("ts-theme", t); applyTheme(t); };

/* ---------------------------------------------------------------- router */
const VIEWS = ["auth", "home", "progress", "result", "compare", "dashboard", "account"];
function show(view) {
  state.view = view;
  VIEWS.forEach((v) => $("view-" + v).classList.toggle("hidden", v !== view));
  const navKey = { home: "home", progress: "home", result: "home", compare: "compare", dashboard: "dashboard" }[view];
  document.querySelectorAll("[data-nav]").forEach((a) => a.classList.toggle("active", a.dataset.nav === navKey));
  scrollTo(0, 0);
}
function go(path, replace = false) { if (location.pathname + location.search !== path) history[replace ? "replaceState" : "pushState"]({}, "", path); route(); }
document.addEventListener("click", (e) => {
  const a = e.target.closest("a[data-link]");
  if (!a || e.ctrlKey || e.metaKey || e.shiftKey || a.target) return;
  e.preventDefault(); go(a.getAttribute("href"));
});
window.onpopstate = () => route();

let pollToken = 0;
function route() {
  pollToken++; tip.classList.add("hidden");
  const p = location.pathname; let m;
  document.title = "TermSense";
  if ((m = p.match(/^\/s\/([\w-]{10,64})$/))) return openShared(m[1]);
  const loggedOut = state.health.auth_enabled && !state.me;
  if (loggedOut && p !== "/login" && p !== "/signup") sessionStorage.setItem("ts-next", p + location.search);
  if (p === "/login" || p === "/signup" || loggedOut) return openAuth(p === "/signup" ? "signup" : "login");
  if ((m = p.match(/^\/r\/([a-f0-9]{12})$/))) return openAnalysis(m[1]);
  if (p === "/compare") return openCompare();
  if ((m = p.match(/^\/compare\/([a-f0-9]{12})$/))) return openComparison(m[1]);
  if (p === "/dashboard") return openDashboard();
  if (p === "/account") return openAccount();
  return openHome();
}

function setUserChrome() {
  const signedIn = !state.health.auth_enabled || !!state.me;
  $("nav").classList.toggle("hidden", !signedIn);
  const showAvatar = state.health.auth_enabled && state.me;
  $("avatar").classList.toggle("hidden", !showAvatar);
  if (showAvatar) $("avatar").textContent = (state.me.name || state.me.email || "?").trim()[0].toUpperCase();
}

/* ================================================================ auth view */
let authMode = "login";
function openAuth(mode) {
  if (!state.health.auth_enabled) return go("/", true);
  if (state.me) return go("/", true);
  show("auth"); setAuthMode(mode);
  const err = new URLSearchParams(location.search).get("error");
  showError("auth-err", err === "google" ? "Google sign-in didn't complete. Please try again." : "");
  $("google-btn").classList.toggle("hidden", !state.health.google_enabled);
  $("or").classList.toggle("hidden", !state.health.google_enabled);
}
function setAuthMode(mode) {
  authMode = mode;
  document.querySelectorAll("[data-auth]").forEach((b) => b.setAttribute("aria-selected", b.dataset.auth === mode));
  $("name-field").classList.toggle("hidden", mode !== "signup");
  $("pass-hint").classList.toggle("hidden", mode !== "signup");
  $("a-pass").autocomplete = mode === "signup" ? "new-password" : "current-password";
  $("auth-submit").textContent = mode === "signup" ? "Create account" : "Sign in";
  showError("auth-err", "");
}
document.querySelectorAll("[data-auth]").forEach((b) => b.onclick = () => { history.replaceState({}, "", "/" + b.dataset.auth); setAuthMode(b.dataset.auth); });
$("auth-form").onsubmit = async (e) => {
  e.preventDefault();
  const body = { email: $("a-email").value.trim(), password: $("a-pass").value, name: $("a-name").value.trim() };
  if (!body.email || !body.password) return showError("auth-err", "Enter your email and password.");
  $("auth-submit").disabled = true;
  try {
    const d = await api(authMode === "signup" ? "/api/auth/signup" : "/api/auth/login", { method: "POST", json: body });
    state.me = d.user; setUserChrome(); $("a-pass").value = "";
    const next = sessionStorage.getItem("ts-next"); sessionStorage.removeItem("ts-next");
    go(next && next.startsWith("/") && !next.startsWith("//") ? next : "/", true);
  } catch (err) { showError("auth-err", err.message); }
  finally { $("auth-submit").disabled = false; }
};

/* ================================================================ home */
async function openHome() {
  show("home"); showError("in-err", "");
  resetCount(); loadHistory();
}
function resetCount() {
  const n = $("text").value.length;
  $("count").replaceChildren();
  if (n) $("count").textContent = n.toLocaleString() + " characters";
  else $("count").append(el("kbd", null, "Ctrl"), " + ", el("kbd", null, "Enter"), " to explain");
}
function historyCard(it, onClick) {
  const a = el("a", "card"); a.href = "/r/" + it.id; a.dataset.link = "";
  if (it.score != null) a.append(el("span", "score-chip", String(it.score)));
  const main = el("div", "h-main");
  main.append(el("div", "h-title", nameOf(it)),
    el("div", "h-sub", [`${it.bullets} points`, it.cached ? "from cache" : it.source, it.status !== "done" ? it.status : "", ago(it.created)].filter(Boolean).join(" · ")));
  a.append(main);
  if (it.overall_risk) a.append(el("span", "risk-tag " + it.overall_risk, VERDICT[it.overall_risk]));
  return a;
}
let hTimer;
async function loadHistory() {
  const q = $("h-q").value.trim();
  try {
    const items = await api("/api/history?limit=30" + (q ? "&q=" + encodeURIComponent(q) : ""));
    const box = $("history");
    if (!items.length) { box.replaceChildren(el("div", "card empty", q ? "No matches." : "Your analyses will appear here.")); return; }
    box.replaceChildren(...items.map((it) => historyCard(it)));
  } catch (e) { if (e.status !== 401) $("history").replaceChildren(el("div", "card empty", e.message)); }
}
$("h-q").oninput = () => { clearTimeout(hTimer); hTimer = setTimeout(loadHistory, 250); };

async function startText(text, title) {
  text = (text ?? $("text").value).trim();
  if (text.length < 200) return showError("in-err", "Please paste a bit more text — at least a few sentences of the terms.");
  showError("in-err", "");
  await create(() => api("/api/jobs", { method: "POST", json: { text, title: title || text.slice(0, 60).replace(/\s+/g, " "), source: "web" } }));
}
async function startFile(file) {
  showError("in-err", "");
  const fd = new FormData(); fd.append("file", file); fd.append("source", "upload");
  await create(() => api("/api/jobs/file", { method: "POST", body: fd }));
}
async function create(fn) {
  $("go").disabled = true;
  try { const d = await fn(); if (d.cached) toast("Seen this before — loaded instantly"); go("/r/" + d.id); }
  catch (e) { showError("in-err", e.message); }
  finally { $("go").disabled = false; }
}
$("go").onclick = () => startText();
$("text").onkeydown = (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) startText(); };
$("text").oninput = () => { showError("in-err", ""); resetCount(); };
$("file").onchange = (e) => { if (e.target.files[0]) startFile(e.target.files[0]); e.target.value = ""; };
$("upload-label").onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("file").click(); } };
$("sample").onclick = async () => {
  try { const s = await api("/api/sample"); $("text").value = s.text; resetCount(); startText(s.text, s.title); }
  catch (e) { showError("in-err", e.message); }
};
const drop = $("drop");
drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
drop.ondragleave = (e) => { if (!drop.contains(e.relatedTarget)) drop.classList.remove("over"); };
drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); if (e.dataTransfer.files[0]) startFile(e.dataTransfer.files[0]); };

/* ================================================================ progress + result */
async function openAnalysis(id) {
  const my = pollToken;
  let job;
  try { job = await api("/api/jobs/" + id); } catch (e) { return notFound(e.message); }
  if (job.status === "done") return renderResult(job, false);
  show("progress");
  showError("p-err", ""); $("p-actions").classList.add("hidden");
  const timer = setInterval(() => { $("elapsed").textContent = Math.max(0, Math.round(Date.now() / 1000 - job.created)) + "s"; }, 500);
  try {
    while (my === pollToken) {
      $("p-title").textContent = job.title;
      $("bar").style.width = Math.round(job.progress * 100) + "%";
      $("stage").textContent = job.stage;
      markSteps(job.stage, job.status);
      if (job.status === "done") return renderResult(job, false);
      if (job.status === "error") { [...$("steps").children].forEach((s) => s.classList.remove("on"));
        showError("p-err", job.error); $("p-actions").classList.remove("hidden"); return; }
      await new Promise((r) => setTimeout(r, 900));
      if (my !== pollToken) return;
      try { job = await api("/api/jobs/" + id); } catch (e) { showError("p-err", e.message); $("p-actions").classList.remove("hidden"); return; }
    }
  } finally { clearInterval(timer); }
}
function markSteps(stage, status) {
  const items = [...$("steps").children];
  const idx = items.findIndex((s) => stage.startsWith(s.dataset.k));
  items.forEach((s, i) => { s.className = status === "done" || (idx >= 0 && i < idx) ? "done" : i === idx ? "on" : ""; });
}
function notFound(msg) {
  show("progress"); $("p-title").textContent = "Not found"; $("bar").style.width = "0";
  markSteps("", ""); showError("p-err", msg || "This analysis wasn't found."); $("p-actions").classList.remove("hidden");
}
async function openShared(token) {
  try { const d = await api("/api/shared/" + encodeURIComponent(token)); renderResult(d, true); }
  catch (e) { notFound(e.message); }
}

function highlighted(text, quote) {
  const frag = document.createDocumentFragment();
  const clean = (quote || "").trim().replace(/^["'“]|["'”.]$/g, "");
  if (!clean) { frag.append(text); return frag; }
  const map = []; let norm = "";
  for (let i = 0; i < text.length; i++) {
    const ws = /\s/.test(text[i]);
    if (ws && norm.endsWith(" ")) continue;
    map.push(i); norm += ws ? " " : text[i].toLowerCase();
  }
  const q = clean.toLowerCase().replace(/\s+/g, " ");
  const at = norm.indexOf(q);
  if (at < 0) { frag.append(text); return frag; }
  const s = map[at], e = map[at + q.length - 1] + 1;
  frag.append(text.slice(0, s), el("mark", null, text.slice(s, e)), text.slice(e));
  return frag;
}
function sourceBox(cid, text, quote) { const d = el("div", "source"); d.append(el("span", "cid", cid), highlighted(text || "", quote)); return d; }

const R = { job: null, rep: null, shared: false, sev: "all", group: "severity", q: "", tab: "points", byId: {} };

function renderResult(job, shared) {
  const rep = job.report;
  Object.assign(R, { job, rep, shared, sev: "all", q: "", byId: Object.fromEntries(rep.clauses.map((c) => [c.id, c.text])) });
  show("result");
  document.title = `${nameOf(rep)} — TermSense`;
  document.querySelectorAll("#view-result .owner-only").forEach((n) => n.classList.toggle("hidden", shared));
  $("shared-banner").classList.toggle("hidden", !shared);
  // previous version banner
  const prev = !shared && job.previous_id;
  $("prev-banner").classList.toggle("hidden", !prev);
  if (prev) { $("prev-name").textContent = nameOf(rep); $("prev-link").href = `/compare?a=${job.previous_id}&b=${job.id}`; }
  // gauge
  const score = job.score ?? rep.score ?? 0, b = band(score);
  const g = $("gauge"); g.className = "gauge " + rep.overall_risk;
  const meter = el("div", "meter"); const fill = el("i"); fill.style.width = Math.max(4, score) + "%"; meter.append(fill);
  const lbl = el("div", "lbl"); lbl.append(svg(rep.overall_risk), VERDICT[rep.overall_risk]);
  const num = el("div"); num.append(el("div", "num", String(score)), el("div", "of", "risk score / 100"));
  g.replaceChildren(num, lbl, meter);
  g.title = `Risk score ${score}/100 (${b === "red" ? "risky" : b === "yellow" ? "caution" : "friendly"} range)`;
  $("r-name").textContent = nameOf(rep);
  $("r-type").textContent = [rep.document_type, !shared && rep.source && `from ${rep.source}`, job.cached && "loaded from cache"].filter(Boolean).join(" · ");
  $("r-tldr").textContent = rep.tldr;
  const s = rep.stats || {};
  const removed = (s.dropped_no_quote || 0) + (s.dropped_unsupported || 0);
  $("r-stats").textContent = `${s.clauses} clauses read · ${s.bullets} points · ${removed} removed by the verifier` + (s.cached ? " · instant (cached)" : ` · ${s.seconds}s`);
  if (!shared) $("export").href = `/api/analyses/${job.id}/export.md`;
  $("q").value = "";
  drawCounts(); drawPoints(); setTab("points");
  $("chat-log").replaceChildren(); askLoaded = null;
}
function drawCounts() {
  const counts = { red: 0, yellow: 0, green: 0 };
  R.rep.bullets.forEach((b) => counts[b.severity]++);
  const mk = (k, n, label) => {
    const c = el("button", `count ${k}${R.sev === k ? " active" : ""}`);
    c.setAttribute("aria-pressed", R.sev === k);
    if (k !== "all") c.append(svg(k));
    c.append(el("b", null, n), " " + label);
    c.onclick = () => { R.sev = R.sev === k ? "all" : k; drawCounts(); drawPoints(); setTab("points"); };
    return c;
  };
  $("counts").replaceChildren(mk("all", R.rep.bullets.length, "points"),
    ...["red", "yellow", "green"].filter((k) => counts[k]).map((k) => mk(k, counts[k], SEV[k].toLowerCase())));
}
function drawPoints() {
  const q = R.q.toLowerCase();
  const list = R.rep.bullets.filter((b) => (R.sev === "all" || b.severity === R.sev) &&
    (!q || b.text.toLowerCase().includes(q) || (LABELS[b.category] || "").toLowerCase().includes(q) || b.quote.toLowerCase().includes(q)));
  const groups = new Map();
  (R.group === "severity" ? ["red", "yellow", "green"] : Object.keys(LABELS)).forEach((k) => groups.set(k, []));
  list.forEach((b) => { const k = R.group === "severity" ? b.severity : b.category; (groups.get(k) || groups.set(k, []).get(k)).push(b); });
  const out = [];
  for (const [k, items] of groups) {
    if (!items.length) continue;
    const t = el("div", "group-title");
    if (R.group === "severity") { const ic = el("span", "sev-ic sm " + k); ic.append(svg(k)); t.append(ic); }
    t.append(R.group === "severity" ? SEV[k] : (LABELS[k] || k), el("span", "n", `· ${items.length}`));
    const ul = el("ul", "points"); items.forEach((b) => ul.append(pointCard(b)));
    out.push(t, ul);
  }
  $("groups").replaceChildren(...out);
  $("no-match").classList.toggle("hidden", list.length > 0);
}
function pointCard(b) {
  const li = el("li", "card point " + b.severity);
  const ic = el("div", "sev-ic " + b.severity); ic.append(svg(b.severity)); ic.title = SEV1[b.severity];
  const body = el("div"), meta = el("div", "meta");
  meta.append(el("span", "chip", R.group === "severity" ? (LABELS[b.category] || b.category) : SEV1[b.severity]));
  const link = el("button", "link"); link.setAttribute("aria-expanded", "false");
  link.append("See the exact wording", svg("chev"));
  const src = el("div", "hidden");
  b.clause_ids.forEach((id) => src.append(sourceBox(id, R.byId[id], b.quote)));
  link.onclick = () => { const open = src.classList.toggle("hidden") === false; link.setAttribute("aria-expanded", open);
    link.firstChild.textContent = open ? "Hide the exact wording" : "See the exact wording"; };
  meta.append(link); body.append(el("div", "txt", b.text), meta, src); li.append(ic, body);
  return li;
}
function setTab(tab) {
  R.tab = tab;
  document.querySelectorAll("#r-tabs button").forEach((b) => b.setAttribute("aria-selected", b.dataset.tab === tab));
  ["points", "ask", "breakdown"].forEach((t) => $("tab-" + t).classList.toggle("hidden", t !== tab));
  if (tab === "ask") openAsk();
  if (tab === "breakdown") drawBreakdown();
}
document.querySelectorAll("#r-tabs button").forEach((b) => b.onclick = () => setTab(b.dataset.tab));
$("q").oninput = (e) => { R.q = e.target.value.trim(); drawPoints(); };
document.querySelectorAll("[data-g]").forEach((btn) => btn.onclick = () => {
  R.group = btn.dataset.g; document.querySelectorAll("[data-g]").forEach((x) => x.setAttribute("aria-pressed", x === btn)); drawPoints();
});
$("copy").onclick = () => {
  const lines = [`${nameOf(R.rep)} — ${VERDICT[R.rep.overall_risk]} (risk score ${R.job.score ?? R.rep.score}/100)`, R.rep.tldr, ""];
  for (const k of ["red", "yellow", "green"]) {
    const items = R.rep.bullets.filter((b) => b.severity === k); if (!items.length) continue;
    lines.push(SEV[k].toUpperCase()); items.forEach((b) => lines.push("• " + b.text)); lines.push("");
  }
  lines.push("Summarised by TermSense (AI, not legal advice)");
  copyText(lines.join("\n"), "Summary copied");
};
$("print").onclick = () => print();
$("del").onclick = async () => {
  if (!(await confirmBox("Delete this analysis?", "It will be removed from your history, along with its questions. Shared links stop working."))) return;
  try { await api(`/api/analyses/${R.job.id}`, { method: "DELETE" }); toast("Deleted"); go("/"); } catch (e) { toast(e.message); }
};

/* ---- share */
$("share").onclick = async () => {
  if (R.job.shared && !R.job.share_url) {  // already shared: fetch the existing link (idempotent)
    try { R.job.share_url = (await api(`/api/analyses/${R.job.id}/share`, { method: "POST", json: { on: true } })).url; } catch {}
  }
  setShareUI(!!R.job.shared, R.job.share_url); $("share-dlg").showModal();
};
function setShareUI(on, url) {
  $("share-on").checked = on; $("share-state").textContent = on ? "on" : "off";
  $("share-field").classList.toggle("hidden", !on || !url); if (url) $("share-url").value = url;
}
$("share-on").onchange = async (e) => {
  const on = e.target.checked;
  try {
    const d = await api(`/api/analyses/${R.job.id}/share`, { method: "POST", json: { on } });
    R.job.shared = on; R.job.share_url = d.url; setShareUI(on, d.url);
    if (on) copyText(d.url, "Link copied");
  } catch (err) { e.target.checked = !on; toast(err.message); }
};
$("share-copy").onclick = () => copyText($("share-url").value, "Link copied");
$("share-close").onclick = () => $("share-dlg").close();

/* ---- breakdown chart (stacked horizontal bars, severity colours, legend + table view + tooltips) */
let bView = "chart";
document.querySelectorAll("[data-bview]").forEach((b) => b.onclick = () => {
  bView = b.dataset.bview; document.querySelectorAll("[data-bview]").forEach((x) => x.setAttribute("aria-pressed", x === b)); drawBreakdown();
});
const RISK_NAME = { red: "Risky", yellow: "Caution", green: "Friendly" };
function legend(target, keys, names = SEV) {
  $(target).replaceChildren(...keys.map((k) => { const s = el("span"); s.append(el("i", "sw-" + k), names[k]); return s; }));
}
function drawBreakdown() {
  const rows = {};
  R.rep.bullets.forEach((b) => { const r = rows[b.category] ||= { red: 0, yellow: 0, green: 0 }; r[b.severity]++; });
  const data = Object.entries(rows).map(([cat, r]) => ({ cat, ...r, total: r.red + r.yellow + r.green }))
    .sort((a, b) => b.red - a.red || b.total - a.total);
  const max = Math.max(1, ...data.map((d) => d.total));
  legend("b-legend", ["red", "yellow", "green"]);
  $("b-chart").classList.toggle("hidden", bView !== "chart"); $("b-legend").classList.toggle("hidden", bView !== "chart");
  $("b-table").classList.toggle("hidden", bView !== "table");
  $("b-chart").replaceChildren(...data.map((d) => {
    const row = el("div", "hrow");
    const track = el("div", "htrack"), bar = el("div", "hbar");
    bar.style.width = `calc(${(d.total / max) * 100}% - 40px)`;
    ["red", "yellow", "green"].forEach((k) => {
      if (!d[k]) return;
      const seg = el("i", "sw-" + k); seg.style.flex = String(d[k]);
      attachTip(seg, () => `${LABELS[d.cat] || d.cat}: ${d[k]} ${d[k] === 1 ? SEV1[k].toLowerCase() : SEV[k].toLowerCase()}`);
      bar.append(seg);
    });
    track.append(bar, el("span", "hval", String(d.total)));
    row.append(el("div", "hlabel", LABELS[d.cat] || d.cat), track);
    row.title = ""; return row;
  }));
  const t = el("table", "data"), head = el("tr");
  ["Topic", "Red flags", "Worth knowing", "Good for you", "Total"].forEach((h) => head.append(el("th", null, h)));
  t.append(head);
  data.forEach((d) => { const tr = el("tr"); tr.append(el("td", null, LABELS[d.cat] || d.cat));
    [d.red, d.yellow, d.green, d.total].forEach((n) => tr.append(el("td", "n", String(n)))); t.append(tr); });
  $("b-table").replaceChildren(t);
}

/* ---- ask */
const SUGGESTIONS = ["Can I get a refund?", "How do I cancel?", "Do they sell my data?", "Can I take them to court?", "What can they do with my content?"];
let askLoaded = null;
async function openAsk() {
  $("suggest").replaceChildren(...SUGGESTIONS.map((q) => { const b = el("button", null, q); b.type = "button"; b.onclick = () => ask(q); return b; }));
  if (askLoaded === R.job.id) return;
  askLoaded = R.job.id;
  try { const items = await api(`/api/analyses/${R.job.id}/questions`); $("chat-log").replaceChildren(); items.forEach(addQA); }
  catch { /* empty chat is fine */ }
  $("ask-q").focus();
}
function addQA(item) {
  const log = $("chat-log");
  log.append(el("div", "msg q", item.question));
  const a = item.answer;
  const m = el("div", "msg a" + (a.answerable ? "" : " none"));
  m.append(el("div", null, a.answer));
  if (a.sources && a.sources.length) {
    const src = el("div", "src");
    a.sources.forEach((s) => src.append(sourceBox(s.clause_id, R.byId[s.clause_id], s.quote)));
    m.append(src);
  }
  if (a.answerable && !a.verified) m.append(el("div", "warn-note", "Couldn't match this answer to an exact sentence — double-check the original text."));
  log.append(m); log.scrollTop = log.scrollHeight;
}
async function ask(question) {
  question = (question || "").trim(); if (question.length < 3) return;
  $("ask-q").value = ""; $("ask-btn").disabled = true;
  const log = $("chat-log");
  const qn = el("div", "msg q", question), th = el("div", "msg a thinking"); th.append(el("i", "spin"), "Reading the terms…");
  log.append(qn, th); log.scrollTop = log.scrollHeight;
  try { const item = await api(`/api/analyses/${R.job.id}/questions`, { method: "POST", json: { question } }); qn.remove(); th.remove(); addQA(item); }
  catch (e) { th.classList.remove("thinking"); th.classList.add("none"); th.replaceChildren(e.message); }
  finally { $("ask-btn").disabled = false; $("ask-q").focus(); }
}
$("ask-form").onsubmit = (e) => { e.preventDefault(); ask($("ask-q").value); };

/* ================================================================ compare */
let compareItems = [];
let compareMode = localStorage.getItem("ts-cmode") === "history" ? "history" : "paste";
async function openCompare() {
  show("compare"); showError("c-err", "");
  $("c-result").classList.add("hidden"); $("c-loading").classList.add("hidden"); $("c-head").classList.remove("hidden");
  try { compareItems = (await api("/api/history?limit=200")).filter((x) => x.status === "done"); } catch { compareItems = []; }
  const qs = new URLSearchParams(location.search);
  fillSelect("c-a", qs.get("a") || compareItems[1]?.id);
  fillSelect("c-b", qs.get("b") || compareItems[0]?.id);
  if (qs.get("a") && qs.get("b")) compareMode = "history";
  setCompareMode(compareMode);
  if (compareItems.length >= 2 && qs.get("a") && qs.get("b")) startCompare();
}
function setCompareMode(mode) {
  compareMode = mode; localStorage.setItem("ts-cmode", mode);
  document.querySelectorAll("[data-cmode]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.cmode === mode)));
  const enough = compareItems.length >= 2, paste = mode === "paste";
  $("c-paste").classList.toggle("hidden", !paste);
  $("c-example").classList.toggle("hidden", !paste);
  document.querySelector(".picker").classList.toggle("hidden", paste || !enough);
  $("c-empty").classList.toggle("hidden", paste || enough);
  showError("c-err", "");
}
document.querySelectorAll("[data-cmode]").forEach((b) => (b.onclick = () => setCompareMode(b.dataset.cmode)));
const words = (t) => (t.trim() ? t.trim().split(/\s+/).length : 0);
function pasteCount(side) {
  const n = words($(`c-${side}-text`).value);
  $(`c-${side}-count`).textContent = `${n.toLocaleString()} word${n === 1 ? "" : "s"}`;
}
["a", "b"].forEach((side) => $(`c-${side}-text`).addEventListener("input", () => pasteCount(side)));
$("c-swap").onclick = () => {
  for (const f of ["text", "title"]) { const a = $(`c-a-${f}`), b = $(`c-b-${f}`); [a.value, b.value] = [b.value, a.value]; }
  pasteCount("a"); pasteCount("b");
};
$("c-example").onclick = async () => {
  try {
    const d = await api("/api/sample/compare");
    $("c-a-title").value = d.a.title; $("c-a-text").value = d.a.text;
    $("c-b-title").value = d.b.title; $("c-b-text").value = d.b.text;
    pasteCount("a"); pasteCount("b"); showError("c-err", "");
  } catch (e) { showError("c-err", e.message); }
};
$("c-go-text").onclick = async () => {
  const at = $("c-a-text").value, bt = $("c-b-text").value;
  if (at.trim().length < 50 || bt.trim().length < 50) return showError("c-err", "Paste both versions first (at least a few sentences each).");
  if (at.trim() === bt.trim()) return showError("c-err", "Both texts are identical — paste two different versions.");
  showError("c-err", ""); $("c-go-text").disabled = true;
  try {
    const d = await api("/api/compare/text", { method: "POST", json: {
      a_text: at, b_text: bt, a_title: $("c-a-title").value.trim() || "Old version", b_title: $("c-b-title").value.trim() || "New version" } });
    go("/compare/" + d.id);
  } catch (e) { showError("c-err", e.message); }
  finally { $("c-go-text").disabled = false; }
};
function fillSelect(id, selected) {
  $(id).replaceChildren(...compareItems.map((it) => {
    const o = el("option", null, `${nameOf(it)} · ${new Date(it.created * 1000).toLocaleDateString()} · score ${it.score ?? "–"}`);
    o.value = it.id; o.selected = it.id === selected; return o;
  }));
}
$("c-go").onclick = () => startCompare();
async function startCompare() {
  const a = $("c-a").value, b = $("c-b").value;
  if (a === b) return showError("c-err", "Pick two different documents.");
  showError("c-err", ""); $("c-go").disabled = true;
  try { const d = await api("/api/compare", { method: "POST", json: { a_id: a, b_id: b } }); go("/compare/" + d.id); }
  catch (e) { showError("c-err", e.message); }
  finally { $("c-go").disabled = false; }
}
async function openComparison(id) {
  const my = pollToken;
  show("compare"); showError("c-err", "");
  document.querySelector(".picker").classList.add("hidden"); $("c-empty").classList.add("hidden");
  $("c-paste").classList.add("hidden"); $("c-head").classList.add("hidden");
  $("c-result").classList.add("hidden"); $("c-loading").classList.remove("hidden");
  let c;
  while (my === pollToken) {
    try { c = await api("/api/compare/" + id); } catch (e) { $("c-loading").classList.add("hidden"); return showError("c-err", e.message); }
    showCompareProgress(c);
    if (c.status !== "running" && c.status !== "analysing") break;
    await new Promise((r) => setTimeout(r, 1000));
  }
  if (my !== pollToken) return;
  $("c-loading").classList.add("hidden");
  if (c.status === "error") return showError("c-err", c.error);
  renderComparison(c);
}
function showCompareProgress(c) {
  const analysing = c.status === "analysing";
  $("c-load-title").textContent = analysing ? "Analysing both versions…" : "Comparing…";
  $("c-load-text").textContent = analysing
    ? "Each version goes through the five agents first. Then the Compare agent explains what changed."
    : "Lining up clauses, then the Compare agent explains what changed for you.";
  $("c-sides").classList.toggle("hidden", !analysing);
  if (!analysing) return;
  $("c-sides").replaceChildren(...[["A · Old", c.a], ["B · New", c.b]].map(([tag, a]) => {
    const row = el("div", "c-side");
    const pct = a ? Math.round((a.status === "done" ? 1 : a.progress || 0) * 100) : 0;
    const top = el("div", "c-side-top");
    top.append(el("b", null, tag), el("span", "muted small", a ? (a.status === "done" ? (a.cached ? "Done · from cache" : "Done") : a.stage || "Waiting…") : ""));
    const bar = el("div", "c-bar"); const fill = el("i"); fill.style.width = pct + "%"; bar.append(fill);
    row.append(top, el("div", "small nm", a ? a.title : ""), bar); return row;
  }));
}
function vsCard(side, a) {
  const card = el("a", "card vs-card"); card.href = "/r/" + a.id; card.dataset.link = "";
  card.append(el("div", "mini-score " + (a.overall_risk || band(a.score || 0)), String(a.score ?? "–")));
  const t = el("div"); t.append(el("div", "side", side), el("div", "nm", nameOf(a)), el("div", "muted small", new Date(a.created * 1000).toLocaleDateString()));
  card.append(t); return card;
}
function renderComparison(c) {
  const r = c.result, versions = r.mode === "versions";
  const la = versions ? "BEFORE" : "A", lb = versions ? "AFTER" : "B";
  document.title = "Compare — TermSense";
  $("c-result").classList.remove("hidden");
  $("c-cards").replaceChildren(vsCard(versions ? "BEFORE (A)" : "A", c.a), vsCard(versions ? "AFTER (B)" : "B", c.b));
  // verdict
  const v = $("c-verdict"); const winner = r.verdict === "a" ? c.a : r.verdict === "b" ? c.b : null;
  const k = r.identical ? "neutral" : versions ? (r.verdict === "a" ? "red" : r.verdict === "b" ? "green" : "neutral") : (winner ? "green" : "neutral");
  const ic = el("div", "sev-ic " + k); ic.append(svg(k === "neutral" ? "neutral" : k));
  const title = r.identical ? "No differences" : versions
    ? (r.verdict === "a" ? "The new version is worse for you" : r.verdict === "b" ? "The new version is better for you" : "Different, but about as fair")
    : (winner ? `${nameOf(winner)} is friendlier` : "About as fair as each other");
  const body = el("div"); body.append(el("h3", null, title), el("p", null, r.summary),
    el("p", "muted small", (versions ? "Mode: versions of the same terms" : "Mode: two different documents") + (r.dropped ? ` · ${r.dropped} unverifiable point(s) removed` : "")));
  v.replaceChildren(ic, body);
  // changes
  const nmA = nameOf(c.a), nmB = nameOf(c.b);
  const groups = [["worse", versions ? "Worse for you" : `Worse in ${nmB}`, "red"], ["better", versions ? "Better for you" : `Better in ${nmB}`, "green"], ["neutral", "Just different", "neutral"]];
  const BADGE = { worse: "Worse", better: "Better", neutral: "Neutral" };
  const out = [diffLegend(versions)];
  groups.forEach(([kind, label, icon]) => {
    const items = r.changes.filter((x) => x.kind === kind); if (!items.length) return;
    const t = el("div", "group-title"); const gi = el("span", "sev-ic sm " + icon); gi.append(svg(icon)); t.append(gi, label, el("span", "n", `· ${items.length}`));
    const ul = el("ul", "points");
    items.forEach((ch) => {
      const li = el("li", "card change " + kind);
      const head = el("div", "change-head"); const ci = el("div", "sev-ic " + icon); ci.append(svg(icon));
      const hd = el("div", "change-main"); hd.append(el("div", "txt", ch.text));
      const meta = el("div", "meta"); meta.append(el("span", "chip", ch.label));
      const ids = [ch.a_id, ch.b_id].filter(Boolean); if (ids.length) meta.append(el("span", "muted small", "Clause " + ids.join(" → ")));
      hd.append(meta);
      head.append(ci, hd, el("span", "kind-badge " + kind, BADGE[kind]));
      const tokens = versions && ch.quote_a && ch.quote_b ? wordDiff(ch.quote_a, ch.quote_b) : null;
      const pane = el("div", "ba");
      pane.append(
        baSide(versions ? "Before" : nmA, ch.a_id, ch.quote_a, c.a.report, tokens, "del", versions ? "Not in the old version" : `Not covered by ${nmA}`),
        baDivider(versions),
        baSide(versions ? "After" : nmB, ch.b_id, ch.quote_b, c.b.report, tokens, "ins", versions ? "Removed from the new version" : `Not covered by ${nmB}`));
      li.append(head, pane); ul.append(li);
    });
    out.push(t, ul);
  });
  $("c-changes").replaceChildren(...out);
  // track changes: side-by-side table, old on the left, new on the right
  const d = r.diff, showDiff = versions && (d.changed.length || d.added.length || d.removed.length);
  $("c-diff").classList.toggle("hidden", !showDiff);
  if (showDiff) {
    $("c-diff-stats").textContent = `${d.changed.length} reworded · ${d.added.length} added · ${d.removed.length} removed · ${d.unchanged} unchanged`;
    const table = el("div", "dt");
    const hdr = el("div", "dt-row dt-head");
    hdr.append(el("div", "dt-cell", `Old version · ${nmA}`), el("div", "dt-cell", `New version · ${nmB}`)); table.append(hdr);
    const row = (status, label, left, right) => {
      const r0 = el("div", "dt-row");
      const strip = el("div", "dt-strip"); strip.append(el("span", "dt-status " + status, label));
      const l = el("div", "dt-cell"), rr = el("div", "dt-cell"); l.append(...left); rr.append(...right);
      r0.append(strip, l, rr); return r0;
    };
    const none = (t) => [el("span", "dt-none", t)];
    d.changed.forEach((x) => table.append(row("changed", `Reworded · ${x.a_id} → ${x.b_id}`,
      renderTokens(x.diff, "del"), renderTokens(x.diff, "ins"))));
    d.added.forEach((x) => table.append(row("added", `Added · ${x.b_id}`, none("Not in the old version"), [el("ins", null, x.text)])));
    d.removed.forEach((x) => table.append(row("removed", `Removed · ${x.a_id}`, [el("del", null, x.text)], none("Removed from the new version"))));
    $("c-diff-body").replaceChildren(table);
  }
}
function diffLegend(versions) {
  const lg = el("div", "diff-legend");
  if (versions) {
    lg.append(el("span", "muted small", "How to read it:"), el("del", null, "removed words"), el("ins", null, "added words"));
  } else {
    lg.append(el("span", "muted small", "Each change shows what A says on the left and what B says on the right."));
  }
  return lg;
}
// word-level diff of two short quotes (LCS); null when too long to be worth it
function wordDiff(a, b) {
  const A = a.split(/\s+/).filter(Boolean), B = b.split(/\s+/).filter(Boolean);
  if (A.length * B.length > 160000) return null;
  const n = A.length, m = B.length, L = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
  const norm = (w) => w.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--)
    L[i][j] = norm(A[i]) === norm(B[j]) ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const out = []; let i = 0, j = 0;
  while (i < n && j < m) {
    if (norm(A[i]) === norm(B[j])) { out.push(["eq", B[j]]); i++; j++; }
    else if (L[i + 1][j] >= L[i][j + 1]) out.push(["del", A[i++]]);
    else out.push(["ins", B[j++]]);
  }
  while (i < n) out.push(["del", A[i++]]);
  while (j < m) out.push(["ins", B[j++]]);
  return out;
}
// show one side of a token diff: "del" side keeps eq+del, "ins" side keeps eq+ins; adjacent marks merge
function renderTokens(tokens, side) {
  const nodes = []; let cur = null;
  tokens.forEach(([op, txt]) => {
    if (op !== "eq" && op !== side) return;
    if (op === side) {
      if (cur) cur.textContent += " " + txt; else { cur = el(side, null, txt); nodes.push(nodes.length ? " " : "", cur); }
    } else { cur = null; nodes.push((nodes.length ? " " : "") + txt); }
  });
  return nodes.filter((x) => x !== "");
}
function baSide(label, cid, quote, report, tokens, side, missing) {
  const col = el("div", "ba-side " + side);
  const top = el("div", "ba-top"); top.append(el("span", "ba-label", label));
  const clause = cid && report ? (report.clauses || []).find((x) => x.id === cid) : null;
  if (cid) top.append(el("span", "ba-cid", cid));
  col.append(top);
  if (!quote) { col.classList.add("empty"); col.append(el("div", "ba-none", missing)); return col; }
  const q = el("blockquote", "ba-quote");
  if (tokens) q.append(...renderTokens(tokens, side)); else q.textContent = quote;
  col.append(q);
  if (clause && clause.text.trim() !== quote.trim()) {
    const det = el("details", "ba-ctx"); const body = el("div", "ba-ctx-body"); body.append(highlighted(clause.text, quote));
    det.append(el("summary", null, "Show full clause"), body);
    col.append(det);
  }
  return col;
}
function baDivider(versions) {
  const d = el("div", "ba-div"); d.setAttribute("aria-hidden", "true");
  const knob = el("span", "ba-knob", versions ? "→" : "vs"); d.append(knob); return d;
}

/* ================================================================ dashboard */
async function openDashboard() {
  show("dashboard");
  let d;
  try { d = await api("/api/insights"); } catch (e) { $("tiles").replaceChildren(el("div", "card empty", e.message)); return; }
  const tile = (label, value, sub) => { const t = el("div", "card tile"); t.append(el("div", "label", label), el("div", "value", value)); if (sub) t.append(el("div", "sub", sub)); return t; };
  const br = d.by_risk || {};
  $("tiles").replaceChildren(
    tile("Documents analysed", String(d.total)),
    tile("Average risk score", d.avg_score == null ? "–" : String(d.avg_score), d.avg_score == null ? "" : `${band(d.avg_score) === "red" ? "risky" : band(d.avg_score) === "yellow" ? "caution" : "friendly"} range`),
    tile("Rated risky", String(br.red || 0), d.total ? `${Math.round(100 * (br.red || 0) / d.total)}% of documents` : ""),
    tile("AI actions today", String(d.usage_today), d.daily_limit ? `of ${d.daily_limit} allowed` : "no daily limit"));
  const empty = !d.total;
  $("d-empty").classList.toggle("hidden", !empty);
  $("d-charts").classList.toggle("hidden", empty);
  document.querySelectorAll("#view-dashboard .grid2")[1].classList.toggle("hidden", empty);
  if (empty) return;
  // documents by risk: segmented bar (one whole, split into parts), legend + counts
  legend("d-mix-legend", ["red", "yellow", "green"].filter((k) => br[k]), RISK_NAME);
  const mix = el("div", "mixbar");
  ["red", "yellow", "green"].forEach((k) => { if (!br[k]) return; const seg = el("i", "sw-" + k); seg.style.flex = String(br[k]);
    attachTip(seg, () => `${RISK_NAME[k]}: ${br[k]} document${br[k] === 1 ? "" : "s"}`); mix.append(seg); });
  const nums = el("div", "mixnums");
  ["red", "yellow", "green"].forEach((k) => { if (br[k]) nums.append(el("span", null, `${RISK_NAME[k]}: ${br[k]}`)); });
  $("d-mix").replaceChildren(mix, nums);
  // most common red flags: single-series horizontal bars, value at the tip
  const reds = d.top_red_topics.filter(([, n]) => n > 0); const max = Math.max(1, ...reds.map(([, n]) => n));
  $("d-red").replaceChildren(...(reds.length ? reds.map(([cat, n]) => {
    const row = el("div", "hrow"), track = el("div", "htrack"), bar = el("div", "hbar"), seg = el("i", "sw-red");
    seg.style.flex = "1"; bar.style.width = `calc(${(n / max) * 100}% - 40px)`; bar.append(seg);
    attachTip(seg, () => `${LABELS[cat] || cat}: ${n} red flag${n === 1 ? "" : "s"}`);
    track.append(bar, el("span", "hval", String(n))); row.append(el("div", "hlabel", LABELS[cat] || cat), track); return row;
  }) : [el("div", "muted small", "No red flags so far.")]));
  $("d-risky").replaceChildren(...d.riskiest.map((it) => historyCard(it)));
  $("d-friendly").replaceChildren(...d.friendliest.map((it) => historyCard(it)));
}

/* ================================================================ account */
async function openAccount() {
  if (!state.health.auth_enabled) {
    show("account");
    document.querySelectorAll("#view-account .acct").forEach((n, i) => n.classList.toggle("hidden", i !== 1));
  } else {
    show("account");
    document.querySelectorAll("#view-account .acct").forEach((n) => n.classList.remove("hidden"));
    const u = state.me;
    $("acct-avatar").textContent = (u.name || u.email || "?")[0].toUpperCase();
    $("acct-name").textContent = u.name || "Your account";
    $("acct-email").textContent = [u.email, u.google && "Google sign-in"].filter(Boolean).join(" · ");
    $("pw-title").textContent = u.has_password ? "Change password" : "Set a password";
    $("pw-current-field").classList.toggle("hidden", !u.has_password);
    try { const ins = await api("/api/insights");
      $("acct-usage").textContent = `${ins.total} documents analysed · ${ins.usage_today} AI actions today` + (ins.daily_limit ? ` (limit ${ins.daily_limit})` : ""); } catch {}
  }
  $("server-url").textContent = location.origin;
  $("token-new").classList.add("hidden"); showError("pw-msg", "");
  loadTokens();
}
async function loadTokens() {
  try {
    const toks = await api("/api/tokens");
    $("tokens").replaceChildren(...toks.map((t) => {
      const r = el("div", "token-row"); r.append(svg("key"));
      const info = el("div", "h-main"); info.append(el("b", null, t.name), el("div", "muted small", `${t.prefix}… · created ${ago(t.created)}` + (t.last_used ? ` · last used ${ago(t.last_used)}` : " · never used")));
      const del = el("button", "btn ghost danger", "Revoke");
      del.onclick = async () => { if (await confirmBox("Revoke this token?", `“${t.name}” will stop working immediately.`, "Revoke")) { await api(`/api/tokens/${t.id}`, { method: "DELETE" }); loadTokens(); } };
      r.append(info, del); return r;
    }));
  } catch (e) { $("tokens").replaceChildren(el("div", "muted small", e.message)); }
}
$("token-form").onsubmit = async (e) => {
  e.preventDefault();
  try {
    const t = await api("/api/tokens", { method: "POST", json: { name: $("token-name").value.trim() || "Browser extension" } });
    $("token-name").value = ""; $("token-value").value = t.token; $("token-new").classList.remove("hidden"); loadTokens();
  } catch (err) { toast(err.message); }
};
$("token-copy").onclick = () => copyText($("token-value").value, "Token copied");
$("logout").onclick = async () => { try { await api("/api/auth/logout", { method: "POST" }); } catch {} state.me = null; setUserChrome(); go("/login"); };
$("pw-form").onsubmit = async (e) => {
  e.preventDefault();
  const msg = $("pw-msg");
  try {
    await api("/api/auth/password", { method: "POST", json: { current: $("pw-current").value, new: $("pw-new").value } });
    msg.className = "notice ok"; msg.textContent = "Password saved."; state.me.has_password = true;
    $("pw-current").value = $("pw-new").value = "";
  } catch (err) { msg.className = "notice error"; msg.textContent = err.message; }
};
$("del-account").onclick = async () => {
  if (!(await confirmBox("Delete your account?", "This permanently deletes your account and everything in it: analyses, questions, comparisons and tokens. It can't be undone.", "Delete account"))) return;
  try { await api("/api/auth/account", { method: "DELETE" }); state.me = null; setUserChrome(); toast("Account deleted"); go("/login"); }
  catch (e) { toast(e.message); }
};

/* ================================================================ boot */
(async function boot() {
  fillIcons();
  try { state.health = await api("/api/health"); } catch { state.health = {}; }
  if (state.health.demo) $("demo").classList.remove("hidden");
  else if (state.health.provider) { $("engine").textContent = `${state.health.provider} · ${state.health.model}`; $("engine").classList.remove("hidden"); }
  try { state.me = (await api("/api/auth/me")).user; } catch { state.me = null; }
  setUserChrome();
  route();
})();
