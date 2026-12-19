"""Clamp tests: number parsing, every bound and cut, the question gate, not-food,
drink scaling, the defects fixed from the original worker (a to h), and totality."""
from __future__ import annotations

import copy
import math
import random
import unittest

from calorie_range import RESULT_SCHEMA, InvalidOutput, clamp_result, num, validate
from calorie_range.clamp import drink_title, parse_number, valid_volume
from tests.fakes import reply_body

JUNK = [None, True, False, 0, -1, 1e308, math.inf, -math.inf, math.nan, "", "x" * 5000,
        "NaN", "4,500 kcal", [], [1, "a", None], {}, {"name": 3}, 10 ** 400]


def good() -> dict:
    return copy.deepcopy(reply_body("good"))


def drink() -> dict:
    return copy.deepcopy(reply_body("drink"))


class ClampCase(unittest.TestCase):
    def clamp(self, raw, **kwargs):
        result, repairs = clamp_result(raw, **kwargs)
        self.assertValid(result)
        return result, repairs

    def assertValid(self, result):
        self.assertEqual(validate(result, RESULT_SCHEMA), [])
        self.assertLessEqual(result["kcal_low"], result["kcal"])
        self.assertLessEqual(result["kcal"], result["kcal_high"])


class NumberTest(unittest.TestCase):
    def test_number_table(self):
        table = [
            ("450", 450), ("1e9", 20000), (math.inf, 20000), (-math.inf, 0), (math.nan, 0),
            (True, 0), (None, 0), ([450], 0), (-5, 0), ("4,500", 4500), ("4,500 kcal", 4500),
            (" 12.5 ", 12.5), ("1 200", 1200), ("lots", 0), (10 ** 400, 20000), (-(10 ** 400), 0),
        ]
        for value, expected in table:
            with self.subTest(value=value):
                self.assertEqual(num(value), expected)

    def test_bounds_and_default_are_parameters(self):
        self.assertEqual(num(600, hi=500), 500)
        self.assertEqual(num(-1, lo=-10), -1)
        self.assertEqual(num("junk", default=7), 7)

    def test_parse_number_keeps_infinity_and_rejects_nan(self):
        self.assertEqual(parse_number("inf"), math.inf)
        self.assertIsNone(parse_number("nan"))
        self.assertIsNone(parse_number(False))

    def test_valid_volume(self):
        for value, expected in [(10, 10), (2000, 2000), (9, None), (2001, None), (True, None),
                                ("400", None), (400.0, None), (None, None)]:
            with self.subTest(value=value):
                self.assertEqual(valid_volume(value), expected)


