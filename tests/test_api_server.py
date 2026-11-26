"""Automated tests for FastAPI Slides Ingestion Router."""

import unittest
from scripts.pipeline.api_router import (
    ChangelogUploadRequest,
    health_check,
    get_slides_reflections,
    upload_changelog,
)


class TestSlidesAPIRouter(unittest.TestCase):
    def test_health_check(self):
        res = health_check()
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["service"], "vitals-slides-pipeline")

    def test_get_default_reflections(self):
        res = get_slides_reflections(team_id="demo_team_nonexistent_123")
        self.assertIn("summary", res)
        self.assertIn("timeline", res)
        self.assertIn("Darsh Poddar", res["summary"])

    def test_upload_changelog_end_to_end(self):
        # Sample changelog ops simulating Option A client extraction
        sample_payload = {
            "summary": {
                "docId": "test_presentation_123",
                "title": "Group Presentation Test",
            },
            "tiles": {
                "userMap": {
                    "user_a": {"name": "Alice Tester", "anonymous": False},
                    "user_b": {"name": "Bob Builder", "anonymous": False},
                }
            },
            "changelog": [
                # [op, ts, author_id, revision]
                [[12, "p5", None, None, None], 1700000000000, "user_a", 2],
                [[3, "shape_1", 108, None, None, "p5"], 1700000001000, "user_a", 3],
                [[15, "shape_1", 0, 0, "Hello World from Alice"], 1700000002000, "user_a", 4],
                [[3, "shape_2", 3, None, None, "p5"], 1700000005000, "user_b", 5],
            ],
        }

        req = ChangelogUploadRequest(
            team_id="test_unit_team",
            doc_id="test_presentation_123",
            payload=sample_payload,
        )

        # 1. Process upload
        res = upload_changelog(req)
        self.assertEqual(res["status"], "success")
        self.assertEqual(res["team_id"], "test_unit_team")
        self.assertEqual(res["doc_id"], "test_presentation_123")
        self.assertIn("Alice Tester", res["summary"])

        # 2. Query reflections endpoint to verify live caching
        ref_data = get_slides_reflections(team_id="test_unit_team")
        self.assertIn("Alice Tester", ref_data["summary"])
        self.assertGreater(ref_data["summary"]["Alice Tester"]["sessions"], 0)


if __name__ == "__main__":
    unittest.main()
