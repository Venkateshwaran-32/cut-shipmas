"""Ask Cut: the reply shape, and validated meal and workout previews."""
import json
import os
import unittest
from unittest import mock

from backend import ask


def run(reply, question="I did 20 push-ups, add it to my workout today"):
    with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}):
        return ask.process_ask({"question": question, "context": {}, "instructions": ""}, {},
                               local=True, complete=lambda model, text, timeout: json.dumps(reply))


class AskWorkoutTest(unittest.TestCase):
    def test_workout_is_passed_through_when_valid(self):
        status, body, _ = run({"text": "Nice set.", "follow": "", "log_workout":
                               {"exercise": "  Push-ups ", "sets": 1, "reps": 20, "category": "push"}})
        self.assertEqual(status, 200)
        self.assertEqual(body["reply"]["log_workout"],
                         {"exercise": "Push-ups", "sets": 1, "reps": 20, "category": "push"})

    def test_null_or_missing_workout_adds_nothing(self):
        for reply in ({"text": "Hello.", "follow": "", "log_workout": None}, {"text": "Hello.", "follow": ""}):
            status, body, _ = run(reply, "What should I eat?")
            self.assertEqual(status, 200)
            self.assertNotIn("log_workout", body["reply"])

    def test_bad_workouts_are_dropped_but_the_answer_survives(self):
        bad = [{"exercise": "", "sets": 1, "reps": 20, "category": "push"},
               {"exercise": "Push-ups", "sets": 0, "reps": 20, "category": "push"},
               {"exercise": "Push-ups", "sets": 1, "reps": 99999, "category": "push"},
               {"exercise": "Push-ups", "sets": "1", "reps": 20, "category": "push"},
               {"exercise": "Push-ups", "sets": True, "reps": 20, "category": "push"},
               {"exercise": 7, "sets": 1, "reps": 20, "category": "push"}, "push-ups", ["x"]]
        for workout in bad:
            status, body, _ = run({"text": "Nice set.", "follow": "", "log_workout": workout})
            self.assertEqual(status, 200)
            self.assertNotIn("log_workout", body["reply"])

    def test_unknown_category_becomes_other_and_long_names_are_cut(self):
        _, body, _ = run({"text": "Nice.", "follow": "", "log_workout":
                          {"exercise": "x" * 200, "sets": 3, "reps": 10, "category": "wizardry"}})
        self.assertEqual(body["reply"]["log_workout"]["category"], "other")
        self.assertEqual(len(body["reply"]["log_workout"]["exercise"]), 60)


class AskFoodTest(unittest.TestCase):
    meal = {"title": "Chicken rice", "kcal": 600, "kcal_low": 490, "kcal_high": 740,
            "protein": 30, "carbs": 75, "fat": 20}

    def test_meal_and_workout_in_same_turn(self):
        workout = {"exercise": "Bench press", "sets": 3, "reps": 8, "category": "push", "kg": 62.5}
        _, body, _ = run({"text": "Check the estimates.", "log_workout": workout,
                          "log_meal": {**self.meal, "id": "untrusted", "user_id": "untrusted"}},
                         "I ate chicken rice and did 3x8 bench press at 62.5kg")
        self.assertEqual(body["reply"]["log_meal"], self.meal)
        self.assertEqual(body["reply"]["log_workout"], workout)

    def test_bad_meal_ignored(self):
        for invalid in (None, [], "toast", {}, {"title": " "}, {"kcal": True}, {"kcal_low": -1},
                        {"kcal_high": 590}, {"kcal_low": 601}, {"protein": "30"}, {"fat": -2},
                        {"carbs": float("nan")}, {"kcal": 500000, "kcal_high": 550000}):
            meal = {**self.meal, **invalid} if isinstance(invalid, dict) and invalid else invalid
            _, body, _ = run({"text": "Which portion?", "log_meal": meal}, "I had lunch")
            self.assertEqual(body["reply"], {"text": "Which portion?"})

    def test_question_without_log(self):
        _, body, _ = run({"text": "One option.", "log_meal": None, "log_workout": None},
                         "What if I eat chicken rice?")
        self.assertEqual(body["reply"], {"text": "One option."})


if __name__ == "__main__":
    unittest.main()
