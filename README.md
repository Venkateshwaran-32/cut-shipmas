# cut-qwen

**Photo of food in. Calorie range, confidence and cost out. Several Qwen models race in parallel Daytona sandboxes, so you can see which one stays honest for the least money.**

> **Status (19 Dec 2026):** code complete and 236 offline tests pass. **Not yet run against the live Qwen API**: no QwenCloud key was available while this was built (account verification pending). Every accuracy and cost figure below is an estimate from list prices until a logged live run replaces it.

Built at **Daytona HackSprint, 19 Dec 2026**.

## Why

Calorie apps charge you every month or every year. The AI part of them, "look at this photo, estimate the calories", is one API call. This repo is that call, open source, so you can run it yourself and pay per meal instead of per year.

It also gives you something most apps do not: a **range** and a **confidence level**, not one exact-looking number for a plate nobody weighed.

## What it does

```
photo ──► calorie_range core (prompt, JSON schema, clamps)
              │
              ├─► Daytona sandbox 1 ──► qwen4-max      ─┐
              ├─► Daytona sandbox 2 ──► qwen3.7-plus   ─┼─► table: estimate, range,
              └─► Daytona sandbox 3 ──► qwen3.8-flash  ─┘   label inside range?, confidence, cost, time
```

Each model gets its own sandbox, the same photo and the same prompt. The sandboxes run at the same time and are deleted afterwards. Photograph a packaged snack and pass the label's calories with `--truth`: the table shows which models put the true value inside their range.

## Front end

```bash
python server.py        # http://localhost:8787
```

**Hosted:** https://cut-qwen.vercel.app. **Show example run** works any time. During the event a live demo is capped at 10 runs; because no Qwen key was available, those live runs use the estimation engine from my existing CUT app, not Qwen, and the page labels them that way.

A one-page app in CUT's design: take or drop a food photo, optionally type the calories from the pack label, and tap **Race the models**. One card per Qwen model fills in with its estimate, its range drawn as a bar, the label value marked on that bar, a "label inside range" badge, the cost of the call and the time taken. Header pills show whether the Qwen and Daytona keys are present. With no Qwen key the server calls nothing and says so; **Show example run** loads [`examples/sample_run.json`](examples/sample_run.json) to show the output format.

## How a run flows

```
browser (web/index.html)
   │  POST /api/arena {photo, label kcal, models}
   ▼
server.py ──► arena.py --json
                 │  one thread per model, all at once
                 ├─► Daytona sandbox: upload calorie_range + photo, pip install openai,
                 │     run analyse() with QwenBackend(model) ──► QwenCloud (or a Nosana vLLM endpoint)
                 ├─► ... same for each model ...
                 ▼
              results: estimate, low, high, confidence, cost, seconds  ──► browser cards
                 └─► optional: integrations/alook.py posts the table to an Alook room
```

## Configuration

Qwen is the default backend. Every setting lives in `config/`, and the code reads it from there:

| File | What it configures | Read by |
|---|---|---|
| [`config/qwen.json`](config/qwen.json) | QwenCloud endpoint (`ap-southeast-1`), key variable `DASHSCOPE_API_KEY`, default model, the three arena models, JSON mode, thinking off, price table | `src/calorie_range/qwen_backend.py`, `arena.py`, `load_backend("qwen")` |
| [`config/daytona.json`](config/daytona.json) | Daytona key variable, SDK, one sandbox per model, delete after run, timeouts | `arena.py` |
| [`config/nosana.json`](config/nosana.json) + [`config/nosana-qwen-job.json`](config/nosana-qwen-job.json) | Open-weight Qwen on Nosana GPUs via vLLM, then `QWEN_BASE_URL` | `integrations/nosana.py` (skeleton) |
| [`config/alook.json`](config/alook.json) | Alook room webhook `ALOOK_WEBHOOK_URL` | `integrations/alook.py` (skeleton) |
| [`.env.example`](.env.example) | `DASHSCOPE_API_KEY`, `QWEN_BASE_URL`, `DAYTONA_API_KEY` | everything above |

## Quick start

```bash
pip install -e ".[arena]"
cp .env.example .env            # add DASHSCOPE_API_KEY (QwenCloud, ap-southeast-1 region) and DAYTONA_API_KEY

python arena.py snack.jpg --dry-run          # builds every request, sends nothing, needs no keys
python arena.py snack.jpg --truth 230        # the race: one Daytona sandbox per model
python arena.py snack.jpg --truth 230 --local                 # same race without Daytona
python arena.py snack.jpg --models qwen4-max,qwen3.8-flash    # pick the contestants
```

