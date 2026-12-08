importScripts("common.js");

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({ id: "termsense-selection", title: "Explain selected terms with TermSense", contexts: ["selection"] });
  chrome.contextMenus.create({ id: "termsense-page", title: "Explain this page with TermSense", contexts: ["page"] });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  try {
    if (info.menuItemId === "termsense-selection") {
      // info.selectionText is flattened; re-read the selection to keep line breaks.
      const [{ result }] = await chrome.scripting.executeScript({
        target: { tabId: tab.id }, func: () => String(window.getSelection()),
      });
      await termsenseSubmit(result || info.selectionText, tab.title, "browser selection: " + tab.url);
    } else {
      const [{ result }] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: termsenseExtractPage });
      await termsenseSubmit(result.text, result.title, "browser: " + result.url);
    }
  } catch (e) {
    console.error("TermSense:", e);
  }
});
