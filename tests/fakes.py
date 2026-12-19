"""Offline stand-ins for a model backend, plus fixture helpers."""
from __future__ import annotations

import glob
import json
import os
from typing import Any, List

from calorie_range import USAGE_KEYS, ModelReply, ModelRequest

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def fixture_bytes(name: str) -> bytes:
    """Return the bytes of a file in ``tests/fixtures``."""
    with open(os.path.join(FIXTURES, name), "rb") as handle:
        return handle.read()


def make_reply(text: str = "", stop_reason: str = "end_turn", **overrides: Any) -> ModelReply:
    """Build a ``ModelReply`` with zero usage and cost unless overridden."""
    fields = {
        "text": text,
        "model": "fake-model",
        "usage": {key: 0 for key in USAGE_KEYS},
        "cost_usd": 0.0,
        "latency_s": 0.0,
        "stop_reason": stop_reason,
        "request_id": None,
    }
    fields.update(overrides)
    return ModelReply(**fields)


def reply_fixture(name: str, **placeholders: str) -> ModelReply:
    """Load ``fixtures/replies/<name>.json`` as a reply.

    A fixture holds either ``reply`` (sent as JSON text) or ``text`` (sent as
    is), and optionally ``stop_reason``. Each ``{KEY}`` in the text is replaced
    by ``placeholders[KEY]``.
    """
    with open(os.path.join(FIXTURES, "replies", name + ".json")) as handle:
        spec = json.load(handle)
    text = spec["text"] if "text" in spec else json.dumps(spec["reply"])
    for key, value in placeholders.items():
        text = text.replace("{%s}" % key, value)
    return make_reply(text, stop_reason=spec.get("stop_reason", "end_turn"))


def reply_body(name: str) -> dict:
    """Return the ``reply`` object of a reply fixture, for clamp-level tests."""
    with open(os.path.join(FIXTURES, "replies", name + ".json")) as handle:
        return json.load(handle)["reply"]


class FakeBackend:
    """Returns scripted replies in order and records every request it receives.

    Script entries: a ``ModelReply`` is returned as is, a ``dict`` is sent as
    JSON text, a ``str`` is sent as text, and an exception instance is raised.
    """

    def __init__(self, *script: Any):
        self.script = list(script)
        self.requests: List[ModelRequest] = []

    def complete(self, req: ModelRequest) -> ModelReply:
        self.requests.append(req)
        if not self.script:
            raise AssertionError("FakeBackend has no scripted reply left")
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        if isinstance(step, ModelReply):
            return step
        if isinstance(step, dict):
            return make_reply(json.dumps(step))
        return make_reply(step)


class ReplayBackend:
    """Replays the reply stored in a file recorded from a real, approved run.

    The file holds ``{"reply": {text, model, usage, cost_usd, latency_s,
    stop_reason, request_id}}`` plus whatever the recording run stored with it.
    """

    def __init__(self, path: str):
        with open(path) as handle:
            self.record = json.load(handle)
        self.requests: List[ModelRequest] = []

    def complete(self, req: ModelRequest) -> ModelReply:
        self.requests.append(req)
        saved = self.record["reply"]
        return ModelReply(
            text=saved["text"],
            model=saved["model"],
            usage=saved["usage"],
            cost_usd=saved.get("cost_usd"),
            latency_s=saved.get("latency_s", 0.0),
            stop_reason=saved["stop_reason"],
            request_id=saved.get("request_id"),
        )


def recorded_files(prefix: str = "") -> List[str]:
    """Return the recorded reply files in ``fixtures/recorded`` whose names start with ``prefix``."""
    return sorted(glob.glob(os.path.join(FIXTURES, "recorded", prefix + "*.json")))


def contains(value: Any, token: str) -> bool:
    """True if ``token`` appears anywhere in a nested structure of dicts, lists and strings."""
    if isinstance(value, str):
        return token in value
    if isinstance(value, dict):
        return any(contains(k, token) or contains(v, token) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return any(contains(v, token) for v in value)
    return False
