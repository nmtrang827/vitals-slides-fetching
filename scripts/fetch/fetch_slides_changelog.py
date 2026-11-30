"""Fetch a Google Slides deck's internal edit changelog with headless Chrome.

This is the automated version of spikes/slides-history-spike/fetch_changelog.js.
It works the same way the VITALS Google Docs browser path does
(teamio-backend/api/google_docs_processor.py: get_edit_history_via_browser):
open the file in a Chrome profile that is signed into Google, then call the
internal revisions/tiles and revisions/load endpoints from inside the page.

Slides only accepts the token the page itself sends to revisions/*, which the
page requests when version history is opened. So the script opens version
history (Ctrl+Alt+Shift+H), captures that token from the network, and uses it.

One-time setup: sign the Chrome profile into a Google account that has EDIT
access to the decks (a browser window opens; close it when you are signed in):

    python scripts/fetch/fetch_slides_changelog.py --login

Fetch a deck:

    python scripts/fetch/fetch_slides_changelog.py "https://docs.google.com/presentation/d/<id>/edit"

The output JSON has the same shape as fetch_changelog.js output, so it can be
decoded with spikes/slides-history-spike/decode_changelog.py. It contains real
names and deck text: the default output folder is gitignored.

Environment variables (same names as the VITALS backend):
    CHROME_USER_DATA_DIR    Chrome profile folder (default: .chrome-profile)
    CHROME_EXECUTABLE_PATH  Chrome/Chromium binary (auto-detected if unset)
    HEADLESS                "false" to watch the browser (default: headless)
"""

import argparse
import asyncio
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

from pyppeteer import launch

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_OUTPUT_DIR = ROOT_DIR / "spikes" / "slides-history-spike" / "data"

USER_DATA_DIR = os.getenv("CHROME_USER_DATA_DIR", str(ROOT_DIR / ".chrome-profile"))
HEADLESS = os.getenv("HEADLESS", "new").lower() not in ("false", "0", "no")
NAV_TIMEOUT_MS = 120_000
TOKEN_WAIT_SECONDS = 30
CHUNK_SIZE = 500

DECK_ID_PATTERN = re.compile(r"/presentation/d/([a-zA-Z0-9_-]+)")

# Runs in the page. Same-origin fetch, so Google's sign-in cookies are sent.
READ_JSON_JS = """
async (url) => {
  const res = await fetch(url, { credentials: 'same-origin' });
  let body = await res.text();
  if (body.startsWith(")]}'")) body = body.slice(4);
  if (!res.ok) return { error: `HTTP ${res.status}`, preview: body.slice(0, 200) };
  try { return { data: JSON.parse(body) }; }
  catch (e) { return { error: 'not JSON', preview: body.slice(0, 200) }; }
}
"""

# Fallback token sources, same places fetch_changelog.js and the Docs path look.
PAGE_TOKENS_JS = """
() => {
  const tokens = new Set();
  const flag = window._docs_flag_initialData;
  if (flag && flag.info_params && flag.info_params.token) tokens.add(String(flag.info_params.token));
  const scan = (text) => {
    for (const m of String(text || '').matchAll(/["'?&]token["']?\\s*[:=]\\s*["']?([A-Za-z0-9._~%-]{8,})/g)) {
      try { tokens.add(decodeURIComponent(m[1])); } catch (e) {}
    }
  };
  if (flag) scan(JSON.stringify(flag));
  [...document.querySelectorAll('script')].slice(0, 80).forEach((s) => scan(s.textContent));
  return [...tokens].slice(0, 12);
}
"""


class FetchError(RuntimeError):
    pass


def _log(message: str):
    print(f"[fetch_slides_changelog] {message}", flush=True)


def extract_deck_id(target: str) -> str:
    match = DECK_ID_PATTERN.search(target)
    if match:
        return match.group(1)
    if re.fullmatch(r"[a-zA-Z0-9_-]{20,}", target):
        return target
    raise FetchError(f"Not a Google Slides URL or deck ID: {target}")


def _chrome_executable_path() -> Optional[str]:
    path = os.getenv("CHROME_EXECUTABLE_PATH", "").strip()
    if path and os.path.isfile(path):
        return path
    candidates: List[str] = []
    if sys.platform.startswith("win"):
        for base in (os.environ.get("LOCALAPPDATA", ""),
                     os.environ.get("ProgramFiles", r"C:\Program Files"),
                     os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")):
            candidates += [os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"),
                           os.path.join(base, "Chromium", "Application", "chrome.exe")]
    elif sys.platform == "darwin":
        candidates += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                       "/Applications/Chromium.app/Contents/MacOS/Chromium"]
    else:
        candidates += ["/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome"]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            return candidate
    return None  # pyppeteer falls back to its own downloaded Chromium


