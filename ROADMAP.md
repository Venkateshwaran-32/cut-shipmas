# CUT product roadmap

The MVP brings food logging, gym logging, and daily Fitbit activity into one app.

## Workout history from Strava and Fitbit

CUT plans to import individual runs, rides, and other cardio sessions from Strava and Fitbit so users can review a workout alongside their nutrition trends. Each entry would show the activity type, start time, duration, and source, with distance, pace, elevation gain, heart rate, and active calories where available.

The same workout should appear once across sources and repeated syncs. If Fitbit has already included the workout in its daily active calories, the deficit calculation should count that energy once. How far back to import and whether to show route maps in CUT or link to the original activity remain open decisions.

## App-managed AI inference

CUT Arena already offers limited hosted scans when free tries are configured. The goal is to make app-managed analysis the default, so users can open CUT and scan a meal or gym photo without setting up a provider account or entering an API key.

CUT would manage credentials and choose the configured vision model on the backend. Claude, Gemini, and OpenAI are options to evaluate. The existing meal and gym screens would use a consistent result format across providers. The number of scans CUT can offer is an open decision, and the app should explain when an allowance has run out or a provider is unavailable.

## Singapore food context through retrieval and fine-tuning

CUT would first try retrieval-augmented generation (RAG). A small catalogue of hawker and family-style dishes would connect local names, ordering shorthand, and preparation variants to sourced nutrition values for a known serving. CUT could match the user's description or the model's proposed dish name to a reference, then scale it to the portion the user ate. For example, CUT could match steamed chicken rice and ask how much rice the person ate if the photo leaves that unclear. HPB's database is a candidate source, subject to confirming its reuse terms. [Singapore Food Insights Database](https://www.hpb.gov.sg/healthy-living/food-and-beverage/sgfoodid/)

To test whether retrieval helps, CUT would run the same model with and without references on a held-out set of Singapore meals with known portions. The comparison would track dish recognition, calorie error, and how often the reference value falls inside the displayed range alongside the width of that range. If the model still regularly confuses local dishes, the next experiment would fine-tune a supported vision model using labelled local meal photos and evaluate it on separate meals.
