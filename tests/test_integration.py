"""Integration Test Suite for Google Slides Analytics Pipeline.

Validates contributor matching, slide classification, timestamp normalization,
decoder limitation adjustments, standard & detailed analytics modes, and constraint compliance.
"""

import json
import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
PIPELINE_DIR = ROOT_DIR / "scripts" / "pipeline"

for p in [str(ROOT_DIR), str(PIPELINE_DIR)]:
    if p not in sys.path:
        sys.path.insert(0, p)

from scripts.pipeline.analytics_engine import AnalyticsEngine, EXPERIMENTAL_WARNING
from scripts.pipeline.identity_resolver import ContributorProfile, IdentityResolver
from scripts.pipeline.normalize_events import EventNormalizer, NormalizedEvent, normalize_iso_timestamp
from scripts.pipeline.slide_indexer import PageClassification, SlideIndexer


class TestIdentityResolver(unittest.TestCase):
    def setUp(self):
        self.resolver = IdentityResolver()

    def test_hovercard_to_person_resource_matching(self):
        """Verify changelog peopleHovercardId links to Google Activity API people/{id}."""
        # 1. Register Activity API contributor
        self.resolver._register_or_update(
            person_id="people/110347170554582980428",
            display_name="Keshat Mehra",
            status="resolved",
            source="contributors",
        )
        # 2. Register changelog userMap entry with hovercard
        self.resolver.load_changelog_usermap({
            "16360929621733920893": {
                "name": "Keshat Mehra",
                "peopleHovercardId": "110347170554582980428",
                "anonymous": False,
            }
        })
        # 3. Resolve using internal changelog user ID
        profile = self.resolver.resolve_author("16360929621733920893")
        self.assertEqual(profile.canonical_id, "people/110347170554582980428")
        self.assertEqual(profile.display_name, "Keshat Mehra")
        self.assertEqual(profile.identity_status, "resolved")

    def test_name_matching_fallback(self):
        """Verify name-based resolution works when person ID is not yet available."""
        self.resolver._register_or_update(
            display_name="Alexander Blander",
            status="partially_resolved",
            source="permissions",
        )
        profile = self.resolver.resolve_author("alexander blander ")
        self.assertEqual(profile.display_name, "Alexander Blander")

    def test_unresolved_and_anonymous_contributors(self):
        """Verify unknown or anonymous authors do not raise errors and are preserved."""
        # Anonymous userMap entry
        self.resolver.load_changelog_usermap({
            "99999": {"name": None, "anonymous": True}
        })
        anon_profile = self.resolver.resolve_author("99999")
        self.assertTrue(anon_profile.is_anonymous)
        self.assertEqual(anon_profile.display_name, "Anonymous")

        # Completely unknown author
        unresolved = self.resolver.resolve_author("ghost_editor_123")
        self.assertEqual(unresolved.identity_status, "unresolved")
        self.assertEqual(unresolved.canonical_id, "unresolved:ghost_editor_123")