async def create_browser(headless: bool):
    args = [
        "--no-sandbox",
        "--disable-setuid-sandbox",
        "--disable-dev-shm-usage",
        "--no-first-run",
        "--disable-gpu",
        f"--user-data-dir={USER_DATA_DIR}",
    ]
    options: Dict[str, Any] = dict(
        headless=headless,
        args=args,
        # Without this flag Google sign-in is less likely to refuse the browser.
        ignoreDefaultArgs=["--enable-automation"],
        # We close the browser ourselves; pyppeteer's exit hook errors after asyncio.run ends.
        autoClose=False,
        handleSIGINT=False,
        handleSIGTERM=False,
        handleSIGHUP=False,
    )
    executable = _chrome_executable_path()
    if executable:
        options["executablePath"] = executable
    return await launch(**options)


async def login():
    """Open a visible browser so a person can sign the profile into Google."""
    _log(f"Opening Chrome with profile {USER_DATA_DIR}")
    _log("Sign into the Google account that has edit access to the decks, then close the window.")
    browser = await create_browser(headless=False)
    page = (await browser.pages())[0]
    await page.goto("https://accounts.google.com/", timeout=NAV_TIMEOUT_MS)
    while True:
        try:
            if not await browser.pages():
                break
        except Exception:
            break
        await asyncio.sleep(1)
    try:
        await browser.close()
    except Exception:
        pass
    _log("Profile saved.")


async def _read_json(page, url: str) -> Dict[str, Any]:
    return await page.evaluate(READ_JSON_JS, url)


def _endpoint(deck_id: str, path: str, params: Dict[str, str], token: Optional[str]) -> str:
    query = dict(params)
    if token:
        query["token"] = token
    qs = "&".join(f"{k}={v}" for k, v in query.items())
    return f"https://docs.google.com/presentation/d/{deck_id}/{path}?{qs}"


async def _open_version_history(page):
    """Ctrl+Alt+Shift+H opens version history in Slides, as in Docs."""
    for key in ("Control", "Alt", "Shift"):
        await page.keyboard.down(key)
    await page.keyboard.press("KeyH")
    for key in ("Shift", "Alt", "Control"):
        await page.keyboard.up(key)


def _unmapped_authors(changelog: List[Any], user_map: Dict[str, Any]) -> List[str]:
    authors = {entry[2] for entry in changelog if isinstance(entry, list) and len(entry) > 2}
    return sorted(str(a) for a in authors if a not in user_map)


def _quiet_detach_errors(loop, context):
    """Chrome closes helper targets (iframes, workers) on its own; pyppeteer then
    logs a harmless 'Target.detachFromTarget: No session' error. Hide only that."""
    exc = context.get("exception")
    if exc is not None and "detachFromTarget" in str(exc):
        return
    loop.default_exception_handler(context)


