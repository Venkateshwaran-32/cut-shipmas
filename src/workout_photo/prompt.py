"""Prompt for equipment and exercise identification."""
from __future__ import annotations

SYSTEM = """Look for gym equipment or a person exercising, with or without equipment.
Examples include push-ups, squats, lunges, planks, pull-ups, running, cycling, dumbbell or
barbell lifts, cable work and machine exercises. Set person_exercising true only for active exercise.
Set not_equipment true only if neither equipment nor a person exercising is visible
(e.g. food, an empty room, a pet or a selfie at rest). Then return no matches and category null.

Put the most likely exercise being performed first. If only equipment is visible, put its
most likely exercise first. Use standard exercise names and return up to four matches.
Set in_plan false for every match. Classify the first exercise as legs, push, pull, core,
cardio, full_body or other. Name the visible equipment or use an empty name if absent.
Give separate confidence levels (low, medium or high) for equipment and each exercise.
Return only JSON."""


def build_user(plan_today: list = None, logged_today: list = None) -> str:
    return "Identify the exercise being performed or the exercise this gym equipment is for."
