"""Report: summary.json -> report.md plus two hand-written SVG charts. Stdlib only.

    python -m eval.report eval/results/<run>

Writes ``report.md`` (tables shaped like the README's Results section),
``chart_error_vs_cost.svg`` (error % vs cost per meal on a log axis, dashed lines at
the paper's 26.1% and 18.8%) and ``chart_confidence.svg`` (error % by confidence
level, one line per model, n at each point) into the run folder.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from typing import Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape

from eval import metrics

CHART_COST = "chart_error_vs_cost.svg"
CHART_CONFIDENCE = "chart_confidence.svg"
REPORT_MD = "report.md"
PAPER_LINES = ((26.1, "Paper, image only: 26.1%"), (18.8, "Paper, image + depth: 18.8%"))
SHAPES = ("circle", "square", "triangle", "diamond")
CONFIDENCE_ORDER = ("high", "medium", "low")
N_SERIES_COLOURS = 4
FONT = "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"

# Light and dark tokens. Series 1 to 3 are the validated categorical slots; the
# fourth is a neutral ink, separated by marker shape and a direct label.
SVG_STYLE = """
.bg{fill:#ffffff}.t1{fill:#191919}.t2{fill:#666666}.grid{stroke:#ececec}.axis{stroke:#9c9c9c}.ref{stroke:#666666}
.s1{fill:#257de0;stroke:#257de0}.s2{fill:#f47230;stroke:#f47230}.s3{fill:#00b894;stroke:#00b894}.s4{fill:#666666;stroke:#666666}
.ring{stroke:#ffffff}
@media (prefers-color-scheme: dark){
.bg{fill:#191919}.t1{fill:#efefef}.t2{fill:#9c9c9c}.grid{stroke:#2c2c2c}.axis{stroke:#666666}.ref{stroke:#9c9c9c}
.s1{fill:#338ced;stroke:#338ced}.s2{fill:#e76624;stroke:#e76624}.s3{fill:#00a888;stroke:#00a888}.s4{fill:#9c9c9c;stroke:#9c9c9c}
.ring{stroke:#191919}
}
"""


# --- Formatting -----------------------------------------------------------------


def _num(value: Optional[float], digits: int = 1) -> str:
    return "n/a" if value is None else "%.*f" % (digits, value)


def fmt_est(est: Optional[dict], digits: int = 1, suffix: str = "") -> str:
    """'24.4% (21.6 to 27.5)' from {value, lo, hi}; 'n/a' when there is no value."""
    if not est or est.get("value") is None:
        return "n/a"
    text = "%s%s" % (_num(est["value"], digits), suffix)
    if est.get("lo") is not None and est.get("hi") is not None:
        text += " (%s to %s)" % (_num(est["lo"], digits), _num(est["hi"], digits))
    return text


def fmt_usd(value: Optional[float]) -> str:
    """US$ with four significant digits."""
    return "n/a" if value is None else "US$%.4g" % value


def _model_ids(summary: dict) -> List[str]:
    return [m["id"] for m in summary["run"]["models"]]


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def _width(model: dict) -> str:
    kcal, rel = model["range_width_kcal"].get("value"), model["range_width_rel"].get("value")
    if kcal is None:
        return "n/a"
    return "%s kcal (%s x estimate)" % (_num(kcal, 0), _num(rel, 2))


# --- Markdown -------------------------------------------------------------------


def results_table(summary: dict) -> str:
    """The README-shaped table: models, mean baselines, paper rows."""
    header = ("Model", "Calorie MAE (kcal)", "MAE as % of mean", "Truth inside the range",
              "Median range width", "Cost per meal", "Valid / n")
    rows = []
    for mid in _model_ids(summary):
        m = summary["models"][mid]
        rows.append(("`%s`" % mid, fmt_est(m["calorie_mae"]), fmt_est(m["calorie_error_pct"], suffix="%"),
                     fmt_est(m["coverage"], suffix="%"), _width(m), fmt_usd(m["cost_per_plate"]["mean"]["value"]),
                     "%d / %d" % (m["n_valid"], m["n_plates"])))
    base = summary["baselines"]
    named = (("train_mean", "Always predict the train-split mean (baseline)"),
             ("same_plates", "Always predict the mean of these plates (baseline)"))
    for key, label in named:
        if key in base:
            rows.append((label, fmt_est(base[key]["calorie_mae"]), fmt_est(base[key]["calorie_error_pct"], suffix="%"),
                         "n/a", "n/a", "n/a", str(base[key]["calorie_mae"]["n"])))
    for paper in summary.get("paper_reference", {}).get("rows", []):
        rows.append((paper["name"], _num(paper["mae_kcal"]), "%s%%" % _num(paper["error_pct"]),
                     "n/a", "n/a", "n/a", "paper's test set"))
    return _table(header, rows)


def secondary_table(summary: dict) -> str:
    """Per-plate %, bias, miss direction, confidence correlation, macros."""
    header = ("Model", "Median per-plate error, plates of 50 kcal or more", "Bias (kcal)", "Misses above / below",
              "Spearman, confidence vs abs error", "Protein / carbs / fat MAE (g)")
    rows = []
    for mid in _model_ids(summary):
        m = summary["models"][mid]
        misses = m["misses"]
        macros = " / ".join(_num(m["macros"][k]["mae"]["value"]) for k in metrics.MACROS)
        rows.append(("`%s`" % mid, fmt_est(m["per_plate_pct_median"], suffix="%"), fmt_est(m["bias"]),
                     "%d / %d" % (misses["above"]["n"], misses["below"]["n"]),
                     fmt_est(m["spearman_confidence_vs_abs_error"], digits=2), macros))
    return _table(header, rows)


def bucket_table(buckets: Dict[str, dict], first_column: str, order: Sequence[str]) -> str:
    """Rows of subgroup metrics in ``order``; buckets below the minimum show n only."""
    rows = []
    for name in order:
        b = buckets[name]
        if b["calorie_error_pct"] is None:
            rows.append((name, str(b["n"]), "n below %d" % metrics.MIN_BUCKET_N, "n below %d" % metrics.MIN_BUCKET_N))
            continue
        note = "" if b["claim_ok"] else " (no claim, n below %d)" % metrics.CLAIM_N
        rows.append((name, str(b["n"]) + note, fmt_est(b["calorie_error_pct"], suffix="%"),
                     fmt_est(b["coverage"], suffix="%")))
    return _table((first_column, "Meals", "MAE as % of mean", "Truth inside the range"), rows)


def validity_table(summary: dict) -> str:
    """Invalid outputs before and after the clamp, with reasons."""
    rows = []
    for mid in _model_ids(summary):
        m = summary["models"][mid]
        reasons = ", ".join("%s %d" % kv for kv in m["invalid_raw"]["by_reason"].items()) or "none"
        rows.append(("`%s`" % mid, fmt_est(m["invalid_raw"], suffix="%"), fmt_est(m["invalid_after_clamp"], suffix="%"),
                     reasons, str(m["n_api_error"])))
    return _table(("Model", "Invalid raw output (before clamp)", "No usable result (after clamp)",
                   "Raw reasons", "API errors (not scored)"), rows)


def cost_table(summary: dict) -> str:
    """Cost per meal and latency."""
    rows = []
    for mid in _model_ids(summary):
        m = summary["models"][mid]
        cost, lat = m["cost_per_plate"], m["latency_s"]
        rows.append(("`%s`" % mid, fmt_usd(cost["mean"]["value"]), fmt_usd(cost["p95"]),
                     fmt_usd(cost["per_100_plates"]), "%s / %s" % (_num(lat["p50"], 2), _num(lat["p90"], 2))))
    return _table(("Model", "Mean cost per meal", "p95 cost per meal", "Cost per 100 meals", "Latency p50 / p90 (s)"), rows)


def paired_table(summary: dict) -> str:
    """Paired bootstrap differences against the reference model."""
    rows = []
    for mid, diff in summary["paired_vs_reference"].items():
        rows.append(("`%s`" % mid, str(diff["calorie_error_pct_diff"]["n"]),
                     fmt_est(diff["calorie_error_pct_diff"], suffix=" points"), fmt_est(diff["calorie_mae_diff"])))
    return _table(("Model", "Plates valid for both", "Error % difference", "MAE difference (kcal)"), rows)


def repeat_table(summary: dict) -> Optional[str]:
    """Within-plate SD across repeats, when the run had repeats."""
    rows = []
    for mid in _model_ids(summary):
        rep = summary["models"][mid].get("repeatability")
        if rep:
            rows.append(("`%s`" % mid, str(rep["n_plates"]), str(rep["repeats"]),
                         _num(rep["median_sd_kcal"]), "%s%%" % _num(rep["median_sd_pct_of_estimate"])))
    if not rows:
        return None
    return _table(("Model", "Plates", "Repeats", "Median within-plate SD (kcal)", "Median SD as % of estimate"), rows)


def render_markdown(summary: dict) -> str:
    """The full report as Markdown."""
    run = summary["run"]
    effort = sorted({m["effort"] for m in run["models"]})
    versions = sorted({v for mid in _model_ids(summary) for v in summary["models"][mid]["prompt_versions"]})
    parts = ["# Eval report: %s" % run["run_id"], ""]
    if run.get("warning"):
        parts += ["> **Warning:** %s." % run["warning"], ""]
    if run.get("stopped"):
        parts += ["> **Stopped early:** %s. The numbers cover %d plate calls only." % (run["stopped"], run["n_rows"]), ""]
    parts += [
        "Dataset `%s`, split `%s`, %d plates%s. Backend `%s`, effort `%s`, max_tokens %d. "
        "Created %s. Prompt version %s. Prices as of %s. Seed %d, %d bootstrap resamples, 95%% intervals in brackets. "
        "%s US$%.2f%s. Commit %s." % (
            run["dataset"], run["split"], run["n_plates"],
            "" if run["n_plates"] == run["n_plates_in_split"] else " (of %d in the split)" % run["n_plates_in_split"],
            run["backend"], "/".join(effort), run["models"][0]["max_tokens"] if run["models"] else 0,
            run["created"], ", ".join(versions) or "n/a", run["pricing"]["as_of"], run["seed"], run["resamples"],
            "Simulated spend" if run.get("warning") else "Spent", run.get("spent_usd") or 0.0,
            "" if run.get("max_usd") is None else " of a US$%.2f cap" % run["max_usd"],
            run.get("git_commit") or "n/a"),
        "",
        "Command: `%s`" % run["command"],
        "",
        "## Results",
        "",
        results_table(summary),
        "",
        "Accuracy uses valid first responses only; invalid outputs are counted below, never dropped silently.",
        "",
        "![Calorie error vs cost per meal](%s)" % CHART_COST,
        "",
        "## Secondary metrics",
        "",
        secondary_table(summary),
        "",
        "## Calibration: is high confidence right more often?",
        "",
    ]
    for mid in _model_ids(summary):
        parts += ["`%s`" % mid, "", bucket_table(summary["models"][mid]["by_confidence"], "Confidence",
                                                  CONFIDENCE_ORDER), ""]
    parts += ["![Calorie error by confidence level](%s)" % CHART_CONFIDENCE, ""]
    for mid in _model_ids(summary):
        split = summary["models"][mid].get("by_label_visible")
        if split:
            parts += ["## Label visible in the photo: `%s`" % mid, "",
                      bucket_table({"label visible": split["visible"], "label not visible": split["not_visible"]},
                                   "Meals", ("label visible", "label not visible")), ""]
    parts += ["## Invalid outputs", "", validity_table(summary), "", "## Cost and latency", "", cost_table(summary), ""]
    if summary["paired_vs_reference"]:
        parts += ["## Paired differences vs `%s`" % summary["reference"], "",
                  "Model minus reference on the same plates; below zero means the model is closer.", "",
                  paired_table(summary), ""]
    repeats = repeat_table(summary)
    if repeats:
        parts += ["## Repeatability", "", repeats, ""]
    return "\n".join(parts)


def console_table(summary: dict) -> str:
    """A compact plain-text table for the terminal."""
    lines = ["%-22s %9s %22s %22s %12s" % ("model", "valid/n", "error % of mean", "truth inside range", "cost/meal")]
    for mid in _model_ids(summary):
        m = summary["models"][mid]
        lines.append("%-22s %9s %22s %22s %12s" % (
            mid, "%d/%d" % (m["n_valid"], m["n_plates"]), fmt_est(m["calorie_error_pct"]),
            fmt_est(m["coverage"]), fmt_usd(m["cost_per_plate"]["mean"]["value"])))
    base = summary["baselines"].get("train_mean") or summary["baselines"]["same_plates"]
    lines.append("%-22s %9s %22s" % ("mean baseline", "", fmt_est(base["calorie_error_pct"])))
    return "\n".join(lines)


# --- SVG ------------------------------------------------------------------------


def _series_class(i: int) -> str:
    return "s%d" % (min(i, N_SERIES_COLOURS - 1) + 1)


def _marker(shape: str, x: float, y: float, cls: str, title: str, r: float = 5.5) -> str:
    tip = "<title>%s</title>" % escape(title)
    attrs = 'class="%s ring" stroke-width="2"' % cls
    if shape == "circle":
        return '<circle cx="%.1f" cy="%.1f" r="%.1f" %s>%s</circle>' % (x, y, r, attrs, tip)
    if shape == "square":
        return '<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="1.5" %s>%s</rect>' % (
            x - r, y - r, 2 * r, 2 * r, attrs, tip)
    if shape == "triangle":
        pts = (x, y - r * 1.2, x + r * 1.1, y + r * 0.8, x - r * 1.1, y + r * 0.8)
    else:
        pts = (x, y - r * 1.3, x + r * 1.1, y, x, y + r * 1.3, x - r * 1.1, y)
    coords = " ".join("%.1f,%.1f" % (pts[i], pts[i + 1]) for i in range(0, len(pts), 2))
    return '<polygon points="%s" %s>%s</polygon>' % (coords, attrs, tip)


def _shape(i: int) -> str:
    return SHAPES[min(i, len(SHAPES) - 1)]


def _svg(width: int, height: int, title: str, desc: str, body: List[str]) -> str:
    return "\n".join([
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" role="img" '
        'font-family="%s">' % (width, height, width, height, FONT),
        "<title>%s</title>" % escape(title), "<desc>%s</desc>" % escape(desc),
        "<style>%s</style>" % SVG_STYLE,
        '<rect class="bg" x="0" y="0" width="%d" height="%d"/>' % (width, height),
    ] + body + ["</svg>", ""])


def _nice_max(value: float) -> float:
    step = 10.0 if value > 30 else 5.0
    return max(step, math.ceil(value / step) * step)


def _usd_tick(power: int) -> str:
    return "US$%d" % (10 ** power) if power >= 0 else "US$0.%s1" % ("0" * (-power - 1))


def _y_axis(body: List[str], y_of, y_max: float, left: float, right: float, label: str, top: float, bottom: float) -> None:
    step = 10.0 if y_max > 30 else 5.0
    value = 0.0
    while value <= y_max + 1e-9:
        y = y_of(value)
        body.append('<line class="grid" x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f" stroke-width="1"/>' % (left, right, y, y))
        body.append('<text class="t2" x="%.1f" y="%.1f" font-size="12" text-anchor="end">%s%%</text>' % (
            left - 8, y + 4, _num(value, 0)))
        value += step
    mid = (top + bottom) / 2
    body.append('<text class="t2" x="16" y="%.1f" font-size="12" text-anchor="middle" '
                'transform="rotate(-90 16 %.1f)">%s</text>' % (mid, mid, escape(label)))


def _heading(body: List[str], summary: dict, title: str, subtitle: str) -> None:
    if summary["run"].get("warning"):
        subtitle += " FAKE BACKEND: not model results."
    body.append('<text class="t1" x="16" y="24" font-size="15" font-weight="600">%s</text>' % escape(title))
    body.append('<text class="t2" x="16" y="42" font-size="12">%s</text>' % escape(subtitle))


def _overlaps(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def place_labels(anchors: Sequence[Tuple[float, float, str]], bounds: Tuple[float, float, float, float],
                 obstacles: Sequence[Tuple[float, float, float, float]] = (),
                 char_px: float = 6.8) -> List[Tuple[str, float, float]]:
    """Greedy direct-label placement beside each point (x, y, text).

    Tries right, then left, then rows above and below, and takes the first spot that
    stays inside ``bounds`` (x0, y0, x1, y1) and clears every marker, every placed
    label and every box in ``obstacles``. Returns (anchor, x, y) per label, in input order.
    """
    markers = [(x - 8, y - 8, x + 8, y + 8) for x, y, _ in anchors] + list(obstacles)
    placed: List[Tuple[float, float, float, float]] = []
    out = []
    for x, y, text in anchors:
        width = char_px * len(text)
        options = []
        for dy in (0, -16, 16, -32, 32):
            options.append(("start", x + 11, y + 4 + dy, (x + 11, y - 8 + dy, x + 11 + width, y + 6 + dy)))
            options.append(("end", x - 11, y + 4 + dy, (x - 11 - width, y - 8 + dy, x - 11, y + 6 + dy)))
        chosen = options[0]
        for option in options:
            box = option[3]
            inside = box[0] >= bounds[0] and box[2] <= bounds[2] and box[1] >= bounds[1] and box[3] <= bounds[3]
            if inside and not any(_overlaps(box, other) for other in markers + placed):
                chosen = option
                break
        placed.append(chosen[3])
        out.append(chosen[:3])
    return out


def svg_error_vs_cost(summary: dict) -> str:
    """Chart 1: calorie error % against mean cost per meal (log x), dashed paper lines at 26.1% and 18.8%."""
    width, height = 800, 460
    left, right, top, bottom = 72, width - 184, 84, height - 68
    points = []
    missing = []
    for i, mid in enumerate(_model_ids(summary)):
        m = summary["models"][mid]
        cost, err = m["cost_per_plate"]["mean"]["value"], m["calorie_error_pct"]
        if cost and cost > 0 and err["value"] is not None:
            points.append((i, mid, cost, err, m["n_valid"]))
        else:
            missing.append(mid)
    body: List[str] = []
    _heading(body, summary, "Calorie error vs cost per meal",
             "Error = MAE as % of the mean plate; whiskers = 95% bootstrap interval; x axis is log scale.")
    body.append('<text class="t2" x="16" y="58" font-size="12">Dashed lines: the Nutrition5k paper\'s models, '
                'trained on this dataset (a reference, not a head-to-head).</text>')
    if points:
        lo_pow = int(math.floor(math.log10(min(p[2] for p in points))))
        hi_pow = max(lo_pow + 1, int(math.ceil(math.log10(max(p[2] for p in points)))))
    else:
        lo_pow, hi_pow = -4, 0
    tops = [p[3]["hi"] if p[3].get("hi") is not None else p[3]["value"] for p in points] + [l[0] for l in PAPER_LINES]
    y_max = _nice_max(max(tops) * 1.1)

    def x_of(cost: float) -> float:
        return left + (math.log10(cost) - lo_pow) / (hi_pow - lo_pow) * (right - left)

    def y_of(value: float) -> float:
        return bottom - value / y_max * (bottom - top)

    _y_axis(body, y_of, y_max, left, right, "Calorie error, % of mean plate", top, bottom)
    for power in range(lo_pow, hi_pow + 1):
        x = x_of(10.0 ** power)
        body.append('<line class="axis" x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f" stroke-width="1"/>' % (x, x, bottom, bottom + 5))
        body.append('<text class="t2" x="%.1f" y="%.1f" font-size="12" text-anchor="middle">%s</text>' % (
            x, bottom + 20, _usd_tick(power)))
        for minor in (2, 5):
            if power < hi_pow:
                xm = x_of(minor * 10.0 ** power)
                body.append('<line class="axis" x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f" stroke-width="1"/>' % (
                    xm, xm, bottom, bottom + 3))
    body.append('<line class="axis" x1="%d" x2="%d" y1="%d" y2="%d" stroke-width="1"/>' % (left, right, bottom, bottom))
    body.append('<text class="t2" x="%.1f" y="%d" font-size="12" text-anchor="middle">Mean cost per meal (log scale)</text>'
                % ((left + right) / 2, bottom + 42))
    reference_boxes = []
    for value, label in PAPER_LINES:
        y = y_of(value)
        body.append('<line class="ref" x1="%d" x2="%d" y1="%.1f" y2="%.1f" stroke-width="1.5" stroke-dasharray="6 4"/>'
                    % (left, right, y, y))
        body.append('<text class="t2" x="%d" y="%.1f" font-size="11">%s</text>' % (right + 8, y + 4, escape(label)))
        reference_boxes.append((right + 4, y - 8, width, y + 6))
    labels = place_labels([(x_of(p[2]), y_of(p[3]["value"]), p[1]) for p in points],
                          (left, top, width - 8, bottom), reference_boxes)
    for (i, mid, cost, err, n), (anchor, lx, ly) in zip(points, labels):
        x, y = x_of(cost), y_of(err["value"])
        cls = _series_class(i)
        if err.get("lo") is not None and err.get("hi") is not None:
            y1, y2 = y_of(err["lo"]), y_of(err["hi"])
            body.append('<line class="%s" x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f" stroke-width="2"/>' % (cls, x, x, y1, y2))
            for yy in (y1, y2):
                body.append('<line class="%s" x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f" stroke-width="2"/>' % (
                    cls, x - 4, x + 4, yy, yy))
        title = "%s: %s%% error (%s), %s per meal, n=%d" % (
            mid, _num(err["value"]), fmt_est(err), fmt_usd(cost), n)
        body.append(_marker(_shape(i), x, y, cls, title))
        body.append('<text class="t1" x="%.1f" y="%.1f" font-size="12" text-anchor="%s">%s</text>' % (
            lx, ly, anchor, escape(mid)))
    if missing:
        body.append('<text class="t2" x="16" y="%d" font-size="11">Not plotted (no cost or no valid result): %s</text>'
                    % (height - 8, escape(", ".join(missing))))
    return _svg(width, height, "Calorie error vs cost per meal",
                "Each model's calorie error as % of the mean plate against its mean cost per meal, with "
                "dashed reference lines for the Nutrition5k paper's trained models.", body)


def svg_error_by_confidence(summary: dict) -> str:
    """Chart 2: calorie error % by confidence level, one line per model, with n for every model and level.

    The n values sit in a key under each level (and in each point's tooltip) rather than
    beside the points, where four models' labels would collide.
    """
    models = _model_ids(summary)
    width = 760
    legend_h = 22 * ((len(models) + 1) // 2)
    left, right = 72, width - 24
    top = 64 + legend_h
    bottom = top + 260
    height = bottom + 40 + 16 * len(models) + 16
    levels = metrics.CONFIDENCE_LEVELS
    values = []
    for mid in models:
        for level in levels:
            est = summary["models"][mid]["by_confidence"][level].get("calorie_error_pct")
            if est and est.get("value") is not None:
                values.append(est["hi"] if est.get("hi") is not None else est["value"])
    y_max = _nice_max(max(values) * 1.1) if values else 50.0
    band = (right - left) / len(levels)

    def x_of(j: int, i: int) -> float:
        return left + band * (j + 0.5) + (i - (len(models) - 1) / 2.0) * 14

    def y_of(value: float) -> float:
        return bottom - value / y_max * (bottom - top)

    body: List[str] = []
    _heading(body, summary, "Calorie error by confidence level",
             "Error = MAE as %% of the mean plate; whiskers = 95%% bootstrap interval; "
             "levels with n below %d show n only." % metrics.MIN_BUCKET_N)
    for i, mid in enumerate(models):
        lx, ly = 24 + (i % 2) * 360, 62 + (i // 2) * 22
        body.append(_marker(_shape(i), lx, ly - 4, _series_class(i), mid, r=5))
        body.append('<text class="t1" x="%d" y="%d" font-size="12">%s</text>' % (lx + 12, ly, escape(mid)))
    _y_axis(body, y_of, y_max, left, right, "Calorie error, % of mean plate", top, bottom)
    body.append('<line class="axis" x1="%d" x2="%d" y1="%d" y2="%d" stroke-width="1"/>' % (left, right, bottom, bottom))
    for j, level in enumerate(levels):
        cx = left + band * (j + 0.5)
        body.append('<text class="t1" x="%.1f" y="%d" font-size="12" text-anchor="middle">%s</text>' % (cx, bottom + 20, level))
        for i, mid in enumerate(models):
            n = summary["models"][mid]["by_confidence"][level]["n"]
            y = bottom + 40 + 16 * i
            body.append(_marker(_shape(i), cx - 30, y - 4, _series_class(i), mid, r=4))
            note = "n=%d" % n if n >= metrics.MIN_BUCKET_N else "n=%d, not plotted" % n
            body.append('<text class="t2" x="%.1f" y="%d" font-size="11">%s</text>' % (cx - 20, y, note))
    plotted = []
    for i, mid in enumerate(models):
        segment: List[Tuple[float, float]] = []
        for j, level in enumerate(levels):
            b = summary["models"][mid]["by_confidence"][level]
            est = b.get("calorie_error_pct")
            if not est or est.get("value") is None:
                if len(segment) > 1:
                    body.append(_polyline(segment, _series_class(i)))
                segment = []
                continue
            segment.append((x_of(j, i), y_of(est["value"])))
            plotted.append((i, mid, j, level, est, b["n"]))
        if len(segment) > 1:
            body.append(_polyline(segment, _series_class(i)))
    for i, mid, j, level, est, n in plotted:
        x, y, cls = x_of(j, i), y_of(est["value"]), _series_class(i)
        if est.get("lo") is not None and est.get("hi") is not None:
            body.append('<line class="%s" x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f" stroke-width="1.5" opacity="0.6"/>'
                        % (cls, x, x, y_of(est["lo"]), y_of(est["hi"])))
        body.append(_marker(_shape(i), x, y, cls, "%s, %s confidence: %s%% error (%s), n=%d" % (
            mid, level, _num(est["value"]), fmt_est(est), n)))
    return _svg(width, height, "Calorie error by confidence level",
                "Calorie error as % of the mean plate for meals the model labelled low, medium or high "
                "confidence, one line per model, with the number of meals for each model and level.", body)


def _polyline(points: Sequence[Tuple[float, float]], cls: str) -> str:
    coords = " ".join("%.1f,%.1f" % p for p in points)
    return ('<polyline class="%s" points="%s" style="fill:none" stroke-width="2" stroke-linejoin="round"/>'
            % (cls, coords))


# --- Files ----------------------------------------------------------------------


def write_report(run_dir: str) -> List[str]:
    """Render report.md and both charts from ``run_dir/summary.json``; return the paths written."""
    with open(os.path.join(run_dir, "summary.json"), encoding="utf-8") as fh:
        summary = json.load(fh)
    outputs = {REPORT_MD: render_markdown(summary), CHART_COST: svg_error_vs_cost(summary),
               CHART_CONFIDENCE: svg_error_by_confidence(summary)}
    paths = []
    for name, text in outputs.items():
        path = os.path.join(run_dir, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        paths.append(path)
    return paths


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Re-render the report for one or more run folders."""
    parser = argparse.ArgumentParser(prog="python -m eval.report", description="Render report.md and charts.")
    parser.add_argument("run_dirs", nargs="+", help="eval/results/<run> folders holding summary.json")
    args = parser.parse_args(argv)
    for run_dir in args.run_dirs:
        for path in write_report(run_dir):
            print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
