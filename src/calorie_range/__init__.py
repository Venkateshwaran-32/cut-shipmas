"""cut-qwen (calorie_range): a meal photo in, a calorie range, a confidence level and at most one question out.

Typical use::

    from calorie_range import analyse, load_backend

    backend = load_backend("qwen", model="qwen3.8-flash")   # settings: config/qwen.json
    analysis = analyse([photo_bytes], note="shared with one person", backend=backend)
    print(analysis.result["kcal_low"], analysis.result["kcal_high"])
"""
from __future__ import annotations

from .analyse import Analysis, analyse, extract_json, media_type, prepare_photos
from .backends import (
    Backend, BackendError, BackendRefusal, BackendTimeout, BackendUnavailable, Image, InputError,
    InvalidOutput, ModelReply, ModelRequest, ToolCallAttempted, USAGE_KEYS, load_backend,
)
from .clamp import clamp_result, num
from .prompt import Prompt, build_prompt
from .schema import DEFAULT_TAGS, MODEL_SCHEMA, RESULT_SCHEMA, model_schema, result_schema, validate

__version__ = "0.1.0"

__all__ = [
    "Analysis", "analyse", "extract_json", "media_type", "prepare_photos",
    "Backend", "BackendError", "BackendRefusal", "BackendTimeout", "BackendUnavailable", "Image",
    "InputError", "InvalidOutput", "ModelReply", "ModelRequest", "ToolCallAttempted", "USAGE_KEYS",
    "load_backend",
    "clamp_result", "num",
    "Prompt", "build_prompt",
    "DEFAULT_TAGS", "MODEL_SCHEMA", "RESULT_SCHEMA", "model_schema", "result_schema", "validate",
]
