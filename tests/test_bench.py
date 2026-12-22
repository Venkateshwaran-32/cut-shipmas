import json
from pathlib import Path

import arena
import bench
from bench import summarize


def test_summary_counts_inside_confident_miss_and_medians():
    rows = [
        {"contestant": "x", "ok": True, "kcal": 100, "low": 90, "high": 110, "label_kcal": 105,
         "confidence": "high", "cost_usd": 0.2, "seconds": 2},
        {"contestant": "x", "ok": True, "kcal": 100, "low": 95, "high": 105, "label_kcal": 120,
         "confidence": "high", "cost_usd": None, "seconds": 4},
        {"contestant": "x", "ok": False},
    ]
    x = summarize(rows, ["x"])[0]
    assert (x["n_run"], x["n_failed"], x["inside"], x["confident_miss"]) == (2, 1, 1, 1)
    assert x["median_width_pct"] == 15.0
    assert x["median_ape_pct"] == 10.714
    assert x["total_cost_usd"] is None
    assert x["median_seconds"] == 3.0


def test_summary_tolerates_missing_values_and_registry_fields():
    x = summarize([{"contestant": "openai", "ok": True}], ["openai"])[0]
    assert x["n_run"] == 1
    assert x["n_photos"] == 0
    assert x["label"] == arena.BY_ID["openai"]["label"]
    assert x["runs_on"] == "cloud"


def test_null_label_and_missing_photo_are_skipped(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "set"
    folder.mkdir()
    (folder / "labels.json").write_text(json.dumps([
        {"photo": "null.jpg", "label_kcal": None},
        {"photo": "missing.jpg", "label_kcal": 4},
    ]))
    monkeypatch.setattr(bench, "ROOT", tmp_path)
    bench.run(folder, only=["openai"])
    assert "label_kcal is null" in capsys.readouterr().out


def test_failed_pair_is_retried_and_replaced(tmp_path, monkeypatch):
    folder = tmp_path / "set"
    folder.mkdir()
    (folder / "x.jpg").write_bytes(b"photo")
    (folder / "labels.json").write_text(json.dumps([{"photo": "x.jpg", "name": "Snack", "label_kcal": 100}]))
    monkeypatch.setattr(bench, "ROOT", tmp_path)
    result_path = tmp_path / "bench" / "results.json"
    result_path.parent.mkdir()
    result_path.write_text(json.dumps({"rows": [{"photo": "x.jpg", "contestant": "openai", "ok": False, "error": "old"}]}))
    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    monkeypatch.setattr(arena, "run_one", lambda cid, photo: {"model": cid, "ok": True, "kcal": 100, "low": 90, "high": 110, "total_s": 1})
    bench.run(folder, only=["openai"])
    rows = json.loads(result_path.read_text())["rows"]
    assert len(rows) == 1 and rows[0]["ok"] is True


def test_only_unknown_id_is_error(tmp_path):
    (tmp_path / "labels.json").write_text("[]")
    try:
        bench.run(tmp_path, only=["unknown"])
    except SystemExit as exc:
        assert "Unknown contestant" in str(exc)
    else:
        raise AssertionError("unknown id should fail")
