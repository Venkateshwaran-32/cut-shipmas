import hashlib
import hmac
import io
import json
import sys
import urllib.error
import urllib.parse

import pytest

sys.path.insert(0, ".")
from backend import junction


DAY = "2026-12-22"
KEY = "sk_us_test-key"
SECRET = "cap-secret"
USER = "5f0d0a3e-1c8b-4f55-9c1e-2a6d3b7c9e10"
OTHER_USER = "9a1b2c3d-0000-4000-8000-123456789abc"
ORIGIN = "https://cut.example.com"
RETURN_TO = ORIGIN + "/web/index.html?tab=watch"
LINK_URL = "https://link.tryvital.io/?token=abc123"
SANDBOX_US = "https://api.sandbox.us.junction.com"


class _Response:
    def __init__(self, payload):
        self.payload = payload
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return None
    def read(self):
        return json.dumps(self.payload).encode()


def _http_error(status, payload):
    return urllib.error.HTTPError("url", status, "failed", {}, io.BytesIO(json.dumps(payload).encode()))


class _Junction:
    """Fake HTTP opener. Replies are queued per "METHOD path" and every call is recorded."""

    def __init__(self, replies):
        self.replies = {route: list(queue) for route, queue in replies.items()}
        self.calls = []

    def __call__(self, request, timeout):
        parts = urllib.parse.urlsplit(request.full_url)
        route = request.get_method() + " " + parts.path
        self.calls.append({
            "route": route,
            "base": parts.scheme + "://" + parts.netloc,
            "query": dict(urllib.parse.parse_qsl(parts.query)),
            "key": request.get_header("X-vital-api-key"),
            "timeout": timeout,
            "body": json.loads(request.data) if request.data else None,
        })
        reply = self.replies[route].pop(0)
        if isinstance(reply, Exception):
            raise reply
        return _Response(reply)

    def routes(self):
        return [call["route"] for call in self.calls]


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("JUNCTION_API_KEY", KEY)
    monkeypatch.setenv("CAP_SECRET", SECRET)
    for name in ("JUNCTION_BASE_URL", "JUNCTION_PROVIDERS", "GOOGLE_HEALTH_CLIENT_ID"):
        monkeypatch.delenv(name, raising=False)


def _ref(user_id, secret=SECRET):
    return user_id + "." + hmac.new(secret.encode(), user_id.encode(), hashlib.sha256).hexdigest()


def _tamper(ref):
    return ref[:-1] + ("0" if ref[-1] != "0" else "1")


def _link(fake, body=None, headers=None):
    body = {"return_to": RETURN_TO} if body is None else body
    headers = {"Origin": ORIGIN} if headers is None else headers
    return junction.process_link(body, headers, fake)


TOKEN_OK = {"link_token": "abc123", "link_web_url": LINK_URL}
USER_OK = {"user_id": USER, "client_user_id": "cut-x", "team_id": "t"}


def test_link_happy_path_creates_user_and_signs_ref():
    fake = _Junction({"POST /v2/user/": [USER_OK], "POST /v2/link/token": [TOKEN_OK]})
    code, result = _link(fake)
    assert code == 200
    assert result == {"ok": True, "link_url": LINK_URL, "ref": _ref(USER)}
    assert fake.routes() == ["POST /v2/user/", "POST /v2/link/token"]
    for call in fake.calls:
        assert call["base"] == SANDBOX_US
        assert call["key"] == KEY
        assert call["timeout"] == 12
    client_user_id = fake.calls[0]["body"]["client_user_id"]
    assert fake.calls[0]["body"] == {"client_user_id": client_user_id}
    assert client_user_id.startswith("cut-")
    assert len(client_user_id) == 36
    assert fake.calls[1]["body"] == {
        "user_id": USER,
        "filter_on_providers": ["garmin", "polar", "google_health"],
        "redirect_url": RETURN_TO,
        "on_error": "redirect",
        "on_close": "redirect",
    }


def test_link_with_existing_ref_reuses_user():
    fake = _Junction({"POST /v2/link/token": [TOKEN_OK]})
    code, result = _link(fake, {"ref": _ref(USER), "return_to": RETURN_TO})
    assert code == 200
    assert result["ref"] == _ref(USER)
    assert fake.routes() == ["POST /v2/link/token"]
    assert fake.calls[0]["body"]["user_id"] == USER


