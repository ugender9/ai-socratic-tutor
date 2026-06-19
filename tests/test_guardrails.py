"""
Unit tests for AnswerLeakGuard. These run with no network access and no API
key: a FakeLLM stands in for the real provider so the *guardrail logic*
itself -- not the LLM's judgement -- is what's under test.

Run with:  python -m unittest discover -s tests
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from socratic_engine.guardrails import AnswerLeakGuard


class FakeLLM:
    """Replays a scripted sequence of replies, one per call to generate().

    Lets a test say "the model will leak the answer first, then behave
    once corrected" without needing a real LLM in the loop.
    """

    def __init__(self, scripted_replies: list[str]):
        self._scripted_replies = list(scripted_replies)
        self.calls: list[dict] = []

    def generate(self, system_prompt, messages, max_tokens=400):
        self.calls.append({"system_prompt": system_prompt, "messages": messages})
        if not self._scripted_replies:
            raise AssertionError("FakeLLM ran out of scripted replies")
        return self._scripted_replies.pop(0)


class AnswerLeakGuardTests(unittest.TestCase):
    def test_compliant_reply_passes_through_untouched(self):
        llm = FakeLLM(["What do you think the first step should be?"])
        guard = AnswerLeakGuard(llm)

        reply = guard.enforce(
            system_prompt="system",
            history=[],
            student_message="How do I solve 2x = 8?",
            subject="math",
        )

        self.assertEqual(reply, "What do you think the first step should be?")
        # No question-mark-free draft, no verifier call should have been needed.
        self.assertEqual(len(llm.calls), 1)

    def test_obvious_leak_phrase_triggers_a_retry(self):
        llm = FakeLLM(
            [
                "The answer is x = 4, does that make sense?",  # draft 1: has "?" but a leak phrase
                "YES",                                          # verifier confirms leak
                "What do you get when you divide both sides by 2?",  # draft 2: clean
            ]
        )
        guard = AnswerLeakGuard(llm)

        reply = guard.enforce(
            system_prompt="system",
            history=[],
            student_message="What's x in 2x = 8?",
            subject="math",
        )

        self.assertEqual(reply, "What do you get when you divide both sides by 2?")
        self.assertEqual(len(llm.calls), 3)

    def test_reply_with_no_question_mark_is_treated_as_a_leak_risk(self):
        llm = FakeLLM(
            [
                "Great job, you're done with this one.",       # draft 1: zero "?" chars
                "Can you walk me through how you got there?",  # draft 2: compliant
            ]
        )
        guard = AnswerLeakGuard(llm)

        reply = guard.enforce(
            system_prompt="system",
            history=[],
            student_message="Is x=4 right?",
            subject="math",
        )

        self.assertEqual(reply, "Can you walk me through how you got there?")
        # Missing question mark is a deterministic rule violation, so the
        # retry should happen without spending a verifier call on it.
        self.assertEqual(len(llm.calls), 2)

    def test_exhausting_retries_falls_back_to_a_safe_question(self):
        llm = FakeLLM(
            [
                "The answer is 4.",     # draft 1: no "?" -> leak
                "The result is 4.",     # draft 2: no "?" -> leak
                "Final answer: 4.",     # draft 3: no "?" -> retries now exhausted
            ]
        )
        guard = AnswerLeakGuard(llm)

        reply = guard.enforce(
            system_prompt="system",
            history=[],
            student_message="What's x?",
            subject="math",
        )

        self.assertIn("?", reply)
        self.assertNotIn("4", reply)
        self.assertEqual(len(llm.calls), 3)


if __name__ == "__main__":
    unittest.main()
