const status = document.getElementById("status");
const go = document.getElementById("go");

function setStatus(msg, isError = false) {
  status.textContent = msg;
  status.className = isError ? "err" : "";
}

termsenseFetch("/api/health")
  .then((r) => r.json())
  .then(async (h) => {
    const { server, token } = await termsenseConfig();
    if (h.auth_enabled && !token) { setStatus("Add an API token in the extension options first.", true); go.disabled = true; return; }
    setStatus((h.demo ? "Connected (demo mode)" : "Connected") + (server === TERMSENSE_DEFAULT ? " to the desktop app" : ` to ${new URL(server).host}`));
  })
  .catch(() => { setStatus("Can't reach TermSense. Start the app, or check the server in options.", true); go.disabled = true; });
document.getElementById("opts").onclick = (e) => { e.preventDefault(); chrome.runtime.openOptionsPage(); };

go.onclick = async () => {
  go.disabled = true;
  setStatus("Reading page...");
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    const [{ result }] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: termsenseExtractPage });
    if (!result || result.text.trim().length < 200) throw new Error("Not enough text on this page.");
    setStatus("Sending to TermSense...");
    await termsenseSubmit(result.text, result.title || result.url, "browser: " + result.url);
    window.close();
  } catch (e) {
    setStatus(e.message, true);
    go.disabled = false;
  }
};
