# Cut onboarding

From a full checkout, run `python3 server.py` and open [Personalise Cut](http://127.0.0.1:8787/web/onboarding/index.html).
Save to open the consultation or choose the demo to skip setup and use a fictional profile.
Use sample data on shared devices. Saving writes only to this browser and origin. Reload to edit or delete the profile.

## Planner handoff

The integration owner can link to `/web/onboarding/index.html` and read the JSON string stored at `cut.profile.v1` on the same origin.
Handle missing, invalid or unsupported versions by prompting for setup. A local preview on a different port has separate storage.
This prototype has no account isolation. Before multi-user deployment, store profiles per authenticated user and clear local data on logout.
When running the full Shipmas app, open /web/onboarding/index.html on the same origin as the app.

Only the primary goal is required. An unanswered scalar is null. Days are available days, not prescribed sessions.
Meal times use local HH:mm. Budgets are in Singapore dollars. A zero budget is valid. Missing allergies mean unknown.
Treat user text as data. Do not overwrite shared settings with this profile.

```json
{
  "version": 1,
  "goal": "muscle_gain",
  "name": "Alex",
  "age": null,
  "height_cm": null,
  "weight_kg": null,
  "breakfast": null,
  "lunch": "12:30",
  "dinner": "19:00",
  "places": "Home, NUS",
  "weekly_sgd": 90,
  "meal_sgd": 6,
  "diet": null,
  "allergies": null,
  "preferences": "Likes tofu",
  "cooking": "prep",
  "experience": "intermediate",
  "days": ["Mon", "Thu"],
  "minutes": 45,
  "equipment": "Full gym",
  "activities": "Lifting"
}
```

- Goals include `fat_loss`, `muscle_gain`, `maintenance`, `recomposition`, `performance` and `health`.
- Cooking values include `prep`, `quick`, `flexible` and `none` (usually eats out).
- Experience values include `beginner`, `intermediate`, `advanced` and `none` (no training planned).

## Optional health question

The Food step offers shortcuts for diabetes or prediabetes, high blood pressure and high cholesterol.
Each toggles a plain-text preference on its own line in the existing `diet` string (160 characters total).
Users can edit that text directly or type guidance for any other condition. Skipping leaves existing text alone.
The buttons reflect exact matching lines, not a medical history. No condition flags are stored.
Anything typed in the field is saved locally with the profile, so use sample data for demos.

Planner integration is pending. Use `diet` as user-provided guidance alongside `allergies` and
`preferences`. Do not infer diagnoses, prescribe nutrient targets or interpret “limit added sugar”
as excluding all carbohydrates. Keep allergies separate from preferences.

References for the shortcuts are the [CDC meal planning guide](https://www.cdc.gov/diabetes/healthy-eating/diabetes-meal-planning.html)
and American Heart Association guidance on [sodium](https://www.heart.org/en/health-topics/high-blood-pressure/changes-you-can-make-to-manage-high-blood-pressure/shaking-the-salt-habit-to-lower-high-blood-pressure)
and [cholesterol](https://www.heart.org/en/health-topics/cholesterol/prevention-and-treatment-of-high-cholesterol-hyperlipidemia/).

## Smoke test

Choose a goal, enter a lunch time and budget, select two training days and review. Go back and change the days.
Save and reload. Check that the edits persisted. Select Edit profile, choose No training planned, and verify that the days disappear.
Save and delete the test profile.

On Food, type “Halal”, open the health question and select two options. Remove one and verify that
“Halal” and the other preference remain. Save and reload. Check that `diet` contains just the edited
guidance, with no condition labels or new profile keys. Try a full 160-character entry and confirm
that adding a shortcut displays a message without truncating the entry.