class TestSlideIndexer(unittest.TestCase):
    def setUp(self):
        self.indexer = SlideIndexer()
        # Mock presentation metadata with 2 slides, 1 layout, 1 master, 1 notes master
        self.mock_pres = {
            "presentationId": "test_deck_101",
            "title": "Unit Test Deck",
            "slides": [
                {
                    "objectId": "slide_1",
                    "pageElements": [{"shape": {"text": {"textElements": [{"textRun": {"content": "Intro Slide"}}]}}}],
                    "slideProperties": {"notesPage": {"objectId": "notes_page_1"}},
                },
                {
                    "objectId": "slide_2",
                    "pageElements": [{"shape": {"text": {"textElements": [{"textRun": {"content": "Body Slide"}}]}}}],
                },
            ],
            "layouts": [{"objectId": "layout_title_and_body"}],
            "masters": [{"objectId": "master_1"}],
            "notesMaster": {"objectId": "notes_master_page"},
        }
        self.indexer.load_presentation_metadata(self.mock_pres)
        self.indexer.register_deleted_slide("deleted_slide_99")

    def test_slide_classification(self):
        # 1. Content slide
        c1 = self.indexer.classify_page("slide_1")
        self.assertEqual(c1.page_type, "content_slide")
        self.assertEqual(c1.slide_index, 1)
        self.assertTrue(c1.is_content_slide)
        self.assertEqual(c1.title, "Intro Slide")

        # 2. Speaker notes (via explicit notesPage objectId and conventional :notes)
        n1 = self.indexer.classify_page("notes_page_1")
        self.assertEqual(n1.page_type, "speaker_notes")
        self.assertTrue(n1.is_notes)
        self.assertEqual(n1.slide_index, 1)

        n2 = self.indexer.classify_page("slide_2:notes")
        self.assertEqual(n2.page_type, "speaker_notes")
        self.assertEqual(n2.slide_index, 2)

        # 3. Layout template
        l1 = self.indexer.classify_page("layout_title_and_body")
        self.assertEqual(l1.page_type, "layout")
        self.assertFalse(l1.is_content_slide)

        # 4. Master slide
        m1 = self.indexer.classify_page("master_1")
        self.assertEqual(m1.page_type, "master")
        self.assertFalse(m1.is_content_slide)

        # 5. Notes master
        nm1 = self.indexer.classify_page("notes_master_page")
        self.assertEqual(nm1.page_type, "notes_master")
        self.assertFalse(nm1.is_content_slide)

        # 6. Deleted slide
        d1 = self.indexer.classify_page("deleted_slide_99")
        self.assertEqual(d1.page_type, "deleted_slide")
        self.assertFalse(d1.is_content_slide)

        # 7. Unclassified page
        u1 = self.indexer.classify_page("unknown_random_page")
        self.assertEqual(u1.page_type, "unclassified")


class TestNormalizationAndAdjustments(unittest.TestCase):
    def setUp(self):
        self.resolver = IdentityResolver()
        self.indexer = SlideIndexer()
        self.indexer.load_presentation_metadata({
            "presentationId": "test_deck",
            "slides": [{"objectId": "slide_1"}],
        })
        self.normalizer = EventNormalizer(self.resolver, self.indexer)

    def test_timestamp_normalization(self):
        # Millisecond timestamp
        ts_ms = 1764898605372
        iso_ms = normalize_iso_timestamp(ts_ms)
        self.assertEqual(iso_ms, "2025-12-05T01:36:45.372000Z")

        # Range timestamp string
        ts_range = "2025-12-05T01:36:45.372Z - 2025-12-05T01:40:00.000Z"
        iso_range = normalize_iso_timestamp(ts_range)
        self.assertEqual(iso_range, "2025-12-05T01:36:45.372000Z")

        # None / empty
        self.assertIsNone(normalize_iso_timestamp(None))

    def test_text_deletion_off_by_one_adjustment(self):
        """Verify decoder off-by-one text deletion calculation is corrected."""
        decoded_mock = {
            "sessions": [
                {
                    "author": "Darsh Poddar",
                    "page": "slide_1",
                    "element": "el_1",
                    "category": "text",
                    "start": 1764898605372,
                    "first_revision": 56,
                    "actions": {"delete_text": 1, "insert_text": 1},
                    "chars_added": 1,
                    "chars_removed": 5,  # Raw overcounted value (4 + 1)
                }
            ]
        }
        events = self.normalizer.normalize_changelog_decoded(decoded_mock)
        self.assertEqual(len(events), 1)
        ev = events[0]
        self.assertEqual(ev.details["chars_removed_raw"], 5)
        # Adjusted: 5 - 1 delete action = 4 characters
        self.assertEqual(ev.details["chars_removed_adjusted"], 4)

    def test_revision_1_setup_isolation(self):
        """Verify Revision 1 sessions are tagged with is_initial_setup = True."""
        decoded_mock = {
            "sessions": [
                {"author": "Keshat Mehra", "page": "slide_1", "start": 1764898605372, "first_revision": 1, "actions": {"create": 1}},
                {"author": "Keshat Mehra", "page": "slide_1", "start": 1764898905372, "first_revision": 2, "actions": {"insert_text": 1}},
            ]
        }
        events = self.normalizer.normalize_changelog_decoded(decoded_mock)
        self.assertTrue(events[0].is_initial_setup)
        self.assertFalse(events[1].is_initial_setup)


