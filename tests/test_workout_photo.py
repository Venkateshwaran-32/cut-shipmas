import pytest
import sys

sys.path.insert(0, "src")
from workout_photo import validate
from workout_photo.analyse import analyse
from tests.fakes import FakeBackend

def test_validator_refuses_forced_unknown_plan_match_and_copies_plan_name():
    plan = [{"name": "Leg press", "sets": 3, "reps": 12}]
    raw = {"not_equipment": False, "equipment": {"name": "machine", "confidence": "high"}, "matches": [
        {"exercise": "Bench press", "in_plan": True, "confidence": "high"},
        {"exercise": "Leg press", "in_plan": True, "confidence": "medium"}]}
    result = validate(raw, plan, [])
    assert result["matches"] == [
        {"exercise": "Leg press", "in_plan": True, "confidence": "medium"},
        {"exercise": "Bench press", "in_plan": False, "confidence": "high"}]

def test_validator_caps_four_and_downgrades_bad_confidence():
    raw = {"not_equipment": False, "equipment": {"name": "rack", "confidence": "certain"}, "matches": [
        {"exercise": str(index), "in_plan": False, "confidence": "certain"} for index in range(5)]}
    result = validate(raw, [], [])
    assert len(result["matches"]) == 4
    assert result["equipment"]["confidence"] == "low"
    assert all(item["confidence"] == "low" for item in result["matches"])

def test_not_equipment_has_no_matches():
    raw = {"not_equipment": True, "category": "legs", "equipment": {"name": "", "confidence": "low"},
           "matches": [{"exercise": "Squat", "in_plan": True, "confidence": "high"}]}
    result = validate(raw, [], [])
    assert result["not_equipment"] is True
    assert result["category"] is None
    assert result["person_exercising"] is False
    assert result["matches"] == []


def test_low_equipment_confidence_caps_matches_and_clears_plan_flag():
    result = validate(
        {
            "not_equipment": False,
            "equipment": {"name": "unclear object", "confidence": "low"},
            "matches": [
                {"exercise": "Leg press", "in_plan": True, "confidence": "high"},
            ],
        },
        [{"name": "Leg press"}],
        [],
    )
    assert result["matches"] == [
        {"exercise": "Leg press", "in_plan": False, "confidence": "low"}
    ]

def test_workout_engine_uses_one_backend_call():
    photo = open("tests/fixtures/plate.png", "rb").read()
    reply = {"not_equipment": False, "equipment": {"name": "leg press machine", "confidence": "high"}, "matches": []}
    backend = FakeBackend(reply)
    result, _ = analyse(photo, [], [], backend=backend)
    assert result["equipment"]["name"] == "leg press machine"
    assert len(backend.requests) == 1


@pytest.mark.parametrize("exercise, expected", [
    ("Leg Press Machine", "legs"), ("Chest Press", "push"), ("Push-ups", "push"),
    ("Chin ups", "pull"), ("Crunches", "core"), ("Situps", "core"), ("Leg raises", "core"),
    ("Running", "cardio"), ("Cycling", "cardio"), ("Rowing machine", "cardio"),
    ("Elliptical", "cardio"), ("Stair climber", "cardio"), ("Unknown", "other"),
])
def test_category_fallback(exercise, expected):
    raw = {"matches": [{"exercise": exercise}, {"exercise": "Plank"}]}
    for fields in ({}, {"category": "invalid"}, {"category": None}):
        result = validate({**raw, **fields}, [], [])
        assert result["category"] == expected
        assert result["person_exercising"] is False


def test_person_exercising_without_equipment():
    reply = {
        "not_equipment": False, "person_exercising": True, "category": "full_body",
        "equipment": {"name": "", "confidence": "low"},
        "matches": [{"exercise": "Burpee", "confidence": "high", "in_plan": False}],
    }
    backend = FakeBackend(reply)
    result, _ = analyse(open("tests/fixtures/plate.png", "rb").read(), [], [], backend=backend)
    assert result == reply
    schema = backend.requests[0].schema
    assert {"category", "person_exercising"} <= set(schema["required"])
    assert None in schema["properties"]["category"]["enum"]


@pytest.mark.parametrize("seen, planned", [
    ("pushup", "Push-ups"), ("chest press", "Bench Press"), ("dumbbell press", "Dumbbell Presses"),
])
def test_plan_matching_keeps_spelling_and_puts_planned_first(seen, planned):
    from backend.app import _gym_matches
    result = validate({"matches": [{"exercise": "Plank"}, {"exercise": seen}]}, [], [])
    matches = _gym_matches(result, [{"name": planned}], [])["matches"]
    assert [(m["exercise"], m["in_plan"]) for m in matches] == [(planned, True), ("Plank", False)]