def test_link_with_tampered_ref_creates_a_new_user():
    fake = _Junction({"POST /v2/user/": [{"user_id": OTHER_USER}], "POST /v2/link/token": [TOKEN_OK]})
    code, result = _link(fake, {"ref": _tamper(_ref(USER)), "return_to": RETURN_TO})
    assert code == 200
    assert result["ref"] == _ref(OTHER_USER)
    assert fake.routes() == ["POST /v2/user/", "POST /v2/link/token"]


def test_link_user_already_exists_uses_returned_user_id():
    exists = _http_error(400, {"detail": {"error_message": "Client user id already exists.", "user_id": USER}})
    fake = _Junction({"POST /v2/user/": [exists], "POST /v2/link/token": [TOKEN_OK]})
    code, result = _link(fake)
    assert code == 200
    assert result["ref"] == _ref(USER)
    assert fake.calls[1]["body"]["user_id"] == USER


@pytest.mark.parametrize("status", [400, 422])
def test_link_retries_once_without_provider_filter(status):
    refused = _http_error(status, {"detail": "Unknown provider"})
    fake = _Junction({"POST /v2/user/": [USER_OK], "POST /v2/link/token": [refused, TOKEN_OK]})
    code, result = _link(fake)
    assert code == 200
    assert result["link_url"] == LINK_URL
    assert "filter_on_providers" in fake.calls[1]["body"]
    assert "filter_on_providers" not in fake.calls[2]["body"]
    assert fake.calls[2]["body"]["redirect_url"] == RETURN_TO


def test_link_token_failures_give_watch_failed():
    twice = [_http_error(422, {}), _http_error(422, {})]
    fake = _Junction({"POST /v2/user/": [USER_OK], "POST /v2/link/token": twice})
    assert _link(fake) == junction.LINK_FAILED
    assert len(fake.calls) == 3
    fake = _Junction({"POST /v2/user/": [USER_OK], "POST /v2/link/token": [_http_error(500, {})]})
    assert _link(fake) == junction.LINK_FAILED
    assert len(fake.calls) == 2
    not_https = {"link_token": "t", "link_web_url": "javascript:alert(1)"}
    fake = _Junction({"POST /v2/user/": [USER_OK], "POST /v2/link/token": [not_https]})
    assert _link(fake) == junction.LINK_FAILED


def test_link_rejects_bad_return_to():
    bad_values = [
        "https://evil.example.com/web/index.html",
        "http://cut.example.com/web/index.html",
        "https://cut.example.com:8443/web/index.html",
        "https://cut.example.com@evil.example.com/",
        "https://evil.example.com\\@cut.example.com/",
        "/web/index.html",
        "javascript:alert(1)",
        "",
        None,
        42,
    ]
    fake = _Junction({})
    for value in bad_values:
        code, result = _link(fake, {"return_to": value})
        assert code == 400, value
        assert result["ok"] is False
        assert result["error"] == "bad_request"
        assert result["message"]
    assert _link(fake, {"return_to": RETURN_TO}, {"Origin": "null"})[0] == 400
    assert _link(fake, {"return_to": RETURN_TO}, {})[0] == 400
    assert _link(fake, ["not", "an", "object"])[0] == 400
    assert fake.calls == []


def test_link_return_to_falls_back_to_host_header_and_default_ports():
    fake = _Junction({"POST /v2/user/": [USER_OK, USER_OK], "POST /v2/link/token": [TOKEN_OK, TOKEN_OK]})
    local = {"return_to": "http://localhost:8787/?tab=watch"}
    assert _link(fake, local, {"Host": "localhost:8787"})[0] == 200
    assert _link(fake, {"return_to": "https://cut.example.com:443/"}, {"Origin": ORIGIN})[0] == 200
    assert _link(_Junction({}), {"return_to": "https://localhost:8787/"}, {"Host": "localhost:8787"})[0] == 400


def test_not_configured_gives_watch_off(monkeypatch):
    monkeypatch.delenv("JUNCTION_API_KEY")
    fake = _Junction({})
    expected = (503, {"ok": False, "error": "watch_off", "message": "Watch connection is not set up on this server."})
    assert _link(fake) == expected
    assert junction.process_day({"ref": _ref(USER), "day": DAY}, {}, fake) == expected
    assert junction.handle_link(b"not json", {"Origin": ORIGIN}, fake) == expected
    assert fake.calls == []


