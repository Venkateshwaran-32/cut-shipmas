# CUT: what one user costs in AI model fees

Date: 22 Dec 2026. Model: `gpt-6.1-terra` (OpenAI). Prices: US$1.00 per million input tokens, US$5.00 per million output tokens. A token is a small chunk of text, roughly three quarters of a word; the model bills for what it reads (input) and what it writes (output).

## Summary (20 seconds)

1. One meal photo costs about **US$0.0047** (under half a US cent). Measured on 50 real photos. One workout photo costs about **US$0.0014**. That one is an estimate, not measured.
2. A typical user (3 meal photos a day, 4 workout photos a week) costs about **US$0.44 a month (S$0.57)**.
3. 1,000 typical users cost about **US$442 a month (S$574)**. 10,000 cost about US$4,417.
4. The free tier, if all 200 daily photos are used every day, costs about **US$0.93 a day, US$28 a month (S$36)**.
5. At S$5 a month, model fees take about **11%** of a typical user's payment. At S$10, about 6%. Model fees are not what breaks this business.

## 1. Cost per photo

| Photo type | Tokens in / out | Cost per photo | Status |
|---|---|---|---|
| Meal | 2,283 in / 473 out (average) | US$0.00465 | Measured, 50 photos |
| Meal, most expensive seen | 2,283 in / 1,042 out | US$0.0075 | Measured |
| Meal, cheapest seen | 2,283 in / 186 out | US$0.0032 | Measured |
| Workout | about 600 in / 150 out | about US$0.0014 | Estimate |

- The 50-photo run cost US$0.2325 in total. All 50 calls succeeded with one call each, no retries.
- Input was exactly 2,283 tokens on every meal call. About 2,100 of those are the fixed instructions and answer format (estimated from their length); the photo itself is only about 100 to 300.
- Reply length is what varies. On average the reply is 51% of the cost of a meal photo.
- Workout estimate: same photo, but the instructions and answer format are about 450 tokens instead of about 2,150, and the reply is a short list of up to four exercises. Likely range US$0.001 to US$0.0025.

## 2. Cost per user

A month is 30 days. Retakes count as extra photos.

| User | Assumption | Per day | Per month |
|---|---|---|---|
| Light | 1 meal photo a day, no workout photos | US$0.0047 | US$0.14 (S$0.18) |
| Typical | 3 meal photos a day, 4 workout photos a week | US$0.0147 | US$0.44 (S$0.57) |
| Heavy | 5 meals a day plus 1 retake, 3 workout photos a day | US$0.0320 | US$0.96 (S$1.25) |

## 3. Monthly totals by number of active users

Exchange rate used: S$1.30 per US$1 (round figure; undated web quotes on 22 Dec 2026 ranged 1.28 to 1.34).

| Active users | Light | Typical | Heavy |
|---|---|---|---|
| 100 | US$14 (S$18) | US$44 (S$57) | US$96 (S$125) |
| 1,000 | US$140 (S$181) | US$442 (S$574) | US$959 (S$1,246) |
| 10,000 | US$1,395 (S$1,814) | US$4,417 (S$5,742) | US$9,586 (S$12,461) |

Real user bases are a mix. If most are light with a few heavy, the total sits between the Light and Typical columns.

## 4. What the free tier costs

The live build gives 5 free photos per phone per day, with a hard cap of 200 photos a day across everyone. So 40 phones using all 5 photos exhaust the cap. Users who add their own OpenAI key cost the team nothing.

| Case (200 photos a day) | Per day | Per month |
|---|---|---|
| All meal photos at the average price | US$0.93 | US$27.90 (S$36.27) |
| All at the most expensive price seen | US$1.50 | US$44.96 (S$58.45) |
| Absolute ceiling: every reply hits the 4,000-token limit set in the code | US$4.46 | US$133.70 (S$173.81) |

Plan on the first row: about US$28 a month if the cap is hit every single day. The last row is a bound, not a forecast.

## 5. Break-even on a subscription

Payment fees and hosting are ignored here. Both are real and both come out of the same revenue.

