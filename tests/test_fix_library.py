"""Tests for the SQLite-backed FixLibrary."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from opentrace.fix_library import SEED_FIXES, FixLibrary, format_pr_markdown


class FixLibraryTests(unittest.TestCase):
    def test_seeds_bundled_entries_idempotently(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "fixes.db"
            lib = FixLibrary(db_path)
            total, local_count, _ = lib.stats()
            self.assertEqual(total, len(SEED_FIXES))
            self.assertEqual(local_count, 0)

            # Re-opening does not duplicate seed entries
            lib2 = FixLibrary(db_path)
            total2, _, _ = lib2.stats()
            self.assertEqual(total2, len(SEED_FIXES))

    def test_search_by_error_code_and_category(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lib = FixLibrary(Path(tmp) / "fixes.db")
            results = lib.search("0xc000007b")
            self.assertGreaterEqual(len(results), 1)
            self.assertEqual(results[0].id, "vcredist-0xc000007b-repair")

            net_results = lib.search("", category="Network")
            self.assertTrue(all(r.category == "Network" for r in net_results))

    def test_add_vote_worked_and_delete_local_fix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lib = FixLibrary(Path(tmp) / "fixes.db")
            created = lib.add_fix(
                title="Reset Thunderbolt dock firmware",
                category="Audio & USB",
                symptom="Monitor flickers when plugged into dock",
                cause="Stale Thunderbolt controller power state",
                steps=["Unplug dock", "Hold power 15s", "Reconnect"],
                tags=["thunderbolt", "dock"],
                error_codes=["code 43"],
            )
            self.assertEqual(created.source, "local")
            self.assertEqual(created.upvotes, 1)

            toggled = lib.toggle_upvote(created.id)
            assert toggled is not None
            self.assertEqual(toggled.upvotes, 0)
            self.assertFalse(toggled.user_voted)

            toggled_worked = lib.toggle_worked(created.id)
            assert toggled_worked is not None
            self.assertEqual(toggled_worked.worked_count, 0)

            # Cannot delete bundled seed fixes
            self.assertFalse(lib.delete_local_fix("ddu-gpu-black-screen"))
            # Can delete local fix
            self.assertTrue(lib.delete_local_fix(created.id))
            self.assertIsNone(lib.get(created.id))

    def test_format_pr_markdown(self) -> None:
        md = format_pr_markdown(SEED_FIXES[0])
        self.assertIn("### ", md)
        self.assertIn("**Steps:**", md)
        self.assertIn("1. ", md)


if __name__ == "__main__":
    unittest.main()