def test_link_user_creation_refused_gives_watch_full():
    full = (503, {"ok": False, "error": "watch_full", "message": "All tester slots for watch connection are used up."})
    refusals = [
        _http_error(400, {"detail": "You have reached the user limit for the sandbox."}),
        _http_error(429, {}),
        _http_error(500, {"detail": {"error_message": "Team user limit exceeded."}}),
    ]
    for refusal in refusals:
        fake = _Junction({"POST /v2/user/": [refusal]})
        assert _link(fake) == full
        assert fake.routes() == ["POST /v2/user/"]


def test_link_user_creation_unauthorized_means_invalid_server_key():
    expected = (
        503,
        {
            "ok": False,
            "error": "watch_off",
            "message": "Watch connection is not set up correctly on this server.",
        },
    )
    for status in (401, 403):
        fake = _Junction({"POST /v2/user/": [_http_error(status, {"detail": "Forbidden"})]})
        assert _link(fake) == expected


def test_link_other_user_creation_failures_give_watch_failed():
    failed = (502, {"ok": False, "error": "watch_failed", "message": "Could not start the watch connection. Try again."})
    for failure in (_http_error(500, {"detail": "boom"}), RuntimeError("network"), {"no_user_id": True}):
        fake = _Junction({"POST /v2/user/": [failure]})
        assert _link(fake) == failed


def _activity(provider, steps, **extra):
    item = {
        "calendar_date": DAY,
        "steps": steps,
        "calories_total": 2400,
        "calories_active": 500,
        "distance": 7000,
        "source": {"provider": provider, "type": "watch"},
    }
    item.update(extra)
    return item


def _day(fake, body=None):
    body = {"ref": _ref(USER), "day": DAY} if body is None else body
    return junction.process_day(body, {}, fake)


def _day_fake(activity, providers=None):
    if providers is None:
        providers = [{"name": "Garmin", "slug": "garmin", "status": "connected", "logo": "https://logo"}]
    return _Junction({
        "GET /v2/user/providers/" + USER: [{"providers": providers}],
        "GET /v2/summary/activity/" + USER: [{"activity": activity}],
    })


def test_day_happy_path_with_two_sources_picks_most_steps():
    activity = [
        _activity("polar", None, calories_total=9999),
        _activity("garmin", 10000),
        _activity("google_health", 4000),
        _activity("garmin", 99999, calendar_date="2026-12-23"),
    ]
    fake = _day_fake(activity)
    code, result = _day(fake)
    assert code == 200
    assert result == {
        "ok": True,
        "providers": [{"name": "Garmin", "slug": "garmin", "status": "connected"}],
        "watch": {"source": "Garmin", "day": DAY, "steps": 10000, "active_kcal": 500, "total_kcal": 2400, "distance_km": 7.0},
    }
    assert sorted(fake.routes()) == ["GET /v2/summary/activity/" + USER, "GET /v2/user/providers/" + USER]
    for call in fake.calls:
        assert call["key"] == KEY
        assert call["timeout"] == 12
        assert call["body"] is None
    summary = [call for call in fake.calls if "summary" in call["route"]][0]
    assert summary["query"] == {"start_date": DAY, "end_date": "2026-12-23"}


def test_day_rounding_nulls_and_unknown_source_name():
    item = _activity("google_health", 8431.0, calories_active=412.6, calories_total=None, distance=5904.4)
    code, result = _day(_day_fake([item], providers=[]))
    assert code == 200
    assert result["providers"] == []
    assert result["watch"] == {
        "source": "Google Health",
        "day": DAY,
        "steps": 8431,
        "active_kcal": 413,
        "total_kcal": None,
        "distance_km": 5.9,
    }
    only_nulls = _activity("polar", None, calories_active=None, calories_total=None, distance=None)
    code, result = _day(_day_fake([only_nulls], providers=[]))
    assert result["watch"] == {"source": "Polar", "day": DAY, "steps": None, "active_kcal": None, "total_kcal": None, "distance_km": None}


def test_day_with_no_data_returns_null_watch():
    code, result = _day(_day_fake([]))
    assert code == 200
    assert result["watch"] is None
    assert result["providers"] == [{"name": "Garmin", "slug": "garmin", "status": "connected"}]
    other_day = _activity("garmin", 5000, calendar_date="2026-12-21")
    code, result = _day(_day_fake([other_day]))
    assert code == 200
    assert result["watch"] is None


