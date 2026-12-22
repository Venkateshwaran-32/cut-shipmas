"""Run configured calorie contestants against one food photo."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
REGISTRY = json.loads((ROOT / "config" / "contestants.json").read_text())
BY_ID = {item["id"]: item for item in REGISTRY}
DEFAULT_MODELS = [item["id"] for item in REGISTRY]
_LOCAL_PROBE_CACHE = {}


def load_env() -> None:
    """Load missing values from the repository environment files."""
    for env_file in (ROOT / ".env", ROOT.parent / ".env"):
        if not env_file.exists():
            continue
        for line in env_file.read_text().splitlines():
            key, separator, value = line.partition("=")
            name = key.strip()
            if separator and value.strip() and not os.environ.get(name):
                os.environ[name] = value.strip()


def availability(contestant: dict) -> tuple[bool, str]:
    """Return whether a contestant can be called and why."""
    if contestant["provider"] == "local":
        base_url = os.environ.get("LOCAL_BASE_URL", contestant.get("base_url", "http://localhost:1234/v1"))
        now = time.monotonic()
        cached = _LOCAL_PROBE_CACHE.get(base_url)
        if cached and now - cached[0] < 10:
            return cached[1]
        try:
            with urlopen(base_url.rstrip("/") + "/models", timeout=1):
                result = (True, "local model server ready")
        except Exception:
            result = (False, "No local model server at " + base_url)
        _LOCAL_PROBE_CACHE[base_url] = (now, result)
        return result
    env_name = contestant.get("api_key_env")
    if env_name and os.environ.get(env_name):
        return True, "key set"
    return False, (env_name + " is not set") if env_name else "not configured"


def _decorate(contestant: dict, result: dict) -> dict:
    """Add registry identity fields to a race result."""
    return {**result, "label": contestant["label"], "runs_on": contestant["runs_on"]}


def run_one(contestant_id: str, photo: Path, api_key: str | None = None, timeout_s: float = 240) -> dict:
    """Run one contestant and return a safe result record."""
    contestant = BY_ID[contestant_id]
    started = time.monotonic()
    try:
        sys.path.insert(0, str(ROOT / "src"))
        from calorie_range import analyse
        if contestant["provider"] == "qwen":
            from calorie_range.qwen_backend import QwenBackend
            backend = QwenBackend(model=contestant["model"])
        else:
            from calorie_range.openai_backend import OpenAIBackend
            backend = OpenAIBackend(
                model=contestant["model"],
                api_key_env=contestant.get("api_key_env", ""),
                api_key=api_key,
                base_url=contestant.get("base_url"),
                local=contestant["provider"] == "local",
            )
        if timeout_s == 240:
            analysis = analyse([Path(photo).read_bytes()], backend=backend)
        else:
            analysis = analyse([Path(photo).read_bytes()], backend=backend, timeout_s=timeout_s)
        result = analysis.result
        out = {
            "model": contestant_id,
            "ok": True,
            "kcal": result.get("kcal"),
            "low": result.get("kcal_low"),
            "high": result.get("kcal_high"),
            "confidence": result.get("confidence"),
            "name": result.get("title") or result.get("name"),
            "cost_usd": analysis.reply.cost_usd,
            "usage": analysis.reply.usage,
        }
    except Exception as exc:
        out = {"model": contestant_id, "ok": False, "error": "%s: %s" % (type(exc).__name__, str(exc)[:200])}
    out["total_s"] = round(time.monotonic() - started, 3)
    return _decorate(contestant, out)


def run_daytona(contestant_id: str, photo: Path, daytona) -> dict:
    """Run a Qwen contestant inside its Daytona sandbox."""
    if BY_ID[contestant_id]["provider"] != "qwen":
        return run_one(contestant_id, photo)
    started = time.monotonic()
    try:
        from daytona.v0 import CreateSandboxFromSnapshotParams, FileUpload
        contestant = BY_ID[contestant_id]
        sandbox = daytona.create(CreateSandboxFromSnapshotParams(language="python"))
        try:
            package = ROOT / "src" / "calorie_range"
            files = [FileUpload(source=path.read_bytes(), destination="work/src/calorie_range/" + path.name)
                     for path in package.glob("*.py")]
            runner = (
                "import json\nfrom pathlib import Path\nimport sys\n"
                "sys.path.insert(0, '/home/daytona/work/src')\n"
                "from calorie_range import analyse\n"
                "from calorie_range.qwen_backend import QwenBackend\n"
                "photo = Path('/home/daytona/work/photo').read_bytes()\n"
                "analysis = analyse([photo], backend=QwenBackend(model=%r))\n"
                "result = analysis.result\n"
                "print(json.dumps({"
                "'kcal': result.get('kcal'), 'kcal_low': result.get('kcal_low'), "
                "'kcal_high': result.get('kcal_high'), 'confidence': result.get('confidence'), "
                "'name': result.get('title') or result.get('name'), "
                "'cost_usd': analysis.reply.cost_usd, 'usage': analysis.reply.usage}))\n"
            ) % contestant["model"]
            files.extend([
                FileUpload(source=photo.read_bytes(), destination="work/photo"),
                FileUpload(source=runner.encode(), destination="work/run.py"),
            ])
            sandbox.fs.upload_files(files)
            sandbox.process.exec("pip install -q openai", timeout=120)
            response = sandbox.process.exec(
                "cd /home/daytona/work && python run.py",
                env={"DASHSCOPE_API_KEY": os.environ["DASHSCOPE_API_KEY"]}, timeout=180,
            )
            output = json.loads(response.result or "{}")
            result = {
                "model": contestant_id,
                "ok": True,
                "kcal": output.get("kcal"),
                "low": output.get("kcal_low"),
                "high": output.get("kcal_high"),
                "confidence": output.get("confidence"),
                "name": output.get("title") or output.get("name"),
                "cost_usd": output.get("cost_usd"),
                "usage": output.get("usage"),
            }
        finally:
            try:
                daytona.delete(sandbox)
            except Exception:
                pass
    except Exception as exc:
        result = {"model": contestant_id, "ok": False, "error": "%s: %s" % (type(exc).__name__, str(exc)[:200])}
    result["total_s"] = round(time.monotonic() - started, 3)
    return _decorate(BY_ID[contestant_id], result)


def table(results: list[dict], truth: int | None) -> str:
    """Render race results as a Markdown table."""
    rows = ["| Model | Estimate | Range | Truth in range? | Confidence | Cost | Time |",
            "|---|---|---|---|---|---|---|"]
    for result in results:
        label = result.get("label", result.get("model", "?"))
        if not result.get("ok"):
            rows.append("| %s | FAILED: %s | | | | | %ss |" % (label, result.get("error", "?"), result.get("total_s", "?")))
            continue
        inside = "n/a"
        if truth is not None and result.get("low") is not None and result.get("high") is not None:
            inside = "YES" if result["low"] <= truth <= result["high"] else "no"
        cost = "%.5f" % result["cost_usd"] if result.get("cost_usd") is not None else "?"
        rows.append("| %s | %s kcal | %s to %s | %s | %s | %s | %ss |" % (
            label, result.get("kcal"), result.get("low"), result.get("high"), inside,
            result.get("confidence"), cost, result.get("total_s"),
        ))
    if truth is not None:
        rows.append("\nLabel says: %d kcal" % truth)
    return "\n".join(rows)


def main() -> None:
    """Parse arguments and run the selected contestants."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("photo", type=Path)
    parser.add_argument("--truth", type=int)
    parser.add_argument("--models", default=",".join(DEFAULT_MODELS))
    parser.add_argument("--daytona", action="store_true")
    parser.add_argument("--local", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--alook", action="store_true")
    args = parser.parse_args()
    load_env()
    ids = [value.strip() for value in args.models.split(",") if value.strip()]
    unknown = [value for value in ids if value not in BY_ID]
    if unknown:
        parser.error("unknown contestant id(s): " + ", ".join(unknown))
    available = [value for value in ids if availability(BY_ID[value])[0]]
    if args.dry_run:
        print(json.dumps({"contestants": ids, "available": available, "calls": False}))
        return
    started = time.monotonic()
    if args.daytona and available:
        if not os.environ.get("DAYTONA_API_KEY"):
            sys.exit("DAYTONA_API_KEY is not set")
        from daytona import Daytona
        daytona = Daytona().v0
        runner = lambda value: run_daytona(value, args.photo, daytona)
    else:
        runner = lambda value: run_one(value, args.photo)
    with ThreadPoolExecutor(max_workers=max(1, len(available))) as pool:
        results = list(pool.map(runner, available))
    if args.json:
        print(json.dumps({"results": results, "truth": args.truth}))
        return
    print(table(results, args.truth))
    print("\nWall clock: %.1fs for %d models in parallel" % (time.monotonic() - started, len(results)))


if __name__ == "__main__":
    main()
