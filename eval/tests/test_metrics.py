"""Tests for eval/metrics.py: hand-written statistics, cost, raw-output checks, the summary."""
import json
import math
import unittest

from eval import metrics
from eval.tests.fakes import fake_reply_object


def row(truth, kcal, low=None, high=None, confidence="medium", outcome="ok", plate="p", repeat=0, model="m",
        cost=0.001, latency=2.0, raw=None, reason=None, macros=(10.0, 20.0, 5.0), truth_macros=(12.0, 18.0, 6.0),
        label_visible=None, repairs=0):
    ok = outcome == "ok"
    return {
        "plate_id": plate, "model": model, "repeat": repeat, "outcome": outcome, "raw_problem": raw,
        "invalid_reason": reason, "kcal": kcal if ok else None,
        "kcal_low": (kcal * 0.8 if low is None else low) if ok else None,
        "kcal_high": (kcal * 1.2 if high is None else high) if ok else None,
        "protein": macros[0] if ok else None, "carbs": macros[1] if ok else None, "fat": macros[2] if ok else None,
        "confidence": confidence if ok else None, "cost_usd": cost, "latency_s": latency, "prompt_cache_hit": False,
        "repairs": repairs, "prompt_version": "v1" if ok else None, "label_visible": label_visible,
        "truth": {"kcal": truth, "protein": truth_macros[0], "carbs": truth_macros[1], "fat": truth_macros[2]},
    }


class StatisticsTest(unittest.TestCase):
    def test_percentile_and_median(self):
        self.assertEqual(metrics.median([3, 1, 2]), 2)
        self.assertEqual(metrics.median([1, 2, 3, 4]), 2.5)
        self.assertAlmostEqual(metrics.percentile([0, 10], 95), 9.5)
        self.assertIsNone(metrics.percentile([], 50))

    def test_wilson_known_values(self):
        lo, hi = metrics.wilson(8, 10)
        self.assertAlmostEqual(lo, 0.4902, places=3)
        self.assertAlmostEqual(hi, 0.9433, places=3)
        lo, hi = metrics.wilson(0, 10)
        self.assertAlmostEqual(lo, 0.0, places=9)
        self.assertAlmostEqual(hi, 0.2775, places=3)
        self.assertEqual(metrics.wilson(0, 0), (None, None))

    def test_spearman(self):
        self.assertAlmostEqual(metrics.spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0)
        self.assertAlmostEqual(metrics.spearman([1, 2, 3, 4], [4, 3, 2, 1]), -1.0)
        self.assertEqual(metrics.ranks([10, 20, 20, 30]), [1.0, 2.5, 2.5, 4.0])
        self.assertAlmostEqual(metrics.spearman([0, 0, 1, 2], [5, 6, 2, 1]), -0.9486833, places=6)
        self.assertIsNone(metrics.spearman([1, 1, 1], [1, 2, 3]))

    def test_bootstrap_is_seeded_and_brackets_the_value(self):
        values = [float(v) for v in range(1, 41)]

        def stat(idx):
            return sum(values[i] for i in idx) / len(idx)

        a = metrics.bootstrap(len(values), {"mean": stat}, resamples=500)["mean"]
        b = metrics.bootstrap(len(values), {"mean": stat}, resamples=500)["mean"]
        self.assertEqual(a, b)
        self.assertLess(a["lo"], a["value"])
        self.assertGreater(a["hi"], a["value"])
        self.assertEqual(a["value"], 20.5)
        self.assertNotEqual(metrics.bootstrap(40, {"mean": stat}, resamples=500, seed=1)["mean"]["lo"], a["lo"])

    def test_bootstrap_small_n(self):
        out = metrics.bootstrap(1, {"x": lambda idx: 5.0}, resamples=50)["x"]
        self.assertEqual((out["value"], out["lo"], out["hi"], out["n"]), (5.0, None, None, 1))
        self.assertIsNone(metrics.bootstrap(0, {"x": lambda idx: 1.0})["x"]["value"])


