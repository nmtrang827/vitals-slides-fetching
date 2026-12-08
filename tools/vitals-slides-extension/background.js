// Captures the token Google Slides sends with its own version-history requests
// (revisions/tiles, revisions/load). Slides only accepts that token, and the page's
// performance buffer fills up too quickly to find it there reliably.
chrome.webRequest.onBeforeRequest.addListener(
  (details) => {
    if (details.tabId < 0 || !details.url.includes("/revisions/")) return;
    try {
      const url = new URL(details.url);
      const token = url.searchParams.get("token");
      if (!token) return;
      chrome.storage.session.set({
        [`rev_${details.tabId}`]: {
          token,
          prefix: details.url.split("/revisions/")[0],
          authuser: url.searchParams.get("authuser"),
          capturedAt: Date.now(),
        },
      });
    } catch (_) {}
  },
  { urls: ["https://docs.google.com/presentation/*"] }
);
