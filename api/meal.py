"""Vercel meal analysis endpoint."""
from http.server import BaseHTTPRequestHandler
from pathlib import Path
import json
import sys
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
from backend.app import process
from backend.hosted import COOKIE_NAME

class handler(BaseHTTPRequestHandler):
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
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except (TypeError, ValueError):
            length = -1
        if length < 0:
            status, result, new_cookie = 400, {"ok": False, "error": "bad_request", "message": "The request could not be processed."}, None
        elif length > 8 * 1024 * 1024:
            body = b'{"ok":false,"error":"too_large","message":"That photo is too large."}'
            self.send_response(413)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        else:
            try:
                data = json.loads(self.rfile.read(length))
            except Exception:
                data = None
            cookie = next(
            (
                part.strip().split("=", 1)[1]
                for part in self.headers.get("Cookie", "").split(";")
                if part.strip().startswith(COOKIE_NAME + "=")
            ),
            None,
            )
            status, result, new_cookie = process("meal", data, self.headers, cookie=cookie)
        body = json.dumps(result).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        if new_cookie:
            self.send_header("Set-Cookie", "%s=%s; Path=/; SameSite=Lax; Secure; HttpOnly" % (COOKIE_NAME, new_cookie))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
