"""
guardrails.py
--------------
A small, original safety net that sits between the LLM and the student.

System prompts alone are not reliable enough to guarantee "never reveal
the answer" -- models drift, especially over long conversations or when a
student pushes back. AnswerLeakGuard adds a second, independent layer:

  1. A cheap heuristic pre-check (no network call) that flags obvious
     red flags: a reply with no question mark at all, or phrasing like
     "the answer is" / "the result is" / "the correct response is".
  2. If the heuristic is suspicious, a tiny verifier call asks the *same*
     LLM, in a fresh context with no tutoring instructions, a strict
     yes/no compliance question about the draft reply.
  3. If either layer flags a leak, the main reply is regenerated with an
     explicit correction appended to the system prompt, up to a small
     retry limit. If retries are exhausted, a safe fallback question is
     returned instead of risking a leaked answer.

This module owns that policy end-to-end so it can be unit-tested in
isolation (see tests/test_guardrails.py) with a fake LLM client.
"""

from __future__ import annotations

import re

from . import prompts

_LEAK_PHRASES = (
    "the answer is",
    "the correct answer is",
    "the result is",
    "the solution is",
    "final answer:",
    "therefore, the answer",
    "so the answer",
)

_FALLBACK_QUESTION = (
    "Let's slow down for a second -- before we go further, can you tell me "
    "in your own words what you think the problem is actually asking?"
)

MAX_RETRIES = 2


class AnswerLeakGuard:
    def __init__(self, llm_client) -> None:
        self._llm = llm_client

    def enforce(
        self,
        system_prompt: str,
        history: list[dict],
        student_message: str,
        subject: str,
    ) -> str:
        """Generate a reply to `student_message` and make sure it doesn't leak
        the answer, regenerating as needed. Returns the final safe reply text.
        """
        messages = history + [{"role": "user", "content": student_message}]
        active_system_prompt = system_prompt

        draft = self._llm.generate(active_system_prompt, messages)

        for _attempt in range(MAX_RETRIES):
            if not self._looks_like_a_leak(draft, student_message):
                return draft
            active_system_prompt = system_prompt + prompts.RETRY_SUFFIX
            draft = self._llm.generate(active_system_prompt, messages)

        # Exhausted retries and still suspicious: don't gamble, fall back.
        if self._looks_like_a_leak(draft, student_message):
            return _FALLBACK_QUESTION
        return draft

    # ------------------------------------------------------------------ #
    # Detection layers
    # ------------------------------------------------------------------ #
    def _looks_like_a_leak(self, draft: str, student_message: str) -> bool:
        # Layer 1: a structural rule check, not a judgement call. Rule #2
        # in prompts.py requires every reply to end in a question, so a
        # reply with no "?" anywhere is non-compliant by definition --
        # no need to spend a verifier call confirming what we already know.
        if "?" not in draft:
            return True

        # Layer 2: a cheap phrase pre-filter. Only when it fires do we
        # spend a verifier call, since most replies won't match at all.
        if self._phrase_flag(draft):
            return self._verify_with_llm(draft, student_message)

        return False

    @staticmethod
    def _phrase_flag(draft: str) -> bool:
        lowered = draft.lower()
        return any(phrase in lowered for phrase in _LEAK_PHRASES)

    def _verify_with_llm(self, draft: str, student_message: str) -> bool:
        verification_prompt = (
            f"STUDENT_MESSAGE:\n{student_message}\n\nDRAFT_REPLY:\n{draft}"
        )
        verdict = self._llm.generate(
            system_prompt=prompts.VERIFIER_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": verification_prompt}],
            max_tokens=5,
        )
        return _starts_with_yes(verdict)


def _starts_with_yes(text: str) -> bool:
    return bool(re.match(r"^\s*yes\b", text, flags=re.IGNORECASE))