class CalorieTest(ClampCase):
    def test_clean_reply_passes_unchanged(self):
        result, repairs = self.clamp(good())
        self.assertEqual(repairs, [])
        self.assertEqual((result["kcal"], result["kcal_low"], result["kcal_high"]), (495, 400, 620))
        self.assertEqual(result["tags"], ["rice-heavy", "veg-rich", "oily"])
        self.assertIsNone(result["analysis"]["liquid"])

    def test_kcal_rounded_and_bounded(self):
        for value, expected in [(450.6, 451), (20001, 20000), (-3, 0), ("1e9", 20000)]:
            with self.subTest(value=value):
                raw = dict(good(), kcal=value, kcal_low=0, kcal_high=20000)
                self.assertEqual(self.clamp(raw)[0]["kcal"], expected)

    def test_missing_or_junk_kcal_raises_invalid_output(self):
        for value in (None, "", "lots", math.nan, "NaN", True, [], {}):
            with self.subTest(value=value):
                with self.assertRaises(InvalidOutput):
                    clamp_result(dict(good(), kcal=value))
        raw = good()
        del raw["kcal"]
        with self.assertRaises(InvalidOutput):
            clamp_result(raw)

    def test_non_object_reply_raises_invalid_output(self):
        for raw in ([], "text", 5, None):
            with self.subTest(raw=raw):
                with self.assertRaises(InvalidOutput):
                    clamp_result(raw)

    def test_range_defaults_to_kcal(self):
        raw = good()
        del raw["kcal_low"]
        raw["kcal_high"] = "unknown"
        result, repairs = self.clamp(raw)
        self.assertEqual((result["kcal_low"], result["kcal_high"]), (495, 495))
        self.assertTrue(any(r.startswith("kcal_low: missing") for r in repairs))

    def test_range_widened_to_contain_kcal(self):
        result, _ = self.clamp(dict(good(), kcal=700, kcal_low=400, kcal_high=600))
        self.assertEqual((result["kcal_low"], result["kcal"], result["kcal_high"]), (400, 700, 700))
        result, _ = self.clamp(dict(good(), kcal=300, kcal_low=400, kcal_high=600))
        self.assertEqual((result["kcal_low"], result["kcal"], result["kcal_high"]), (300, 300, 600))

    def test_invariant_holds_for_many_combinations(self):
        values = [0, 1, 250, 499.5, 500, 501, 19999, 20000, 25000, -10, "300", None]
        for kcal in [0, 250, 500, 20000]:
            for low in values:
                for high in values:
                    self.clamp(dict(good(), kcal=kcal, kcal_low=low, kcal_high=high))

    def test_meal_macro_bounds_and_precision(self):
        raw = dict(good(), protein=501, carbs=1501, fat=-1, fibre=201)
        result, repairs = self.clamp(raw)
        self.assertEqual([result[k] for k in ("protein", "carbs", "fat", "fibre")], [500, 1500, 0, 200])
        self.assertEqual(len(repairs), 4)
        self.assertEqual(self.clamp(dict(good(), protein=12.36))[0]["protein"], 12.4)


class TextAndTagTest(ClampCase):
    def test_title_cut_and_default(self):
        self.assertEqual(len(self.clamp(dict(good(), title="t" * 81))[0]["title"]), 80)
        for value in (None, "", "   ", 42, ["Rice"]):
            with self.subTest(value=value):
                self.assertEqual(self.clamp(dict(good(), title=value))[0]["title"], "Meal")
        raw = good()
        del raw["title"]
        self.assertEqual(self.clamp(raw)[0]["title"], "Meal")

    def test_confidence(self):
        for value, expected in [("HIGH", "high"), (" medium ", "medium"), ("low", "low"),
                                ("certain", "low"), (None, "low"), (3, "low")]:
            with self.subTest(value=value):
                self.assertEqual(self.clamp(dict(good(), confidence=value))[0]["confidence"], expected)

    def test_tags_exact_match_deduped_order_kept(self):
        raw = dict(good(), tags=["oily", "Oily", "made-up", "oily", 5, "fried", None, "rice-heavy"])
        result, repairs = self.clamp(raw)
        self.assertEqual(result["tags"], ["oily", "fried", "rice-heavy"])
        self.assertEqual(repairs, ["tags: dropped 5 unknown or repeated tag(s)"])

    def test_custom_vocab(self):
        vocab = ("spicy", "regional-dish")
        result, _ = clamp_result(dict(good(), tags=["regional-dish", "oily"]), vocab=vocab)
        self.assertEqual(result["tags"], ["regional-dish"])


