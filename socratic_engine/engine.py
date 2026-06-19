"""
engine.py
---------
The single entry point the HTTP layer talks to. SocraticEngine wires
together the four pieces that each have their own module/tests:

  prompts        -> what to say (the constitution + lenses)
  llm_client     -> how to ask the LLM
  guardrails     -> how to check the LLM's draft before trusting it
  hint_manager   -> how concrete the next question is allowed to be
  session_store  -> what's been said so far, and to whom

Keeping this orchestration in one small class means server.py only ever
calls three methods (start_session, reply, request_hint) and never has to
know how the tutoring policy itself works.
"""

from __future__ import annotations

from . import prompts
from .guardrails import AnswerLeakGuard
from .hint_manager import HintManager
from .llm_client import LLMClient
from .session_store import SessionStore

VALID_SUBJECTS = ("math", "science", "programming", "writing", "general")


class SocraticEngine:
    def __init__(self, db_path: str = "data/tutor_sessions.db") -> None:
        self.store = SessionStore(db_path)
        self.hints = HintManager(self.store)
        self.llm = LLMClient()
        self.guard = AnswerLeakGuard(self.llm)

    # ------------------------------------------------------------------ #
    def start_session(self, subject: str, topic: str = "") -> dict:
        subject = subject if subject in VALID_SUBJECTS else "general"
        session = self.store.create_session(subject, topic)

        system_prompt = prompts.build_system_prompt(subject, hint_level=0, is_opening=True)
        opening_user_turn = topic or "Hi, I'd like some help getting started."
        reply = self.guard.enforce(
            system_prompt=system_prompt,
            history=[],
            student_message=opening_user_turn,
            subject=subject,
        )

        self.store.add_message(session["id"], "student", opening_user_turn)
        self.store.add_message(session["id"], "tutor", reply)
        return {"session": session, "reply": reply}

    def reply(self, session_id: str, student_message: str) -> dict:
        session = self.store.get_session(session_id)
        if session is None:
            raise ValueError(f"Unknown session_id: {session_id}")

        hint_level = self.hints.level_for_turn(session_id, student_message)
        system_prompt = prompts.build_system_prompt(
            session["subject"], hint_level=hint_level, is_opening=False
        )
        history = self.store.get_history_for_llm(session_id)

        reply_text = self.guard.enforce(
            system_prompt=system_prompt,
            history=history,
            student_message=student_message,
            subject=session["subject"],
        )

        self.store.add_message(session_id, "student", student_message)
        self.store.add_message(session_id, "tutor", reply_text)
        return {"reply": reply_text, "hint_level": hint_level}

    def request_hint(self, session_id: str) -> dict:
        session = self.store.get_session(session_id)
        if session is None:
            raise ValueError(f"Unknown session_id: {session_id}")

        new_level = self.hints.bump(session_id)
        system_prompt = prompts.build_system_prompt(
            session["subject"], hint_level=new_level, is_opening=False
        )
        history = self.store.get_history_for_llm(session_id)
        nudge = "(The student pressed the \"I'm stuck\" button and wants a hint.)"

        reply_text = self.guard.enforce(
            system_prompt=system_prompt,
            history=history,
            student_message=nudge,
            subject=session["subject"],
        )

        self.store.add_message(session_id, "student", nudge)
        self.store.add_message(session_id, "tutor", reply_text)
        return {"reply": reply_text, "hint_level": new_level}

    def history(self, session_id: str) -> list[dict]:
        return self.store.get_messages(session_id)

    def reset(self, session_id: str) -> None:
        self.hints.reset(session_id)
        self.store.delete_session(session_id)
