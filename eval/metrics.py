"""Scoring: per-plate rows in, metrics with 95% intervals out. Stdlib only.

Headline: calorie error % = 100 x MAE / mean true kcal of the same plates, the
definition used by the Nutrition5k paper (Table 3). Every metric is a dict
``{"value", "lo", "hi", "n"}``. Intervals are 95% percentile bootstrap intervals
(fixed seed, resampling plates), except proportions, which use Wilson intervals.
Rates and percentages are on a 0 to 100 scale.

A per-plate row (written by ``eval/run.py``) has these keys::

    plate_id, model, repeat
    outcome          "ok" | "invalid" | "api_error" | "input_error"
    raw_problem      None, or why the first raw reply fails the strict check
    invalid_reason   None, or why no usable result came back after the clamp
    kcal, kcal_low, kcal_high, protein, carbs, fat, confidence   (None unless ok)
    truth            {"kcal", "protein", "carbs", "fat"} (macros may be None)
    cost_usd, latency_s, prompt_cache_hit, repairs, prompt_version, label_visible
"""
from __future__ import annotations

import json
import math
import random
from typing import Callable, Dict, List, Optional, Sequence, Tuple

CONFIDENCE_LEVELS = ("low", "medium", "high")
SEED = 20261217
N_RESAMPLES = 10000
MIN_BUCKET_N = 10
CLAIM_N = 20
PER_PLATE_MIN_KCAL = 50.0
Z95 = 1.959963984540054
MACROS = ("protein", "carbs", "fat")

PAPER_ROWS = (
    {"name": "Nutrition5k paper, 2D direct prediction (trained on this dataset)", "mae_kcal": 70.6, "error_pct": 26.1},
    {"name": "Nutrition5k paper, 2D + depth (trained on this dataset)", "mae_kcal": 47.6, "error_pct": 18.8},
)
PAPER_MEAN_BASELINE = {"mae_kcal": 150.8, "error_pct": 60.2}

REPLY_NUMBERS = {"kcal": 20000, "kcal_low": 20000, "kcal_high": 20000,
                 "protein": 500, "carbs": 1500, "fat": 500, "fibre": 200}
REPLY_KEYS = set(REPLY_NUMBERS) | {"title", "confidence", "tags", "status", "question", "analysis"}
ANALYSIS_KEYS = {"items", "assumptions", "not_food", "liquid"}
ITEM_KEYS = {"name", "grams", "kcal", "protein", "carbs", "fat", "note"}

Stat = Callable[[Sequence[int]], Optional[float]]


# --- Basic statistics -----------------------------------------------------------


def mean(values: Sequence[float]) -> Optional[float]:
    """Arithmetic mean, None for an empty sequence."""
    return sum(values) / len(values) if values else None


def percentile(values: Sequence[float], q: float) -> Optional[float]:
    """Percentile with linear interpolation between order statistics (q in 0..100)."""
    if not values:
        return None
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q / 100.0
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)


def median(values: Sequence[float]) -> Optional[float]:
    """Median, None for an empty sequence."""
    return percentile(values, 50)