class ListTest(ClampCase):
    def item(self, **changes):
        base = {"name": "Rice", "grams": 100, "kcal": 130, "protein": 2.7, "carbs": 28.0, "fat": 0.3, "note": ""}
        base.update(changes)
        return base

    def test_first_twenty_named_items(self):
        unnamed = [{"grams": 5}, {"name": "  "}, "rice", 7]
        named = [self.item(name="Item %d" % i) for i in range(21)]
        raw = dict(good(), analysis=dict(good()["analysis"], items=unnamed + named))
        result, repairs = self.clamp(raw)
        names = [it["name"] for it in result["analysis"]["items"]]
        self.assertEqual(names, ["Item %d" % i for i in range(20)])
        self.assertIn("analysis.items: dropped 4 entry(s) without a name", repairs)
        self.assertIn("analysis.items: cut from 21 to 20 items", repairs)

    def test_item_bounds_and_cuts(self):
        wild = self.item(name="n" * 81, grams=5001, kcal=20001, protein=501, carbs=1001, fat=501,
                         note="x" * 201)
        raw = dict(good(), analysis=dict(good()["analysis"], items=[wild]))
        item = self.clamp(raw)[0]["analysis"]["items"][0]
        self.assertEqual(len(item["name"]), 80)
        self.assertEqual(len(item["note"]), 200)
        self.assertEqual([item[k] for k in ("grams", "kcal", "protein", "carbs", "fat")],
                         [5000, 20000, 500, 1000, 500])

    def test_assumptions_capped_and_cut(self):
        entries = ["a%d" % i for i in range(9)] + ["", None, 5]
        raw = dict(good(), analysis=dict(good()["analysis"], assumptions=entries))
        result, _ = self.clamp(raw)
        self.assertEqual(result["analysis"]["assumptions"], ["a%d" % i for i in range(8)])
        raw = dict(good(), analysis=dict(good()["analysis"], assumptions=["y" * 241]))
        self.assertEqual(len(self.clamp(raw)[0]["analysis"]["assumptions"][0]), 240)


class QuestionTest(ClampCase):
    def ask(self, question, status="needs_info", **kwargs):
        return self.clamp(dict(good(), status=status, question=question), **kwargs)

    def test_valid_question_kept(self):
        result, repairs = self.ask({"text": "How much rice?", "options": ["Half", "All"]})
        self.assertEqual(result["status"], "needs_info")
        self.assertEqual(result["question"], {"text": "How much rice?", "options": ["Half", "All"]})
        self.assertEqual(repairs, [])

    def test_question_refused_after_an_answer(self):
        result, repairs = self.ask({"text": "Oil?", "options": ["Little", "Lots"]}, answered=True)
        self.assertEqual((result["status"], result["question"]), ("done", None))
        self.assertIn("question: refused: the user already answered one", repairs)

    def test_question_dropped_when_status_done(self):
        result, _ = self.ask({"text": "Oil?", "options": ["Little", "Lots"]}, status="done")
        self.assertEqual((result["status"], result["question"]), ("done", None))

    def test_malformed_questions_dropped(self):
        cases = [
            None, "How much rice?", {"options": ["a", "b"]}, {"text": "  ", "options": ["a", "b"]},
            {"text": "Oil?", "options": ["Only one"]}, {"text": "Oil?", "options": ["a", "", None, 3]},
            {"text": "Oil?", "options": None},
        ]
        for question in cases:
            with self.subTest(question=question):
                result, _ = self.ask(question)
                self.assertEqual((result["status"], result["question"]), ("done", None))

    def test_options_cut_to_four_and_lengths_bounded(self):
        question = {"text": "q" * 201, "options": ["o" * 41, "b", "c", "d", "e"]}
        result, _ = self.ask(question)
        self.assertEqual(len(result["question"]["text"]), 200)
        self.assertEqual(len(result["question"]["options"]), 4)
        self.assertEqual(len(result["question"]["options"][0]), 40)

    def test_unknown_status_becomes_done(self):
        result, repairs = self.ask({"text": "Oil?", "options": ["a", "b"]}, status="waiting")
        self.assertEqual((result["status"], result["question"]), ("done", None))
        self.assertIn("status: not done or needs_info", repairs)


