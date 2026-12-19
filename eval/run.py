"""Benchmark runner: plates -> analyse() -> cached replies -> per-plate rows -> summary.json and report.

    python -m eval.run --dataset fixture --backend fake          # offline pipeline check, free
    python -m eval.run --dataset n5k --split dev --models claude-haiku-5-5 --backend api --max-usd 1 --limit 10
    python -m eval.run --dataset n5k --split test --backend api --max-usd 45 --final

Rules:

* Plates go in through the core ``analyse()`` as photo bytes only: no dish id, file
  name or path ever reaches the model. ``answers`` is always empty (first pass only).
* Any backend other than ``fake`` spends money, so it needs ``--max-usd``. The
  ledger counts every reply the run uses (cached or new; unknown costs at the
  per-call ceiling). Before each new call the runner stops with exit 3 if the
  ceiling could pass the cap, and after the first 10 plates it stops if the
  projected run total passes it.
* ``--split test`` needs ``--final`` and every such run is logged to
  ``<results>/test_runs.jsonl`` before it starts.
* Replies are cached at ``<cache>/<dataset>/<model>/<key>.json`` (atomic writes).
  Invalid outputs and refusals are cached; API errors are not, so a rerun retries
  them and serves everything else from the cache (resume).
* Output: ``<results>/<run>/per_plate.jsonl`` (git-ignored: ids and raw numbers) and
  ``summary.json`` (aggregates only), plus ``report.md`` and two SVG charts.

Exit codes: 0 done, 2 refused or bad input, 3 stopped by the spend cap.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import importlib
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from typing import Callable, Dict, List, Optional, Sequence

from eval import datasets, metrics, report

EVAL_DIR = datasets.EVAL_DIR
REPO_ROOT = datasets.REPO_ROOT
MODELS_FILE = os.path.join(EVAL_DIR, "models.json")
PRICING_FILE = os.path.join(EVAL_DIR, "pricing.json")
DEFAULT_CACHE_DIR = os.path.join(EVAL_DIR, "cache")
DEFAULT_RESULTS_DIR = os.path.join(EVAL_DIR, "results")
TEST_LOG = "test_runs.jsonl"
PROJECTION_AFTER = 10
PRIVATE_FLAGS = ("--data-dir", "--own-dir", "--cache-dir", "--results-dir")

# Exception class names, in the order they are checked against an exception's MRO.
ERROR_KINDS = ("InvalidOutput", "BackendRefusal", "ToolCallAttempted", "InputError",
               "BackendTimeout", "BackendUnavailable", "BackendError")
CACHED_ERRORS = ("InvalidOutput", "BackendRefusal", "ToolCallAttempted")
REASON_NAMES = {"InvalidOutput": "invalid_output", "BackendRefusal": "refusal", "ToolCallAttempted": "tool_call"}


class SpendCapReached(Exception):
    """The next call could take the run past ``--max-usd``."""


def error_kind(exc: BaseException) -> Optional[str]:
    """Name of the contract error class ``exc`` belongs to, matched by class name, or None."""
    names = {cls.__name__ for cls in type(exc).__mro__}
    return next((kind for kind in ERROR_KINDS if kind in names), None)


def load_json(path: str):
    """Read a JSON file."""
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def atomic_write_json(path: str, data) -> None:
    """Write JSON through a temp file and an atomic rename."""
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".tmp-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, sort_keys=True, indent=1)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def prompt_hash(req) -> str:
    """Hash of the full prompt text (system and user)."""
    return _sha(req.system + "\x00" + req.user)


def schema_hash(req) -> str:
    """Hash of the output schema sent with the request."""
    return _sha(json.dumps(req.schema, sort_keys=True, default=str))


def cache_key(req, identity: Dict[str, object], repeat: int) -> str:
    """sha256 over backend, model, effort, max_tokens, prompt hash, schema hash, image hashes, repeat."""
    payload = dict(identity)
    payload.update(repeat=repeat, prompt=prompt_hash(req), schema=schema_hash(req),
                   images=[[img.media_type, hashlib.sha256(base64.b64decode(img.b64)).hexdigest()]
                           for img in req.images])
    return _sha(json.dumps(payload, sort_keys=True))


def reply_to_dict(reply) -> Optional[dict]:
    """Plain-dict copy of a ModelReply (None stays None)."""
    if reply is None:
        return None
    return {k: getattr(reply, k, None) for k in
            ("text", "model", "usage", "cost_usd", "latency_s", "stop_reason", "request_id")}


class Ledger:
    """Run-scoped spend: every reply the run uses, with unknown costs charged at the call ceiling."""

    def __init__(self, cap: Optional[float], ceilings: Dict[str, Optional[float]], prices: Dict[str, Optional[dict]],
                 enforce: bool):
        self.cap = cap
        self.ceilings = ceilings
        self.prices = prices
        self.enforce = enforce
        self.spent = 0.0
        self.stopped: Optional[str] = None

    def before_call(self, model: str) -> None:
        """Refuse a new call whose worst case could pass the cap."""
        if not self.enforce:
            return
        ceiling = self.ceilings[model] or 0.0
        if self.spent + ceiling > self.cap:
            self.stopped = "spent US$%.4f; next %s call could cost up to US$%.4f; cap US$%.2f" % (
                self.spent, model, ceiling, self.cap)
            raise SpendCapReached(self.stopped)

    def cost(self, model: str, reply: Optional[dict]) -> Optional[float]:
        """Cost of one reply from pricing.json, or None."""
        return metrics.cost_usd((reply or {}).get("usage"), self.prices.get(model))

    def charge(self, model: str, reply: Optional[dict]) -> None:
        """Add one used reply to the ledger."""
        cost = self.cost(model, reply)
        self.spent += cost if cost is not None else (self.ceilings.get(model) or 0.0)


class CachingBackend:
    """Wraps a backend: serves the on-disk cache, records the call, guards the spend cap.

    After each ``analyse()`` call, ``entry`` holds the cache entry used (None if no
    reply came back), ``hit`` says whether it came from the cache, and ``calls``
    counts backend calls made through this wrapper since ``prepare()``.
    """

    def __init__(self, inner, cache_dir: str, identity: Dict[str, object], core, ledger: Ledger):
        self.inner = inner
        self.cache_dir = cache_dir
        self.identity = identity
        self.core = core
        self.ledger = ledger
        self.prepare(0)

    @property
    def model(self) -> str:
        """Model id this wrapper serves."""
        return str(self.identity["model"])

    def prepare(self, repeat: int) -> None:
        """Reset the call record before one plate and set its repeat index."""
        self.repeat = repeat
        self.entry: Optional[dict] = None
        self.hit = False
        self.calls = 0

    def complete(self, req):
        """Backend protocol: return a ModelReply (from the cache when possible)."""
        self.calls += 1
        key = cache_key(req, self.identity, self.repeat)
        path = os.path.join(self.cache_dir, key + ".json")
        entry = load_json(path) if os.path.exists(path) else None
        self.hit = entry is not None
        if entry is None:
            self.ledger.before_call(self.model)
            entry = self._call_inner(req, key, path)
        self.entry = entry
        self.ledger.charge(self.model, entry.get("reply"))
        if entry.get("error"):
            raise self._rebuild_error(entry)
        return self.core.ModelReply(**entry["reply"])

    def _call_inner(self, req, key: str, path: str) -> dict:
        entry = dict(self.identity, key=key, repeat=self.repeat, prompt_hash=prompt_hash(req),
                     schema_hash=schema_hash(req), created=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        try:
            entry["reply"] = reply_to_dict(self.inner.complete(req))
        except Exception as exc:
            kind = error_kind(exc)
            if kind not in CACHED_ERRORS:
                raise
            entry["reply"] = reply_to_dict(getattr(exc, "reply", None))
            entry["error"] = {"type": kind, "message": str(exc)[:300]}
        atomic_write_json(path, entry)
        return entry

    def _rebuild_error(self, entry: dict) -> Exception:
        reply = self.core.ModelReply(**entry["reply"]) if entry.get("reply") else None
        cls = getattr(self.core.errors, entry["error"]["type"])
        return cls(entry["error"]["message"], reply=reply)


def load_core() -> SimpleNamespace:
    """Import the core package from src/ (analyse, load_backend, ModelReply, error classes)."""
    analyse_mod = importlib.import_module("calorie_range.analyse")
    backends = importlib.import_module("calorie_range.backends")
    return SimpleNamespace(analyse=analyse_mod.analyse, load_backend=backends.load_backend,
                           ModelReply=backends.ModelReply, errors=backends)


def git_commit() -> Optional[str]:
    """Current commit of the repository, or None outside git."""
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def public_command(argv: Sequence[str]) -> str:
    """The command line with local folder arguments removed, safe to commit."""
    parts, skip = [], False
    for arg in argv:
        if skip:
            skip = False
            continue
        if arg in PRIVATE_FLAGS:
            skip = True
            continue
        if arg.split("=", 1)[0] in PRIVATE_FLAGS:
            continue
        parts.append(arg)
    return " ".join(["python -m eval.run"] + parts)


# --- One plate ------------------------------------------------------------------


def _raw_problem(entry: dict) -> Optional[str]:
    reply = entry.get("reply")
    if reply and reply.get("text") is not None:
        problem = metrics.raw_problem(reply["text"], reply.get("stop_reason"))
        if problem or not entry.get("error"):
            return problem
    return REASON_NAMES.get(entry["error"]["type"], "invalid_output")


def score_plate(plate: datasets.Plate, photos: List[bytes], wrapper: CachingBackend, core, repeat: int) -> dict:
    """Run one plate through ``analyse()`` and turn the outcome into a per-plate row."""
    wrapper.prepare(repeat)
    row = {"plate_id": plate.plate_id, "model": wrapper.model, "repeat": repeat, "outcome": "ok",
           "raw_problem": None, "invalid_reason": None, "label_visible": plate.label_visible,
           "truth": {"kcal": plate.kcal, "protein": plate.protein_g, "carbs": plate.carbs_g, "fat": plate.fat_g}}
    for key in ("kcal", "kcal_low", "kcal_high", "protein", "carbs", "fat", "confidence", "prompt_version"):
        row[key] = None
    row["repairs"] = 0
    try:
        analysis = core.analyse(photos, plate.note, (), backend=wrapper)
    except SpendCapReached:
        raise
    except Exception as exc:
        if wrapper.ledger.stopped:
            raise SpendCapReached(wrapper.ledger.stopped) from exc
        kind = error_kind(exc)
        if kind is None:
            raise
        if wrapper.entry is None:
            row["outcome"] = "input_error" if kind == "InputError" else "api_error"
            row["invalid_reason"] = kind
            return row
        row["outcome"] = "invalid"
        row["invalid_reason"] = REASON_NAMES.get(kind, kind)
    else:
        result = analysis.result
        for key in ("kcal", "kcal_low", "kcal_high", "protein", "carbs", "fat", "confidence"):
            row[key] = result.get(key)
        row["repairs"] = len(analysis.repairs)
        row["prompt_version"] = analysis.prompt_version
    entry = wrapper.entry
    reply = entry.get("reply") or {}
    usage = reply.get("usage") or {}
    row.update(
        raw_problem=_raw_problem(entry),
        stop_reason=reply.get("stop_reason"),
        usage=usage,
        cost_usd=wrapper.ledger.cost(wrapper.model, reply),
        latency_s=reply.get("latency_s"),
        prompt_cache_hit=bool(usage.get("cache_read_input_tokens")),
        eval_cache_hit=wrapper.hit,
        backend_calls=wrapper.calls,
    )
    return row


# --- Projection -----------------------------------------------------------------


def projected_usd(rows: Sequence[dict], models: Sequence[str], n_plates: int, repeat: int,
                  ceilings: Dict[str, Optional[float]]) -> Dict[str, Optional[float]]:
    """Measured mean cost per call times the planned calls, per model (ceiling where nothing is known)."""
    out = {}
    for model in models:
        known = [r["cost_usd"] for r in rows if r["model"] == model and r.get("cost_usd") is not None]
        per_call = metrics.mean(known) if known else ceilings.get(model)
        out[model] = None if per_call is None else per_call * n_plates * repeat
    return out


def print_projection(label: str, rows: Sequence[dict], models: Sequence[str], n_plates: int, repeat: int,
                     ceilings: Dict[str, Optional[float]]) -> float:
    """Print measured cost per plate and the projected total; return the total."""
    projection = projected_usd(rows, models, n_plates, repeat, ceilings)
    print("%s (%d plates x %d repeat(s)):" % (label, n_plates, repeat))
    for model in models:
        known = [r["cost_usd"] for r in rows if r["model"] == model and r.get("cost_usd") is not None]
        per_plate = metrics.mean(known)
        print("  %-20s measured US$%s per plate, projected US$%s" % (
            model, "n/a" if per_plate is None else "%.5f" % per_plate,
            "n/a" if projection[model] is None else "%.2f" % projection[model]))
    total = sum(v for v in projection.values() if v is not None)
    print("  total projected US$%.2f" % total)
    return total


# --- Main -----------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    """Command-line interface."""
    parser = argparse.ArgumentParser(prog="python -m eval.run", description=__doc__.split("\n\n")[0])
    parser.add_argument("--dataset", choices=("fixture", "n5k", "own"), default="fixture")
    parser.add_argument("--split", choices=("dev", "test"), default="dev")
    parser.add_argument("--models", nargs="+", help="model ids (space or comma separated); default: models.json")
    parser.add_argument("--backend", default="fake",
                        help="fake (offline), api or anthropic (the core's API backend), or module:Factory")
    parser.add_argument("--max-usd", type=float, help="spend cap in US$; required for any non-fake backend")
    parser.add_argument("--limit", type=int, help="first N plates only; prints cost per plate and the full projection")
    parser.add_argument("--repeat", type=int, default=1, help="calls per plate (repeats feed within-plate SD only)")
    parser.add_argument("--final", action="store_true", help="required for --split test")
    parser.add_argument("--reference", help="model for paired comparisons (default: first model)")
    parser.add_argument("--resamples", type=int, default=metrics.N_RESAMPLES)
    parser.add_argument("--run-id")
    parser.add_argument("--data-dir", help="Nutrition5k folder (default data/n5k)")
    parser.add_argument("--own-dir", default=os.environ.get("OWN_MEALS_DIR"), help="own-meals folder (env OWN_MEALS_DIR)")
    parser.add_argument("--cache-dir", default=DEFAULT_CACHE_DIR)
    parser.add_argument("--results-dir", default=DEFAULT_RESULTS_DIR)
    return parser


def _fail(message: str) -> int:
    print("refused: %s" % message, file=sys.stderr)
    return 2


def main(argv: Optional[Sequence[str]] = None, core=None,
         backend_factory: Optional[Callable[[str], object]] = None) -> int:
    """Run the benchmark. ``core`` and ``backend_factory`` are injectable for offline tests."""
    argv = list(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(argv)
    backend_spec = "api" if args.backend == "anthropic" else args.backend
    real = backend_spec != "fake"
    config, pricing = load_json(MODELS_FILE), load_json(PRICING_FILE)
    models = [m for item in (args.models or config["models"]) for m in item.split(",") if m]
    reference = args.reference or models[0]
    if args.split == "test" and not args.final:
        return _fail("--split test needs --final (the test split is run once, after the prompt is frozen)")
    if args.repeat < 1 or (args.limit is not None and args.limit < 1):
        return _fail("--repeat and --limit must be at least 1")
    if reference not in models:
        return _fail("--reference must be one of --models")
    prices = {m: pricing["models"].get(m) for m in models}
    ceilings = {m: metrics.call_ceiling_usd(prices[m], config["input_tokens_ceiling"], config["max_tokens"])
                for m in models}
    if real:
        if not args.max_usd or args.max_usd <= 0:
            return _fail("backend %r spends money: pass --max-usd" % args.backend)
        unpriced = [m for m in models if ceilings[m] is None]
        if unpriced:
            return _fail("no input/output price in pricing.json for %s, so the cap cannot be enforced" % ", ".join(unpriced))
    if core is None:
        try:
            core = load_core()
        except ImportError as exc:
            return _fail("core package not importable from src/ (%s)" % exc)

    try:
        all_plates = datasets.load_plates(args.dataset, args.split, args.data_dir, args.own_dir)
    except (FileNotFoundError, ValueError) as exc:
        return _fail(str(exc))
    if not all_plates:
        return _fail("no plates in %s/%s" % (args.dataset, args.split))
    plates = all_plates[:args.limit] if args.limit else all_plates

    run_id = args.run_id or "%s_%s_%s" % (time.strftime("%Y%m%d-%H%M%S", time.gmtime()), args.dataset, args.split)
    run_meta = {
        "run_id": run_id, "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "dataset": args.dataset, "split": args.split, "final": args.final, "backend": backend_spec,
        "models": [{"id": m, "effort": config["effort"], "max_tokens": config["max_tokens"]} for m in models],
        "reference": reference, "n_plates": len(plates), "n_plates_in_split": len(all_plates),
        "limit": args.limit, "repeat": args.repeat, "seed": metrics.SEED, "sample_salt": datasets.SAMPLE_SALT,
        "resamples": args.resamples, "max_usd": args.max_usd,
        "pricing": {"as_of": pricing["as_of"], "source": pricing["source"]},
        "git_commit": git_commit(), "python": platform.python_version(), "command": public_command(argv),
    }
    if args.split == "test":
        log_path = os.path.join(args.results_dir, TEST_LOG)
        os.makedirs(args.results_dir, exist_ok=True)
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({k: run_meta[k] for k in ("run_id", "created", "dataset", "backend", "n_plates",
                                                          "git_commit", "command")}) + "\n")

    ledger = Ledger(args.max_usd, ceilings, prices, enforce=real)
    wrappers = {}
    for model in models:
        if backend_factory is not None:
            inner = backend_factory(model)
        elif backend_spec == "fake":
            from eval.tests.fakes import FakeBackend
            inner = FakeBackend(model, reply_cls=core.ModelReply, errors=core.errors)
        else:
            inner = core.load_backend(backend_spec, model=model, effort=config["effort"], max_tokens=config["max_tokens"])
        identity = {"backend": backend_spec, "model": model, "effort": config["effort"], "max_tokens": config["max_tokens"]}
        wrappers[model] = CachingBackend(inner, os.path.join(args.cache_dir, args.dataset, model), identity, core, ledger)

    rows: List[dict] = []
    stopped = None
    try:
        for i, plate in enumerate(plates):
            photos = plate.read_photos()
            for model in models:
                for repeat in range(args.repeat):
                    rows.append(score_plate(plate, photos, wrappers[model], core, repeat))
            if real and i + 1 == PROJECTION_AFTER < len(plates):
                total = print_projection("after %d plates" % PROJECTION_AFTER, rows, models, len(plates),
                                         args.repeat, ceilings)
                if total > args.max_usd:
                    ledger.stopped = "projected US$%.2f exceeds the cap US$%.2f" % (total, args.max_usd)
                    raise SpendCapReached(ledger.stopped)
    except SpendCapReached as exc:
        stopped = str(exc)
        print("stopped: %s" % stopped, file=sys.stderr)

    run_meta.update(spent_usd=ledger.spent, stopped=stopped, n_rows=len(rows))
    if backend_spec == "fake":
        run_meta["warning"] = "fake backend: these numbers test the pipeline and say nothing about any model"
    summary = {"run": run_meta}
    summary.update(metrics.summarise(
        rows, [p.kcal for p in plates], models, reference,
        train_mean=datasets.baseline_mean(args.dataset, args.data_dir), resamples=args.resamples,
        split_label_visible=args.dataset == "own"))
    if args.dataset in ("n5k", "fixture"):
        summary["paper_reference"] = {"rows": list(metrics.PAPER_ROWS), "mean_baseline": metrics.PAPER_MEAN_BASELINE}

    run_dir = os.path.join(args.results_dir, run_id)
    os.makedirs(run_dir, exist_ok=True)
    with open(os.path.join(run_dir, "per_plate.jsonl"), "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, sort_keys=True) + "\n")
    atomic_write_json(os.path.join(run_dir, "summary.json"), summary)
    report.write_report(run_dir)
    print(report.console_table(summary))
    print("results: %s" % run_dir)
    if args.limit:
        print_projection("full split projection", rows, models, len(all_plates), args.repeat, ceilings)
    return 3 if stopped else 0


if __name__ == "__main__":
    sys.exit(main())
