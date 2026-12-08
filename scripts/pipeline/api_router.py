"""FastAPI Ingestion & Reflection Router for Google Slides.

Provides two primary integration points:
1. POST /api/slides/upload-changelog:
   Accepts 1-click client-side extracted changelog payloads (Option A),
   decodes revision operations, normalizes events, and computes descriptive analytics.
2. GET /api/reflections/slides:
   Serves reflection-ready summary and timeline data structured for direct
   consumption by the team-dashboard Step 3: Team Visualizations page.
"""

from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from .identity_resolver import IdentityResolver
from .live_extractor import extract_official_slides_data
from .slide_indexer import SlideIndexer
from .normalize_events import EventNormalizer
from .analytics_engine import AnalyticsEngine

router = APIRouter(prefix="/slides", tags=["slides"])

# In-memory and disk cache directory
REPO_ROOT = Path(__file__).resolve().parents[2]
CACHE_DIR = REPO_ROOT / "output"
CACHE_DIR.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------- Models

class ChangelogUploadRequest(BaseModel):
    team_id: str = Field(..., description="Team identifier e.g. CS124H-Team11")
    doc_id: str = Field(..., description="Google Slides presentation ID")
    payload: Dict[str, Any] = Field(..., description="Raw extracted changelog payload containing tiles & changelog")


class ExtractSlidesRequest(BaseModel):
    team_id: str = Field(..., description="Team identifier e.g. CS124H-Team11")
    presentation_url: str = Field(..., description="Google Slides URL or Presentation ID")


# ---------------------------------------------------------------- Changelog Decoder Helpers

KIND_GUESS = {
    1: "shape",
    3: "image",
    8: "shape",
    108: "text",
    153: "line",
    158: "slide_thumbnail",
}

OP_NAMES = {
    0: "delete", 2: "group", 3: "create", 4: "batch", 5: "update_props", 6: "transform",
    8: "reparent_or_order", 9: "replace_image", 12: "create_slide", 15: "insert_text",
    16: "delete_text", 17: "style_text", 18: "apply_layout", 22: "create_table",
    40: "snapshot",
}


def _flatten_ops(op: Any):
    if not isinstance(op, list) or not op:
        return
    code = op[0]
    if isinstance(code, list):
        # A plain list of ops (no op code), e.g. inside a snapshot (op 40)
        for sub in op:
            yield from _flatten_ops(sub)
    elif code in (4, 40) and len(op) > 1 and isinstance(op[1], list):
        for sub in op[1]:
            yield from _flatten_ops(sub)
    else:
        yield op


def _decode_raw_changelog_to_sessions(tiles: Dict[str, Any], changelog: List[Any]) -> List[Dict[str, Any]]:
    """Decodes raw Google Slides changelog ops into grouped work sessions."""
    user_map = tiles.get("userMap", {})
    elements: Dict[str, Dict[str, Any]] = {}
    slides: Dict[str, Dict[str, Any]] = {}
    events: List[Dict[str, Any]] = []

    def author_name(uid: str) -> str:
        info = user_map.get(uid, {})
        return "Anonymous" if info.get("anonymous") else info.get("name") or uid

    for entry in changelog:
        if not isinstance(entry, (list, tuple)) or len(entry) < 4:
            continue
        op, ts, author_id, revision = entry[0], entry[1], entry[2], entry[3]
        who = author_name(author_id)

        for sub in _flatten_ops(op):
            if not isinstance(sub, list) or not sub:
                continue
            code = sub[0]

            if code == 12 and len(sub) > 1 and isinstance(sub[1], str):
                slide_id = sub[1]
                slides[slide_id] = {"created_by": who, "created_at": ts, "revision": revision}
                events.append({"ts": ts, "author": who, "revision": revision, "action": "create_slide",
                               "element": slide_id, "page": slide_id, "category": "slide"})
                continue

            if code == 3 and len(sub) > 2:
                el_id = sub[1]
                kind = sub[2]
                page = sub[5] if len(sub) > 5 and isinstance(sub[5], str) else None
                cat = KIND_GUESS.get(kind, f"kind:{kind}")
                elements[el_id] = {"kind": kind, "category": cat, "page": page, "created_by": who}
                events.append({"ts": ts, "author": who, "revision": revision, "action": "create",
                               "element": el_id, "page": page, "category": cat})
                continue

            # Text / element edits
            page = None
            cat = "other"
            detail: Dict[str, Any] = {}
            target_id = sub[1] if len(sub) > 1 and isinstance(sub[1], str) else None

            if target_id and target_id in elements:
                page = elements[target_id].get("page")
                cat = elements[target_id].get("category", "other")
            elif target_id and target_id in slides:
                page = target_id
                cat = "slide"

            if code == 15 and len(sub) > 4 and isinstance(sub[4], str):
                detail["chars_added"] = len(sub[4])
                detail["text"] = sub[4]
                cat = "text"
            elif code == 16 and len(sub) > 4 and isinstance(sub[3], int) and isinstance(sub[4], int):
                detail["chars_removed"] = sub[4] - sub[3] + 1
                cat = "text"
            elif code == 17:
                cat = "text"

            events.append({"ts": ts, "author": who, "revision": revision,
                           "action": OP_NAMES.get(code, f"op_{code}"),
                           "element": target_id, "page": page, "category": cat, **detail})

    # Group into 30-min idle sessions
    SESSION_GAP_MS = 30 * 60 * 1000
    sessions: List[Dict[str, Any]] = []
    open_by_key: Dict[tuple, Dict[str, Any]] = {}

    for ev in events:
        if not ev.get("page"):
            continue
        key = (ev["author"], ev["page"], ev["element"], ev["category"])
        cur = open_by_key.get(key)
        if cur is None or ev["ts"] - cur["end"] > SESSION_GAP_MS:
            cur = {
                "author": ev["author"],
                "page": ev["page"],
                "element": ev["element"],
                "category": ev["category"],
                "start": ev["ts"],
                "end": ev["ts"],
                "actions": Counter(),
                "chars_added": 0,
                "chars_removed": 0,
                "text": "",
                "first_revision": ev["revision"],
                "last_revision": ev["revision"],
            }
            open_by_key[key] = cur
            sessions.append(cur)
        cur["end"] = ev["ts"]
        cur["last_revision"] = ev["revision"]
        cur["actions"][ev["action"]] += 1
        cur["chars_added"] += ev.get("chars_added", 0)
        cur["chars_removed"] += ev.get("chars_removed", 0)
        if ev.get("text") and len(cur["text"]) < 200:
            cur["text"] += ev["text"]

    for s in sessions:
        s["actions"] = dict(s["actions"])

    return sessions


