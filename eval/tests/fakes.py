"""Test doubles shaped like the frozen backend contract.

Nothing here imports the core package, so these tests run whether or not it exists.
``FakeBackend`` is also what ``python -m eval.run --backend fake`` uses; there it is
given the core's own ``ModelReply`` class and error classes.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import struct
import urllib.parse
import zlib
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Dict, List, Optional, Sequence


class BackendError(Exception):
    """Base error; ``reply`` holds the model reply when one came back."""

    def __init__(self, message: str, reply=None):
        super().__init__(message)
        self.reply = reply


class BackendTimeout(BackendError):
    """The call timed out."""


class BackendRefusal(BackendError):
    """The model refused."""


class ToolCallAttempted(BackendError):
    """The reply contained a tool call."""


class BackendUnavailable(BackendError):
    """The backend cannot be reached or is disabled."""


class InvalidOutput(BackendError):
    """The reply could not be turned into a result."""


class InputError(BackendError):
    """The input was rejected before any call."""


FAKE_ERRORS = SimpleNamespace(
    BackendError=BackendError, BackendTimeout=BackendTimeout, BackendRefusal=BackendRefusal,
    ToolCallAttempted=ToolCallAttempted, BackendUnavailable=BackendUnavailable,
    InvalidOutput=InvalidOutput, InputError=InputError,
)


@dataclass(frozen=True)
class Image:
    """One photo for the request."""

    media_type: str
    b64: str


@dataclass(frozen=True)
class ModelRequest:
    """What a backend receives."""

    system: str
    user: str
    images: tuple
    schema: dict
    timeout_s: float = 240


@dataclass
class ModelReply:
    """What a backend returns."""

    text: str
    model: str
    usage: dict
    cost_usd: Optional[float]
    latency_s: float
    stop_reason: str
    request_id: Optional[str] = None


@dataclass
class Analysis:
    """What ``analyse()`` returns."""

    result: dict
    repairs: list
    reply: ModelReply
    prompt_version: str


FAKE_USAGE = {"input_tokens": 1800, "output_tokens": 1200,
              "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
LEVELS = ("low", "medium", "high")


def image_seed(req) -> int:
    """A deterministic number from the request's image bytes (never from ids or names)."""
    digest = hashlib.sha256()
    for image in req.images:
        digest.update(base64.b64decode(image.b64))
    return int(digest.hexdigest()[:8], 16)


