"""Local web front end for the arena: drop a food photo, watch the models race.

    python server.py            # http://localhost:8787

POST /api/arena  {photo_b64, truth?, models?}  runs arena.py and returns its JSON.
                 Uses Daytona when DAYTONA_API_KEY is set, local threads otherwise.
GET  /api/status which keys are present (never their values).
POST /api/watch/link  {ref?, return_to}  starts a Junction hosted watch connection.
POST /api/watch/day   {ref, day}  one day of steps, calories and distance through Junction.
GET  /api/example the logged example run in examples/sample_run.json.

Photos are written to a temp file for the run and deleted straight after.
"""
from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
import mimetypes
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from arena import DEFAULT_MODELS, REGISTRY, availability, load_env  # noqa: E402

PORT = int(os.environ.get("PORT", "8787"))
MAX_BYTES = 8 * 1024 * 1024


def status() -> dict:
    rows = []
    for c in REGISTRY:
        ok, reason = availability(c)
        rows.append({**c, "available": ok, "reason": reason})
    supabase = None
    if os.environ.get("SIGN_IN", "off").lower() == "on" and os.environ.get("SUPABASE_URL") and os.environ.get("SUPABASE_ANON_KEY"):
        supabase = {"url": os.environ["SUPABASE_URL"], "anon_key": os.environ["SUPABASE_ANON_KEY"]}
    from backend import junction
    return {
        "contestants": rows,
        "models": [c["id"] for c in rows if c["available"]],
        "free_tries_left": None,
        "watch": junction.status_block(),
        "supabase": supabase,
        "free_left": None,
        "protection": {"free_tries": False, "per_device": False, "daily_total": False},
        "limits": None,
        "hosted": False,
    }


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: bytes, kind: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, data: dict, extra_headers=None) -> None:
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        for name, value in extra_headers or []:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        route = urllib.parse.urlsplit(self.path).path
        if route == "/api/status":
            return self._json(200, status())
        if route == "/api/example":
            return self._send(200, (ROOT / "examples" / "sample_run.json").read_bytes())
        if route == "/api/bench":
            path = ROOT / "bench" / "results.json"
            return self._send(200, path.read_bytes()) if path.exists() else self._json(404, {"error": "No benchmark run yet"})
        if route == "/api/n5k":
            path = ROOT / "bench" / "n5k_summary.json"
            return self._send(200, path.read_bytes()) if path.exists() else self._json(404, {"error": "not run"})
        if route in ("/", "/index.html"):
            return self._send(200, (ROOT / "web" / "index.html").read_bytes(), "text/html; charset=utf-8")
        if route.startswith("/web/"):
            try:
                relative = urllib.parse.unquote(route[len("/web/"):])
                candidate = (ROOT / "web" / relative).resolve()
            except (ValueError, OSError):
                return self._json(404, {"error": "not found"})
            web_root = (ROOT / "web").resolve()
            if candidate == web_root or web_root not in candidate.parents or not candidate.is_file():
                return self._json(404, {"error": "not found"})
            kind = mimetypes.guess_type(str(candidate))[0] or "application/octet-stream"
            text_kind = kind.startswith("text/") or kind in ("application/javascript", "application/json")
            suffix = "; charset=utf-8" if text_kind else ""
            return self._send(200, candidate.read_bytes(), kind + suffix)
        self._json(404, {"error": "not found"})

    def do_POST(self) -> None:
        try:
            self._post()
        except Exception:
            self._json(500, {"ok": False, "error": "server_error", "message": "The server could not process the request."})

    def _post(self) -> None:
        route = urllib.parse.urlsplit(self.path).path
        if route == "/api/watch/google":
            from backend.google_watch import handle_request
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._json(400, {"ok": False, "error": "bad_request", "message": "A valid day is required."})
            if length < 0:
                return self._json(400, {"ok": False, "error": "bad_request", "message": "A valid day is required."})
            code, result = handle_request(self.rfile.read(min(length, 4097)), self.headers)
            return self._json(code, result)
        if route in ("/api/watch/link", "/api/watch/day"):
            from backend import junction
            raw = junction.read_body(self)
            if route.endswith("/link"):
                try:
                    link_body = json.loads(raw) if raw is not None else None
                except (json.JSONDecodeError, UnicodeDecodeError):
                    link_body = None
                if isinstance(link_body, dict) and not junction.verify_ref(link_body.get("ref")):
                    ref = next((part.strip().split("=", 1)[1] for part in self.headers.get("Cookie", "").split(";")
                                if part.strip().startswith("cut_watch_ref=")), None)
                    link_body["ref"] = ref
                    raw = json.dumps(link_body).encode()
            run = junction.handle_link if route.endswith("/link") else junction.handle_day
            code, result = run(raw, self.headers)
            if code == 200 and route.endswith("/link"):
                ref = urllib.parse.quote(result["ref"], safe="")
                return self._json(code, result, [("Set-Cookie", "cut_watch_ref=%s; Path=/; SameSite=Lax; HttpOnly" % ref)])
            return self._json(code, result)
        if route == "/api/ask":
            from backend.ask import process_ask
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0:
                return self._json(400, {"ok": False, "error": "bad_request", "message": "The request could not be processed."})
            if length > 64 * 1024:
                return self._json(413, {"ok": False, "error": "too_large", "message": "That message is too long."})
            try:
                data = json.loads(self.rfile.read(length))
            except Exception:
                data = None
            code, result, _ = process_ask(data, self.headers, local=True)
            return self._json(code, result)
        if route in ("/api/meal", "/api/gym"):
            from backend.app import process
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._json(400, {"ok": False, "error": "bad_request", "message": "The request could not be processed."})
            if length < 0:
                return self._json(400, {"ok": False, "error": "bad_request", "message": "The request could not be processed."})
            if length > 8 * 1024 * 1024:
                return self._json(413, {"ok": False, "error": "too_large", "message": "That photo is too large."})
            try:
                data = json.loads(self.rfile.read(length))
            except Exception:
                data = None
            code, result, _ = process("meal" if route.endswith("meal") else "gym", data, self.headers, local=True)
            return self._json(code, result)
        if route != "/api/arena":
            return self._json(404, {"error": "not found"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._json(400, {"ok": False, "error": "bad_request", "message": "The request could not be processed."})
        if length < 0:
            return self._json(400, {"ok": False, "error": "bad_request", "message": "The request could not be processed."})
        if length > MAX_BYTES:
            return self._json(413, {"error": "photo too large"})
        try:
            data = json.loads(self.rfile.read(length))
            photo = base64.b64decode(data["photo_b64"].split(",", 1)[-1])
        except (ValueError, KeyError, TypeError, AttributeError):
            return self._json(400, {"ok": False, "error": "bad_request", "message": "The request could not be processed."})
        state = status()
        models = [m for m in data.get("models", state["models"]) if isinstance(m, str) and m in state["models"]][:5]
        if not models:
            return self._json(200, {"missing": ["No contestants are available"], "status": state})
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as handle:
            handle.write(photo)
            path = handle.name
        try:
            from backend.hosted import race
            payload = race(photo, models, own_key=self.headers.get("X-OpenAI-Key"), include_local=True)
            payload["mode"] = "local threads"
            self._json(200, payload)
        except Exception as exc:  # report, never crash the demo
            self._json(500, {"error": "%s: %s" % (type(exc).__name__, exc)})
        finally:
            os.unlink(path)


if __name__ == "__main__":
    load_env()
    print("cut-qwen arena on http://localhost:%d  (keys: %s)" % (PORT, status()))
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
