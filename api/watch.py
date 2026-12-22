"""Combined Google Health and Junction watch endpoint."""
from http.server import BaseHTTPRequestHandler
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, ROOT / "src"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from backend import junction
from backend import google_watch


class handler(BaseHTTPRequestHandler):
    """Dispatch the watch URL to its implementation."""

    def do_POST(self):
        try:
            self._post()
        except Exception:
            result = {"ok": False, "error": "server_error", "message": "The server could not process the request."}
            body = json.dumps(result).encode()
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def _post(self):
        path = self.path.split("?", 1)[0]
        route = next((part.split("=", 1)[1] for part in self.path.split("?", 1)[1].split("&")
                      if part.startswith("route=")), None) if "?" in self.path else None
        if route in ("google", "link", "day"):
            path = "/api/watch/" + route
        if path == "/api/watch/google":
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 4097
            code, result = google_watch.handle_request(self.rfile.read(min(max(length, 0), 4097)), self.headers)
            cookie = None
        elif path == "/api/watch/link":
            raw = junction.read_body(self)
            cookie = next(
                (part.strip().split("=", 1)[1] for part in self.headers.get("Cookie", "").split(";")
                 if part.strip().startswith("cut_watch_ref=")),
                None,
            )
            body, failure = junction._parse(raw)
            if failure:
                code, result = failure
            else:
                body = body if isinstance(body, dict) else {}
                ref = body.get("ref")
                if not junction.verify_ref(ref):
                    body["ref"] = cookie
                if not junction.verify_ref(body.get("ref")):
                    if not (junction.api_key() and __import__("os").environ.get("SUPABASE_URL")
                            and __import__("os").environ.get("SUPABASE_ANON_KEY")):
                        message = "Watch connection is not set up on this server."
                        code = 503
                        result = {"ok": False, "error": "watch_off", "message": message}
                        body = None
                    else:
                        from backend.app import bump_named
                        from backend.hosted import today_singapore
                        try:
                            allowed, _ = bump_named("junction", 1, 30)
                            if not allowed:
                                code, result = junction.WATCH_FULL
                                body = None
                        except Exception:
                            code = 503
                            message = "Watch connection is not set up on this server."
                            result = {"ok": False, "error": "watch_off", "message": message}
                            body = None
                if body is None:
                    pass
                else:
                    code, result = junction.process_link(body, self.headers)
                cookie = result.get("ref") if code == 200 else None
        elif path == "/api/watch/day":
            code, result = junction.handle_day(junction.read_body(self), self.headers)
            cookie = None
        else:
            code, result, cookie = 404, {"ok": False, "error": "not_found"}, None

        body = json.dumps(result).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        if cookie:
            origin = self.headers.get("Origin", "")
            is_https = self.headers.get("X-Forwarded-Proto", "").lower() == "https"
            secure = "; Secure" if is_https or origin.lower().startswith("https://") else ""
            self.send_header("Set-Cookie", "cut_watch_ref=%s; Path=/; SameSite=Lax; HttpOnly%s" % (cookie, secure))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
