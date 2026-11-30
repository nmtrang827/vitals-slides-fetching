"""Convert a Google Slides changelog into VITALS contribution records.

Input: the JSON written by scripts/fetch/fetch_slides_changelog.py (or the
spike's fetch_changelog.js): {"summary", "tiles": {"userMap", ...}, "changelog"}.

Output: a list of contribution records in the same shape the VITALS backend
stores for Google Docs (teamio-backend/api/google_docs_processor.py,
process_server_output_format), with tool "google_slides" plus slide fields.

Rules (from spikes/slides-history-spike/FINDINGS.md, matching the Docs path):
- Work sessions are per author and end after 30 minutes without an edit by that
  author. Other people editing in between does not split a session (as Docs).
- One session that touches several slides becomes one contribution per slide.
- Credit is what the author added that still exists at the end of their own
  session. If someone deletes it later, the author keeps the credit.
- Text: word_count counts the author's surviving words (text boxes, shapes and
  table cells). Inserts longer than 25 characters count as pasted, as in Docs.
- Elements: images, shapes (lines and connectors included) and tables the
  author created, or images they replaced, that still exist at session end.
- Not credited: revision 1 (starting content, often a copied deck), groups,
  slide thumbnails on notes pages, layout and formatting (moves, resizes,
  text style), deletions, speaker notes, and layout/master pages.

This module only uses the standard library so it can be copied into the VITALS
backend as core/google_slides_normalizer.py.

    python scripts/vitals/slides_contributions.py <changelog.json> [--team-id T] [--out PATH]
"""

import argparse
import json
import sys
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

TOOL = "google_slides"
SESSION_GAP_MS = 30 * 60 * 1000
PASTE_THRESHOLD = 25  # same as the Docs browser path

# Element kind codes from op 3, confirmed against the Slides API (FINDINGS.md).
KIND_CATEGORY = {1: "shape", 3: "image", 8: "shape", 108: "text", 153: "shape", 158: "ignore"}
CREDITED_ELEMENT_CATEGORIES = ("image", "shape", "table")

# Page list types in op 12 [12, page_id, index, list_type, props]: 0 = slides,
# 1 = layouts, 2 = masters. Only list 0 holds real slides.
SLIDE_LIST = 0

# Op codes (inferred; see FINDINGS.md).
OP_DELETE, OP_GROUP, OP_CREATE, OP_BATCH, OP_REPLACE_IMAGE = 0, 2, 3, 4, 9
OP_CREATE_PAGE, OP_DELETE_PAGE, OP_MOVE_PAGE = 12, 13, 14
OP_INSERT_TEXT, OP_DELETE_TEXT, OP_CREATE_TABLE, OP_SNAPSHOT = 15, 16, 22, 40


def flatten(op: Any) -> Iterable[list]:
    """Yield single ops from batches (op 4), snapshots (op 40) and plain lists of ops."""
    if not isinstance(op, list) or not op:
        return
    if isinstance(op[0], list):
        for sub in op:
            yield from flatten(sub)
    elif op[0] in (OP_BATCH, OP_SNAPSHOT) and len(op) > 1 and isinstance(op[1], list):
        yield from flatten(op[1])
    else:
        yield op


def iso_ms(ms: Optional[int]) -> str:
    if ms is None:
        return ""
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def count_words(text: str) -> int:
    return len([w for w in (text or "").split() if w])


def _uuid5(data: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, data))


def build_sessions(changelog: List[list]) -> Tuple[List[Dict[str, Any]], List[int]]:
    """Per-author sessions split after 30 min of that author's own inactivity.

    Returns (sessions, entry_session) where entry_session[i] is the session index
    of changelog[i]."""
    sessions: List[Dict[str, Any]] = []
    entry_session: List[int] = []
    current: Dict[str, int] = {}
    for entry in changelog:
        ts, author_id, revision = entry[1], entry[2] or "unknown", entry[3]
        idx = current.get(author_id)
        if idx is None or ts - sessions[idx]["end_ts"] >= SESSION_GAP_MS:
            idx = len(sessions)
            sessions.append({"author_id": author_id, "start_rev": revision, "end_rev": revision,
                             "start_ts": ts, "end_ts": ts})
            current[author_id] = idx
        else:
            sessions[idx]["end_rev"] = revision
            sessions[idx]["end_ts"] = ts
        entry_session.append(idx)
    return sessions, entry_session


