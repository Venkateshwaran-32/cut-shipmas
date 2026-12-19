"""Tests for eval/report.py: Markdown tables and the two hand-written SVG charts."""
import io
import json
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stdout

from eval import metrics, report
from eval.tests.test_metrics import row

SVG = "{http://www.w3.org/2000/svg}"
EM_DASH = "\u2014"
MODELS = ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5", "claude-fable-5-2"]


def make_summary(costs=(0.0008, 0.016, 0.03, 0.06), warning=True, n=30):
    rows = []
    levels = ["high"] * 12 + ["medium"] * 12 + ["low"] * 6
    for m, cost in zip(MODELS, costs):
        for i in range(n):
            truth = 200.0 + 10 * i
            rows.append(row(truth, truth * (1.1 + 0.01 * (i % 7)), confidence=levels[i % len(levels)],
                            plate="p%d" % i, model=m, cost=cost))
    out = metrics.summarise(rows, [200.0 + 10 * i for i in range(n)], MODELS, reference=MODELS[0],
                            train_mean=255.0, resamples=30)
    out["run"] = {"run_id": "t", "created": "2026-12-17T00:00:00Z", "dataset": "n5k", "split": "test",
                  "final": True, "backend": "fake" if warning else "api",
                  "models": [{"id": m, "effort": "medium", "max_tokens": 16000} for m in MODELS],
                  "reference": MODELS[0], "n_plates": n, "n_plates_in_split": n, "limit": None, "repeat": 1,
                  "seed": metrics.SEED, "resamples": 30, "max_usd": None, "spent_usd": 1.0,
                  "pricing": {"as_of": "2026-12-17", "source": "test"}, "git_commit": None,
                  "command": "python -m eval.run", "stopped": None, "n_rows": len(rows)}
    if warning:
        out["run"]["warning"] = "fake backend: test"
    out["paper_reference"] = {"rows": list(metrics.PAPER_ROWS), "mean_baseline": metrics.PAPER_MEAN_BASELINE}
    return json.loads(json.dumps(out))


class MarkdownTest(unittest.TestCase):
    def test_results_table_rows(self):
        md = report.render_markdown(make_summary())
        for model in MODELS:
            self.assertIn("| `%s` |" % model, md)
        self.assertIn("Always predict the train-split mean (baseline)", md)
        self.assertIn("Always predict the mean of these plates (baseline)", md)
        self.assertEqual(md.count("(trained on this dataset)"), 2)
        self.assertIn("| Model | Calorie MAE (kcal) | MAE as % of mean | Truth inside the range | Median range width "
                      "| Cost per meal |", md)
        self.assertIn("**Warning:**", md)
        self.assertNotIn(EM_DASH, md)

    def test_calibration_rows_in_readme_order_with_small_n(self):
        md = report.render_markdown(make_summary())
        block = md.split("`claude-haiku-5-5`\n\n| Confidence")[1]
        lines = [l for l in block.splitlines() if l.startswith("| ")][:3]
        self.assertEqual([l.split(" | ")[0] for l in lines], ["| high", "| medium", "| low"])
        self.assertIn("n below 10", lines[2])
        self.assertIn("(no claim, n below 20)", lines[0])

    def test_formatting(self):
        self.assertEqual(report.fmt_est({"value": 24.44, "lo": 21.6, "hi": 27.51}, suffix="%"), "24.4% (21.6 to 27.5)")
        self.assertEqual(report.fmt_est({"value": None}), "n/a")
        self.assertEqual(report.fmt_usd(0.00078), "US$0.00078")
        self.assertEqual(report._usd_tick(-3), "US$0.001")
        self.assertEqual(report._usd_tick(0), "US$1")

    def test_console_table(self):
        text = report.console_table(make_summary())
        self.assertIn("claude-fable-5-2", text)
        self.assertIn("mean baseline", text)


class ChartTest(unittest.TestCase):
    def parse(self, text):
        return ET.fromstring(text)

    def test_cost_chart(self):
        root = self.parse(report.svg_error_vs_cost(make_summary()))
        dashed = [e for e in root.iter(SVG + "line") if e.get("stroke-dasharray")]
        self.assertEqual(len(dashed), 2)
        texts = [e.text for e in root.iter(SVG + "text")]
        self.assertTrue(any("26.1%" in t for t in texts))
        self.assertTrue(any("18.8%" in t for t in texts))
        self.assertIn("US$0.0001", texts)
        self.assertIn("US$0.1", texts)
        for model in MODELS:
            self.assertIn(model, texts)
        tips = [e.text for e in root.iter(SVG + "title")]
        self.assertTrue(any(t.startswith("claude-opus-5-5:") for t in tips))
        self.assertIn("prefers-color-scheme: dark", root.find(SVG + "style").text)

    def test_log_axis_positions(self):
        svg = report.svg_error_vs_cost(make_summary(costs=(0.001, 0.01, 0.1, 0.1)))
        root = self.parse(svg)
        ticks = {e.text: float(e.get("x")) for e in root.iter(SVG + "text") if (e.text or "").startswith("US$")}
        self.assertAlmostEqual(ticks["US$0.01"] - ticks["US$0.001"], ticks["US$0.1"] - ticks["US$0.01"], delta=0.5)

    def test_missing_cost_is_noted_not_plotted(self):
        summary = make_summary()
        summary["models"]["claude-fable-5-2"]["cost_per_plate"]["mean"]["value"] = None
        root = self.parse(report.svg_error_vs_cost(summary))
        texts = [e.text for e in root.iter(SVG + "text")]
        self.assertTrue(any(t.startswith("Not plotted") and "claude-fable-5-2" in t for t in texts))

    def test_confidence_chart(self):
        root = self.parse(report.svg_error_by_confidence(make_summary()))
        texts = [e.text for e in root.iter(SVG + "text")]
        self.assertEqual(texts.count("n=12"), 2 * 4)
        self.assertEqual(texts.count("n=6, not plotted"), 4)
        lines = list(root.iter(SVG + "polyline"))
        self.assertEqual(len(lines), 4)
        self.assertEqual(len(lines[0].get("points").split()), 2)

    def test_files_written_without_em_dash(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "summary.json"), "w", encoding="utf-8") as fh:
                json.dump(make_summary(warning=False), fh)
            paths = report.write_report(tmp)
            self.assertEqual(sorted(os.path.basename(p) for p in paths),
                             ["chart_confidence.svg", "chart_error_vs_cost.svg", "report.md"])
            for path in paths:
                with open(path, encoding="utf-8") as fh:
                    self.assertNotIn(EM_DASH, fh.read())
            with redirect_stdout(io.StringIO()):
                self.assertEqual(report.main([tmp]), 0)


if __name__ == "__main__":
    unittest.main()
