"""Junction (formerly Vital) watch connection: hosted connect links and one day of activity.

Used by POST /api/watch/link and POST /api/watch/day, locally and on Vercel.
The browser never sees the Junction API key. It holds a signed reference to its own
Junction user and can only read the data behind that reference.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

MAX_BODY = 4096
TIMEOUT = 12
DEFAULT_PROVIDERS = "garmin,polar,google_health"
SANDBOX_US = "https://api.sandbox.us.junction.com"
BASE_URLS = {
    "sk_us_": SANDBOX_US,
    "sk_eu_": "https://api.sandbox.eu.junction.com",
    "pk_us_": "https://api.us.junction.com",
    "pk_eu_": "https://api.eu.junction.com",
}
USER_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

WATCH_OFF = (503, {"ok": False, "error": "watch_off", "message": "Watch connection is not set up on this server."})
WATCH_KEY_INVALID = (503, {"ok": False, "error": "watch_off", "message": "Watch connection is not set up correctly on this server."})
WATCH_FULL = (503, {"ok": False, "error": "watch_full", "message": "All tester slots for watch connection are used up."})
LINK_FAILED = (502, {"ok": False, "error": "watch_failed", "message": "Could not start the watch connection. Try again."})
DAY_FAILED = (502, {"ok": False, "error": "watch_failed", "message": "Could not read the watch data. Try again."})


class JunctionError(Exception):
    """A failed Junction call. Status is the HTTP code, or 0 for network or parsing trouble."""

    def __init__(self, status: int, payload=None):
        super().__init__("Junction call failed with status %d" % status)
        self.status = status
        self.payload = payload


class WatchFull(Exception):
    """Junction refused to create another user, for example at the sandbox user limit."""


def _bad_request(message: str):
    return 400, {"ok": False, "error": "bad_request", "message": message}


def api_key():
    """Return the Junction API key, or None when the feature is not configured."""
    return os.environ.get("JUNCTION_API_KEY", "").strip() or None


def base_url(key: str) -> str:
    """Pick the Junction host from the key prefix unless JUNCTION_BASE_URL overrides it."""
    override = os.environ.get("JUNCTION_BASE_URL", "").strip().rstrip("/")
    if override:
        return override
    return BASE_URLS.get(key[:6], SANDBOX_US)


def providers_filter() -> list:
    """Return the provider slugs offered on the hosted connect page."""
    raw = os.environ.get("JUNCTION_PROVIDERS", "").strip() or DEFAULT_PROVIDERS
    return [item.strip() for item in raw.split(",") if item.strip()]


def status_block():
    """Return the "watch" object for GET /api/status, or None when no watch source is configured."""
    google_client_id = os.environ.get("GOOGLE_HEALTH_CLIENT_ID") or None
    junction_on = bool(api_key())
    if not google_client_id and not junction_on:
        return None
    return {"google_client_id": google_client_id, "junction": junction_on}


def _signing_key() -> bytes:
    secret = os.environ.get("CAP_SECRET")
    if secret:
        return secret.encode()
    return hashlib.sha256((api_key() or "").encode()).digest()


def _signature(user_id: str) -> str:
    return hmac.new(_signing_key(), user_id.encode(), hashlib.sha256).hexdigest()


def sign_ref(user_id: str) -> str:
    """Build the signed reference a browser keeps for its own Junction user."""
    return user_id + "." + _signature(user_id)


def verify_ref(ref):
    """Return the Junction user id inside a valid reference, or None."""
    if not isinstance(ref, str) or "." not in ref:
        return None
    user_id, signature = ref.rsplit(".", 1)
    if not USER_ID.match(user_id):
        return None
    if not hmac.compare_digest(signature.encode(), _signature(user_id).encode()):
        return None
    return user_id


def _error_payload(exc: urllib.error.HTTPError):
    try:
        return json.loads(exc.read())
    except Exception:
        return None


def _call(method: str, path: str, payload=None, http_open=None):
    """Make one Junction API call and return the parsed JSON reply."""
    key = api_key()
    opener = http_open or urllib.request.urlopen
    headers = {"x-vital-api-key": key, "Accept": "application/json"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(base_url(key) + path, data=data, headers=headers, method=method)
    try:
        with opener(request, timeout=TIMEOUT) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise JunctionError(exc.code, _error_payload(exc)) from exc
    except Exception as exc:
        raise JunctionError(0) from exc


def _valid_user_id(value):
    if isinstance(value, str) and USER_ID.match(value):
        return value
    return None


def create_user(http_open=None) -> str:
    """Create an anonymous Junction user and return its user id."""
    body = {"client_user_id": "cut-" + uuid.uuid4().hex}
    try:
        reply = _call("POST", "/v2/user/", body, http_open)
    except JunctionError as exc:
        detail = exc.payload.get("detail") if isinstance(exc.payload, dict) else None
        existing = _valid_user_id(detail.get("user_id")) if isinstance(detail, dict) else None
        if exc.status == 400 and existing:
            return existing
        if exc.status in (401, 403):
            raise
        about_limit = "limit" in json.dumps(exc.payload).lower()
        if about_limit or 400 <= exc.status < 500:
            raise WatchFull() from exc
        raise
    user_id = _valid_user_id(reply.get("user_id")) if isinstance(reply, dict) else None
    if not user_id:
        raise JunctionError(0)
    return user_id


def link_url(user_id: str, return_to: str, http_open=None) -> str:
    """Ask Junction for a link token and return the hosted connect page URL."""
    body = {
        "user_id": user_id,
        "filter_on_providers": providers_filter(),
        "redirect_url": return_to,
        "on_error": "redirect",
        "on_close": "redirect",
    }
    try:
        reply = _call("POST", "/v2/link/token", body, http_open)
    except JunctionError as exc:
        if exc.status not in (400, 422):
            raise
        del body["filter_on_providers"]
        reply = _call("POST", "/v2/link/token", body, http_open)
    url = reply.get("link_web_url") if isinstance(reply, dict) else None
    if not isinstance(url, str) or not url.startswith("https://"):
        raise JunctionError(0)
    return url


def _origin_of(url):
    """Return (scheme, host, port) for a plain absolute http or https URL, or None."""
    if not isinstance(url, str) or len(url) > 2000:
        return None
    if any(ord(char) < 33 or ord(char) == 127 or char == "\\" for char in url):
        return None
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname or "@" in parts.netloc:
        return None
    if port is None:
        port = 443 if parts.scheme == "https" else 80
    return parts.scheme, parts.hostname, port


def _request_origin(headers):
    """Return the origin the request came from: the Origin header, else http://<Host>."""
    origin = headers.get("Origin") if headers else None
    if origin:
        return _origin_of(origin)
    host = headers.get("Host") if headers else None
    if host:
        return _origin_of("http://" + host)
    return None


