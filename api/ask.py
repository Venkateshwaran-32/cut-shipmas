"""Vercel endpoint for Ask Cut: a short AI text reply. The model key stays on the server."""
from http.server import BaseHTTPRequestHandler
from pathlib import Path
import json
import sys
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
from backend.ask import process_ask

MAX_BODY = 64 * 1024


class handler(BaseHTTPRequestHandler):
    def _send(self, status, result):
        body = json.dumps(result).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        try:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except (TypeError, ValueError):
                length = -1
            if length < 0:
                return self._send(400, {"ok": False, "error": "bad_request", "message": "The request could not be processed."})
            if length > MAX_BODY:
                return self._send(413, {"ok": False, "error": "too_large", "message": "That message is too long."})
            try:
                data = json.loads(self.rfile.read(length))
            except Exception:
                data = None
            status, result, _ = process_ask(data, self.headers)
            self._send(status, result)
        except Exception:
            self._send(500, {"ok": False, "error": "server_error", "message": "The server could not process the request."})
