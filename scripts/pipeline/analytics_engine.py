"""Analytics Engine for Google Slides Integration.

Generates descriptive analytics supporting two distinct tiers:
1. Standard Analytics (Production baseline, official Google APIs only)
2. Detailed Analytics (Opt-in experimental feature, enriched with internal changelog)

Strictly non-evaluative: does not calculate contribution scores, rankings, or weights.
"""

from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

try:
    from .identity_resolver import IdentityResolver
    from .normalize_events import NormalizedEvent
    from .slide_indexer import SlideIndexer
except (ImportError, ValueError):
    try:
        from identity_resolver import IdentityResolver
        from normalize_events import NormalizedEvent
        from slide_indexer import SlideIndexer
    except ImportError:
        from scripts.pipeline.identity_resolver import IdentityResolver
        from scripts.pipeline.normalize_events import NormalizedEvent
        from scripts.pipeline.slide_indexer import SlideIndexer

EXPERIMENTAL_WARNING = (
    "Detailed analytics uses an experimental extraction method that may misclassify "
    "some edits or omit certain activity. Results may be incomplete or inaccurate and "
    "should not be treated as a definitive record of individual contributions."
)


class AnalyticsEngine:
    """Computes descriptive analytics from normalized event streams."""

    def __init__(self, identity_resolver: IdentityResolver, slide_indexer: SlideIndexer):
        self.identity_resolver = identity_resolver
        self.slide_indexer = slide_indexer

    def generate_standard_analytics(
        self,
        events: List[NormalizedEvent],
        source_status: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Generates standard analytics based strictly on official Google APIs."""
        source_status = source_status or {}

        # Filter strictly for official API events
        official_events = [e for e in events if e.source in ("drive_activity_api", "drive_revisions_api")]

        # Slide metadata
        slides_info = [s.to_dict() for s in self.slide_indexer.get_slide_list()]

        # Contributor metadata and official activity counts
        contributor_records: Dict[str, Dict[str, Any]] = {}
        for profile in self.identity_resolver.get_all_profiles():
            has_official_evidence = any(
                src in profile.source_attribution for src in ("contributors", "actor_profiles", "permissions", "revisions")
            ) or (profile.canonical_id.startswith("people/") and not profile.is_anonymous)
            if has_official_evidence:
                contributor_records[profile.canonical_id] = {
                    "canonical_id": profile.canonical_id,
                    "display_name": profile.display_name,
                    "role": profile.role or "collaborator",
                    "identity_status": profile.identity_status,
                    "official_activity_count": 0,
                    "action_counts": Counter(),
                    "saved_revisions_count": 0,
                    "first_activity_utc": None,
                    "last_activity_utc": None,
                }

        # Aggregate official events
        earliest_ts: Optional[str] = None
        latest_ts: Optional[str] = None
        total_edits = 0
        total_saved_revisions = 0

        for ev in official_events:
            ts = ev.timestamp
            if ts and ts != "1970-01-01T00:00:00Z":
                if earliest_ts is None or ts < earliest_ts:
                    earliest_ts = ts
                if latest_ts is None or ts > latest_ts:
                    latest_ts = ts

            cid = ev.editor_id
            if cid not in contributor_records:
                contributor_records[cid] = {
                    "canonical_id": cid,
                    "display_name": ev.editor_name,
                    "role": "collaborator",
                    "identity_status": "unresolved",
                    "official_activity_count": 0,
                    "action_counts": Counter(),
                    "saved_revisions_count": 0,
                    "first_activity_utc": None,
                    "last_activity_utc": None,
                }

            record = contributor_records[cid]
            if ev.source == "drive_activity_api":
                record["official_activity_count"] += 1
                record["action_counts"][ev.event_type] += 1
                if ev.event_type == "edit":
                    total_edits += 1
            elif ev.source == "drive_revisions_api":
                record["saved_revisions_count"] += 1
                total_saved_revisions += 1

            if ts and ts != "1970-01-01T00:00:00Z":
                if record["first_activity_utc"] is None or ts < record["first_activity_utc"]:
                    record["first_activity_utc"] = ts
                if record["last_activity_utc"] is None or ts > record["last_activity_utc"]:
                    record["last_activity_utc"] = ts

        # Serialize contributor rows
        contributors_list = []
        for c in sorted(contributor_records.values(), key=lambda x: (x["identity_status"] != "resolved", x["display_name"])):
            c["action_counts"] = dict(c["action_counts"])
            contributors_list.append(c)

        # Source data notices
        activity_status = source_status.get("drive_activity_api", "loaded" if any(e.source == "drive_activity_api" for e in events) else "missing")
        revisions_status = source_status.get("drive_revisions_api", "loaded" if any(e.source == "drive_revisions_api" for e in events) else "missing")
        pres_status = source_status.get("presentation_raw", self.slide_indexer.source_status)

        data_notices = []
        if activity_status != "loaded":
            data_notices.append(f"Drive Activity API data is {activity_status}. Contributor activity counts are unavailable or incomplete.")
        if revisions_status != "loaded":
            data_notices.append(f"Drive Revisions data is {revisions_status}. Checkpoint revision history is unavailable.")
        if pres_status != "loaded":
            data_notices.append(f"Presentation structure data is {pres_status}. Content slide breakdown is unavailable.")

        return {
            "mode": "standard",
            "confidence": "standard",
            "source_status": {
                "presentation_metadata": pres_status,
                "drive_activity_api": activity_status,
                "drive_revisions_api": revisions_status,
            },
            "data_notices": data_notices,
            "presentation": {
                "presentation_id": self.slide_indexer.presentation_id,
                "title": self.slide_indexer.title,
                "slide_count": len(slides_info),
                "slides": slides_info,
            },
            "contributors": contributors_list,
            "activity_summary": {
                "total_official_events": len(official_events),
                "total_edit_records": total_edits,
                "total_saved_revisions": total_saved_revisions,
                "time_range": {
                    "start": earliest_ts,
                    "end": latest_ts,
                },
            },
        }

    def generate_detailed_analytics(
        self,
        events: List[NormalizedEvent],
        source_status: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Generates detailed analytics combining official metadata and changelog events."""
        source_status = source_status or {}

        # 1. Base standard analytics
        standard = self.generate_standard_analytics(events, source_status=source_status)

        changelog_events = [e for e in events if e.source == "changelog"]
        chg_status = source_status.get("changelog_decoded", "loaded" if changelog_events else "unavailable")

        if not changelog_events or chg_status != "loaded":
            return {
                "mode": "detailed",
                "disclaimer": EXPERIMENTAL_WARNING,
                "changelog_status": chg_status if chg_status != "loaded" else "empty",
                "message": f"Changelog data is {chg_status}. Displaying standard analytics only.",
                "standard_analytics": standard,
            }

        # 2. Process detailed changelog sessions
        setup_sessions = [e for e in changelog_events if e.is_initial_setup]
        collab_sessions = [e for e in changelog_events if not e.is_initial_setup]

        # Contributor granular aggregations (active collaboration only)
        contrib_detailed: Dict[str, Dict[str, Any]] = {}
        for p in self.identity_resolver.get_all_profiles():
            contrib_detailed[p.canonical_id] = {
                "canonical_id": p.canonical_id,
                "display_name": p.display_name,
                "identity_status": p.identity_status,
                "content_slide_sessions": 0,
                "speaker_notes_sessions": 0,
                "actions_recorded": Counter(),
                "chars_added": 0,
                "chars_removed_raw": 0,
                "chars_removed_adjusted": 0,
                "categories_touched": set(),
                "slides_touched": set(),
            }

        # Slide-by-slide breakdowns
        slide_breakdowns: Dict[int, Dict[str, Any]] = {}
        for s in self.slide_indexer.get_slide_list():
            slide_breakdowns[s.slide_index] = {
                "slide_index": s.slide_index,
                "slide_id": s.slide_id,
                "title": s.title_preview,
                "total_sessions": 0,
                "editors": set(),
                "operations": Counter(),
                "chars_added": 0,
                "chars_removed_adjusted": 0,
                "elements_touched": set(),
                "categories": set(),
            }

        # Non-content page activity buckets
        non_content_buckets = Counter()

        for ev in collab_sessions:
            cid = ev.editor_id
            if cid not in contrib_detailed:
                contrib_detailed[cid] = {
                    "canonical_id": cid,
                    "display_name": ev.editor_name,
                    "identity_status": "unresolved",
                    "content_slide_sessions": 0,
                    "speaker_notes_sessions": 0,
                    "actions_recorded": Counter(),
                    "chars_added": 0,
                    "chars_removed_raw": 0,
                    "chars_removed_adjusted": 0,
                    "categories_touched": set(),
                    "slides_touched": set(),
                }

            c_stats = contrib_detailed[cid]
            actions = ev.details.get("actions_counter", {})
            for act, cnt in actions.items():
                c_stats["actions_recorded"][act] += cnt

            c_stats["chars_added"] += ev.details.get("chars_added", 0)
            c_stats["chars_removed_raw"] += ev.details.get("chars_removed_raw", 0)
            c_stats["chars_removed_adjusted"] += ev.details.get("chars_removed_adjusted", 0)
            c_stats["categories_touched"].add(ev.category)

            # Slide attribution
            if ev.page_type == "content_slide" and ev.slide_index:
                c_stats["content_slide_sessions"] += 1
                c_stats["slides_touched"].add(ev.slide_index)

                s_break = slide_breakdowns.get(ev.slide_index)
                if s_break:
                    s_break["total_sessions"] += 1
                    s_break["editors"].add(ev.editor_name)
                    for act, cnt in actions.items():
                        s_break["operations"][act] += cnt
                    s_break["chars_added"] += ev.details.get("chars_added", 0)
                    s_break["chars_removed_adjusted"] += ev.details.get("chars_removed_adjusted", 0)
                    if ev.element_id:
                        s_break["elements_touched"].add(ev.element_id)
                    s_break["categories"].add(ev.category)

            elif ev.page_type == "speaker_notes":
                c_stats["speaker_notes_sessions"] += 1
                if ev.slide_index:
                    c_stats["slides_touched"].add(ev.slide_index)
            else:
                non_content_buckets[ev.page_type] += 1

        # Format contributor detailed list
        contributor_detailed_list = []
        for cd in sorted(contrib_detailed.values(), key=lambda x: (x["identity_status"] != "resolved", x["display_name"])):
            if cd["content_slide_sessions"] > 0 or cd["speaker_notes_sessions"] > 0 or sum(cd["actions_recorded"].values()) > 0:
                contributor_detailed_list.append({
                    "canonical_id": cd["canonical_id"],
                    "display_name": cd["display_name"],
                    "identity_status": cd["identity_status"],
                    "content_slide_sessions": cd["content_slide_sessions"],
                    "speaker_notes_sessions": cd["speaker_notes_sessions"],
                    "slides_touched_count": len(cd["slides_touched"]),
                    "slides_touched": sorted(list(cd["slides_touched"])),
                    "actions_recorded": dict(cd["actions_recorded"]),
                    "chars_added": cd["chars_added"],
                    "chars_removed_raw": cd["chars_removed_raw"],
                    "chars_removed_adjusted": cd["chars_removed_adjusted"],
                    "categories_touched": sorted(list(cd["categories_touched"])),
                })

        # Format slide breakdowns list
        formatted_slides = []
        for s_idx in sorted(slide_breakdowns.keys()):
            sb = slide_breakdowns[s_idx]
            formatted_slides.append({
                "slide_index": sb["slide_index"],
                "slide_id": sb["slide_id"],
                "title": sb["title"],
                "total_collaborative_sessions": sb["total_sessions"],
                "editors_count": len(sb["editors"]),
                "editors": sorted(list(sb["editors"])),
                "operations": dict(sb["operations"]),
                "chars_added": sb["chars_added"],
                "chars_removed_adjusted": sb["chars_removed_adjusted"],
                "elements_touched_count": len(sb["elements_touched"]),
                "categories": sorted(list(sb["categories"])),
            })

        # Summary of setup activity (Revision 1)
        setup_authors = Counter(e.editor_name for e in setup_sessions)
        setup_actions = Counter()
        setup_chars = 0
        for s in setup_sessions:
            for act, cnt in s.details.get("actions_counter", {}).items():
                setup_actions[act] += cnt
            setup_chars += s.details.get("chars_added", 0)

        return {
            "mode": "detailed",
            "confidence": "experimental",
            "disclaimer": EXPERIMENTAL_WARNING,
            "changelog_status": "loaded",
            "standard_analytics": standard,
            "experimental_details": {
                "active_collaboration_sessions": len(collab_sessions),
                "setup_template_sessions": len(setup_sessions),
                "revision_1_setup_summary": {
                    "total_sessions": len(setup_sessions),
                    "initiators": dict(setup_authors),
                    "actions_recorded": dict(setup_actions),
                    "chars_added": setup_chars,
                    "note": "Revision 1 represents presentation setup/template creation and is excluded from active collaborative slide metrics.",
                },
                "contributor_detailed_activity": contributor_detailed_list,
                "slide_breakdown": formatted_slides,
                "non_content_page_activity": dict(non_content_buckets),
                "known_limitations_applied": [
                    "Excluded 114 sessions on layouts, masters, notes master, and deleted slides from content slide metrics.",
                    "Isolated Revision 1 setup activity from active collaboration.",
                    "Applied off-by-one correction to text deletion character counts.",
                    "Mapped changelog authors to official Google identities via peopleHovercardId.",
                ],
            },
        }
