import io
import json
import os
import sys
import urllib.error
import subprocess

sys.path.insert(0, ".")
from backend import app

def test_supabase_limit_allowed_refused_and_401(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://project.example")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    class Response:
        def __init__(self, payload): self.payload = payload
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self): return json.dumps(self.payload).encode()
    assert app.bump_supabase("token", lambda *a, **k: Response({"allowed": True, "used": 4, "limit": 5})) == (True, 1)
    assert app.bump_supabase("token", lambda *a, **k: Response({"allowed": False, "used": 5, "limit": 5})) == (False, 0)
    def unauthorized(*args, **kwargs): raise urllib.error.HTTPError("url", 401, "bad token", {}, None)
    try:
        app.bump_supabase("token", unauthorized)
        assert False
    except PermissionError:
        pass

def test_process_returns_limit_and_sign_in_errors(monkeypatch):
    original_caller = app.caller
    photo = __import__("base64").b64encode(open("tests/fixtures/plate.png", "rb").read()).decode()
    monkeypatch.setattr(
        app,
        "caller",
        lambda *args, **kwargs: (
            False,
            (429, "limit", "Today's hosted photo limit has been reached."),
            None,
            0,
        ),
    )
    code, result, _ = app.process("meal", {"photo_b64": photo}, {})
    assert code == 429
    assert result["error"] == "limit"

    monkeypatch.setattr(app, "caller", original_caller)
    monkeypatch.setenv("SUPABASE_URL", "https://project.example")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    monkeypatch.setattr(
        app,
        "bump_supabase",
        lambda *args, **kwargs: (_ for _ in ()).throw(PermissionError("invalid token")),
    )
    code, result, _ = app.process(
        "meal",
        {"photo_b64": photo},
        {"Authorization": "Bearer bad-token"},
    )
    assert code == 401
    assert result["error"] == "sign_in_again"