class NotFoodTest(ClampCase):
    def test_not_food_flag_clears_everything(self):
        result, repairs = self.clamp(reply_body("not_food"))
        self.assertEqual([result[k] for k in ("kcal", "kcal_low", "kcal_high")], [0, 0, 0])
        self.assertEqual([result[k] for k in ("protein", "carbs", "fat", "fibre")], [0, 0, 0, 0])
        self.assertEqual(result["tags"], ["not-food"])
        self.assertEqual((result["status"], result["question"]), ("done", None))
        self.assertEqual(result["analysis"]["items"], [])
        self.assertTrue(result["analysis"]["not_food"])
        self.assertEqual(result["title"], "A keyboard")
        self.assertIn("analysis.not_food: calories, macros, items, tags and question cleared", repairs)

    def test_not_food_tag_alone_triggers_it(self):
        result, _ = self.clamp(dict(good(), tags=["not-food", "fried"]))
        self.assertTrue(result["analysis"]["not_food"])
        self.assertEqual(result["kcal"], 0)

    def test_not_food_drops_a_drink(self):
        raw = drink()
        raw["analysis"]["not_food"] = True
        result, _ = self.clamp(raw, volume_ml=300)
        self.assertIsNone(result["analysis"]["liquid"])
        self.assertNotIn("drink", result["tags"])


class DrinkTest(ClampCase):
    def test_model_volume_kept_as_a_guess(self):
        result, repairs = self.clamp(drink())
        self.assertEqual(result["analysis"]["liquid"], {"ml": 700, "by": "guess", "source": "label"})
        self.assertEqual(result["title"], "Chocolate milk, 700 ml")
        self.assertEqual(result["tags"], ["dairy", "drink"])
        self.assertEqual(repairs, ["tags: added 'drink'"])

    def test_user_volume_scales_every_amount(self):
        result, _ = self.clamp(drink(), volume_ml=350)
        self.assertEqual((result["kcal"], result["kcal_low"], result["kcal_high"]), (224, 210, 240))
        self.assertEqual((result["protein"], result["carbs"], result["fat"]), (11.9, 16.8, 12.6))
        item = result["analysis"]["items"][0]
        self.assertEqual((item["grams"], item["kcal"], item["protein"]), (360, 224, 11.9))
        self.assertEqual(result["analysis"]["liquid"], {"ml": 350, "by": "you", "source": "label"})
        self.assertEqual(result["title"], "Chocolate milk, 350 ml")

    def test_same_volume_is_not_rescaled(self):
        result, repairs = self.clamp(drink(), volume_ml=700)
        self.assertEqual(result["kcal"], 448)
        self.assertEqual(result["analysis"]["liquid"]["by"], "you")
        self.assertFalse(any("scaled" in r for r in repairs))

    def test_factor_200_is_clamped_again(self):
        raw = drink()
        raw["analysis"]["liquid"]["ml"] = 10
        result, repairs = self.clamp(raw, volume_ml=2000)
        self.assertEqual((result["kcal"], result["kcal_low"], result["kcal_high"]), (20000, 20000, 20000))
        self.assertEqual((result["protein"], result["carbs"], result["fat"]), (500, 1500, 500))
        item = result["analysis"]["items"][0]
        self.assertEqual((item["grams"], item["kcal"], item["carbs"]), (5000, 20000, 1000))
        self.assertTrue(any("after scaling" in r for r in repairs))

    def test_out_of_range_user_volume_ignored(self):
        for volume in (9, 2001, 0, -5, True):
            with self.subTest(volume=volume):
                result, _ = self.clamp(drink(), volume_ml=volume)
                self.assertEqual(result["kcal"], 448)
                self.assertEqual(result["analysis"]["liquid"]["by"], "guess")

    def test_small_or_junk_liquid_is_not_a_drink(self):
        for liquid in ({"ml": 5, "source": "label"}, {"ml": "lots"}, "500 ml", 3, None):
            with self.subTest(liquid=liquid):
                raw = drink()
                raw["analysis"]["liquid"] = liquid
                result, _ = self.clamp(raw, volume_ml=300)
                self.assertIsNone(result["analysis"]["liquid"])
                self.assertEqual(result["kcal"], 448)

    def test_unknown_source_becomes_typical(self):
        raw = drink()
        raw["analysis"]["liquid"] = {"ml": "330", "source": "guessed"}
        result, _ = self.clamp(raw)
        self.assertEqual(result["analysis"]["liquid"], {"ml": 330, "by": "guess", "source": "typical"})

    def test_drink_title_rewrite(self):
        self.assertEqual(drink_title("Orange juice (500ml)", 300), "Orange juice, 300 ml")
        self.assertEqual(drink_title("500 ml", 250), "Drink, 250 ml")
        long_title = drink_title("Iced tea " + "z" * 100, 2000)
        self.assertTrue(long_title.endswith(", 2000 ml"))
        self.assertLessEqual(len(long_title), 80)

    def test_long_drink_title_fits_the_schema(self):
        raw = drink()
        raw["title"] = "Milk " + "w" * 200
        self.clamp(raw, volume_ml=2000)


