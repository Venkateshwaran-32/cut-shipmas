"""Tests for eval/run.py with the fake core and fake backends; one join test uses the real core if present."""
import importlib
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

from eval import datasets, run
from eval.tests.fakes import FakeBackend, fake_core


def core_available():
    try:
        importlib.import_module("calorie_range.analyse")
        importlib.import_module("calorie_range.backends")
    except Exception:
        return False
    return True


class Counting:
    """Backend factory that builds scripted FakeBackends and keeps them for inspection."""

    def __init__(self, script=(), backend_cls=FakeBackend):
        self.script = list(script)
        self.backend_cls = backend_cls
        self.backends = []

    def __call__(self, model):
        backend = self.backend_cls(model, script=self.script)
        self.backends.append(backend)
        return backend

    @property
    def calls(self):
        return sum(len(b.requests) for b in self.backends)


class RunTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cache = os.path.join(self.tmp.name, "cache")
        self.results = os.path.join(self.tmp.name, "results")

    def run_cli(self, *argv, core=None, factory=None, run_id="r1"):
        argv = list(argv) + ["--cache-dir", self.cache, "--results-dir", self.results, "--run-id", run_id,
                             "--resamples", "50"]
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = run.main(argv, core=core or fake_core(), backend_factory=factory)
        return code, out.getvalue(), err.getvalue()

    def summary(self, run_id="r1"):
        with open(os.path.join(self.results, run_id, "summary.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def rows(self, run_id="r1"):
        with open(os.path.join(self.results, run_id, "per_plate.jsonl"), encoding="utf-8") as fh:
            return [json.loads(line) for line in fh]


class GuardTest(RunTestCase):
    def test_test_split_needs_final(self):
        code, _, err = self.run_cli("--dataset", "fixture", "--split", "test")
        self.assertEqual(code, 2)
        self.assertIn("--final", err)
        self.assertFalse(os.path.exists(self.results))

    def test_real_backend_needs_max_usd(self):
        code, _, err = self.run_cli("--dataset", "fixture", "--backend", "api", factory=Counting())
        self.assertEqual(code, 2)
        self.assertIn("--max-usd", err)
        code, _, _ = self.run_cli("--dataset", "fixture", "--backend", "anthropic", "--max-usd", "0", factory=Counting())
        self.assertEqual(code, 2)

    def test_unpriced_model_refused_on_real_backend(self):
        code, _, err = self.run_cli("--dataset", "fixture", "--backend", "api", "--max-usd", "5",
                                    "--models", "some-unknown-model", factory=Counting())
        self.assertEqual(code, 2)
        self.assertIn("no input/output price", err)

    def test_bad_reference_and_limits(self):
        self.assertEqual(self.run_cli("--dataset", "fixture", "--reference", "x")[0], 2)
        self.assertEqual(self.run_cli("--dataset", "fixture", "--repeat", "0")[0], 2)

    def test_missing_dataset_files_refused(self):
        code, _, err = self.run_cli("--dataset", "n5k", "--data-dir", os.path.join(self.tmp.name, "none"))
        self.assertEqual(code, 2)
        self.assertIn("fetch_n5k", err)


class PipelineTest(RunTestCase):
    def test_fixture_test_split_end_to_end(self):
        factory = Counting()
        code, out, _ = self.run_cli("--dataset", "fixture", "--split", "test", "--final",
                                    "--models", "claude-haiku-5-5,claude-sonnet-5-5", factory=factory)
        self.assertEqual(code, 0)
        summary = self.summary()
        self.assertEqual(summary["run"]["n_plates"], 4)
        self.assertIn("warning", summary["run"])
        self.assertEqual(summary["run"]["models"][0], {"id": "claude-haiku-5-5", "effort": "medium", "max_tokens": 16000})
        self.assertNotIn(self.tmp.name, summary["run"]["command"])
        self.assertNotIn("--cache-dir", summary["run"]["command"])
        self.assertEqual(summary["models"]["claude-haiku-5-5"]["n_valid"], 4)
        self.assertIn("claude-sonnet-5-5", summary["paired_vs_reference"])
        self.assertIn("train_mean", summary["baselines"])
        self.assertEqual(len(summary["paper_reference"]["rows"]), 2)
        self.assertAlmostEqual(summary["models"]["claude-haiku-5-5"]["cost_per_plate"]["mean"]["value"],
                               (1800 * 0.10 + 1200 * 0.50) / 1e6)
        self.assertEqual(len(self.rows()), 8)
        for name in ("report.md", "chart_error_vs_cost.svg", "chart_confidence.svg"):
            self.assertTrue(os.path.exists(os.path.join(self.results, "r1", name)))
        with open(os.path.join(self.results, run.TEST_LOG), encoding="utf-8") as fh:
            log = [json.loads(line) for line in fh]
        self.assertEqual([entry["run_id"] for entry in log], ["r1"])
        self.assertIn("claude-haiku-5-5", out)

    def test_model_never_sees_ids_or_file_names(self):
        factory = Counting()
        self.run_cli("--dataset", "fixture", "--models", "claude-haiku-5-5", factory=factory)
        self.assertEqual(factory.calls, 3)
        for req in factory.backends[0].requests:
            text = req.system + req.user
            for leak in ("dish_", "rgb.png", "fixtures", datasets.REPO_ROOT):
                self.assertNotIn(leak, text)

    def test_cache_resume_makes_no_new_calls(self):
        first = Counting()
        self.run_cli("--dataset", "fixture", "--models", "claude-haiku-5-5", factory=first)
        second = Counting()
        self.run_cli("--dataset", "fixture", "--models", "claude-haiku-5-5", factory=second, run_id="r2")
        self.assertEqual((first.calls, second.calls), (3, 0))
        a, b = self.summary("r1"), self.summary("r2")
        self.assertEqual(a["models"], b["models"])
        self.assertTrue(all(r["eval_cache_hit"] for r in self.rows("r2")))
        leftovers = [f for _, _, files in os.walk(self.cache) for f in files if f.startswith(".tmp-")]
        self.assertEqual(leftovers, [])

    def test_repeats_get_their_own_cache_keys(self):
        factory = Counting()
        self.run_cli("--dataset", "fixture", "--models", "claude-haiku-5-5", "--repeat", "2", factory=factory)
        self.assertEqual(factory.calls, 6)
        rep = self.summary()["models"]["claude-haiku-5-5"]["repeatability"]
        self.assertEqual((rep["n_plates"], rep["repeats"], rep["median_sd_kcal"]), (3, 2, 0.0))

    def test_invalid_outputs_cached_api_errors_retried(self):
        factory = Counting(["garbage", "timeout", "refusal"])
        code, _, _ = self.run_cli("--dataset", "fixture", "--models", "claude-haiku-5-5", factory=factory)
        self.assertEqual(code, 0)
        rows = self.rows()
        self.assertEqual([r["outcome"] for r in rows], ["invalid", "api_error", "invalid"])
        self.assertEqual([r["raw_problem"] for r in rows], ["unparseable", None, "refusal"])
        self.assertEqual(rows[2]["invalid_reason"], "refusal")
        self.assertEqual(rows[1]["invalid_reason"], "BackendTimeout")
        model = self.summary()["models"]["claude-haiku-5-5"]
        self.assertEqual((model["n_api_error"], model["invalid_raw"]["n"], model["invalid_after_clamp"]["k"]), (1, 2, 2))

        retry = Counting()
        self.run_cli("--dataset", "fixture", "--models", "claude-haiku-5-5", factory=retry, run_id="r2")
        self.assertEqual(retry.calls, 1)
        self.assertEqual([r["outcome"] for r in self.rows("r2")], ["invalid", "ok", "invalid"])

    def test_fenced_reply_counts_raw_invalid_but_scores(self):
        factory = Counting(["fenced", "swapped"])
        self.run_cli("--dataset", "fixture", "--models", "claude-haiku-5-5", factory=factory)
        rows = self.rows()
        self.assertEqual([r["outcome"] for r in rows], ["ok", "ok", "ok"])
        self.assertEqual([r["raw_problem"] for r in rows], ["wrapped_json", "inconsistent", None])
        self.assertEqual(rows[1]["repairs"], 1)

    def test_bug_in_analyse_fails_loudly(self):
        core = fake_core()

        def broken(*args, **kwargs):
            raise TypeError("bug")

        core.analyse = broken
        with self.assertRaises(TypeError):
            self.run_cli("--dataset", "fixture", core=core)

    def test_own_meals_dataset(self):
        own = datasets.FIXTURE_OWN_DIR
        code, _, _ = self.run_cli("--dataset", "own", "--split", "test", "--final", "--own-dir", own,
                                  "--models", "claude-haiku-5-5")
        self.assertEqual(code, 0)
        summary = self.summary()
        self.assertNotIn("paper_reference", summary)
        self.assertNotIn("train_mean", summary["baselines"])
        self.assertIn("by_label_visible", summary["models"]["claude-haiku-5-5"])
        self.assertNotIn(own, json.dumps(summary))
        self.assertNotIn("own-001", json.dumps(summary))

    def test_own_meals_missing_folder(self):
        code, _, err = self.run_cli("--dataset", "own", "--own-dir", os.path.join(self.tmp.name, "nothing"))
        self.assertEqual(code, 2)
        self.assertIn("no plates", err)


class BigOutput(FakeBackend):
    """A fake that reports a large output, to make the cost checks bite."""

    def complete(self, req):
        reply = super().complete(req)
        reply.usage["output_tokens"] = 15000
        return reply


class SpendTest(RunTestCase):
    def test_ceiling_stops_before_the_cap(self):
        factory = Counting()
        code, _, err = self.run_cli("--dataset", "fixture", "--split", "test", "--final", "--backend", "module:Fake",
                                    "--max-usd", "0.8", "--models", "claude-fable-5-2", factory=factory)
        self.assertEqual(code, 3)
        self.assertEqual(factory.calls, 2)
        summary = self.summary()
        self.assertIn("cap US$0.80", summary["run"]["stopped"])
        self.assertLessEqual(summary["run"]["spent_usd"], 0.8)
        self.assertNotIn("warning", summary["run"])
        self.assertIn("stopped", err)

    def test_projection_after_first_plates_stops_the_run(self):
        factory = Counting(backend_cls=BigOutput)
        old = run.PROJECTION_AFTER
        run.PROJECTION_AFTER = 2
        self.addCleanup(setattr, run, "PROJECTION_AFTER", old)
        code, out, _ = self.run_cli("--dataset", "fixture", "--split", "test", "--final", "--backend", "api",
                                    "--max-usd", "0.02", "--models", "claude-haiku-5-5", factory=factory)
        self.assertEqual(code, 3)
        self.assertEqual(factory.calls, 2)
        self.assertIn("after 2 plates", out)
        self.assertIn("projected", self.summary()["run"]["stopped"])

    def test_limit_prints_cost_per_plate_and_projection(self):
        code, out, _ = self.run_cli("--dataset", "fixture", "--split", "test", "--final", "--backend", "api",
                                    "--max-usd", "5", "--models", "claude-haiku-5-5", "--limit", "2", factory=Counting())
        self.assertEqual(code, 0)
        self.assertEqual(self.summary()["run"]["n_plates"], 2)
        self.assertIn("full split projection (4 plates x 1 repeat(s))", out)
        self.assertIn("measured US$0.00078 per plate", out)

    def test_cached_replies_count_toward_the_cap(self):
        self.run_cli("--dataset", "fixture", "--backend", "api", "--max-usd", "5", "--models", "claude-fable-5-2",
                     factory=Counting())
        again = Counting()
        code, _, _ = self.run_cli("--dataset", "fixture", "--backend", "api", "--max-usd", "5",
                                  "--models", "claude-fable-5-2", factory=again, run_id="r2")
        self.assertEqual((code, again.calls), (0, 0))
        self.assertAlmostEqual(self.summary("r2")["run"]["spent_usd"], 3 * (1800 * 8 + 1200 * 40) / 1e6)


class HelperTest(unittest.TestCase):
    def test_error_kind_matches_by_class_name(self):
        class InvalidOutput(Exception):
            pass

        class Sub(InvalidOutput):
            pass

        self.assertEqual(run.error_kind(Sub("x")), "InvalidOutput")
        self.assertIsNone(run.error_kind(ValueError("x")))

    def test_public_command_drops_local_folders(self):
        cmd = run.public_command(["--dataset", "own", "--own-dir", "/private/x", "--cache-dir=/c", "--final"])
        self.assertEqual(cmd, "python -m eval.run --dataset own --final")

    def test_cache_key_changes_with_inputs(self):
        from eval.tests.fakes import Image, ModelRequest
        req = ModelRequest("sys", "user", (Image("image/png", "AAAA"),), {"a": 1})
        ident = {"backend": "fake", "model": "m", "effort": "medium", "max_tokens": 10}
        base = run.cache_key(req, ident, 0)
        self.assertNotEqual(base, run.cache_key(req, ident, 1))
        self.assertNotEqual(base, run.cache_key(req, dict(ident, effort="high"), 0))
        self.assertNotEqual(base, run.cache_key(ModelRequest("sys2", "user", req.images, req.schema), ident, 0))
        self.assertNotEqual(base, run.cache_key(ModelRequest("sys", "user", req.images, {"a": 2}), ident, 0))
        self.assertNotEqual(base, run.cache_key(ModelRequest("sys", "user", (Image("image/png", "AAAB"),), req.schema), ident, 0))
        self.assertEqual(base, run.cache_key(ModelRequest("sys", "user", req.images, {"a": 1}), dict(ident), 0))


@unittest.skipUnless(core_available(), "core package (src/calorie_range) not importable")
class JoinTest(RunTestCase):
    """The join: fixture plates through the real core analyse() with the fake backend."""

    def test_fixture_through_real_analyse(self):
        out, err = io.StringIO(), io.StringIO()
        argv = ["--dataset", "fixture", "--backend", "fake", "--models", "claude-haiku-5-5",
                "--cache-dir", self.cache, "--results-dir", self.results, "--run-id", "join", "--resamples", "50"]
        with redirect_stdout(out), redirect_stderr(err):
            code = run.main(argv)
        self.assertEqual(code, 0, err.getvalue())
        summary = self.summary("join")
        model = summary["models"]["claude-haiku-5-5"]
        self.assertEqual(model["n_valid"], model["n_plates"], self.rows("join"))
        self.assertEqual(model["invalid_raw"]["k"], 0)
        self.assertTrue(model["prompt_versions"])


if __name__ == "__main__":
    unittest.main()
