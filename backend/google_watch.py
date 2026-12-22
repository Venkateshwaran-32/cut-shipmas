"""Google Health daily watch data endpoint implementation."""
from __future__ import annotations

import json
import logging
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

URL = "https://health.googleapis.com/v4/users/me/dataTypes/%s/dataPoints:dailyRollUp"
# Sleep is a session type: Google lists it with dataPoints.list (GET), not dailyRollUp.
# Reading it needs the scope https://www.googleapis.com/auth/googlehealth.sleep.readonly
SLEEP_URL = "https://health.googleapis.com/v4/users/me/dataTypes/sleep/dataPoints"
MAX_BODY = 4096


class GoogleStatusError(Exception):
    def __init__(self, status: int):
        self.status = status


def _request(data_type: str, day: date, next_day: date, token: str, http_open=None):
    opener = http_open or urllib.request.urlopen
    body = {
        "range": {
            "start": {"date": {"year": day.year, "month": day.month, "day": day.day}},
            "end": {"date": {"year": next_day.year, "month": next_day.month, "day": next_day.day}},
        },
        "windowSizeDays": 1,
    }
    request = urllib.request.Request(
        URL % data_type,
        data=json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with opener(request, timeout=12) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise GoogleStatusError(exc.code) from exc
        if exc.code == 400:
            detail = exc.read(200).decode("utf-8", "replace")[:200]
            logging.warning("Google Health returned 400: %s", detail)
            raise GoogleStatusError(400) from exc
        raise


def _point_number(payload, day: date, field: str, key: str, convert):
    points = payload.get("rollupDataPoints", [])
    if not isinstance(points, list):
        return None
    for point in points:
        try:
            date_parts = point["civilStartTime"]["date"]
            point_day = date(int(date_parts["year"]), int(date_parts["month"]), int(date_parts["day"]))
            if point_day == day:
                value = point[field][key]
                return convert(value)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    return None


def _sleep_minutes_of(point, day: date):
    """Return (rank, minutes) for one sleep data point, or None when it is unusable."""
    sleep = point["sleep"]
    interval = sleep.get("interval")
    if isinstance(interval, dict) and isinstance(interval.get("civilEndTime"), dict):
        parts = interval["civilEndTime"]["date"]
        if date(int(parts["year"]), int(parts["month"]), int(parts["day"])) != day:
            return "other_day"
    value = sleep["summary"]["minutesAsleep"]
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError
    minutes = int(float(value))
    if minutes < 0:
        raise ValueError
    metadata = sleep.get("metadata")
    metadata = metadata if isinstance(metadata, dict) else {}
    rank = (metadata.get("mainSleep") is True, metadata.get("nap") is not True, minutes)
    return rank, minutes


def _sleep(day: date, next_day: date, token: str, http_open=None):
    """Read the sleep that ended on `day`. Never raises: returns (minutes or None, status)."""
    try:
        opener = http_open or urllib.request.urlopen
        query = 'sleep.interval.civil_end_time >= "%s" AND sleep.interval.civil_end_time < "%s"' % (
            day.isoformat(), next_day.isoformat())
        request = urllib.request.Request(
            SLEEP_URL + "?" + urllib.parse.urlencode({"filter": query}),
            headers={"Authorization": "Bearer " + token},
            method="GET",
        )
        try:
            with opener(request, timeout=12) as response:
                payload = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                return None, "not_granted"
            return None, "error"
        if not isinstance(payload, dict):
            return None, "error"
        points = payload.get("dataPoints", [])
        if not isinstance(points, list):
            return None, "error"
        best = None
        unusable = 0
        for point in points:
            try:
                found = _sleep_minutes_of(point, day)
            except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
                unusable += 1
                continue
            if found == "other_day":
                continue
            if best is None or found[0] > best[0]:
                best = found
        if best is not None:
            return best[1], "ok"
        return None, ("error" if unusable else "none")
    except Exception:
        return None, "error"


def process(body, headers, http_open=None):
    """Validate input, query Google concurrently, and return an HTTP result tuple."""
    token = headers.get("X-Google-Token") if headers else None
    if not token:
        return 400, {"ok": False, "error": "bad_request", "message": "A Google access token is required."}
    if not isinstance(body, dict):
        return 400, {"ok": False, "error": "bad_request", "message": "A valid day is required."}
    try:
        day = date.fromisoformat(body.get("day", ""))
        if day.isoformat() != body["day"]:
            raise ValueError
    except (TypeError, ValueError, KeyError):
        return 400, {"ok": False, "error": "bad_request", "message": "A valid day is required."}
    next_day = day + timedelta(days=1)
    types = ("steps", "active-energy-burned", "distance")
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(_request, item, day, next_day, token, http_open) for item in types]
        sleep_future = pool.submit(_sleep, day, next_day, token, http_open)
        results = []
        errors = []
        for future in futures:
            try:
                results.append(future.result())
            except GoogleStatusError as exc:
                errors.append(exc.status)
                results.append(None)
            except Exception:
                results.append(None)
                errors.append(0)
        try:
            sleep_minutes, sleep_status = sleep_future.result()
        except Exception:
            sleep_minutes, sleep_status = None, "error"
    if all(result is None for result in results) and errors and all(status == 401 for status in errors):
        return 401, {"ok": False, "error": "watch_sign_in_again", "message": "Your Google connection expired. Connect again."}
    if all(result is None for result in results) and errors and all(status == 403 for status in errors):
        message = "Google has not allowed this account yet. Ask the owner to add your Gmail as a tester."
        return 403, {"ok": False, "error": "watch_not_allowed", "message": message}
    if all(result is None for result in results):
        if 400 in errors:
            return 502, {"ok": False, "error": "watch_failed", "message": "Google Health rejected the request. Try again."}
        return 502, {"ok": False, "error": "watch_failed", "message": "Could not read the watch data. Try again."}
    steps = _point_number(results[0] or {}, day, "steps", "countSum", lambda value: int(float(value)))
    active = _point_number(results[1] or {}, day, "activeEnergyBurned", "kcalSum", lambda value: int(round(float(value))))
    distance = _point_number(results[2] or {}, day, "distance", "millimetersSum", lambda value: round(float(value) / 1000000, 2))
    watch_data = {
        "source": "Google Health",
        "day": day.isoformat(),
        "steps": steps,
        "active_kcal": active,
        "distance_km": distance,
        "sleep_minutes": sleep_minutes,
        "sleep_status": sleep_status,
    }
    return 200, {"ok": True, "watch": watch_data}


def handle_request(raw_body: bytes, headers, http_open=None):
    """Apply request size and JSON validation then invoke the shared implementation."""
    if len(raw_body) > MAX_BODY:
        return 400, {"ok": False, "error": "bad_request", "message": "The request body is too large."}
    try:
        body = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        body = None
    return process(body, headers, http_open)
