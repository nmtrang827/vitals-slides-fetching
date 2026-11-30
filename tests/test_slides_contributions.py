"""Tests for scripts/vitals/slides_contributions.py (Slides changelog -> VITALS records).

Run: python -m unittest tests.test_slides_contributions -v
"""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts" / "vitals"))

import slides_contributions as sc  # noqa: E402

MIN = 60 * 1000
T0 = 1_772_400_000_000  # 2026-03-01


class ChangelogBuilder:
    """Builds a synthetic changelog: entries are [op, ts_ms, author_id, revision]."""

    def __init__(self):
        self.entries = []
        self.ts = T0

    def add(self, author, *ops, after_min=1):
        self.ts += after_min * MIN
        op = ops[0] if len(ops) == 1 else [4, list(ops)]
        self.entries.append([op, self.ts, author, len(self.entries) + 1])
        return self

    def data(self):
        return {
            "summary": {"docId": "deck1", "title": "Test deck"},
            "tiles": {"userMap": {"a": {"name": "Alice"}, "b": {"name": "Bob"}}},
            "changelog": self.entries,
        }


def slide(page_id, index):
    return [12, page_id, index, 0, [1, "theme", 2, "BLANK"]]


def text_box(element_id, page_id):
    return [3, element_id, 108, [1, 0, 0, 1, 0, 0], [], page_id]


def image(element_id, page_id):
    return [3, element_id, 3, [1, 0, 0, 1, 0, 0], [], page_id]


def insert(element_id, index, text):
    return [15, element_id, None, index, text]


def delete_text(element_id, start, end):
    return [16, element_id, None, start, end]


def base():
    """Revision 1: starting content (a slide with a text box), never credited."""
    b = ChangelogBuilder()
    b.add("a", slide("s1", 0), text_box("t0", "s1"), insert("t0", 0, "starting template text"))
    return b


def run(builder):
    return sc.changelog_to_contributions(builder.data(), team_id="team1")