class SlidesReplay:
    """Replays changelog ops, tagging every character and element with the
    session that added it, so credit can be measured at each session's end."""

    def __init__(self):
        self.page_lists: Dict[int, List[str]] = defaultdict(list)
        self.elements: Dict[str, Dict[str, Any]] = {}
        # (element_id, cell_key) -> list of [char, session_or_None, pasted]
        self.buffers: Dict[Tuple[str, str], List[list]] = {}
        self.touched: Dict[int, set] = defaultdict(set)      # session -> buffer keys
        self.created: Dict[int, List[str]] = defaultdict(list)  # session -> element ids
        self.replaced: Dict[int, set] = defaultdict(set)     # session -> image element ids
        self.op_counts: Counter = Counter()

    # ---- structure

    def alive_slides(self) -> set:
        return set(self.page_lists[SLIDE_LIST])

    def page_of(self, element_id: str) -> Optional[str]:
        seen = set()
        while element_id in self.elements and element_id not in seen:
            seen.add(element_id)
            el = self.elements[element_id]
            if el.get("deleted"):
                return None
            parent = el.get("parent")
            if parent is None or parent not in self.elements:
                return parent
            element_id = parent  # nested in a group
        return None

    # ---- ops

    def apply(self, op: list, session: Optional[int]):
        code = op[0]
        self.op_counts[code] += 1

        if code == OP_CREATE_PAGE and len(op) > 3 and isinstance(op[1], str):
            lst = self.page_lists[op[3] if isinstance(op[3], int) else SLIDE_LIST]
            index = op[2] if isinstance(op[2], int) else len(lst)
            lst.insert(min(max(index, 0), len(lst)), op[1])
        elif code == OP_DELETE_PAGE and len(op) > 2 and isinstance(op[1], int):
            lst = self.page_lists[op[2] if isinstance(op[2], int) else SLIDE_LIST]
            # [13, index, list_type, ?, page_id]. The index is sometimes off by one
            # (seen when many slides are deleted at once), so trust the page id.
            page_id = op[4] if len(op) > 4 and isinstance(op[4], str) else None
            if page_id in lst:
                lst.remove(page_id)
            elif 0 <= op[1] < len(lst):
                lst.pop(op[1])
        elif code == OP_MOVE_PAGE and len(op) > 2:
            lst = self.page_lists[op[3] if len(op) > 3 and isinstance(op[3], int) else SLIDE_LIST]
            if isinstance(op[1], int) and isinstance(op[2], int) and 0 <= op[1] < len(lst):
                lst.insert(op[2], lst.pop(op[1]))
        elif code == OP_CREATE and len(op) > 2 and isinstance(op[1], str):
            kind = op[2]
            category = KIND_CATEGORY.get(kind, "shape")  # unconfirmed codes count as shape
            if category == "shape" and "IMAGE" in json.dumps(op[4] if len(op) > 4 else None):
                category = "image"
            parent = op[5] if len(op) > 5 and isinstance(op[5], str) else None
            self.elements[op[1]] = {"category": category, "parent": parent, "session": session}
            if session is not None:
                self.created[session].append(op[1])
        elif code == OP_GROUP and len(op) > 2 and isinstance(op[1], str):
            parent = op[4] if len(op) > 4 and isinstance(op[4], str) else None
            self.elements[op[1]] = {"category": "group", "parent": parent, "session": session}
            for child in op[2] if isinstance(op[2], list) else []:
                if child in self.elements:
                    self.elements[child]["parent"] = op[1]
        elif code == OP_CREATE_TABLE and len(op) > 1 and isinstance(op[1], str):
            parent = next((x for x in reversed(op) if isinstance(x, str) and x != op[1]), None)
            self.elements[op[1]] = {"category": "table", "parent": parent, "session": session}
            if session is not None:
                self.created[session].append(op[1])
        elif code == OP_DELETE and len(op) > 1 and isinstance(op[1], list):
            for element_id in op[1]:
                if element_id in self.elements:
                    self.elements[element_id]["deleted"] = True
        elif code == OP_REPLACE_IMAGE and len(op) > 3 and isinstance(op[3], str):
            el = self.elements.get(op[3])
            if el and session is not None:
                el["category"] = "image"
                self.replaced[session].add(op[3])
        elif code == OP_INSERT_TEXT and len(op) > 4 and isinstance(op[4], str) and isinstance(op[1], str):
            key = (op[1], json.dumps(op[2]))
            buf = self.buffers.setdefault(key, [])
            at = min(max(op[3] if isinstance(op[3], int) else len(buf), 0), len(buf))
            pasted = len(op[4]) > PASTE_THRESHOLD
            buf[at:at] = [[ch, session, pasted] for ch in op[4]]
            if session is not None:
                self.touched[session].add(key)
        elif code == OP_DELETE_TEXT and len(op) > 4 and isinstance(op[1], str):
            key = (op[1], json.dumps(op[2]))
            buf = self.buffers.get(key)
            if buf is not None and isinstance(op[3], int) and isinstance(op[4], int):
                start = min(max(op[3], 0), len(buf))
                end = min(max(op[4], start), len(buf))  # half-open [start, end)
                del buf[start:end]

    # ---- credit at session end

    def credit(self, session: int) -> Dict[str, Dict[str, Any]]:
        """What this session added that still exists now, grouped by slide."""
        slides = self.alive_slides()
        out: Dict[str, Dict[str, Any]] = defaultdict(lambda: {
            "text_runs": [], "chars": 0, "pasted_chars": 0, "pasted_text": [],
            "element_counts": Counter()})

        for key in self.touched.get(session, ()):
            page = self.page_of(key[0])
            if page not in slides:
                continue
            runs, run, pasted_run = [], [], []
            for ch, owner, pasted in self.buffers.get(key, []):
                if owner == session:
                    run.append(ch)
                    if pasted:
                        pasted_run.append(ch)
                elif run:
                    runs.append("".join(run))
                    run = []
            if run:
                runs.append("".join(run))
            if not runs:
                continue
            slot = out[page]
            slot["text_runs"].extend(runs)
            slot["chars"] += sum(len(r) for r in runs)
            slot["pasted_chars"] += len(pasted_run)
            if pasted_run:
                slot["pasted_text"].append("".join(pasted_run))

        credited_elements = set()
        for element_id in list(self.created.get(session, [])) + sorted(self.replaced.get(session, ())):
            if element_id in credited_elements:
                continue
            el = self.elements.get(element_id) or {}
            if el.get("deleted") or el.get("category") not in CREDITED_ELEMENT_CATEGORIES:
                continue
            page = self.page_of(element_id)
            if page not in slides:
                continue
            credited_elements.add(element_id)
            out[page]["element_counts"][el["category"]] += 1
        return out