Use the core directly:

```python
from calorie_range import analyse, load_backend

backend = load_backend("qwen", model="qwen3.8-flash")   # settings from config/qwen.json
result = analyse([open("meal.jpg", "rb").read()], backend=backend).result
print(result["kcal_low"], result["kcal"], result["kcal_high"], result["confidence"])
```

## What a meal should cost (estimate, not measured)

Assumes about 3,500 input tokens (prompt plus one photo) and 400 output tokens per meal, at QwenCloud international list prices on 19 Dec 2026. Three meals a day is about 1,100 meals a year.

| Model | Per meal | Per year |
|---|---|---|
| `qwen3.8-flash` | about US$0.0007 | under US$1 |
| `qwen3.7-plus` | about US$0.002 | about US$2 |
| `qwen4-max` | about US$0.007 | about US$8 |

The arena prints the real cost of each call from the token counts the API returns. Those numbers replace this table once a live run is logged.

## Sponsor stack (Daytona HackSprint, 19 Dec 2026)

| Sponsor | How this repo uses it | Status |
|---|---|---|
| **Daytona** | `arena.py` runs each model in its own Daytona sandbox, in parallel, then deletes the sandboxes | Built today. Live run pending an API key |
| **Qwen Cloud** | `qwen_backend.py` calls QwenCloud's OpenAI-compatible endpoint; the price table covers `qwen4-max`, `qwen3.7-plus`, `qwen3.8-flash` and others | Built today, 10 offline tests. Live run pending QwenCloud account verification |
| **Nosana** | `integrations/nosana.py` builds a Nosana container job that runs vLLM's OpenAI-compatible server with an open-weight Qwen vision model (`Qwen/Qwen2.5-VL-7B-Instruct`); `backend_for(url)` points the same `QwenBackend` at that deployment | Skeleton code, not deployed or tested. Job format to be checked against Nosana's docs. Credits claimed, not spent |
| **Alook** | `integrations/alook.py` posts each arena table to a team room through `ALOOK_WEBHOOK_URL`; `arena.py --alook` calls it | Skeleton code, not tested. Payload shape is our assumption |

## Built today vs before

| Part | When |
|---|---|
| `src/calorie_range/` core: prompt, schema, clamps, `analyse`, an earlier model backend, eval harness, 226 tests | Before the event: the AI step of CUT, my own calorie tracker, being open-sourced separately |
| `src/calorie_range/qwen_backend.py`: QwenCloud backend with per-call cost | **Today** |
| `arena.py`: parallel Daytona sandbox race, `--local` and `--dry-run` modes | **Today** |
| `tests/test_qwen_backend.py`: 10 offline tests | **Today** |
| `server.py` + `web/index.html`: front end in CUT's design | **Today** |
| `integrations/nosana.py`, `integrations/alook.py`: sponsor skeletons | **Today** |
| `examples/sample_run.json`: an illustrative sample of the output format, labelled as not a real call | **Today** |

The organisers were told about the existing core before the build.

## Why parts are not live yet

| Part | Blocker at submission time |
|---|---|
| Qwen calls | QwenCloud asks for account verification before it issues an API key or shows the event voucher |
| Daytona sandboxes | API key not created in time |
| Nosana | Needs a deployed GPU job; the job definition is written but was not posted |
| Alook | Needs a room webhook URL; the poster is written but was not pointed at a room |

Everything up to the network call is built and tested offline: request shapes, reply parsing, cost maths, clamps and the full `analyse()` path through a fake Qwen response. `python arena.py photo.jpg --dry-run` shows the exact request each model would get.

## Limits

- Photo estimates are rough. A range plus a confidence level is the honest output, not a single number.
- Which Qwen models accept images, and how accurate each one is on food, is **unmeasured** for this repo so far.
- Not medical or dietary advice.

More on the core design: [`docs/photo-calorie-range-README.md`](docs/photo-calorie-range-README.md), [`docs/how-it-works.md`](docs/how-it-works.md), [`docs/limits.md`](docs/limits.md).

## License

MIT. See [`LICENSE`](LICENSE).