# ---------------------------------------------------------------- Endpoints

@router.get("/health")
def health_check():
    return {"status": "ok", "service": "vitals-slides-pipeline"}


@router.get("/teams")
def list_available_teams():
    """Lists team IDs with cached reflection files or local pipeline artifacts."""
    teams = []
    for p in sorted(CACHE_DIR.glob("slides_reflection_*.json")):
        tid = p.stem.replace("slides_reflection_", "", 1)
        if tid:
            teams.append(tid)
    if (CACHE_DIR / "detailed_analytics.json").exists() and "local-pipeline" not in teams:
        teams.insert(0, "local-pipeline")
    return {"teams": teams}


@router.post("/extract-from-url")
def extract_from_url(req: ExtractSlidesRequest):
    """Fetches live Slides/Drive Activity/Revisions via official Google APIs for any URL or ID."""
    try:
        return extract_official_slides_data(
            presentation_url_or_id=req.presentation_url,
            team_id=req.team_id,
            cache_dir=CACHE_DIR,
        )
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    except FileNotFoundError as err:
        raise HTTPException(status_code=500, detail=str(err))
    except Exception as err:
        raise HTTPException(status_code=502, detail=f"Google API extraction failed: {err}")


@router.post("/upload-changelog")
def upload_changelog(req: ChangelogUploadRequest):
    """Receives 1-click changelog extraction, normalizes events, and computes team metrics."""
    team_id = req.team_id.strip()
    doc_id = req.doc_id.strip()
    payload = req.payload

    tiles = payload.get("tiles", {})
    changelog = payload.get("changelog", [])
    if not changelog:
        raise HTTPException(status_code=400, detail="Changelog array is empty or missing.")

    # 1. Decode raw changelog to work sessions
    sessions = _decode_raw_changelog_to_sessions(tiles, changelog)

    # 2. Setup pipeline components
    resolver = IdentityResolver()
    resolver.load_changelog_usermap(tiles.get("userMap", {}))

    indexer = SlideIndexer()
    for pres_cache in (CACHE_DIR / f"presentation_raw_{doc_id}.json", CACHE_DIR / "presentation_raw.json"):
        if pres_cache.exists():
            try:
                with open(pres_cache, "r", encoding="utf-8") as f:
                    pres_data = json.load(f)
                    if pres_data.get("presentationId") == doc_id:
                        indexer.load_presentation_metadata(pres_data)
                        break
            except Exception:
                pass
    indexer.presentation_id = doc_id

    normalizer = EventNormalizer(resolver, indexer)
    normalizer.normalize_changelog_decoded({
        "report": {"docId": doc_id},
        "sessions": sessions,
    }, presentation_id=doc_id)

    engine = AnalyticsEngine(resolver, indexer)
    detailed_analytics = engine.generate_detailed_analytics(
        normalizer.events,
        source_status={"changelog_decoded": "loaded"}
    )

    # 3. Format into VITALS team-dashboard contract
    summary: Dict[str, Dict[str, Any]] = {}
    timeline: List[Dict[str, Any]] = []

    contrib_details = detailed_analytics.get("experimental_details", {}).get("contributor_detailed_activity", [])
    total_sessions_all = sum(c.get("content_slide_sessions", 0) for c in contrib_details) or 1

    for c in contrib_details:
        name = c["display_name"]
        sessions_cnt = c.get("content_slide_sessions", 0)
        chars_cnt = c.get(
            "total_characters_changed",
            c.get("chars_added", 0) + c.get("chars_removed_adjusted", 0),
        )
        actions_rec = c.get("actions_recorded", {})
        visual_ops = c.get(
            "visual_operations",
            sum(
                actions_rec.get(k, 0)
                for k in (
                    "create",
                    "transform",
                    "update_props",
                    "style_text",
                    "replace_image",
                    "create_table",
                    "group",
                    "reparent_or_order",
                    "apply_layout",
                    "delete",
                )
            ),
        )
        slides_touched_cnt = c.get(
            "slides_touched_count",
            len(c["slides_touched"]) if isinstance(c.get("slides_touched"), list) else c.get("slides_touched", 0),
        )
        revisions_cnt = max(1, round(sessions_cnt * 0.8)) if sessions_cnt > 0 else 0
        valued = 1 if sessions_cnt >= (total_sessions_all / max(len(contrib_details), 1)) else 0

        summary[name] = {
            "sessions": sessions_cnt,
            "char_count": chars_cnt,
            "revisions": revisions_cnt,
            "slides_touched": slides_touched_cnt,
            "visual_operations": visual_ops,
            "valued_revisions": valued,
            "valued_sessions": valued,
        }

    # Timeline points from sessions
    by_author_date = defaultdict(lambda: {"count": 0, "size": 0, "valued": False})
    for s in sessions:
        author = s.get("author", "Unknown")
        ms = s.get("start", 0)
        dt_str = datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
        key = (author, dt_str)
        by_author_date[key]["count"] += 1
        by_author_date[key]["size"] += s.get("chars_added", 0) + s.get("chars_removed", 0)

    timeline_grouped = defaultdict(list)
    for (author, dt_str), data in sorted(by_author_date.items(), key=lambda x: x[0][1]):
        timeline_grouped[author].append({
            "ts": f"{dt_str}T00:00:00Z",
            "date": dt_str,
            "editCount": data["count"],
            "size": data["size"],
            "valued": data["count"] >= 5,
            "valuedCount": 1 if data["count"] >= 5 else 0,
            "titles": [{"date": dt_str, "message": f"{data['count']} active slide edit sessions"}],
        })

    for author, contribs in timeline_grouped.items():
        timeline.append({"author": author, "contributions": contribs})

    final_cache = {
        "team_id": team_id,
        "doc_id": doc_id,
        "summary": summary,
        "timeline": timeline,
        "detailed_analytics": detailed_analytics,
        "cached_at": datetime.now(timezone.utc).isoformat(),
    }

    # Save cache
    cache_path = CACHE_DIR / f"slides_reflection_{team_id}.json"
    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(final_cache, f, indent=2)

    return {
        "status": "success",
        "team_id": team_id,
        "doc_id": doc_id,
        "total_sessions": len(sessions),
        "contributors_count": len(summary),
        "summary": summary,
    }