def process_link(body, headers, http_open=None):
    """Start a watch connection: return the hosted connect URL and the browser's signed reference."""
    if not api_key():
        return WATCH_OFF
    if not isinstance(body, dict):
        return _bad_request("A return_to address is required.")
    return_to = body.get("return_to")
    public_origin = os.environ.get("PUBLIC_ORIGIN", "").strip().rstrip("/")
    expected = _origin_of(public_origin) if public_origin else _request_origin(headers)
    starts_on_public_origin = not public_origin or (isinstance(return_to, str) and return_to.startswith(public_origin))
    if not starts_on_public_origin or expected is None or _origin_of(return_to) != expected:
        return _bad_request("return_to must be a page on this site.")
    try:
        user_id = verify_ref(body.get("ref")) or create_user(http_open)
        url = link_url(user_id, return_to, http_open)
    except WatchFull:
        return WATCH_FULL
    except JunctionError as exc:
        if exc.status in (401, 403):
            return WATCH_KEY_INVALID
        return LINK_FAILED
    return 200, {"ok": True, "link_url": url, "ref": sign_ref(user_id)}


def _number(value):
    """Return a finite, non-negative number, or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return value


def _steps_rank(item) -> float:
    steps = _number(item.get("steps"))
    return -1 if steps is None else steps


def _title(slug: str) -> str:
    return slug.replace("_", " ").title()


def _clean_providers(payload) -> list:
    rows = payload.get("providers") if isinstance(payload, dict) else None
    result = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or not isinstance(row.get("slug"), str) or not row["slug"]:
            continue
        name = row.get("name")
        if not isinstance(name, str) or not name:
            name = _title(row["slug"])
        status = row.get("status")
        result.append({"name": name, "slug": row["slug"], "status": status if isinstance(status, str) else None})
    return result


def _item_day(item) -> str:
    return str(item.get("calendar_date") or item.get("date") or "")[:10]


def _source_name(item, providers: list) -> str:
    source = item.get("source")
    slug = (source.get("provider") or source.get("slug")) if isinstance(source, dict) else None
    if not isinstance(slug, str) or not slug:
        return "Watch"
    for provider in providers:
        if provider["slug"] == slug:
            return provider["name"]
    return _title(slug)


def _watch_for(payload, day: str, providers: list):
    """Reduce Junction's activity summary to one watch object for the day, or None."""
    rows = payload.get("activity") if isinstance(payload, dict) else None
    items = [item for item in rows if isinstance(item, dict) and _item_day(item) == day] if isinstance(rows, list) else []
    if not items:
        return None
    item = max(items, key=_steps_rank)
    steps = _number(item.get("steps"))
    active = _number(item.get("calories_active"))
    total = _number(item.get("calories_total"))
    distance = _number(item.get("distance"))
    return {
        "source": _source_name(item, providers),
        "day": day,
        "steps": None if steps is None else int(steps),
        "active_kcal": None if active is None else int(round(active)),
        "total_kcal": None if total is None else int(round(total)),
        "distance_km": None if distance is None else round(distance / 1000, 2),
    }