def wilson(k: int, n: int, z: float = Z95) -> Tuple[Optional[float], Optional[float]]:
    """Wilson score interval for k successes in n trials, as fractions."""
    if n == 0:
        return None, None
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def ranks(values: Sequence[float]) -> List[float]:
    """1-based ranks, ties get their average rank."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    out = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            out[order[k]] = (i + j) / 2.0 + 1
        i = j + 1
    return out


def spearman(x: Sequence[float], y: Sequence[float]) -> Optional[float]:
    """Spearman rank correlation (Pearson on average ranks); None if either side is constant."""
    if len(x) != len(y) or len(x) < 2:
        return None
    rx, ry = ranks(x), ranks(y)
    mx, my = mean(rx), mean(ry)
    sxy = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    sxx = sum((a - mx) ** 2 for a in rx)
    syy = sum((b - my) ** 2 for b in ry)
    if sxx == 0 or syy == 0:
        return None
    return sxy / math.sqrt(sxx * syy)


def bootstrap(n: int, stats: Dict[str, Stat], resamples: int = N_RESAMPLES, seed: int = SEED) -> Dict[str, dict]:
    """Percentile bootstrap for several statistics over the same resamples of ``n`` units.

    Each stat maps a list of unit indices to a value (or None). Returns
    ``{name: {"value", "lo", "hi", "n"}}`` where value uses all units once.
    """
    out = {name: {"value": fn(range(n)) if n else None, "lo": None, "hi": None, "n": n}
           for name, fn in stats.items()}
    if n < 2 or resamples < 1:
        return out
    rng = random.Random(seed * 1000003 + n)
    population = range(n)
    draws: Dict[str, List[float]] = {name: [] for name in stats}
    for _ in range(resamples):
        idx = rng.choices(population, k=n)
        for name, fn in stats.items():
            value = fn(idx)
            if value is not None:
                draws[name].append(value)
    for name, values in draws.items():
        if values and out[name]["value"] is not None:
            out[name]["lo"] = percentile(values, 2.5)
            out[name]["hi"] = percentile(values, 97.5)
    return out


def proportion(k: int, n: int) -> dict:
    """A rate in % with its Wilson interval."""
    lo, hi = wilson(k, n)
    return {"value": 100.0 * k / n if n else None, "lo": None if lo is None else 100 * lo,
            "hi": None if hi is None else 100 * hi, "n": n, "k": k}


# --- Cost -----------------------------------------------------------------------


def cost_usd(usage: Optional[dict], price: Optional[dict]) -> Optional[float]:
    """Cost of one call from its usage: input x P_in + cache write x P_cw + cache read x P_cr + output x P_out.

    Returns None when usage or a needed price is missing.
    """
    if not usage or not price:
        return None
    tokens = {
        "input": usage.get("input_tokens") or 0,
        "output": usage.get("output_tokens") or 0,
        "cache_write_5m": usage.get("cache_creation_input_tokens") or 0,
        "cache_read": usage.get("cache_read_input_tokens") or 0,
    }
    rates = price
    tier = price.get("long_context")
    if tier and tokens["input"] + tokens["cache_write_5m"] + tokens["cache_read"] > tier["above_input_tokens"]:
        rates = tier
    total = 0.0
    for key, count in tokens.items():
        if not count:
            continue
        rate = rates.get(key)
        if rate is None:
            return None
        total += count * rate
    return total / 1e6


def call_ceiling_usd(price: Optional[dict], input_tokens: int, max_tokens: int) -> Optional[float]:
    """Most one call can cost: the input ceiling plus a full ``max_tokens`` output."""
    if not price or price.get("input") is None or price.get("output") is None:
        return None
    return (input_tokens * price["input"] + max_tokens * price["output"]) / 1e6


# --- Raw output check -----------------------------------------------------------


def _is_number(value, bound: float) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and 0 <= value <= bound)


def schema_problem(obj) -> Optional[str]:
    """Why a parsed reply breaks the output contract, or None. Strict: no extra keys."""
    if not isinstance(obj, dict):
        return "reply is not an object"
    if set(obj) != REPLY_KEYS:
        return "top-level keys differ (missing %s, extra %s)" % (
            sorted(REPLY_KEYS - set(obj)), sorted(set(obj) - REPLY_KEYS))
    for key, bound in REPLY_NUMBERS.items():
        if not _is_number(obj[key], bound):
            return "%s is not a number in 0..%d" % (key, bound)
    if not isinstance(obj["title"], str) or obj["confidence"] not in CONFIDENCE_LEVELS:
        return "title or confidence invalid"
    if obj["status"] not in ("done", "needs_info"):
        return "status invalid"
    if not isinstance(obj["tags"], list) or not all(isinstance(t, str) for t in obj["tags"]):
        return "tags invalid"
    question = obj["question"]
    if question is not None:
        options = question.get("options") if isinstance(question, dict) else None
        if not (isinstance(question, dict) and isinstance(question.get("text"), str) and isinstance(options, list)
                and 2 <= len(options) <= 4 and all(isinstance(o, str) for o in options)):
            return "question invalid"
    analysis = obj["analysis"]
    if not isinstance(analysis, dict) or set(analysis) != ANALYSIS_KEYS:
        return "analysis keys differ"
    items = analysis["items"]
    if not isinstance(items, list) or not all(isinstance(i, dict) and set(i) <= ITEM_KEYS and "name" in i for i in items):
        return "analysis.items invalid"
    if not isinstance(analysis["assumptions"], list) or not isinstance(analysis["not_food"], bool):
        return "analysis.assumptions or not_food invalid"
    if analysis["liquid"] is not None and not isinstance(analysis["liquid"], dict):
        return "analysis.liquid invalid"
    return None


def raw_problem(text: Optional[str], stop_reason: Optional[str]) -> Optional[str]:
    """Classify the first raw reply before any clamp: None if it is clean.

    Categories: refusal, truncated, tool_call, wrapped_json (JSON inside prose or a
    fence), unparseable, schema, inconsistent (range does not hold kcal, or status and
    question disagree).
    """
    if stop_reason == "refusal":
        return "refusal"
    if stop_reason == "max_tokens":
        return "truncated"
    if stop_reason == "tool_use":
        return "tool_call"
    text = (text or "").strip()
    try:
        obj = json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if 0 <= start < end:
            try:
                json.loads(text[start:end + 1])
                return "wrapped_json"
            except ValueError:
                pass
        return "unparseable"
    if schema_problem(obj):
        return "schema"
    if not obj["kcal_low"] <= obj["kcal"] <= obj["kcal_high"]:
        return "inconsistent"
    if (obj["status"] == "needs_info") != (obj["question"] is not None):
        return "inconsistent"
    return None


# --- Accuracy blocks ------------------------------------------------------------


def _accuracy_stats(rows: Sequence[dict]) -> Dict[str, Stat]:
    """Statistics over valid rows, keyed by metric name."""
    truth = [r["truth"]["kcal"] for r in rows]
    est = [r["kcal"] for r in rows]
    abs_err = [abs(e - t) for e, t in zip(est, truth)]
    err = [e - t for e, t in zip(est, truth)]
    width = [r["kcal_high"] - r["kcal_low"] for r in rows]
    rel_width = [(w / e) if e else None for w, e in zip(width, est)]
    level = [CONFIDENCE_LEVELS.index(r["confidence"]) if r["confidence"] in CONFIDENCE_LEVELS else None for r in rows]

    def mae(idx):
        return sum(abs_err[i] for i in idx) / len(idx)

    def error_pct(idx):
        total = sum(truth[i] for i in idx)
        return 100.0 * sum(abs_err[i] for i in idx) / total if total else None

    def per_plate_pct(idx):
        return median([100.0 * abs_err[i] / truth[i] for i in idx if truth[i] >= PER_PLATE_MIN_KCAL])

    def spearman_level(idx):
        pairs = [(level[i], abs_err[i]) for i in idx if level[i] is not None]
        return spearman([p[0] for p in pairs], [p[1] for p in pairs]) if pairs else None

    stats: Dict[str, Stat] = {
        "calorie_mae": mae,
        "calorie_error_pct": error_pct,
        "per_plate_pct_median": per_plate_pct,
        "bias": lambda idx: sum(err[i] for i in idx) / len(idx),
        "range_width_kcal": lambda idx: median([width[i] for i in idx]),
        "range_width_rel": lambda idx: median([rel_width[i] for i in idx if rel_width[i] is not None]),
        "spearman_confidence_vs_abs_error": spearman_level,
    }
    for macro in MACROS:
        pairs = [(r[macro], r["truth"].get(macro)) for r in rows]

        def macro_mae(idx, pairs=pairs):
            diffs = [abs(pairs[i][0] - pairs[i][1]) for i in idx if pairs[i][1] is not None and pairs[i][0] is not None]
            return mean(diffs)

        def macro_pct(idx, pairs=pairs):
            used = [i for i in idx if pairs[i][1] is not None and pairs[i][0] is not None]
            total = sum(pairs[i][1] for i in used)
            return 100.0 * sum(abs(pairs[i][0] - pairs[i][1]) for i in used) / total if total else None

        stats["%s_mae" % macro] = macro_mae
        stats["%s_error_pct" % macro] = macro_pct
    return stats


def _coverage(rows: Sequence[dict]) -> Tuple[dict, dict]:
    n = len(rows)
    above = sum(1 for r in rows if r["truth"]["kcal"] > r["kcal_high"])
    below = sum(1 for r in rows if r["truth"]["kcal"] < r["kcal_low"])
    misses = {"above": {"n": above, "pct": 100.0 * above / n if n else None},
              "below": {"n": below, "pct": 100.0 * below / n if n else None}}
    return proportion(n - above - below, n), misses


def accuracy(rows: Sequence[dict], resamples: int = N_RESAMPLES, seed: int = SEED) -> dict:
    """Accuracy, range and calibration-correlation metrics over valid rows."""
    est = bootstrap(len(rows), _accuracy_stats(rows), resamples, seed)
    n_macro = {m: sum(1 for r in rows if r["truth"].get(m) is not None and r[m] is not None) for m in MACROS}
    n_big = sum(1 for r in rows if r["truth"]["kcal"] >= PER_PLATE_MIN_KCAL)
    n_level = sum(1 for r in rows if r["confidence"] in CONFIDENCE_LEVELS)
    est["per_plate_pct_median"]["n"] = n_big
    est["spearman_confidence_vs_abs_error"]["n"] = n_level
    coverage, misses = _coverage(rows)
    out = {k: est[k] for k in ("calorie_mae", "calorie_error_pct", "per_plate_pct_median", "bias",
                                "range_width_kcal", "range_width_rel", "spearman_confidence_vs_abs_error")}
    out["macros"] = {}
    for m in MACROS:
        mae_est, pct_est = est["%s_mae" % m], est["%s_error_pct" % m]
        mae_est["n"] = pct_est["n"] = n_macro[m]
        out["macros"][m] = {"mae": mae_est, "error_pct": pct_est}
    out["coverage"] = coverage
    out["misses"] = misses
    return out


def bucket(rows: Sequence[dict], resamples: int = N_RESAMPLES, seed: int = SEED) -> dict:
    """Metrics for one subgroup; below ``MIN_BUCKET_N`` rows only n is shown."""
    n = len(rows)
    if n < MIN_BUCKET_N:
        return {"n": n, "claim_ok": False, "calorie_mae": None, "calorie_error_pct": None,
                "coverage": None, "range_width_rel": None}
    stats = _accuracy_stats(rows)
    est = bootstrap(n, {k: stats[k] for k in ("calorie_mae", "calorie_error_pct", "range_width_rel")}, resamples, seed)
    out = {"n": n, "claim_ok": n >= CLAIM_N}
    out.update(est)
    out["coverage"] = _coverage(rows)[0]
    return out


def by_confidence(rows: Sequence[dict], resamples: int = N_RESAMPLES, seed: int = SEED) -> dict:
    """Calibration table: one bucket per confidence level."""
    return {level: bucket([r for r in rows if r["confidence"] == level], resamples, seed)
            for level in CONFIDENCE_LEVELS}


# --- Cost, latency, validity ----------------------------------------------------


def cost_block(responded: Sequence[dict], resamples: int = N_RESAMPLES, seed: int = SEED) -> dict:
    """Cost per plate over every reply that came back, valid or not (all of them are paid for)."""
    known = [r["cost_usd"] for r in responded if r.get("cost_usd") is not None]
    mean_est = bootstrap(len(known), {"mean": lambda idx: sum(known[i] for i in idx) / len(idx)}, resamples, seed)["mean"]
    return {"mean": mean_est, "p95": percentile(known, 95), "total_usd": sum(known),
            "n_unknown": len(responded) - len(known),
            "per_100_plates": None if mean_est["value"] is None else 100 * mean_est["value"]}


def latency_block(responded: Sequence[dict]) -> dict:
    """Wall-clock latency at concurrency 1; replies that hit the API prompt cache are excluded."""
    values = [r["latency_s"] for r in responded if r.get("latency_s") is not None and not r.get("prompt_cache_hit")]
    return {"p50": percentile(values, 50), "p90": percentile(values, 90), "n": len(values)}


def _reasons(rows: Sequence[dict], key: str) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for r in rows:
        if r.get(key):
            counts[r[key]] = counts.get(r[key], 0) + 1
    return dict(sorted(counts.items()))


def validity_block(first: Sequence[dict]) -> dict:
    """Invalid-output rates on first responses: raw (before the clamp) and after the clamp."""
    responded = [r for r in first if r["outcome"] in ("ok", "invalid")]
    valid = [r for r in responded if r["outcome"] == "ok"]
    raw = proportion(sum(1 for r in responded if r.get("raw_problem")), len(responded))
    raw["by_reason"] = _reasons(responded, "raw_problem")
    after = proportion(len(responded) - len(valid), len(responded))
    after["by_reason"] = _reasons(responded, "invalid_reason")
    return {
        "invalid_raw": raw,
        "invalid_after_clamp": after,
        "repaired": proportion(sum(1 for r in valid if r.get("repairs")), len(valid)),
        "n_api_error": sum(1 for r in first if r["outcome"] == "api_error"),
        "n_input_error": sum(1 for r in first if r["outcome"] == "input_error"),
    }


def repeatability(rows: Sequence[dict]) -> Optional[dict]:
    """Within-plate SD of the kcal estimate across repeats (plates with 2+ valid repeats)."""
    by_plate: Dict[str, List[float]] = {}
    for r in rows:
        if r["outcome"] == "ok":
            by_plate.setdefault(r["plate_id"], []).append(r["kcal"])
    sds, cvs = [], []
    for values in by_plate.values():
        if len(values) >= 2:
            m = mean(values)
            sd = math.sqrt(sum((v - m) ** 2 for v in values) / (len(values) - 1))
            sds.append(sd)
            if m:
                cvs.append(100.0 * sd / m)
    if not sds:
        return None
    return {"n_plates": len(sds), "repeats": max(r["repeat"] for r in rows) + 1,
            "mean_sd_kcal": mean(sds), "median_sd_kcal": median(sds), "median_sd_pct_of_estimate": median(cvs)}


# --- Baselines and paired comparisons -------------------------------------------


def baselines(truths: Sequence[float], train_mean: Optional[float],
              resamples: int = N_RESAMPLES, seed: int = SEED) -> dict:
    """'Always predict the mean' baselines over all plates of the run.

    ``train_mean``: the train-split mean (Nutrition5k's definition). ``same_plates``:
    the mean of these plates, recomputed inside every resample (optimistic, in-sample).
    """
    def block(constant_fn):
        def mae(idx):
            c = constant_fn(idx)
            return sum(abs(truths[i] - c) for i in idx) / len(idx)

        def pct(idx):
            c, total = constant_fn(idx), sum(truths[i] for i in idx)
            return 100.0 * sum(abs(truths[i] - c) for i in idx) / total if total else None

        return bootstrap(len(truths), {"calorie_mae": mae, "calorie_error_pct": pct}, resamples, seed)

    out = {"same_plates": block(lambda idx: sum(truths[i] for i in idx) / len(idx))}
    out["same_plates"]["predicted_kcal"] = mean(truths)
    if train_mean is not None:
        out["train_mean"] = block(lambda idx: train_mean)
        out["train_mean"]["predicted_kcal"] = train_mean
    out["paper_mean_baseline"] = dict(PAPER_MEAN_BASELINE)
    return out


def paired(model_rows: Sequence[dict], ref_rows: Sequence[dict],
           resamples: int = N_RESAMPLES, seed: int = SEED) -> dict:
    """Paired bootstrap of model minus reference on plates valid for both (negative = model better)."""
    ref = {r["plate_id"]: r for r in ref_rows if r["outcome"] == "ok"}
    pairs = [(abs(r["kcal"] - r["truth"]["kcal"]), abs(ref[r["plate_id"]]["kcal"] - r["truth"]["kcal"]), r["truth"]["kcal"])
             for r in model_rows if r["outcome"] == "ok" and r["plate_id"] in ref]

    def pct_diff(idx):
        total = sum(pairs[i][2] for i in idx)
        return 100.0 * sum(pairs[i][0] - pairs[i][1] for i in idx) / total if total else None

    return bootstrap(len(pairs), {
        "calorie_error_pct_diff": pct_diff,
        "calorie_mae_diff": lambda idx: sum(pairs[i][0] - pairs[i][1] for i in idx) / len(idx),
    }, resamples, seed)


# --- Whole run ------------------------------------------------------------------


def model_summary(rows: Sequence[dict], resamples: int = N_RESAMPLES, seed: int = SEED,
                  split_label_visible: bool = False) -> dict:
    """Every metric for one model. Accuracy uses repeat 0; repeats feed repeatability only."""
    first = [r for r in rows if r["repeat"] == 0]
    valid = [r for r in first if r["outcome"] == "ok"]
    responded = [r for r in first if r["outcome"] in ("ok", "invalid")]
    out = {"n_plates": len(first), "n_valid": len(valid), "n_responded": len(responded)}
    out.update(accuracy(valid, resamples, seed))
    out["by_confidence"] = by_confidence(valid, resamples, seed)
    out.update(validity_block(first))
    out["cost_per_plate"] = cost_block(responded, resamples, seed)
    out["latency_s"] = latency_block(responded)
    out["prompt_versions"] = sorted({r["prompt_version"] for r in first if r.get("prompt_version")})
    out["repeatability"] = repeatability(rows)
    if split_label_visible:
        out["by_label_visible"] = {
            "visible": bucket([r for r in valid if r.get("label_visible")], resamples, seed),
            "not_visible": bucket([r for r in valid if not r.get("label_visible")], resamples, seed),
        }
    return out


def summarise(rows: Sequence[dict], truths: Sequence[float], models: Sequence[str], reference: Optional[str] = None,
              train_mean: Optional[float] = None, resamples: int = N_RESAMPLES, seed: int = SEED,
              split_label_visible: bool = False) -> dict:
    """Metrics for every model, the mean baselines, and paired differences against ``reference``."""
    per_model = {m: [r for r in rows if r["model"] == m] for m in models}
    out = {
        "models": {m: model_summary(per_model[m], resamples, seed, split_label_visible) for m in models},
        "baselines": baselines(truths, train_mean, resamples, seed),
        "paired_vs_reference": {},
    }
    if reference in per_model:
        ref_first = [r for r in per_model[reference] if r["repeat"] == 0]
        for m in models:
            if m != reference:
                first = [r for r in per_model[m] if r["repeat"] == 0]
                out["paired_vs_reference"][m] = paired(first, ref_first, resamples, seed)
        out["reference"] = reference
    return out
