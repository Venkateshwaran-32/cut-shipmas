"""Alook: share each arena result in a team room (SKELETON, UNTESTED).

Plan: after a race, post the results table to an Alook room so teammates and
their agents see every run in one shared channel, and can ask an agent in the
room to re-run a photo or compare models.

    ALOOK_WEBHOOK_URL=<room webhook URL> python arena.py snack.jpg --truth 230 --alook

Status: not tested at the event. Alook documents webhook ingestion for rooms;
whether a generic JSON webhook accepts this exact payload is unverified, so the
payload shape below is our assumption. Check Alook's docs before relying on it.
"""
from __future__ import annotations

import json
import os
import urllib.request


def message(table_markdown: str, photo_name: str) -> dict:
    """The payload posted to the room: a title line plus the markdown table."""
    return {
        "source": "cut-qwen",
        "title": "Calorie arena: %s" % photo_name,
        "text": table_markdown,
    }


def post(table_markdown: str, photo_name: str, url: str = "") -> bool:
    """POST the result to ``ALOOK_WEBHOOK_URL``. Returns False when no URL is set."""
    url = url or os.environ.get("ALOOK_WEBHOOK_URL", "")
    if not url:
        return False
    body = json.dumps(message(table_markdown, photo_name)).encode()
    request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return 200 <= response.status < 300