| Price per month | User type | Model fees | Left over | Fees as share of revenue |
|---|---|---|---|---|
| S$5 | Typical | S$0.57 | S$4.43 | 11% |
| S$5 | Heavy | S$1.25 | S$3.75 | 25% |
| S$10 | Typical | S$0.57 | S$9.43 | 6% |
| S$10 | Heavy | S$1.25 | S$8.75 | 12% |

## 6. What if the Ask tab calls the model

Today Ask gives canned answers and costs nothing. Assumed design: a short text chat that sends the day's meal log plus the question (about 900 tokens in) and gets a short answer (about 200 tokens out). All of this is an estimate.

| Setup | Per question | 5 questions a day, per user per month |
|---|---|---|
| Same model as photos (`gpt-6.1-terra`) | US$0.0019 | US$0.28 (S$0.37) |
| Cheapest listed model (`gpt-6-luna`) | US$0.00019 | US$0.03 (S$0.04) |

On the same model, 5 questions a day adds about 65% to a typical user's cost (US$0.44 becomes US$0.73). Long chats cost more, because each new question re-sends the earlier ones. Text chat is the safest place to use the cheap model.

## 7. Three cheapest ways to cut the cost

| Change | Rough saving | Accuracy risk |
|---|---|---|
| 1. Cache the fixed instructions. The same 2,100 tokens are sent on every meal call; OpenAI lists reused input at US$0.05 instead of US$1.00 per million. | Up to 43% per meal photo (US$0.0020), but only when photos arrive often enough to reuse the cache. Little saving at hackathon traffic. | None |
| 2. Shorter replies. Replies average 473 tokens and are half the cost. Getting to about 250 means a leaner answer format or less model reasoning. | About 24% per meal photo | Some. Re-run the 50-photo test before shipping. |
| 3. Cheaper model for workout photos (`gpt-6-luna` is 10 times cheaper). | Workout photo drops from about US$0.0014 to about US$0.00014, but workouts are only 5% of a typical user's cost. | Unknown. Not tested, and photo support for that model is not confirmed. |

- Bigger but riskier: the cheap model for meal photos too would cut about 90%. Calorie accuracy could drop a lot. The 50-photo test would cost about 2 US cents to run on it, so test before deciding.
- Smaller image: saves under 5%, because the photo is a small part of the input. Not worth the accuracy risk.

## 8. Measured, assumed, unknown

| | Item |
|---|---|
| Measured | Meal photo: 2,283 tokens in, 473 out on average, US$0.00465 each, US$0.2325 for 50 (benchmark run of 22 Dec 2026). |
| Measured | Price: US$1.00 in, US$5.00 out per million tokens. The repo's price table matches OpenAI's public pricing page, checked 22 Dec 2026. The repo table still labels this price unverified; that label can be removed. |
| Measured | Code facts: the phone shrinks photos to 1,024 pixels on the long side (JPEG quality 0.8); the server sets no image detail option; replies are capped at 4,000 tokens; no automatic retries. |
| Assumed | Workout photo cost (about 600 in, 150 out). Never benchmarked. |
| Assumed | The three user types, the 30-day month, the Ask tab sizes (900 in, 200 out), the split of 2,283 input tokens into about 2,100 fixed text and the rest photo. |
| Assumed | Exchange rate S$1.30 per US$1 (round figure; undated web quotes on 22 Dec 2026 ranged 1.28 to 1.34). |
| Unknown | Whether live phone photos cost more input than benchmark photos. Benchmark photos are 640 by 480 pixels; phone photos are sent at up to 1,024 pixels, about 2.5 times the area. If photo tokens scale with area, a live meal photo costs roughly 5% to 10% more than measured. OpenAI's pricing page does not say how this model counts photo tokens. One live call would settle it. |
| Unknown | Whether caching is already happening. The code records cached tokens as zero without reading them from the reply, so the benchmark cannot tell. If caching is already on, real bills are lower than this memo. |
| Unknown | Real usage. No usage data exists yet, so the user types are guesses. |
| Unknown | Which daily-cap mode the live server runs. One fallback mode in the code counts per server copy, not in total, which could let more than 200 photos through. |
| Not included | Payment fees, hosting, database, and the free laptop model (no fee). |

