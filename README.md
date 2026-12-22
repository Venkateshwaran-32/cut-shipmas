# CUT calorie arena

Put a food photo in and get a calorie range plus a confidence level out. Configured vision
models race on the same photo so people can inspect how their estimates compare.

## Three ways to use it

1. **Hosted free tries:** use the hosted page's daily free tries, protected by a courtesy per-device
   limit and a real shared daily limit of 200 calls.
2. **Your API key:** enter your OpenAI key on the page, or set `OPENAI_API_KEY` before running `python server.py` at http://localhost:8787.
3. **Your laptop:** start LM Studio's local server with a vision model, then run
   `LOCAL_BASE_URL=http://localhost:1234/v1 LOCAL_MODEL=google/gemma-4-e4b python server.py`.
   Local calls need no paid key and are priced at zero.

## Deploy the hosted version

Deploy this repository as a Vercel project. The hosted page calls the OpenAI contestant
directly. Set the following environment variables in Vercel:

| Variable | Purpose | Default |
|---|---|---|
| `OPENAI_API_KEY` | Host key used for free tries | Optional; required to run server-key photo calls |
| `CAP_SECRET` | HMAC secret for cookies, watch references and shared counter proof | Required for free calls and Junction quota |
| `FREE_TRIES` | Set to `off` to disable free tries immediately | `on` |
| `SUPABASE_URL` | Project URL for shared counters and optional sign-in | Required for hosted free calls |
| `SUPABASE_ANON_KEY` | Public Supabase key used to call proof-protected RPCs | Required for hosted free calls |
| `SIGN_IN` | Set to `on` to expose Supabase Google sign-in | Optional; `off` |
| `FREE_TRIES_PER_DEVICE` | Courtesy free-try limit per device each day | Optional; `5` |
| `FREE_WITHOUT_COUNTER` | Emergency only. `on` lets free photos run when no shared counter store is reachable, limited by the device cookie and a per-instance count. On a serverless host that is not a real ceiling, so use it only with a hard spend limit on the OpenAI key | `off` |
| `FREE_TRY_MODEL` | OpenAI model used for a free try | Optional; registry OpenAI model |

Run `supabase/schema.sql`, choose a long `CAP_SECRET`, and replace the final
`__CAP_PROOF_SHA256__` value with the lowercase SHA-256 hex digest of that exact secret. The
The per-device cookie is only a courtesy limit. The real limits are 200 server-key calls per day
and the owner's spending limit on the OpenAI key. Calls with a visitor's own key bypass both
counters and the cookie limit.

Configure Supabase or Upstash for the mandatory 200 hosted model calls per Singapore day.
Visitors can use their own key or LM Studio when free tries are unavailable. The hosted model has
not been scored on Nutrition5k yet.

## Label benchmark

Put photos and a `labels.json` file in a folder such as `bench/snacks/`. Copy
`bench/snacks/labels.example.json` as a starting shape, then replace the placeholder with real
pack label values. First check using `python bench.py bench/snacks --dry-run`, then run
`python bench.py bench/snacks`. It runs available contestants, resumes completed pairs, and writes
`bench/results.json`; use `--only qwen4-max local` or `--force` to narrow or rerun. Photo guidance
is in [bench/README.md](bench/README.md). On the 50-plate Nutrition5k dev split, Gemma 4 e4b on
this laptop placed 10 of 50 estimates inside the stated range, with errors tending high.

## Multi-user food and gym logging

The browser app analyzes meals with `POST /api/meal` and gym equipment with `POST /api/gym`.
Each request accepts a `photo_b64` data URL or base64 value. Meal requests may include `note` and
`answers`; gym requests may include `plan_today` and `logged_today`. Both return
`{ok, meal|gym, model, seconds, free_left}` on success. Signed-in users are limited to 5 photos
each day. Server-key hosted calls share the 200-call daily ceiling. `GET /api/status` reports this
cap under `limits`. Arena requests accept at
most two paid models and charge by model count.
`GET /api/n5k` serves the optional N5K summary.

`POST /api/watch/google` reads the visitor's Google Health steps, active calories, and distance
for `{"day":"YYYY-MM-DD"}`. Send the short-lived Google access token in `X-Google-Token`.
Set `GOOGLE_HEALTH_CLIENT_ID` to the Google Identity Services client ID; `GET /api/status`
exposes it under `watch.google_client_id`. The server uses the token only for the request and
never stores, logs, or echoes it.

### Garmin, Polar, Fitbit and Pixel Watch through Junction

Other watches connect through Junction (formerly Vital) and its hosted connect page. Set
`JUNCTION_API_KEY` to turn this on. `GET /api/status` then reports
`"watch": {"google_client_id": <value or null>, "junction": true}`. `watch` is `null` only when
neither Google Health nor Junction is configured.

