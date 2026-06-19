# AI Socratic Tutor

An interactive tutor that helps students reason their way to an answer
instead of handing it to them. It asks the next useful question instead
of giving the next useful fact, escalating how concrete its hints get
only when a student is actually stuck.

```
 ┌─────────────────────────────────────────┐
 │  Hi, I'd like help with derivatives.     │  student
 └─────────────────────────────────────────┘
 ┌─────────────────────────────────────────┐
 │ ? What have you tried so far, and what   │  tutor
 │   makes you confident in that step?      │
 └─────────────────────────────────────────┘
```

## Why this exists

Most "AI tutor" demos are a chatbot with a system prompt that says "be
Socratic" bolted on top. That's necessary but not sufficient — a single
prompt is one point of failure, and models drift over a long
conversation, especially when a student pushes back ("just tell me, my
teacher said it's fine"). This project treats the Socratic method as a
small **pedagogical state machine** with three independent, testable
pieces sitting between the student and the LLM, rather than trusting one
prompt to hold the line all by itself:

1. **A constitution, not a vibe** ([`socratic_engine/prompts.py`](socratic_engine/prompts.py)) —
   eight numbered non-negotiable rules (never state the answer, always end
   in a question, acknowledge correct reasoning before redirecting, keep
   replies short, never write worked solutions/code/essay text the student
   could submit, etc.), plus a per-subject lens (math / science /
   programming / writing / general) and a per-hint-level lens, composed by
   plain string concatenation. No templating engine, no magic — you can
   read the exact text the model receives for any turn.

2. **A guardrail that doesn't trust the prompt alone** ([`socratic_engine/guardrails.py`](socratic_engine/guardrails.py)) —
   `AnswerLeakGuard` checks every draft reply before it reaches the
   student, in two layers:
   - *Layer 1 — structural, deterministic:* rule #2 of the constitution
     requires every reply to end in a question. A reply with no `?` in it
     is non-compliant by definition, full stop, no LLM call needed to
     confirm that.
   - *Layer 2 — phrase pre-filter + verifier:* a cheap substring check for
     phrases like "the answer is" or "the result is". Only when that
     check fires does the guard spend one extra LLM call asking a
     strict yes/no compliance question, in a fresh context with no
     tutoring instructions attached, so a "convince the tutor" jailbreak
     in the main conversation can't bleed into the verifier's judgment.

   If either layer flags a leak, the reply is regenerated with an
   explicit correction appended to the prompt, up to two retries. If
   retries run out, a hardcoded safe fallback question is returned —
   the system never gambles and lets a worked answer slip through.

3. **Hint escalation as session state, not UI state** ([`socratic_engine/hint_manager.py`](socratic_engine/hint_manager.py)) —
   each session tracks a `hint_level` from 0–4 in SQLite. It climbs by
   exactly one step when the student clicks "I'm stuck," *or* when their
   free-text message matches stuck-phrase patterns ("I don't know,"
   "give me a hint," "help," …) — typing it has the same effect as
   clicking it. The current level feeds back into `prompts.py` so a
   level-4 hint narrows all the way down to "try computing X" without
   ever saying what X equals.

`socratic_engine/engine.py` is the thin orchestrator that wires these
together with persistence (`session_store.py`) and the LLM client
(`llm_client.py`), so `server.py` only ever calls three methods
(`start_session`, `reply`, `request_hint`) and never has to know how the
tutoring policy itself works.

## Architecture

```
 Browser (static/)
   index.html / styles.css / app.js   — vanilla HTML/CSS/JS, no framework
        │  fetch() calls to a tiny JSON API
        ▼
 server.py
   BaseHTTPRequestHandler subclass + a small regex Router.
   Serves the static frontend AND exposes:
     POST /api/session            start a new tutoring session
     POST /api/message            send a student message, get the next question
     POST /api/hint                press "I'm stuck"
     GET  /api/history/{id}       full transcript for a session
     POST /api/reset              end a session
        │
        ▼
 socratic_engine/engine.py  (SocraticEngine — the orchestrator)
        │
        ├─ prompts.py          constitution + subject lens + hint lens
        ├─ guardrails.py       AnswerLeakGuard (two-layer leak check)
        ├─ hint_manager.py     when does hint_level climb
        ├─ llm_client.py       raw HTTPS calls to Anthropic / OpenAI
        └─ session_store.py    SQLite: sessions + messages
```

Each module on the right has a single responsibility and a matching
unit test file (`tests/`), so the tutoring policy can be verified without
ever making a real network call — see [Testing](#testing).

### Request flow for one student turn

1. Browser `POST`s the student's message to `/api/message`.
2. `engine.reply()` looks up the session, asks `hint_manager` whether this
   turn's `hint_level` should bump (the message itself might be a stuck
   signal), and asks `prompts.build_system_prompt()` for the exact system
   prompt for this subject + hint level.
3. `guardrails.AnswerLeakGuard.enforce()` asks `llm_client` for a draft
   reply, checks it against both leak-detection layers, and regenerates
   if needed (capped retries, safe fallback if exhausted).
4. The verified reply and the student's message are both persisted to
   SQLite, and the reply is returned to the browser.

## Why no dependencies?

Everything here is Python's standard library, on purpose:

| Need | Typical library | What this project uses instead |
|---|---|---|
| HTTP server | Flask / FastAPI | `http.server.ThreadingHTTPServer` + a ~30-line regex router |
| Calling the LLM | `anthropic` / `openai` SDKs | `urllib.request` doing a raw HTTPS POST — the wire format is plain JSON, so a hand-rolled client is a couple hundred lines and removes a black box |
| Persistence | an ORM (SQLAlchemy, etc.) | `sqlite3` directly, with one small `SCHEMA` string |
| Config | `python-dotenv` | a 10-line hand-rolled `.env` parser in `server.py` |
| Frontend | React / Vue | vanilla HTML/CSS/JS |

`requirements.txt` is intentionally a comment-only file: `pip install -r
requirements.txt` is a documented no-op. The goal isn't "dependencies are
bad" in general — it's that for a project this size, writing the ~150
lines of HTTP-client code or ~80 lines of router code is more legible
(and more interesting to read, for a hackathon) than importing a
framework that hides them.

## Local setup

Requires Python 3.10+ and nothing else.

```bash
git clone <your-repo-url>
cd ai-socratic-tutor

cp .env.example .env
# open .env and either:
#   - set ANTHROPIC_API_KEY=sk-ant-...   (LLM_PROVIDER=anthropic, the default), or
#   - set OPENAI_API_KEY=sk-...          and LLM_PROVIDER=openai

python3 server.py
# Socratic tutor running at http://localhost:8000
```

Open `http://localhost:8000`, pick a subject, describe what you're
working on, and start answering its questions.

### Demo mode (no API key required)

Set `LLM_PROVIDER=demo` in `.env` (or `LLM_PROVIDER=demo python3
server.py`) to run the full UI and API against a canned, clearly-labeled
response with zero network calls. This is for exercising the interface
during development only — it is not a real LLM and doesn't satisfy the
"use an existing LLM" requirement on its own; flip back to `anthropic` or
`openai` for actual tutoring.

### Configuration reference (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `LLM_PROVIDER` | `anthropic` | `anthropic`, `openai`, or `demo` |
| `ANTHROPIC_API_KEY` | _(empty)_ | required if `LLM_PROVIDER=anthropic` |
| `ANTHROPIC_MODEL` | `claude-sonnet-4-6` | any current Claude model name |
| `OPENAI_API_KEY` | _(empty)_ | required if `LLM_PROVIDER=openai` |
| `OPENAI_MODEL` | `gpt-4o-mini` | any current OpenAI chat model name |
| `PORT` | `8000` | local server port |
| `DB_PATH` | `data/tutor_sessions.db` | SQLite file location |
| `LLM_TIMEOUT_SECONDS` | `30` | HTTP timeout for LLM calls |

Model names drift over time — if a request fails with a model-not-found
error, check your provider's current model list and update `.env`.

## Testing

```bash
python3 -m unittest discover -s tests -v
```

Both test files use a fake/in-memory stand-in for the LLM and a temp
SQLite file, so the full suite runs in well under a second with no API
key and no network access:

- `tests/test_guardrails.py` — drives `AnswerLeakGuard` with a scripted
  fake LLM to confirm: compliant replies pass straight through, phrase
  leaks trigger the verifier, a missing question mark is caught
  deterministically without even calling the verifier, and exhausted
  retries fall back to the safe hardcoded question.
- `tests/test_hint_manager.py` — confirms hint level starts at 0, climbs
  by exactly one step per "I'm stuck," is capped at 4, resets to 0, and
  that ordinary messages don't accidentally bump it.

## Project layout

```
server.py                   entry point: HTTP server + router + static files
socratic_engine/
  engine.py                 SocraticEngine orchestrator
  prompts.py                constitution + subject lenses + hint lenses
  guardrails.py              AnswerLeakGuard
  hint_manager.py            hint_level state machine
  llm_client.py              raw HTTPS calls to Anthropic / OpenAI / demo mode
  session_store.py          SQLite persistence
static/
  index.html, styles.css, app.js     vanilla frontend, no framework
tests/
  test_guardrails.py, test_hint_manager.py
.env.example                copy to .env and fill in
requirements.txt            documents the zero-dependency design
```

## Known limitations

- SQLite + `ThreadingHTTPServer` is intentionally simple and fine for a
  single local instance or a small demo; it isn't tuned for concurrent
  production load.
- The phrase-based leak pre-filter is an English-language heuristic; it
  will under-trigger on answer leaks phrased in other languages (the
  structural "must end in a question" check still applies regardless of
  language).
- There's no authentication — sessions are identified only by an opaque
  id, suitable for a single-user local demo, not multi-tenant deployment.
