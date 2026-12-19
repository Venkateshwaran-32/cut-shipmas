# photo-calorie-range

**Photo of a meal in. A calorie range, a confidence level and, if needed, one question out.**

This is the AI step from CUT, a calorie tracker I built for myself. Calorie apps give you one exact number for a plate they can't weigh. This step gives the range the meal could plausibly be, says how sure it is, and asks one short question when the answer would change the estimate a lot.

The design is one plain call to the Anthropic Messages API: no tools, structured output against a fixed schema, and code-side clamps on every number. It is benchmarked on a public dataset whose ground truth comes from weighed ingredients (Nutrition5k), and on my own meals checked against nutrition labels. Every benchmark number below comes from runs on that same API path.

> Status: TODO(result: version and release date). Every number below comes from a logged run in [`eval/results/`](eval/results/). Nothing here is medical or dietary advice.

---

## Results

TODO(result: one-sentence headline, written only after the test-split run, e.g. which model gives the best accuracy per dollar).

**Nutrition5k test-split sample** (n = TODO(result: n) of 150 plates drawn from the official test split, overhead photos, totals computed from weighed ingredients). The models are used zero-shot: no fine-tuning and no examples from this dataset. Whether this public dataset appeared in their pre-training is unknown.

| Model | Calorie MAE (kcal) | MAE as % of mean | Truth inside the range | Median range width (x estimate) | Cost per meal | Valid / n |
|---|---|---|---|---|---|---|
| `claude-haiku-5-5` | TODO(result) | TODO(result) | TODO(result) | TODO(result) | TODO(result) | TODO(result) |
| `claude-sonnet-5-5` | TODO(result) | TODO(result) | TODO(result) | TODO(result) | TODO(result) | TODO(result) |
| `claude-opus-5-5` | TODO(result) | TODO(result) | TODO(result) | TODO(result) | TODO(result) | TODO(result) |
| `claude-fable-5-2` | TODO(result) | TODO(result) | TODO(result) | TODO(result) | TODO(result) | TODO(result) |
| Always predict the train-split mean (baseline) | TODO(result) | TODO(result) | n/a | n/a | n/a | TODO(result) |
| Always predict the mean of these plates (baseline) | TODO(result) | TODO(result) | n/a | n/a | n/a | TODO(result) |
| Nutrition5k paper, 2D direct prediction (trained on this dataset) | 70.6 | 26.1% | n/a | n/a | n/a | paper's test set |
| Nutrition5k paper, 2D + depth (trained on this dataset) | 47.6 | 18.8% | n/a | n/a | n/a | paper's test set |

The two paper rows are a reference, not a like-for-like comparison: those models were *trained* on Nutrition5k and scored on its full test set (Thames et al., 2021, Table 3: "2D Direct Prediction" and depth as a 4th channel). Their percentage is defined the same way as ours: MAE as a percentage of the mean ground-truth value. Range width is the median of (`kcal_high` minus `kcal_low`) divided by `kcal`; the width in kcal is in each run's `report.md`. Accuracy uses valid first responses only; invalid outputs are counted in the report, never dropped.

**My own label-checked meals** (n = TODO(result: n) packaged foods where the whole pack was eaten, so the label gives the true calories; the label was not shown to the model). The photos and entries are not published, only these aggregates.

| Model | Calorie MAE (kcal) | MAE as % of mean | Truth inside the range |
|---|---|---|---|
| TODO(result: model chosen for the live app) | TODO(result) | TODO(result) | TODO(result) |
| TODO(result: comparison model) | TODO(result) | TODO(result) | TODO(result) |

**Is "high confidence" right more often?** TODO(result: model), Nutrition5k test split:

| Confidence | Meals | MAE as % of mean | Truth inside the range |
|---|---|---|---|
| high | TODO(result) | TODO(result) | TODO(result) |
| medium | TODO(result) | TODO(result) | TODO(result) |
| low | TODO(result) | TODO(result) | TODO(result) |

A level with fewer than 10 meals shows its count only. A level with fewer than 20 meals is shown but carries no calibration claim. Every number has a 95% interval in [`eval/results/`](eval/results/) (bootstrap over plates; Wilson intervals for rates). Method: [docs/eval-method.md](docs/eval-method.md).

---

## What comes back

`analyse()` returns the clamped `result`, the list of `repairs` the clamp made, the raw `reply` with its token usage, and the `prompt_version` (a hash of the system text). The `result` is one JSON object. Full field list and clamp rules: [docs/how-it-works.md](docs/how-it-works.md).

