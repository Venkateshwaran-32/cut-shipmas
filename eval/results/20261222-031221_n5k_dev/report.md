# Eval report: 20261222-031221_n5k_dev

Dataset `n5k`, split `dev`, 2 plates (of 50 in the split). Backend `eval.local_factory:Local`, effort `medium`, max_tokens 16000. Created 2026-12-22T03:12:21Z. Prompt version b46451562b81. Prices as of 2026-12-17. Seed 20261217, 10000 bootstrap resamples, 95% intervals in brackets. Spent US$0.00 of a US$0.01 cap. Commit da97d0e524ed956bd5396d83c5e5f759f1571754.

Command: `python -m eval.run --dataset n5k --split dev --models google/gemma-4-e4b --backend eval.local_factory:Local --max-usd 0.01 --limit 2`

## Results

| Model | Calorie MAE (kcal) | MAE as % of mean | Truth inside the range | Median range width | Cost per meal | Valid / n |
|---|---|---|---|---|---|---|
| `google/gemma-4-e4b` | 151.5 (122.5 to 180.5) | 49.9% (33.8 to 73.9) | 0.0% (0.0 to 65.8) | 170 kcal (0.37 x estimate) | US$0 | 2 / 2 |
| Always predict the train-split mean (baseline) | 81.6 (22.6 to 140.6) | 26.9% (9.2 to 38.8) | n/a | n/a | n/a | 2 |
| Always predict the mean of these plates (baseline) | 59.0 (0.0 to 59.0) | 19.5% (0.0 to 19.5) | n/a | n/a | n/a | 2 |
| Nutrition5k paper, 2D direct prediction (trained on this dataset) | 70.6 | 26.1% | n/a | n/a | n/a | paper's test set |
| Nutrition5k paper, 2D + depth (trained on this dataset) | 47.6 | 18.8% | n/a | n/a | n/a | paper's test set |

Accuracy uses valid first responses only; invalid outputs are counted below, never dropped silently.

![Calorie error vs cost per meal](chart_error_vs_cost.svg)

## Secondary metrics

| Model | Median per-plate error, plates of 50 kcal or more | Bias (kcal) | Misses above / below | Spearman, confidence vs abs error | Protein / carbs / fat MAE (g) |
|---|---|---|---|---|---|
| `google/gemma-4-e4b` | 53.8% (33.8 to 73.9) | 151.5 (122.5 to 180.5) | 0 / 2 | n/a | 24.7 / 12.2 / 12.8 |

## Calibration: is high confidence right more often?

`google/gemma-4-e4b`

| Confidence | Meals | MAE as % of mean | Truth inside the range |
|---|---|---|---|
| high | 0 | n below 10 | n below 10 |
| medium | 2 | n below 10 | n below 10 |
| low | 0 | n below 10 | n below 10 |

![Calorie error by confidence level](chart_confidence.svg)

## Invalid outputs

| Model | Invalid raw output (before clamp) | No usable result (after clamp) | Raw reasons | API errors (not scored) |
|---|---|---|---|---|
| `google/gemma-4-e4b` | 0.0% (0.0 to 65.8) | 0.0% (0.0 to 65.8) | none | 0 |

## Cost and latency

| Model | Mean cost per meal | p95 cost per meal | Cost per 100 meals | Latency p50 / p90 (s) |
|---|---|---|---|---|
| `google/gemma-4-e4b` | US$0 | US$0 | US$0 | 9.77 / 9.86 |
