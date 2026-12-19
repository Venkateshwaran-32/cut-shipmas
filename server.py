"""Local web front end for the arena: drop a food photo, watch the models race.

    python server.py            # http://localhost:8787

POST /api/arena  {photo_b64, truth?, models?}  runs arena.py and returns its JSON.
                 Uses Daytona when DAYTONA_API_KEY is set, local threads otherwise.
GET  /api/status which keys are present (never their values).
GET  /api/example the logged example run in examples/sample_run.json.

Photos are written to a temp file for the run and deleted straight after.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from arena import DEFAULT_MODELS, load_env  # noqa: E402

PORT = int(os.environ.get("PORT", "8787"))
MAX_BYTES = 8 * 1024 * 1024


def status() -> dict:
    return {
        "qwen_key": bool(os.environ.get("DASHSCOPE_API_KEY")),
        "daytona_key": bool(os.environ.get("DAYTONA_API_KEY")),
        "alook_webhook": bool(os.environ.get("ALOOK_WEBHOOK_URL")),
        "base_url": os.environ.get("QWEN_BASE_URL", "QwenCloud ap-southeast-1 (default)"),
        "models": DEFAULT_MODELS,
    }


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: bytes, kind: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, data: dict) -> None:
        self._send(code, json.dumps(data).encode())

    def do_GET(self) -> None:
        if self.path == "/api/status":
            return self._json(200, status())
        if self.path == "/api/example":
            return self._send(200, (ROOT / "examples" / "sample_run.json").read_bytes())
        if self.path in ("/", "/index.html"):
            return self._send(200, (ROOT / "web" / "index.html").read_bytes(), "text/html; charset=utf-8")
        self._json(404, {"error": "not found"})

    def do_POST(self) -> None:
        if self.path != "/api/arena":
            return self._json(404, {"error": "not found"})
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BYTES:
            return self._json(413, {"error": "photo too large"})
        try:
            data = json.loads(self.rfile.read(length))
            photo = base64.b64decode(data["photo_b64"].split(",", 1)[-1])
        except (ValueError, KeyError) as exc:
            return self._json(400, {"error": "bad request: %s" % exc})
        state = status()
        if not state["qwen_key"]:
            return self._json(200, {"missing": ["DASHSCOPE_API_KEY"], "status": state})
        models = [m for m in data.get("models", DEFAULT_MODELS) if isinstance(m, str)][:4]
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as handle:
            handle.write(photo)
            path = handle.name
        try:
            cmd = [sys.executable, str(ROOT / "arena.py"), path, "--json", "--models", ",".join(models)]
            if data.get("truth"):
                cmd += ["--truth", str(int(data["truth"]))]
            if not state["daytona_key"]:
                cmd.append("--local")
            run = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            payload = json.loads(run.stdout.strip().splitlines()[-1]) if run.returncode == 0 else {"error": run.stderr[-400:]}
            payload["mode"] = "daytona" if state["daytona_key"] else "local"
            self._json(200, payload)
        except Exception as exc:  # report, never crash the demo
            self._json(500, {"error": "%s: %s" % (type(exc).__name__, exc)})
        finally:
            os.unlink(path)


if __name__ == "__main__":
    load_env()
    print("cut-qwen arena on http://localhost:%d  (keys: %s)" % (PORT, status()))
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
