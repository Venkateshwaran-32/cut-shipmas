"""Serve the optional N5K summary."""
from http.server import BaseHTTPRequestHandler
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, ROOT / "src"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = ROOT / "bench" / "n5k_summary.json"
        code = 200 if path.is_file() else 404
        body = path.read_bytes() if code == 200 else b'{"error": "not run"}'
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
