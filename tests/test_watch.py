import io
import json
import sys
import urllib.error

sys.path.insert(0, ".")
from backend import google_watch as watch


DAY = "2026-12-22"
TOKEN = "short-lived-private-token"


def _payload(data_type):
    values = {
        "steps": {"steps": {"countSum": "8431"}},
        "active-energy-burned": {"activeEnergyBurned": {"kcalSum": 412.3}},
        "distance": {"distance": {"millimetersSum": "5900000"}},
    }
    return {"rollupDataPoints": [{"civilStartTime": {"date": {"year": 2026, "month": 12, "day": 22}}, **values[data_type]}]}


def _opener_for(responses):
    def opener(request, timeout):
        assert request.get_header("Authorization") == "Bearer " + TOKEN
        assert timeout == 12
        data_type = request.full_url.split("/dataTypes/")[1].split("/")[0]
        response = responses[data_type]
        if isinstance(response, Exception):
            raise response
        return _Response(response)
    return opener


class _Response:
    def __init__(self, payload):
        self.payload = payload
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return None
    def read(self):
        return json.dumps(self.payload).encode()


def _all(responses=None):
    responses = responses or {kind: _payload(kind) for kind in ("steps", "active-energy-burned", "distance")}
    return {kind: responses.get(kind) for kind in ("steps", "active-energy-burned", "distance")}


def test_watch_happy_path_and_request_shape():
    calls = []
    def opener(request, timeout):
        kind = request.full_url.split("/dataTypes/")[1].split("/")[0]
        if kind == "sleep":
            return _Response({})
        calls.append((request.full_url, json.loads(request.data)))
        return _Response(_payload(kind))
    code, result = watch.process({"day": DAY}, {"X-Google-Token": TOKEN}, opener)
    assert code == 200
    assert result["watch"] == {"source": "Google Health", "day": DAY, "steps": 8431, "active_kcal": 412, "distance_km": 5.9,
                               "sleep_minutes": None, "sleep_status": "none"}
    assert len(calls) == 3
    assert calls[0][1]["windowSizeDays"] == 1


def test_watch_no_data_returns_nulls():
    empty = {"rollupDataPoints": []}
    responses = {kind: empty for kind in ("steps", "active-energy-burned", "distance")}
    code, result = watch.process({"day": DAY}, {"X-Google-Token": TOKEN}, _opener_for(responses))
    assert code == 200
    assert result["watch"]["steps"] is None
    assert result["watch"]["active_kcal"] is None
    assert result["watch"]["distance_km"] is None


def test_watch_google_401_and_403():
    for status, expected, error in (
        (401, 401, "watch_sign_in_again"),
        (403, 403, "watch_not_allowed"),
    ):
        failure = urllib.error.HTTPError("url", status, "failed", {}, io.BytesIO())
        responses = {kind: failure for kind in ("steps", "active-energy-burned", "distance")}
        code, result = watch.process({"day": DAY}, {"X-Google-Token": TOKEN}, _opener_for(responses))
        assert code == expected
        assert result["error"] == error


def test_watch_partial_and_total_failures():
    responses = _all()
    responses["distance"] = RuntimeError("network")
    code, result = watch.process({"day": DAY}, {"X-Google-Token": TOKEN}, _opener_for(responses))
    assert code == 200
    assert result["watch"]["distance_km"] is None
    failures = {kind: RuntimeError("network") for kind in responses}
    code, result = watch.process({"day": DAY}, {"X-Google-Token": TOKEN}, _opener_for(failures))
    assert code == 502
    assert result["error"] == "watch_failed"


def test_single_google_forbidden_preserves_other_data_types():
    forbidden = urllib.error.HTTPError("url", 403, "failed", {}, io.BytesIO())
    responses = _all()
    responses["distance"] = forbidden
    code, result = watch.process({"day": DAY}, {"X-Google-Token": TOKEN}, _opener_for(responses))
    assert code == 200
    assert result["watch"]["steps"] == 8431
    assert result["watch"]["distance_km"] is None


def test_watch_rejects_missing_token_bad_day_and_oversize():
    assert watch.process({"day": DAY}, {})[0] == 400
    assert watch.process({"day": "2026-02-30"}, {"X-Google-Token": TOKEN})[0] == 400
    assert watch.handle_request(b" " * 4097, {"X-Google-Token": TOKEN})[0] == 400


def test_local_and_hosted_status_watch_client_id(monkeypatch):
    import server
    monkeypatch.delenv("GOOGLE_HEALTH_CLIENT_ID", raising=False)
    monkeypatch.delenv("JUNCTION_API_KEY", raising=False)
    assert server.status()["watch"] is None
    from backend import hosted
    assert hosted.status()["watch"] is None
    monkeypatch.setenv("GOOGLE_HEALTH_CLIENT_ID", "client.apps.googleusercontent.com")
    expected = {"google_client_id": "client.apps.googleusercontent.com", "junction": False}
    assert server.status()["watch"] == expected
    assert hosted.status()["watch"] == expected


def _sleep_point(minutes, end_day=22, main=True, nap=False):
    return {"sleep": {
        "interval": {
            "startTime": "2026-12-21T15:10:00Z",
            "endTime": "2026-12-21T23:05:00Z",
            "civilEndTime": {"date": {"year": 2026, "month": 12, "day": end_day}, "time": {"hours": 7, "minutes": 5}},
        },
        "type": "STAGES",
        "metadata": {"mainSleep": main, "nap": nap, "processed": True},
        "summary": {"minutesInSleepPeriod": str(minutes + 40), "minutesAsleep": str(minutes), "minutesAwake": "40"},
    }}


