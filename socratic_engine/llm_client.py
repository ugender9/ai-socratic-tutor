"""
llm_client.py  —  Groq LLM client (stdlib, no third-party packages).

Free tier: https://console.groq.com  (no credit card required, works globally)
Model used: llama-3.3-70b-versatile  (free, fast, highly capable)
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request


class LLMConfigError(RuntimeError):
    """Raised when GROQ_API_KEY is missing."""


class LLMRequestError(RuntimeError):
    """Raised when the Groq API returns an error response."""


class LLMClient:
    """Calls Groq chat completions. Reads env vars at request time, not init."""

    @property
    def timeout(self) -> float:
        return float(os.environ.get("LLM_TIMEOUT_SECONDS", "30"))

    def generate(self, system_prompt: str, messages: list[dict], max_tokens: int = 400) -> str:
        api_key = os.environ.get("GROQ_API_KEY", "").strip()
        if not api_key:
            raise LLMConfigError(
                "GROQ_API_KEY is not set. "
                "Get a free key at https://console.groq.com and add it to .env"
            )

        model = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile").strip()

        body = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system_prompt}] + messages,
        }
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "ai-socratic-tutor/1.0",
        }

        payload = json.dumps(body).encode()
        req = urllib.request.Request(
            "https://api.groq.com/openai/v1/chat/completions",
            data=payload,
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode())
                return data["choices"][0]["message"]["content"]
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")
            raise LLMRequestError(f"Groq returned HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise LLMRequestError(f"Network error: {exc.reason}") from exc
