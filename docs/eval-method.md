# Eval method

The question: **how far off is the estimate, does the range contain the truth, does "high confidence" mean anything, and what does each model cost per meal?**

Code: [`eval/`](../eval/). Commands: [eval/README.md](../eval/README.md).

## Datasets

| Set | What | Ground truth | Size | Stored in this repo |
|---|---|---|---|---|
| Nutrition5k dev | Plates from the official RGB train split | Dish totals (calories, mass, fat, carbs, protein) computed from weighed ingredients and USDA nutrient data | 50 plates | Dish ID, plate-group ID, image size and md5 (`eval/manifests/n5k_dev.csv`) |
| Nutrition5k test | Plates from the official RGB test split | Same | 150 plates | Same (`eval/manifests/n5k_test.csv`) |
| Own label-checked meals | Packaged foods from my own log | Label energy times the share eaten | TODO(result: n) | No. Aggregates only |

**Sampling** (`python -m eval.fetch_n5k sample`):

1. Pool: the dish IDs of the split that have an overhead RGB image in the dataset's bucket.
2. Excluded, with the reason listed in `eval/manifests/n5k_exclusions.csv`: no metadata row, total mass under 10 g, under 10 kcal, or more than 9.5 kcal per gram.
3. Repeat scans count once. Nutrition5k stores incremental scans of one plate as separate dishes. Walking the IDs in time order, a dish joins the previous dish's group when its set of (ingredient, grams) contains the previous dish's set. One scan per group is kept: the latest, which is the most complete plate.
4. Groups are drawn in `sha256("20261217:" + group id)` order: the first 150 from the test split, the first 50 from the train split. (A fallback, `--dev-from test`, draws dev from the test split instead with no plate group in both; it is not the default.)

The model sees photo bytes only (plus the note, for own meals): no dish IDs, file names or paths. Every eval call is a first pass, with no answers.

**Own meals.** The README table counts only meals that meet a strict rule: the whole pack was eaten, and the label was not shown to the model. Anything else (part of a pack, a shared plate, home cooking) stays out of it, because its truth is itself a guess. The loader is more general: it also accepts per-serving and weighed per-100 g labels with a portion fraction (truth = label value times fraction), and meals whose label is visible in a photo. `report.md` shows label-visible and label-hidden meals as separate groups. The note column is sent to the model as the user's note, as in the app, and never holds the label numbers.

## Split and freezing

- **Dev split:** used to read the misses and change the prompt.
- **Test split:** run once per model after the prompt is frozen. The runner refuses `--split test` without `--final`, and appends every test run (run id, date, dataset, backend, n, git commit, command) to `eval/results/test_runs.jsonl` before it starts, so a rerun is visible. Only test-split numbers appear in the README.

Tuning on the test split would make the numbers look better than they are, so the test split is never inspected before the final run.

## Models

Same prompt, same schema, same images: `claude-haiku-5-5`, `claude-sonnet-5-5`, `claude-opus-5-5`, `claude-fable-5-2`. Every model gets the same pinned effort (`medium`) and `max_tokens` (16,000), set in [`eval/models.json`](../eval/models.json); no other request settings are sent. All models are used zero-shot: no fine-tuning and no examples from the dataset in the prompt. Nutrition5k has been public since 2021, so whether it appeared in any model's pre-training is unknown. That is one more reason the paper rows are a reference, not a head-to-head.

## Metrics

Accuracy uses each plate's first response, when it is valid: `analyse()` returned a result. Extra calls from `--repeat` feed repeatability only.

