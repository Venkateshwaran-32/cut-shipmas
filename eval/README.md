# eval

Benchmark harness for the calorie-range step. What is measured and why: [docs/eval-method.md](../docs/eval-method.md).

Run everything from the repository root. Python 3.9 or later, standard library only.

## Offline check (free)

```bash
python -m unittest discover -s eval/tests -t .
python -m eval.run --dataset fixture --backend fake
```

The fixture is a synthetic mini Nutrition5k plus three synthetic own meals. The fake backend checks the pipeline only; its numbers say nothing about any model.

## Nutrition5k data (downloads, one approval per stage)

| Stage | Command | What it fetches |
|---|---|---|
| 1. Metadata | `python -m eval.fetch_n5k metadata` | 7 files, 2,437,100 bytes |
| 2. Sample | `python -m eval.fetch_n5k sample --dry-run`, then without `--dry-run` | The image listing only. Prints exclusions, plate-group sizes and the exact image bytes; writes `eval/manifests/n5k_{dev,test}.csv` |
| 3. Images | `python -m eval.fetch_n5k images --dry-run`, then `--max-bytes N` | The sampled overhead photos (about 83 MB for 200 plates) |

Files land in `data/n5k/` (git-ignored) and each one is checked against the bucket's md5. The full dataset archive is never requested.

Sampling: test = 150 plates from the official RGB test split, dev = 50 from the train split. Dishes with no metadata row, under 10 g, under 10 kcal or above 9.5 kcal per gram are excluded and listed in `eval/manifests/n5k_exclusions.csv`. Repeat scans of one plate count once. Plates are drawn in `sha256("20261217:" + group)` order.

## Model runs (these spend money)

```bash
python -m eval.run --dataset n5k --split dev --models claude-haiku-5-5 --backend api --max-usd 1 --limit 10
python -m eval.run --dataset n5k --split test --backend api --max-usd 45 --final
```

- Any backend other than `fake` needs `--max-usd`. The run stops (exit 3) before a call that could pass the cap, and after the first 10 plates if the projected total passes it. `--limit N` prints the measured cost per plate and the projection for the full split.
- `--split test` needs `--final`; every test run is logged in `eval/results/test_runs.jsonl`.
- `--repeat 3 --limit 30` measures how much one model's estimate moves between identical calls.
- Replies are cached in `eval/cache/` (git-ignored). A rerun resumes: cached replies cost nothing, API errors are retried, metrics recompute from the cache.
- Models, the pinned effort and `max_tokens`: `models.json`. Prices and their source: `pricing.json`; check them against the live pricing page before a paid run.
- The model sees photo bytes only: no dish ids, file names or paths.

## Own label-checked meals

Point `OWN_MEALS_DIR` (or `--own-dir`) at a folder outside the repo holding `meals.csv` and `photos/`:

| Column | Meaning |
|---|---|
| `meal_id` | Any unique id |
| `photos` | File names inside `photos/`, separated by `;` |
| `kcal_label` | Labelled energy of the reference amount (required) |
| `protein_g`, `carbs_g`, `fat_g` | Optional, same reference amount |
| `label_basis` | `whole_pack`, `per_serving` or `per_100g_weighed` |
| `portion_fraction` | Share of the reference amount eaten (default 1); truth = label x fraction |
| `label_visible_in_photo` | `true` or `false`; reported as separate groups |
| `note` | Sent to the model as the user's note, as in the app; never put the label numbers here |
| `split` | `dev` or `test`; blank = fixed hash assignment |

```bash
python -m eval.run --dataset own --split test --final --backend api --max-usd 2 --models claude-sonnet-5-5
```

Only aggregates reach `summary.json`; the meal ids and per-meal numbers stay in the git-ignored `per_plate.jsonl`.

## Outputs

`eval/results/<run>/` holds `summary.json` (every metric as value, 95% interval and n, plus run settings), `report.md`, `chart_error_vs_cost.svg`, `chart_confidence.svg` and the git-ignored `per_plate.jsonl`. Re-render with `python -m eval.report eval/results/<run>`.

## Before publishing

```bash
PCR_SCRUB_PRIVATE=<private list kept outside the repo> python3 tools/scrub.py
```

It scans every publishable file for generic patterns (`tools/scrub_patterns.txt`) and private strings, checks image metadata, and flags files that must stay local. Exit 1 means something needs a look.
