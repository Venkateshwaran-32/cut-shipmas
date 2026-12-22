// Home page history: today's calorie budget, the last 7 days, and weigh-ins.
// Self-contained. app.js calls CutHistory.init(ctx) once and CutHistory.homeHtml() on every Today render.
(() => {
  "use strict";
  const STORE_KEY = "cutWeighIns";
  const KEEP = 120;
  const DAY_MS = 86400000;
  const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const DAY_RE = /^\d{4}-\d\d-\d\d$/;

  let ctx = null;
  let listening = false;
  let memoryWeighIns = null; // practice mode only
  let flash = ""; // one-off status line under the weight form

  const escFallback = (value) =>
    String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const esc = (value) => (ctx && typeof ctx.esc === "function" ? ctx.esc(value) : escFallback(value));
  const fmt = (value) =>
    ctx && typeof ctx.fmt === "function" ? ctx.fmt(value) : Math.round(Number(value) || 0).toLocaleString();
  const num = (value) => (value === null || value === undefined || value === "" ? null : Number.isFinite(Number(value)) ? Number(value) : null);

  // Day keys are plain calendar dates, so all date maths runs in UTC to avoid time zone drift.
  const parseDay = (key) => Date.UTC(Number(key.slice(0, 4)), Number(key.slice(5, 7)) - 1, Number(key.slice(8, 10)));
  const keyOf = (ms) => new Date(ms).toISOString().slice(0, 10);
  const addDays = (key, n) => keyOf(parseDay(key) + n * DAY_MS);
  const daysBetween = (from, to) => Math.round((parseDay(to) - parseDay(from)) / DAY_MS);
  const weekday = (key) => WEEKDAYS[new Date(parseDay(key)).getUTCDay()];
  const shortDate = (key) => `${Number(key.slice(8, 10))} ${MONTHS[Number(key.slice(5, 7)) - 1]}`;
  const longDate = (key) => `${weekday(key)} ${shortDate(key)}`;
  const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
  const hm = (minutes) => {
    const total = Math.max(0, Math.round(minutes));
    return `${Math.floor(total / 60)} h ${String(total % 60).padStart(2, "0")} m`;
  };
  const kg1 = (value) => (Math.round(value * 10) / 10).toFixed(1);

  function today() {
    try {
      const key = ctx && typeof ctx.dayKey === "function" ? ctx.dayKey() : "";
      if (DAY_RE.test(key)) return key;
    } catch (_) {
      /* fall through to the device date */
    }
    const now = new Date();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
  }
  const lastSeven = () => {
    const end = today();
    return [6, 5, 4, 3, 2, 1, 0].map((back) => addDays(end, -back));
  };

  // ---- inputs -------------------------------------------------------------
  function target() {
    try {
      const value = num(ctx.getTarget());
      return value && value > 0 ? Math.round(value) : 0;
    } catch (_) {
      return 0;
    }
  }
  function mealKcal(meal) {
    if (!meal || meal.pending || meal.error || meal.not_food || meal.deleted) return null;
    const direct = num(meal.kcal);
    if (direct !== null && direct >= 0) return direct;
    const low = num(meal.kcal_low);
    const high = num(meal.kcal_high);
    if (low !== null && high !== null) return (low + high) / 2;
    return null;
  }
  // Map of day -> {kcal, count} for every day that has at least one counted meal.
  function mealsByDay() {
    const out = {};
    let meals = [];
    try {
      meals = ctx.getMeals() || [];
    } catch (_) {
      meals = [];
    }
    for (const meal of Array.isArray(meals) ? meals : []) {
      const kcal = mealKcal(meal);
      if (kcal === null || !meal || !DAY_RE.test(String(meal.day))) continue;
      const slot = out[meal.day] || (out[meal.day] = { kcal: 0, count: 0, protein: 0 });
      slot.kcal += kcal;
      slot.count += 1;
      const protein = num(meal.protein_g);
      if (protein !== null && protein > 0) slot.protein += protein;
    }
    return out;
  }
  // Map of day -> watch entry. Missing or broken watch code gives an empty map.
  function watchByDay() {
    const out = {};
    let rows = [];
    try {
      rows = window.CutWatch && typeof window.CutWatch.history === "function" ? window.CutWatch.history(7) : [];
    } catch (_) {
      rows = [];
    }
    for (const row of Array.isArray(rows) ? rows : []) {
      if (row && DAY_RE.test(String(row.day))) out[row.day] = row;
    }
    return out;
  }
  const activeOf = (row) => {
    const value = row ? num(row.active_kcal) : null;
    return value !== null && value >= 0 ? value : null;
  };
  const sleepOf = (row) => {
    const value = row ? num(row.sleep_minutes) : null;
    return value !== null && value > 0 ? value : null;
  };

  // ---- weigh-ins ----------------------------------------------------------
  function cleanWeighIns(rows) {
    const byDay = {};
    for (const row of Array.isArray(rows) ? rows : []) {
      const kg = row ? num(row.kg) : null;
      if (!row || !DAY_RE.test(String(row.day)) || kg === null || kg < 20 || kg > 300) continue;
      byDay[row.day] = Math.round(kg * 10) / 10;
    }
    return Object.keys(byDay)
      .sort()
      .map((day) => ({ day, kg: byDay[day] }))
      .slice(-KEEP);
  }
  function sampleWeighIns() {
    const end = today();
    return [
      [10, 62.8],
      [8, 62.6],
      [6, 62.7],
      [4, 62.3],
      [2, 62.2],
      [1, 62.0],
    ].map(([back, kg]) => ({ day: addDays(end, -back), kg }));
  }
  function readWeighIns() {
    if (ctx && ctx.mock) {
      if (!memoryWeighIns) memoryWeighIns = sampleWeighIns();
      return cleanWeighIns(memoryWeighIns);
    }
    try {
      return cleanWeighIns(JSON.parse(localStorage.getItem(STORE_KEY) || "[]"));
    } catch (_) {
      return [];
    }
  }
  function writeWeighIns(rows) {
    const clean = cleanWeighIns(rows);
    if (ctx && ctx.mock) {
      memoryWeighIns = clean;
      return true;
    }
    try {
      localStorage.setItem(STORE_KEY, JSON.stringify(clean));
      return true;
    } catch (_) {
      return false;
    }
  }
  function saveWeight(raw) {
    const kg = num(String(raw ?? "").trim().replace(",", "."));
    if (kg === null || kg < 20 || kg > 300) {
      flash = "Enter a weight between 20 and 300 kg.";
      return false;
    }
    const day = today();
    const rows = readWeighIns().filter((row) => row.day !== day);
    rows.push({ day, kg: Math.round(kg * 10) / 10 });
    flash = writeWeighIns(rows) ? `Saved ${kg1(kg)} kg for today.` : "This phone could not save that. Please try again.";
    return true;
  }
  function removeToday() {
    const day = today();
    const rows = readWeighIns();
    if (!rows.some((row) => row.day === day)) return;
    flash = writeWeighIns(rows.filter((row) => row.day !== day)) ? "Removed today's entry." : "This phone could not change that. Please try again.";
  }

  // ---- numbers shared by the cards and Ask --------------------------------
  function budgetNumbers() {
    const day = today();
    const goal = target();
    const watchRow = watchByDay()[day];
    const active = activeOf(watchRow);
    const stepCount = watchRow ? num(watchRow.steps) : null;
    const steps = stepCount !== null && stepCount >= 0 ? Math.round(stepCount) : null;
    const added = active === null ? 0 : Math.round(active / 2);
    const budget = goal + added;
    const todays = mealsByDay()[day];
    const eaten = Math.round(todays ? todays.kcal : 0);
    const protein = Math.round(todays ? todays.protein || 0 : 0);
    // Default protein aim: a quarter of the calorie target, at 4 kcal a gram.
    const proteinGoal = Math.max(1, Math.round((goal * 0.25) / 4 / 5) * 5);
    return { day, target: goal, active, added, budget, eaten, left: budget - eaten, meals: todays ? todays.count : 0, steps, protein, proteinGoal };
  }
  function weekNumbers() {
    const days = lastSeven();
    const meals = mealsByDay();
    const watch = watchByDay();
    const kcal = days.map((day) => (meals[day] ? Math.round(meals[day].kcal) : null));
    const sleep = days.map((day) => sleepOf(watch[day]));
    const active = days.map((day) => activeOf(watch[day]));
    const average = (values) => {
      const have = values.filter((value) => value !== null);
      return { days: have.length, avg: have.length ? Math.round(have.reduce((sum, value) => sum + value, 0) / have.length) : null };
    };
    return { days, kcal, sleep, active, kcalAvg: average(kcal), sleepAvg: average(sleep), activeAvg: average(active) };
  }
  function weightNumbers() {
    const rows = readWeighIns();
    if (!rows.length) return { rows, latest: null, change: null };
    const day = today();
    const latest = rows[rows.length - 1];
    const windowStart = addDays(day, -30);
    const base = rows.find((row) => row.day >= windowStart && row.day < latest.day);
    const change = base ? { kg: Math.round((latest.kg - base.kg) * 10) / 10, days: daysBetween(base.day, latest.day) } : null;
    return { rows, latest, change };
  }
  function changeText(change) {
    const span = `in ${plural(change.days, "day", "days")}`;
    if (Math.abs(change.kg) < 0.05) return `No change ${span}`;
    return `${change.kg < 0 ? "Down" : "Up"} ${kg1(Math.abs(change.kg))} kg ${span}`;
  }

  // ---- card 1: today's budget ---------------------------------------------
  const BURN_GOAL = 500; // kcal of active burn a day, a common default
  const STEP_GOAL = 8000;
  // One ring: three quarters of a circle, filled by `share` (0 to 1).
  function ring(radius, share, cls) {
    const round = 2 * Math.PI * radius;
    const sweep = 0.75 * round;
    const part = Math.max(0, Math.min(1, share)) * sweep;
    const arc = (length, extra) =>
      `<circle class="ch-ring ${cls} ${extra}" cx="100" cy="100" r="${radius}" stroke-dasharray="${length.toFixed(1)} ${round.toFixed(1)}" transform="rotate(135 100 100)"></circle>`;
    return arc(sweep, "ch-ring-track") + (part > 0.5 ? arc(part, "ch-ring-fill") : "");
  }
  function budgetCard() {
    const b = budgetNumbers();
    const line = (label, value, cls = "") => `<div class="ch-line ${cls}"><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`;
    const over = b.left < 0;
    const left = over ? `Over by ${fmt(-b.left)} kcal` : `${fmt(b.left)} kcal`;
    const note =
      b.active === null
        ? "Connect a watch on Profile to adjust this for what you burn."
        : "We add back half of your watch's active burn. Watch estimates are rough.";
    const dash = "\u2013";
    const key = (cls, label, value, goal, sub) =>
      `<div class="ch-key"><span class="ch-kdot ${cls}"></span><div><div class="ch-key-label">${esc(label)}</div>
        <div class="ch-key-value"><strong>${esc(value)}</strong> / ${esc(goal)}</div><div class="small ch-key-sub">${esc(sub)}</div></div></div>`;
    const advice = over
      ? `You are ${fmt(-b.left)} kcal over today's budget. Keep the next meal light.`
      : b.meals === 0
        ? `Nothing logged yet. Today's budget is ${fmt(b.budget)} kcal.`
        : `Stay within ${fmt(b.budget)} kcal to finish the day on budget.`;
    const proteinShare = Math.max(0, Math.min(1, b.protein / b.proteinGoal));
    return `<section class="card ch-card ch-glance" data-history-card="budget">
        <div class="ch-glance-head"><h2>Today's budget</h2><span class="ch-pill ${over ? "ch-pill-over" : ""}">${over ? "over budget" : "on track"}</span></div>
        <div class="ch-glance-body">
          <div class="ch-rings">
            <svg viewBox="0 0 200 200" role="img" aria-label="Eaten ${esc(fmt(b.eaten))} of ${esc(fmt(b.budget))} kcal">
              ${ring(86, b.budget > 0 ? b.eaten / b.budget : 0, over ? "ch-ring-over" : "ch-ring-eaten")}
              ${ring(68, b.active === null ? 0 : b.active / BURN_GOAL, "ch-ring-burn")}
              ${ring(50, b.steps === null ? 0 : b.steps / STEP_GOAL, "ch-ring-steps")}
            </svg>
            <div class="ch-rings-mid"><span class="ch-mid-label">${over ? "OVER" : "LEFT"}</span><strong>${esc(fmt(Math.abs(b.left)))}</strong><span class="ch-mid-unit">kcal</span></div>
          </div>
          <div class="ch-keys">
            ${key("ch-kdot-eaten", "Eaten", fmt(b.eaten), fmt(b.budget), over ? `${fmt(-b.left)} kcal over` : `${fmt(b.left)} kcal left`)}
            ${key("ch-kdot-burn", "Active burn", b.active === null ? dash : fmt(b.active), fmt(BURN_GOAL), b.active === null ? "no watch data yet" : "kcal, from your watch")}
            ${key("ch-kdot-steps", "Steps", b.steps === null ? dash : fmt(b.steps), fmt(STEP_GOAL), b.steps === null ? "no watch data yet" : "from your watch")}
          </div>
        </div>
        <p class="ch-advice">${esc(advice)}</p>
        <div class="ch-protein"><div class="ch-protein-head"><span>Protein</span><span><strong>${esc(fmt(b.protein))}</strong> / ${esc(fmt(b.proteinGoal))} g</span></div>
          <div class="ch-bar"><span style="width:${(proteinShare * 100).toFixed(1)}%"></span></div></div>
        <details class="ch-how"><summary>How this is worked out</summary>
        <dl class="ch-lines">
        ${line("Target", `${fmt(b.target)} kcal`)}
        ${line("Active burn today", b.active === null ? "No watch data" : `${fmt(b.active)} kcal`)}
        ${line("Budget today", `${fmt(b.budget)} kcal`, "ch-strong")}
        ${line("Eaten", `${fmt(b.eaten)} kcal`)}
        ${line("Left", left, "ch-total")}
        </dl>
        <p class="small ch-note">${esc(note)} The protein aim is a quarter of your calorie target. Ring goals: ${fmt(BURN_GOAL)} kcal of active burn and ${fmt(STEP_GOAL)} steps.</p>
        </details>
        </section>`;
  }

  // ---- card 2: last 7 days ------------------------------------------------
  function bars(days, values, opts) {
    const end = days[days.length - 1];
    const top = Math.max(opts.line || 0, ...values.map((value) => value || 0), 1) * 1.08;
    const slots = days
      .map((day, index) => {
        const value = values[index];
        const label = `${longDate(day)}: ${value === null ? opts.empty : opts.say(value)}`;
        const fill = value === null ? "" : `<div class="ch-fill" style="height:${Math.max(4, Math.min(100, (value / top) * 100)).toFixed(1)}%"></div>`;
        return `<div class="ch-slot${day === end ? " ch-today" : ""}${value === null ? " ch-empty" : ""}" role="img" aria-label="${esc(label)}" title="${esc(label)}">${fill}</div>`;
      })
      .join("");
    const mark = opts.line
      ? `<div class="ch-target" style="bottom:${Math.min(100, (opts.line / top) * 100).toFixed(1)}%" title="${esc(opts.lineLabel)}"></div>`
      : "";
    const letters = days
      .map((day) => `<span class="${day === end ? "ch-today" : ""}">${weekday(day).charAt(0)}</span>`)
      .join("");
    return `<div class="ch-bars" role="group" aria-label="${esc(opts.group)}">${slots}${mark}</div>
        <div class="ch-days" aria-hidden="true">${letters}</div>`;
  }
  function chart(title, aside, body, caption) {
    return `<div class="ch-chart">
        <div class="ch-chart-head"><b>${esc(title)}</b>${aside ? `<span class="small">${esc(aside)}</span>` : ""}</div>
        ${body}
        <p class="small ch-caption">${esc(caption)}</p>
        </div>`;
  }
  function weekCard() {
    const w = weekNumbers();
    const goal = target();
    const kcalChart = chart(
      "Calories",
      goal ? `line marks ${fmt(goal)} kcal target` : "",
      bars(w.days, w.kcal, {
        line: goal,
        lineLabel: `Target ${fmt(goal)} kcal`,
        group: "Calories eaten, last 7 days",
        empty: "nothing logged",
        say: (value) => `${fmt(value)} kcal`,
      }),
      w.kcalAvg.days
        ? `Average ${fmt(w.kcalAvg.avg)} kcal a day over ${plural(w.kcalAvg.days, "logged day", "logged days")}`
        : "Log a meal to start your calorie history.",
    );
    const sleepChart = w.sleepAvg.days
      ? chart(
          "Sleep",
          "",
          bars(w.days, w.sleep, {
            group: "Sleep, last 7 nights",
            empty: "no sleep recorded",
            say: (value) => hm(value),
          }),
          `Average ${hm(w.sleepAvg.avg)} over ${plural(w.sleepAvg.days, "night", "nights")}`,
        )
      : chart("Sleep", "", "", "Sleep appears here after you sync a watch that tracks it.");
    const activeChart = w.activeAvg.days
      ? chart(
          "Active burn",
          "",
          bars(w.days, w.active, {
            group: "Active calories burned, last 7 days",
            empty: "nothing recorded",
            say: (value) => `${fmt(value)} kcal`,
          }),
          `Average ${fmt(w.activeAvg.avg)} kcal a day over ${plural(w.activeAvg.days, "day", "days")}`,
        )
      : chart("Active burn", "", "", "Calories burned appear here after you sync a watch.");
    return `<section class="card ch-card" data-history-card="week">
        <h2>Last 7 days</h2>
        ${kcalChart}${sleepChart}${activeChart}
        </section>`;
  }

  // ---- card 3: weight -----------------------------------------------------
  function weightTrend(rows) {
    const shown = rows.slice(-14);
    const low = Math.min(...shown.map((row) => row.kg));
    const high = Math.max(...shown.map((row) => row.kg));
    // Never stretch a tiny wobble to the full height: the scale covers at least 1 kg.
    const span = Math.max(high - low, 1);
    const floor = (high + low) / 2 - span / 2;
    const end = today();
    const dots = shown
      .map((row) => {
        const label = `${longDate(row.day)}: ${kg1(row.kg)} kg`;
        const at = Math.max(0, Math.min(1, (row.kg - floor) / span));
        return `<div class="ch-dot-slot${row.day === end ? " ch-today" : ""}" role="img" aria-label="${esc(label)}" title="${esc(label)}"><i class="ch-dot" style="bottom:calc((100% - 10px) * ${at.toFixed(3)})"></i></div>`;
      })
      .join("");
    return `<div class="ch-dots" role="group" aria-label="Weight, last ${shown.length} entries" style="grid-template-columns:repeat(${shown.length},minmax(0,1fr))">${dots}</div>
        <div class="between small ch-dot-ends" aria-hidden="true"><span>${esc(shortDate(shown[0].day))}</span><span>${esc(shortDate(shown[shown.length - 1].day))}</span></div>`;
  }
  function weightCard() {
    const w = weightNumbers();
    const day = today();
    const hasToday = w.rows.some((row) => row.day === day);
    let summary = `<p class="muted">Log your weight to start a trend.</p>`;
    if (w.latest) {
      const age = daysBetween(w.latest.day, day);
      const when = age <= 0 ? "today" : age === 1 ? "yesterday" : shortDate(w.latest.day);
      const trend =
        w.rows.length === 1
          ? "Log again tomorrow to see a trend."
          : w.change
            ? changeText(w.change)
            : "No earlier entry in the last 30 days to compare with.";
      summary = `<div class="between ch-latest"><div class="ch-kg">${esc(kg1(w.latest.kg))} kg</div><span class="small">logged ${esc(when)}</span></div>
        <p class="muted ch-trend">${esc(trend)}</p>${w.rows.length > 1 ? weightTrend(w.rows) : ""}`;
    }
    const status = flash;
    flash = "";
    return `<section class="card ch-card" data-history-card="weight">
        <h2>Weight</h2>
        <form class="ch-form" data-history-form="weight" novalidate>
        <label class="ch-label" for="chWeightInput">Today's weight in kg</label>
        <div class="ch-form-row">
        <input class="field ch-input" id="chWeightInput" name="kg" type="number" inputmode="decimal" step="0.1" min="20" max="300" autocomplete="off" placeholder="${w.latest ? esc(kg1(w.latest.kg)) : "kg"}">
        <button class="btn lime ch-save" type="submit">Save</button>
        </div>
        </form>
        <p class="small ch-status" role="status">${esc(status)}</p>
        ${summary}
        <div class="between ch-foot"><span class="small">${ctx && ctx.mock ? "Practice mode: sample entries, not saved." : "Saved on this phone only."}</span>${hasToday ? `<button class="link ch-remove" type="button" data-action="history-weight-remove">Remove today's entry</button>` : ""}</div>
        </section>`;
  }

  // ---- public -------------------------------------------------------------
  function rerender() {
    try {
      if (ctx && typeof ctx.rerender === "function") ctx.rerender();
    } catch (_) {
      /* the next normal render will pick the change up */
    }
  }
  function onSubmit(event) {
    const form = event.target && event.target.closest ? event.target.closest('form[data-history-form="weight"]') : null;
    if (!form) return;
    event.preventDefault();
    const input = form.querySelector('input[name="kg"]');
    saveWeight(input ? input.value : "");
    rerender();
  }
  function init(context) {
    ctx = context || {};
    if (!listening) {
      listening = true;
      document.addEventListener("submit", onSubmit);
    }
  }
  // part: "budget" (top of Today), "trends" (7 days and weight, lower down), or nothing for all three.
  function homeHtml(part) {
    if (!ctx) return "";
    try {
      if (part === "budget") return budgetCard();
      if (part === "trends") return weekCard() + weightCard();
      return budgetCard() + weekCard() + weightCard();
    } catch (_) {
      return ""; // never take the Today screen down
    }
  }
  function handleAction(action) {
    if (action === "history-weight-remove") {
      removeToday();
      rerender();
      return true;
    }
    return false;
  }
  // Compact numbers for Ask. Anything without data is left out.
  function askContext() {
    if (!ctx) return {};
    try {
      const b = budgetNumbers();
      const w = weekNumbers();
      const weight = weightNumbers();
      const out = { budget_rule: "budget = target + half of watch active burn (watch estimates are rough)" };
      const todayOut = {};
      if (b.target) {
        todayOut.target_kcal = b.target;
        if (b.active !== null) todayOut.active_burn_kcal = Math.round(b.active);
        todayOut.budget_kcal = b.budget;
        todayOut.eaten_kcal = b.eaten;
        todayOut.left_kcal = b.left;
        todayOut.meals_counted = b.meals;
      }
      if (Object.keys(todayOut).length) out.today = todayOut;
      const week = {};
      if (w.kcalAvg.days) Object.assign(week, { avg_eaten_kcal: w.kcalAvg.avg, eaten_days: w.kcalAvg.days });
      if (w.sleepAvg.days) Object.assign(week, { avg_sleep_minutes: w.sleepAvg.avg, sleep_nights: w.sleepAvg.days });
      if (w.activeAvg.days) Object.assign(week, { avg_active_burn_kcal: w.activeAvg.avg, active_days: w.activeAvg.days });
      if (Object.keys(week).length) out.last_7_days = week;
      if (weight.latest) {
        out.weigh_ins = { latest_kg: weight.latest.kg, latest_day: weight.latest.day };
        if (weight.change) Object.assign(out.weigh_ins, { change_kg: weight.change.kg, change_over_days: weight.change.days });
      }
      return out;
    } catch (_) {
      return {};
    }
  }

  window.CutHistory = { init, homeHtml, handleAction, askContext };
})();