def process_day(body, headers=None, http_open=None):
    """Read the connected providers and one day of activity for the user behind a signed reference."""
    if not api_key():
        return WATCH_OFF
    if not isinstance(body, dict):
        return _bad_request("A valid watch reference is required.")
    user_id = verify_ref(body.get("ref"))
    if not user_id:
        return _bad_request("A valid watch reference is required.")
    try:
        wanted = date.fromisoformat(body.get("day", ""))
        if wanted.isoformat() != body["day"]:
            raise ValueError
    except (TypeError, ValueError, KeyError):
        return _bad_request("A valid day is required.")
    # Ask for the day and the next one, then keep only this day, so it works whether end_date is inclusive or not.
    query = urllib.parse.urlencode({"start_date": wanted.isoformat(), "end_date": (wanted + timedelta(days=1)).isoformat()})
    safe_id = urllib.parse.quote(user_id, safe="")
    with ThreadPoolExecutor(max_workers=2) as pool:
        providers_future = pool.submit(_call, "GET", "/v2/user/providers/" + safe_id, None, http_open)
        activity_future = pool.submit(_call, "GET", "/v2/summary/activity/" + safe_id + "?" + query, None, http_open)
        try:
            providers = _clean_providers(providers_future.result())
            activity = activity_future.result()
        except JunctionError:
            return DAY_FAILED
    return 200, {"ok": True, "providers": providers, "watch": _watch_for(activity, wanted.isoformat(), providers)}


def _parse(raw_body):
    """Return (body, None) for an acceptable JSON body, else (None, error reply)."""
    if raw_body is None:
        return None, _bad_request("The request body is not valid.")
    if len(raw_body) > MAX_BODY:
        return None, _bad_request("The request body is too large.")
    try:
        return json.loads(raw_body), None
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None, None


def handle_link(raw_body, headers, http_open=None):
    """Apply the request size and JSON checks, then run POST /api/watch/link."""
    body, failure = _parse(raw_body)
    if failure:
        return failure
    return process_link(body, headers, http_open)


def handle_day(raw_body, headers, http_open=None):
    """Apply the request size and JSON checks, then run POST /api/watch/day."""
    body, failure = _parse(raw_body)
    if failure:
        return failure
    return process_day(body, headers, http_open)


def read_body(request_handler):
    """Read at most MAX_BODY + 1 bytes of the request body. None means a bad Content-Length."""
    try:
        length = int(request_handler.headers.get("Content-Length") or 0)
    except ValueError:
        return None
    if length < 0:
        return None
    return request_handler.rfile.read(min(length, MAX_BODY + 1))


def serve(request_handler, run):
    """Run one endpoint for a BaseHTTPRequestHandler and write the JSON reply."""
    code, result = run(read_body(request_handler), request_handler.headers)
    response_body = json.dumps(result).encode()
    request_handler.send_response(code)
    request_handler.send_header("Content-Type", "application/json")
    request_handler.send_header("Cache-Control", "no-store")
    request_handler.send_header("Content-Length", str(len(response_body)))
    request_handler.end_headers()
    request_handler.wfile.write(response_body)