`POST /api/watch/link` starts a connection. Body: `{"ref": "<optional>", "return_to": "<app page URL>"}`.
`return_to` must be an absolute URL on the same scheme, host and port as the request's `Origin`
header (or `http://<Host>` when `Origin` is absent). The body limit is 4 KiB. Reply:
`{"ok": true, "link_url": "<Junction hosted page>", "ref": "<signed reference>"}`. Send the browser
to `link_url` and keep `ref`. Junction sends the browser back to `return_to` with
`state=success&provider=<slug>`, or `state=error&error_type=<type>&error=<message>`. A valid `ref`
reuses the same Junction user. Without one, the server creates an anonymous Junction user named
`cut-<random>`, with no personal data in the name.

`POST /api/watch/day` reads one day. Body: `{"ref": "<signed reference>", "day": "YYYY-MM-DD"}`. Reply:

```json
{"ok": true,
 "providers": [{"name": "Garmin", "slug": "garmin", "status": "connected"}],
 "watch": {"source": "Garmin", "day": "2026-12-22", "steps": 10000, "active_kcal": 500,
           "total_kcal": 2400, "distance_km": 7.0}}
```

`watch` is `null` when Junction has no activity for that day, and any number can be `null`. When
several sources report the same day, the one with the most steps is used.

| Status | `error` | Meaning |
|---|---|---|
| 400 | `bad_request` | Missing or tampered `ref`, bad `day`, bad `return_to`, or a body over 4 KiB |
| 502 | `watch_failed` | Junction did not answer or refused the call |
| 503 | `watch_full` | Junction refused to create another user (link only) |
| 503 | `watch_off` | Junction is disabled or its API key is invalid |

Things to know:

- **Watch data passes through Junction.** Junction holds the watch account connection and the
  synced data. This server reads it on request and does not store it.
- **The Junction sandbox allows 50 users per team.** Each browser that connects without a `ref`
  uses one. When they run out, `/api/watch/link` answers `watch_full`.
- The reference is `<Junction user id>.<HMAC-SHA256>`, signed with `CAP_SECRET` when set, else with
  a hash of `JUNCTION_API_KEY`. A browser can only read the user it was given. Changing the signing
  secret invalidates stored references, and those browsers connect again as new users.
- The API key stays on the server. The host is picked from the key prefix: `sk_us_` and `sk_eu_`
  are sandbox keys, `pk_us_` and `pk_eu_` are production keys.

To enable accounts, create a Supabase project and run
[`supabase/schema.sql`](supabase/schema.sql) in its SQL editor. Set `SUPABASE_URL` and
`SUPABASE_ANON_KEY` in the deployment environment, then enable the Google provider under
Authentication > Sign In / Providers. The browser uses Supabase Auth and the tables directly
under row level security.

| Variable | Purpose | Default |
|---|---|---|
| `OPENAI_API_KEY` | Server OpenAI model for meal and gym analysis | Unset |
| `LOCAL_BASE_URL` | OpenAI-compatible local vision server | `http://localhost:1234/v1` |
| `LOCAL_MODEL` | Model served by local vision server | Configured contestant model |
| `SIGN_IN` | Set to `on` to expose Supabase Google sign-in | `off` |
| `SUPABASE_URL` | Supabase project URL | Unset |
| `SUPABASE_ANON_KEY` | Supabase public anon key | Unset |
| `GOOGLE_HEALTH_CLIENT_ID` | Google Identity Services client ID for watch access | Unset |
| `JUNCTION_API_KEY` | Junction API key; turns on `/api/watch/link` and `/api/watch/day` | Unset (feature off) |
| `JUNCTION_BASE_URL` | Overrides the Junction API host picked from the key prefix | From key prefix |
| `PUBLIC_ORIGIN` | Fixed origin used to validate Junction return URLs | Optional; request origin |
| `JUNCTION_PROVIDERS` | Comma list of provider slugs shown on the connect page | `garmin,polar,google_health` |
| `FREE_TRIES` | Guest free-try kill switch (`off` disables) | `on` |
| `FREE_TRIES_PER_DEVICE` | Hosted guest photos per device per day | `5` |
| `FREE_TRIES_PER_DAY` | Legacy compatibility setting; daily cap remains 200 | Optional; `200` |

Local server requests have no photo limit. A visitor's OpenAI key is sent only in the request header and is not persisted.

## History

The calorie range engine and page date from 19 Dec 2026. The contestant registry, OpenAI
contestant, local contestant, label benchmark, and scoreboard were added on 22 Dec 2026 at the
Codex Community Hackathon SG. Meal and gym photo endpoints, workout-photo engine, Supabase
multi-user schema, and shared limits were added on 22 Dec 2026.

MIT license. See [LICENSE](LICENSE).