def test_day_rejects_bad_ref_and_bad_day():
    fake = _Junction({})
    good = _ref(USER)
    bad_refs = [
        _tamper(good),
        _ref(USER, "another-secret"),
        OTHER_USER + "." + good.rsplit(".", 1)[1],
        USER,
        "",
        None,
        42,
        _ref("../../v2/user"),
    ]
    for ref in bad_refs:
        code, result = _day(fake, {"ref": ref, "day": DAY})
        assert code == 400, ref
        assert result["ok"] is False
        assert result["error"] == "bad_request"
        assert result["message"]
    assert _day(fake, {"day": DAY})[0] == 400
    assert _day(fake, {"ref": good, "day": "2026-02-30"})[0] == 400
    assert _day(fake, {"ref": good})[0] == 400
    assert _day(fake, "not an object")[0] == 400
    assert fake.calls == []


def test_day_junction_failures_give_watch_failed():
    failures = [_http_error(500, {}), _http_error(404, {"detail": "User not found"}), RuntimeError("network")]
    for failure in failures:
        fake = _Junction({
            "GET /v2/user/providers/" + USER: [{"providers": []}],
            "GET /v2/summary/activity/" + USER: [failure],
        })
        code, result = _day(fake)
        assert code == 502
        assert result["ok"] is False
        assert result["error"] == "watch_failed"
    fake = _Junction({
        "GET /v2/user/providers/" + USER: [_http_error(500, {})],
        "GET /v2/summary/activity/" + USER: [{"activity": [_activity("garmin", 1)]}],
    })
    assert _day(fake)[0] == 502


def test_ref_signing_key_falls_back_to_api_key_hash(monkeypatch):
    assert junction.sign_ref(USER) == _ref(USER)
    assert junction.verify_ref(_ref(USER)) == USER
    monkeypatch.delenv("CAP_SECRET")
    assert junction.verify_ref(_ref(USER)) is None
    key = hashlib.sha256(KEY.encode()).digest()
    expected = USER + "." + hmac.new(key, USER.encode(), hashlib.sha256).hexdigest()
    assert junction.sign_ref(USER) == expected
    assert junction.verify_ref(expected) == USER
    monkeypatch.setenv("JUNCTION_API_KEY", "sk_us_rotated")
    assert junction.verify_ref(expected) is None


def test_free_try_cookie_is_not_a_valid_ref():
    from backend import hosted
    cookie = hosted.encode_cookie(DAY, 3, SECRET)
    assert junction.verify_ref(cookie) is None


def test_base_url_from_key_prefix_and_override(monkeypatch):
    assert junction.base_url("sk_us_abc") == "https://api.sandbox.us.junction.com"
    assert junction.base_url("sk_eu_abc") == "https://api.sandbox.eu.junction.com"
    assert junction.base_url("pk_us_abc") == "https://api.us.junction.com"
    assert junction.base_url("pk_eu_abc") == "https://api.eu.junction.com"
    monkeypatch.setenv("JUNCTION_BASE_URL", "https://junction.internal.example/")
    assert junction.base_url("pk_eu_abc") == "https://junction.internal.example"
    fake = _Junction({"POST /v2/link/token": [TOKEN_OK]})
    assert _link(fake, {"ref": _ref(USER), "return_to": RETURN_TO})[0] == 200
    assert fake.calls[0]["base"] == "https://junction.internal.example"


def test_providers_env_sets_the_filter(monkeypatch):
    monkeypatch.setenv("JUNCTION_PROVIDERS", " garmin , fitbit,, ")
    fake = _Junction({"POST /v2/link/token": [TOKEN_OK]})
    assert _link(fake, {"ref": _ref(USER), "return_to": RETURN_TO})[0] == 200
    assert fake.calls[0]["body"]["filter_on_providers"] == ["garmin", "fitbit"]
    monkeypatch.setenv("JUNCTION_PROVIDERS", "")
    assert junction.providers_filter() == ["garmin", "polar", "google_health"]


