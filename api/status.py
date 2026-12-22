"""Vercel status endpoint."""
from http.server import BaseHTTPRequestHandler
from pathlib import Path
import json
import os
import sys

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, ROOT / "src"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from backend.hosted import COOKIE_NAME, status


class handler(BaseHTTPRequestHandler):
    """Serve contestant availability and free try status."""

    def do_GET(self):
        cookie = self.headers.get("Cookie", "")
        value = next(
            (part.strip().split("=", 1)[1] for part in cookie.split(";")
             if part.strip().startswith(COOKIE_NAME + "=")),
            None,
        )
        result = status(value)
        if os.environ.get("SIGN_IN", "off").lower() == "on" and os.environ.get("SUPABASE_URL") and os.environ.get("SUPABASE_ANON_KEY"):
            result["supabase"] = {"url": os.environ["SUPABASE_URL"], "anon_key": os.environ["SUPABASE_ANON_KEY"]}
        else:
            result["supabase"] = None
        result["limits"] = {
            "per_device": int(os.environ.get("FREE_TRIES_PER_DEVICE", "5")),
            "total_per_day": 200,
        }
        result["free_left"] = result.get("free_tries_left")
        body = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
