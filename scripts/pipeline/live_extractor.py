"""Live Google Slides Extractor for Official Google APIs.

Allows the local dashboard backend to accept any Google Slides URL or
presentation ID, fetch live metadata/activity/revisions using OAuth
credentials, normalize events through the integration pipeline, and cache
dashboard-ready reflections.
"""

from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Optional

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from .analytics_engine import AnalyticsEngine
from .identity_resolver import IdentityResolver
from .normalize_events import EventNormalizer, normalize_iso_timestamp
from .slide_indexer import SlideIndexer

try:
    from scripts.fetch.fetch_slides import authenticate
except ImportError:
    from ..fetch.fetch_slides import authenticate


_SLIDES_URL_RE = re.compile(r"/presentation/d/([a-zA-Z0-9_-]{10,})")
_BARE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{10,}$")


def parse_presentation_id(url_or_id: str) -> str:
    """Extracts a Google Slides presentation ID from a URL or bare ID string."""
    raw = (url_or_id or "").strip()
    if not raw:
        raise ValueError("Please enter a Google Slides URL or Presentation ID.")
    match = _SLIDES_URL_RE.search(raw)
    if match:
        return match.group(1)
    if _BARE_ID_RE.match(raw):
        return raw
    raise ValueError(
        "Invalid Google Slides URL or Presentation ID. Expected a URL like "
        "https://docs.google.com/presentation/d/<ID>/edit or a bare presentation ID."
    )