class TestAnalyticsModes(unittest.TestCase):
    def setUp(self):
        self.resolver = IdentityResolver()
        self.indexer = SlideIndexer()
        self.indexer.load_presentation_metadata({
            "presentationId": "p123",
            "title": "Sample Deck",
            "slides": [{"objectId": "slide_1", "pageElements": []}],
        })
        self.engine = AnalyticsEngine(self.resolver, self.indexer)

    def test_standard_analytics_independent_of_changelog(self):
        """Verify standard analytics runs with zero changelog events."""
        official_events = [
            NormalizedEvent(
                event_id="act_1",
                presentation_id="p123",
                slide_id=None,
                slide_index=None,
                page_type="presentation",
                element_id=None,
                editor_id="people/1001",
                editor_name="Alice Student",
                timestamp="2025-12-05T12:00:00Z",
                revision_id=None,
                event_type="edit",
                category="presentation",
                source="drive_activity_api",
                confidence="standard",
            )
        ]
        result = self.engine.generate_standard_analytics(official_events)
        self.assertEqual(result["mode"], "standard")
        self.assertEqual(result["confidence"], "standard")
        self.assertEqual(result["activity_summary"]["total_edit_records"], 1)
        self.assertEqual(len(result["contributors"]), 1)
        self.assertEqual(result["contributors"][0]["display_name"], "Alice Student")

    def test_detailed_analytics_missing_changelog_graceful_fallback(self):
        """Verify detailed mode falls back gracefully when changelog is absent."""
        official_events = [
            NormalizedEvent(
                event_id="act_1",
                presentation_id="p123",
                slide_id=None,
                slide_index=None,
                page_type="presentation",
                element_id=None,
                editor_id="people/1001",
                editor_name="Alice Student",
                timestamp="2025-12-05T12:00:00Z",
                revision_id=None,
                event_type="edit",
                category="presentation",
                source="drive_activity_api",
                confidence="standard",
            )
        ]
        result = self.engine.generate_detailed_analytics(official_events)
        self.assertEqual(result["mode"], "detailed")
        self.assertEqual(result["changelog_status"], "unavailable")
        self.assertIn("standard_analytics", result)
        self.assertIn(EXPERIMENTAL_WARNING, result["disclaimer"])

    def test_non_evaluative_constraints(self):
        """Verify that outputs contain NO contribution scores, weights, or rankings."""
        official_events = [
            NormalizedEvent(
                event_id="act_1",
                presentation_id="p123",
                slide_id=None,
                slide_index=None,
                page_type="presentation",
                element_id=None,
                editor_id="people/1001",
                editor_name="Alice Student",
                timestamp="2025-12-05T12:00:00Z",
                revision_id=None,
                event_type="edit",
                category="presentation",
                source="drive_activity_api",
                confidence="standard",
            )
        ]
        std = self.engine.generate_standard_analytics(official_events)
        det = self.engine.generate_detailed_analytics(official_events)

        prohibited_words = ["score", "rank", "ranking", "weight", "effort_percentage", "grade"]
        for p in prohibited_words:
            self.assertNotIn(p, json.dumps(std).lower())
            self.assertNotIn(p, json.dumps(det).lower())