def fake_reply_object(seed: int) -> dict:
    """A reply that meets the output contract, with numbers derived from ``seed``."""
    kcal = 150 + seed % 650
    protein, carbs, fat = round(kcal * 0.25 / 4, 1), round(kcal * 0.5 / 4, 1), round(kcal * 0.25 / 9, 1)
    return {
        "title": "Test plate", "kcal": kcal, "kcal_low": int(kcal * 0.75), "kcal_high": int(kcal * 1.3),
        "protein": protein, "carbs": carbs, "fat": fat, "fibre": round(kcal / 100.0, 1),
        "confidence": LEVELS[(seed // 7) % 3], "tags": ["home-cooked"], "status": "done", "question": None,
        "analysis": {
            "items": [{"name": "test item", "grams": 200, "kcal": kcal, "protein": protein,
                       "carbs": carbs, "fat": fat, "note": ""}],
            "assumptions": ["synthetic reply"], "not_food": False, "liquid": None,
        },
    }


class FakeBackend:
    """Deterministic offline backend.

    ``script`` is a list of behaviours consumed one per call (then ``valid``):
    valid, fenced, garbage, swapped, max_tokens, refusal, timeout, unavailable.
    Every request is kept in ``requests`` so tests can inspect what was sent.
    """

    def __init__(self, model: str = "fake-model", reply_cls=None, errors=None, script: Sequence[str] = ()):
        self.model = model
        self.reply_cls = reply_cls or ModelReply
        self.errors = errors or FAKE_ERRORS
        self.script = list(script)
        self.requests: List = []

    def complete(self, req):
        """Answer one request according to the next scripted behaviour."""
        self.requests.append(req)
        behaviour = self.script.pop(0) if self.script else "valid"
        if behaviour == "timeout":
            raise self.errors.BackendTimeout("fake timeout")
        if behaviour == "unavailable":
            raise self.errors.BackendUnavailable("fake backend unavailable")
        seed = image_seed(req)
        obj = fake_reply_object(seed)
        if behaviour == "swapped":
            obj["kcal_low"], obj["kcal_high"] = obj["kcal_high"], obj["kcal_low"]
        text, stop = json.dumps(obj), "end_turn"
        if behaviour == "fenced":
            text = "```json\n%s\n```" % text
        elif behaviour == "garbage":
            text = "This looks like a plate of food."
        elif behaviour == "max_tokens":
            text, stop = text[: len(text) // 2], "max_tokens"
        elif behaviour == "refusal":
            text, stop = "", "refusal"
        reply = self.reply_cls(text=text, model=self.model, usage=dict(FAKE_USAGE), cost_usd=None,
                               latency_s=1.0 + (seed % 100) / 100.0, stop_reason=stop,
                               request_id="fake-%d" % len(self.requests))
        if behaviour == "refusal":
            raise self.errors.BackendRefusal("fake refusal", reply=reply)
        return reply


FAKE_SYSTEM = "Fake system prompt for eval tests."
FAKE_SCHEMA = {"type": "object", "additionalProperties": False}


def fake_analyse(photos, note="", answers=(), *, volume_ml=None, backend, vocab=(), context=""):
    """A minimal stand-in for the core ``analyse()``: one call, JSON extraction, range sort."""
    if not photos:
        raise InputError("no photos")
    images = tuple(Image("image/png", base64.b64encode(p).decode("ascii")) for p in photos)
    req = ModelRequest(FAKE_SYSTEM, "Photos: %d\nNote: %s\nContext: %s" % (len(images), note, context),
                       images, FAKE_SCHEMA)
    reply = backend.complete(req)
    if reply.stop_reason == "max_tokens":
        raise InvalidOutput("reply cut off", reply=reply)
    text = reply.text.strip()
    start, end = text.find("{"), text.rfind("}")
    try:
        obj = json.loads(text[start:end + 1]) if 0 <= start < end else None
    except ValueError:
        obj = None
    if not isinstance(obj, dict) or not isinstance(obj.get("kcal"), (int, float)):
        raise InvalidOutput("no usable kcal", reply=reply)
    repairs = []
    low, high = sorted((obj["kcal_low"], obj["kcal_high"]))
    if [low, high] != [obj["kcal_low"], obj["kcal_high"]]:
        repairs.append("range sorted")
    result = dict(obj, kcal_low=min(low, obj["kcal"]), kcal_high=max(high, obj["kcal"]))
    return Analysis(result, repairs, reply, hashlib.sha256(FAKE_SYSTEM.encode("utf-8")).hexdigest()[:12])


def fake_core() -> SimpleNamespace:
    """The pieces of the core package the runner needs, faked."""
    return SimpleNamespace(analyse=fake_analyse, load_backend=None, ModelReply=ModelReply, errors=FAKE_ERRORS)


class StubTransport:
    """Offline stand-in for the HTTPS transport.

    Serves listing pages (``pages``: raw listing pages, chained by ``nextPageToken``)
    and files from ``root`` (paths relative to the dataset base URL). ``overrides``
    maps such a relative path to replacement bytes. Every URL asked for is kept in ``urls``.
    """

    def __init__(self, root: str, pages: Sequence[dict] = (), base_url: str = "", overrides: Optional[Dict[str, bytes]] = None):
        self.root = root
        self.pages = list(pages)
        self.base_url = base_url
        self.overrides = overrides or {}
        self.urls: List[str] = []
        self._index = {"": 0}
        for i, page in enumerate(self.pages):
            if page.get("nextPageToken"):
                self._index.setdefault(page["nextPageToken"], i + 1)

    def get_json(self, url: str) -> dict:
        """Return the listing page named by the URL's pageToken."""
        self.urls.append(url)
        token = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("pageToken", [""])[0]
        return self.pages[self._index[token]]

    def download(self, url: str, dest: str) -> None:
        """Copy the fixture file behind ``url`` to ``dest``."""
        self.urls.append(url)
        rel = url[len(self.base_url):]
        if rel in self.overrides:
            with open(dest, "wb") as fh:
                fh.write(self.overrides[rel])
            return
        src = os.path.join(self.root, rel)
        if not os.path.isfile(src):
            raise OSError("404 not found: %s" % rel)
        shutil.copyfile(src, dest)


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def make_png(width: int, height: int, rgb: Sequence[int], text: Optional[str] = None) -> bytes:
    """A solid-colour RGB PNG; ``text`` adds a tEXt metadata chunk (for scrub tests)."""
    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    chunks = [_png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))]
    if text is not None:
        chunks.append(_png_chunk(b"tEXt", b"Comment\x00" + text.encode("latin-1")))
    chunks.append(_png_chunk(b"IDAT", zlib.compress(raw, 9)))
    chunks.append(_png_chunk(b"IEND", b""))
    return b"\x89PNG\r\n\x1a\n" + b"".join(chunks)


def make_jpeg(app1: bool) -> bytes:
    """A marker-level JPEG skeleton, optionally with an APP1 (Exif) segment (for scrub tests)."""
    out = b"\xff\xd8"
    if app1:
        payload = b"Exif\x00\x00" + b"\x00" * 16
        out += b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload
    quant = b"\x00" + b"\x01" * 64
    out += b"\xff\xdb" + struct.pack(">H", len(quant) + 2) + quant
    out += b"\xff\xda" + struct.pack(">H", 8) + b"\x01\x01\x00\x00\x3f\x00" + b"\x00" * 4 + b"\xff\xd9"
    return out
