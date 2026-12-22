"""One-call workout photo analysis with strict output repair."""
from __future__ import annotations
from calorie_range.analyse import prepare_photos, extract_json, _check_stop_reason
from calorie_range.backends import InputError, InvalidOutput, ModelRequest
from .prompt import SYSTEM, build_user
from .schema import MODEL_SCHEMA, validate

def analyse(photo, plan_today, logged_today, *, backend, timeout_s=240):
    """Analyze one photo and return the contract's gym object."""
    images = prepare_photos([photo])
    if not isinstance(plan_today, list) or not isinstance(logged_today, list):
        raise InputError("plan_today and logged_today must be lists")
    for item in plan_today:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            raise InputError("each planned exercise needs a name")
    if not all(isinstance(item, str) for item in logged_today):
        raise InputError("logged_today must contain exercise names")
    reply = backend.complete(
        ModelRequest(
            system=SYSTEM,
            user=build_user(plan_today, logged_today),
            images=tuple(images),
            schema=MODEL_SCHEMA,
            timeout_s=timeout_s,
        )
    )
    _check_stop_reason(reply)
    try:
        raw = extract_json(reply.text)
        result = validate(raw, [], [])
    except (ValueError, InvalidOutput) as exc:
        raise InvalidOutput(str(exc), reply=reply) from exc
    return result, reply