def _with_sleep(sleep_response):
    responses = _all()
    responses["sleep"] = sleep_response
    return responses


def _assert_three_figures(result):
    assert result["ok"] is True
    assert result["watch"]["steps"] == 8431
    assert result["watch"]["active_kcal"] == 412
    assert result["watch"]["distance_km"] == 5.9


def test_sleep_ok_and_request_shape():
    seen = []
    def opener(request, timeout):
        assert request.get_header("Authorization") == "Bearer " + TOKEN
        assert timeout == 12
        kind = request.full_url.split("/dataTypes/")[1].split("/")[0].split("?")[0]
        if kind == "sleep":
            seen.append(request)
            return _Response({"dataPoints": [_sleep_point(431)]})
        return _Response(_payload(kind))
    code, result = watch.process({"day": DAY}, {"X-Google-Token": TOKEN}, opener)
    assert code == 200
    _assert_three_figures(result)
    assert result["watch"]["sleep_minutes"] == 431
    assert result["watch"]["sleep_status"] == "ok"
    assert len(seen) == 1
    request = seen[0]
    assert request.get_method() == "GET"
    assert request.data is None
    import urllib.parse
    parts = urllib.parse.urlsplit(request.full_url)
    assert parts.scheme + "://" + parts.netloc + parts.path == "https://health.googleapis.com/v4/users/me/dataTypes/sleep/dataPoints"
    assert urllib.parse.parse_qs(parts.query) == {"filter": [
        'sleep.interval.civil_end_time >= "2026-12-22" AND sleep.interval.civil_end_time < "2026-12-23"']}


def test_sleep_picks_main_sleep_over_nap_and_ignores_other_days():
    points = [_sleep_point(95, main=False, nap=True), _sleep_point(402), _sleep_point(999, end_day=21),
              _sleep_point(120, main=False)]
    code, result = watch.process({"day": DAY}, {"X-Google-Token": TOKEN}, _opener_for(_with_sleep({"dataPoints": points})))
    assert code == 200
    assert result["watch"]["sleep_minutes"] == 402
    assert result["watch"]["sleep_status"] == "ok"
    points = [_sleep_point(95, main=False, nap=True), _sleep_point(120, main=False)]
    code, result = watch.process({"day": DAY}, {"X-Google-Token": TOKEN}, _opener_for(_with_sleep({"dataPoints": points})))
    assert result["watch"]["sleep_minutes"] == 120


def test_sleep_none_recorded():
    for empty in ({}, {"dataPoints": []}):
        code, result = watch.process({"day": DAY}, {"X-Google-Token": TOKEN}, _opener_for(_with_sleep(empty)))
        assert code == 200
        _assert_three_figures(result)
        assert result["watch"]["sleep_minutes"] is None
        assert result["watch"]["sleep_status"] == "none"


def test_sleep_not_granted_keeps_steps():
    for status in (401, 403):
        failure = urllib.error.HTTPError("url", status, "failed", {}, io.BytesIO())
        code, result = watch.process({"day": DAY}, {"X-Google-Token": TOKEN}, _opener_for(_with_sleep(failure)))
        assert code == 200
        _assert_three_figures(result)
        assert result["watch"]["sleep_minutes"] is None
        assert result["watch"]["sleep_status"] == "not_granted"


def test_sleep_errors_keep_steps():
    failures = (
        urllib.error.HTTPError("url", 404, "failed", {}, io.BytesIO()),
        urllib.error.HTTPError("url", 500, "failed", {}, io.BytesIO()),
        TimeoutError("timed out"),
        RuntimeError("network"),
    )
    for failure in failures:
        code, result = watch.process({"day": DAY}, {"X-Google-Token": TOKEN}, _opener_for(_with_sleep(failure)))
        assert code == 200
        _assert_three_figures(result)
        assert result["watch"]["sleep_minutes"] is None
        assert result["watch"]["sleep_status"] == "error"


def test_sleep_malformed_payload_keeps_steps():
    malformed = (
        [],
        "nope",
        {"dataPoints": "nope"},
        {"dataPoints": [None]},
        {"dataPoints": [{"sleep": {}}]},
        {"dataPoints": [{"sleep": {"summary": {"minutesAsleep": "abc"}}}]},
        {"dataPoints": [{"sleep": {"summary": {"minutesAsleep": True}}}]},
        {"dataPoints": [{"sleep": {"interval": {"civilEndTime": {"date": {}}}, "summary": {"minutesAsleep": "400"}}}]},
    )
    for payload in malformed:
        code, result = watch.process({"day": DAY}, {"X-Google-Token": TOKEN}, _opener_for(_with_sleep(payload)))
        assert code == 200
        _assert_three_figures(result)
        assert result["watch"]["sleep_minutes"] is None
        assert result["watch"]["sleep_status"] == "error"


def test_sleep_never_changes_total_failure_codes():
    for status, expected in ((401, 401), (403, 403)):
        failure = urllib.error.HTTPError("url", status, "failed", {}, io.BytesIO())
        responses = {kind: failure for kind in ("steps", "active-energy-burned", "distance")}
        responses["sleep"] = {"dataPoints": [_sleep_point(431)]}
        code, result = watch.process({"day": DAY}, {"X-Google-Token": TOKEN}, _opener_for(responses))
        assert code == expected
        assert "watch" not in result
