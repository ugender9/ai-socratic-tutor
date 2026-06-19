"""
hint_manager.py
----------------
Owns the rule for *when* a session's hint level climbs.

Hint level is part of the pedagogy, not just UI state: prompts.py reads it
to decide how concrete the next question is allowed to be (see
HINT_LEVELS). It only ever moves up by one step at a time, and only on an
explicit signal -- either the student presses "I'm stuck" in the UI, or
their free-text message reads like a request for help. It resets to 0
whenever the topic changes (a new session) or the student is told the
answer was correct, since a new step starts a new climb from scratch.
"""

from __future__ import annotations

import re

MAX_HINT_LEVEL = 4

_STUCK_PATTERNS = (
    r"\bi('?| a)?m stuck\b",
    r"\bi don'?t know\b",
    r"\bno idea\b",
    r"\bcan you (just )?(tell|give) me\b",
    r"\bgive me a hint\b",
    r"\bi('?| a)?m confused\b",
    r"\bhelp\b",
)
_STUCK_REGEX = re.compile("|".join(_STUCK_PATTERNS), re.IGNORECASE)


class HintManager:
    def __init__(self, session_store) -> None:
        self._store = session_store

    def current_level(self, session_id: str) -> int:
        session = self._store.get_session(session_id)
        return session["hint_level"] if session else 0

    def message_requests_help(self, message: str) -> bool:
        return bool(_STUCK_REGEX.search(message))

    def bump(self, session_id: str) -> int:
        """Advance the hint level by one step (capped) and persist it."""
        new_level = min(self.current_level(session_id) + 1, MAX_HINT_LEVEL)
        self._store.set_hint_level(session_id, new_level)
        return new_level

    def reset(self, session_id: str) -> None:
        self._store.set_hint_level(session_id, 0)

    def level_for_turn(self, session_id: str, student_message: str) -> int:
        """Decide the hint level to use for this turn, bumping state if the
        message itself reads as a help request (so typing "I'm stuck" has
        the same effect as pressing the hint button).
        """
        if self.message_requests_help(student_message):
            return self.bump(session_id)
        return self.current_level(session_id)
