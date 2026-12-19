"""Backend for the Anthropic Messages API.

One plain request per meal: a system text, image blocks before the user text,
structured output through ``output_config.format``, a pinned ``effort``, and no
tools. No thinking parameter is sent, so each model uses its own default, and
no sampling parameters are sent because current models reject them. SDK
retries are off (``max_retries=0``) so one meal is one HTTP request; callers
retry.

Live calls are switched off by ``LIVE_CALLS_ENABLED`` until real spend is
approved, so ``complete()`` raises ``BackendUnavailable`` for now. ``send()``
makes the call through any client object and maps the reply, which lets the
request shape and the reply mapping be tested offline with a fake client.
"""
from __future__ import annotations

import time
from typing import Any, Dict, Optional

from .backends import (
    BackendError, BackendRefusal, BackendTimeout, BackendUnavailable, ModelReply, ModelRequest,
    ToolCallAttempted, normalise_usage,
)

DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_EFFORT = "medium"  # pinned on every request: the server default differs by model
DEFAULT_MAX_TOKENS = 16000  # thinking counts toward this limit
EFFORTS = ("low", "medium", "high", "xhigh", "max")

# TODO(owner): set to True once real API calls are approved.
LIVE_CALLS_ENABLED = False


class ApiBackend:
    """Calls the Messages API. The SDK and credentials are only touched in ``complete()``."""

    def __init__(self, model: str = DEFAULT_MODEL, effort: str = DEFAULT_EFFORT,
                 max_tokens: int = DEFAULT_MAX_TOKENS):
        if effort not in EFFORTS:
            raise ValueError("effort must be one of %s" % ", ".join(EFFORTS))
        if not isinstance(max_tokens, int) or isinstance(max_tokens, bool) or max_tokens < 1:
            raise ValueError("max_tokens must be a positive int")
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens

    def build_request(self, req: ModelRequest) -> Dict[str, Any]:
        """Return the keyword arguments for ``client.messages.create``."""
        content = [
            {"type": "image", "source": {"type": "base64", "media_type": image.media_type, "data": image.b64}}
            for image in req.images
        ]
        content.append({"type": "text", "text": req.user})
        return {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": req.system,
            "messages": [{"role": "user", "content": content}],
            "output_config": {
                "effort": self.effort,
                "format": {"type": "json_schema", "schema": req.schema},
            },
        }

    def complete(self, req: ModelRequest) -> ModelReply:
        """Make one real API call. Raises ``BackendUnavailable`` while live calls are off."""
        if not LIVE_CALLS_ENABLED:
            raise BackendUnavailable("live API calls are switched off in this build (LIVE_CALLS_ENABLED)")
        try:
            import anthropic
        except ImportError as exc:
            raise BackendUnavailable('the API backend needs the SDK: pip install "photo-calorie-range[api]"') from exc
        client = anthropic.Anthropic(max_retries=0)  # credentials come from the environment or a CLI sign-in
        try:
            return self.send(client, req)
        except BackendError:
            raise
        except Exception as exc:
            mapped = map_sdk_error(exc, anthropic)
            if mapped is None:
                raise
            raise mapped from exc

    def send(self, client: Any, req: ModelRequest) -> ModelReply:
        """Send ``req`` through ``client`` and turn the response into a ``ModelReply``."""
        started = time.monotonic()
        response = client.with_options(timeout=req.timeout_s).messages.create(**self.build_request(req))
        return self.parse_response(response, latency_s=time.monotonic() - started)

    def parse_response(self, response: Any, latency_s: float) -> ModelReply:
        """Map an SDK message to a ``ModelReply``; raise on a tool call or a refusal."""
        blocks = list(getattr(response, "content", None) or [])
        stop_reason = str(getattr(response, "stop_reason", None) or "")
        reply = ModelReply(
            text="".join(block.text for block in blocks if getattr(block, "type", None) == "text"),
            model=str(getattr(response, "model", None) or self.model),
            usage=normalise_usage(getattr(response, "usage", None)),
            cost_usd=None,  # priced by the caller from its own price table
            latency_s=latency_s,
            stop_reason=stop_reason,
            request_id=getattr(response, "_request_id", None),
        )
        tool_call = any(str(getattr(block, "type", "")).endswith("tool_use") for block in blocks)
        if tool_call or stop_reason == "tool_use":
            raise ToolCallAttempted("the model attempted a tool call; reply discarded", reply=reply)
        if stop_reason == "refusal":
            raise BackendRefusal(_refusal_message(response), reply=reply)
        return reply


def map_sdk_error(exc: Exception, sdk: Any) -> Optional[BackendError]:
    """Translate an SDK exception into this package's errors, or return None if unknown."""
    if isinstance(exc, sdk.APITimeoutError):
        return BackendTimeout("the API did not answer in time")
    if isinstance(exc, sdk.APIStatusError):
        message = str(getattr(exc, "message", "") or "")[:200]
        return BackendUnavailable("API error %s: %s" % (getattr(exc, "status_code", "?"), message))
    if isinstance(exc, sdk.APIConnectionError):
        return BackendUnavailable("cannot reach the API")
    return None


def _refusal_message(response: Any) -> str:
    category = getattr(getattr(response, "stop_details", None), "category", None)
    return "the model refused" + (" (category: %s)" % category if category else "")
