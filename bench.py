"""Run configured contestants against pack label benchmark photos."""
from __future__ import annotations

import argparse
import json
import statistics
import tempfile
import time
from pathlib import Path

import arena

ROOT = Path(__file__).resolve().parent


def median(values: list[float]) -> float | None:
    """Return a rounded median, or None for an empty list."""
    return round(statistics.median(values), 3) if values else None


def summarize(rows: list[dict], ids: list[str]) -> list[dict]:
    """Build robust per contestant benchmark summaries."""
    summaries = []
    for contestant_id in ids:
        contestant = arena.BY_ID.get(contestant_id, {})
        own_rows = [row for row in rows if row.get("contestant") == contestant_id]
        successful = [row for row in own_rows if row.get("ok")]
        valid_ranges = [row for row in successful if all(row.get(key) is not None for key in ("low", "high", "kcal"))]
        valid_labels = [row for row in valid_ranges if row.get("label_kcal") not in (None, 0)]
        inside = sum(row["low"] <= row["label_kcal"] <= row["high"] for row in valid_labels)
        misses = sum(row.get("confidence") == "high" and not (row["low"] <= row["label_kcal"] <= row["high"])
                     for row in valid_labels)
        widths = [100 * (row["high"] - row["low"]) / row["kcal"] for row in valid_ranges if row["kcal"]]
        errors = [100 * abs(row["kcal"] - row["label_kcal"]) / row["label_kcal"] for row in valid_labels]
        costs = [row.get("cost_usd") for row in successful]
        summaries.append({
            "contestant": contestant_id,
            "label": contestant.get("label", contestant_id),
            "runs_on": contestant.get("runs_on", "unknown"),
            "n_photos": len({row.get("photo") for row in own_rows if row.get("photo") is not None}),
            "n_run": len(successful),
            "n_failed": len(own_rows) - len(successful),
            "inside": inside,
            "confident_miss": misses,
            "median_width_pct": median(widths),
            "median_ape_pct": median(errors),
            "total_cost_usd": round(sum(costs), 8) if costs and all(value is not None for value in costs) else None,
            "median_seconds": median([row["seconds"] for row in successful if row.get("seconds") is not None]),
        })
    return summaries


def save_results(path: Path, rows: list[dict]) -> None:
    """Atomically save rows and their summaries."""
    payload = {"rows": rows, "summary": summarize(rows, sorted({row.get("contestant") for row in rows if row.get("contestant")}))}
    path.parent.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temp_path = Path(handle.name)
        handle.write(json.dumps(payload, indent=2) + "\n")
    temp_path.replace(path)


def run(folder: Path, dry_run: bool = False, only: list[str] | None = None, force: bool = False) -> None:
    """Run benchmark pairs and save each completed photo atomically."""
    label_path = folder / "labels.json"
    if dry_run and not label_path.exists():
        label_path = folder / "labels.example.json"
    if not label_path.exists():
        raise SystemExit("Missing %s (copy labels.example.json and enter real label values)" % (folder / "labels.json"))
    labels = json.loads(label_path.read_text())
    if only:
        unknown = [value for value in only if value not in arena.BY_ID]
        if unknown:
            raise SystemExit("Unknown contestant id(s): " + ", ".join(unknown))
    ids = only or [item["id"] for item in arena.REGISTRY if arena.availability(item)[0]]
    ids = [value for value in ids if arena.availability(arena.BY_ID[value])[0]]
    output = ROOT / "bench" / "results.json"
    old = json.loads(output.read_text()) if output.exists() and not force else {"rows": []}
    rows = list(old.get("rows", []))
    for item in labels:
        photo_name = item.get("photo", "")
        label_kcal = item.get("label_kcal")
        photo = folder / photo_name
        if label_kcal is None:
            print("Warning: skipping %s because label_kcal is null" % photo_name)
            continue
        if not photo.is_file():
            print("Warning: skipping %s because photo file is missing" % photo)
            continue
        completed = {(row.get("photo"), row.get("contestant")) for row in rows if row.get("ok")}
        pending = [value for value in ids if force or (photo_name, value) not in completed]
        if dry_run or not pending:
            continue
        for contestant_id in pending:
            started = time.monotonic()
            result = arena.run_one(contestant_id, photo)
            row = {
                "photo": photo_name,
                "contestant": contestant_id,
                "name": item.get("name"),
                "label_kcal": label_kcal,
                **result,
                "seconds": result.get("total_s", round(time.monotonic() - started, 3)),
            }
            rows = [existing for existing in rows if not (
                existing.get("photo") == photo_name and existing.get("contestant") == contestant_id
            )]
            rows.append(row)
        save_results(output, rows)
    if not dry_run:
        save_results(output, rows)
        print("Wrote %s" % output)
    else:
        print("Dry run: %d photos, %d available contestants, no calls" % (len(labels), len(ids)))


def main() -> None:
    """Parse benchmark command line options."""
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--only", nargs="+")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    arena.load_env()
    run(args.folder, args.dry_run, args.only, args.force)


if __name__ == "__main__":
    main()
