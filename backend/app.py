"""Shared meal and workout request implementation for local and Vercel servers."""
from __future__ import annotations
import base64
import json
import os
import time
import urllib.error
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _path in (ROOT, os.path.join(ROOT, "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import arena
from backend import hosted

MAX_BYTES = 8 * 1024 * 1024
# The app sends at most one answered question. Each answer is paid prompt text, so the count is capped.
MAX_ANSWERS = 6

from workout_photo.exercises import EXERCISE_ALIASES, _exercise_key, canonical_exercise


def _gym_matches(result, plan_today, logged_today):
    planned = [item for item in plan_today if isinstance(item, dict) and isinstance(item.get("name"), str)]
    planned_names = {_exercise_key(item["name"]): item["name"].strip() for item in planned}
    matches = result.get("matches") if isinstance(result, dict) else []
    for match in matches if isinstance(matches, list) else []:
        if not isinstance(match, dict):
            continue
        exercise = match.get("exercise")
        if not isinstance(exercise, str):
            continue
        canonical = canonical_exercise(exercise)
        candidate = next((name for name in planned_names.values()
                          if canonical_exercise(name) == canonical), None)
        match["in_plan"] = candidate is not None
        if candidate:
            match["exercise"] = candidate
    if isinstance(matches, list):
        matches.sort(key=lambda item: 0 if isinstance(item, dict) and item.get("in_plan") else 1)
    return result

def backend_for(own_key=None):
    from calorie_range.openai_backend import OpenAIBackend
    if own_key:
        return OpenAIBackend(api_key=own_key), arena.BY_ID["openai"]["label"]
    if os.environ.get("OPENAI_API_KEY"):
        item = arena.BY_ID["openai"]
        return OpenAIBackend(model=item["model"]), item["label"]
    local = arena.BY_ID["local"]
    if arena.availability(local)[0]:
        return OpenAIBackend(model=local["model"], base_url=local.get("base_url"), local=True), local["label"]
    return None, None

def bump_supabase(token, http_open=None, weight=1):
    url = os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1/rpc/cut_bump_usage"
    request = urllib.request.Request(
        url,
        data=json.dumps({"weight": weight}).encode(),
        headers={
            "apikey": os.environ["SUPABASE_ANON_KEY"],
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    opener = http_open or urllib.request.urlopen
    try:
        with opener(request, timeout=5) as response:
            result = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise PermissionError("sign_in_again") from exc
        raise
    if isinstance(result, list) and result:
        result = result[0]
    return bool(result.get("allowed")), max(0, int(result.get("limit", 5)) - int(result.get("used", 0)))


def bump_total(weight=1, http_open=None):
    """Reserve hosted model capacity from the mandatory shared daily cap."""
    url = os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1/rpc/cut_bump_total"
    request = urllib.request.Request(
        url,
        data=json.dumps({"weight": weight, "proof": os.environ.get("CAP_SECRET", "")}).encode(),
        headers={
            "apikey": os.environ["SUPABASE_ANON_KEY"],
            "Authorization": "Bearer " + os.environ["SUPABASE_ANON_KEY"],
            "Content-Type": "application/json",
        },
        method="POST",
    )
    opener = http_open or urllib.request.urlopen
    with opener(request, timeout=5) as response:
        result = json.loads(response.read())
    if isinstance(result, list) and result:
        result = result[0]
    return bool(result.get("allowed")), max(0, int(result.get("limit", 200)) - int(result.get("used", 0)))


def bump_named(name, weight, cap, http_open=None):
    url = os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1/rpc/cut_bump_named"
    request = urllib.request.Request(
        url,
        data=json.dumps({"name": name + ":" + hosted.today_singapore(), "weight": weight, "cap": cap,
                         "proof": os.environ.get("CAP_SECRET", "")}).encode(),
        headers={"apikey": os.environ["SUPABASE_ANON_KEY"], "Authorization": "Bearer " + os.environ["SUPABASE_ANON_KEY"],
                 "Content-Type": "application/json"},
        method="POST",
    )
    opener = http_open or urllib.request.urlopen
    with opener(request, timeout=5) as response:
        result = json.loads(response.read())
    if isinstance(result, list) and result:
        result = result[0]
    return bool(result.get("allowed")), max(0, int(result.get("limit", cap)) - int(result.get("used", 0)))


def reserve_hosted(token=None, weight=1, http_open=None):
    """Use Supabase as the authoritative counter, with configured Upstash fallback."""
    if os.environ.get("SUPABASE_URL") and os.environ.get("SUPABASE_ANON_KEY"):
        if token:
            return bump_supabase(token, http_open)
        return bump_total(weight, http_open)
    if os.environ.get("UPSTASH_REDIS_REST_URL") and os.environ.get("UPSTASH_REDIS_REST_TOKEN"):
        total = hosted._upstash_increment(hosted.today_singapore(), weight, http_open)
        return total <= 200, max(0, 200 - total)
    raise RuntimeError("No shared hosted limit is configured.")

def caller(headers, cookie=None, local=False, http_open=None, weight=1):
    key = headers.get("X-OpenAI-Key")
    token_header = headers.get("Authorization", "")
    token = token_header[7:] if token_header.startswith("Bearer ") else None
    if local:
        return True, None, None, None
    if key:
        return True, None, None, None
    if os.environ.get("FREE_TRIES", "on").lower() == "off":
        message = "Free photos are switched off on this server right now. Add your own OpenAI key in More to keep going."
        return False, (503, "limit", message), None, 0
    if token and not key and os.environ.get("SUPABASE_URL") and os.environ.get("SUPABASE_ANON_KEY"):
        try:
            allowed, left = bump_supabase(token, http_open, weight)
        except PermissionError:
            return False, (401, "sign_in_again", "Please sign in again."), None, None
        except Exception:
            if not _fallback_on():
                message = "Free photos are switched off on this server right now. Add your own OpenAI key in More to keep going."
                return False, (503, "no_counter", message), None, None
            allowed, left = None, None
        if allowed is False:
            return False, (429, "limit", "You have used today's free photos."), None, left
        if allowed:
            return True, None, None, left
    has_counter = bool(
        (os.environ.get("SUPABASE_URL") and os.environ.get("SUPABASE_ANON_KEY"))
        or (os.environ.get("UPSTASH_REDIS_REST_URL") and os.environ.get("UPSTASH_REDIS_REST_TOKEN"))
    )
    if not has_counter and not _fallback_on():
        message = "Free photos are switched off on this server right now. Add your own OpenAI key in More to keep going."
        return False, (503, "no_counter", message), None, 0
    allowed, message, new_cookie = hosted.free_attempt(cookie, reserve_total=False)
    if not allowed:
        if not os.environ.get("CAP_SECRET"):
            return False, (503, "no_counter", message), None, 0
        return False, (429, "limit", message), None, 0
    try:
        if not has_counter:
            raise RuntimeError("no counter store")
        allowed, left = reserve_hosted(None, weight, http_open)
    except Exception:
        if not _fallback_on():
            message = "Free photos are switched off on this server right now. Add your own OpenAI key in More to keep going."
            return False, (503, "no_counter", message), None, 0
        allowed = _uncounted_ok(weight)
    if not allowed:
        return False, (429, "limit", "Today's free photos are used up. Add your own OpenAI key in More to keep going."), None, 0
    used = hosted.decode_cookie(
        new_cookie,
        hosted.today_singapore(),
        hosted._secret(),
    )
    remaining = max(0, int(os.environ.get("FREE_TRIES_PER_DEVICE", "5")) - used)
    return True, None, new_cookie, remaining

_UNCOUNTED = {"day": None, "n": 0}


def _fallback_on():
    return os.environ.get("FREE_WITHOUT_COUNTER", "off").lower() == "on"


def _uncounted_ok(weight):
    """Last-resort daily cap, used only with FREE_WITHOUT_COUNTER=on. It is per server instance, not shared."""
    day = hosted.today_singapore()
    if _UNCOUNTED["day"] != day:
        _UNCOUNTED["day"] = day
        _UNCOUNTED["n"] = 0
    if _UNCOUNTED["n"] + weight > 200:
        return False
    _UNCOUNTED["n"] += weight
    return True


def error(code, message, status):
    return status, {"ok": False, "error": code, "message": message}, None

def process(kind, data, headers, *, cookie=None, local=False, http_open=None):
    if not isinstance(data, dict) or not isinstance(data.get("photo_b64"), str):
        return error("bad_request", "Add a photo to continue.", 400)
    try:
        photo = data["photo_b64"]
        photo_bytes = base64.b64decode(photo.split(",", 1)[-1], validate=False)
    except Exception:
        return error("bad_request", "The photo data is not valid.", 400)
    if not photo_bytes:
        return error("bad_request", "Add a photo to continue.", 400)
    if len(photo_bytes) > MAX_BYTES:
        return error("too_large", "That photo is too large.", 413)
    answers = data.get("answers", [])
    if kind == "meal" and isinstance(answers, (list, tuple)) and len(answers) > MAX_ANSWERS:
        return error("bad_request", "Check the photo and request details, then try again.", 400)
    own_key = headers.get("X-OpenAI-Key")
    backend, label = backend_for(own_key)
    if backend is None:
        return error("no_model", "No photo analysis model is available right now.", 503)
    ok, failure, new_cookie, free_left = caller(headers, cookie, local, http_open)
    if not ok:
        status, code, message = failure
        return error(code, message, status)
    started = time.monotonic()
    try:
        if kind == "meal":
            from calorie_range import analyse
            result = analyse(
                [photo_bytes],
                note=data.get("note", ""),
                answers=data.get("answers", []),
                backend=backend,
                timeout_s=45 if not local else 240,
            ).result
            name = "meal"
        else:
            from workout_photo import analyse
            result, _ = analyse(
                photo_bytes,
                data.get("plan_today", []),
                data.get("logged_today", []),
                backend=backend,
                timeout_s=45 if not local else 240,
            )
            result = _gym_matches(result, data.get("plan_today", []), data.get("logged_today", []))
            name = "gym"
    except Exception as exc:
        from calorie_range.backends import InputError
        if isinstance(exc, InputError) or isinstance(exc, (KeyError, TypeError, ValueError)):
            return error("bad_request", "Check the photo and request details, then try again.", 400)
        refused = getattr(exc, "status_code", None) in (401, 403) or type(exc).__name__ in ("AuthenticationError", "PermissionDeniedError")
        if own_key and refused:
            return error("bad_key", "OpenAI did not accept that key. Check it in More.", 401)
        return error("model_failed", "Photo analysis failed. Please try again.", 502)
    response = {"ok": True, name: result, "model": label, "seconds": round(time.monotonic() - started, 1), "free_left": free_left}
    return 200, response, new_cookie
