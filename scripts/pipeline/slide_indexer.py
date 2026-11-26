"""Slide Indexer for Google Slides Integration.

Classifies and maps Google Slides pages (content slides, layouts, masters, speaker notes,
and deleted slides) using official Slides API metadata.
"""

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set


@dataclass
class SlideInfo:
    slide_index: int
    slide_id: str
    element_count: int
    title_preview: str
    notes_page_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PageClassification:
    raw_page_id: Optional[str]
    page_type: str  # content_slide, speaker_notes, layout, master, notes_master, deleted_slide, unclassified
    slide_id: Optional[str] = None
    slide_index: Optional[int] = None
    is_content_slide: bool = False
    is_notes: bool = False
    notes_parent_slide_id: Optional[str] = None
    title: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _extract_text_preview(elements: List[Dict[str, Any]], max_len: int = 60) -> str:
    """Extracts a short text preview from slide page elements to serve as a slide label."""
    for pe in elements or []:
        shape = pe.get("shape")
        if shape:
            for te in (shape.get("text") or {}).get("textElements", []):
                content = (te.get("textRun") or {}).get("content", "").strip()
                if content:
                    clean = " ".join(content.split())
                    if len(clean) > max_len:
                        return clean[: max_len - 1] + "…"
                    return clean
    return "(untitled slide)"