def changelog_to_contributions(data: Dict[str, Any], team_id: Optional[str] = None) -> Dict[str, Any]:
    """Main entry point. Returns {"contributions": [...], "summary": {...}}."""
    summary_in = data.get("summary") or {}
    deck_id = summary_in.get("docId") or "unknown_deck"
    deck_title = summary_in.get("title") or "Google Slides deck"
    deck_url = summary_in.get("url") or f"https://docs.google.com/presentation/d/{deck_id}/edit"
    user_map = (data.get("tiles") or {}).get("userMap") or {}
    changelog = [e for e in (data.get("changelog") or []) if isinstance(e, list) and len(e) > 3]

    def author_name(author_id: str) -> str:
        info = user_map.get(author_id) or {}
        return "Anonymous" if info.get("anonymous") else (info.get("name") or author_id)

    sessions, entry_session = build_sessions(changelog)
    ends_at: Dict[int, List[int]] = defaultdict(list)
    for idx, s in enumerate(sessions):
        ends_at[s["end_rev"]].append(idx)

    replay = SlidesReplay()
    credits: Dict[int, Dict[str, Dict[str, Any]]] = {}
    for entry, session in zip(changelog, entry_session):
        revision = entry[3]
        creditable = revision != 1 and entry[2] is not None  # revision 1 = starting content
        for op in flatten(entry[0]):
            replay.apply(op, session if creditable else None)
        for idx in ends_at.get(revision, ()):
            credits[idx] = replay.credit(idx)

    final_order = {slide_id: n for n, slide_id in enumerate(replay.page_lists[SLIDE_LIST], start=1)}

    contributions: List[Dict[str, Any]] = []
    for idx, session in enumerate(sessions):
        name = author_name(session["author_id"])
        for slide_id, slot in sorted((credits.get(idx) or {}).items()):
            text = "\n".join(r.strip() for r in slot["text_runs"] if r.strip())
            word_count = count_words(text)
            elements = {c: slot["element_counts"].get(c, 0) for c in CREDITED_ELEMENT_CATEGORIES}
            if word_count == 0 and not any(elements.values()):
                continue  # nothing that counts as content (e.g. only formatting)
            categories = (["text"] if word_count else []) + [c for c in CREDITED_ELEMENT_CATEGORIES if elements[c]]
            slide_number = final_order.get(slide_id)
            slide_label = f"Slide {slide_number}" if slide_number else "Deleted slide"
            pasted_text = " ".join(slot["pasted_text"])
            contributions.append({
                "contribution_id": _uuid5(f"{deck_id}:slides:{session['start_rev']}:{session['author_id']}:{slide_id}"),
                "login": name,
                "author": name,
                "timestamp": iso_ms(session["end_ts"]),
                "tool": TOOL,
                "metric": "revision",
                "title": f"{slide_label} - Revisions {session['start_rev']}-{session['end_rev']}",
                "text": text,
                "word_count": word_count,
                "team_id": team_id,
                "file": {"id": deck_id, "name": deck_title, "url": f"{deck_url.split('#')[0]}#slide=id.{slide_id}"},
                "slide_id": slide_id,
                "slide_number": slide_number,
                "categories": categories,
                "element_counts": elements,
                "char_count": slot["chars"],
                "pasted_char_count": slot["pasted_chars"],
                "pasted_word_count": count_words(pasted_text),
                "start_timestamp": iso_ms(session["start_ts"]),
                "revision_range": [session["start_rev"], session["end_rev"]],
            })

    contributions.sort(key=lambda c: (c["timestamp"], c["slide_number"] or 10**6))
    by_author = Counter(c["author"] for c in contributions)
    summary = {
        "deck_id": deck_id,
        "changelog_entries": len(changelog),
        "sessions": len(sessions),
        "contributions": len(contributions),
        "slides_in_final_deck": len(final_order),
        "slides_with_contributions": len({c["slide_id"] for c in contributions}),
        "words": sum(c["word_count"] for c in contributions),
        "elements": dict(sum((Counter(c["element_counts"]) for c in contributions), Counter())),
        "contributions_by_category": dict(Counter(cat for c in contributions for cat in c["categories"])),
        "contributions_by_author": dict(by_author),
    }
    return {"contributions": contributions, "summary": summary}


def main():
    parser = argparse.ArgumentParser(description="Convert a Google Slides changelog into VITALS contribution records.")
    parser.add_argument("changelog_json")
    parser.add_argument("--team-id", help="VITALS team ID to stamp on each record")
    parser.add_argument("--out", help="Output path (default: <input>.contributions.json next to the input)")
    args = parser.parse_args()

    in_path = Path(args.changelog_json)
    with in_path.open(encoding="utf-8") as f:
        data = json.load(f)
    result = changelog_to_contributions(data, team_id=args.team_id)

    out_path = Path(args.out) if args.out else in_path.with_suffix(".contributions.json")
    with out_path.open("w", encoding="utf-8") as f:
        json.dump(result, f, indent=1, ensure_ascii=False)

    s = result["summary"]
    print(f"{s['contributions']} contributions from {s['sessions']} sessions "
          f"across {s['slides_with_contributions']} of {s['slides_in_final_deck']} slides")
    print(f"words: {s['words']} | elements: {s['elements']} | by category: {s['contributions_by_category']}")
    print(f"Saved to {out_path}")


if __name__ == "__main__":
    sys.exit(main())
