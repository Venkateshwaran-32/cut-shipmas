"""Backend for Qwen models on QwenCloud (OpenAI-compatible endpoint).

Same contract as the Anthropic backend: one request per meal, images before
the user text, no tools, no retries. The schema is sent in the system text and
the reply is forced to a JSON object; the core still parses and clamps it.

Credentials: ``DASHSCOPE_API_KEY`` (a QwenCloud key, ap-southeast-1 region).
Endpoint: ``QWEN_BASE_URL`` overrides the ap-southeast-1 default.

Built at Daytona HackSprint, 19 Dec 2026.
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, Optional

from .backends import (
    BackendError, BackendTimeout, BackendUnavailable, ModelReply, ModelRequest, ToolCallAttempted,
)

def _load_config() -> Dict[str, Any]:
    """config/qwen.json at the repo root, when present (it is the source of truth)."""
    path = os.path.join(os.path.dirname(__file__), "..", "..", "config", "qwen.json")
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


CONFIG = _load_config()
DEFAULT_BASE_URL = CONFIG.get("base_url", "https://ap-southeast-1.maas.qwencloudapi.com/compatible-mode/v1")
DEFAULT_MODEL = CONFIG.get("default_model", "qwen4-max")
DEFAULT_MAX_TOKENS = int(CONFIG.get("max_tokens", 4000))
API_KEY_ENV = CONFIG.get("api_key_env", "DASHSCOPE_API_KEY")
BASE_URL_ENV = CONFIG.get("base_url_env", "QWEN_BASE_URL")

# USD per 1M tokens (input, output). Fallback table; config/qwen.json overrides it.
PRICES: Dict[str, tuple] = {
    "qwen4-max": (1.5, 4.5),
    "qwen3.8-max": (2.0, 6.0),
    "qwen3.7-plus": (0.4, 1.6),
    "qwen3.8-flash": (0.15, 0.47),
    "qwen3.7-flash": (0.03, 0.13),
}
PRICES.update({k: tuple(v) for k, v in CONFIG.get("prices_usd_per_million_tokens", {}).items()
               if isinstance(v, list) and len(v) == 2})


class QwenBackend:
    """Calls a Qwen model. The SDK and the key are only touched in ``complete()``."""

    def __init__(self, model: str = DEFAULT_MODEL, max_tokens: int = DEFAULT_MAX_TOKENS,
                 thinking: bool = bool(CONFIG.get("thinking", False)), **_ignored: Any):
        self.model = model
        self.max_tokens = max_tokens
        self.thinking = thinking

    def build_request(self, req: ModelRequest) -> Dict[str, Any]:
        content = [
            {"type": "image_url", "image_url": {"url": "data:%s;base64,%s" % (image.media_type, image.b64)}}
            for image in req.images
        ]
        content.append({"type": "text", "text": req.user})
        system = (
            req.system
            + "\n\nReply with ONE JSON object and nothing else. It must match this JSON schema:\n"
            + json.dumps(req.schema, separators=(",", ":"))
        )
        return {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": content},
            ],
            "response_format": {"type": "json_object"},
            "extra_body": {"enable_thinking": self.thinking},
        }

    def complete(self, req: ModelRequest) -> ModelReply:
        try:
            from openai import OpenAI
            import openai
        except ImportError as exc:
            raise BackendUnavailable("the Qwen backend needs the SDK: pip install openai") from exc
        key = os.environ.get(API_KEY_ENV)
        if not key:
            raise BackendUnavailable("%s is not set (see config/qwen.json)" % API_KEY_ENV)
        client = OpenAI(api_key=key, base_url=os.environ.get(BASE_URL_ENV, DEFAULT_BASE_URL),
                        max_retries=0, timeout=req.timeout_s)
        started = time.monotonic()
        try:
            response = client.chat.completions.create(**self.build_request(req))
        except openai.APITimeoutError as exc:
            raise BackendTimeout("Qwen did not answer in time") from exc
        except openai.APIStatusError as exc:
            raise BackendUnavailable("Qwen API error %s: %s" % (exc.status_code, str(exc.message)[:200])) from exc
        except openai.APIConnectionError as exc:
            raise BackendUnavailable("cannot reach the Qwen API") from exc
        return self.parse_response(response, time.monotonic() - started)

    def parse_response(self, response: Any, latency_s: float) -> ModelReply:
        choice = response.choices[0]
        usage = getattr(response, "usage", None)
        tokens_in = int(getattr(usage, "prompt_tokens", 0) or 0)
        tokens_out = int(getattr(usage, "completion_tokens", 0) or 0)
        finish = str(choice.finish_reason or "")
        reply = ModelReply(
            text=choice.message.content or "",
            model=str(getattr(response, "model", None) or self.model),
            usage={"input_tokens": tokens_in, "output_tokens": tokens_out,
                   "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0},
            cost_usd=price(self.model, tokens_in, tokens_out),
            latency_s=latency_s,
            stop_reason={"length": "max_tokens", "stop": "end_turn"}.get(finish, finish),
            request_id=getattr(response, "id", None),
        )
        if getattr(choice.message, "tool_calls", None):
            raise ToolCallAttempted("the model attempted a tool call; reply discarded", reply=reply)
        return reply


def price(model: str, tokens_in: int, tokens_out: int) -> Optional[float]:
    rate = PRICES.get(model)
    if rate is None:
        return None
    return (tokens_in * rate[0] + tokens_out * rate[1]) / 1_000_000