def test_handle_request_size_and_json_checks():
    fake = _Junction({"POST /v2/user/": [USER_OK], "POST /v2/link/token": [TOKEN_OK]})
    raw = json.dumps({"return_to": RETURN_TO}).encode()
    assert junction.handle_link(raw, {"Origin": ORIGIN}, fake)[0] == 200
    oversize = b" " * 4097
    for run in (junction.handle_link, junction.handle_day):
        code, result = run(oversize, {"Origin": ORIGIN}, _Junction({}))
        assert code == 400
        assert result["error"] == "bad_request"
        assert run(b"not json", {"Origin": ORIGIN}, _Junction({}))[0] == 400
        assert run(None, {"Origin": ORIGIN}, _Junction({}))[0] == 400
    day_fake = _day_fake([_activity("garmin", 10000)])
    raw = json.dumps({"ref": _ref(USER), "day": DAY}).encode()
    assert junction.handle_day(raw, {}, day_fake)[0] == 200


def test_status_watch_shapes_local_and_hosted(monkeypatch):
    import server
    from backend import hosted
    monkeypatch.delenv("JUNCTION_API_KEY")
    assert server.status()["watch"] is None
    assert hosted.status()["watch"] is None
    monkeypatch.setenv("JUNCTION_API_KEY", KEY)
    expected = {"google_client_id": None, "junction": True}
    assert server.status()["watch"] == expected
    assert hosted.status()["watch"] == expected
    monkeypatch.setenv("GOOGLE_HEALTH_CLIENT_ID", "client.apps.googleusercontent.com")
    expected = {"google_client_id": "client.apps.googleusercontent.com", "junction": True}
    assert server.status()["watch"] == expected
    assert hosted.status()["watch"] == expected
    monkeypatch.delenv("JUNCTION_API_KEY")
    expected = {"google_client_id": "client.apps.googleusercontent.com", "junction": False}
    assert server.status()["watch"] == expected
    assert hosted.status()["watch"] == expected
    assert KEY not in json.dumps(server.status())


class _FakeRequest:
    """Mixin that captures what a BaseHTTPRequestHandler writes, without a socket."""

    def __init__(self, path, body, headers=None):
        self.path = path
        self.headers = {"Content-Length": str(len(body)), "Origin": ORIGIN}
        self.headers.update(headers or {})
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.status_code = None
        self.headers_sent = []

    def send_response(self, code):
        self.status_code = code

    def send_header(self, key, value):
        self.headers_sent.append((key, value))

    def end_headers(self):
        pass

    def reply(self):
        return json.loads(self.wfile.getvalue())


def test_local_server_routes(monkeypatch):
    import server

    class Local(_FakeRequest, server.Handler):
        pass

    monkeypatch.delenv("JUNCTION_API_KEY")
    for path in ("/api/watch/link", "/api/watch/day?x=1"):
        request = Local(path, b"{}")
        request.do_POST()
        assert request.status_code == 503
        assert request.reply()["error"] == "watch_off"
    monkeypatch.setenv("JUNCTION_API_KEY", KEY)
    request = Local("/api/watch/day", json.dumps({"ref": "bad", "day": DAY}).encode())
    request.do_POST()
    assert request.status_code == 400
    assert request.reply()["error"] == "bad_request"
    request = Local("/api/watch/link", json.dumps({"return_to": "https://evil.example.com/"}).encode())
    request.do_POST()
    assert request.status_code == 400
    request = Local("/api/watch/link", b" " * 5000)
    request.do_POST()
    assert request.status_code == 400
    assert request.reply()["message"] == "The request body is too large."
    request = Local("/api/watch/link", b"{}", {"Content-Length": "abc"})
    request.do_POST()
    assert request.status_code == 400


def test_vercel_functions_and_config(monkeypatch):
    from pathlib import Path
    from api import watch

    class Link(_FakeRequest, watch.handler):
        pass

    class Day(_FakeRequest, watch.handler):
        pass

    request = Day("/api/watch/day", json.dumps({"ref": _ref(USER)[:-2], "day": DAY}).encode())
    request.do_POST()
    assert request.status_code == 400
    assert ("Content-Type", "application/json") in request.headers_sent
    monkeypatch.delenv("JUNCTION_API_KEY")
    request = Link("/api/watch/link", json.dumps({"return_to": RETURN_TO}).encode())
    request.do_POST()
    assert request.status_code == 503
    assert request.reply()["error"] == "watch_off"
    config = json.loads((Path(__file__).resolve().parents[1] / "vercel.json").read_text())
    rewrites = {item["source"]: item["destination"] for item in config["rewrites"]}
    assert rewrites["/api/watch/(google|link|day)"] == "/api/watch.py?route=$1"
    assert config["functions"]["api/watch.py"] == {"maxDuration": 30}