class DefectTest(ClampCase):
    """The defects found in the original worker's clean-up step, one test each."""

    def test_defect_a_wrong_container_types_do_not_raise(self):
        result, _ = self.clamp(reply_body("junk_types"))
        self.assertEqual(result["tags"], [])
        self.assertEqual(result["analysis"]["items"], [])
        self.assertEqual(result["analysis"]["assumptions"], [])
        for items in ({"name": "rice"}, 12, "rice"):
            raw = dict(good(), analysis=dict(good()["analysis"], items=items))
            self.assertEqual(self.clamp(raw)[0]["analysis"]["items"], [])

    def test_defect_b_string_options_are_not_split_into_letters(self):
        result, _ = self.clamp(reply_body("junk_types"))
        self.assertIsNone(result["question"])
        self.assertEqual(result["status"], "done")

    def test_defect_c_string_false_is_not_not_food(self):
        for flag in ("false", "true", 1, None):
            with self.subTest(flag=flag):
                raw = dict(good(), analysis=dict(good()["analysis"], not_food=flag))
                result, _ = self.clamp(raw)
                self.assertFalse(result["analysis"]["not_food"])
                self.assertEqual(result["kcal"], 495)

    def test_defect_d_swapped_range_is_sorted_then_widened(self):
        result, repairs = self.clamp(dict(good(), kcal=500, kcal_low=700, kcal_high=300))
        self.assertEqual((result["kcal_low"], result["kcal_high"]), (300, 700))
        self.assertIn("kcal_low/kcal_high: swapped into order", repairs)
        result, _ = self.clamp(dict(good(), kcal=800, kcal_low=700, kcal_high=300))
        self.assertEqual((result["kcal_low"], result["kcal"], result["kcal_high"]), (300, 800, 800))

    def test_defect_e_scaled_drink_is_clamped_again(self):
        raw = drink()
        raw["analysis"]["liquid"]["ml"] = 10
        result, _ = self.clamp(raw, volume_ml=2000)
        self.assertEqual(result["kcal"], 20000)

    def test_defect_f_not_food_clears_macros_and_items(self):
        result, _ = self.clamp(reply_body("not_food"))
        self.assertEqual(result["protein"] + result["carbs"] + result["fat"] + result["fibre"], 0)
        self.assertEqual(result["analysis"]["items"], [])

    def test_defect_g_comma_thousands_are_read(self):
        result, _ = self.clamp(dict(good(), kcal="4,500", kcal_low="4,000 kcal", kcal_high="5,000"))
        self.assertEqual((result["kcal_low"], result["kcal"], result["kcal_high"]), (4000, 4500, 5000))

    def test_defect_h_liquid_always_present(self):
        result, _ = self.clamp(good())
        self.assertIn("liquid", result["analysis"])
        raw = good()
        del raw["analysis"]
        result, _ = self.clamp(raw)
        self.assertIsNone(result["analysis"]["liquid"])


