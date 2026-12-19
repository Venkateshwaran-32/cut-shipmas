"""Calorie arena: one food photo, several Qwen models, one Daytona sandbox each, in parallel.

    python arena.py photo.jpg [--truth 230] [--models qwen4-max,qwen3.7-plus,qwen3.8-flash]
    python arena.py photo.jpg --local      # same race without Daytona (fallback)

Each sandbox gets the calorie_range package and the photo, installs the OpenAI
SDK, runs ``analyse`` once against its model and prints one JSON line. The
sandboxes are deleted afterwards. Needs DAYTONA_API_KEY and DASHSCOPE_API_KEY.

Built at Daytona HackSprint, 19 Dec 2026.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PKG = ROOT / "src" / "calorie_range"
try:
    DEFAULT_MODELS = json.loads((ROOT / "config" / "qwen.json").read_text())["arena_models"]
except (OSError, ValueError, KeyError):
    DEFAULT_MODELS = ["qwen4-max", "qwen3.7-plus", "qwen3.8-flash"]

RUNNER = r'''
import json, sys, time
sys.path.insert(0, "/home/daytona/work/src")
from calorie_range.analyse import analyse
from calorie_range.qwen_backend import QwenBackend
model, photo = sys.argv[1], sys.argv[2]
t0 = time.monotonic()
try:
    a = analyse([open(photo, "rb").read()], backend=QwenBackend(model=model))
    r = a.result
    print("ARENA_RESULT " + json.dumps({"model": model, "ok": True, "kcal": r.get("kcal"),
        "low": r.get("kcal_low"), "high": r.get("kcal_high"), "confidence": r.get("confidence"),
        "name": r.get("name") or r.get("title"), "cost_usd": a.reply.cost_usd,
        "seconds": round(time.monotonic() - t0, 1)}))
except Exception as e:
    print("ARENA_RESULT " + json.dumps({"model": model, "ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}))
'''


def load_env() -> None:
    for env_file in (ROOT / ".env", ROOT.parent / ".env"):
        if env_file.exists():
            for line in env_file.read_text().splitlines():
                key, sep, value = line.partition("=")
                if sep and value.strip() and not os.environ.get(key.strip()):
                    os.environ[key.strip()] = value.strip()


def parse_result(stdout: str, model: str) -> dict:
    for line in stdout.splitlines():
        if line.startswith("ARENA_RESULT "):
            return json.loads(line[len("ARENA_RESULT "):])
    return {"model": model, "ok": False, "error": "no result line: " + stdout[-300:]}


def run_in_sandbox(daytona, model: str, photo: Path) -> dict:
    from daytona.v0 import CreateSandboxFromSnapshotParams, FileUpload

    started = time.monotonic()
    sandbox = daytona.create(CreateSandboxFromSnapshotParams(language="python"))
    try:
        uploads = [FileUpload(source=f.read_bytes(), destination="work/src/calorie_range/" + f.name)
                   for f in PKG.glob("*.py")]
        uploads.append(FileUpload(source=(ROOT / "config" / "qwen.json").read_bytes(), destination="work/config/qwen.json"))
        uploads.append(FileUpload(source=photo.read_bytes(), destination="work/" + photo.name))
        uploads.append(FileUpload(source=RUNNER.encode(), destination="work/run_one.py"))
        sandbox.fs.upload_files(uploads)
        sandbox.process.exec("pip install -q openai >/dev/null 2>&1", timeout=120)
        response = sandbox.process.exec(
            "cd /home/daytona/work && python run_one.py %s %s" % (model, photo.name),
            env={"DASHSCOPE_API_KEY": os.environ["DASHSCOPE_API_KEY"]}, timeout=180,
        )
        result = parse_result(response.result or "", model)
        result["sandbox"] = sandbox.id[:8]
    finally:
        try:
            daytona.delete(sandbox)
        except Exception:
            pass
    result["total_s"] = round(time.monotonic() - started, 1)
    return result


def run_local(model: str, photo: Path) -> dict:
    sys.path.insert(0, str(ROOT / "src"))
    from calorie_range.analyse import analyse
    from calorie_range.qwen_backend import QwenBackend

    started = time.monotonic()
    try:
        analysis = analyse([photo.read_bytes()], backend=QwenBackend(model=model))
        r = analysis.result
        out = {"model": model, "ok": True, "kcal": r.get("kcal"), "low": r.get("kcal_low"),
               "high": r.get("kcal_high"), "confidence": r.get("confidence"),
               "cost_usd": analysis.reply.cost_usd}
    except Exception as exc:
        out = {"model": model, "ok": False, "error": "%s: %s" % (type(exc).__name__, str(exc)[:200])}
    out["total_s"] = round(time.monotonic() - started, 1)
    return out


def dry_run(models: list, photo: Path, local: bool) -> None:
    """Build the exact request each model would get and print the plan. No network."""
    sys.path.insert(0, str(ROOT / "src"))
    from calorie_range.analyse import prepare_photos
    from calorie_range.backends import ModelRequest
    from calorie_range.prompt import build_prompt
    from calorie_range.qwen_backend import DEFAULT_BASE_URL, PRICES, QwenBackend
    from calorie_range.schema import model_schema

    images = prepare_photos([photo.read_bytes()])
    prompt = build_prompt(len(images), "", ())
    req = ModelRequest(system=prompt.system, user=prompt.user, images=tuple(images), schema=model_schema())
    print("DRY RUN: nothing is sent. Endpoint: %s" % os.environ.get("QWEN_BASE_URL", DEFAULT_BASE_URL))
    print("Photo: %s (%s, %d KB)   Prompt version: %s" % (
        photo.name, images[0].media_type, len(images[0].b64) * 3 // 4 // 1024, prompt.version))
    for model in models:
        body = QwenBackend(model=model).build_request(req)
        rate = PRICES.get(model)
        print("  %-14s -> %s | %d messages | system %d chars | json mode | price in/out per 1M: %s" % (
            model, "local thread" if local else "own Daytona sandbox", len(body["messages"]),
            len(body["messages"][0]["content"]), "$%s / $%s" % rate if rate else "unknown"))
    for key in ("DASHSCOPE_API_KEY", "DAYTONA_API_KEY"):
        print("  %s: %s" % (key, "set" if os.environ.get(key) else "MISSING"))


def table(results: list, truth: int | None) -> str:
    rows = ["| Model | Estimate | Range | Truth in range? | Confidence | Cost (USD) | Time |",
            "|---|---|---|---|---|---|---|"]
    for r in results:
        if not r.get("ok"):
            rows.append("| %s | FAILED: %s | | | | | %ss |" % (r["model"], r.get("error", "?"), r.get("total_s", "?")))
            continue
        inside = "n/a"
        if truth is not None and r.get("low") is not None:
            inside = "YES" if r["low"] <= truth <= r["high"] else "no"
        cost = "%.5f" % r["cost_usd"] if r.get("cost_usd") is not None else "?"
        rows.append("| %s | %s kcal | %s to %s | %s | %s | %s | %ss |" % (
            r["model"], r.get("kcal"), r.get("low"), r.get("high"), inside, r.get("confidence"),
            cost, r.get("total_s")))
    if truth is not None:
        rows.append("\nLabel says: %d kcal" % truth)
    return "\n".join(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("photo", type=Path)
    parser.add_argument("--truth", type=int, help="calories from the pack label")
    parser.add_argument("--models", default=",".join(DEFAULT_MODELS))
    parser.add_argument("--local", action="store_true", help="skip Daytona, run here")
    parser.add_argument("--dry-run", action="store_true", help="build every request, call nothing, no keys needed")
    parser.add_argument("--alook", action="store_true", help="also post the table to an Alook room (ALOOK_WEBHOOK_URL)")
    parser.add_argument("--json", action="store_true", help="print results as JSON (used by server.py)")
    args = parser.parse_args()
    load_env()
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    if args.dry_run:
        dry_run(models, args.photo, args.local)
        return
    missing = [k for k in ("DASHSCOPE_API_KEY",) + (() if args.local else ("DAYTONA_API_KEY",))
               if not os.environ.get(k)]
    if missing:
        sys.exit("Missing %s in .env (see .env.example). Try --dry-run to check everything else." % ", ".join(missing))
    started = time.monotonic()
    if args.local:
        with ThreadPoolExecutor(len(models)) as pool:
            results = list(pool.map(lambda m: run_local(m, args.photo), models))
    else:
        from daytona import Daytona

        daytona = Daytona().v0
        with ThreadPoolExecutor(len(models)) as pool:
            results = list(pool.map(lambda m: run_in_sandbox(daytona, m, args.photo), models))
    if args.json:
        print(json.dumps({"results": results, "truth": args.truth}))
        return
    print(table(results, args.truth))
    if args.alook:
        from integrations import alook

        print("Alook:", "posted" if alook.post(table(results, args.truth), args.photo.name) else "skipped (no ALOOK_WEBHOOK_URL)")
    print("\nWall clock: %.1fs for %d models in parallel" % (time.monotonic() - started, len(models)))


if __name__ == "__main__":
    main()
