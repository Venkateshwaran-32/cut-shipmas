"""OpenAI and OpenAI-compatible local backends."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from .backends import BackendUnavailable, BackendTimeout, ModelReply, ModelRequest, ToolCallAttempted

_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "openai.json"
try:
    _CONFIG = json.loads(_CONFIG_PATH.read_text())
except (OSError, ValueError):
    _CONFIG = {}


class OpenAIBackend:
    def __init__(self, model: str = _CONFIG.get("default_model", "gpt-6.1-terra"), api_key_env: str = "OPENAI_API_KEY",
                 base_url: str | None = None, max_tokens: int = 4000, local: bool = False,
                 api_key: str | None = None):
        self.model, self.api_key_env, self.base_url = model, api_key_env, base_url
        self.max_tokens, self.local = max_tokens, local
        self.api_key = api_key

    def build_request(self, req: ModelRequest) -> dict:
        content = [{"type": "image_url", "image_url": {"url": "data:%s;base64,%s" % (i.media_type, i.b64)}} for i in req.images]
        content.append({"type": "text", "text": req.user})
        schema_format = {"type": "json_schema", "json_schema": {"name": "meal", "schema": req.schema}}
        out = {"model": self.model,
               "messages": [{"role": "system", "content": req.system}, {"role": "user", "content": content}],
               "response_format": schema_format}
        out["max_tokens" if self.local else "max_completion_tokens"] = max(1500, self.max_tokens) if self.local else self.max_tokens
        return out

    def complete(self, req: ModelRequest) -> ModelReply:
        try:
            import openai
            from openai import OpenAI
        except ImportError as exc:
            raise BackendUnavailable("backend needs the OpenAI SDK: pip install openai") from exc
        key = self.api_key or os.environ.get(self.api_key_env) or ("local" if self.local else None)
        if not key:
            raise BackendUnavailable("%s is not set" % self.api_key_env)
        base = os.environ.get("LOCAL_BASE_URL", self.base_url) if self.local else self.base_url
        model = os.environ.get("LOCAL_MODEL", self.model) if self.local else os.environ.get("OPENAI_MODEL", self.model)
        args = self.build_request(req)
        args["model"] = model
        client = OpenAI(api_key=key, base_url=base, timeout=req.timeout_s, max_retries=0)
        started = time.monotonic()
        try:
            response = client.chat.completions.create(**args)
        except openai.APITimeoutError as exc:
            raise BackendTimeout("OpenAI did not answer in time") from exc
        except openai.APIStatusError as exc:
            raise BackendUnavailable("OpenAI API error %s" % exc.status_code) from exc
        except openai.APIConnectionError as exc:
            raise BackendUnavailable("cannot reach the OpenAI API") from exc
        return self.parse_response(response, time.monotonic() - started, model)

    def parse_response(self, response: Any, latency_s: float, called_model: str | None = None) -> ModelReply:
        choice = response.choices[0]
        usage = getattr(response, "usage", None)
        message = choice.message
        reply = ModelReply(text=message.content or "", model=getattr(response, "model", None) or self.model,
            usage={"input_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
                   "output_tokens": int(getattr(usage, "completion_tokens", 0) or 0),
                   "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0},
            cost_usd=0.0 if self.local else price(called_model or self.model, int(getattr(usage, "prompt_tokens", 0) or 0), int(getattr(usage, "completion_tokens", 0) or 0)), latency_s=latency_s,
            stop_reason={"length": "max_tokens", "stop": "end_turn"}.get(choice.finish_reason, choice.finish_reason or ""),
            request_id=getattr(response, "id", None))
        if getattr(message, "tool_calls", None):
            raise ToolCallAttempted("the model attempted a tool call; reply discarded", reply=reply)
        return reply


def price(model: str, input_tokens: int, output_tokens: int):
    # Look up current rates from the provider's published pricing and add them to config/openai.json.
    rates = _CONFIG.get("prices_usd_per_million_tokens", {})
    rate = rates.get(model)
    if not isinstance(rate, list) or len(rate) != 2:
        return None
    return (input_tokens * rate[0] + output_tokens * rate[1]) / 1_000_000