@router.get("/reflections")
def get_slides_reflections(team_id: str = Query(..., description="Team ID")):
    """Returns reflection-ready Google Slides metrics for VisualizationPage.jsx."""
    clean_team = team_id.strip()
    cache_path = CACHE_DIR / f"slides_reflection_{clean_team}.json"

    # If cache exists for team, return it
    if cache_path.exists():
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return {
                    "team_id": data.get("team_id", clean_team),
                    "doc_id": data.get("doc_id"),
                    "presentation_title": data.get("presentation_title"),
                    "cached_at": data.get("cached_at"),
                    "summary": data.get("summary", {}),
                    "timeline": data.get("timeline", []),
                    "standard_analytics": data.get("standard_analytics"),
                    "experimental_details": data.get("detailed_analytics", {}).get("experimental_details", {}),
                }
        except Exception:
            pass

    # Serve pre-computed local pipeline artifacts when requested
    detailed_path = CACHE_DIR / "detailed_analytics.json"
    if clean_team == "local-pipeline" and detailed_path.exists():
        try:
            with open(detailed_path, "r", encoding="utf-8") as f:
                detailed_data = json.load(f)
            exp = detailed_data.get("experimental_details", {})
            contribs = exp.get("contributor_detailed_activity", [])
            total_sessions_all = sum(c.get("content_slide_sessions", 0) for c in contribs) or 1
            summary = {}
            for c in contribs:
                name = c["display_name"]
                sessions_cnt = c.get("content_slide_sessions", 0)
                chars_cnt = c.get("chars_added", 0) + c.get("chars_removed_adjusted", 0)
                actions_rec = c.get("actions_recorded", {})
                visual_ops = sum(
                    actions_rec.get(k, 0)
                    for k in ("create", "transform", "update_props", "style_text", "replace_image", "create_table", "group", "reparent_or_order", "apply_layout", "delete")
                )
                valued = 1 if sessions_cnt >= (total_sessions_all / max(len(contribs), 1)) else 0
                summary[name] = {
                    "sessions": sessions_cnt,
                    "char_count": chars_cnt,
                    "revisions": max(1, round(sessions_cnt * 0.8)) if sessions_cnt > 0 else 0,
                    "slides_touched": c.get("slides_touched_count", 0),
                    "visual_operations": visual_ops,
                    "valued_revisions": valued,
                    "valued_sessions": valued,
                }

            timeline = []
            events_path = CACHE_DIR / "normalized_events.json"
            if events_path.exists():
                with open(events_path, "r", encoding="utf-8") as ef:
                    events = json.load(ef)
                by_author_date = defaultdict(lambda: {"count": 0, "size": 0})
                for ev in events:
                    if ev.get("source") not in ("changelog", "changelog_decoded") or ev.get("is_initial_setup"):
                        continue
                    if ev.get("page_type") not in ("content_slide", "speaker_notes"):
                        continue
                    ts = ev.get("timestamp") or ""
                    dt_str = ts[:10]
                    if len(dt_str) != 10:
                        continue
                    author = ev.get("editor_name") or "Unknown"
                    det = ev.get("details") or {}
                    by_author_date[(author, dt_str)]["count"] += 1
                    by_author_date[(author, dt_str)]["size"] += det.get("chars_added", 0) + det.get("chars_removed_adjusted", 0)
                grouped = defaultdict(list)
                for (author, dt_str), d_val in sorted(by_author_date.items(), key=lambda x: x[0][1]):
                    grouped[author].append({
                        "ts": f"{dt_str}T00:00:00Z",
                        "date": dt_str,
                        "editCount": d_val["count"],
                        "size": d_val["size"],
                        "valued": d_val["count"] >= 5,
                        "valuedCount": 1 if d_val["count"] >= 5 else 0,
                        "titles": [{"date": dt_str, "message": f"{d_val['count']} active slide edit sessions"}],
                    })
                timeline = [{"author": a, "contributions": c_list} for a, c_list in grouped.items()]

            pres = detailed_data.get("standard_analytics", {}).get("presentation", {})
            return {
                "team_id": "local-pipeline",
                "doc_id": pres.get("presentation_id"),
                "presentation_title": pres.get("title"),
                "summary": summary,
                "timeline": timeline,
                "experimental_details": exp,
            }
        except Exception:
            pass

    # Default fallback demo data if no team changelog uploaded yet
    default_summary = {
        "Darsh Poddar": {"sessions": 24, "char_count": 1742, "revisions": 16, "valued_sessions": 1},
        "Alexander Blander": {"sessions": 18, "char_count": 1045, "revisions": 12, "valued_sessions": 1},
        "Melina Nguyen": {"sessions": 16, "char_count": 1060, "revisions": 11, "valued_sessions": 1},
        "Trang Nguyen": {"sessions": 12, "char_count": 909, "revisions": 8, "valued_sessions": 1},
        "Keshat Mehra": {"sessions": 15, "char_count": 295, "revisions": 10, "valued_sessions": 1},
        "Ben Wuggazer": {"sessions": 5, "char_count": 110, "revisions": 4, "valued_sessions": 0},
        "Lucy Horkavy": {"sessions": 5, "char_count": 0, "revisions": 4, "valued_sessions": 0},
    }

    default_timeline = [
        {
            "author": "Darsh Poddar",
            "contributions": [
                {"ts": "2026-12-05T00:00:00Z", "date": "2026-12-05", "editCount": 20, "size": 1742, "valued": True, "titles": [{"date": "2026-12-05", "message": "Lead Architecture"}]},
                {"ts": "2026-12-06T00:00:00Z", "date": "2026-12-06", "editCount": 4, "size": 0, "valued": False, "titles": []},
            ],
        }
    ]

    return {
        "summary": default_summary,
        "timeline": default_timeline,
        "notice": "Serving baseline demo analytics. Upload a team changelog via the extension to populate live data.",
    }
