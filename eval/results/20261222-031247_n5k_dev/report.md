# Eval report: 20261222-031247_n5k_dev

Dataset `n5k`, split `dev`, 50 plates. Backend `eval.local_factory:Local`, effort `medium`, max_tokens 16000. Created 2026-12-22T03:12:47Z. Prompt version b46451562b81. Prices as of 2026-12-17. Seed 20261217, 10000 bootstrap resamples, 95% intervals in brackets. Spent US$0.00 of a US$0.01 cap. Commit da97d0e524ed956bd5396d83c5e5f759f1571754.

Command: `python -m eval.run --dataset n5k --split dev --models google/gemma-4-e4b --backend eval.local_factory:Local --max-usd 0.01`

## Results

| Model | Calorie MAE (kcal) | MAE as % of mean | Truth inside the range | Median range width | Cost per meal | Valid / n |
|---|---|---|---|---|---|---|
| `google/gemma-4-e4b` | 163.3 (125.2 to 207.1) | 59.6% (45.1 to 77.9) | 20.0% (11.2 to 33.0) | 115 kcal (0.30 x estimate) | US$0 | 50 / 50 |
| Always predict the train-split mean (baseline) | 187.6 (148.2 to 235.3) | 68.4% (58.5 to 80.9) | n/a | n/a | n/a | 50 |
| Always predict the mean of these plates (baseline) | 190.9 (146.7 to 236.6) | 69.6% (54.9 to 82.1) | n/a | n/a | n/a | 50 |
| Nutrition5k paper, 2D direct prediction (trained on this dataset) | 70.6 | 26.1% | n/a | n/a | n/a | paper's test set |
| Nutrition5k paper, 2D + depth (trained on this dataset) | 47.6 | 18.8% | n/a | n/a | n/a | paper's test set |

Accuracy uses valid first responses only; invalid outputs are counted below, never dropped silently.

![Calorie error vs cost per meal](chart_error_vs_cost.svg)

## Secondary metrics

| Model | Median per-plate error, plates of 50 kcal or more | Bias (kcal) | Misses above / below | Spearman, confidence vs abs error | Protein / carbs / fat MAE (g) |
|---|---|---|---|---|---|
| `google/gemma-4-e4b` | 48.0% (32.5 to 76.2) | 111.6 (55.5 to 162.5) | 4 / 36 | -0.07 (-0.38 to 0.32) | 19.2 / 18.0 / 10.5 |

## Calibration: is high confidence right more often?

`google/gemma-4-e4b`

| Confidence | Meals | MAE as % of mean | Truth inside the range |
|---|---|---|---|
| high | 3 | n below 10 | n below 10 |
| medium | 47 | 57.8% (43.5 to 76.0) | 19.1% (10.4 to 32.5) |
| low | 0 | n below 10 | n below 10 |

![Calorie error by confidence level](chart_confidence.svg)

## Invalid outputs

| Model | Invalid raw output (before clamp) | No usable result (after clamp) | Raw reasons | API errors (not scored) |
|---|---|---|---|---|
| `google/gemma-4-e4b` | 0.0% (0.0 to 7.1) | 0.0% (0.0 to 7.1) | none | 0 |

## Cost and latency

| Model | Mean cost per meal | p95 cost per meal | Cost per 100 meals | Latency p50 / p90 (s) |
|---|---|---|---|---|
| `google/gemma-4-e4b` | US$0 | US$0 | US$0 | 10.73 / 16.02 |
