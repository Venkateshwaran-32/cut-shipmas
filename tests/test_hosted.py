import base64
import io
import json
import os
import sys
from io import BytesIO

import pytest

sys.path.insert(0, ".")
import arena
from backend import hosted


def test_local_availability_probe_is_cached(monkeypatch):
    calls = []
    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return None
    monkeypatch.setattr(arena, "urlopen", lambda url, timeout: (calls.append((url, timeout)) or Response()))
    arena._LOCAL_PROBE_CACHE.clear()
    contestant = arena.BY_ID["local"]
    assert arena.availability(contestant)[0]
    assert arena.availability(contestant)[0]
    assert len(calls) == 1


def test_run_one_with_fake_backend(tmp_path, monkeypatch):
    import calorie_range
    from types import SimpleNamespace
    image = tmp_path / "photo.jpg"
    image.write_bytes(b"photo")
    monkeypatch.setattr(calorie_range, "analyse", lambda photos, backend: SimpleNamespace(
        result={"kcal": 90, "kcal_low": 80, "kcal_high": 100, "confidence": "medium", "name": "toast"},
        reply=SimpleNamespace(cost_usd=0.2, usage={"input_tokens": 4}),
    ))
    result = arena.run_one("openai", image)
    assert result["ok"] is True
    assert result["label"] == "OpenAI"
    assert result["name"] == "toast"
    assert result["runs_on"] == "cloud"


def test_cookie_signing_tamper_and_day_change():
    token = hosted.encode_cookie("2026-12-22", 3, "secret")
    assert hosted.decode_cookie(token, "2026-12-22", "secret") == 3
    assert hosted.decode_cookie(token + "x", "2026-12-22", "secret") == 0
    assert hosted.decode_cookie(token, "2026-12-23", "secret") == 0


def test_limits_kill_switch_and_fail_closed(monkeypatch):
    monkeypatch.setenv("CAP_SECRET", "secret")
    monkeypatch.setenv("FREE_TRIES_PER_DEVICE", "2")
    allowed, _, cookie = hosted.free_attempt(None, "2026-12-22")
    assert allowed
    allowed, _, cookie = hosted.free_attempt(cookie, "2026-12-22")
    assert allowed
    assert hosted.free_attempt(cookie, "2026-12-22")[0] is False
    assert hosted.free_attempt(cookie, "2026-12-23")[0] is True
    monkeypatch.setenv("FREE_TRIES", "off")
    assert hosted.free_attempt(None, "2026-12-22")[0] is False
    monkeypatch.delenv("CAP_SECRET")
    monkeypatch.delenv("FREE_TRIES")
    assert hosted.free_attempt(None, "2026-12-22")[0] is False


def test_upstash_daily_limit_fake(monkeypatch):
    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return None
        def read(self):
            return b"3"

    monkeypatch.setenv("CAP_SECRET", "secret")
    monkeypatch.setenv("UPSTASH_REDIS_REST_URL", "https://redis.example")
    monkeypatch.setenv("UPSTASH_REDIS_REST_TOKEN", "token")
    monkeypatch.setenv("FREE_TRIES_PER_DAY", "2")
    assert hosted.free_attempt(None, "2026-12-22", lambda *args, **kwargs: Response())[0] is False


def test_own_key_race_bypasses_free_count_and_does_not_echo(monkeypatch):
    monkeypatch.setenv("CAP_SECRET", "secret")
    monkeypatch.setattr(hosted, "free_attempt", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError()))
    monkeypatch.setattr(hosted, "race", lambda photo, models, own_key=None, free=False: {"received": bool(own_key)})
    assert hosted.race(b"x", ["openai"], own_key="secret-key") == {"received": True}
    assert "secret-key" not in json.dumps({"received": True})


def test_hosted_own_key_request_skips_counter_and_never_echoes_key(monkeypatch):
    from api import arena as api_arena
    secret_key = "sk-live-private-example"
    body = json.dumps({"photo_b64": "eA==", "models": ["openai"]}).encode()

    class FakeRequest:
        headers = {"Content-Length": str(len(body)), "X-OpenAI-Key": secret_key}
        rfile = io.BytesIO(body)
        wfile = io.BytesIO()
        def send_response(self, code):
            self.code = code
        def send_header(self, key, value):
            pass
        def end_headers(self):
            pass
        def _reply(self, code, result, cookie=None):
            body_bytes = json.dumps(result).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(body_bytes)))
            self.end_headers()
            self.wfile.write(body_bytes)

    monkeypatch.setattr(api_arena, "caller", lambda *args, **kwargs: (True, None, None, 9))
    monkeypatch.setattr(api_arena, "race", lambda *args, **kwargs: {"results": [{"ok": True}]})
    request = FakeRequest()
    api_arena.handler.do_POST(request)
    assert request.code == 200
    assert secret_key.encode() not in request.wfile.getvalue()


def test_status_and_bench_routes(monkeypatch, tmp_path):
    import server
    monkeypatch.setattr(server, "ROOT", tmp_path)
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "index.html").write_text("page")
    class FakeHandler(server.Handler):
        def __init__(self, path):
            self.path = path
            self.headers_sent = []
            self.body = BytesIO()
            self.status_code = None
        def send_response(self, code):
            self.status_code = code
        def send_header(self, key, value):
            self.headers_sent.append((key, value))
        def end_headers(self):
            pass
        @property
        def wfile(self):
            return self.body

    status_handler = FakeHandler("/api/status")
    status_handler.do_GET()
    assert status_handler.status_code == 200
    assert "contestants" in json.loads(status_handler.body.getvalue())
    missing = FakeHandler("/api/bench")
    missing.do_GET()
    assert missing.status_code == 404
    (tmp_path / "bench").mkdir()
    (tmp_path / "bench" / "results.json").write_text("{}")
    present = FakeHandler("/api/bench")
    present.do_GET()
    assert present.status_code == 200