class TestEndToEndPresentationDataset(unittest.TestCase):
    """End-to-end integration test against the real repository datasets."""

    def test_full_pipeline_run(self):
        pres_path = Path("output/presentation_raw.json")
        chg_decoded_path = Path("spikes/slides-history-spike/data/slides-changelog.decoded.json")
        chg_raw_path = Path("spikes/slides-history-spike/data/slides-changelog.json")

        if not pres_path.exists() or not chg_decoded_path.exists():
            self.skipTest("Real deck dataset files not found; skipping end-to-end test.")

        resolver = IdentityResolver()
        resolver.load_official_metadata(
            contributors_path="output/contributors.json",
            actor_profiles_path="output/actor_profiles.json",
            permissions_path="output/permissions_raw.json",
            revisions_path="output/revisions_raw.json",
        )

        indexer = SlideIndexer()
        indexer.load_presentation_metadata(pres_path)
        indexer.register_deleted_slide("g38ca0c9792d_1_10")

        if chg_raw_path.exists():
            with chg_raw_path.open("r", encoding="utf-8") as f:
                cl = json.load(f)
                resolver.load_changelog_usermap(cl.get("tiles", {}).get("userMap", {}))

        normalizer = EventNormalizer(resolver, indexer)
        normalizer.normalize_activity_api("output/activity_raw.json")
        normalizer.normalize_revisions_api("output/revisions_raw.json")
        normalizer.normalize_changelog_decoded(chg_decoded_path)

        engine = AnalyticsEngine(resolver, indexer)
        std = engine.generate_standard_analytics(normalizer.events)
        det = engine.generate_detailed_analytics(normalizer.events)

        # 1. Slide counts
        self.assertEqual(std["presentation"]["slide_count"], 17)
        self.assertEqual(len(indexer.layout_ids), 11)

        # 2. Contributor resolution
        resolved_count = sum(1 for c in resolver.get_all_profiles() if c.identity_status == "resolved")
        self.assertGreaterEqual(resolved_count, 7)

        # 3. Setup vs Active Collaboration
        self.assertEqual(det["experimental_details"]["setup_template_sessions"], 161)
        self.assertEqual(det["experimental_details"]["active_collaboration_sessions"], 107)

        # 4. Keshat Mehra active sessions
        keshat_detailed = next(
            cd for cd in det["experimental_details"]["contributor_detailed_activity"]
            if cd["display_name"] == "Keshat Mehra"
        )
        self.assertEqual(keshat_detailed["content_slide_sessions"], 5)
        self.assertEqual(keshat_detailed["speaker_notes_sessions"], 10)


class TestInputValidationAndRobustness(unittest.TestCase):
    """Tests handling of missing, empty, and malformed files, plus missing sources."""

    def setUp(self):
        self.tmp_dir = Path("output_test_val")
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        self.empty_file = self.tmp_dir / "empty.json"
        self.empty_file.write_text("", encoding="utf-8")
        self.malformed_file = self.tmp_dir / "malformed.json"
        self.malformed_file.write_text("{ unclosed json: [", encoding="utf-8")

    def tearDown(self):
        import shutil
        if self.tmp_dir.exists():
            shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_slide_indexer_empty_and_malformed(self):
        indexer = SlideIndexer()
        indexer.load_presentation_metadata(self.empty_file)
        self.assertEqual(indexer.source_status, "empty")
        self.assertEqual(len(indexer.content_slides), 0)

        indexer.load_presentation_metadata(self.malformed_file)
        self.assertEqual(indexer.source_status, "malformed")

        indexer.load_presentation_metadata("non_existent_file.json")
        self.assertEqual(indexer.source_status, "missing")

    def test_identity_resolver_empty_and_malformed(self):
        resolver = IdentityResolver()
        resolver.load_official_metadata(
            contributors_path=self.empty_file,
            actor_profiles_path=self.malformed_file,
            permissions_path="non_existent.json",
            revisions_path=self.empty_file,
        )
        self.assertGreater(len(resolver.source_warnings), 0)

    def test_normalizer_empty_and_malformed(self):
        resolver = IdentityResolver()
        indexer = SlideIndexer()
        norm = EventNormalizer(resolver, indexer)
        self.assertEqual(norm.normalize_activity_api(self.empty_file), [])
        self.assertEqual(norm.normalize_revisions_api(self.malformed_file), [])
        self.assertEqual(norm.normalize_changelog_decoded(self.empty_file), [])

    def test_data_notices_when_official_sources_missing(self):
        resolver = IdentityResolver()
        indexer = SlideIndexer()
        engine = AnalyticsEngine(resolver, indexer)
        source_status = {
            "presentation_raw": "loaded",
            "drive_activity_api": "missing",
            "drive_revisions_api": "missing",
        }
        res = engine.generate_standard_analytics([], source_status=source_status)
        self.assertGreater(len(res["data_notices"]), 0)
        self.assertIn("Drive Activity API data is missing", res["data_notices"][0])


if __name__ == "__main__":
    unittest.main()
