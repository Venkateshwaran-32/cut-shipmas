// Connects Ask Cut to the server's AI reply endpoint. The model key never reaches the browser.
// Practice mode (?mock=1) keeps the built-in demo replies and makes no model call.
(() => {
  "use strict";
  if (new URLSearchParams(location.search).has("mock")) return;
  const existing = window.cutDietitian || {};
  window.cutDietitian = {
    ...existing,
    reply: async ({ question, context, instructions, signal }) => {
      const response = await fetch("/api/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, context, instructions }),
        signal,
      });
      const data = await response.json().catch(() => null);
      if (!response.ok || !data || !data.ok || !data.reply) {
        throw new Error((data && data.message) || "Ask could not get a reply.");
      }
      return data.reply;
    },
  };
})();
