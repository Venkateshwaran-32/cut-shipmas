"""One meal in, one bounded result out.

``analyse`` checks the input, builds the prompt and request, makes exactly one
backend call, extracts the JSON and clamps it. It reads no files, environment
or network itself; the backend does the transport.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Union

from .backends import (
    Backend, BackendRefusal, Image, InputError, InvalidOutput, ModelReply, ModelRequest,
    ToolCallAttempted,
)
from .clamp import clamp_result, valid_volume
from .prompt import build_prompt
from .schema import DEFAULT_TAGS, model_schema

MAX_PHOTOS = 10
MAX_NOTE_CHARS = 2000
MAX_ANSWER_CHARS = 500

Photo = Union[bytes, str]


@dataclass
class Analysis:
    """The clamped result, what the clamp changed, the raw reply and the prompt version."""

    result: dict
    repairs: List[str]
    reply: ModelReply
    prompt_version: str


def analyse(
    photos: Sequence[Photo],
    note: str = "",
    answers: Sequence[Mapping[str, str]] = (),
    *,
    volume_ml: Optional[int] = None,
    backend: Backend,
    vocab: Sequence[str] = DEFAULT_TAGS,
    context: str = "",
    timeout_s: float = 240,
) -> Analysis:
    """Estimate one meal.

    Args:
        photos: image bytes, base64 strings or ``data:`` URLs, all of the same meal.
        note: optional free text from the user.
        answers: ``{"question": ..., "answer": ...}`` pairs from an earlier pass.
            When given, the model may not ask another question.
        volume_ml: a drink volume the user set (10 to 2000 ml); treated as exact.
        backend: anything with ``complete(ModelRequest) -> ModelReply``.
        vocab: the allowed tags.
        context: optional caller data such as saved dishes or typical values.

    Raises:
        InputError: the input was rejected; no call was made.
        InvalidOutput: the reply was cut off, had no JSON object, or no usable kcal.
        BackendRefusal, ToolCallAttempted, BackendTimeout, BackendUnavailable:
            raised by the backend, or by this function when the reply's stop
            reason says so.
    """
    images = prepare_photos(photos)
    _check_text(note, "note", MAX_NOTE_CHARS)
    _check_text(context, "context", None)
    _check_answers(answers)
    _check_vocab(vocab)
    if volume_ml is not None and valid_volume(volume_ml) is None:
        raise InputError("volume_ml must be an int from 10 to 2000")
    if not images and not note.strip():
        raise InputError("a meal needs at least one photo or a note")

    prompt = build_prompt(len(images), note, answers, volume_ml=volume_ml, vocab=vocab, context=context)
    request = ModelRequest(
        system=prompt.system,
        user=prompt.user,
        images=tuple(images),
        schema=model_schema(vocab),
        timeout_s=timeout_s,
    )
    reply = backend.complete(request)
    _check_stop_reason(reply)
    try:
        raw = extract_json(reply.text)
        result, repairs = clamp_result(raw, answered=bool(answers), volume_ml=volume_ml, vocab=vocab)
    except InvalidOutput as exc:
        raise InvalidOutput(str(exc), reply=reply) from exc
    return Analysis(result=result, repairs=repairs, reply=reply, prompt_version=prompt.version)


def media_type(data: bytes) -> str:
    """Return the image media type from the file's first bytes.

    Raises:
        InputError: the bytes are not a JPEG, PNG, GIF or WebP image.
    """
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise InputError("not a JPEG, PNG, GIF or WebP image")


def prepare_photos(photos: Sequence[Photo]) -> List[Image]:
    """Decode each photo, sniff its type and return it ready to send.

    The type declared in a ``data:`` URL is ignored; the bytes decide.
    """
    if isinstance(photos, (bytes, str)) or not isinstance(photos, Sequence):
        raise InputError("photos must be a list of photos")
    if len(photos) > MAX_PHOTOS:
        raise InputError("at most %d photos per meal" % MAX_PHOTOS)
    images = []
    for index, photo in enumerate(photos, start=1):
        data = _photo_bytes(photo, index)
        try:
            kind = media_type(data)
        except InputError as exc:
            raise InputError("photo %d: %s" % (index, exc)) from exc
        images.append(Image(media_type=kind, b64=base64.b64encode(data).decode("ascii")))
    return images


def _photo_bytes(photo: Photo, index: int) -> bytes:
    if isinstance(photo, (bytes, bytearray)):
        data = bytes(photo)
    elif isinstance(photo, str):
        text = photo.split(",", 1)[1] if photo.startswith("data:") else photo
        text = re.sub(r"\s", "", text)
        try:
            data = base64.b64decode(text + "=" * (-len(text) % 4), validate=True)
        except (binascii.Error, ValueError) as exc:
            raise InputError("photo %d: not valid base64" % index) from exc
    else:
        raise InputError("photo %d: expected bytes or a base64 string" % index)
    if not data:
        raise InputError("photo %d: empty" % index)
    return data


def extract_json(text: str) -> Dict[str, Any]:
    """Return the JSON object in a model reply.

    Tolerates a Markdown code fence and prose around the object: everything
    from the first ``{`` to the last ``}`` is parsed.

    Raises:
        InvalidOutput: no JSON object could be parsed.
    """
    cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", text.strip())
    cleaned = re.sub(r"\s*```\s*$", "", cleaned)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise InvalidOutput("no JSON object in the reply")
    try:
        parsed = json.loads(cleaned[start:end + 1])
    except (ValueError, RecursionError) as exc:
        raise InvalidOutput("reply JSON does not parse: %s" % exc) from exc
    if not isinstance(parsed, dict):
        raise InvalidOutput("reply JSON is not an object")
    return parsed


def _check_stop_reason(reply: ModelReply) -> None:
    """Reject replies a backend returned instead of raising for."""
    if reply.stop_reason == "refusal":
        raise BackendRefusal("the model refused to answer", reply=reply)
    if reply.stop_reason == "tool_use":
        raise ToolCallAttempted("the model attempted a tool call; reply discarded", reply=reply)
    if reply.stop_reason == "max_tokens":
        raise InvalidOutput("the reply was cut off at max_tokens", reply=reply)


def _check_text(value: Any, name: str, limit: Optional[int]) -> None:
    if not isinstance(value, str):
        raise InputError("%s must be a string" % name)
    if limit is not None and len(value) > limit:
        raise InputError("%s is longer than %d characters" % (name, limit))


def _check_answers(answers: Any) -> None:
    if isinstance(answers, (str, bytes)) or not isinstance(answers, Sequence):
        raise InputError("answers must be a list of {question, answer} objects")
    for index, pair in enumerate(answers, start=1):
        if not isinstance(pair, Mapping):
            raise InputError("answer %d must be an object with question and answer" % index)
        for key in ("question", "answer"):
            _check_text(pair.get(key), "answer %d %s" % (index, key), MAX_ANSWER_CHARS)


def _check_vocab(vocab: Any) -> None:
    if isinstance(vocab, (str, bytes)) or not isinstance(vocab, Sequence) or not vocab:
        raise InputError("vocab must be a non-empty list of tags")
    if not all(isinstance(tag, str) and tag for tag in vocab):
        raise InputError("every tag in vocab must be a non-empty string")