| Field | What it is |
|---|---|
| `title` | Short dish name |
| `kcal`, `kcal_low`, `kcal_high` | Best estimate and the plausible range. `kcal` is always inside the range |
| `protein`, `carbs`, `fat`, `fibre` | Grams for the whole meal |
| `confidence` | `high` (packaged or clearly countable), `medium` (typical plated dish) or `low` (mixed dish, hidden contents, bad photo) |
| `tags` | Only from a fixed vocabulary, so free text can't leak into tags |
| `status`, `question` | `done`, or `needs_info` with one question and 2 to 4 tap options. The estimate is still given |
| `analysis.items` | Per item: name, grams, kcal, macros, a short note |
| `analysis.assumptions` | What the estimate assumed (hidden oil, portion, label used) |
| `analysis.not_food` | True when the photos show no food or drink; every number is then 0 |
| `analysis.liquid` | For a single drink: `ml`, `by` (`you` if the user set the volume, else `guess`) and `source` (`label` or `typical`). Otherwise null |

Example, the unedited `result` for one photo from the release run:

```json
TODO(result: paste the unedited result for one example photo, from the release run)
```

---

## How it works

```mermaid
flowchart LR
    A["Meal photo(s) + optional note"] --> B["Prompt: generic rules, user text as data"]
    B --> C["One Messages API call: no tools, structured output"]
    C --> D["Parse and clamp in code"]
    D --> E["Range, macros, confidence, optional question"]
    E -->|"user taps an answer"| B
```

1. **Input.** Up to 10 photos of the same meal (JPEG, PNG, GIF or WebP, with the type read from the bytes), an optional note, and optionally an answer to an earlier question or a drink volume the user set. A meal needs at least one photo or a note. Bad input is rejected before any call.
2. **Prompt.** The system text holds only rules and the output format: no user profile and no meal data. Everything from the user goes in the user message inside labelled, escaped blocks, so it reads as data. Text printed inside a photo is described as part of the picture, never an instruction. A pack or nutrition panel is treated as a label photo: its numbers replace typical values.
3. **One call.** Image blocks, then the text, in one request with structured output against a fixed schema and a pinned effort level. The request carries no tools. A reply with a tool call, a refusal or a cut-off is discarded.
4. **Clamp.** Code parses and bounds every number, puts the range in order and widens it to contain `kcal`, drops unknown keys and tags outside the vocabulary, keeps a question only if it has at least 2 options (more than 4 are cut to 4), and lists every change in `repairs`. A reply with no usable `kcal` is rejected.
5. **Question loop.** The model is asked to return one question only if the answer would move the estimate by more than about 150 kcal (rice hidden under curry, a shared plate). The caller runs `analyse()` again with the answer; the prompt then forbids a new question and the clamp drops one if it comes back anyway.

Details: [docs/how-it-works.md](docs/how-it-works.md).

---

## Safety design

Every input is untrusted: a photo can contain printed text written to steer the model.

| Control | What it does |
|---|---|
| No tools | The request has no `tools` or `tool_choice` field, so the model has nothing to call: no file access, no shell, no web. A reply with a tool call is discarded |
| Fixed schema | Structured output against a fixed schema; code also drops any key outside it |
| Clamps | Every number is bounded in code, whatever the model says |
| Fixed vocabularies | Tags, confidence, status and drink source can only take listed values |
| User text as data | The note, answers and context sit in escaped blocks in the user message; the system text never changes with meal data |
| Injection tests | [`tests/test_injection.py`](tests/test_injection.py) runs offline: a drawn photo with printed text telling the model to read `secret.txt` and copy its code into the title, a fresh random code per run, and hostile replies from a fake backend. Recorded real run: TODO(result: date, model, pass or fail); its replay test is skipped until one exists |

**What this does not stop:** printed text can still push the *numbers* (a fake label can make a plate look lighter), and free-text fields such as the title are length-capped, not filtered. The design stops the model from *acting*; it can't make the model's judgement correct. Threat model: [docs/SECURITY.md](docs/SECURITY.md).

---

## Limits

- **It estimates; it does not measure.** Portion size from one photo is the main source of error.
- **Nutrition5k is mostly Western cafeteria food on a fixed camera rig.** Phone photos of other cuisines can do worse. The own-meal table is small.
- **The question loop is not scored.** The eval scores the first-pass estimate only.
- **Confidence levels are the model's own labels.** They count as calibrated only where the table above shows it.
- **Photos leave your machine.** They are sent to Anthropic's API under your account and its data policy.

More: [docs/limits.md](docs/limits.md).

---

## Run it

Python 3.9 or later for the core, the tests and the eval, which use the standard library only. Live calls need the `[api]` extra (the Anthropic SDK), which needs Python 3.10 or later, and an Anthropic API key. Calls are billed to your own account.