def _parse_utc_seconds(iso_str: Optional[str]) -> Optional[float]:
    norm = normalize_iso_timestamp(iso_str)
    if not norm:
        return None
    try:
        return datetime.fromisoformat(norm.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _build_timestamp_actor_profiles(
    activities: List[Dict[str, Any]],
    revisions: List[Dict[str, Any]],
    directory_service: Any = None,
) -> List[Dict[str, Any]]:
    """Best-effort resolution of Activity API people/{id} actors to display names."""
    person_ids = set()
    activity_times: List[tuple] = []

    for act in activities:
        ts = act.get("timestamp") or (act.get("timeRange") or {}).get("endTime") or (act.get("timeRange") or {}).get("startTime")
        sec = _parse_utc_seconds(ts)
        for actor in act.get("actors", []):
            pid = ((actor.get("user") or {}).get("knownUser") or {}).get("personName")
            if pid:
                person_ids.add(pid)
                if sec is not None:
                    activity_times.append((pid, sec))

    resolved_map: Dict[str, Dict[str, Any]] = {}

    # 1. Try Directory API if available
    if directory_service is not None:
        for pid in sorted(person_ids):
            user_key = pid.split("/")[-1]
            try:
                user = directory_service.users().get(
                    userKey=user_key,
                    viewType="domain_public",
                    projection="basic",
                ).execute()
                full_name = (user.get("name") or {}).get("fullName")
                if isinstance(full_name, str) and full_name.strip():
                    resolved_map[pid] = {
                        "person_resource": pid,
                        "display_name": full_name,
                        "status": "resolved",
                    }
            except Exception:
                continue

    # 2. Match unresolved people/{id} against Drive Revisions by timestamp proximity (<= 15s)
    rev_times: List[tuple] = []
    for rev in revisions:
        user = rev.get("lastModifyingUser") or {}
        name = user.get("displayName")
        sec = _parse_utc_seconds(rev.get("modifiedTime"))
        if name and sec is not None:
            rev_times.append((name, sec))

    for pid, a_sec in activity_times:
        if pid in resolved_map:
            continue
        best_name = None
        best_diff = 15.0
        for name, r_sec in rev_times:
            diff = abs(a_sec - r_sec)
            if diff <= best_diff:
                best_diff = diff
                best_name = name
        if best_name:
            resolved_map[pid] = {
                "person_resource": pid,
                "display_name": best_name,
                "status": "resolved",
            }

    return list(resolved_map.values())


def extract_official_slides_data(
    presentation_url_or_id: str,
    team_id: str,
    cache_dir: Path,
) -> Dict[str, Any]:
    """Fetches Slides, Drive Activity, Revisions, and Permissions via Google APIs."""
    doc_id = parse_presentation_id(presentation_url_or_id)
    clean_team = (team_id or "").strip() or doc_id

    credentials = authenticate()
    slides_service = build("slides", "v1", credentials=credentials, cache_discovery=False)
    activity_service = build("driveactivity", "v2", credentials=credentials, cache_discovery=False)
    drive_service = build("drive", "v3", credentials=credentials, cache_discovery=False)
    try:
        directory_service = build("admin", "directory_v1", credentials=credentials, cache_discovery=False)
    except Exception:
        directory_service = None

    # 1. Presentation metadata (Slides API v1)
    presentation = slides_service.presentations().get(presentationId=doc_id).execute()

    # Cache per-doc presentation metadata so optional changelog uploads also get exact slide indexing
    pres_doc_cache = cache_dir / f"presentation_raw_{doc_id}.json"
    with pres_doc_cache.open("w", encoding="utf-8") as f:
        json.dump(presentation, f, indent=2, ensure_ascii=False)

    # 2. Drive Activity API v2
    all_activities: List[Dict[str, Any]] = []
    page_token: Optional[str] = None
    while True:
        body: Dict[str, Any] = {
            "itemName": f"items/{doc_id}",
            "pageSize": 100,
            "consolidationStrategy": {"none": {}},
        }
        if page_token:
            body["pageToken"] = page_token
        resp = activity_service.activity().query(body=body).execute()
        all_activities.extend(resp.get("activities", []))
        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    # 3. Drive Revisions API v3 (best-effort; viewers may lack revision access)
    all_revisions: List[Dict[str, Any]] = []
    try:
        rev_token: Optional[str] = None
        while True:
            rev_resp = drive_service.revisions().list(
                fileId=doc_id,
                pageSize=1000,
                fields="nextPageToken,revisions(id,modifiedTime,lastModifyingUser(displayName,emailAddress,permissionId))",
                pageToken=rev_token,
            ).execute()
            all_revisions.extend(rev_resp.get("revisions", []))
            rev_token = rev_resp.get("nextPageToken")
            if not rev_token:
                break
    except HttpError:
        all_revisions = []

    # 4. Drive Permissions (best-effort)
    all_permissions: List[Dict[str, Any]] = []
    try:
        perm_resp = drive_service.permissions().list(
            fileId=doc_id,
            fields="permissions(id,displayName,emailAddress,role)",
        ).execute()
        all_permissions = perm_resp.get("permissions", [])
    except HttpError:
        all_permissions = []

    # 5. Run pipeline normalization & standard analytics
    actor_profiles = _build_timestamp_actor_profiles(all_activities, all_revisions, directory_service)

    resolver = IdentityResolver()
    resolver.load_official_metadata(
        actor_profiles_path=actor_profiles,
        permissions_path={"permissions": all_permissions},
        revisions_path={"revisions": all_revisions},
    )

    indexer = SlideIndexer()
    indexer.load_presentation_metadata(presentation)

    normalizer = EventNormalizer(resolver, indexer)
    if all_activities:
        normalizer.normalize_activity_api({"activities": all_activities}, presentation_id=doc_id)
    if all_revisions:
        normalizer.normalize_revisions_api({"revisions": all_revisions}, presentation_id=doc_id)

    engine = AnalyticsEngine(resolver, indexer)
    source_status = {
        "presentation_raw": "loaded",
        "drive_activity_api": "loaded" if all_activities else "missing",
        "drive_revisions_api": "loaded" if all_revisions else "missing",
    }
    standard_analytics = engine.generate_standard_analytics(normalizer.events, source_status=source_status)

    # 6. Build reflection summary & timeline
    # Prefer Drive Activity counts when present; fall back to saved revisions if Activity API returned 0
    summary: Dict[str, Dict[str, Any]] = {}
    contributors = standard_analytics.get("contributors", [])
    active_counts = [
        c.get("official_activity_count", 0) or c.get("saved_revisions_count", 0)
        for c in contributors
    ]
    avg_count = (sum(active_counts) / max(len(contributors), 1)) if contributors else 0

    for c in contributors:
        sessions_cnt = c.get("official_activity_count", 0) or c.get("saved_revisions_count", 0)
        revs_cnt = c.get("saved_revisions_count", 0)
        if sessions_cnt == 0 and revs_cnt == 0:
            continue
        valued = 1 if avg_count > 0 and sessions_cnt >= avg_count else 0
        summary[c["display_name"]] = {
            "sessions": sessions_cnt,
            "char_count": 0,
            "revisions": revs_cnt,
            "slides_touched": 0,
            "visual_operations": 0,
            "valued_revisions": valued,
            "valued_sessions": valued,
        }

    # Build timeline from official normalized events (preferring drive_activity_api, falling back to revisions)
    timeline_source = "drive_activity_api" if all_activities else "drive_revisions_api"
    by_author_date = defaultdict(int)
    for ev in normalizer.events:
        if ev.source != timeline_source:
            continue
        dt_str = (ev.timestamp or "")[:10]
        if len(dt_str) != 10 or dt_str == "1970-01-01":
            continue
        by_author_date[(ev.editor_name, dt_str)] += 1

    grouped = defaultdict(list)
    for (author, dt_str), cnt in sorted(by_author_date.items(), key=lambda x: x[0][1]):
        grouped[author].append({
            "ts": f"{dt_str}T00:00:00Z",
            "date": dt_str,
            "editCount": cnt,
            "size": 0,
            "valued": cnt >= 5,
            "valuedCount": 1 if cnt >= 5 else 0,
            "titles": [{"date": dt_str, "message": f"{cnt} official Google API activity events"}],
        })

    timeline = [{"author": author, "contributions": contribs} for author, contribs in grouped.items()]

    # Preserve existing experimental details only if same doc_id was already uploaded
    existing_cache_path = cache_dir / f"slides_reflection_{clean_team}.json"
    existing_detailed = {}
    if existing_cache_path.exists():
        try:
            with existing_cache_path.open("r", encoding="utf-8") as ef:
                prev = json.load(ef)
                if prev.get("doc_id") == doc_id and prev.get("detailed_analytics"):
                    existing_detailed = prev["detailed_analytics"]
        except Exception:
            pass

    final_cache = {
        "team_id": clean_team,
        "doc_id": doc_id,
        "presentation_title": indexer.title,
        "slide_count": len(indexer.content_slides),
        "summary": summary,
        "timeline": timeline,
        "standard_analytics": standard_analytics,
        "detailed_analytics": existing_detailed,
        "cached_at": datetime.now(timezone.utc).isoformat(),
    }

    with existing_cache_path.open("w", encoding="utf-8") as f:
        json.dump(final_cache, f, indent=2, ensure_ascii=False)

    return {
        "status": "success",
        "team_id": clean_team,
        "doc_id": doc_id,
        "presentation_title": indexer.title,
        "slide_count": len(indexer.content_slides),
        "total_events": len(normalizer.events),
        "contributors_count": len(summary),
        "summary": summary,
        "timeline": timeline,
    }
