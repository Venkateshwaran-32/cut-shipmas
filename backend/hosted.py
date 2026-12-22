"""Shared hosted request and free try helpers."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import urllib.request
from datetime import date, datetime
from zoneinfo import ZoneInfo

COOKIE_NAME = "cut_free"


def _secret() -> str | None:
    """Return the cookie signing secret when configured."""
    return os.environ.get("CAP_SECRET")


def _sign(value: str, secret: str) -> str:
    """Sign a cookie value with HMAC-SHA256."""
    return hmac.new(secret.encode(), value.encode(), hashlib.sha256).hexdigest()


def encode_cookie(day: str, count: int, secret: str) -> str:
    """Encode and sign a daily try counter."""
    value = "%s:%d" % (day, count)
    return value + "." + _sign(value, secret)


def decode_cookie(cookie: str | None, day: str, secret: str) -> int:
    """Read a valid same-day cookie, rejecting tampering."""
    try:
        value, signature = (cookie or "").rsplit(".", 1)
        if not hmac.compare_digest(signature, _sign(value, secret)):
            return 0
        cookie_day, count = value.split(":", 1)
        return max(0, int(count)) if cookie_day == day else 0
    except (ValueError, TypeError):
        return 0


def today_singapore() -> str:
    """Return the shared-cap date in Singapore time."""
    return datetime.now(ZoneInfo("Asia/Singapore")).date().isoformat()


def _upstash_increment(day: str, weight=1, http_open=None) -> int:
    """Increment the optional daily Upstash counter."""
    url = os.environ["UPSTASH_REDIS_REST_URL"].rstrip("/") + "/incrby/cut-total:" + day + "/" + str(max(1, min(5, int(weight))))
    request = urllib.request.Request(url, headers={"Authorization": "Bearer " + os.environ["UPSTASH_REDIS_REST_TOKEN"]})
    opener = http_open or urllib.request.urlopen
    with opener(request, timeout=3) as response:
        payload = json.loads(response.read())
        return int(payload.get("result", payload) if isinstance(payload, dict) else payload)


def status(cookie: str | None = None, today: str | None = None) -> dict:
    """Return contestant availability and active protection settings."""
    import arena
    from backend import junction
    day = today or today_singapore()
    secret = _secret()
    free_on = os.environ.get("FREE_TRIES", "on").lower() != "off" and bool(secret)
    per_device = int(os.environ.get("FREE_TRIES_PER_DEVICE", "5"))
    used = decode_cookie(cookie, day, secret) if free_on else 0
    contestants = []
    for item in arena.REGISTRY:
        if item["provider"] == "local":
            continue
        available, reason = arena.availability(item)
        contestants.append({**item, "available": available, "reason": reason})
    return {
        "contestants": contestants,
        "models": [item["id"] for item in contestants if item["available"]],
        "watch": junction.status_block(),
        "free_tries_left": max(0, per_device - used) if free_on else 0,
        "protection": {
            "free_tries": free_on,
            "per_device": free_on,
            "daily_total": bool(
                (os.environ.get("SUPABASE_URL") and os.environ.get("SUPABASE_ANON_KEY"))
                or (
                    os.environ.get("UPSTASH_REDIS_REST_URL")
                    and os.environ.get("UPSTASH_REDIS_REST_TOKEN")
                )
            ),
        },
        "hosted": True,
    }


def free_attempt(cookie: str | None, today: str | None = None, http_open=None,
                 reserve_total=True) -> tuple[bool, str, str | None]:
    """Consume one free try and return permission, message, and new cookie."""
    day = today or today_singapore()
    secret = _secret()
    if os.environ.get("FREE_TRIES", "on").lower() == "off" or not secret:
        return False, "Free tries are unavailable. Use your own OpenAI key or your laptop with LM Studio.", None
    count = decode_cookie(cookie, day, secret)
    limit = int(os.environ.get("FREE_TRIES_PER_DEVICE", "5"))
    if count >= limit:
        return False, "Your free tries are used for today. Use your own OpenAI key or your laptop with LM Studio.", None
    if reserve_total and os.environ.get("UPSTASH_REDIS_REST_URL") and os.environ.get("UPSTASH_REDIS_REST_TOKEN"):
        try:
            total = _upstash_increment(today_singapore(), 1, http_open)
        except Exception:
            return False, "Free tries are temporarily unavailable. Use your own OpenAI key or your laptop with LM Studio.", None
        configured_limit = int(os.environ.get("FREE_TRIES_PER_DAY", "200"))
        if total > min(200, configured_limit):
            return False, "Today's hosted free tries are used. Use your own OpenAI key or your laptop with LM Studio.", None
    return True, "", encode_cookie(day, count + 1, secret)


def race(photo: bytes, models: list[str], own_key: str | None = None, free: bool = False,
         include_local: bool = False, timeout_s=45) -> dict:
    """Run the requested race in process."""
    import tempfile
    from pathlib import Path
    import arena
    if free:
        model = os.environ.get("FREE_TRY_MODEL", "openai")
        models = [model] if model in arena.BY_ID and arena.BY_ID[model]["provider"] == "openai" else ["openai"]
    models = [model for model in models if model in arena.BY_ID and
              (include_local or arena.BY_ID[model]["provider"] != "local")][:5]
    if not models:
        return {"error": "No cloud contestants are available."}
    with tempfile.NamedTemporaryFile(suffix=".jpg") as handle:
        handle.write(photo)
        handle.flush()
        def run_model(model):
            return arena.run_one(
                model,
                Path(handle.name),
                api_key=own_key if model == "openai" else None,
                timeout_s=timeout_s,
            )

        if timeout_s <= 45 and len(models) > 1:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=len(models)) as pool:
                results = list(pool.map(run_model, models))
        else:
            results = [run_model(model) for model in models]
    return {"results": results, "truth": None}
