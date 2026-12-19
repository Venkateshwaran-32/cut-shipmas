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

backend = load_backend("calorie_range.qwen_backend:QwenBackend", model="qwen3.8-flash")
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
| **Nosana** | Not integrated. Planned path: serve an open-weight Qwen model on Nosana GPUs behind an OpenAI-compatible server and point `QWEN_BASE_URL` at it, so the same backend runs on decentralised compute | Not built or tested. Credits claimed, not used |
| **Alook** | Not integrated. Planned path: post each arena table into a shared Alook room so a team can watch and compare runs together | Not built. Dropped to fit the 65-minute build |

## Built today vs before

| Part | When |
|---|---|
| `src/calorie_range/` core: prompt, schema, clamps, `analyse`, Anthropic backend, eval harness, 226 tests | Before the event: the AI step of CUT, my own calorie tracker (runs on Claude), being open-sourced separately |
| `src/calorie_range/qwen_backend.py`: QwenCloud backend with per-call cost | **Today** |
| `arena.py`: parallel Daytona sandbox race, `--local` and `--dry-run` modes | **Today** |
| `tests/test_qwen_backend.py`: 10 offline tests | **Today** |

The organisers were told about the existing core before the build.

## Limits

- Photo estimates are rough. A range plus a confidence level is the honest output, not a single number.
- Which Qwen models accept images, and how accurate each one is on food, is **unmeasured** for this repo so far.
- Not medical or dietary advice.

More on the core design: [`docs/photo-calorie-range-README.md`](docs/photo-calorie-range-README.md), [`docs/how-it-works.md`](docs/how-it-works.md), [`docs/limits.md`](docs/limits.md).

## License

MIT. See [`LICENSE`](LICENSE).
