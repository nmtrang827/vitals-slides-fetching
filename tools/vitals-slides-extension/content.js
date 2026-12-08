(async () => {
  const cfg = window.__VITALS_SYNC_CONFIG__ || {
    teamId: "CS124H-Team11",
    backendUrl: "http://localhost:8000",
    downloadBackup: false,
  };

  const match = location.pathname.match(/\/presentation\/(?:u\/\d+\/)?d\/([a-zA-Z0-9_-]+)/);
  if (!match) {
    return { success: false, error: "Not a valid Google Slides URL." };
  }
  const docId = match[1];

  // Helper for floating progress toast
  let toast = document.getElementById("vitals-slides-toast");
  if (!toast) {
    toast = document.createElement("div");
    toast.id = "vitals-slides-toast";
    toast.style = [
      "position: fixed",
      "top: 24px",
      "right: 24px",
      "z-index: 2147483647",
      "background: #0f172a",
      "color: #f8fafc",
      "padding: 12px 18px",
      "border-radius: 8px",
      "font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif",
      "font-size: 13px",
      "box-shadow: 0 10px 25px -5px rgba(0, 0, 0, 0.4)",
      "border-left: 4px solid #f59e0b",
      "display: flex",
      "align-items: center",
      "gap: 10px",
      "max-width: 400px",
      "transition: all 0.2s ease"
    ].join(";");
    document.body.appendChild(toast);
  }

  const updateToast = (msg, color = "#f59e0b") => {
    toast.style.borderLeftColor = color;
    toast.innerHTML = `<span>📊</span><div><strong style="color:#f59e0b;">VITALS Slide Sync</strong><div style="font-size:11px;color:#cbd5e1;margin-top:2px;">${msg}</div></div>`;
  };

  updateToast("Discovering revision history session tokens...");

  try {
    const origin = location.origin;
    const captured = cfg.captured && cfg.captured.prefix && cfg.captured.prefix.includes(docId) ? cfg.captured : null;
    // Use the exact path Slides itself called (keeps /u/N/ for multi-account sessions)
    const pfx = captured ? captured.prefix : `${origin}/presentation/d/${docId}`;
    const authParam = captured && captured.authuser ? `&authuser=${captured.authuser}` : "";

    // Collect candidate session tokens; the network-captured one is tried first
    const tokens = new Set();
    if (captured && captured.token) tokens.add(captured.token);
    try {
      performance
        .getEntriesByType("resource")
        .map((e) => e.name)
        .filter((u) => u.includes(`/presentation/d/${docId}/revisions/`))
        .forEach((u) => {
          const t = new URL(u).searchParams.get("token");
          if (t) tokens.add(t);
        });
    } catch (_) {}

    try {
      const flag = window._docs_flag_initialData;
      if (flag && flag.info_params && flag.info_params.token) {
        tokens.add(String(flag.info_params.token));
      }
    } catch (_) {}

    const candidates = [...tokens].slice(0, 10).concat([null]);

    // Google XSSI stripped fetcher
    const read = async (url) => {
      const res = await fetch(url, { credentials: "same-origin" });
      if (!res.ok) throw new Error(`HTTP ${res.status} from ${url}`);
      let text = await res.text();
      if (text.startsWith(")]}'\n") || text.startsWith(")]}'")) {
        text = text.replace(/^\)\]\}'\n?/, "");
      }
      return JSON.parse(text);
    };

    let tiles = null;
    let validToken = null;

    updateToast("Connecting to Google Slides revision tiles...");
    for (const t of candidates) {
      try {
        const url = `${pfx}/revisions/tiles?id=${docId}&start=1&showDetailedRevisions=true${authParam}${
          t ? `&token=${t}` : ""
        }`;
        tiles = await read(url);
        validToken = t;
        break;
      } catch (err) {
        // try next candidate
      }
    }

    if (!tiles || !tiles.tileInfo) {
      throw new Error(
        "Could not access revision tiles. Open File → Version history → See version history in this tab (after the extension is loaded), then click Sync again."
      );
    }

    const latest = tiles.tileInfo[tiles.tileInfo.length - 1]?.end || 1;
    updateToast(`Found ${latest} revisions. Extracting changelog stream...`);

    const changelog = [];
    const CHUNK_SIZE = 500;

    for (let start = 1; start <= latest; start += CHUNK_SIZE) {
      const end = Math.min(start + CHUNK_SIZE - 1, latest);
      updateToast(`Fetching revisions ${start}–${end} of ${latest}...`);
      const url = `${pfx}/revisions/load?id=${docId}&start=${start}&end=${end}${authParam}${
        validToken ? `&token=${validToken}` : ""
      }`;
      const res = await read(url);
      if (res && res.changelog) {
        changelog.push(...res.changelog);
      }
    }

    const presentationTitle =
      document.title.replace(/ - Google Slides$/, "").trim() || "Google Slides Deck";

    const payload = {
      summary: {
        docId,
        title: presentationTitle,
        totalRevisions: latest,
        extractedAt: new Date().toISOString(),
        userSession: validToken ? "token-authenticated" : "direct-authenticated",
      },
      tiles,
      changelog,
    };

    let uploaded = false;
    let downloaded = false;

    // Direct HTTP POST to Backend API
    updateToast(`Uploading changelog to backend (${cfg.backendUrl})...`);
    try {
      const uploadUrl = `${cfg.backendUrl}/api/slides/upload-changelog`;
      const postRes = await fetch(uploadUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          team_id: cfg.teamId,
          doc_id: docId,
          payload,
        }),
      });

      if (!postRes.ok) {
        const errJson = await postRes.json().catch(() => ({}));
        throw new Error(errJson.detail || `Server returned HTTP ${postRes.status}`);
      }

      const postData = await postRes.json();
      uploaded = true;
      updateToast(
        `✅ Synced to VITALS backend! Processed ${postData.total_sessions || latest} activity items.`,
        "#10b981"
      );
    } catch (uploadErr) {
      console.warn("Backend upload failed, falling back to local file download:", uploadErr);
      updateToast(
        `⚠️ Backend unavailable (${uploadErr.message}). Saving backup JSON file...`,
        "#f59e0b"
      );
      // Trigger automatic backup download because upload failed
      const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
      const dlUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = dlUrl;
      a.download = `slides-changelog-${docId}.json`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(dlUrl);
      downloaded = true;
    }

    // If student explicitly requested a backup download as well
    if (cfg.downloadBackup && !downloaded) {
      const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
      const dlUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = dlUrl;
      a.download = `slides-changelog-${docId}.json`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(dlUrl);
      downloaded = true;
    }

    setTimeout(() => {
      if (toast && toast.parentNode) toast.parentNode.removeChild(toast);
    }, 5000);

    return {
      success: true,
      uploaded,
      downloaded,
      revisionCount: latest,
      changelogLength: changelog.length,
    };
  } catch (err) {
    updateToast(`Extraction failed: ${err.message}`, "#ef4444");
    setTimeout(() => {
      if (toast && toast.parentNode) toast.parentNode.removeChild(toast);
    }, 7000);
    return { success: false, error: err.message };
  }
})();
