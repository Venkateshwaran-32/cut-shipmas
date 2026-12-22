# Ask Cut · Phase 2

## Try it

From a full checkout with the existing app dependencies installed, run `python3 server.py` and open [Ask Cut](http://127.0.0.1:8787/?mock=1#ask) or [the sample profile](http://127.0.0.1:8787/web/dietitian/demo.html). Run `node --test tests/dietitian.test.mjs` to check the context, calculation, demo and action logic.

- **Try a demo profile** on Ask or the welcome screen opens `/web/dietitian/demo.html` without sign-in, onboarding or an API key. Kai is a fictional student with two meals today and one yesterday. Open Sample log, ask “Am I eating enough protein?”, then “I'm going to a Christmas buffet tonight”. Confirm the event and ask what to eat next. Reload resets this isolated in-memory example. Exit demo returns to `/#ask`.
- **Personalise Cut** on Profile or Ask opens `/web/onboarding/index.html`. Saving the profile opens the consultation at `/?consult#ask`. Serve all pages on the same origin for access to `cut.profile.v1`.
- The tabs are Today, Gym, Ask, Food and Profile. Food opens meal capture even from Gym. The workout photo button stays in Gym. A meal's confidence opens its details.

## Integration points

- `web/app.js` loads `arena.mjs` when Ask opens. It supplies local dates and times, meals, the app's portion and macro calculations, saved calorie targets and workout names. The adapter excludes photos, credentials and account details. It leaves missing values unknown. The context supports additional sources as they become available.
- `context.mjs` exports `buildContext({profile,bundle,day,time,history,memory,targets,future})`. Pass the raw `cut.profile.v1` JSON string, ISO day, local HH:mm and optional arrays. The result includes the validated profile, body, 28 weight readings, 14 Fitbit days, 14 manual training entries, 40 recent meals, today’s intake, targets, remaining estimates, approved preferences, recent dialogue, restrictions and future inputs. Today's totals use all analysed food that day. Pending and incomplete entries suppress remaining estimates. Missing values are null, including unreported allergies. Training availability does not imply a scheduled workout. Prices are SGD. Zero is a valid budget.
- `ui.mjs` exports `adviceComponent(context, askQuestion, openConsultation)` for mounting a section on a future dashboard. Include `ask.css` and the shared theme. Rebuild it on context changes. The third callback is optional.
- `coach.mjs` exports `advice`, `prompts`, `answer` and action validation. Opening Ask builds local advice immediately without sending a provider request. Without a reply function, supported examples use labelled, deterministic demo responses. Unrecognised questions can require a connected provider.

## Provider and planner contract

Shipmas accepts a personal key for photo analysis. Ask never reads that key. There is no connected conversational provider in this integration. Register the following object **before** app.js starts. Function names in this example represent the owning team's implementations.

```js
window.cutDietitian = {
  reply: async ({question, context, instructions, signal}) => {
    return connectedDietitian({question, context, instructions, signal});
  },
  snapshot: () => ({
    mealPlans: [], workouts: [], inventory: [], events: []
  }),
  actions: {
    changeMeal: (value, requestId) => planner.changeMeal(value, requestId),
    workout: (value, requestId) => planner.reschedule(value, requestId)
  }
};
```

Every property is optional. Snapshot is synchronous. Supply up to 20 short, current or upcoming descriptions per array, with explicit times, portions and prices when known. Omit past events. Re-read after confirmed edits. Handlers should reject ambiguous instructions, use the request ID for idempotency, refresh their source of truth, then resolve to short display text. Never supply secrets in these fields.

Reply resolves to plain data, e.g.

```json
{
  "text": "Would you like to log this portion?",
  "follow": "What should I eat next?",
  "action": {"type":"logMeal","value":"One bowl of chicken rice"}
}
```

Only text is required. Use the AbortSignal. Requests time out after 25 seconds and users may retry or clear the chat. The adapter filters data and renders provider content as text. Only an enabled confirmation button invokes a handler. Unknown action types are discarded.

| Action | Default behaviour on confirmation |
| --- | --- |
| logMeal | Adds a text entry to the sample log. Personal logging requires an actions.logMeal handler. Otherwise Ask directs users to Food for a photo. |
| compare | Local qualitative comparison of two descriptions |
| preference | Approved short food preference in this browser |
| event | Append an event for this chat |
| inventory | Replace the ingredient list for this chat |
| changeMeal, workout | Preview only until planner handlers are registered |

Keep provider credentials server-side. The provider owner must authenticate requests, treat all user text as untrusted, screen ingredients and aliases, enforce nutrition safety, and return only the documented schema. Local pattern checks cannot establish whether a recipe is allergen-free. Test with a live provider before launch.

## Storage and nutrition

Chat, proposed actions, events, inventory and adjusted targets reset on reload or Clear chat. Only explicitly saved preferences use `cut.dietitian.preferences.v1`. Manage these through the bookmark button. Clear chat separately to remove references in messages. Profile, browser preferences and server meals are distinct. This prototype assumes a single user per browser. Scope storage by account and clear it on sign-out before multi-user rollout.

Maintenance estimates use [National Academies 2023, Table 5-16](https://www.ncbi.nlm.nih.gov/books/NBK591021/), rounded to 10 kcal/day. The user supplies sex for the equation, usual activity and adult eligibility. No inferred calorie deficit, activity level or medical diagnosis. Protein uses the [NIH ODS protein section](https://ods.od.nih.gov/factsheets/ExerciseAndAthleticPerformance-HealthProfessional/) at 0.8 g/kg for general adult reference or 1.2 g/kg when the user selects athlete. Plate suggestions follow [Singapore HealthHub](https://www.healthhub.sg/well-being-and-lifestyle/food-diet-and-nutrition/balanced-diet-qqh-concept).

Age and input checks, medical exclusions, calorie bounds and the ±10% editing window are conservative product limits. They do not establish individual safety. Consultation changes stay in the chat and never overwrite shared settings.

## Integration smoke test

Check a missing profile and a saved profile. Verify keyboard visibility, dark mode, tab switching with an unsent draft, budget follow-ups, confirmation and dismissal, editing and deleting preferences, failed provider retry, abort on Clear chat and disabled planner actions. Test Food from both Ask and Gym. Check that the workout photo button still opens workout capture. With a staging logMeal handler, confirm one meal and verify a single write and updated feedback.