class TestSlidesContributions(unittest.TestCase):

    def test_revision_1_is_not_credited(self):
        result = run(base())
        self.assertEqual(result["contributions"], [])

    def test_record_matches_vitals_docs_shape(self):
        b = base().add("a", text_box("t1", "s1"), insert("t1", 0, "hello world"))
        [c] = run(b)["contributions"]
        for key in ("contribution_id", "login", "author", "timestamp", "tool", "metric",
                    "title", "text", "word_count", "team_id", "file"):
            self.assertIn(key, c)
        self.assertEqual(c["tool"], "google_slides")
        self.assertEqual(c["metric"], "revision")
        self.assertEqual(c["author"], "Alice")
        self.assertEqual(c["team_id"], "team1")
        self.assertEqual(c["text"], "hello world")
        self.assertEqual(c["word_count"], 2)
        self.assertEqual(c["slide_number"], 1)
        self.assertTrue(c["title"].startswith("Slide 1 - Revisions"))

    def test_credit_survives_later_deletion_by_someone_else(self):
        b = base().add("a", text_box("t1", "s1"), insert("t1", 0, "keep my words"))
        b.add("b", delete_text("t1", 0, 13), after_min=60)
        [c] = run(b)["contributions"]
        self.assertEqual(c["author"], "Alice")
        self.assertEqual(c["word_count"], 3)

    def test_own_deletions_in_same_session_are_not_counted(self):
        b = base().add("a", text_box("t1", "s1"), insert("t1", 0, "draft text"))
        b.add("a", delete_text("t1", 0, 6))  # removes "draft "
        [c] = run(b)["contributions"]
        self.assertEqual(c["text"], "text")
        self.assertEqual(c["word_count"], 1)

    def test_delete_range_is_half_open(self):
        b = base().add("a", text_box("t1", "s1"), insert("t1", 0, "abcdef"))
        b.add("a", delete_text("t1", 2, 4))  # removes "cd"
        [c] = run(b)["contributions"]
        self.assertEqual(c["text"], "abef")

    def test_sessions_split_after_30_minutes_idle(self):
        b = base().add("a", text_box("t1", "s1"), insert("t1", 0, "first"))
        b.add("a", insert("t1", 5, " second"), after_min=31)
        contribs = run(b)["contributions"]
        self.assertEqual([c["text"] for c in contribs], ["first", "second"])

    def test_other_author_does_not_split_session(self):
        b = base().add("a", text_box("t1", "s1"), insert("t1", 0, "one"))
        b.add("b", text_box("t2", "s1"), insert("t2", 0, "bob"), after_min=10)
        b.add("a", insert("t1", 3, " two"), after_min=10)
        by_author = {c["author"]: c for c in run(b)["contributions"]}
        self.assertEqual(by_author["Alice"]["text"], "one two")
        self.assertEqual(by_author["Bob"]["text"], "bob")

    def test_one_session_on_two_slides_gives_two_contributions(self):
        b = base().add("a", slide("s2", 1), text_box("t1", "s1"), insert("t1", 0, "on one"),
                       text_box("t2", "s2"), insert("t2", 0, "on two"))
        contribs = run(b)["contributions"]
        self.assertEqual(sorted(c["slide_number"] for c in contribs), [1, 2])

    def test_images_count_groups_and_formatting_do_not(self):
        b = base().add("a", image("i1", "s1"))
        b.add("a", [2, "g1", ["i1"], [1, 0, 0, 1, 0, 0], "s1"])   # group
        b.add("a", [6, "i1", [1, 0, 0, 1, 5, 5]])                 # move
        [c] = run(b)["contributions"]
        self.assertEqual(c["categories"], ["image"])
        self.assertEqual(c["element_counts"], {"image": 1, "shape": 0, "table": 0})
        self.assertEqual(c["word_count"], 0)

    def test_formatting_only_session_is_skipped(self):
        b = base().add("b", [17, "t0", None, 0, 5, [8], [], [], 0], after_min=60)
        self.assertEqual(run(b)["contributions"], [])

    def test_element_deleted_in_same_session_is_not_credited(self):
        b = base().add("a", image("i1", "s1"))
        b.add("a", [0, ["i1"]])
        self.assertEqual(run(b)["contributions"], [])

    def test_slide_numbers_follow_final_order_and_delete_by_id(self):
        b = base().add("a", slide("s2", 1), slide("s3", 2))
        b.add("a", [13, 1, 0, None, "s2"])           # delete s2 by id
        b.add("a", [14, 1, 0, 0])                    # move s3 to the front
        b.add("a", text_box("t3", "s3"), insert("t3", 0, "moved"))
        [c] = run(b)["contributions"]
        self.assertEqual(c["slide_id"], "s3")
        self.assertEqual(c["slide_number"], 1)
        self.assertEqual(run(b)["summary"]["slides_in_final_deck"], 2)

    def test_text_on_deleted_slide_is_not_credited(self):
        b = base().add("a", slide("s2", 1), text_box("t2", "s2"), insert("t2", 0, "gone soon"))
        b.add("a", [13, 1, 0, None, "s2"])
        self.assertEqual(run(b)["contributions"], [])

    def test_long_inserts_count_as_pasted(self):
        pasted = "this sentence is longer than twenty five characters"
        b = base().add("a", text_box("t1", "s1"), insert("t1", 0, pasted))
        [c] = run(b)["contributions"]
        self.assertEqual(c["pasted_word_count"], c["word_count"])

    def test_notes_and_layout_pages_are_not_credited(self):
        b = base().add("a", [12, "layout1", 0, 1, []], text_box("t1", "layout1"),
                       insert("t1", 0, "layout text"), text_box("t2", "s1:notes"),
                       insert("t2", 0, "speaker notes"))
        self.assertEqual(run(b)["contributions"], [])

    def test_ids_are_stable_between_runs(self):
        b = base().add("a", text_box("t1", "s1"), insert("t1", 0, "same"))
        self.assertEqual(run(b)["contributions"][0]["contribution_id"],
                         run(b)["contributions"][0]["contribution_id"])

    def test_redacted_sample_changelog(self):
        path = ROOT / "spikes" / "slides-history-spike" / "examples" / "changelog-sample.json"
        with path.open(encoding="utf-8") as f:
            result = sc.changelog_to_contributions(json.load(f))
        by_author = {c["author"]: c for c in result["contributions"]}
        self.assertEqual(set(by_author), {"Editor A", "Editor B"})
        self.assertEqual(by_author["Editor A"]["categories"], ["text", "image", "shape"])
        self.assertEqual(by_author["Editor B"]["categories"], ["text"])


if __name__ == "__main__":
    unittest.main()
