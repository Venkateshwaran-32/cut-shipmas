# Eval report: 20261222-044003_n5k_dev

Dataset `n5k`, split `dev`, 50 plates. Backend `eval.local_factory:OpenAI`, effort `medium`, max_tokens 16000. Created 2026-12-22T04:40:03Z. Prompt version b46451562b81. Prices as of 2026-12-17. Seed 20261217, 10000 bootstrap resamples, 95% intervals in brackets. Spent US$0.23 of a US$1.50 cap. Commit da97d0e524ed956bd5396d83c5e5f759f1571754.

Command: `python -m eval.run --dataset n5k --split dev --models gpt-6.1-terra --backend eval.local_factory:OpenAI --max-usd 1.50`

## Results

| Model | Calorie MAE (kcal) | MAE as % of mean | Truth inside the range | Median range width | Cost per meal | Valid / n |
|---|---|---|---|---|---|---|
| `gpt-6.1-terra` | 94.5 (66.5 to 129.5) | 34.5% (26.0 to 44.1) | 66.0% (52.2 to 77.6) | 220 kcal (0.78 x estimate) | US$0.00465 | 50 / 50 |
| Always predict the train-split mean (baseline) | 187.6 (148.2 to 235.3) | 68.4% (58.5 to 80.9) | n/a | n/a | n/a | 50 |
| Always predict the mean of these plates (baseline) | 190.9 (146.7 to 236.6) | 69.6% (54.9 to 82.1) | n/a | n/a | n/a | 50 |
| Nutrition5k paper, 2D direct prediction (trained on this dataset) | 70.6 | 26.1% | n/a | n/a | n/a | paper's test set |
| Nutrition5k paper, 2D + depth (trained on this dataset) | 47.6 | 18.8% | n/a | n/a | n/a | paper's test set |

Accuracy uses valid first responses only; invalid outputs are counted below, never dropped silently.

![Calorie error vs cost per meal](chart_error_vs_cost.svg)

## Secondary metrics

| Model | Median per-plate error, plates of 50 kcal or more | Bias (kcal) | Misses above / below | Spearman, confidence vs abs error | Protein / carbs / fat MAE (g) |
|---|---|---|---|---|---|
| `gpt-6.1-terra` | 28.5% (17.3 to 49.1) | 44.1 (1.3 to 79.4) | 1 / 16 | -0.33 (-0.57 to -0.05) | 7.3 / 9.3 / 7.5 |

## Calibration: is high confidence right more often?

`gpt-6.1-terra`

| Confidence | Meals | MAE as % of mean | Truth inside the range |
|---|---|---|---|
| high | 1 | n below 10 | n below 10 |
| medium | 27 | 39.8% (25.8 to 61.6) | 59.3% (40.7 to 75.5) |
| low | 22 | 31.6% (21.2 to 42.0) | 72.7% (51.8 to 86.8) |

![Calorie error by confidence level](chart_confidence.svg)

## Invalid outputs

| Model | Invalid raw output (before clamp) | No usable result (after clamp) | Raw reasons | API errors (not scored) |
|---|---|---|---|---|
| `gpt-6.1-terra` | 0.0% (0.0 to 7.1) | 0.0% (0.0 to 7.1) | none | 0 |

## Cost and latency

| Model | Mean cost per meal | p95 cost per meal | Cost per 100 meals | Latency p50 / p90 (s) |
|---|---|---|---|---|
| `gpt-6.1-terra` | US$0.00465 | US$0.006716 | US$0.465 | 8.32 / 11.99 |
