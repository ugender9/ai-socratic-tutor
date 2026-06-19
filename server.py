"""
server.py
---------
A small HTTP server built directly on Python's standard library
(`http.server`), with no web framework. It does three things:

  1. Loads configuration from a local .env file (hand-rolled parser,
     no python-dotenv dependency).
  2. Serves the static frontend (static/index.html, styles.css, app.js).
  3. Exposes a tiny JSON API that the frontend calls, backed by
     socratic_engine.SocraticEngine.

Run it with:  python server.py
"""

from __future__ import annotations

import json
import mimetypes
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from socratic_engine import SocraticEngine

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
ENV_PATH = BASE_DIR / ".env"


# --------------------------------------------------------------------------- #
# Tiny .env loader. Lines look like KEY=VALUE, '#' starts a comment, blank
# lines are skipped. A variable the shell already exported with a real,
# non-blank value wins over .env, so real environment variables (e.g. in a
# deployed container) still take precedence. A variable that merely exists
# in the environment but is blank (e.g. a leftover `export
# ANTHROPIC_API_KEY=` in a shell profile) does NOT block .env from
# supplying the real value -- otherwise .env edits can appear to be
# silently ignored.
# --------------------------------------------------------------------------- #
def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if os.environ.get(key, "").strip():
            continue
        os.environ[key] = value


# --------------------------------------------------------------------------- #
# Minimal routing: a list of (method, compiled_path_regex, handler) tuples.
# Path params are captured with named regex groups and passed as kwargs.
# --------------------------------------------------------------------------- #
class Router:
    def __init__(self) -> None:
        self._routes: list[tuple[str, re.Pattern, callable]] = []

    def add(self, method: str, pattern: str, handler) -> None:
        compiled = re.compile(f"^{pattern}$")
        self._routes.append((method, compiled, handler))

    def match(self, method: str, path: str):
        for route_method, pattern, handler in self._routes:
            if route_method != method:
                continue
            found = pattern.match(path)
            if found:
                return handler, found.groupdict()
        return None, None


def make_router(engine: SocraticEngine) -> Router:
    router = Router()

    def create_session(body, _params):
        subject = (body.get("subject") or "general").strip().lower()
        topic = (body.get("topic") or "").strip()
        result = engine.start_session(subject, topic)
        return 200, result

    def post_message(body, _params):
        session_id = (body.get("session_id") or "").strip()
        message = (body.get("message") or "").strip()
        if not session_id or not message:
            return 400, {"error": "session_id and message are both required."}
        try:
            return 200, engine.reply(session_id, message)
        except ValueError as exc:
            return 404, {"error": str(exc)}

    def request_hint(body, _params):
        session_id = (body.get("session_id") or "").strip()
        if not session_id:
            return 400, {"error": "session_id is required."}
        try:
            return 200, engine.request_hint(session_id)
        except ValueError as exc:
            return 404, {"error": str(exc)}

    def get_history(_body, params):
        session_id = params["session_id"]
        return 200, {"messages": engine.history(session_id)}

    def reset_session(body, _params):
        session_id = (body.get("session_id") or "").strip()
        if session_id:
            engine.reset(session_id)
        return 200, {"ok": True}

    router.add("POST", r"/api/session", create_session)
    router.add("POST", r"/api/message", post_message)
    router.add("POST", r"/api/hint", request_hint)
    router.add("GET", r"/api/history/(?P<session_id>[a-f0-9]+)", get_history)
    router.add("POST", r"/api/reset", reset_session)
    return router


# --------------------------------------------------------------------------- #
# Request handler
# --------------------------------------------------------------------------- #
class TutorRequestHandler(BaseHTTPRequestHandler):
    router: Router  # set per-instance by make_handler_class

    def do_GET(self) -> None:  # noqa: N802 (stdlib naming convention)
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            self._handle_api("GET", parsed.path, parse_qs(parsed.query))
        else:
            self._serve_static(parsed.path)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        self._handle_api("POST", parsed.path, {})

    # ------------------------------------------------------------------ #
    def _handle_api(self, method: str, path: str, _query: dict) -> None:
        handler, params = self.router.match(method, path)
        if handler is None:
            self._send_json(404, {"error": "Not found."})
            return

        body = {}
        if method == "POST":
            try:
                body = self._read_json_body()
            except ValueError as exc:
                self._send_json(400, {"error": f"Invalid JSON body: {exc}"})
                return

        try:
            status, payload = handler(body, params)
        except Exception as exc:  # noqa: BLE001 -- surface any engine error as JSON
            status, payload = 500, {"error": str(exc)}
        self._send_json(status, payload)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8")) if raw else {}

    def _send_json(self, status: int, payload: dict) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ------------------------------------------------------------------ #
    def _serve_static(self, url_path: str) -> None:
        # "/" (and "") serves the app shell. Everything else must live under
        # "/static/..." -- the prefix is stripped before joining with
        # STATIC_DIR, since STATIC_DIR already points at the static/ folder.
        if url_path in ("", "/"):
            relative = "index.html"
        elif url_path.startswith("/static/"):
            relative = url_path[len("/static/"):]
        else:
            self._send_plain(404, "Not found.")
            return

        file_path = (STATIC_DIR / relative).resolve()

        # Guard against path traversal escaping the static directory.
        if STATIC_DIR.resolve() not in file_path.parents and file_path != STATIC_DIR.resolve():
            self._send_plain(404, "Not found.")
            return
        if not file_path.is_file():
            self._send_plain(404, "Not found.")
            return

        content_type, _ = mimetypes.guess_type(str(file_path))
        data = file_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_plain(self, status: int, message: str) -> None:
        data = message.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format_str: str, *args) -> None:  # quieter default logging
        print(f"[server] {self.address_string()} - {format_str % args}")


def build_server(port: int, db_path: str) -> ThreadingHTTPServer:
    engine = SocraticEngine(db_path=db_path)
    router = make_router(engine)

    handler_class = type("BoundTutorRequestHandler", (TutorRequestHandler,), {"router": router})
    return ThreadingHTTPServer(("0.0.0.0", port), handler_class)


def main() -> None:
    load_env_file(ENV_PATH)
    port = int(os.environ.get("PORT", "8000"))
    db_path = os.environ.get("DB_PATH", str(BASE_DIR / "data" / "tutor_sessions.db"))

    server = build_server(port, db_path)
    print(f"Socratic tutor running at http://localhost:{port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
