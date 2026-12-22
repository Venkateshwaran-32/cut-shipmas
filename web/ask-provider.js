// Connects Ask Cut to the server's AI reply endpoint. The model key never reaches the browser.
// Practice mode (?mock=1) keeps the built-in demo replies and makes no model call.
(() => {
  "use strict";
  if (new URLSearchParams(location.search).has("mock")) return;
  const existing = window.cutDietitian || {};
  window.cutDietitian = {
    ...existing,
    reply: async ({ question, context, instructions, signal }) => {
      // Add today's budget and the 7-day history from the home page. Ask must never fail because of it.
      let sent = context;
      try {
        const extra = window.CutHistory ? window.CutHistory.askContext() : undefined;
        if (extra && Object.keys(extra).length && context && typeof context === "object") {
          // context.body already carries age, height and weight, so merge instead of replacing it.
          sent = Object.assign({}, context, { body: Object.assign({}, context.body, extra) });
        }
      } catch (_) {
        sent = context;
      }
      const response = await fetch("/api/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, context: sent, instructions }),
        signal,
      });
      const data = await response.json().catch(() => null);
      if (!response.ok || !data || !data.ok || !data.reply) {
        throw new Error((data && data.message) || "Ask could not get a reply.");
      }
      const reply = { text: data.reply.text, follow: data.reply.follow };
      // The model may ask the app to log a workout the user described. The app does the logging and
      // writes the confirmation itself, so the chat never claims something that did not happen.
      const workout = data.reply.log_workout;
      if (workout) {
        let added = false;
        try {
          added = Boolean(window.cutApp && window.cutApp.logWorkout && window.cutApp.logWorkout(workout));
        } catch (_) {
          added = false;
        }
        reply.text += added
          ? ` Added to today's workouts: ${workout.exercise}, ${workout.sets} x ${workout.reps}. You can change it on the Gym tab.`
          : " I could not add that from here. Add it on the Gym tab.";
      }
      return reply;
    },
  };
})();
