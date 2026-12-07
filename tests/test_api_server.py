"""Automated tests for FastAPI Slides Ingestion Router."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from fastapi import HTTPException

from scripts.pipeline.api_router import (
    ChangelogUploadRequest,
    ExtractSlidesRequest,
    extract_from_url,
    health_check,
    get_slides_reflections,
    upload_changelog,
)
from scripts.pipeline.live_extractor import parse_presentation_id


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

    def test_parse_presentation_id(self):
        self.assertEqual(
            parse_presentation_id("https://docs.google.com/presentation/d/1n-UtYz_pCoUk_fPlTmf58mQdPUgFMrcWBX2Kwaxlxy8/edit#slide=id.p"),
            "1n-UtYz_pCoUk_fPlTmf58mQdPUgFMrcWBX2Kwaxlxy8",
        )
        self.assertEqual(
            parse_presentation_id("1n-UtYz_pCoUk_fPlTmf58mQdPUgFMrcWBX2Kwaxlxy8"),
            "1n-UtYz_pCoUk_fPlTmf58mQdPUgFMrcWBX2Kwaxlxy8",
        )
        with self.assertRaises(ValueError):
            parse_presentation_id("https://example.com/not-a-slides-url")

    def test_extract_from_url_end_to_end_mocked_google_apis(self):
        mock_presentation = {
            "presentationId": "demo_doc_abc12345",
            "title": "Demo Live Deck",
            "slides": [{"objectId": "slide_1", "pageElements": []}],
            "layouts": [],
            "masters": [],
        }
        mock_activities = {
            "activities": [
                {
                    "timestamp": "2026-12-01T15:00:00Z",
                    "primaryActionDetail": {"edit": {}},
                    "actors": [{"user": {"knownUser": {"personName": "people/999"}}}],
                }
            ]
        }
        mock_revisions = {
            "revisions": [
                {
                    "id": "10",
                    "modifiedTime": "2026-12-01T15:00:02Z",
                    "lastModifyingUser": {"displayName": "Maya Demo"},
                }
            ]
        }
        mock_permissions = {"permissions": [{"id": "perm1", "displayName": "Maya Demo", "role": "owner"}]}

        def fake_build(service_name, version, **_kwargs):
            svc = MagicMock()
            if service_name == "slides":
                svc.presentations.return_value.get.return_value.execute.return_value = mock_presentation
            elif service_name == "driveactivity":
                svc.activity.return_value.query.return_value.execute.return_value = mock_activities
            elif service_name == "drive":
                svc.revisions.return_value.list.return_value.execute.return_value = mock_revisions
                svc.permissions.return_value.list.return_value.execute.return_value = mock_permissions
            elif service_name == "admin":
                svc.users.return_value.get.return_value.execute.side_effect = RuntimeError("not domain user")
            return svc

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            with patch("scripts.pipeline.live_extractor.authenticate", return_value=MagicMock()), \
                 patch("scripts.pipeline.live_extractor.build", side_effect=fake_build), \
                 patch("scripts.pipeline.api_router.CACHE_DIR", tmp_path):
                res = extract_from_url(
                    ExtractSlidesRequest(
                        team_id="url_demo_team",
                        presentation_url="https://docs.google.com/presentation/d/demo_doc_abc12345/edit",
                    )
                )
                self.assertEqual(res["status"], "success")
                self.assertEqual(res["doc_id"], "demo_doc_abc12345")
                self.assertEqual(res["presentation_title"], "Demo Live Deck")
                self.assertIn("Maya Demo", res["summary"])
                self.assertTrue((tmp_path / "presentation_raw_demo_doc_abc12345.json").exists())

                ref_data = get_slides_reflections(team_id="url_demo_team")
                self.assertIn("Maya Demo", ref_data["summary"])
                self.assertEqual(ref_data["summary"]["Maya Demo"]["sessions"], 1)
                self.assertEqual(len(ref_data["timeline"]), 1)

    def test_extract_from_url_invalid_url_raises_400(self):
        with self.assertRaises(HTTPException) as ctx:
            extract_from_url(ExtractSlidesRequest(team_id="t_bad", presentation_url="bad"))
        self.assertEqual(ctx.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
