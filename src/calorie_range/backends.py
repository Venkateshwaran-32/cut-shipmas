"""The seam between the core and whatever runs the model.

The core builds a ``ModelRequest`` (prompt, images, schema) and hands it to a
``Backend``. A backend owns transport, credentials, model choice, the timeout,
the no-tools guarantee and error mapping. It returns the model's raw text in a
``ModelReply`` and never parses or clamps it; that is the core's job.
"""
from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Protocol

USAGE_KEYS = (
    "input_tokens",
    "output_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
)


class BackendError(Exception):
    """Base class for every error this package raises on purpose.

    ``reply`` holds the model reply when one came back (for example an
    unparseable or refused reply), so callers can still count its token usage.
    """

    def __init__(self, message: str, reply: Optional["ModelReply"] = None):
        super().__init__(message)
        self.reply = reply


class BackendTimeout(BackendError):
    """The model did not answer within the request's timeout."""


class BackendRefusal(BackendError):
    """The model declined to answer (stop reason ``refusal``)."""


class ToolCallAttempted(BackendError):
    """The reply contained a tool call. The request carries no tools, so the reply is discarded."""


class BackendUnavailable(BackendError):
    """The backend cannot run: not enabled, not installed, unreachable or misconfigured."""


class InvalidOutput(BackendError):
    """The reply could not be turned into a result (no JSON, cut off, or no usable kcal)."""


class InputError(BackendError):
    """The caller's input was rejected before any model call."""


@dataclass(frozen=True)
class Image:
    """One photo, ready to send: its sniffed media type and base64 data."""

    media_type: str
    b64: str


@dataclass(frozen=True)
class ModelRequest:
    """Everything a backend needs for one call. Images go before the user text."""

    system: str
    user: str
    images: tuple
    schema: dict
    timeout_s: float = 240


@dataclass
class ModelReply:
    """The model's raw answer plus the metadata the eval needs (usage, cost, latency)."""

    text: str
    model: str
    usage: dict
    cost_usd: Optional[float]
    latency_s: float
    stop_reason: str
    request_id: Optional[str] = None


class Backend(Protocol):
    """Anything with ``complete(request) -> ModelReply``."""

    def complete(self, req: ModelRequest) -> ModelReply:
        ...


def normalise_usage(usage: Any) -> dict:
    """Return a usage dict with exactly the four ``USAGE_KEYS`` as non-negative ints.

    Accepts a mapping or an object with attributes (as SDK responses have).
    Missing or non-numeric counts become 0.
    """
    out = {}
    for key in USAGE_KEYS:
        if isinstance(usage, Mapping):
            value = usage.get(key)
        else:
            value = getattr(usage, key, None)
        is_count = isinstance(value, int) and not isinstance(value, bool)
        out[key] = max(0, value) if is_count else 0
    return out


def load_backend(spec: str, **kwargs: Any) -> Backend:
    """Create a backend from a spec string.

    ``"qwen"`` (the default for this repo) builds the Qwen Cloud backend configured
    by ``config/qwen.json`` (keyword arguments: ``model``, ``max_tokens``).
    ``"api"`` builds the earlier Messages API backend (keyword arguments:
    ``model``, ``effort``, ``max_tokens``). Any other spec must look like
    ``"package.module:Factory"``; the module is imported and
    ``Factory(**kwargs)`` is returned.
    """
    if spec == "qwen":
        from .qwen_backend import QwenBackend

        return QwenBackend(**kwargs)
    if spec == "api":
        from .api_backend import ApiBackend

        return ApiBackend(**kwargs)
    module_name, sep, factory_name = spec.partition(":")
    if not sep or not module_name or not factory_name:
        raise ValueError('backend spec must be "qwen", "api" or "module:Factory", got %r' % spec)
    try:
        module = importlib.import_module(module_name)
    except ImportError as exc:
        raise BackendUnavailable("cannot import backend module %r: %s" % (module_name, exc)) from exc
    factory = getattr(module, factory_name, None)
    if not callable(factory):
        raise BackendUnavailable("%r has no callable %r" % (module_name, factory_name))
    return factory(**kwargs)
