"""Event Normalizer for Google Slides Integration.

Converts Official Google API activities, Drive revisions, and internal changelog events
into a unified, standardized schema.
"""

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from .identity_resolver import ContributorProfile, IdentityResolver
    from .slide_indexer import PageClassification, SlideIndexer
except (ImportError, ValueError):
    try:
        from identity_resolver import ContributorProfile, IdentityResolver
        from slide_indexer import PageClassification, SlideIndexer
    except ImportError:
        from scripts.pipeline.identity_resolver import ContributorProfile, IdentityResolver
        from scripts.pipeline.slide_indexer import PageClassification, SlideIndexer


@dataclass
class NormalizedEvent:
    event_id: str
    presentation_id: str
    slide_id: Optional[str]
    slide_index: Optional[int]
    page_type: str  # content_slide, speaker_notes, layout, master, notes_master, deleted_slide, presentation, unclassified
    element_id: Optional[str]
    editor_id: str  # canonical contributor ID
    editor_name: str
    timestamp: str  # ISO-8601 UTC string
    revision_id: Optional[int]
    event_type: str  # text_insertion, text_deletion, text_styling, element_create, element_delete, transform, table_create, edit, etc.
    category: str  # text, image, shape, table, slide, layout, presentation, other
    source: str  # drive_activity_api, drive_revisions_api, changelog
    confidence: str  # standard, experimental
    is_initial_setup: bool = False
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def normalize_iso_timestamp(val: Any) -> Optional[str]:
    """Normalizes any timestamp format (ms int, float, dict with seconds/nanos, or ISO string) to ISO-8601 UTC."""
    if not val:
        return None

    if isinstance(val, (int, float)):
        seconds = val / 1000.0 if val > 1e11 else float(val)
        dt = datetime.fromtimestamp(seconds, tz=timezone.utc)
        return dt.isoformat().replace("+00:00", "Z")

    if isinstance(val, dict):
        seconds = val.get("seconds")
        nanos = val.get("nanos", 0)
        if seconds is not None:
            dt = datetime.fromtimestamp(int(seconds) + int(nanos) / 1e9, tz=timezone.utc)
            return dt.isoformat().replace("+00:00", "Z")

    if isinstance(val, str):
        val_clean = val.strip()
        if not val_clean:
            return None
        if " - " in val_clean:
            val_clean = val_clean.split(" - ")[0]
        try:
            dt = datetime.fromisoformat(val_clean.replace("Z", "+00:00"))
            return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        except Exception:
            return val_clean

    return None


def determine_session_event_type(actions: Dict[str, int]) -> str:
    """Classifies the primary event type from a changelog session's action counter."""
    if not actions:
        return "edit"
    if len(actions) == 1:
        act = next(iter(actions))
        return {
            "create": "element_create",
            "insert_text": "text_insertion",
            "delete_text": "text_deletion",
            "style_text": "text_styling",
            "transform": "transform",
            "replace_image": "image_replace",
            "create_table": "table_create",
            "delete": "element_delete",
            "create_slide": "slide_create",
            "apply_layout": "apply_layout",
        }.get(act, act)

    if "create" in actions and "insert_text" in actions:
        return "create_and_type"
    if "insert_text" in actions and "delete_text" in actions:
        return "text_revision"
    if "insert_text" in actions:
        return "text_insertion"
    if "delete_text" in actions:
        return "text_deletion"
    if "transform" in actions:
        return "transform"
    if "create" in actions:
        return "element_create"
    return "mixed_edit"