class CostTest(unittest.TestCase):
    price = {"input": 2.0, "output": 10.0, "cache_read": 0.1, "cache_write_5m": 2.5}

    def test_formula(self):
        usage = {"input_tokens": 1000, "output_tokens": 500, "cache_creation_input_tokens": 200,
                 "cache_read_input_tokens": 400}
        expected = (1000 * 2.0 + 500 * 10.0 + 200 * 2.5 + 400 * 0.1) / 1e6
        self.assertAlmostEqual(metrics.cost_usd(usage, self.price), expected)

    def test_missing_price_or_usage(self):
        price = dict(self.price, cache_read=None)
        self.assertIsNone(metrics.cost_usd({"input_tokens": 1, "cache_read_input_tokens": 5}, price))
        self.assertAlmostEqual(metrics.cost_usd({"input_tokens": 1000, "cache_read_input_tokens": 0}, price), 0.002)
        self.assertIsNone(metrics.cost_usd(None, self.price))
        self.assertIsNone(metrics.cost_usd({"input_tokens": 1}, None))

    def test_long_context_tier(self):
        price = {"input": 0.1, "output": 0.5, "long_context": {"above_input_tokens": 100, "input": 0.5, "output": 2.5}}
        self.assertAlmostEqual(metrics.cost_usd({"input_tokens": 100, "output_tokens": 10}, price), (10 + 5) / 1e6)
        self.assertAlmostEqual(metrics.cost_usd({"input_tokens": 101, "output_tokens": 10}, price), (50.5 + 25) / 1e6)

    def test_call_ceiling(self):
        self.assertAlmostEqual(metrics.call_ceiling_usd(self.price, 8000, 16000), (16000 + 160000) / 1e6)
        self.assertIsNone(metrics.call_ceiling_usd({"input": None, "output": 1}, 1, 1))

    def test_pricing_file_is_complete_for_listed_models(self):
        import os
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "pricing.json"), encoding="utf-8") as fh:
            pricing = json.load(fh)
        with open(os.path.join(here, "models.json"), encoding="utf-8") as fh:
            models = json.load(fh)
        for model in models["models"]:
            price = pricing["models"][model]
            self.assertIsNotNone(price["input"])
            self.assertIsNotNone(price["output"])
            for key, value in price.items():
                if value is None:
                    self.assertIn(key, price["unverified"])


class RawProblemTest(unittest.TestCase):
    def good(self):
        return fake_reply_object(12345)

    def test_clean_reply(self):
        self.assertIsNone(metrics.raw_problem(json.dumps(self.good()), "end_turn"))

    def test_categories(self):
        good = json.dumps(self.good())
        self.assertEqual(metrics.raw_problem(good, "refusal"), "refusal")
        self.assertEqual(metrics.raw_problem(good[:40], "max_tokens"), "truncated")
        self.assertEqual(metrics.raw_problem("", "tool_use"), "tool_call")
        self.assertEqual(metrics.raw_problem("```json\n%s\n```" % good, "end_turn"), "wrapped_json")
        self.assertEqual(metrics.raw_problem("about 500 kcal", "end_turn"), "unparseable")
        self.assertEqual(metrics.raw_problem("{not json}", "end_turn"), "unparseable")

    def test_schema_and_consistency(self):
        for mutate in (lambda o: o.pop("fibre"), lambda o: o.update(extra=1), lambda o: o.update(kcal="450"),
                       lambda o: o.update(kcal=-5), lambda o: o.update(kcal=True), lambda o: o.update(confidence="sure"),
                       lambda o: o.update(question={"text": "?", "options": ["a"]}),
                       lambda o: o["analysis"].update(not_food="false"),
                       lambda o: o["analysis"]["items"].append({"name": "x", "colour": "red"})):
            obj = self.good()
            mutate(obj)
            self.assertEqual(metrics.raw_problem(json.dumps(obj), "end_turn"), "schema", obj)
        swapped = self.good()
        swapped["kcal_low"], swapped["kcal_high"] = swapped["kcal_high"], swapped["kcal_low"]
        self.assertEqual(metrics.raw_problem(json.dumps(swapped), "end_turn"), "inconsistent")
        asks = self.good()
        asks["status"] = "needs_info"
        self.assertEqual(metrics.raw_problem(json.dumps(asks), "end_turn"), "inconsistent")
        asks["question"] = {"text": "Rice under the curry?", "options": ["yes", "no"]}
        self.assertIsNone(metrics.raw_problem(json.dumps(asks), "end_turn"))


