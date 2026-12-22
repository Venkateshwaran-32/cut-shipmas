"""Strictly repair and validate workout photo model replies."""
from __future__ import annotations

from .exercises import canonical_exercise

CATEGORIES = ("legs", "push", "pull", "core", "cardio", "full_body", "other")
EXERCISE_CATEGORY = {
    exercise: category
    for category, exercises in {
        "legs": ("leg press", "squat", "lunge", "leg curl", "leg extension", "calf raise", "hip thrust", "deadlift"),
        "push": ("bench press", "incline press", "chest fly", "shoulder press", "lateral raise", "triceps pushdown", "dips", "push-up"),
        "pull": ("lat pulldown", "pull-up", "seated row", "barbell row", "biceps curl", "face pull"),
        "core": ("plank", "crunch", "sit-up", "leg raise"),
        "cardio": ("treadmill", "bike", "rowing machine", "elliptical", "stair climber"),
    }.items()
    for exercise in exercises
}

CONFIDENCE = ("low", "medium", "high")

MODEL_SCHEMA = {
    "type": "object",
    "properties": {
        "not_equipment": {"type": "boolean"},
        "category": {"type": ["string", "null"], "enum": [*CATEGORIES, None]},
        "person_exercising": {"type": "boolean"},
        "equipment": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "confidence": {"type": "string", "enum": list(CONFIDENCE)},
            },
            "required": ["name", "confidence"],
            "additionalProperties": False,
        },
        "matches": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "exercise": {"type": "string"},
                    "in_plan": {"type": "boolean"},
                    "confidence": {"type": "string", "enum": list(CONFIDENCE)},
                },
                "required": ["exercise", "in_plan", "confidence"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["not_equipment", "equipment", "matches", "category", "person_exercising"],
    "additionalProperties": False,
}


def validate(raw: dict, plan_today: list, logged_today: list) -> dict:
    """Repair malformed claims, enforce plan identity, and order best matches."""
    if not isinstance(raw, dict):
        raise ValueError("reply must be an object")
    not_equipment = raw.get("not_equipment") is True
    person_exercising = not not_equipment and raw.get("person_exercising") is True
    equipment_raw = raw.get("equipment")
    if not isinstance(equipment_raw, dict):
        equipment_raw = {}
    equipment_name = equipment_raw.get("name")
    if not isinstance(equipment_name, str):
        equipment_name = ""
    equipment_confidence = equipment_raw.get("confidence")
    if equipment_confidence not in CONFIDENCE:
        equipment_confidence = "low"
    plan_names = [item["name"] for item in plan_today if isinstance(item, dict) and isinstance(item.get("name"), str)]
    out = []
    raw_matches = raw.get("matches")
    if not isinstance(raw_matches, list):
        raw_matches = []
    if not_equipment:
        raw_matches = []
    for match in raw_matches:
        if not isinstance(match, dict) or not isinstance(match.get("exercise"), str) or not match["exercise"].strip():
            continue
        confidence = match.get("confidence")
        if confidence not in CONFIDENCE:
            confidence = "low"
        in_plan = match.get("in_plan") is True
        if not person_exercising:
            confidence = min(confidence, equipment_confidence, key=CONFIDENCE.index)
            if equipment_confidence == "low":
                in_plan = False
        exercise = match["exercise"]
        if in_plan:
            exact = next((name for name in plan_names if name.casefold() == exercise.casefold()), None)
            if exact is None:
                in_plan = False
            else:
                exercise = exact
        row = {"exercise": exercise, "in_plan": in_plan, "confidence": confidence}
        if row not in out:
            out.append(row)
    logged = set(value for value in logged_today if isinstance(value, str))
    out.sort(key=lambda item: (not item["in_plan"], item["exercise"] in logged))
    out = out[:4]
    category = raw.get("category")
    if not_equipment:
        category = None
    elif category not in CATEGORIES:
        first = canonical_exercise(out[0]["exercise"]) if out else ""
        category = EXERCISE_CATEGORY.get(first, "other")
    return {
        "not_equipment": not_equipment,
        "equipment": {"name": equipment_name, "confidence": equipment_confidence},
        "matches": out,
        "category": category,
        "person_exercising": person_exercising,
    }
