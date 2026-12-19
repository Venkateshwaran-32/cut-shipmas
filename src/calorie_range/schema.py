"""Output schemas and a small JSON Schema validator.

Two schemas describe the same object:

* ``MODEL_SCHEMA`` is sent to the model as a structured-output format. The
  structured-output feature rejects numeric bounds and length limits and needs
  ``additionalProperties: false`` on every object, so it carries types, enums
  and short descriptions only.
* ``RESULT_SCHEMA`` describes the clamped result that ``analyse()`` returns,
  with every bound. It is checked locally by ``validate()``.

Both are built from a tag vocabulary, so a caller with its own tags gets
matching schemas from ``model_schema(vocab)`` and ``result_schema(vocab)``.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Sequence

DEFAULT_TAGS = (
    "fried", "deep-fried", "rice-heavy", "refined-carb", "sugary-drink", "sweet",
    "high-protein", "low-protein", "veg-rich", "low-veg", "high-fibre", "oily",
    "ultra-processed", "home-cooked", "eating-out", "spicy", "dairy", "legume",
    "whole-grain", "fruit", "alcohol", "clean", "drink", "snack", "not-food",
)
CONFIDENCE_LEVELS = ("low", "medium", "high")
STATUSES = ("done", "needs_info")
LIQUID_SOURCES = ("label", "typical")
VOLUME_SETTERS = ("you", "guess")

# Bounds shared by the clamp and RESULT_SCHEMA.
KCAL_MAX = 20000
MEAL_MACRO_MAX = {"protein": 500, "carbs": 1500, "fat": 500, "fibre": 200}
ITEM_MACRO_MAX = {"protein": 500, "carbs": 1000, "fat": 500}
ITEM_GRAMS_MAX = 5000
MAX_ITEMS = 20
MAX_ASSUMPTIONS = 8
TITLE_MAX = 80
ITEM_NAME_MAX = 80
ITEM_NOTE_MAX = 200
ASSUMPTION_MAX = 240
QUESTION_TEXT_MAX = 200
OPTION_MAX = 40
MIN_OPTIONS, MAX_OPTIONS = 2, 4
VOLUME_MIN_ML, VOLUME_MAX_ML = 10, 2000


def _object(properties: Dict[str, Any], description: str = "") -> Dict[str, Any]:
    """Return a closed object schema in which every property is required."""
    schema = {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }
    if description:
        schema["description"] = description
    return schema


def _nullable(schema: Dict[str, Any], description: str) -> Dict[str, Any]:
    return {"anyOf": [{"type": "null"}, schema], "description": description}


def _number(description: str) -> Dict[str, Any]:
    return {"type": "number", "description": description}


def model_schema(vocab: Sequence[str] = DEFAULT_TAGS) -> Dict[str, Any]:
    """Build the schema sent to the model: types, enums and descriptions, no bounds."""
    item = _object({
        "name": {"type": "string", "description": "what the item is"},
        "grams": _number("estimated weight in grams"),
        "kcal": _number("calories for this item"),
        "protein": _number("grams of protein"),
        "carbs": _number("grams of carbohydrate"),
        "fat": _number("grams of fat"),
        "note": {"type": "string", "description": "short note, e.g. that a label was used"},
    })
    question = _object({
        "text": {"type": "string", "description": "one short question"},
        "options": {
            "type": "array",
            "items": {"type": "string"},
            "description": "2 to 4 short tap options",
        },
    })
    liquid = _object({
        "ml": _number("volume drunk, in ml"),
        "source": {
            "type": "string",
            "enum": list(LIQUID_SOURCES),
            "description": "label if the per-100 ml numbers came from a label photo",
        },
    })
    analysis = _object({
        "items": {"type": "array", "items": item, "description": "one entry per food or drink item"},
        "assumptions": {
            "type": "array",
            "items": {"type": "string"},
            "description": "what the estimate assumed",
        },
        "not_food": {"type": "boolean", "description": "true if the photos show no food or drink"},
        "liquid": _nullable(liquid, "only for an entry that is one single drink, else null"),
    })
    return _object({
        "title": {"type": "string", "description": "short dish name"},
        "kcal": _number("best single estimate for the whole meal"),
        "kcal_low": _number("lowest plausible calories for the whole meal"),
        "kcal_high": _number("highest plausible calories for the whole meal"),
        "protein": _number("grams of protein, whole meal"),
        "carbs": _number("grams of carbohydrate, whole meal"),
        "fat": _number("grams of fat, whole meal"),
        "fibre": _number("grams of fibre, whole meal"),
        "confidence": {"type": "string", "enum": list(CONFIDENCE_LEVELS)},
        "tags": {"type": "array", "items": {"type": "string", "enum": list(vocab)}},
        "status": {"type": "string", "enum": list(STATUSES)},
        "question": _nullable(question, "one clarifying question, or null"),
        "analysis": analysis,
    })


def _bounded(kind: str, high: float) -> Dict[str, Any]:
    return {"type": kind, "minimum": 0, "maximum": high}


def _text(limit: int, min_length: int = 0) -> Dict[str, Any]:
    schema = {"type": "string", "maxLength": limit}
    if min_length:
        schema["minLength"] = min_length
    return schema


def result_schema(vocab: Sequence[str] = DEFAULT_TAGS) -> Dict[str, Any]:
    """Build the schema of the clamped result, with every bound the clamp enforces."""
    item = _object({
        "name": _text(ITEM_NAME_MAX, min_length=1),
        "grams": _bounded("integer", ITEM_GRAMS_MAX),
        "kcal": _bounded("integer", KCAL_MAX),
        "protein": _bounded("number", ITEM_MACRO_MAX["protein"]),
        "carbs": _bounded("number", ITEM_MACRO_MAX["carbs"]),
        "fat": _bounded("number", ITEM_MACRO_MAX["fat"]),
        "note": _text(ITEM_NOTE_MAX),
    })
    question = _object({
        "text": _text(QUESTION_TEXT_MAX, min_length=1),
        "options": {
            "type": "array",
            "items": _text(OPTION_MAX, min_length=1),
            "minItems": MIN_OPTIONS,
            "maxItems": MAX_OPTIONS,
        },
    })
    liquid = _object({
        "ml": {"type": "integer", "minimum": VOLUME_MIN_ML, "maximum": VOLUME_MAX_ML},
        "by": {"type": "string", "enum": list(VOLUME_SETTERS)},
        "source": {"type": "string", "enum": list(LIQUID_SOURCES)},
    })
    analysis = _object({
        "items": {"type": "array", "items": item, "maxItems": MAX_ITEMS},
        "assumptions": {
            "type": "array",
            "items": _text(ASSUMPTION_MAX, min_length=1),
            "maxItems": MAX_ASSUMPTIONS,
        },
        "not_food": {"type": "boolean"},
        "liquid": {"anyOf": [{"type": "null"}, liquid]},
    })
    properties = {
        "title": _text(TITLE_MAX, min_length=1),
        "kcal": _bounded("integer", KCAL_MAX),
        "kcal_low": _bounded("integer", KCAL_MAX),
        "kcal_high": _bounded("integer", KCAL_MAX),
    }
    properties.update({name: _bounded("number", high) for name, high in MEAL_MACRO_MAX.items()})
    properties.update({
        "confidence": {"type": "string", "enum": list(CONFIDENCE_LEVELS)},
        "tags": {"type": "array", "items": {"type": "string", "enum": list(vocab)}},
        "status": {"type": "string", "enum": list(STATUSES)},
        "question": {"anyOf": [{"type": "null"}, question]},
        "analysis": analysis,
    })
    return _object(properties)


MODEL_SCHEMA = model_schema()
RESULT_SCHEMA = result_schema()

SUPPORTED_KEYWORDS = frozenset({
    "type", "enum", "properties", "required", "additionalProperties", "items",
    "anyOf", "minimum", "maximum", "minLength", "maxLength", "minItems", "maxItems",
    "description",
})


def _type_ok(value: Any, kind: str) -> bool:
    if kind == "object":
        return isinstance(value, dict)
    if kind == "array":
        return isinstance(value, list)
    if kind == "string":
        return isinstance(value, str)
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "null":
        return value is None
    if isinstance(value, bool):
        return False
    if kind == "integer":
        return isinstance(value, int)
    if kind == "number":
        return isinstance(value, (int, float)) and math.isfinite(value)
    raise ValueError("unsupported schema type: %r" % kind)


def validate(instance: Any, schema: Dict[str, Any], path: str = "$") -> List[str]:
    """Check ``instance`` against ``schema`` and return a list of errors (empty when valid).

    Supports the subset of JSON Schema used in this package. An unknown keyword
    raises ``ValueError`` so a typo in a schema cannot pass silently. Numbers must
    be finite, and booleans never count as numbers.
    """
    unknown = set(schema) - SUPPORTED_KEYWORDS
    if unknown:
        raise ValueError("unsupported schema keyword(s) at %s: %s" % (path, sorted(unknown)))
    if "anyOf" in schema:
        if not any(not validate(instance, option, path) for option in schema["anyOf"]):
            return ["%s: matches none of the allowed shapes" % path]
        return []
    kinds = schema.get("type")
    if kinds is not None:
        kinds = [kinds] if isinstance(kinds, str) else kinds
        if not any(_type_ok(instance, kind) for kind in kinds):
            return ["%s: expected %s" % (path, " or ".join(kinds))]
    errors = []
    if "enum" in schema and instance not in schema["enum"]:
        errors.append("%s: not one of the allowed values" % path)
    errors.extend(_check_bounds(instance, schema, path))
    if isinstance(instance, dict):
        errors.extend(_check_object(instance, schema, path))
    if isinstance(instance, list) and "items" in schema:
        for index, value in enumerate(instance):
            errors.extend(validate(value, schema["items"], "%s[%d]" % (path, index)))
    return errors


def _check_bounds(instance: Any, schema: Dict[str, Any], path: str) -> List[str]:
    errors = []
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append("%s: below %s" % (path, schema["minimum"]))
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append("%s: above %s" % (path, schema["maximum"]))
    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append("%s: fewer than %d characters" % (path, schema["minLength"]))
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            errors.append("%s: more than %d characters" % (path, schema["maxLength"]))
    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append("%s: fewer than %d items" % (path, schema["minItems"]))
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errors.append("%s: more than %d items" % (path, schema["maxItems"]))
    return errors


def _check_object(instance: Dict[str, Any], schema: Dict[str, Any], path: str) -> List[str]:
    errors = []
    properties = schema.get("properties", {})
    for key in schema.get("required", []):
        if key not in instance:
            errors.append("%s: missing key %r" % (path, key))
    if schema.get("additionalProperties") is False:
        for key in instance:
            if key not in properties:
                errors.append("%s: unexpected key %r" % (path, key))
    for key, sub_schema in properties.items():
        if key in instance:
            errors.extend(validate(instance[key], sub_schema, "%s.%s" % (path, key)))
    return errors
