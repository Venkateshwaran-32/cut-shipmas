# CUT market positioning and growth strategy

## Positioning

**CUT is a meal and training tracker for people in Singapore who work out and regularly eat hawker, takeaway, or family-style meals.** Start with recreational gym-goers who track calories or protein for a fitness goal and find restaurant portions and shared plates hard to log. The job is to record what they actually ate quickly enough that they’ll keep doing it throughout the week.

> **Log what you actually ate.** Snap your meal, adjust your share, and see an estimated calorie range against your daily goal. Keep your gym sessions and daily activity in CUT too.

In the MVP, a photo produces an estimated calorie range, and CUT can ask one follow-up when the answer could materially change the result. Users can correct individual items and see the meal’s calories and macros recalculate. The app also supports photo-assisted gym logging and daily watch totals when the relevant integration is configured. A good demo is a zi char dinner where the diner ate half their rice, one serving of fish, and some vegetables. Show the separate edits, then the updated meal range and daily total. Use a photo of the diner’s own plate for the main demo. Test full-table photos separately because they add the problem of figuring out who ate what. [Current meal and gym interface](web/app.js), [Watch integrations](README.md#multi-user-food-and-gym-logging)

## Competitive landscape

| Competitor | What it already does well | Where CUT should compete |
| --- | --- | --- |
| **Healthy 365** | HPB offers local food lookup by keyword or photo and portion adjustment. | Compare the effort to turn one mixed plate into a personal log. Test how often users have to look up items or fix a match. [HPB Meal Log](https://help.hpb.gov.sg/ssp/en/adding-a-meal-log?id=kb_article_view_ssp&sysparm_article=KB0014559) |
| **NutriKaki** | Uses licensed HPB data and offers gram-based tracking for local dishes and variants. | Benchmark common hawker orders and see whether users can make good portion corrections with familiar units such as half a bowl or one piece. [NutriKaki](https://nutrikaki.com/), [Data licensing](https://nutrikaki.com/terms) |
| **Before I Bite** | Offers a dedicated shared-dish split and lets diners adjust their share, including by item. | It is the direct test for shared meals. Compare unequal portions and the time to finish a personal log, then see whether the gym workflow gives users a reason to keep CUT. [Before I Bite](https://beforeibite.com/), [Shared meal workflow](https://beforeibite.com/support/how-to-log-shared-meals) |
| **BiteMeasure** | Shows calorie ranges and confidence, asks follow-ups, and provides coaching based on logged meals and goals. | Compete on how well those tools work with Singapore dishes and how much a correction improves the estimate. [Estimate and follow-up workflow](https://bitemeasure.com/how-ai-confidence-works), [Nutrition coach](https://bitemeasure.com/features/ai-nutrition-coach) |
| **LeanerTogether** | Uses licensed HPB data, reviews local meal patterns, and suggests one change each week. | Benchmark its coaching before building CUT’s. Test whether adding the context of the user’s gym routine produces more relevant suggestions. [LeanerTogether](https://www.leanertogether.com/) |
| **Ventrickle** | Uses restaurant menu information and the user’s goals to help decide what to order. | Focus on what the user actually ate, including variable portions and shared dishes. Use recurring logged meals as the starting point for future guidance. [Ventrickle](https://ventrickle.com/pricing-page/) |
| **MyFitnessPal** | Meal Scan suggests database matches, and the app supports cardio, strength, and workout routines. | Compare the end-to-end experience for logging a hawker lunch and a gym session on the same day. [Meal Scanner](https://support.myfitnesspal.com/hc/en-us/articles/360045761612-How-to-use-the-Meal-Scanner), [Exercise logging](https://support.myfitnesspal.com/hc/en-us/articles/360032626071-How-to-log-an-exercise-to-your-diary) |
| **MacroFactor** | Offers adaptive nutrition targets and a dedicated workout app with detailed strength progression. | Prioritise easy meal and gym logging for recreational lifters. Use workout history to add context to nutrition decisions as CUT grows. [MacroFactor Nutrition](https://macrofactor.com/macrofactor/), [MacroFactor Workouts](https://macrofactor.com/workouts/) |

### Where CUT can stand out

The opportunity is the combination of **easy portion corrections for local meals and a useful training log in the same product**. Photo scanning, ranges, dish splitting, and weekly coaching already exist across these competitors. CUT has yet to establish whether it is faster or more accurate on Singapore meals. The first claim to earn is that regular gym-goers can log their share of a hawker or family-style meal with less effort and enough information to use the estimate.

The highest-priority gaps to test are whether grams-based sliders feel natural at the table, whether the model recognises common dishes and preparation variants, and whether hosted scans work reliably through a normal week. Full-table splits, a local nutrition catalogue, and goal-aware weekly coaching are opportunities for product development. The current calorie range is a model estimate. Use measured results before making an accuracy or calibration claim. [Current meal editor](web/app.js), [Existing benchmark notes](README.md#label-benchmark)

## Roadmap

The three workstreams below come from the [product roadmap](ROADMAP.md). For growth, prioritise reliable app-managed scans and the local meal evaluation first. Start checking workout-provider access in parallel, then use the pilot to decide when to build session import and weekly guidance. This is a proposed order for delivery.

### Workout history from Strava and Fitbit

Import individual runs, rides, and other cardio sessions so users can review them alongside nutrition trends. Show activity type, start time, duration, and source, with distance, pace, elevation gain, heart rate, and active calories when available. Keep one entry for the same workout across services and repeat syncs. If the daily activity total already includes a workout’s energy, count it once in any future deficit calculation. Decide how far back to import and whether to show route maps in CUT or link to the original activity.

For Fitbit data, use Google Health’s workout session API or verify equivalent session coverage through Junction. Google retired the legacy Fitbit Web API. For Strava, confirm app review and the permitted uses of imported data before planning a broader release or using those sessions as inputs to coaching. [Google Health API overview](https://developers.google.com/health/about), [Google Health workout sessions](https://developers.google.com/health/data-types/workouts), [Strava developer access](https://developers.strava.com/docs/getting-started/), [Strava API policy](https://www.strava.com/legal/api_policy)

### App-managed AI inference

Make hosted analysis the default so a user can scan a meal or gym photo without creating an AI provider account or entering an API key. Limited hosted scans already work when configured. CUT would hold the credentials, choose the model, and preserve the same result format in both flows. Evaluate Claude, Gemini, and OpenAI against the same meals and gym photos. Compare result quality, response time, success rate, and cost per completed scan. Use those results to set the scan allowance and give users a clear message when it runs out or the provider is unavailable. [Current hosted setup](README.md#three-ways-to-use-it)

### Singapore food context through retrieval and fine-tuning

Start with retrieval-augmented generation (RAG). Build a small reference catalogue that connects local aliases, ordering shorthand, and preparation variants to sourced nutrition values for known portions. Match the dish from the photo or description, then scale the reference to what the person ate. For example, use a reference for steamed chicken rice and ask how much rice the user ate if the photo leaves that unclear. HPB’s Singapore Food Insights Database is a candidate once reuse terms are confirmed. [SG FoodID](https://www.hpb.gov.sg/healthy-living/food-and-beverage/sgfoodid/)

Evaluate the same model with and without those references on held-out local meals with known portions. Measure dish recognition, calorie error, and how often the reference value falls inside the displayed range, together with the width of that range. If the model still regularly confuses dishes after retrieval, run a separate fine-tuning experiment on a supported vision model using labelled local photos and evaluate it on different meals.

### Future bet on context-aware nutrition

Prototype a weekly review once users log consistently. Use the user’s goal and confirmed meal entries to explain one recurring pattern, suggest one practical adjustment to a meal they actually eat, and link to the entries behind it. For example, a user who wants more protein could see a recurring lunch flagged for review and compare an available add-on next time. Ask the user to fill obvious gaps before drawing conclusions from incomplete days. Test a version using meals alone against one that includes the user’s gym schedule or eligible workout data. The feature earns investment if training context makes suggestions more useful and users follow through.

## Growth plan and evidence

Start with a small two-week pilot recruited from Singapore gym communities and local fitness groups. Use a mobile landing page with the zi char demo leading directly to the first live scan. Compare that message with a broader food-and-gym message using **first personal meal logged per visitor**. In interviews, ask which app or manual habit CUT displaced, which meal they would still skip logging, and why.

For the workflow test, compare CUT with Healthy 365, Before I Bite, and BiteMeasure on the same mix of hawker meals and shared dishes. Use the same photos and portion facts where each workflow permits. Record completion rate, time to finish, manual corrections, and calorie error on portions with a known reference. Record range coverage and width for entries that show a range. Among users who log their first meal in week one, measure how many log meals on at least three separate days in week two. Segment by recruitment source and use the pilot to establish a baseline before setting targets.

Expand recruitment if users finish the hard meals and keep returning. If scans are fast but people still abandon entries, use observed failures to choose between better dish references and simpler portion controls. Once repeat use is established, test willingness to pay for more hosted scans or a weekly review using the observed inference cost per active user.