def _safe_load_payload(data_or_path: Any) -> Optional[Any]:
    if isinstance(data_or_path, (str, Path)):
        p = Path(data_or_path)
        if not p.exists() or p.stat().st_size == 0:
            return None
        try:
            with p.open("r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None
    return data_or_path


class EventNormalizer:
    """Normalizes all Google Slides activity into a consistent event stream."""

    def __init__(self, identity_resolver: IdentityResolver, slide_indexer: SlideIndexer):
        self.identity_resolver = identity_resolver
        self.slide_indexer = slide_indexer
        self.events: List[NormalizedEvent] = []

    def normalize_activity_api(self, activity_data_or_path: Any, presentation_id: Optional[str] = None) -> List[NormalizedEvent]:
        """Normalizes official Google Drive Activity API records."""
        data = _safe_load_payload(activity_data_or_path)
        if not data:
            return []

        activities = data.get("activities", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        pres_id = presentation_id or self.slide_indexer.presentation_id or "unknown_presentation"

        results = []
        for act_idx, act in enumerate(activities):
            if not isinstance(act, dict):
                continue
            ts = normalize_iso_timestamp(act.get("timestamp"))
            if not ts and "timeRange" in act:
                ts = normalize_iso_timestamp(act["timeRange"].get("startTime"))

            detail = act.get("primaryActionDetail", {})
            action_type = next(iter(detail)) if isinstance(detail, dict) and detail else "edit"

            actors = act.get("actors", [])
            if not actors:
                # Permission change or system event without explicit actor
                profile = self.identity_resolver.resolve_author("unknown")
                ev = NormalizedEvent(
                    event_id=f"act_{act_idx}_0_{ts or 'unknown'}",
                    presentation_id=pres_id,
                    slide_id=None,
                    slide_index=None,
                    page_type="presentation",
                    element_id=None,
                    editor_id=profile.canonical_id,
                    editor_name=profile.display_name,
                    timestamp=ts or "1970-01-01T00:00:00Z",
                    revision_id=None,
                    event_type=action_type,
                    category="presentation",
                    source="drive_activity_api",
                    confidence="standard",
                    is_initial_setup=False,
                    details={
                        "raw_action_type": action_type,
                        "raw_detail": detail.get(action_type, {}) if isinstance(detail, dict) else {},
                        "is_current_user": False,
                    },
                )
                results.append(ev)

            for actor_idx, actor in enumerate(actors):
                if not isinstance(actor, dict):
                    continue
                known_user = actor.get("user", {}).get("knownUser", {})
                person_name = known_user.get("personName")
                profile = self.identity_resolver.resolve_author(person_name or "unknown")

                ev = NormalizedEvent(
                    event_id=f"act_{act_idx}_{actor_idx}_{ts or 'unknown'}",
                    presentation_id=pres_id,
                    slide_id=None,
                    slide_index=None,
                    page_type="presentation",
                    element_id=None,
                    editor_id=profile.canonical_id,
                    editor_name=profile.display_name,
                    timestamp=ts or "1970-01-01T00:00:00Z",
                    revision_id=None,
                    event_type=action_type,
                    category="presentation",
                    source="drive_activity_api",
                    confidence="standard",
                    is_initial_setup=False,
                    details={
                        "raw_action_type": action_type,
                        "raw_detail": detail.get(action_type, {}) if isinstance(detail, dict) else {},
                        "is_current_user": known_user.get("isCurrentUser", False),
                    },
                )
                results.append(ev)

        self.events.extend(results)
        return results

    def normalize_revisions_api(self, revisions_data_or_path: Any, presentation_id: Optional[str] = None) -> List[NormalizedEvent]:
        """Normalizes official Google Drive Revisions API records."""
        data = _safe_load_payload(revisions_data_or_path)
        if not data:
            return []

        revisions = data.get("revisions", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        pres_id = presentation_id or self.slide_indexer.presentation_id or "unknown_presentation"

        results = []
        for rev in revisions:
            if not isinstance(rev, dict):
                continue
            rev_id_raw = rev.get("id")
            try:
                rev_id = int(rev_id_raw) if rev_id_raw is not None else None
            except ValueError:
                rev_id = None

            ts = normalize_iso_timestamp(rev.get("modifiedTime"))
            user = rev.get("lastModifyingUser", {})
            name = user.get("displayName")
            profile = self.identity_resolver.resolve_author(name or "unknown")

            ev = NormalizedEvent(
                event_id=f"rev_{rev_id_raw}_{ts or 'unknown'}",
                presentation_id=pres_id,
                slide_id=None,
                slide_index=None,
                page_type="presentation",
                element_id=None,
                editor_id=profile.canonical_id,
                editor_name=profile.display_name,
                timestamp=ts or "1970-01-01T00:00:00Z",
                revision_id=rev_id,
                event_type="saved_revision",
                category="presentation",
                source="drive_revisions_api",
                confidence="standard",
                is_initial_setup=(rev_id == 1),
                details={
                    "revision_id_raw": rev_id_raw,
                    "permission_id": user.get("permissionId"),
                    "email_address": user.get("emailAddress"),
                    "export_links_count": len(rev.get("exportLinks", {})),
                },
            )
            results.append(ev)

        self.events.extend(results)
        return results

    def normalize_changelog_decoded(self, decoded_data_or_path: Any, presentation_id: Optional[str] = None) -> List[NormalizedEvent]:
        """Normalizes Megan's decoded changelog output (sessions)."""
        data = _safe_load_payload(decoded_data_or_path)
        if not data or not isinstance(data, dict):
            return []

        sessions = data.get("sessions", [])
        pres_id = presentation_id or data.get("report", {}).get("docId") or self.slide_indexer.presentation_id or "unknown_presentation"

        results = []
        for s_idx, s in enumerate(sessions):
            if not isinstance(s, dict):
                continue
            start_ms = s.get("start", 0)
            ts = normalize_iso_timestamp(start_ms)
            author_str = s.get("author")
            profile = self.identity_resolver.resolve_author(author_str)

            page_id = s.get("page")
            page_class = self.slide_indexer.classify_page(page_id)

            first_rev = s.get("first_revision")
            is_rev_1 = (first_rev == 1)

            actions = s.get("actions", {})
            event_type = determine_session_event_type(actions)

            # Calculate raw and adjusted deleted character counts
            chars_removed_raw = s.get("chars_removed", 0)
            del_count = actions.get("delete_text", 0)
            # Address Megan's off-by-one decoder calculation in integration layer
            chars_removed_adjusted = max(0, chars_removed_raw - del_count) if del_count > 0 else chars_removed_raw

            ev = NormalizedEvent(
                event_id=f"cl_session_{s_idx}_{page_id or 'nopage'}_{first_rev or 0}",
                presentation_id=pres_id,
                slide_id=page_class.slide_id,
                slide_index=page_class.slide_index,
                page_type=page_class.page_type,
                element_id=s.get("element"),
                editor_id=profile.canonical_id,
                editor_name=profile.display_name,
                timestamp=ts or "1970-01-01T00:00:00Z",
                revision_id=first_rev,
                event_type=event_type,
                category=s.get("category", "other"),
                source="changelog",
                confidence="experimental",
                is_initial_setup=is_rev_1,
                details={
                    "start_ms": start_ms,
                    "end_ms": s.get("end", start_ms),
                    "first_revision": first_rev,
                    "last_revision": s.get("last_revision"),
                    "actions_counter": actions,
                    "chars_added": s.get("chars_added", 0),
                    "chars_removed_raw": chars_removed_raw,
                    "chars_removed_adjusted": chars_removed_adjusted,
                    "text_preview": s.get("text", "")[:100],
                    "is_content_slide": page_class.is_content_slide,
                    "is_notes": page_class.is_notes,
                    "notes_parent_slide_id": page_class.notes_parent_slide_id,
                },
            )
            results.append(ev)

        self.events.extend(results)
        return results

    def get_events(self, source: Optional[str] = None, exclude_setup: bool = False, content_slides_only: bool = False) -> List[NormalizedEvent]:
        """Returns filtered normalized events sorted chronologically."""
        evs = self.events
        if source:
            evs = [e for e in evs if e.source == source]
        if exclude_setup:
            evs = [e for e in evs if not e.is_initial_setup]
        if content_slides_only:
            evs = [e for e in evs if e.page_type == "content_slide"]
        return sorted(evs, key=lambda e: (e.timestamp, e.event_id))