| Metric | Definition | Why |
|---|---|---|
| Calorie MAE | Mean of \|estimate - truth\| in kcal | The plain error |
| MAE as % of mean (headline) | 100 x sum of \|estimate - truth\| / sum of truth, over the same plates | Same definition as the Nutrition5k paper (Table 3), so the reference rows are comparable in kind |
| Median per-plate % error | Median over plates of 50 kcal or more of 100 x \|estimate - truth\| / truth | Secondary, and not comparable with the paper. Per-plate percentages blow up on very small plates, hence the 50 kcal floor |
| Baselines | Always predict one number: (a) the train-split mean, Nutrition5k's definition, computed over the train split after the same exclusions; (b) the mean of the plates being scored, recomputed inside every resample | Any model must beat both. (b) is in-sample, so it flatters the baseline. The paper's own mean baseline (150.8 kcal, 60.2%) is kept in `summary.json` for reference |
| Bias | Mean of estimate - truth | Does a model run high or low? |
| Range coverage | Share of plates where `kcal_low <= truth <= kcal_high`; misses above and below counted separately | Is the range honest? |
| Range width | Median over plates of (`kcal_high` - `kcal_low`) / `kcal`; the median width in kcal is in `report.md` | A range that is always huge covers everything and says nothing. Coverage is always reported next to width |
| Calibration | MAE % and coverage per `confidence` level, plus the Spearman correlation between level and absolute error | Does "high" mean more accurate? A level with fewer than 10 meals shows its count only; with fewer than 20 it is shown but no claim is made |
| Macro MAE | MAE and MAE % for protein, carbs and fat, where the truth has them | Secondary |
| Invalid outputs | Raw: share of first replies that fail a strict check before the clamp (refusal, cut off, tool call, JSON wrapped in prose or a fence, unparseable, wrong schema, range not holding `kcal`, status and question disagreeing). After the clamp: share with no usable result | Counted, never silently dropped. A wrapped but repairable reply is scored, and still counted as raw-invalid |
| API errors | Timeouts, an unreachable API, API status errors: no reply came back | Reported as a count, not scored and not counted as invalid outputs. They are not cached, so resuming the run retries them |
| Cost per meal | Each reply's token usage (input, output, cache writes, cache reads) times the prices in [`eval/pricing.json`](../eval/pricing.json), which records its date and source; the mean over every reply that came back, valid or not | The money side of the trade-off |
| Latency | p50 and p90 wall-clock time per call at concurrency 1, excluding replies that hit the API's prompt cache | Secondary |
| Repeatability | With `--repeat`: the within-plate standard deviation of `kcal` across identical calls | How much one model's answer moves on its own |

The range check is the same idea as backtesting a value-at-risk model: count how often reality falls outside the stated band, and check that the band isn't just wide.

## Uncertainty

Every metric is reported as a value, a 95% interval and n. Intervals are percentile bootstrap intervals over plates (10,000 resamples, fixed seed 20261217); rates such as coverage and invalid-output shares use Wilson intervals. Model comparisons are **paired**: model minus a reference model on the plates valid for both, with the bootstrap run on the per-plate differences.

## Reproducing

- The test-split command is in [eval/README.md](../eval/README.md); it reruns every model, or one with `--models`.
- Replies are cached per backend, model, effort, `max_tokens`, prompt hash, schema hash, image hashes and repeat (`eval/cache/`, git-ignored). A rerun serves cached replies for free and recomputes every metric.
- Each `summary.json` records the run id, date, dataset, split, backend, model IDs with effort and `max_tokens`, n, sampling salt, bootstrap seed and resamples, spend cap and spend, the pricing date and source, git commit, Python version, prompt versions and the command (local folder arguments removed). Per-plate rows stay in the git-ignored `per_plate.jsonl`.

## Budget

Any backend other than the offline fake needs `--max-usd`. The ledger counts every reply the run uses, cached or new, and charges a reply of unknown cost at the per-call ceiling (an 8,000-token input plus a full `max_tokens` output at listed prices). The run stops before any call whose ceiling could pass the cap, and after the first 10 plates if the projected total passes it. `--limit N` prints the measured cost per plate and the projection for the full split. The documented four-model test command uses a US$45 cap.

## What this eval does not measure

- The question loop (no one answers questions during the eval).
- Real-world phone photos of non-Western food, beyond the small own-meal set.
- Whether people log more honestly with a range than with one number.
- Whether a real model resists printed instructions in a photo. That is a separate recorded run: see [SECURITY.md](SECURITY.md).