class SlideIndexer:
    """Indexes presentation structure from official Slides API metadata."""

    def __init__(self):
        self.presentation_id: Optional[str] = None
        self.title: str = "(untitled presentation)"
        self.content_slides: List[SlideInfo] = []
        self._slide_by_id: Dict[str, SlideInfo] = {}
        self._slide_by_notes_id: Dict[str, SlideInfo] = {}
        self.layout_ids: Set[str] = set()
        self.master_ids: Set[str] = set()
        self.notes_master_ids: Set[str] = {"n"}
        self.known_deleted_slide_ids: Set[str] = set()
        self.source_status: str = "uninitialized"  # loaded, missing, empty, malformed
        self.source_error: Optional[str] = None

    def load_presentation_metadata(self, presentation_path_or_dict: Any):
        """Loads and indexes presentation metadata from JSON file or dictionary."""
        data = None
        if isinstance(presentation_path_or_dict, (str, Path)):
            path = Path(presentation_path_or_dict)
            if not path.exists():
                self.source_status = "missing"
                self.source_error = f"Presentation metadata file not found: {path}"
                return
            try:
                if path.stat().st_size == 0:
                    self.source_status = "empty"
                    self.source_error = f"Presentation metadata file is empty (0 bytes): {path}"
                    return
                with path.open("r", encoding="utf-8") as f:
                    data = json.load(f)
            except json.JSONDecodeError as err:
                self.source_status = "malformed"
                self.source_error = f"Malformed JSON in presentation file {path}: {err}"
                return
            except Exception as err:
                self.source_status = "error"
                self.source_error = f"Error reading presentation file {path}: {err}"
                return
        elif isinstance(presentation_path_or_dict, dict):
            data = presentation_path_or_dict
        else:
            self.source_status = "malformed"
            self.source_error = "Expected Path, str, or dict for presentation metadata"
            return

        if not isinstance(data, dict):
            self.source_status = "malformed"
            self.source_error = "Presentation metadata is not a JSON object"
            return

        self.presentation_id = data.get("presentationId")
        self.title = data.get("title", "(untitled presentation)")
        self.source_status = "loaded"

        # 1. Content Slides
        self.content_slides.clear()
        self._slide_by_id.clear()
        self._slide_by_notes_id.clear()

        for idx, slide in enumerate(data.get("slides", []), start=1):
            slide_id = slide.get("objectId")
            if not slide_id:
                continue

            elements = slide.get("pageElements", [])
            title = _extract_text_preview(elements)

            notes_prop = (slide.get("slideProperties") or {}).get("notesPage") or {}
            notes_page_id = notes_prop.get("objectId")

            info = SlideInfo(
                slide_index=idx,
                slide_id=slide_id,
                element_count=len(elements),
                title_preview=title,
                notes_page_id=notes_page_id,
            )
            self.content_slides.append(info)
            self._slide_by_id[slide_id] = info

            # Map both exact notesPage objectId and conventional "{slide_id}:notes"
            if notes_page_id:
                self._slide_by_notes_id[notes_page_id] = info
            self._slide_by_notes_id[f"{slide_id}:notes"] = info

        # 2. Layouts
        self.layout_ids = {
            l.get("objectId") for l in data.get("layouts", []) if isinstance(l, dict) and l.get("objectId")
        }

        # 3. Masters
        self.master_ids = {
            m.get("objectId") for m in data.get("masters", []) if isinstance(m, dict) and m.get("objectId")
        }

        # 4. Notes Master
        nm = data.get("notesMaster")
        if isinstance(nm, dict) and nm.get("objectId"):
            self.notes_master_ids.add(nm["objectId"])

    def register_deleted_slide(self, slide_id: str):
        """Registers a known historical slide ID that was subsequently deleted."""
        if slide_id and slide_id not in self._slide_by_id:
            self.known_deleted_slide_ids.add(slide_id)

    def classify_page(self, page_id: Optional[str]) -> PageClassification:
        """Classifies a page ID from changelog or activity into its semantic role."""
        if not page_id:
            return PageClassification(
                raw_page_id=None,
                page_type="unclassified",
                is_content_slide=False,
            )

        page_str = str(page_id).strip()

        # 1. Direct Content Slide
        if page_str in self._slide_by_id:
            info = self._slide_by_id[page_str]
            return PageClassification(
                raw_page_id=page_str,
                page_type="content_slide",
                slide_id=info.slide_id,
                slide_index=info.slide_index,
                is_content_slide=True,
                is_notes=False,
                title=info.title_preview,
            )

        # 2. Speaker Notes Page
        if page_str in self._slide_by_notes_id:
            info = self._slide_by_notes_id[page_str]
            return PageClassification(
                raw_page_id=page_str,
                page_type="speaker_notes",
                slide_id=info.slide_id,
                slide_index=info.slide_index,
                is_content_slide=False,
                is_notes=True,
                notes_parent_slide_id=info.slide_id,
                title=f"Notes for Slide {info.slide_index} ({info.title_preview})",
            )

        if page_str.endswith(":notes"):
            parent_id = page_str[:-6]
            if parent_id in self._slide_by_id:
                info = self._slide_by_id[parent_id]
                return PageClassification(
                    raw_page_id=page_str,
                    page_type="speaker_notes",
                    slide_id=info.slide_id,
                    slide_index=info.slide_index,
                    is_content_slide=False,
                    is_notes=True,
                    notes_parent_slide_id=info.slide_id,
                    title=f"Notes for Slide {info.slide_index} ({info.title_preview})",
                )

        # 3. Layout Template
        if page_str in self.layout_ids:
            return PageClassification(
                raw_page_id=page_str,
                page_type="layout",
                is_content_slide=False,
            )

        # 4. Master Slide
        if page_str in self.master_ids:
            return PageClassification(
                raw_page_id=page_str,
                page_type="master",
                is_content_slide=False,
            )

        # 5. Notes Master
        if page_str in self.notes_master_ids:
            return PageClassification(
                raw_page_id=page_str,
                page_type="notes_master",
                is_content_slide=False,
            )

        # 6. Known Deleted Slide
        if page_str in self.known_deleted_slide_ids:
            return PageClassification(
                raw_page_id=page_str,
                page_type="deleted_slide",
                is_content_slide=False,
            )

        # 7. Fallback for dynamically inferred slides when official metadata is uninitialized
        if self.source_status != "loaded" and (page_str.startswith("p") or page_str.startswith("slide") or page_str.startswith("g")):
            idx = len(self.content_slides) + 1
            info = SlideInfo(
                slide_index=idx,
                slide_id=page_str,
                element_count=1,
                title_preview=f"Slide {idx}",
                notes_page_id=f"{page_str}:notes"
            )
            self.content_slides.append(info)
            self._slide_by_id[page_str] = info
            self._slide_by_notes_id[f"{page_str}:notes"] = info
            return PageClassification(
                raw_page_id=page_str,
                page_type="content_slide",
                slide_id=page_str,
                slide_index=idx,
                is_content_slide=True,
                is_notes=False,
                title=f"Slide {idx}",
            )

        # 8. Unclassified or unknown page
        return PageClassification(
            raw_page_id=page_str,
            page_type="unclassified",
            is_content_slide=False,
        )

    def get_slide_list(self) -> List[SlideInfo]:
        return list(self.content_slides)
