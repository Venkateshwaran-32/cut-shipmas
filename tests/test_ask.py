"""Ask Cut: the reply shape, and the one action the model may request (log a workout)."""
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


if __name__ == "__main__":
    unittest.main()
