"""
Unit tests for HintManager, backed by a real (temp-file) SessionStore so
the persistence and the escalation rules are tested together.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from socratic_engine.hint_manager import MAX_HINT_LEVEL, HintManager
from socratic_engine.session_store import SessionStore


class HintManagerTests(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        db_path = Path(self._tmpdir.name) / "test.db"
        self.store = SessionStore(db_path)
        self.hints = HintManager(self.store)
        self.session = self.store.create_session("math", "solve for x")

    def tearDown(self):
        self._tmpdir.cleanup()

    def test_new_session_starts_at_level_zero(self):
        self.assertEqual(self.hints.current_level(self.session["id"]), 0)

    def test_bump_increments_by_one_and_persists(self):
        level = self.hints.bump(self.session["id"])
        self.assertEqual(level, 1)
        self.assertEqual(self.hints.current_level(self.session["id"]), 1)

    def test_bump_is_capped_at_max_hint_level(self):
        for _ in range(MAX_HINT_LEVEL + 5):
            self.hints.bump(self.session["id"])
        self.assertEqual(self.hints.current_level(self.session["id"]), MAX_HINT_LEVEL)

    def test_reset_returns_to_zero(self):
        self.hints.bump(self.session["id"])
        self.hints.bump(self.session["id"])
        self.hints.reset(self.session["id"])
        self.assertEqual(self.hints.current_level(self.session["id"]), 0)

    def test_free_text_help_request_bumps_level_for_the_turn(self):
        level = self.hints.level_for_turn(self.session["id"], "I'm stuck, I don't know what to do")
        self.assertEqual(level, 1)
        self.assertEqual(self.hints.current_level(self.session["id"]), 1)

    def test_ordinary_message_does_not_bump_level(self):
        level = self.hints.level_for_turn(self.session["id"], "I think x equals 4 because...")
        self.assertEqual(level, 0)
        self.assertEqual(self.hints.current_level(self.session["id"]), 0)


if __name__ == "__main__":
    unittest.main()