class SummaryTest(unittest.TestCase):
    def test_headline_definitions(self):
        rows = [row(100, 150, plate="a"), row(300, 240, plate="b"), row(40, 50, plate="c")]
        acc = metrics.accuracy(rows, resamples=200)
        self.assertAlmostEqual(acc["calorie_mae"]["value"], (50 + 60 + 10) / 3.0)
        self.assertAlmostEqual(acc["calorie_error_pct"]["value"], 100 * ((50 + 60 + 10) / 3.0) / (440 / 3.0))
        self.assertAlmostEqual(acc["bias"]["value"], (50 - 60 + 10) / 3.0)
        self.assertAlmostEqual(acc["per_plate_pct_median"]["value"], (50.0 + 20.0) / 2)
        self.assertEqual(acc["per_plate_pct_median"]["n"], 2)
        self.assertAlmostEqual(acc["range_width_kcal"]["value"], 0.4 * 150)
        self.assertAlmostEqual(acc["range_width_rel"]["value"], 0.4)
        self.assertAlmostEqual(acc["macros"]["protein"]["mae"]["value"], 2.0)
        self.assertAlmostEqual(acc["macros"]["fat"]["error_pct"]["value"], 100 * 1.0 / 6.0)

    def test_coverage_and_misses(self):
        rows = [row(100, 100), row(100, 50, low=40, high=60), row(100, 200, low=150, high=250), row(100, 90)]
        acc = metrics.accuracy(rows, resamples=50)
        self.assertEqual(acc["coverage"]["value"], 50.0)
        self.assertEqual((acc["misses"]["above"]["n"], acc["misses"]["below"]["n"]), (1, 1))
        lo, hi = metrics.wilson(2, 4)
        self.assertAlmostEqual(acc["coverage"]["lo"], 100 * lo)
        self.assertAlmostEqual(acc["coverage"]["hi"], 100 * hi)

    def test_calibration_buckets(self):
        rows = [row(100, 100 + i, confidence="high", plate="h%d" % i) for i in range(12)]
        rows += [row(100, 160, confidence="low", plate="l%d" % i) for i in range(4)]
        cal = metrics.by_confidence(rows, resamples=50)
        self.assertEqual(cal["low"], {"n": 4, "claim_ok": False, "calorie_mae": None, "calorie_error_pct": None,
                                      "coverage": None, "range_width_rel": None})
        self.assertEqual(cal["high"]["n"], 12)
        self.assertFalse(cal["high"]["claim_ok"])
        self.assertAlmostEqual(cal["high"]["calorie_mae"]["value"], 5.5)
        self.assertEqual(cal["medium"]["n"], 0)

    def test_spearman_in_summary_rewards_calibration(self):
        rows = [row(100, 100 + 40 * k, confidence=c, plate="%s%d" % (c, k))
                for k, c in enumerate(["high", "high", "medium", "medium", "low", "low"])]
        acc = metrics.accuracy(rows, resamples=50)
        self.assertLess(acc["spearman_confidence_vs_abs_error"]["value"], -0.8)

    def test_validity_and_cost_blocks(self):
        rows = [row(100, 100, plate="a"), row(100, 120, plate="b", raw="wrapped_json", repairs=1),
                row(100, None, outcome="invalid", plate="c", raw="unparseable", reason="invalid_output", cost=0.004),
                row(100, None, outcome="api_error", plate="d", cost=None, latency=None, reason="BackendTimeout")]
        summary = metrics.model_summary(rows, resamples=50)
        self.assertEqual((summary["n_plates"], summary["n_valid"], summary["n_responded"]), (4, 2, 3))
        self.assertAlmostEqual(summary["invalid_raw"]["value"], 200 / 3.0)
        self.assertEqual(summary["invalid_raw"]["by_reason"], {"unparseable": 1, "wrapped_json": 1})
        self.assertAlmostEqual(summary["invalid_after_clamp"]["value"], 100 / 3.0)
        self.assertEqual(summary["repaired"]["k"], 1)
        self.assertEqual(summary["n_api_error"], 1)
        self.assertAlmostEqual(summary["cost_per_plate"]["mean"]["value"], 0.002)
        self.assertAlmostEqual(summary["cost_per_plate"]["total_usd"], 0.006)
        self.assertAlmostEqual(summary["cost_per_plate"]["per_100_plates"], 0.2)
        self.assertEqual(summary["latency_s"]["n"], 3)

    def test_baselines(self):
        truths = [100.0, 200.0, 300.0]
        base = metrics.baselines(truths, train_mean=250.0, resamples=100)
        self.assertAlmostEqual(base["train_mean"]["calorie_mae"]["value"], (150 + 50 + 50) / 3.0)
        self.assertAlmostEqual(base["same_plates"]["calorie_mae"]["value"], 200 / 3.0)
        self.assertAlmostEqual(base["same_plates"]["calorie_error_pct"]["value"], 100 * (200 / 3.0) / 200)
        self.assertEqual(base["paper_mean_baseline"]["error_pct"], 60.2)
        self.assertNotIn("train_mean", metrics.baselines(truths, None, resamples=10))

    def test_paired_difference(self):
        a = [row(100, 110, plate="a", model="x"), row(200, 220, plate="b", model="x"), row(100, 100, plate="c", model="x")]
        r = [row(100, 130, plate="a", model="r"), row(200, 260, plate="b", model="r"),
             row(100, None, outcome="invalid", plate="c", model="r")]
        diff = metrics.paired(a, r, resamples=100)
        self.assertEqual(diff["calorie_mae_diff"]["n"], 2)
        self.assertAlmostEqual(diff["calorie_mae_diff"]["value"], -30.0)
        self.assertAlmostEqual(diff["calorie_error_pct_diff"]["value"], 100 * -60 / 300.0)

    def test_repeatability(self):
        rows = [row(100, k, plate="a", repeat=i) for i, k in enumerate((100, 110, 120))]
        rows += [row(100, 90, plate="b", repeat=0), row(100, 90, plate="b", repeat=1),
                 row(100, None, outcome="invalid", plate="b", repeat=2)]
        rep = metrics.repeatability(rows)
        self.assertEqual((rep["n_plates"], rep["repeats"]), (2, 3))
        self.assertAlmostEqual(rep["median_sd_kcal"], 5.0)
        self.assertIsNone(metrics.repeatability([row(100, 100)]))

    def test_summarise_shape(self):
        rows = [row(100 + i, 110 + i, plate="p%d" % i, model=m) for i in range(5) for m in ("x", "y")]
        rows += [row(100, 100, plate="p0", model="x", repeat=1, label_visible=True)]
        out = metrics.summarise(rows, [100.0 + i for i in range(5)], ["x", "y"], reference="x",
                                train_mean=150.0, resamples=20, split_label_visible=True)
        self.assertEqual(set(out), {"models", "baselines", "paired_vs_reference", "reference"})
        self.assertEqual(list(out["paired_vs_reference"]), ["y"])
        self.assertEqual(out["models"]["x"]["n_plates"], 5)
        self.assertEqual(out["models"]["x"]["repeatability"]["n_plates"], 1)
        self.assertIn("visible", out["models"]["x"]["by_label_visible"])
        for key in ("calorie_mae", "calorie_error_pct", "coverage", "range_width_kcal"):
            self.assertTrue({"value", "lo", "hi", "n"} <= set(out["models"]["y"][key]), key)
        json.dumps(out)

    def test_empty_run_does_not_crash(self):
        out = metrics.summarise([], [100.0], ["x"], reference="x", resamples=10)
        self.assertEqual(out["models"]["x"]["n_plates"], 0)
        self.assertIsNone(out["models"]["x"]["calorie_mae"]["value"])
        self.assertTrue(math.isfinite(out["baselines"]["same_plates"]["calorie_mae"]["value"]))


if __name__ == "__main__":
    unittest.main()