class RepairsTest(ClampCase):
    def test_unknown_keys_dropped_and_counted(self):
        result, repairs = self.clamp(reply_body("extra_keys"))
        self.assertNotIn("verdict", result)
        self.assertNotIn("secret", result["analysis"])
        self.assertNotIn("debug", result["analysis"]["items"][0])
        self.assertIn("reply: dropped 3 unknown key(s)", repairs)
        self.assertIn("analysis: dropped 1 unknown key(s)", repairs)
        self.assertIn("analysis.items[0]: dropped 1 unknown key(s)", repairs)

    def test_absurd_numbers_clamped_and_listed(self):
        result, repairs = self.clamp(reply_body("absurd_numbers"))
        self.assertEqual((result["kcal_low"], result["kcal"], result["kcal_high"]), (0, 20000, 20000))
        self.assertEqual((result["protein"], result["carbs"], result["fat"], result["fibre"]), (500, 0, 500, 0))
        item = result["analysis"]["items"][0]
        self.assertEqual((item["grams"], item["kcal"], item["protein"]), (5000, 0, 0))
        for path in ("kcal:", "kcal_low:", "kcal_high:", "protein:", "carbs:", "fat:", "fibre:"):
            self.assertTrue(any(r.startswith(path) for r in repairs), path)

    def test_repairs_never_quote_model_text(self):
        token = "QUOTE-ME-7f3a"
        raw = dict(good(), title=token * 20, confidence=token, status=token, tags=[token], kcal_low=token,
                   question={"text": token, "options": [token]}, **{token: token})
        raw["analysis"] = {"items": [{"name": token, token: 1}], "assumptions": [token * 30],
                           "not_food": token, "liquid": {"ml": token, "source": token}}
        _, repairs = self.clamp(raw)
        self.assertTrue(repairs)
        self.assertFalse(any(token in r for r in repairs))


class TotalityTest(ClampCase):
    """Junk anywhere never raises anything but InvalidOutput, which only a bad kcal causes."""

    PATHS = [("title",), ("kcal_low",), ("kcal_high",), ("protein",), ("carbs",), ("fat",), ("fibre",),
             ("confidence",), ("tags",), ("status",), ("question",), ("analysis",),
             ("analysis", "items"), ("analysis", "assumptions"), ("analysis", "not_food"),
             ("analysis", "liquid"), ("analysis", "liquid", "ml"), ("analysis", "liquid", "source")]

    def test_junk_in_every_field(self):
        for path in self.PATHS:
            for junk in JUNK:
                with self.subTest(path=path, junk=repr(junk)[:30]):
                    raw = drink() if "liquid" in path else good()
                    target = raw
                    for key in path[:-1]:
                        target = target[key]
                    target[path[-1]] = junk
                    for volume in (None, 300):
                        self.clamp(raw, volume_ml=volume)
                        self.clamp(raw, answered=True, volume_ml=volume)

    def test_junk_in_every_item_field(self):
        for key in ("name", "grams", "kcal", "protein", "carbs", "fat", "note"):
            for junk in JUNK:
                with self.subTest(key=key, junk=repr(junk)[:30]):
                    raw = good()
                    raw["analysis"]["items"][0][key] = junk
                    self.clamp(raw)

    def test_random_replies(self):
        rng = random.Random(20261217)
        keys = ["title", "kcal_low", "kcal_high", "protein", "carbs", "fat", "fibre", "confidence",
                "tags", "status", "question"]
        for _ in range(500):
            raw = drink() if rng.random() < 0.5 else good()
            for key in rng.sample(keys, rng.randint(1, len(keys))):
                raw[key] = rng.choice(JUNK)
            raw["kcal"] = rng.choice([0, 1, 499.5, 20000, 1e300, "4,500", -7, math.inf])
            self.clamp(raw, answered=rng.random() < 0.5, volume_ml=rng.choice([None, 10, 999, 2000]))


if __name__ == "__main__":
    unittest.main()