async def fetch_changelog(target: str) -> Dict[str, Any]:
    asyncio.get_running_loop().set_exception_handler(_quiet_detach_errors)
    deck_id = extract_deck_id(target)
    url = f"https://docs.google.com/presentation/d/{deck_id}/edit"
    started = time.monotonic()

    browser = await create_browser(headless=HEADLESS)
    try:
        page = await browser.newPage()
        await page.setViewport({"width": 1280, "height": 800})

        # Capture the token from the page's own revisions/* requests.
        network_tokens: List[str] = []

        def on_request(request):
            req_url = request.url
            if f"/presentation/d/{deck_id}/revisions/" not in req_url:
                return
            token = (parse_qs(urlparse(req_url).query).get("token") or [None])[0]
            if token and token not in network_tokens:
                network_tokens.append(token)

        page.on("request", on_request)

        _log(f"Opening deck {deck_id}")
        # Not "networkidle": Slides keeps a live collaboration connection open, so the
        # network never goes quiet. Wait for the HTML, then for the editor data below.
        await page.goto(url, waitUntil="domcontentloaded", timeout=NAV_TIMEOUT_MS)

        if "accounts.google.com" in page.url or "ServiceLogin" in page.url:
            raise FetchError("Chrome profile is not signed into Google. Run with --login first.")

        for _ in range(30):
            if await page.evaluate("() => !!window._docs_flag_initialData"):
                break
            await asyncio.sleep(1)
        else:
            raise FetchError("Slides editor did not load (no _docs_flag_initialData). "
                             "Check that this account can open the deck.")

        deck_title = re.sub(r"\s+-\s+Google Slides$", "", (await page.title()) or "").strip() or None

        await asyncio.sleep(3)  # let the editor UI finish wiring up keyboard shortcuts
        for attempt in (1, 2):
            _log(f"Opening version history to get the revisions token (attempt {attempt})")
            await page.mouse.click(640, 400)  # focus the editor so the shortcut is handled
            await _open_version_history(page)
            for _ in range(TOKEN_WAIT_SECONDS // 2):
                if network_tokens:
                    break
                await asyncio.sleep(1)
            if network_tokens:
                break
        if network_tokens:
            _log("Captured revisions token from the page")
        else:
            _log("No revisions request seen; trying tokens from page data")

        candidates: List[Optional[str]] = list(network_tokens)
        for token in await page.evaluate(PAGE_TOKENS_JS):
            if token not in candidates:
                candidates.append(token)
        candidates.append(None)

        # 1. Tiles: revision ranges and the user map.
        tiles, token, tile_attempts = None, None, []
        for candidate in candidates:
            result = await _read_json(page, _endpoint(
                deck_id, "revisions/tiles",
                {"id": deck_id, "start": "1", "showDetailedRevisions": "true"}, candidate))
            tile_attempts.append({
                "token": f"{candidate[:6]}..." if candidate else "(none)",
                "error": result.get("error"),
                "preview": result.get("preview"),
            })
            if not result.get("error"):
                tiles, token = result["data"], candidate
                break
        if tiles is None:
            raise FetchError("revisions/tiles failed for every token. Does this account have EDIT access? "
                             f"Attempts: {json.dumps(tile_attempts)}")

        tile_info = tiles.get("tileInfo") or []
        latest = tile_info[-1].get("end") if tile_info else None
        _log(f"Tiles ok: {len(tile_info)} tiles, latest revision {latest}, "
             f"{len(tiles.get('userMap') or {})} users")

        # 2. Changelog, in chunks so each response stays a manageable size.
        changelog: List[Any] = []
        load_errors: List[Dict[str, Any]] = []
        if latest:
            for start in range(1, latest + 1, CHUNK_SIZE):
                end = min(start + CHUNK_SIZE - 1, latest)
                result = await _read_json(page, _endpoint(
                    deck_id, "revisions/load",
                    {"id": deck_id, "start": str(start), "end": str(end)}, token))
                if result.get("error"):
                    load_errors.append({"start": start, "end": end, **result})
                    _log(f"Revisions {start}-{end}: {result['error']}")
                    continue
                entries = (result.get("data") or {}).get("changelog") or []
                changelog.extend(entries)
                _log(f"Revisions {start}-{end}: {len(entries)} entries")

        # 3. The tiles userMap is sometimes incomplete (seen: 11 of 14 editors on one
        #    run, all 14 on the next). Re-request tiles and merge until every author
        #    in the changelog has a name.
        user_map = dict(tiles.get("userMap") or {})
        missing = _unmapped_authors(changelog, user_map)
        for attempt in range(1, 4):
            if not missing:
                break
            _log(f"{len(missing)} authors have no name yet; re-requesting user list (attempt {attempt})")
            await asyncio.sleep(2)
            result = await _read_json(page, _endpoint(
                deck_id, "revisions/tiles",
                {"id": deck_id, "start": "1", "showDetailedRevisions": "true"}, token))
            if not result.get("error"):
                for uid, info in ((result["data"] or {}).get("userMap") or {}).items():
                    user_map.setdefault(uid, info)
            missing = _unmapped_authors(changelog, user_map)
        tiles["userMap"] = user_map
        if missing:
            _log(f"WARNING: {len(missing)} authors still have no name; they will show as IDs")
    finally:
        try:
            await browser.close()
        except Exception:
            pass

    by_author: Dict[str, int] = {}
    for entry in changelog:
        author = entry[2] if isinstance(entry, list) and len(entry) > 2 else None
        name = (user_map.get(author) or {}).get("name") or str(author)
        by_author[name] = by_author.get(name, 0) + 1

    first = changelog[0] if changelog else None
    last = changelog[-1] if changelog else None

    def iso(ms):
        return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat().replace("+00:00", "Z")

    summary = {
        "docId": deck_id,
        "title": deck_title,
        "url": url,
        "source": "fetch_slides_changelog.py",
        "extractedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "tokenSource": "network" if token and token in network_tokens else ("page_data" if token else "none"),
        "tiles": len(tile_info),
        "latestRevision": latest,
        "changelogEntries": len(changelog),
        "loadErrors": load_errors,
        "timeRange": [iso(first[1]), iso(last[1])] if first and last else None,
        "entriesByAuthor": by_author,
        "unmappedAuthors": len(missing),
        "durationSeconds": round(time.monotonic() - started, 1),
    }
    return {"summary": summary, "tileAttempts": tile_attempts, "tiles": tiles, "changelog": changelog}


def main():
    parser = argparse.ArgumentParser(description="Fetch a Google Slides deck's edit changelog with headless Chrome.")
    parser.add_argument("target", nargs="?", help="Google Slides URL or deck ID")
    parser.add_argument("--login", action="store_true", help="Open a visible browser to sign the profile into Google")
    parser.add_argument("--out", help="Output JSON path (default: spikes/slides-history-spike/data/slides-changelog-<id>.json)")
    args = parser.parse_args()

    if sys.platform.startswith("win"):
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

    if args.login:
        asyncio.run(login())
        return
    if not args.target:
        parser.error("give a Google Slides URL or deck ID, or use --login")

    try:
        result = asyncio.run(fetch_changelog(args.target))
    except FetchError as exc:
        _log(f"ERROR: {exc}")
        sys.exit(1)

    deck_id = result["summary"]["docId"]
    out_path = Path(args.out) if args.out else DEFAULT_OUTPUT_DIR / f"slides-changelog-{deck_id}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)

    summary = result["summary"]
    _log(f"Saved {summary['changelogEntries']} entries to {out_path}")
    if summary["loadErrors"]:
        _log(f"WARNING: {len(summary['loadErrors'])} revision chunks failed; see summary.loadErrors")
        sys.exit(2)


if __name__ == "__main__":
    main()