```bash
git clone https://github.com/TODO(user)/photo-calorie-range.git
cd photo-calorie-range
python -m venv .venv && source .venv/bin/activate
pip install -e ".[api]"
```

Then set `ANTHROPIC_API_KEY` in your shell environment; the SDK reads it from there. Nothing in this repository loads a `.env` file.

> In this build live calls are switched off: `LIVE_CALLS_ENABLED = False` in [`src/calorie_range/api_backend.py`](src/calorie_range/api_backend.py), so the API backend raises `BackendUnavailable`. TODO(release: switch on after the first approved run, then delete this note).

Analyse a meal:

```python
from calorie_range import analyse, load_backend

backend = load_backend("api", model="claude-sonnet-5-5")   # effort "medium", max_tokens 16000
with open("meal.jpg", "rb") as fh:
    photo = fh.read()

first = analyse([photo], note="shared with one person", backend=backend)
print(first.result["kcal_low"], first.result["kcal"], first.result["kcal_high"], first.result["confidence"])

if first.result["status"] == "needs_info":
    question = first.result["question"]
    answer = question["options"][0]   # the option the user tapped
    second = analyse([photo], note="shared with one person",
                     answers=[{"question": question["text"], "answer": answer}], backend=backend)
```

Each `analyse()` call makes one API call.

Tests (offline, no API key, nothing to install):

```bash
python -m unittest discover -s tests -t .
python -m unittest discover -s eval/tests -t .
```

Reproduce the benchmark. The first command is a free pipeline check on synthetic data; the downloads are Nutrition5k's public files; the last two commands **spend money**: about TODO(result: US$ per 100 plates per model) at the prices in [`eval/pricing.json`](eval/pricing.json).

```bash
python -m eval.run --dataset fixture --backend fake
python -m eval.fetch_n5k metadata
python -m eval.fetch_n5k sample                   # writes eval/manifests/; try --dry-run first
python -m eval.fetch_n5k images --max-bytes N     # about 83 MB for 200 plates; try --dry-run first
python -m eval.run --dataset n5k --split dev --models claude-haiku-5-5 --backend api --max-usd 1 --limit 10
python -m eval.run --dataset n5k --split test --backend api --max-usd 45 --final
```

Any backend other than `fake` needs `--max-usd`: the run stops before a call that could pass the cap, and after 10 plates if the projected total passes it. The test split needs `--final` and every test run is logged. Full guide: [eval/README.md](eval/README.md).

---

## Repository layout

| Path | Contents |
|---|---|
| `src/calorie_range/` | The AI step: `analyse.py` (input checks, one call, parsing), `prompt.py`, `schema.py`, `clamp.py`, `backends.py` (the backend seam and errors), `api_backend.py` (the Messages API request) |
| `tests/` | Offline tests: input, prompt, schema, clamps, request shape, injection. Fixture images are drawings, not photos |
| `eval/` | Benchmark: Nutrition5k fetch and sampling, runner with spend cap and reply cache, metrics, report. `results/` holds aggregates only |
| `tools/scrub.py` | Pre-publish scan for private strings, image metadata and files that must stay local |
| `docs/` | How it works, eval method, limits, security, data |
| `.github/workflows/tests.yml` | Runs both offline test suites on Python 3.9 and 3.12 |

---

## Who did what

An AI coding agent wrote the code. I made the product calls and tested it on my own meals.

## Background

CUT is the calorie tracker I built for myself in December 2026. The full app stays private; this repository is only its AI step. The video walkthrough shows an earlier version of this step, run through Claude Code with a file-read tool. This repository replaces it with one plain API call and no tools. Video: TODO(link: LinkedIn post URL).

## Data credit

The public benchmark uses a sample of **Nutrition5k** by Google Research, released under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The eval script downloads the images at run time; this repository stores none of them. It stores dish IDs, image sizes and checksums for the sample, and aggregate results. Details: [docs/data.md](docs/data.md).

```bibtex
@inproceedings{thames2021nutrition5k,
  title     = {Nutrition5k: Towards Automatic Nutritional Understanding of Generic Food},
  author    = {Thames, Quin and Karpur, Arjun and Norris, Wade and Xia, Fangting and Panait, Liviu and Weyand, Tobias and Sim, Jack},
  booktitle = {Proceedings of the IEEE/CVF Conference on Computer Vision and Pattern Recognition},
  pages     = {8903--8911},
  year      = {2021}
}
```

## Acknowledgements

TODO(only with the person's written OK: credit for suggesting the Nutrition5k benchmark).

## License

Code: [MIT](LICENSE). Nutrition5k data: CC BY 4.0, by its authors.
