# Limits

Read these before trusting a number.

| Limit | What it means | What would fix it |
|---|---|---|
| It estimates, it does not measure | Portion size from one photo is the largest error source. A hidden layer of rice or oil can't be seen | Depth sensing, a reference object, or weighing. Out of scope |
| Benchmark food is narrow | Nutrition5k is mostly Western food from a few cafeterias in California, shot from a fixed rig. Phone photos of other cuisines can do worse | A larger, more varied labelled set |
| Benchmark sample is small | 150 test plates; small subgroups (a confidence level, the own meals) get wide intervals | Larger runs, at higher cost |
| Own-meal set is small | TODO(result: n) items, one person's food, whole packaged items only | More label-checked meals from more people |
| Not like-for-like with the paper | The Nutrition5k paper's models were trained on that dataset and scored on its full test split. These models are zero-shot and scored on a sample of it. Whether the public dataset was in their pre-training is unknown | Run on the full test split, and on fresh photos no model could have seen |
| The in-sample baseline is generous | "The mean of these plates" uses the very plates being scored, which no real predictor could | The train-split mean baseline sits next to it |
| Confidence is self-reported | The model labels its own confidence. It counts as calibrated only where the calibration table shows it with 20 or more meals | More meals per confidence level |
| The question loop is not scored | The eval scores the first-pass estimate only | A human-in-the-loop study |
| Printed text can still push numbers | No tools means a photo can't make the model act, but a fake label can still skew the estimate. Free-text fields are length-capped, not filtered | Cross-checks, for example against a barcode database. Not built |
| Model output can change | Hosted models are updated; the same photo can give a different answer on a different date | Each results file records the model ID, date and prompt version, and replies are cached |
| Costs are at dated prices | Cost per meal uses the prices in `eval/pricing.json` as of its date. List prices change | Rerun from the cache with new prices: no new calls needed |
| Photos leave the machine | With a cloud model they are sent to that provider (OpenAI) under the key in use and that account's data policy. With the laptop model nothing leaves the machine | Use the laptop model for photos you do not want to send |
| Not advice | This is an estimate for a personal log, not medical or dietary advice | n/a |