def test_hosted_guest_fails_closed_without_shared_counter(monkeypatch):
    monkeypatch.setenv("FREE_TRIES", "on")
    for name in (
        "SUPABASE_URL",
        "SUPABASE_ANON_KEY",
        "UPSTASH_REDIS_REST_URL",
        "UPSTASH_REDIS_REST_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)
    allowed, failure, cookie, remaining = app.caller({}, cookie=None)
    assert allowed is False
    assert failure[0:2] == (503, "no_counter")
    assert cookie is None
    assert remaining == 0


def test_api_entry_modules_import_from_repo_root_with_clean_pythonpath():
    command = [
        "/Users/taknev/Desktop/hacksprint-1219/.venv/bin/python",
        "-c",
        "import importlib; "
        "[importlib.import_module('api.' + name) for name in "
        "('arena', 'gym', 'meal', 'n5k', 'status', 'watch')]",
    ]
    result = subprocess.run(
        command,
        cwd=".",
        env={"PATH": os.environ.get("PATH", ""), "PYTHONPATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_both_endpoints_use_fake_backend_for_each_caller_kind(monkeypatch):
    from tests.fakes import FakeBackend
    meal = {
        "title": "Toast",
        "kcal": 100,
        "kcal_low": 90,
        "kcal_high": 110,
        "protein": 2,
        "carbs": 20,
        "fat": 1,
        "fibre": 1,
        "confidence": "medium",
        "tags": [],
        "status": "done",
        "question": None,
        "analysis": {"items": [], "assumptions": [], "not_food": False, "liquid": None},
    }
    gym = {"not_equipment": False, "equipment": {"name": "machine", "confidence": "high"}, "matches": []}
    monkeypatch.setattr(
        app,
        "backend_for",
        lambda key=None: (FakeBackend(meal), "Fake")
        if not getattr(app, "_gym", False)
        else (
            FakeBackend(
                {
                    "not_equipment": False,
                    "equipment": {"name": "machine", "confidence": "high"},
                    "matches": [],
                }
            ),
            "Fake",
        ),
    )
    monkeypatch.setattr(app, "caller", lambda *args, **kwargs: (True, None, None, 7))
    valid_photo = "data:image/png;base64," + __import__("base64").b64encode(open("tests/fixtures/plate.png", "rb").read()).decode()
    code, result, _ = app.process("meal", {"photo_b64": valid_photo}, {})
    assert code == 200 and result["meal"]["title"] == "Toast"
    monkeypatch.setattr(
        app,
        "backend_for",
        lambda key=None: (
            FakeBackend(
                {
                    "not_equipment": False,
                    "equipment": {"name": "machine", "confidence": "high"},
                    "matches": [],
                }
            ),
            "Fake",
        ),
    )
    code, result, _ = app.process("gym", {"photo_b64": valid_photo, "plan_today": [], "logged_today": []}, {})
    assert code == 200 and result["gym"] == {**gym, "category": "other", "person_exercising": False}

def test_process_guest_user_and_own_key_paths(monkeypatch):
    from tests.fakes import FakeBackend
    gym_reply = {"not_equipment": False, "equipment": {"name": "machine", "confidence": "high"}, "matches": []}
    monkeypatch.setattr(app, "backend_for", lambda key=None: (FakeBackend(gym_reply), "Fake"))
    calls = []
    monkeypatch.setattr(app, "caller", lambda headers, *args, **kwargs: (calls.append(headers) or (True, None, None, None)))
    photo = __import__("base64").b64encode(open("tests/fixtures/plate.png", "rb").read()).decode()
    for headers in ({}, {"Authorization": "Bearer user-token"}, {"X-OpenAI-Key": "secret"}):
        code, _, _ = app.process("gym", {"photo_b64": photo, "plan_today": [], "logged_today": []}, headers)
        assert code == 200
    assert len(calls) == 3


def test_own_key_bypasses_free_switch_and_counter(monkeypatch):
    from tests.fakes import FakeBackend
    monkeypatch.setenv("FREE_TRIES", "off")
    meal = {
        "title": "Toast", "kcal": 100, "kcal_low": 90, "kcal_high": 110, "protein": 2,
        "carbs": 20, "fat": 1, "fibre": 1, "confidence": "medium", "tags": [],
        "status": "done", "question": None,
        "analysis": {"items": [], "assumptions": [], "not_food": False, "liquid": None},
    }
    monkeypatch.setattr(app, "backend_for", lambda key=None: (FakeBackend(meal), "OpenAI"))
    monkeypatch.setattr(app, "reserve_hosted", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("counter called")))
    photo = __import__("base64").b64encode(open("tests/fixtures/plate.png", "rb").read()).decode()
    code, result, _ = app.process("meal", {"photo_b64": photo}, {"X-OpenAI-Key": "own"})
    assert code == 200
    assert result["free_left"] is None


def test_free_switch_blocks_signed_in_key_but_not_own_key(monkeypatch):
    monkeypatch.setenv("FREE_TRIES", "off")
    monkeypatch.setenv("SUPABASE_URL", "https://project.example")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    ok, failure, _, _ = app.caller({"Authorization": "Bearer token"})
    assert not ok and failure[0] == 503


def test_gym_model_prompt_does_not_contain_plan_or_logged_data():
    from tests.fakes import FakeBackend
    reply = {"not_equipment": False, "equipment": {"name": "leg press machine", "confidence": "high"},
             "matches": [{"exercise": "leg press", "in_plan": False, "confidence": "high"}]}
    backend = FakeBackend(reply)
    from workout_photo.analyse import analyse
    analyse(open("tests/fixtures/plate.png", "rb").read(), [{"name": "secret plan"}], ["private log"], backend=backend)
    user = backend.requests[0].user
    assert "secret plan" not in user
    assert "private log" not in user


def test_schema_requires_proof_and_has_exact_final_setup_statement():
    from pathlib import Path
    schema = Path("supabase/schema.sql").read_text()
    assert "cut_bump_named(name text, weight int, cap int, proof text)" in schema
    assert "encode(sha256(convert_to(coalesce(proof, ''), 'UTF8')), 'hex')" in schema
    proof_line = schema.rstrip().splitlines()[-1]
    assert proof_line.startswith("insert into public.cut_config(key, value) values ('cap_proof_sha256', '__CAP_PROOF_SHA256__')")
    assert proof_line.endswith("on conflict (key) do update set value = excluded.value where excluded.value <> '__CAP_PROOF_SHA256__';")

def test_n5k_and_static_files(tmp_path, monkeypatch):
    import server
    from io import BytesIO
    monkeypatch.setattr(server, "ROOT", tmp_path)
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "app.js").write_text("ok")
    class H(server.Handler):
        def __init__(self, path): self.path = path; self.headers_sent = []; self.body = BytesIO(); self.status_code = None
        def send_response(self, code): self.status_code = code
        def send_header(self, key, value): self.headers_sent.append((key, value))
        def end_headers(self): pass
        @property
        def wfile(self): return self.body
    hit = H("/web/app.js")
    hit.do_GET()
    assert hit.status_code == 200 and hit.body.getvalue() == b"ok"
    traversal = H("/web/%2e%2e/README.md")
    traversal.do_GET()
    assert traversal.status_code == 404
    missing = H("/api/n5k")
    missing.do_GET()
    assert missing.status_code == 404
    (tmp_path / "bench").mkdir()
    (tmp_path / "bench" / "n5k_summary.json").write_text("{}")
    present = H("/api/n5k")
    present.do_GET()
    assert present.status_code == 200 and present.body.getvalue() == b"{}"


def test_meal_rejects_a_long_answers_list_before_any_count_or_model_call(monkeypatch):
    """A visitor must not be able to pad one free photo with megabytes of paid prompt text."""
    from tests.fakes import FakeBackend
    monkeypatch.setattr(app, "backend_for", lambda key=None: (FakeBackend({}), "Fake"))
    monkeypatch.setattr(app, "caller", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("counted")))
    photo = __import__("base64").b64encode(open("tests/fixtures/plate.png", "rb").read()).decode()
    pair = {"question": "q" * 500, "answer": "a" * 500}
    code, result, cookie = app.process("meal", {"photo_b64": photo, "answers": [pair] * (app.MAX_ANSWERS + 1)}, {})
    assert code == 400 and result["error"] == "bad_request" and cookie is None


def test_meal_still_accepts_the_single_answer_the_app_sends(monkeypatch):
    from tests.fakes import FakeBackend
    meal = {
        "title": "Toast", "kcal": 100, "kcal_low": 90, "kcal_high": 110, "protein": 2,
        "carbs": 20, "fat": 1, "fibre": 1, "confidence": "medium", "tags": [],
        "status": "done", "question": None,
        "analysis": {"items": [], "assumptions": [], "not_food": False, "liquid": None},
    }
    monkeypatch.setattr(app, "backend_for", lambda key=None: (FakeBackend(meal), "Fake"))
    monkeypatch.setattr(app, "caller", lambda *args, **kwargs: (True, None, None, 4))
    photo = __import__("base64").b64encode(open("tests/fixtures/plate.png", "rb").read()).decode()
    answers = [{"question": "How much rice?", "answer": "One bowl"}]
    code, result, _ = app.process("meal", {"photo_b64": photo, "answers": answers}, {})
    assert code == 200 and result["meal"]["kcal"] == 100

