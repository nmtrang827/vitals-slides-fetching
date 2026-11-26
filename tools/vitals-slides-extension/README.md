# VITALS Slides Sync (Chrome / Edge Extension)

A lightweight Manifest V3 browser extension that extracts Google Slides revision history and detailed changelog events in **1 click** from an active Google Slides tab and uploads them directly to the VITALS ingestion API (with automatic local JSON backup if the server is offline).

---

## Quick Setup

1. Open Chrome or Edge and navigate to `chrome://extensions`.
2. Enable **Developer mode** (top-right toggle).
3. Click **Load unpacked**.
4. Select the `tools/vitals-slides-extension` directory from this repository.

---

## How to Use

1. Start the local ingestion server (optional—if omitted, the extension downloads a backup JSON file instead):
   ```bash
   python scripts/pipeline/dev_server.py
   ```
2. Open your target Google Slides presentation in Chrome (you must have edit access).
   - *Tip*: If the deck was just opened and extraction reports missing session tokens, open **File → Version history → See version history** once so Google initializes the revision token.
3. Click the **VITALS Slide Sync** extension icon in the toolbar.
4. Configure the popup options:
   - **Team ID**: Team identifier used for caching/lookup (default: `CS124H-Team11`).
   - **Backend Ingestion API**: Server base URL (default: `http://localhost:8000`).
   - **Also download local backup JSON file**: Check to always save a local `slides-changelog-<docId>.json` copy in addition to uploading.
5. Click **⚡ Sync Active Deck**.
   - The extension discovers session tokens, fetches revisions in 500-revision batches, and `POST`s the payload to `<backendUrl>/api/slides/upload-changelog`.
   - If the backend is unreachable, it automatically falls back to downloading `slides-changelog-<docId>.json` to your `Downloads/` folder.

---

## Alternative Zero-Install: 1-Click Bookmarklet

If you cannot load an unpacked extension, save the snippet below as a browser bookmark (e.g., named **Sync Slides to VITALS**) and click it while viewing a Google Slides presentation to download `slides-changelog-<docId>.json`:

```javascript
javascript:(async()=>{const m=location.pathname.match(/\/presentation\/d\/([a-zA-Z0-9_-]+)/);if(!m)return alert('Please open a Google Slides deck first!');const id=m[1];const toast=document.createElement('div');toast.style='position:fixed;top:20px;right:20px;z-index:999999;background:#1e293b;color:#fff;padding:12px 18px;border-radius:8px;font-family:sans-serif;font-size:13px;box-shadow:0 4px 12px rgba(0,0,0,0.3);border-left:4px solid #f59e0b;';toast.innerHTML='📊 <strong>VITALS:</strong> Extracting slide edit history...';document.body.appendChild(toast);try{const pfx=`${location.origin}/presentation/d/${id}`;const tokens=new Set();performance.getEntriesByType('resource').map(e=>e.name).filter(u=>u.includes(`/presentation/d/${id}/revisions/`)).forEach(u=>{const t=new URL(u).searchParams.get('token');if(t)tokens.add(t);});const flag=window._docs_flag_initialData;if(flag?.info_params?.token)tokens.add(String(flag.info_params.token));const candidates=[...tokens].slice(0,12).concat([null]);const read=async(url)=>{const res=await fetch(url,{credentials:'same-origin'});let text=await res.text();if(text.startsWith(")]}'"))text=text.slice(4);return JSON.parse(text);};let tiles=null,token=null;for(const t of candidates){try{const url=`${pfx}/revisions/tiles?id=${id}&start=1&showDetailedRevisions=true${t?`&token=${t}`:''}`;tiles=await read(url);token=t;break;}catch(e){}}if(!tiles)throw new Error('Could not load version history. Please open File → Version history once first.');const latest=tiles.tileInfo?.[tiles.tileInfo.length-1]?.end||1;const changelog=[];const CHUNK=500;for(let s=1;s<=latest;s+=CHUNK){const end=Math.min(s+CHUNK-1,latest);toast.innerHTML=`📊 <strong>VITALS:</strong> Fetching revisions ${s}–${end} of ${latest}...`;const url=`${pfx}/revisions/load?id=${id}&start=${s}&end=${end}${token?`&token=${token}`:''}`;const res=await read(url);changelog.push(...(res.changelog||[]));}const payload={summary:{docId:id,latestRevision:latest,extractedAt:new Date().toISOString()},tiles,changelog};const blob=new Blob([JSON.stringify(payload,null,2)],{type:'application/json'});const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download=`slides-changelog-${id}.json`;a.click();toast.style.borderLeftColor='#10b981';toast.innerHTML='✅ <strong>VITALS:</strong> Slides history downloaded!';setTimeout(()=>toast.remove(),4000);}catch(err){toast.style.borderLeftColor='#ef4444';toast.innerHTML=`❌ <strong>VITALS Error:</strong> ${err.message}`;setTimeout(()=>toast.remove(),6000);}})();
```
