"""Vercel in-process arena endpoint."""
from http.server import BaseHTTPRequestHandler
from pathlib import Path
import base64
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, ROOT / "src"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import arena as arena_core
from backend.app import caller
from backend.hosted import COOKIE_NAME, free_attempt, race

MAX_BYTES = 8 * 1024 * 1024


class handler(BaseHTTPRequestHandler):
    """Accept a bounded photo request and return model results."""

    def _reply(self, code, result, cookie=None):
        body = json.dumps(result).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        if cookie:
            self.send_header(
                "Set-Cookie",
                "%s=%s; Path=/; SameSite=Lax; Secure; HttpOnly" % (COOKIE_NAME, cookie),
            )
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._reply(400, {"ok": False, "error": "bad_request", "message": "The request could not be processed."})
            return
        if length < 0 or length > MAX_BYTES:
            self._reply(413, {"error": "The request is too large."})
            return
        try:
            raw_body = self.rfile.read(length)
            if len(raw_body) > MAX_BYTES:
                self._reply(413, {"error": "The request is too large."})
                return
            data = json.loads(raw_body)
            if not isinstance(data, dict) or not isinstance(data.get("photo_b64"), str):
                raise ValueError("photo required")
            photo = base64.b64decode(data["photo_b64"].split(",", 1)[-1], validate=False)
            if len(photo) > MAX_BYTES:
                self._reply(413, {"error": "The request is too large."})
                return
            own_key = self.headers.get("X-OpenAI-Key")
            if not own_key and __import__("os").environ.get("FREE_TRIES", "on").lower() == "off":
                message = "Free photos are switched off on this server right now. Add your own OpenAI key in More to keep going."
                self._reply(503, {"error": "limit", "message": message})
                return
            requested = data.get("models", ["openai"])
            if not isinstance(requested, list):
                raise ValueError("models must be a list")
            models = [
                model for model in requested
                if isinstance(model, str)
                and model in arena_core.BY_ID
                and arena_core.BY_ID[model]["provider"] != "local"
            ]
            if len(models) > 2:
                self._reply(400, {"error": "At most two paid models may be requested."})
                return
            weight = max(1, len(models))
            cookie = next(
                (
                    part.strip().split("=", 1)[1]
                    for part in self.headers.get("Cookie", "").split(";")
                    if part.strip().startswith(COOKIE_NAME + "=")
                ),
                None,
            )
            ok, failure, new_cookie, _ = caller(
                self.headers,
                cookie,
                weight=weight,
            )
            if not ok:
                status, code, message = failure
                self._reply(status, {"error": code, "message": message})
                return
            selected = ["openai"]
            result = race(photo, selected, own_key=own_key, timeout_s=45)
            self._reply(200, result, new_cookie)
        except Exception:
            self._reply(400, {"ok": False, "error": "bad_request", "message": "The request could not be processed."})
