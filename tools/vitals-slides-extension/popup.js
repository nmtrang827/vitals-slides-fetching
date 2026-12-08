document.addEventListener("DOMContentLoaded", () => {
  const teamIdInput = document.getElementById("team-id");
  const backendUrlInput = document.getElementById("backend-url");
  const chkBackup = document.getElementById("chk-backup");
  const syncBtn = document.getElementById("sync-btn");
  const statusEl = document.getElementById("status");

  // Load saved configuration
  if (chrome?.storage?.local) {
    chrome.storage.local.get(["vitalsTeamId", "vitalsBackendUrl", "vitalsBackupDownload"], (res) => {
      if (res.vitalsTeamId) teamIdInput.value = res.vitalsTeamId;
      if (res.vitalsBackendUrl) backendUrlInput.value = res.vitalsBackendUrl;
      if (res.vitalsBackupDownload !== undefined) chkBackup.checked = res.vitalsBackupDownload;
    });
  }

  syncBtn.addEventListener("click", async () => {
    const teamId = teamIdInput.value.trim() || "CS124H-Team11";
    const backendUrl = (backendUrlInput.value.trim() || "http://localhost:8000").replace(/\/+$/, "");
    const downloadBackup = chkBackup.checked;

    // Persist configuration
    if (chrome?.storage?.local) {
      chrome.storage.local.set({
        vitalsTeamId: teamId,
        vitalsBackendUrl: backendUrl,
        vitalsBackupDownload: downloadBackup,
      });
    }

    syncBtn.disabled = true;
    statusEl.className = "status-box status-info";
    statusEl.innerText = "Connecting to active Google Slides deck...";

    try {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      if (!tab || !tab.url || !/\/presentation\/(u\/\d+\/)?d\//.test(tab.url)) {
        statusEl.className = "status-box status-error";
        statusEl.innerText = "Please navigate to your Google Slides presentation tab and click again.";
        syncBtn.disabled = false;
        return;
      }

      statusEl.innerText = "Extracting revisions and uploading to backend...";

      // Token captured by background.js when version history was opened in this tab
      const key = `rev_${tab.id}`;
      const captured = (await chrome.storage.session.get(key))[key] || null;

      // Inject configuration into window before executing content script
      await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        func: (cfg) => {
          window.__VITALS_SYNC_CONFIG__ = cfg;
        },
        args: [{ teamId, backendUrl, downloadBackup, captured }],
      });

      const results = await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        files: ["content.js"],
      });

      const res = results?.[0]?.result;
      if (res && res.success) {
        statusEl.className = "status-box status-success";
        let msg = `Extracted ${res.revisionCount} revisions (${res.changelogLength} changelog events)!`;
        if (res.uploaded) {
          msg += " Synced to team dashboard!";
        }
        if (res.downloaded) {
          msg += " Backup file downloaded.";
        }
        statusEl.innerText = msg;
      } else if (res && res.error) {
        statusEl.className = "status-box status-error";
        statusEl.innerText = `Error: ${res.error}`;
      } else {
        statusEl.className = "status-box status-success";
        statusEl.innerText = "Sync complete! Check your team dashboard.";
      }
    } catch (err) {
      statusEl.className = "status-box status-error";
      statusEl.innerText = `Execution failed: ${err.message}`;
    } finally {
      syncBtn.disabled = false;
    }
  });
});
