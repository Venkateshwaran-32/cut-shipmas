(() => {
  "use strict";
  const $ = (selector) => document.querySelector(selector);
  const esc = (value) =>
    String(value ?? "").replace(
      /[&<>"']/g,
      (char) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        })[char],
    );
  const mock = new URLSearchParams(location.search).get("mock") === "1";
  const inApp = /FBAN|FBAV|Instagram|Line\/|MicroMessenger|TikTok/i.test(navigator.userAgent);
  const ios = /iPhone|iPad|iPod/i.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const standalone = () => window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
  let installPrompt = null;
  let installComplete = false;
  const storeKey = "cutDataV1";
  let toastTimer = null;
  let sessionKey = "";
  const state = {
    route: "today",
    target: 2000,
    meals: [],
    workouts: [],
    settings: null,
    supabase: null,
    client: null,
    user: null,
    free: null,
    gymChecks: new Map(),
    photos: {},
    sheet: null,
    toast: null,
    plan: null,
    proof: null,
    arenaPhoto: null,
    expired: false,
    authBanner: "",
  };
  let lastSheetChange = 0;
  const fmt = (value) => Math.round(Number(value) || 0).toLocaleString();
  const authReplyPresent = () => /(?:^|[&?])(?:code|error|error_description)=/.test(location.search) || /(?:^|[&#])(?:access_token|error|error_description)=/.test(location.hash);
  function cleanAuthParams(names) {
    const url = new URL(location.href);
    names.forEach((name) => url.searchParams.delete(name));
    if (url.hash) {
      const raw = url.hash.slice(1);
      const marker = raw.indexOf("?");
      const route = marker >= 0 ? raw.slice(0, marker) : (/^(today|gym|ask|proof|profile|more)(?:&|$)/.test(raw) ? raw.split("&")[0] : "");
      const paramText = marker >= 0 ? raw.slice(marker + 1) : route ? raw.slice(route.length + 1) : raw;
      const params = new URLSearchParams(paramText);
      names.forEach((name) => params.delete(name));
      url.hash = (route ? `#${route}` : "") + (params.toString() ? `${route ? "?" : "#"}${params}` : "");
    }
    history.replaceState(null, "", url.pathname + url.search + url.hash);
  }
  function authErrorText() {
    const query = new URLSearchParams(location.search);
    const hash = new URLSearchParams(location.hash.includes("?") ? location.hash.split("?").slice(1).join("?") : location.hash.slice(1));
    return (query.get("error_description") || query.get("error") || hash.get("error_description") || hash.get("error") || "").slice(0, 160);
  }
  const dayKey = (date = new Date()) => {
    return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
  };
  const uid = () => (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`);
  const readLocal = () => {
    try {
      const stored = JSON.parse(localStorage.getItem(storeKey)) || {
        meals: [],
        workouts: [],
        settings: null,
      };
      stored.meals = (stored.meals || [])
        .filter((meal) => meal && !meal.pending && !meal.error && Number.isFinite(Number((meal.result || meal).kcal_low)))
        .map((meal) => {
          if (meal.result) return { ...meal, ...meal.result, detail: meal.result.analysis, result: undefined };
          return meal;
        });
      try { localStorage.setItem(storeKey, JSON.stringify(stored)); } catch {}
      return stored;
    } catch {
      return { meals: [], workouts: [], settings: null };
    }
  };
  const saveLocal = () => {
    if (state.user) {
      localStorage.removeItem(storeKey);
      return;
    }
    const meals = state.meals
      .filter((item) => !item._transient && !item.pending && !item.error && Number.isFinite(Number((item.result || item).kcal_low)))
      .map((meal) => {
        const result = meal.result || meal;
        return {
          id: meal.id,
          day: meal.day,
          eaten_at: meal.eaten_at || new Date().toISOString(),
          portion: meal.portion || 1,
          thumb: meal.thumb,
          title: result.title,
          kcal: result.kcal,
          kcal_low: result.kcal_low,
          kcal_high: result.kcal_high,
          protein: result.protein,
          carbs: result.carbs,
          fat: result.fat,
          confidence: result.confidence,
          detail: result.analysis || meal.detail || {},
          adjusted: meal.adjusted || null,
          question: result.question || null,
          status: result.status || "done",
        };
      });
    try {
      localStorage.setItem(
      storeKey,
      JSON.stringify({
        meals,
        workouts: state.workouts,
        settings: state.settings,
      }),
      );
      return true;
    } catch {
      state.meals.forEach((meal) => delete meal.thumb);
      showToast({ text: "Phone storage is full. Old photo thumbnails were removed." });
      return false;
    }
  };
  const todayMeals = () => state.meals.filter((item) => item.day === dayKey());
  const todayWorkouts = () => state.workouts.filter((item) => item.day === dayKey());
  const token = async () => (state.user ? (await state.client.auth.getSession()).data.session?.access_token || "" : "");
  async function api(path, body, key = false, retried = false) {
    if (mock && path !== "/api/n5k" && path !== "/api/bench") return mockApi(path, body);
    const controller = new AbortController();
    const longCall = ["/api/meal", "/api/gym", "/api/arena"].includes(path);
    const timer = setTimeout(() => controller.abort(), longCall ? 60000 : 20000);
    try {
      const headers = body ? { "Content-Type": "application/json" } : {};
      const access = await token();
      if (access) headers.Authorization = `Bearer ${access}`;
      const ownKey = key ? getKey() : "";
      if (ownKey) headers["X-OpenAI-Key"] = ownKey;
      const response = await fetch(path, {
        method: body ? "POST" : "GET",
        headers,
        body: body ? JSON.stringify(body) : undefined,
        signal: controller.signal,
      });
      let data;
      try {
        data = await response.json();
      } catch {
        throw Object.assign(new Error("The server did not answer properly. Try again."), { status: response.status });
      }
      if (response.status === 428 && data.error === "reload" && !retried) {
        await api("/api/status");
        return api(path, body, key, true);
      }
      if (!response.ok && response.status === 401 && data.error === "sign_in_again") {
        await state.client?.auth.signOut({ scope: "local" });
        state.user = null;
        state.expired = true;
        render();
        throw Object.assign(new Error("Your sign-in expired."), { data, status: response.status });
      }
      if (!response.ok) throw Object.assign(new Error(data.message || "Request failed."), { data, status: response.status });
      return data;
    } catch (error) {
      if (error.name === "AbortError") throw Object.assign(new Error("This is taking longer than expected."), { timeout: true });
      if (error instanceof TypeError) throw new Error("Could not connect. Check your connection and try again.");
      throw error;
    } finally {
      clearTimeout(timer);
    }
  }
  const sampleMeal = (kind = "done") => ({
    title: kind === "needs_info" ? "Rice bowl" : "Chicken rice",
    kcal: 490,
    kcal_low: 420,
    kcal_high: 560,
    protein: 28,
    carbs: 54,
    fat: 14,
    fibre: 3,
    confidence: "medium",
    tags: ["rice-heavy"],
    status: kind,
    question:
      kind === "needs_info"
        ? {
            text: "Was the sauce included?",
            options: ["Yes, sauce included", "No sauce"],
          }
        : null,
    analysis: {
      items: [
        {
          name: "Chicken",
          grams: 150,
          kcal: 250,
        },
        {
          name: "Rice",
          grams: 210,
          kcal: 240,
        },
      ],
      assumptions: ["Typical serving size"],
      not_food: false,
      liquid: null,
    },
  });
  function mockApi(path, body) {
    if (path === "/api/status") {
      return Promise.resolve({ contestants: [], free_left: 7, supabase: null });
    }
    if (path === "/api/bench") {
      return Promise.resolve({ summary: [], rows: [] });
    }
    if (path === "/api/meal") {
      const choice = body.answers?.length ? "done" : window.mockMealKind || "done";
      window.mockMealKind = "done";
      return Promise.resolve({
        ok: true,
        meal:
          choice === "not_food"
            ? {
                ...sampleMeal(),
                analysis: { ...sampleMeal().analysis, not_food: true },
              }
            : sampleMeal(choice),
        model: "mock",
        seconds: 1.2,
        free_left: 6,
      });
    }
    if (path === "/api/gym") {
      const choice = window.mockGymKind || "auto";
      window.mockGymKind = "auto";
      if (choice === "not_equipment") {
        return Promise.resolve({
          ok: true,
          gym: { category: null, not_equipment: true, equipment: null, matches: [] },
          model: "mock",
          seconds: 1,
          free_left: 5,
        });
      }
      if (choice === "multiple") {
        return Promise.resolve({
          ok: true,
          gym: {
            not_equipment: false,
            category: "pull",
            equipment: { name: "Cable machine", confidence: "medium" },
            matches: [
              { exercise: "Lat pulldown", in_plan: true, confidence: "medium" },
              { exercise: "Seated row", in_plan: false, confidence: "medium" },
            ],
          },
          model: "mock",
          seconds: 1,
          free_left: 5,
        });
      }
      return Promise.resolve({
        ok: true,
        gym: {
          not_equipment: false,
          category: "legs",
          equipment: { name: "Leg press machine", confidence: "high" },
          matches: [{ exercise: "Leg press", in_plan: true, confidence: "high" }],
        },
        model: "mock",
        seconds: 1,
        free_left: 5,
      });
    }
    if (path === "/api/arena") {
      return Promise.resolve({ results: [], note: "Practice sample, not a real model." });
    }
    return Promise.reject(new Error("Mock endpoint not found."));
  }
  function showError(target, error, action) {
    const text =
      error.status === 429
        ? "Free photos for today are used up. Use your own key (Profile), or run it on your own laptop."
        : error.message || "Could not connect.";
    target.innerHTML = `<div class="banner">
        <b>${esc(text)}</b>
        <div>
        <button class="link retry" data-action="${esc(action)}">Retry</button>
        </div>
        </div>`;
  }
  function currentRoute() {
    if (location.hash === "#more") history.replaceState(null, "", "#profile");
    const route = location.hash.slice(1);
    if (["today", "gym", "ask", "proof", "profile"].includes(route)) return route;
    location.hash = "#today";
    return "today";
  }
  function goToday() {
    state.route = "today";
    location.hash = "#today";
  }
  // Keep the photo log usable even if the optional dietitian module is offline.
  let askView, loadingAsk, askOwner;
  async function renderAsk(app) {
    const owner = state.user?.id || "guest";
    if (askOwner !== owner) { askView = null; askOwner = owner; }
    if (!askView) {
      app.innerHTML = '<p class="card">Opening Ask Cut…</p>';
      try {
        loadingAsk ||= import("/web/dietitian/arena.mjs");
        const { createArenaAsk } = await loadingAsk;
        if (state.route !== "ask" || owner !== askOwner) return;
        askView ||= createArenaAsk({state, dayKey, uid, mealValues, mealMacros, logHandlers: askLogHandlers(owner)});
      } catch {
        loadingAsk = null;
        if (state.route === "ask") app.innerHTML = '<p class="card">Ask is unavailable. <button class="link" data-action="retry-ask">Retry</button></p>';
        return;
      }
    }
    const view = askView();
    if (app.firstChild !== view) app.replaceChildren(view);
  }
  function render() {
    document.body.classList.toggle("asking", state.route === "ask");
    const welcome = Boolean(state.route !== "ask" && !mock && state.supabase && !state.user && !state.authUnavailable &&
      !state.expired && !state.authBanner && !authReplyPresent() && !localStorage.getItem("cutSignupDismissed"));
    document.body.classList.toggle("welcoming", welcome);
    if (welcome) {
      $("#app").innerHTML = `<section class="welcome">
        <div class="brand">CUT<span></span></div>
        <h1>Snap your food and your workouts. CUT keeps the count.</h1>
        <ul>
          <li>A photo logs a meal with a calorie estimate you can adjust</li>
          <li>A photo logs your workout</li>
          <li>Ask Cut what to eat next based on your goals and meals</li>
        </ul>
        <button class="btn lime" data-action="google">Sign up with Google</button>
        <a class="btn soft" href="/web/dietitian/demo.html">Try Ask with a demo profile</a>
        <button class="link" data-action="dismiss-signup">Try it first</button>
      </section>`;
      renderToast();
      return;
    }
    document.body.dataset.route = state.route;
    document
      .querySelectorAll(".nav [data-route]")
      .forEach((link) => link.classList.toggle("active", link.dataset.route === state.route));
    const app = $("#app");
    if (mock && !$("#practiceStrip")) {
      const strip = document.createElement("section");
      strip.id = "practiceStrip";
      strip.className = "card practice";
      strip.innerHTML =
        `<b>Practice mode</b>
        <div class="actions">
        <span>Meal</span>
        <button class="chip" data-action="mock-meal" data-value="plain">Plain</button>
        <button class="chip" data-action="mock-meal" data-value="question">Question</button>
        <button class="chip" data-action="mock-meal" data-value="not_food">Not food</button>
        <span>Gym</span>
        <button class="chip" data-action="mock-gym" data-value="planned">As planned</button>
        <button class="chip" data-action="mock-gym" data-value="which">Which one</button>
        <button class="chip" data-action="mock-gym" data-value="not_equipment">Not equipment</button>
        </div>`;
      app.after(strip);
    }
    if (mock) {
      const strip = $("#practiceStrip");
      if (state.route === "gym") app.after(strip);
      else app.before(strip);
    }
    if (state.route === "today") {
      renderToday(app);
    } else if (state.route === "gym") {
      renderGym(app);
    } else if (state.route === "ask") {
      renderAsk(app);
    } else if (state.route === "proof") {
      renderProof(app);
    } else {
      renderProfile(app);
    }
    renderToast();
  }
  function calorieSummary() {
    const meals = todayMeals();
    return meals.reduce(
      (sum, item) => ({
        kcal: sum.kcal + mealValues(item).kcal,
        low: sum.low + mealValues(item).low,
        high: sum.high + mealValues(item).high,
      }),
      { kcal: 0, low: 0, high: 0 },
    );
  }
  function modelItems(meal) { return meal.result?.analysis?.items || meal.detail?.items || []; }
  function modelKcal(meal) { const r = meal.result || meal; return Number(r.kcal) || Math.round(((Number(r.kcal_low) || 0) + (Number(r.kcal_high) || 0)) / 20) * 10; }
  // Protein, carbs and fat follow the sliders: each item's share moves with its grams.
  function mealMacros(meal) {
    const r = meal.result || {}, items = modelItems(meal), gs = meal.adjusted?.items;
    const flat = meal.adjusted && modelKcal(meal) ? Number(meal.adjusted.kcal) / Math.max(1, modelKcal(meal)) : (Number(meal.portion) || 1);
    const perItem = Array.isArray(gs) && items.length > 0 && gs.length === items.length && items.every((it) => Number(it.grams) > 0);
    const part = (key) => {
      const whole = Number(r[key]) || 0;
      if (!perItem) return whole * flat;
      const base = items.reduce((sum, it) => sum + (Number(it[key]) || 0), 0);
      if (!(base > 0)) return whole * flat;
      const now = items.reduce((sum, it, i) => sum + (Number(it[key]) || 0) * (Number(gs[i]) || 0) / Number(it.grams), 0);
      return whole * now / base;
    };
    return { protein: part("protein"), carbs: part("carbs"), fat: part("fat") };
  }
  // A low end of 0 beside a real estimate means "depends how much of it you eat": say "up to", not "0 to".
  function likelyText(low, high) {
    const lo = Number(low) || 0, hi = Number(high) || 0;
    if (lo === hi) return `likely ${fmt(lo)} kcal`;
    if (lo <= 0) return `likely up to ${fmt(hi)} kcal`;
    return `likely ${fmt(lo)} to ${fmt(hi)} kcal`;
  }
  function mealValues(meal) {
    const r = meal.result || meal, ratio = meal.adjusted ? (meal.adjusted.kcal / Math.max(1, modelKcal(meal))) : (meal.portion || 1);
    return { kcal: Math.round(meal.adjusted?.kcal ?? modelKcal(meal) * (meal.portion || 1)), low: Math.round((meal.adjusted?.low ?? Number(r.kcal_low) * ratio) || 0), high: Math.round((meal.adjusted?.high ?? Number(r.kcal_high) * ratio) || 0) };
  }
  function renderToday(app) {
    const sums = calorieSummary();
    const max = Math.max(state.target * 1.25, sums.high, 1);
    const leftLow = Math.max(0, state.target - sums.kcal);
    const leftHigh = leftLow;
    let sentence =
      sums.kcal > state.target
        ? `About ${fmt(sums.kcal - state.target)} kcal over`
        : sums.kcal >= state.target
          ? "On target"
           : leftLow === leftHigh ? `About ${fmt(leftLow)} kcal left` : `About ${fmt(leftLow)} to ${fmt(leftHigh)} kcal left`;
    let bar = `<div class="bar">
        <i style="left:${Math.min(100, (sums.low / max) * 100)}%;width:${Math.max(0, Math.min(100, ((sums.high - sums.low) / max) * 100))}%">
        </i>
        <b style="left:${Math.min(98, (state.target / max) * 100)}%">
        </b>
        </div>`;
    app.innerHTML = `<section class="card">
        <div class="between">
        <h1>Eaten today</h1>
        <button class="link" data-action="target">of ${fmt(state.target)} kcal</button>
        </div>
        <div class="big-kcal">about ${fmt(sums.kcal)} kcal</div><div class="range">${likelyText(sums.low, sums.high)}</div>${bar}<p class="muted">${esc(sentence)}</p>
        </section>${state.authBanner ? `<div class="banner">${esc(state.authBanner)}</div>` : ""}${state.expired ? `<section class="card"><h2>Your sign-in expired.</h2><button class="btn lime" data-action="google">Sign in with Google</button></section>` : ""}${window.CutWatch ? window.CutWatch.todayHtml() : ""}${window.CutHistory ? window.CutHistory.homeHtml("budget") : ""}${state.limitBanner ? `<div class="banner">${esc(state.limitBanner)}</div>` : ""}<div id="photoStatus">${gymChecksHtml(true)}</div>${todayMeals().slice().reverse().map(mealCard).join("")}${todayMeals().length === 0 ? `<section class="card">
        <h2>Start with a photo</h2>
        <p class="muted">No meal in front of you? Photograph any packaged snack.</p>
        <div class="empty-actions">
        <button class="btn lime" data-action="camera">Snap a meal</button>
        <button class="btn soft" data-action="library">Choose a photo</button>
        </div>
        </section>` : ""}<div id="accountNudge">
        </div>${window.CutHistory ? window.CutHistory.homeHtml("trends") : ""}`;
    const installRow = !standalone() && !localStorage.getItem("cutInstallRowDismissed") && (ios || installPrompt)
      ? `<div class="install-row"><span>Put CUT on your home screen</span><button class="install-action" data-action="install-app">Add</button><button class="install-dismiss" data-action="dismiss-install-row" aria-label="Dismiss">×</button></div>` : "";
    if (installRow) app.insertAdjacentHTML("beforeend", installRow);
    const first = todayMeals().find((item) => item._sessionNew);
    if (first && state.supabase && !state.user && !localStorage.getItem("cutNudgeDismissed") && !first.dismissNudge) {
      $("#accountNudge").innerHTML =
        `<div class="note">Keep this log on any device: <button class="link" data-action="google">Continue with Google</button> <button class="link" data-action="dismiss-nudge">×</button>
        </div>`;
    }
  }
  function mealCard(meal) {
    if (meal.pending) {
      return `<section class="card meal">
        <img class="thumb" src="${esc(meal.thumb)}">
        <div class="meal-body">
        <div class="meal-title">Reading your photo...</div>
        <div class="muted">
        <span class="spin">
        </span> This usually takes a few seconds.</div>
        </div>
        </section>`;
    }
    if (meal.error) {
      return `<section class="card">
        <div class="meal">
        <img class="thumb" src="${esc(meal.thumb)}">
        <div class="meal-body">
        <b>Could not read photo</b>${showErrorHtml(meal.error)}</div>
        </div>
        </section>`;
    }
    if (meal.not_food) {
      return `<section class="card">
        <b>That does not look like food.</b>
        <div class="actions">
        <button class="chip" data-action="retake">Try another photo</button>
        <button class="chip" data-action="gym-same" data-id="${esc(meal.id)}">Log as gym instead</button>
        </div>
        </section>`;
    }
    const result = meal.result;
    return `<section class="card meal" data-action="meal-detail" data-id="${esc(meal.id)}">
        ${meal.thumb ? `<img class="thumb" src="${esc(meal.thumb)}" alt="">` : ""}
        <div class="meal-body">
        <div class="meal-title">${esc(result.title)}</div>
        <div class="big-kcal">about ${fmt(mealValues(meal).kcal)} kcal</div><div class="range">${likelyText(mealValues(meal).low, mealValues(meal).high)}</div>
        <div class="row">
        ${meal.adjusted ? `<span class="confidence">adjusted by you</span>` : `<button class="confidence" data-action="confidence" data-id="${esc(meal.id)}">${esc(result.confidence)} confidence</button>`}
        ${Math.abs((4 * result.protein + 4 * result.carbs + 9 * result.fat) - result.kcal) / Math.max(1, result.kcal) <= 0.15 ? `<span class="muted">Protein ${esc(Math.round(mealMacros(meal).protein))} g · Carbs ${esc(Math.round(mealMacros(meal).carbs))} g · Fat ${esc(Math.round(mealMacros(meal).fat))} g</span>` : `<span class="muted">Macros not shown: the model's numbers did not add up.</span>`}
        </div>${result.status === "needs_info" && result.question ? questionHtml(meal) : ""}</div>
        </section>`;
  }
  function showErrorHtml(error, action = "retry-meal") {
    const message = error.message === "limit" ? "Free photos for today are used up. Use your own key in Profile." : error.message || "Request failed.";
    return `<div class="note">${esc(message)} <button class="link" data-action="${esc(action)}" data-id="${esc(error.id || "")}">Retry</button></div>`;
  }
  function questionHtml(meal) {
    if (!state.photos[meal.id]) return `<button class="chip" data-action="skip-question" data-id="${esc(meal.id)}">Skip</button> <button class="chip" data-action="retake">Retake photo</button>`;
    return `<div class="note">${esc(meal.result.question.text)}</div>
        <div class="actions">${meal.result.question.options.map((option) => `<button class="chip" data-action="answer" data-id="${esc(meal.id)}" data-answer="${esc(option)}">${esc(option)}</button>`).join("")}<button class="chip" data-action="skip-question" data-id="${esc(meal.id)}">Skip</button>
        </div>`;
  }
  function renderGym(app) {
    const snap = `<button class="btn lime snap" data-action="camera">${$("#cameraButton svg").outerHTML}Snap your workout</button>
      ${gymChecksHtml(false)}`;
    const library = '<button class="link" data-action="library">Choose a workout photo</button>';
    const selectedDay = (state.plan && state.gymDay) || dayKey();
    const selectedDate = new Date(`${selectedDay}T12:00:00`);
    const selectedShort = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"][selectedDate.getDay()];
    const todayPlan = state.plan?.days?.[selectedShort];
    const logged = state.workouts.filter((item) => item.day === selectedDay);
    if (!state.plan) {
      app.innerHTML = `${snap}
        <details class="card">
        <summary>Follow a weekly plan (optional)</summary>
        <div class="grid" style="margin-top:12px">
        <button class="btn soft" data-action="plan-ppl">Push, Pull, Legs <span class="small"> · 6 days</span>
        </button>
        <button class="btn soft" data-action="plan-upper">Upper, Lower <span class="small"> · 4 days</span>
        </button>
        <button class="btn soft" data-action="plan-full">Full body x3 <span class="small"> · Mon, Wed, Fri</span>
        </button>
        </div>
        </details>${loggedList(logged)}${library}`;
      return;
    }
    const exercises = todayPlan?.exercises || [];
    const isRest = !todayPlan || !exercises.length;
    const viewingToday = selectedDay === dayKey();
    const dayLabel = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"][selectedDate.getDay()];
    const weekStrip = `<div class="weekstrip">${[0, 1, 2, 3, 4, 5, 6].map((offset) => { const d = new Date(); const monday = (d.getDay() + 6) % 7; d.setDate(d.getDate() - monday + offset); const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; const dn = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"][offset]; const planDay = state.plan?.days?.[dn]; const tick = state.workouts.some((w) => w.day === key); return `<button class="chip ${key === selectedDay ? "active" : ""}" data-action="gym-day" data-day="${key}">${key === dayKey() ? "TODAY" : dn.toUpperCase()}<br>${esc(planDay?.title || "Rest")}${tick ? " ✓" : ""}</button>`; }).join("")}</div>`;
    app.innerHTML = `${snap}${weekStrip}<section class="card">
        <div class="between">
        <div>
        <span class="tag">${viewingToday ? "Today" : esc(dayLabel)}: ${esc(todayPlan?.title || "Rest")}</span>
        <h1 style="margin-top:5px">${isRest ? "Rest day" : viewingToday ? "Your workout" : "Planned workout"}</h1>
        </div>
        <button class="link" data-action="change-plan">Remove plan</button>
        </div>${state.confirmPlan ? `<div class="inlineconfirm">Remove this plan? <button class="chip" data-action="confirm-remove-plan">Remove</button> <button class="chip" data-action="cancel-remove-plan">Cancel</button></div>` : ""}${
      !isRest
        ? exercises
            .map((exercise) => {
              const checked = logged.some((item) => String(item?.exercise || "").trim().toLowerCase() === String(exercise?.name || "").trim().toLowerCase());
              if (!viewingToday) return `<div class="checkrow"><span><b>${esc(exercise.name)}</b><span class="muted"> · ${esc(exercise.sets)} x ${esc(exercise.reps)}${checked ? " · done" : ""}</span></span></div>`;
              return `<label class="checkrow">
        <input type="checkbox" data-action="check-exercise" data-name="${esc(exercise.name)}" ${checked ? "checked" : ""}>
        <span>
        <b>${esc(exercise.name)}</b>
        <span class="muted"> · ${esc(exercise.sets)} x ${esc(exercise.reps)}</span>
        </span>
        </label>`;
            })
            .join("")
        : viewingToday ? "<p class=muted>Rest day. A photo still works if you train anyway.</p>" : "<p class=muted>Rest day.</p>"
    }</section>${viewingToday
      ? loggedList(logged)
      : `${loggedList(logged, dayLabel)}<button class="btn soft" data-action="gym-day" data-day="${esc(dayKey())}">Back to today</button>`}${library}`;
  }
  const categories = new Map(Object.entries({
    legs: "Legs", push: "Push", pull: "Pull", core: "Core", cardio: "Cardio", full_body: "Full body",
  }));
  function loggedList(items, label = "Today") {
    if (!items.length) {
      return "";
    }
    const counts = new Map();
    for (const item of items) {
      const category = categories.get(item.category);
      if (category) counts.set(category, (counts.get(category) || 0) + 1);
    }
    const summary = [`${label}: ${items.length} exercise${items.length === 1 ? "" : "s"}`,
      ...Array.from(counts, ([category, n]) => `${category} ${n}`)].join(" · ");
    return `<section class="card">
        <h2 class="workout-summary">${esc(summary)}</h2>${items.map((item) => `<div class="checkrow" data-workout="${esc(item.id)}">
        <span style="flex:1">
        <b>${esc(item.exercise)}</b>
        ${categories.has(item.category) ? `<span class="pill on">${esc(categories.get(item.category))}</span>` : ""}
        <span class="muted" style="white-space:nowrap"> · ${esc(item.sets)} x ${esc(item.reps)}${item.kg == null ? "" : ` · ${esc(item.kg)} kg`}</span>
        </span>
        <button class="link" data-action="edit-workout" data-id="${esc(item.id)}">Change</button>
        <button class="link" data-action="delete-workout" data-id="${esc(item.id)}">Delete</button>
        </div>`).join("")}</section>`;
  }
  function renderProof(app) {
    app.innerHTML = `<section class="card">
        <h1>How honest is the AI?</h1>
        <p class="muted">Checked against lab-weighed plates. Snack labels: not run yet.</p>
        </section>
        <section class="card" id="n5k">
        <h2>Nutrition5k</h2>
        <p class="muted">Loading benchmark...</p>
        </section>
        <section class="card" id="scoreboard">
        <h2>Snack label scoreboard</h2>
        <p class="muted">Loading...</p>
        </section>
        <section class="card">
        <h2>Race the models</h2>
        <p class="muted">Compare estimates for a photo, optionally against a pack label.</p>
        <div class="drop" data-action="arena-pick">
        <b>${state.arenaPhoto ? "Photo ready" : "Choose a food photo"}</b>
        </div>
        <div class="row" style="margin-top:10px">
        <input class="field" id="truth" type="number" min="0" placeholder="Label kcal (optional)">
        <button class="btn lime" data-action="race">Race the models</button>
        </div>
        <div id="arenaResults">
        </div>
        </section>`;
    loadProof();
  }
  async function loadProof() {
    const n5k = $("#n5k");
    const board = $("#scoreboard");
    const [n5kResult, benchResult] = await Promise.allSettled([api("/api/n5k"), api("/api/bench")]);
    if (n5k) {
      if (n5kResult.status === "fulfilled") {
        const data = n5kResult.value;
        const model = (data.models || [])[0] || {};
        const misses = model.confident_miss ?? 0;
        const count = model.n_confident ?? model.n_high_confidence ?? model.high_confidence_n ?? model.confident_n;
        n5k.innerHTML = `<h2>${esc(data.dataset)} · ${esc(data.n_plates)} lab-weighed plates</h2>
        <p>Test of ${esc(data.n_plates)} photographed plates weighed in a lab kitchen by Google researchers.</p>${(data.models || []).map((model) => {
          const hiMiss = Number(model.confident_miss ?? 0);
          const hiCount = model.n_confident ?? model.n_high_confidence ?? model.high_confidence_n ?? model.confident_n;
          const confLine = hiCount == null
            ? `${esc(hiMiss)} high-confidence answers missed, out of ${esc(model.n)} plates`
            : Number(hiCount) === 0
              ? "no high-confidence answers"
              : `${esc(hiMiss)} of ${esc(hiCount)} high-confidence answer${Number(hiCount) === 1 ? "" : "s"} missed`;
          const unreliable = Number(hiCount) >= 2 && hiMiss / Number(hiCount) >= 0.5;
          return `<div class="itemline">
        <b>${esc(model.label)}</b>
        <div class="note">Runs on ${esc(model.runs_on)} · Inside the range on ${esc(model.inside_range)} of ${esc(model.n)} lab-weighed plates · median error ${esc(model.median_abs_pct_error)}% · runs ${Number(model.mean_signed_pct_error) < 0 ? "low" : "high"} on average · ${confLine}${unreliable ? ". On this model the confidence label did not predict which answers were right." : ""}</div>
        </div>`;
        }).join("")}`;
      } else {
        n5k.innerHTML = n5kResult.reason?.status === 404 ? "<h2>Nutrition5k</h2><p>Not run yet</p>" : `<h2>Nutrition5k</h2><p>Could not load the results.</p><button class="link" data-action="retry-proof">Retry</button>`;
      }
    }
    if (board) {
      try {
        if (benchResult.status === "rejected") throw benchResult.reason;
        const d = benchResult.value;
        const rows = d.summary || [];
        if (!rows.length) {
          board.innerHTML = "<h2>Snack label scoreboard</h2><p>Not run yet</p>";
          return;
        }
        const totals = rows.reduce((n, x) => n + (x.inside || 0), 0);
        const count = rows.reduce((n, x) => n + (x.n_run || 0), 0);
        const miss = rows.slice().sort((a, b) => (b.confident_miss || 0) - (a.confident_miss || 0))[0];
        const names = Object.fromEntries(rows.map((x) => [x.contestant, x.label || x.contestant]));
        const snacks = d.rows || [];
        board.innerHTML = `<h2>Snack label scoreboard</h2>
        <p>Lab-weighed plates today. Snack labels: not run yet.</p><p>Label inside the range: ${esc(totals)} of ${esc(count)}. Most confident misses: ${miss ? `${esc(names[miss.contestant])} (${esc(miss.confident_miss || 0)})` : "none"}.</p>
        <div class="tablewrap">
        <table>
        <tr>
        <th>Contestant</th>
        <th>Run / failed</th>
        <th>Inside</th>
        <th>Confident miss</th>
        <th>Median width</th>
        <th>Median error</th>
        <th>Cost</th>
        <th>Median sec</th>
        </tr>${rows.map((x) => `<tr>
        <td>${esc(x.label || x.contestant)}</td>
        <td>${esc(x.n_run)} / ${esc(x.n_failed)}</td>
        <td>${esc(x.inside)}</td>
        <td>${esc(x.confident_miss)}</td>
        <td>${esc(x.median_width_pct ?? "-")}%</td>
        <td>${esc(x.median_ape_pct ?? "-")}%</td>
        <td>$${esc(x.total_cost_usd ?? "-")}</td>
        <td>${esc(x.median_seconds ?? "-")}</td>
        </tr>`).join("")}</table>
        </div>
        <details style="margin-top:12px">
        <summary>Every snack</summary>
        <div class="tablewrap">
        <table>
        <tr>
        <th>Snack</th>
        <th>Label kcal</th>${rows.map((x) => `<th>${esc(x.label || x.contestant)}</th>`).join("")}</tr>${snacks
          .map(
            (sn) =>
              `<tr><td>${esc(sn.name || sn.photo)}</td><td>${esc(sn.label_kcal ?? "-")}</td>${rows
                .map((cont) => {
                  const run = snacks.find((x) => x.photo === sn.photo && x.contestant === cont.contestant);
                  return `<td>${run && run.low != null && run.high != null ? `${fmt(run.low)}${Number(run.low) === Number(run.high) ? "" : ` to ${fmt(run.high)}`} kcal · ${run.low <= sn.label_kcal && sn.label_kcal <= run.high ? "inside" : "outside"}` : "-"}</td>`;
                })
                .join("")}</tr>`,
          )
          .join("")}</table></div></details>`;
      } catch (error) {
        board.innerHTML = error?.status === 404 ? "<h2>Snack label scoreboard</h2><p>Lab-weighed plates today. Snack labels: not run yet.</p>" : `<h2>Snack label scoreboard</h2><p>Could not load the results.</p><button class="link" data-action="retry-proof">Retry</button>`;
      }
    }
  }
  function renderProfile(app) {
    const monday = new Date();
    monday.setDate(monday.getDate() - (monday.getDay() + 6) % 7);
    const start = dayKey(monday);
    const workouts = state.workouts.filter(item => item.day >= start && item.day <= dayKey());
    const meals = todayMeals().filter(item => item.result && !item.pending && !item.error && !item.not_food);
    const user = state.user;
    const name = String(user?.user_metadata?.full_name || user?.user_metadata?.name || "").trim();
    const email = String(user?.email || "");
    app.innerHTML = `<section class="card">
        <div class="identity">
          <div class="avatar">${user ? esc(Array.from(name || email || "?")[0].toUpperCase()) : $('.nav [data-route="profile"] svg').outerHTML}</div>
          <div><h1>${esc(user ? name || email || "Signed in" : "Guest")}</h1>
          ${name && email ? `<div class="note">${esc(email)}</div>` : ""}</div>
        </div>
        <a class="link" href="/web/onboarding/index.html">Personalise Cut</a> <a class="link" href="#proof">How accurate is it? See the proof</a>
        <div id="account"></div>${state.free == null || getKey() || mock ? "" : `<p class="note">Free photos left today: ${esc(state.free)}</p>`}</section>
        <div class="stats">
          <div>Today<strong>about ${fmt(calorieSummary().kcal)} kcal</strong></div>
          <div>Meals today<strong>${fmt(meals.length)}</strong></div>
          <div>Workouts this week<strong>${fmt(workouts.length)}</strong></div>
        </div>
        <section class="card">
        <h2>Calorie target</h2>
        <p>${fmt(state.target)} kcal per day</p>
        <button class="link" data-action="target">Change target</button>
        </section>
        ${window.CutWatch ? window.CutWatch.cardHtml() : ""}
        ${standalone() || installComplete ? "" : `<section class="card install-card"><h2>Put CUT on your home screen</h2>${ios || installPrompt ? `<p class="muted">${ios ? "Keep CUT close by for quick access." : "Add CUT for quick access."}</p><button class="btn lime" data-action="install-app">Add to home screen</button>` : `<p class="muted">Open this page on your phone to add it to your home screen.</p>`}</section>`}
        <section class="card">
        <details id="keyBox">
        <summary>Use your own OpenAI key</summary>
        <p class="note">Your key is sent with your request and is not saved by this app unless you choose remember.</p>
        <label for="apiKey">OpenAI API key</label>
        <input class="field" id="apiKey" type="password" autocomplete="off" placeholder="sk-...">
        <label>
        <input id="rememberKey" type="checkbox"> Remember on this device</label>
        <div class="actions">
        <button class="btn soft" data-action="forget-key">Forget key</button>
        </div>
        </details>
        </section>
        <section class="card">
        <h2>This phone</h2>
        <p class="note">${state.user ? "A copy of your log is kept on this phone." : "Your log is stored on this phone."}</p>
        <button class="btn danger" data-action="delete-phone">Delete everything on this phone</button>${state.confirmPhone ? `<div class="inlineconfirm">Delete all app data on this phone? <button class="chip" data-action="delete-phone">Delete</button> <button class="chip" data-action="cancel-delete-phone">Cancel</button></div>` : ""}
        </section>
        <section class="card">
        <h2>Run it on your own laptop</h2>
        <p>Start the server with Python and open the local page.</p>
        <a href="https://github.com/Venkateshwaran-32/cut-shipmas#readme" target="_blank" rel="noopener">Read the setup guide</a>
        </section>
        <section class="card">
        <p class="note">Your photo is sent to the model provider to be analysed. The app keeps only a small thumbnail with your log entry.</p>
        <p class="note">Estimates only. Not medical or diet advice.</p>
        </section>`;
    const key = localStorage.getItem("cutOpenAIKey") || sessionKey;
    const keyField = $("#apiKey");
    if (keyField) keyField.value = key;
    const remember = $("#rememberKey");
    if (remember) remember.checked = Boolean(localStorage.getItem("cutOpenAIKey"));
    renderAccount();
  }
  async function loadMoreProof() {
    const target = $("#moreProof");
    if (!target) return;
    try {
      const data = await api("/api/n5k");
      target.innerHTML = `<p class="note">${(data.models || []).map((model) => {
        const count = model.n_confident ?? model.n_high_confidence ?? model.high_confidence_n ?? model.confident_n;
        const misses = model.confident_miss ?? 0;
        return `Inside the range on ${esc(model.inside_range)} of ${esc(model.n)} lab-weighed plates. ${count == null ? `${esc(misses)} high-confidence answers were misses, out of ${esc(model.n)} plates` : `${esc(misses)} of its ${esc(count)} high-confidence answers were misses`}. On this model the confidence label did not predict which answers were right.`;
      }).join(" ")} Lab-weighed plates today. Snack labels: not run yet.</p>`;
    } catch {
      target.innerHTML = "";
    }
  }
  function renderAccount() {
    const target = $("#account");
    if (!target) {
      return;
    }
    if (!state.user && (state.authUnavailable || !state.supabase)) {
      target.innerHTML = '<p class="note">Guest mode: your log stays on this phone.</p>';
      return;
    }
    if (!state.user) {
      target.innerHTML = '<button class="btn lime" data-action="google">Sign up or sign in with Google</button>';
      return;
    }
    target.innerHTML = `        <div class="actions">
        <button class="btn soft" data-action="signout">Sign out</button>
        <button class="btn danger" data-action="delete-account">Delete my data</button>
        </div><p class="note">Your log, photo thumbnails and steps are stored in this app's database under your account.</p>${state.confirmDelete ? `<div class="inlineconfirm">Delete your meals, workouts and settings?<div class="actions">
        <button class="chip" data-action="confirm-delete">Delete everything</button>
        <button class="chip" data-action="cancel-delete">Cancel</button>
        </div>
        </div>` : ""}`;
  }
  function renderToast() {
    const root = $("#overlayRoot");
    if (state.toast) {
      const canChange = state.toast.id && !state.toast.removed;
      root.innerHTML = `<div class="toast">${esc(state.toast.text)}${canChange ? ' <button data-action="toast-change">Change</button>' : ""}${state.toast.id ? `
        <button data-action="toast-undo">Undo</button>` : ""}
        </div>`;
    } else if (!state.sheet) {
      root.innerHTML = "";
    }
  }
  function showToast(toast) {
    if (toastTimer) clearTimeout(toastTimer);
    state.toast = toast;
    renderToast();
    toastTimer = setTimeout(() => {
      state.toast = null;
      toastTimer = null;
      renderToast();
    }, 8000);
  }
  function openSheet(title, content) {
    if (!state.sheet) lastSheetChange = Date.now();
    const root = $("#overlayRoot");
    const scrolled = state.sheet ? root.querySelector(".sheet")?.scrollTop || 0 : 0;
    state.sheet = { title, content };
    root.innerHTML = `<div class="sheetback" data-action="backdrop">
        <section class="sheet">
        <div class="sheethead">
        <h2>${esc(title)}</h2>
        <button class="close" data-action="close-sheet">×</button>
        </div>${content}</section>
        </div>`;
    const sheet = root.querySelector(".sheet");
    if (sheet) {
      sheet.scrollTop = scrolled;
      const confirm = sheet.querySelector(".inlineconfirm");
      if (confirm && confirm.scrollIntoView) confirm.scrollIntoView({ block: "center" });
    }
  }
  function closeSheet() {
    lastSheetChange = Date.now();
    state.sheet = null;
    state.confirmMeal = null;
    render();
  }
  function installHelpSheet() {
    const steps = `${inApp ? `<p>Open this page in Safari first.</p>` : ""}<ol class="install-steps"><li>Tap the Share button (the square with an arrow) in Safari's bar.</li><li>Scroll down and tap Add to Home Screen.</li><li>Tap Add.</li></ol>`;
    openSheet("Add CUT to your home screen", steps);
  }
  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    installPrompt = event;
    render();
  });
  window.addEventListener("appinstalled", () => {
    installPrompt = null;
    installComplete = true;
    render();
    showToast({ text: "Added to your home screen." });
  });
  function targetSheet() {
    state.targetDraft = state.target;
    openSheet(
      "Daily calorie target",
      `<label for="targetRange">Target: <span id="targetValue">${fmt(state.target)}</span> kcal</label>
        <input id="targetRange" type="range" min="1200" max="4000" step="50" value="${esc(state.target)}">
        <button class="btn lime" data-action="save-target">Save target</button>`,
    );
  }
  function mealDetail(id) {
    const meal = state.meals.find((item) => item.id === id);
    if (!meal) {
      return;
    }
    const result = meal.result;
    const items = modelItems(meal);
    const grams = meal.adjusted?.items || items.map((item) => Math.round(Number(item.grams || 0) * (meal.portion || 1)));
    const values = mealValues(meal);
    openSheet(
      "Meal details",
      `${meal.thumb ? `<img class="thumb" style="width:auto;height:auto;max-width:200px;max-height:200px;display:block;margin:0 auto" src="${esc(meal.thumb)}">` : ""}<h2 style="margin-top:12px">${esc(result.title)}</h2>
        <p class="big-kcal">about <span id="detailKcal">${fmt(values.kcal)}</span> kcal</p><p class="range" id="detailRange">${likelyText(values.low, values.high)}</p>
        <div class="actions">${[0.5, 1, 1.5, 2].map((value) => `<button class="chip ${meal.portion === value ? "active" : ""}" data-action="portion" data-id="${esc(id)}" data-value="${value}">${value === 0.5 ? "Half" : `${value}x`}</button>`).join("")}</div>
        <label>Rename</label>
        <input class="field" id="renameMeal" value="${esc(result.title)}">
        <h3 style="margin-top:16px">Items</h3>${items.length ? items.map((item, i) => `<div class="portion-row"><div class="portion-read"><b>${esc(item.name)}</b><span><span id="grams-${i}">${fmt(grams[i])}</span> g · <span id="itemkcal-${i}">${fmt(Number(item.kcal || 0) * (Number(grams[i] || 0) / Math.max(1, Number(item.grams || 0))) )}</span> kcal</span></div><input class="portion-slider" data-item-index="${i}" data-model-grams="${esc(item.grams)}" data-model-kcal="${esc(item.kcal)}" aria-label="${esc(item.name)} grams" type="range" min="0" max="${Math.max(5, Math.floor(Number(item.grams || 0) * 2.5 / 5) * 5)}" step="5" value="${esc(grams[i])}"></div>`).join("") : `<div class="portion-row"><label>Whole meal · <span id="wholePercent">${Math.round((meal.portion || 1) * 100)}</span>%</label><input class="portion-slider" id="wholeMealSlider" type="range" min="50" max="250" step="5" value="${Math.round((meal.portion || 1) * 100)}"></div>`}${(result.analysis?.assumptions || []).map((item) => `<p class="note">${esc(item)}</p>`).join("")}<button class="link" data-action="reset-meal" data-id="${esc(id)}">Reset to the model's estimate</button><div class="actions">
        <button class="btn soft" data-action="save-rename" data-id="${esc(id)}">Save name</button>
        ${state.confirmMeal === id ? `<div class="inlineconfirm">Delete this meal? <button class="chip" data-action="confirm-meal-delete" data-id="${esc(id)}">Delete</button> <button class="chip" data-action="cancel-meal-delete" data-id="${esc(id)}">Cancel</button></div>` : `<button class="btn danger" data-action="delete-meal" data-id="${esc(id)}">Delete</button>`}
        </div>`,
    );
  }
  function fileToData(file, maxSide, quality) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onerror = reject;
      reader.onload = () => {
        const image = new Image();
        image.onerror = reject;
        image.onload = () => {
          const scale = Math.min(1, maxSide / Math.max(image.width, image.height));
          const canvas = document.createElement("canvas");
          canvas.width = Math.max(1, Math.round(image.width * scale));
          canvas.height = Math.max(1, Math.round(image.height * scale));
          canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
          resolve(canvas.toDataURL("image/jpeg", quality));
        };
        image.src = reader.result;
      };
      reader.readAsDataURL(file);
    });
  }
  async function handlePhoto(file, kind) {
    state.meals = state.meals.filter((item) => !item.not_food && !item.error);
    if (!file) {
      return;
    }
    try {
      const photo = await fileToData(file, 1024, 0.8);
      const thumb = await fileToData(file, 200, 0.76);
      const id = uid();
      state.photos[id] = photo;
      if (kind === "gym") {
        location.hash = "#gym";
        state.route = "gym";
        await sendGym(id, photo, thumb);
        return;
      }
      location.hash = "#today";
      state.route = "today";
      const record = {
        id,
        day: dayKey(),
        thumb,
        pending: true,
        portion: 1,
        _sessionNew: true,
      };
      state.meals.push(record);
      render();
      await sendMeal(id, photo, thumb, []);
    } catch {
      state.limitBanner = "Could not open that image. Please choose another photo.";
      render();
    }
  }
  async function sendMeal(id, photo, thumb, answers) {
    const record = state.meals.find((item) => item.id === id);
    if (record) {
      record.pending = true;
      record.error = null;
      render();
    }
    try {
      const data = await api("/api/meal", { photo_b64: photo, answers, note: "" }, true);
      state.free = data?.free_left ?? state.free;
      if (data.meal.analysis?.not_food) {
        Object.assign(record, {
          pending: false,
          not_food: true,
          _transient: true,
        });
        if (!record.checkedGym) {
          record.checkedGym = true;
          state.meals = state.meals.filter(item => item !== record);
          await sendGym(id, photo, thumb, record);
        }
      } else {
        Object.assign(record, {
          pending: false,
          result: data.meal,
          thumb,
          portion: record?.portion || 1,
        });
      }
      if (data.free_left === 0) {
        state.limitBanner =
          "Free photos for today are used up. Use your own key (Profile), or run it on your own laptop.";
      }
      if (!record._transient && !record.pending) {
        await persistMeal(record);
      }
    } catch (error) {
      if (record) {
        record.pending = false;
        record.error = { message: error.message, status: error.status, id: record.id };
        saveLocal();
      }
      if (error.status === 429) {
        state.limitBanner =
          "Free photos for today are used up. Use your own key (Profile), or run it on your own laptop.";
      }
    }
    render();
  }
  const templates = {
    ppl: {
      template: "ppl",
      days: {
        mon: {
          title: "Push",
          exercises: [
            { name: "Bench press", sets: 3, reps: 8 },
            { name: "Overhead press", sets: 3, reps: 10 },
            { name: "Incline dumbbell press", sets: 3, reps: 10 },
            { name: "Lateral raise", sets: 3, reps: 12 },
            { name: "Triceps pushdown", sets: 3, reps: 12 },
          ],
        },
        tue: {
          title: "Pull",
          exercises: [
            { name: "Lat pulldown", sets: 3, reps: 10 },
            { name: "Seated row", sets: 3, reps: 10 },
            { name: "Dumbbell row", sets: 3, reps: 10 },
            { name: "Face pull", sets: 3, reps: 15 },
            { name: "Biceps curl", sets: 3, reps: 12 },
          ],
        },
        wed: {
          title: "Legs",
          exercises: [
            { name: "Squat", sets: 3, reps: 8 },
            { name: "Leg press", sets: 3, reps: 12 },
            { name: "Romanian deadlift", sets: 3, reps: 10 },
            { name: "Leg curl", sets: 3, reps: 12 },
            { name: "Calf raise", sets: 3, reps: 15 },
          ],
        },
        thu: {
          title: "Push",
          exercises: [
            { name: "Dumbbell bench press", sets: 3, reps: 10 },
            { name: "Shoulder press", sets: 3, reps: 10 },
            { name: "Cable fly", sets: 3, reps: 12 },
            { name: "Lateral raise", sets: 3, reps: 15 },
            { name: "Triceps extension", sets: 3, reps: 12 },
          ],
        },
        fri: {
          title: "Pull",
          exercises: [
            { name: "Assisted pull-up", sets: 3, reps: 8 },
            { name: "Chest-supported row", sets: 3, reps: 10 },
            { name: "Straight-arm pulldown", sets: 3, reps: 12 },
            { name: "Rear delt fly", sets: 3, reps: 15 },
            { name: "Hammer curl", sets: 3, reps: 12 },
          ],
        },
        sat: {
          title: "Legs",
          exercises: [
            { name: "Front squat", sets: 3, reps: 8 },
            { name: "Hip thrust", sets: 3, reps: 10 },
            { name: "Leg extension", sets: 3, reps: 12 },
            { name: "Seated leg curl", sets: 3, reps: 12 },
            { name: "Calf raise", sets: 3, reps: 15 },
          ],
        },
        sun: { title: "Rest", exercises: [] },
      },
    },
    upper: {
      template: "upper_lower",
      days: {
        mon: {
          title: "Upper",
          exercises: [
            { name: "Bench press", sets: 3, reps: 8 },
            { name: "Lat pulldown", sets: 3, reps: 10 },
            { name: "Seated row", sets: 3, reps: 10 },
            { name: "Overhead press", sets: 3, reps: 10 },
            { name: "Biceps curl", sets: 3, reps: 12 },
          ],
        },
        tue: {
          title: "Lower",
          exercises: [
            { name: "Squat", sets: 3, reps: 8 },
            { name: "Romanian deadlift", sets: 3, reps: 10 },
            { name: "Leg press", sets: 3, reps: 12 },
            { name: "Leg curl", sets: 3, reps: 12 },
            { name: "Calf raise", sets: 3, reps: 15 },
          ],
        },
        wed: { title: "Rest", exercises: [] },
        thu: {
          title: "Upper",
          exercises: [
            { name: "Incline dumbbell press", sets: 3, reps: 10 },
            { name: "Assisted pull-up", sets: 3, reps: 8 },
            { name: "Dumbbell row", sets: 3, reps: 10 },
            { name: "Lateral raise", sets: 3, reps: 12 },
            { name: "Triceps pushdown", sets: 3, reps: 12 },
          ],
        },
        fri: {
          title: "Lower",
          exercises: [
            { name: "Front squat", sets: 3, reps: 8 },
            { name: "Hip thrust", sets: 3, reps: 10 },
            { name: "Leg extension", sets: 3, reps: 12 },
            { name: "Seated leg curl", sets: 3, reps: 12 },
            { name: "Calf raise", sets: 3, reps: 15 },
          ],
        },
        sat: { title: "Rest", exercises: [] },
        sun: { title: "Rest", exercises: [] },
      },
    },
    full: {
      template: "full_body_x3",
      days: {
        mon: {
          title: "Full body",
          exercises: [
            { name: "Goblet squat", sets: 3, reps: 10 },
            { name: "Dumbbell bench press", sets: 3, reps: 10 },
            { name: "Lat pulldown", sets: 3, reps: 10 },
            { name: "Dumbbell Romanian deadlift", sets: 3, reps: 10 },
          ],
        },
        tue: { title: "Rest", exercises: [] },
        wed: {
          title: "Full body",
          exercises: [
            { name: "Leg press", sets: 3, reps: 12 },
            { name: "Seated row", sets: 3, reps: 10 },
            { name: "Overhead press", sets: 3, reps: 10 },
            { name: "Hip thrust", sets: 3, reps: 10 },
          ],
        },
        thu: { title: "Rest", exercises: [] },
        fri: {
          title: "Full body",
          exercises: [
            { name: "Split squat", sets: 3, reps: 10 },
            { name: "Incline dumbbell press", sets: 3, reps: 10 },
            { name: "Assisted pull-up", sets: 3, reps: 8 },
            { name: "Leg curl", sets: 3, reps: 12 },
          ],
        },
        sat: { title: "Rest", exercises: [] },
        sun: { title: "Rest", exercises: [] },
      },
    },
  };
  function gymChecksHtml(onToday) {
    return Array.from(state.gymChecks.values()).filter(check => Boolean(check.meal) === onToday)
      .map(check => {
        let html;
        if (check.workoutId) {
          const row = todayWorkouts().find(item => item.id === check.workoutId);
          if (!row) return "";
          html = `<section class="card" data-workout="${esc(row.id)}">
            <b>Logged a workout: ${esc(row.exercise)} ${esc(row.sets)} x ${esc(row.reps)}</b>
            <div><a class="link" href="#gym" data-action="view-gym">View in Gym</a></div></section>`;
        } else if (check.error) {
          html = `<section class="card">${showErrorHtml(check.error, "retry-gym")}</section>`;
        } else if (check.missed) {
          html = `<section class="card"><b>That does not look like a workout.</b>
            <div class="actions"><button class="chip" data-action="retake">Retake</button></div></section>`;
        } else if (check.result) {
          html = gymChoiceHtml(check.result, check.other);
        } else {
          html = `<section class="card"><span class="spin"></span> ${onToday ? "Not food. Checking if it is a workout..." : "Checking workout..."}</section>`;
        }
        return `<div data-check="${esc(check.id)}">${html}</div>`;
      }).reverse().join("");
  }
  async function sendGym(id, photo, thumb, meal = null) {
    state.gymDay = null;
    for (const [key, prior] of state.gymChecks) {
      if (prior.missed || (meal && prior.workoutId)) state.gymChecks.delete(key);
    }
    const check = { id, thumb, meal };
    state.gymChecks.set(id, check);
    render();
    try {
      const data = await api(
        "/api/gym",
        {
          photo_b64: photo,
          plan_today: (state.plan?.days?.[dayName()]?.exercises || [])
            .filter((item) => item && typeof item.name === "string" && item.name.trim())
            .map((item) => ({ name: item.name, sets: Number(item.sets) || 0, reps: Number(item.reps) || 0 })),
          logged_today: state.workouts
            .filter((item) => item.day === dayKey() && typeof item.exercise === "string")
            .map((item) => item.exercise),
        },
        true,
      );
      state.free = data?.free_left ?? state.free;
      const result = data?.gym || { not_equipment: true, equipment: null, matches: [] };
      if (state.gymChecks.get(id) !== check) return;
      const first = result.matches?.[0];
      if (result.not_equipment || !first?.exercise) {
        check.missed = true;
      } else {
        check.result = result;
        if (first.confidence === "high") {
          logPhoto(check, first.exercise);
          return;
        }
      }
    } catch (error) {
      check.error = error;
    }
    if (meal && (check.error || check.missed) && state.gymChecks.get(id) === check) {
      state.gymChecks.delete(id);
      state.meals.push(meal);
    }
    render();
  }
  function logPhoto(check, name) {
    const planned = findPlanned(name);
    const last = previousWorkout(name);
    state.gymDay = null;
    const record = logWorkout(name, planned?.sets ?? last?.sets ?? 3, planned?.reps ?? last?.reps ?? 10,
      lastWeight(name), "photo_chip", Boolean(planned), check.result.equipment?.name || "", check.result.category);
    if (check.meal) check.workoutId = record.id;
    else state.gymChecks.delete(check.id);
    showToast({ text: `Logged: ${name} ${record.sets} x ${record.reps}`, id: record.id });
    render();
    document.querySelector(`[data-workout="${record.id}"]`)?.scrollIntoView({ block: "center" });
  }
  function dayName() {
    return ["sun", "mon", "tue", "wed", "thu", "fri", "sat"][new Date().getDay()];
  }
  function gymChoiceHtml(result, other) {
    return `<section class="card">
        <span class="tag">${esc(result.equipment?.name || "Workout")}</span> <span class="confidence">${esc(result.equipment?.confidence || result.matches[0].confidence || "low")} confidence</span>
        <h2 style="margin-top:10px">Which one?</h2>
        <div class="actions">${(
      result.matches || []
    )
      .slice(0, 3)
      .map(
        (item) =>
          `<button class="chip" data-action="gym-log" data-exercise="${esc(item?.exercise)}" data-inplan="${Boolean(item?.in_plan)}">${esc(item?.exercise)}</button>`,
      )
      .join(
        "",
      )}<button class="chip" data-action="gym-other">Something else</button>
        <button class="link" data-action="dismiss-gym">Dismiss</button>
        </div>${other ? `<div class="row" style="margin-top:10px">
        <input name="otherExercise" class="field" placeholder="Exercise name">
        <button class="btn lime" data-action="gym-custom-log">Log</button>
        </div>` : ""}</section>`;
  }
  function findPlanned(name) {
    const normalized = String(name || "").trim().toLowerCase();
    return state.plan?.days?.[dayName()]?.exercises?.find((item) => String(item?.name || "").trim().toLowerCase() === normalized);
  }
  function previousWorkout(name, weighted = false) {
    const key = String(name).trim().toLowerCase();
    return state.workouts.reduce((last, row) => {
      if ((weighted && row.kg == null) || String(row.exercise).trim().toLowerCase() !== key) return last;
      return !last || Date.parse(row.done_at || row.day) >= Date.parse(last.done_at || last.day) ? row : last;
    }, null);
  }
  function lastWeight(name) {
    return previousWorkout(name, true)?.kg ?? null;
  }
  function workoutRecord(id, name, sets, reps, kg, source, asPlanned, equipment = "", category) {
    return {
      id,
      user_id: state.user?.id || null,
      day: dayKey(),
      done_at: new Date().toISOString(),
      exercise: name,
      equipment,
      sets: Number(sets),
      reps: Number(reps),
      kg: kg === "" || kg == null ? null : Number(kg),
      source,
      as_planned: asPlanned,
      ...(categories.has(category) || category === "other" ? { category } : {}),
    };
  }
  function logWorkout(...args) {
    const record = workoutRecord(uid(), ...args);
    state.workouts.push(record);
    persistWorkout(record);
    return record;
  }
  // A confirmation owns a stable id, so retrying a failed upsert cannot duplicate it.
  function askLogHandlers(owner) {
    const sameOwner = () => (state.user?.id || "guest") === owner;
    async function save(record, isMeal) {
      if (!sameOwner()) throw Error("Account changed");
      const items = isMeal ? state.meals : state.workouts;
      if (items.some(item => item.id === record.id)) return;
      if (state.user) {
        if (!state.client) throw Error("No connection");
        const result = await (isMeal ? persistMeal(record) : persistWorkout(record));
        if (result?.error || !sameOwner()) throw Error("Save failed");
        // Account synchronisation can replace the arrays while the request runs.
        const current = isMeal ? state.meals : state.workouts;
        if (!current.some(item => item.id === record.id)) current.push(record);
      } else {
        items.push(record);
        if (!saveLocal()) {
          items.pop();
          throw Error("No storage");
        }
      }
      if (!isMeal) state.gymDay = null;
      if (state.route !== "ask") render();
    }
    return {
      async logMeal(title, id, meal) {
        if (!meal) throw Error("Missing estimate");
        const result = { ...meal, status: "done", confidence: "low", question: null,
          analysis: { items: [], assumptions: ["Estimated from your description in Ask. Adjust the portion if needed."] } };
        await save({ id, day: dayKey(), eaten_at: new Date().toISOString(), portion: 1, thumb: null, result }, true);
        return "Meal added to Today.";
      },
      async logWorkout(title, id, workout) {
        const { sets, reps, kg, category } = workout;
        await save(workoutRecord(id, title, sets, reps, kg, "manual", false, "", category), false);
        return "Workout added to Gym.";
      },
    };
  }
  function editWorkout(id) {
    const item = state.workouts.find((row) => row.id === id);
    if (!item) {
      return;
    }
    openSheet(
      "Change sets",
      `<label>Sets: <span id="setsValue">${esc(Number(item.sets) || 1)}</span>
        </label>
        <input id="setsRange" type="range" min="1" max="8" value="${esc(Number(item.sets) || 1)}">
        <label>Reps: <span id="repsValue">${esc(Number(item.reps) || 1)}</span>
        </label>
        <input id="repsRange" type="range" min="1" max="30" value="${esc(Number(item.reps) || 1)}">
        <label>Weight (kg), optional</label>
        <input id="kgInput" class="field" type="range" min="0" max="300" step="2.5" value="${esc(Number(item.kg) || 0)}">
        <p id="weightValue">${Number(item.kg) ? `Weight: ${esc(Number(item.kg))} kg` : "Bodyweight"}</p>
        <button class="btn lime" data-action="save-workout" data-id="${esc(id)}">Save changes</button>`,
    );
  }
  function getKey() {
    return $("#apiKey")?.value || sessionKey || localStorage.getItem("cutOpenAIKey") || "";
  }
  let photoKind;
  function openCameraSheet() {
    photoKind = "food";
    openSheet(
      "Add a photo",
      `<div class="grid">
        <button class="btn lime" data-action="take-photo">Take a photo</button>
        <button class="btn soft" data-action="choose-photo">Choose a photo</button>
        </div>`,
    );
  }
  async function signIn() {
    if (!state.client) {
      return;
    }
    await state.client.auth.signInWithOAuth({
      provider: "google",
      options: { redirectTo: location.origin + "/", queryParams: {}, },
    });
  }
  async function syncCloud() {
    if (!state.client || !state.user) {
      return;
    }
    const userId = state.user.id;
    const [{ data: meals }, { data: workouts }, { data: settings }] = await Promise.all([
      state.client.from("cut_meals").select("*").eq("user_id", userId),
      state.client.from("cut_workouts").select("*").eq("user_id", userId),
      state.client.from("cut_settings").select("*").eq("user_id", userId).maybeSingle(),
    ]);
    state.meals = (meals || []).map((row) => ({
      ...row,
      result: {
        title: row.title,
        kcal: row.kcal,
        kcal_low: row.kcal_low,
        kcal_high: row.kcal_high,
        protein: row.protein,
        carbs: row.carbs,
        fat: row.fat,
        confidence: row.confidence,
        analysis: row.detail?.analysis || {},
        items: row.detail?.analysis?.items || [],
        question: row.detail?.question || null,
        status: row.detail?.status || "done",
      },
      adjusted: row.detail?.adjusted || null,
    }));
    state.workouts = workouts || [];
    state.settings = settings || null;
    state.target = settings?.target_kcal || 2000;
    state.plan = settings?.plan || null;
  }
  async function persistMeal(record) {
    if (!state.client || !state.user || !record.result) {
      saveLocal();
      return;
    }
    const result = record.result;
    const row = {
      id: record.id,
      user_id: state.user.id,
      day: record.day,
      eaten_at: record.eaten_at || new Date().toISOString(),
      title: result.title,
      kcal: result.kcal,
      kcal_low: result.kcal_low,
      kcal_high: result.kcal_high,
      protein: result.protein,
      carbs: result.carbs,
      fat: result.fat,
      confidence: result.confidence,
      portion: record.portion,
      thumb: record.thumb,
      detail: {
        analysis: result.analysis,
        adjusted: record.adjusted || null,
        question: result.question,
        status: result.status,
      },
    };
    return state.client.from("cut_meals").upsert(row);
  }
  async function uploadWorkout(item, userId) {
    const row = { ...item, user_id: userId };
    const result = await state.client.from("cut_workouts").upsert(row);
    // Older account databases may not have the optional category column yet.
    if (row.category && ["PGRST204", "42703"].includes(result.error?.code) &&
        /category/i.test(result.error.message)) {
      delete row.category;
      return state.client.from("cut_workouts").upsert(row);
    }
    return result;
  }
  async function persistWorkout(item) {
    if (!state.client || !state.user) {
      saveLocal();
      return;
    }
    return uploadWorkout(item, state.user.id);
  }
  async function persistSettings() {
    state.settings = {
      user_id: state.user?.id || null,
      target_kcal: state.target,
      plan: state.plan,
      updated_at: new Date().toISOString(),
    };
    if (state.client && state.user) {
      await state.client.from("cut_settings").upsert(state.settings);
    }
    saveLocal();
  }
  async function migrateGuestData() {
    const guest = readLocal();
    if (!guest.meals?.length && !guest.workouts?.length && !guest.settings) {
      return;
    }
    const userId = state.user.id;
    let allUploaded = true;
    for (const meal of guest.meals || []) {
      const result = meal.result || meal;
      if (!Number.isFinite(Number(result.kcal_low))) continue;
      const upload = await state.client.from("cut_meals").upsert({
        id: meal.id,
        user_id: userId,
        day: meal.day,
        eaten_at: meal.eaten_at || new Date().toISOString(),
        title: result.title,
        kcal: result.kcal,
        kcal_low: result.kcal_low,
        kcal_high: result.kcal_high,
        protein: result.protein,
        carbs: result.carbs,
        fat: result.fat,
        confidence: result.confidence,
        portion: meal.portion || 1,
        thumb: meal.thumb,
        detail: {
          analysis: result.analysis || meal.detail || {},
          adjusted: meal.adjusted || null,
          question: result.question,
          status: result.status,
        },
      });
      if (upload.error) allUploaded = false;
    }
    for (const item of guest.workouts || []) {
      const upload = await uploadWorkout(item, userId);
      if (upload.error) allUploaded = false;
    }
    if (guest.settings) {
      const upload = await state.client.from("cut_settings").upsert({
        user_id: userId,
        target_kcal: guest.settings.target_kcal || state.target,
        plan: guest.settings.plan || state.plan,
        updated_at: new Date().toISOString(),
      });
      if (upload.error) allUploaded = false;
    }
    if (allUploaded) localStorage.removeItem(storeKey);
  }
  function watchContext() {
    return {
      mock,
      status: state.serverStatus,
      dayKey,
      esc,
      fmt,
      toast: (message) => showToast({ text: message }),
      rerender: render,
      getUser: () => state.user,
      getClient: () => state.client,
    };
  }
  function clearPhoneData() {
    [storeKey, "cutNudgeDismissed", "cutOpenAIKey"].forEach((key) => localStorage.removeItem(key));
    state.toast = null;
    state.gymChecks.clear();
    state.meals = [];
    state.workouts = [];
    state.settings = null;
    state.plan = null;
    state.target = 2000;
  }
  async function initialize() {
    const watchReturn = new URLSearchParams(location.search).has("state");
    const authText = watchReturn ? "" : authErrorText();
    if (authText) {
      state.authBanner = `Google sign-in did not finish: ${authText}`;
      cleanAuthParams(["error", "error_description", "error_code"]);
    }
    const local = readLocal();
    state.meals = (local.meals || []).map((meal) => ({
      ...meal,
      result: meal.result || { ...meal, analysis: meal.detail || {} },
      portion: meal.portion || 1,
    }));
    state.workouts = local.workouts || [];
    state.settings = local.settings;
    state.target = local.settings?.target_kcal || 2000;
    state.plan = local.settings?.plan || null;
    const authReply = authReplyPresent();
    if (authText) {
      state.route = "today";
    } else if (location.hash && !authReply && !/[?&](?:code|error|error_description)=/.test(location.search)) {
      state.route = currentRoute();
    } else if (!location.hash && !authReply) {
      location.hash = "#today";
    }
    if (mock) {
      state.free = 7;
      state.supabase = null;
      state.serverStatus = { watch: { google_client_id: "mock" } };
      if (window.CutWatch) window.CutWatch.init(watchContext());
      if (window.CutHistory) window.CutHistory.init({ mock, dayKey, esc, fmt, rerender: render, getMeals: () => state.meals.map((meal) => { try { const kcal = mealValues(meal).kcal; const r = meal.result || {}; const adds = Math.abs((4 * r.protein + 4 * r.carbs + 9 * r.fat) - r.kcal) / Math.max(1, r.kcal) <= 0.15; const protein = adds ? mealMacros(meal).protein : NaN; return Number.isFinite(kcal) ? { ...meal, kcal, protein_g: Number.isFinite(protein) ? protein : null } : meal; } catch { return meal; } }), getTarget: () => state.target });
      render();
      return;
    }
    if (state.route === "ask") render();
    try {
      const status = await api("/api/status");
      state.free = status.free_left ?? null;
      state.serverStatus = status;
      if (window.CutWatch) window.CutWatch.init(watchContext());
      if (window.CutHistory) window.CutHistory.init({ mock, dayKey, esc, fmt, rerender: render, getMeals: () => state.meals.map((meal) => { try { const kcal = mealValues(meal).kcal; const r = meal.result || {}; const adds = Math.abs((4 * r.protein + 4 * r.carbs + 9 * r.fat) - r.kcal) / Math.max(1, r.kcal) <= 0.15; const protein = adds ? mealMacros(meal).protein : NaN; return Number.isFinite(kcal) ? { ...meal, kcal, protein_g: Number.isFinite(protein) ? protein : null } : meal; } catch { return meal; } }), getTarget: () => state.target });
      const pills = [];
      if (status.free_left != null) {
        pills.push(`<span class="pill">${esc(status.free_left)} free left</span>`);
      }
      $("#pills").innerHTML = pills.join("");
      state.supabase = status.supabase || null;
      if (!mock && !document.querySelector('link[href*="fonts.googleapis.com"]')) {
        const font = document.createElement("link");
        font.rel = "stylesheet";
        font.href = "https://fonts.googleapis.com/css2?family=Figtree:wght@400;600;700;900&display=swap";
        document.head.append(font);
      }
      if (state.supabase?.url && state.supabase?.anon_key) {
        await loadSupabase();
      }
    } catch {
      $("#pills").innerHTML = '<span class="pill">offline</span>';
      state.authUnavailable = true;
    }
    if (!state.user && new URLSearchParams(location.search).has("code")) cleanAuthParams(["code"]);
    render();
  }
  async function loadSupabase() {
    const callbackCode = new URLSearchParams(location.search).has("code");
    await new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2.45.4/dist/umd/supabase.min.js";
      script.onload = resolve;
      script.onerror = reject;
      document.head.append(script);
    });
    state.client = window.supabase.createClient(state.supabase.url, state.supabase.anon_key, {
      auth: { flowType: "pkce", detectSessionInUrl: true, persistSession: true },
    });
    const sessionResult = await state.client.auth.getSession();
    state.user = sessionResult.data.session?.user || null;
    if (window.CutWatch) window.CutWatch.onUser(state.user);
    if (state.user && new URLSearchParams(location.search).has("code")) cleanAuthParams(["code"]);
    if (!state.user && callbackCode) {
      cleanAuthParams(["code"]);
      state.authBanner = "Google sign-in did not finish. Please try again.";
    }
    if (state.user) {
      await migrateGuestData();
      await syncCloud();
      if (callbackCode) {
        goToday();
        showToast({ text: `Signed in as ${state.user.email || "your account"}` });
      }
    }
    let knownUserId = state.user?.id || null;
    let toastedUserId = null;
    state.client.auth.onAuthStateChange((_event, session) => {
      const nextUser = session?.user || null;
      const nextId = nextUser?.id || null;
      state.user = nextUser;
      if (nextUser && new URLSearchParams(location.search).has("code")) cleanAuthParams(["code"]);
      if (window.CutWatch) window.CutWatch.onUser(nextUser);
      if (nextId !== knownUserId) {
        knownUserId = nextId;
        setTimeout(async () => {
          if (state.user?.id === nextId && nextUser) {
            await migrateGuestData();
            await syncCloud();
            if (toastedUserId !== nextId) {
              toastedUserId = nextId;
              state.authBanner = "";
              state.expired = false;
              goToday();
              showToast({ text: `Signed in as ${nextUser.email || "your account"}` });
            }
          } else if (!nextUser) {
            clearPhoneData();
            if (window.CutWatch) window.CutWatch.clearLocal();
          }
          render();
        }, 0);
      }
    });
  }
  document.addEventListener("click", async (event) => {
    if (Date.now() - lastSheetChange < 250) return;
    const target = event.target.closest("[data-action]");
    if (!target) {
      return;
    }
    const action = target.dataset.action;
    if (action === "install-app") {
      if (ios) { installHelpSheet(); return; }
      if (installPrompt) {
        const promptEvent = installPrompt;
        installPrompt = null;
        await promptEvent.prompt();
        await promptEvent.userChoice;
        render();
      }
      return;
    }
    if (action === "dismiss-install-row") {
      localStorage.setItem("cutInstallRowDismissed", "1");
      render();
      return;
    }
    if (action === "backdrop" && event.target === target) {
      closeSheet();
      return;
    }
    if (action === "view-gym") {
      state.gymDay = null;
      state.viewWorkout = target.closest("[data-workout]").dataset.workout;
      return;
    }
    if (action === "retry-ask") { render(); return; }
    if (action === "food-camera" || action === "camera" || action === "retake") {
      if (state.route === "gym" && action !== "food-camera") {
        photoKind = "gym";
        $("#cameraInput").click();
        return;
      }
      openCameraSheet();
      return;
    }
    if (action === "mock-meal") {
      window.mockMealKind =
        target.dataset.value === "plain" ? "done" : target.dataset.value === "question" ? "needs_info" : "not_food";
      return;
    }
    if (action === "mock-gym") {
      window.mockGymKind =
        target.dataset.value === "planned" ? "auto" : target.dataset.value === "which" ? "multiple" : "not_equipment";
      return;
    }
    if (action.startsWith("watch-") && window.CutWatch && window.CutWatch.handleAction(action, target)) return;
    if (action.startsWith("history-") && window.CutHistory && window.CutHistory.handleAction(action, target)) return;
    if (action === "delete-phone") {
      if (!state.confirmPhone) { state.confirmPhone = true; render(); return; }
      localStorage.removeItem(storeKey);
      if (window.CutWatch) window.CutWatch.clearLocal();
      localStorage.removeItem("cutNudgeDismissed");
      localStorage.removeItem("cutOpenAIKey");
      sessionKey = "";
      state.meals = [];
      state.gymChecks.clear();
      state.toast = null;
      state.workouts = [];
      state.settings = null;
      state.plan = null;
      state.target = 2000;
      state.confirmPhone = false;
      showToast({ text: "Everything on this phone was deleted." });
      render();
      return;
    }
    if (action === "cancel-delete-phone") { state.confirmPhone = false; render(); return; }
    if (action === "dismiss-signup") { localStorage.setItem("cutSignupDismissed", "1"); goToday(); render(); return; }
    if (action === "library") {
      photoKind = state.route === "gym" ? "gym" : "food";
      closeSheet();
      $("#libraryInput").click();
      return;
    }
    if (action === "take-photo") {
      closeSheet();
      $("#cameraInput").click();
      return;
    }
    if (action === "choose-photo") {
      closeSheet();
      $("#libraryInput").click();
      return;
    }
    if (action === "close-sheet") {
      closeSheet();
      return;
    }
    if (action === "target") {
      targetSheet();
      return;
    }
    if (action === "save-target") {
      state.target = Number($("#targetRange").value);
      await persistSettings();
      closeSheet();
      render();
      return;
    }
    if (action === "meal-detail") {
      mealDetail(target.dataset.id);
      return;
    }
    if (action === "confidence") {
      mealDetail(target.dataset.id);
      return;
    }
    if (action === "portion") {
      const meal = state.meals.find((item) => item.id === target.dataset.id);
      meal.portion = Number(target.dataset.value);
      meal.adjusted = null;
      await persistMeal(meal);
      saveLocal();
      mealDetail(meal.id);
      return;
    }
    if (action === "reset-meal") {
      const meal = state.meals.find((item) => item.id === target.dataset.id);
      meal.adjusted = null; meal.portion = 1;
      await persistMeal(meal); saveLocal(); mealDetail(meal.id); render(); return;
    }
    if (action === "save-rename") {
      const meal = state.meals.find((item) => item.id === target.dataset.id);
      meal.result.title = $("#renameMeal").value.trim() || meal.result.title;
      await persistMeal(meal);
      closeSheet();
      render();
      return;
    }
    if (action === "delete-meal") {
      state.confirmMeal = target.dataset.id;
      mealDetail(target.dataset.id);
      return;
    }
    if (action === "confirm-meal-delete") {
      const id = target.dataset.id;
      const removed = state.meals.find((item) => item.id === id);
      state.meals = state.meals.filter((item) => item.id !== id);
      state.confirmMeal = null;
      if (state.client && state.user) {
        await state.client.from("cut_meals").delete().eq("id", id);
      }
      saveLocal();
      closeSheet();
      state.deletedMeal = removed;
      showToast({ text: "Meal deleted.", id, removed, kind: "meal" });
      render();
      return;
    }
    if (action === "cancel-meal-delete") {
      state.confirmMeal = null;
      mealDetail(target.dataset.id);
      return;
    }
    if (action === "answer") {
      const meal = state.meals.find((item) => item.id === target.dataset.id);
      await sendMeal(meal.id, state.photos[meal.id], meal.thumb, [
        { question: meal.result.question.text, answer: target.dataset.answer },
      ]);
      return;
    }
    if (action === "skip-question") {
      const meal = state.meals.find((item) => item.id === target.dataset.id);
      meal.result.status = "done";
      meal.result.question = null;
      await persistMeal(meal);
      saveLocal();
      render();
      return;
    }
    if (action === "gym-same") {
      const meal = state.meals.find((item) => item.id === target.dataset.id);
      location.hash = "#gym";
      state.route = "gym";
      await sendGym(meal.id, state.photos[meal.id], meal.thumb);
      return;
    }
    if (action === "gym-day") { state.gymDay = target.dataset.day; render(); return; }
    if (action === "plan-ppl") {
      state.plan = templates.ppl;
      await persistSettings();
      render();
      return;
    }
    if (action === "plan-upper") {
      state.plan = templates.upper;
      await persistSettings();
      render();
      return;
    }
    if (action === "plan-full") {
      state.plan = templates.full;
      await persistSettings();
      render();
      return;
    }
    if (action === "cancel-remove-plan") {
      state.confirmPlan = false;
      render();
      return;
    }
    if (action === "change-plan") {
      state.confirmPlan = true;
      render();
      return;
    }
    if (action === "confirm-remove-plan") {
      state.plan = null;
      state.confirmPlan = false;
      await persistSettings();
      render();
      return;
    }
    const container = target.closest("[data-check]");
    const check = state.gymChecks.get(container?.dataset.check);
    if (check && action === "dismiss-gym") {
      state.gymChecks.delete(check.id);
      render();
      return;
    }
    if (check && action === "gym-other") {
      check.other = true;
      render();
      return;
    }
    if (check && (action === "gym-log" || action === "gym-custom-log")) {
      const name = action === "gym-log" ? target.dataset.exercise : container.querySelector('[name="otherExercise"]').value.trim();
      if (name) logPhoto(check, name);
      return;
    }
    if (action === "edit-workout") {
      editWorkout(target.dataset.id);
      return;
    }
    if (action === "save-workout") {
      const item = state.workouts.find((row) => row.id === target.dataset.id);
      item.sets = Number($("#setsRange").value);
      item.reps = Number($("#repsRange").value);
      item.kg = Number($("#kgInput").value) || null;
      await persistWorkout(item);
      closeSheet();
      render();
      return;
    }
    if (action === "delete-workout") {
      const id = target.dataset.id;
      state.workouts = state.workouts.filter((row) => row.id !== id);
      if (state.client && state.user) {
        await state.client.from("cut_workouts").delete().eq("id", id);
      }
      saveLocal();
      render();
      return;
    }
    if (action === "google") {
      await signIn();
      return;
    }
    if (action === "signout") {
      await state.client.auth.signOut();
      state.user = null;
      clearPhoneData();
      if (window.CutWatch) window.CutWatch.clearLocal();
      render();
      return;
    }
    if (action === "delete-account") {
      state.confirmDelete = true;
      renderAccount();
      return;
    }
    if (action === "confirm-delete") {
      const { error: deleteError } = await state.client.rpc("cut_delete_my_data");
      if (deleteError) { showToast({ text: "Could not delete your data. Nothing was removed. Try again." }); return; }
      await state.client.auth.signOut();
      state.user = null;
      state.confirmDelete = false;
      state.meals = [];
      state.gymChecks.clear();
      state.toast = null;
      state.workouts = [];
      state.plan = null;
      saveLocal();
      render();
      return;
    }
    if (action === "cancel-delete") {
      state.confirmDelete = false;
      renderAccount();
      return;
    }
    if (action === "dismiss-nudge") {
      localStorage.setItem("cutNudgeDismissed", "1");
      state.meals.forEach((item) => (item.dismissNudge = true));
      saveLocal();
      render();
      return;
    }
    if (action === "forget-key") {
      localStorage.removeItem("cutOpenAIKey");
      sessionKey = "";
      const key = $("#apiKey");
      if (key) {
        key.value = "";
      }
      render();
      return;
    }
    if (action === "arena-pick") {
      const input = document.createElement("input");
      input.type = "file";
      input.accept = "image/*";
      input.onchange = async () => {
        if (input.files[0]) {
          state.arenaPhoto = await fileToData(input.files[0], 1024, 0.8);
          render();
        }
      };
      input.click();
      return;
    }
    if (action === "race") {
      raceModels();
      return;
    }
    if (action === "retry-meal") {
      const meal = state.meals.find((item) => item.id === target.dataset.id && item.error);
      if (meal) {
        await sendMeal(meal.id, state.photos[meal.id], meal.thumb, []);
      }
      return;
    }
    if (action === "retry-gym") {
      if (check) await sendGym(check.id, state.photos[check.id], check.thumb);
      return;
    }
    if (action === "retry-proof") { loadProof(); return; }
    if (action === "toast-undo") {
      if (state.toast?.kind === "meal" && state.toast.removed) {
        state.meals.push(state.toast.removed);
        if (state.client && state.user) await persistMeal(state.toast.removed);
        saveLocal();
        state.toast = null;
        render();
        return;
      }
      const id = state.toast?.id;
      if (state.toast?.removed) {
        state.workouts.push(state.toast.removed);
        await persistWorkout(state.toast.removed);
      } else {
        state.workouts = state.workouts.filter((item) => item.id !== id);
      }
      if (!state.toast?.removed && state.client && state.user) {
        await state.client.from("cut_workouts").delete().eq("id", id);
      }
      state.toast = null;
      if (toastTimer) clearTimeout(toastTimer);
      saveLocal();
      render();
      return;
    }
    if (action === "toast-change") {
      const id = state.toast?.id;
      state.toast = null;
      if (toastTimer) clearTimeout(toastTimer);
      editWorkout(id);
      return;
    }
  });
  document.addEventListener("input", (event) => {
    const slider = event.target;
    if (slider.matches(".portion-slider")) {
      const meal = state.meals.find((item) => item.id === slider.closest(".sheet")?.querySelector('[data-action="reset-meal"]')?.dataset.id);
      if (!meal) return;
      const items = modelItems(meal);
      let gs, total;
      if (slider.id === "wholeMealSlider") {
        const portion = Number(slider.value) / 100;
        meal.portion = portion;
        gs = items.map((it) => Number(it.grams || 0) * portion); total = modelKcal(meal) * portion;
        $("#wholePercent").textContent = slider.value;
      } else {
        gs = Array.from(document.querySelectorAll(".portion-slider[data-item-index]")).map((el) => Number(el.value));
        total = items.reduce((sum, it, i) => sum + Number(it.kcal || 0) * gs[i] / Math.max(1, Number(it.grams || 0)), 0);
        gs.forEach((g, i) => { const gNode = $(`#grams-${i}`), kNode = $(`#itemkcal-${i}`); if (gNode) gNode.textContent = fmt(g); if (kNode) kNode.textContent = fmt(Number(items[i].kcal || 0) * g / Math.max(1, Number(items[i].grams || 0))); });
      }
      const ratio = total / Math.max(1, modelKcal(meal)), r = meal.result;
      meal.adjusted = { items: gs.map((g) => Math.round(g)), kcal: Math.round(total), low: Math.round(Number(r.kcal_low || 0) * ratio), high: Math.round(Number(r.kcal_high || 0) * ratio) };
      $("#detailKcal").textContent = fmt(meal.adjusted.kcal);
      $("#detailRange").textContent = `${likelyText(meal.adjusted.low, meal.adjusted.high)}`;
      renderToday($("#app"));
      return;
    }
    if (event.target.id === "targetRange") {
      state.targetDraft = Number(event.target.value);
      $("#targetValue").textContent = fmt(event.target.value);
      const bar = document.querySelector("#app .bar");
      if (bar) {
        const sums = calorieSummary();
        const max = Math.max(state.targetDraft * 1.25, sums.high, 1);
        bar.querySelector("b").style.left = `${Math.min(98, (state.targetDraft / max) * 100)}%`;
        bar.querySelector("i").style.left = `${Math.min(100, (sums.low / max) * 100)}%`;
        bar.querySelector("i").style.width = `${Math.max(0, Math.min(100, ((sums.high - sums.low) / max) * 100))}%`;
      }
      const sentence = document.querySelector("#app .card .muted");
      if (sentence) {
        const sums = calorieSummary();
        const draft = state.targetDraft;
        sentence.textContent = sums.low > draft
          ? `Likely over by up to ${fmt(sums.high - draft)} kcal`
          : sums.high >= draft
            ? "On target"
            : sums.high === sums.low
              ? `About ${fmt(draft - sums.low)} kcal left`
              : `About ${fmt(draft - sums.high)} to ${fmt(draft - sums.low)} kcal left`;
      }
    }
    if (event.target.id === "setsRange") {
      $("#setsValue").textContent = event.target.value;
    }
    if (event.target.id === "repsRange") {
      $("#repsValue").textContent = event.target.value;
    }
    if (event.target.id === "kgInput") {
      $("#weightValue").textContent = Number(event.target.value) ? `Weight: ${event.target.value} kg` : "Bodyweight";
    }
    if (event.target.id === "apiKey") {
      sessionKey = event.target.value;
    }
    if (event.target.id === "apiKey" && $("#rememberKey")?.checked) {
      localStorage.setItem("cutOpenAIKey", event.target.value);
    }
  });
  document.addEventListener("change", (event) => {
    if (event.target.matches(".portion-slider")) {
      const meal = state.meals.find((item) => item.id === event.target.closest(".sheet")?.querySelector('[data-action="reset-meal"]')?.dataset.id);
      if (meal) { persistMeal(meal); saveLocal(); }
    }
    if (event.target.id === "cameraInput" || event.target.id === "libraryInput") {
      const kind = photoKind || (state.route === "gym" ? "gym" : "food");
      photoKind = null;
      handlePhoto(event.target.files?.[0], kind);
      event.target.value = "";
    }
    if (event.target.id === "rememberKey") {
      sessionKey = $("#apiKey")?.value || "";
      if (event.target.checked && $("#apiKey").value) {
        localStorage.setItem("cutOpenAIKey", $("#apiKey").value);
      } else {
        localStorage.removeItem("cutOpenAIKey");
      }
    }
    if (event.target.id === "apiKey") sessionKey = event.target.value;
    if (event.target.matches('[data-action="check-exercise"]')) {
      const exercise = findPlanned(event.target.dataset.name);
      if (!exercise) return;
      const existing = todayWorkouts().find((item) => String(item?.exercise || "").trim().toLowerCase() === String(exercise?.name || "").trim().toLowerCase());
      if (event.target.checked && !existing) {
        logWorkout(
          exercise.name,
          exercise.sets,
          exercise.reps,
          lastWeight(exercise.name),
          "manual",
          true,
          "",
        );
      } else if (!event.target.checked && existing) {
        state.workouts = state.workouts.filter((item) => item.id !== existing.id);
        if (state.client && state.user) state.client.from("cut_workouts").delete().eq("id", existing.id).then(() => {}, () => {});
        saveLocal();
        showToast({ text: `Removed ${existing.exercise}.`, id: existing.id, removed: existing });
      }
      render();
    }
  });
  window.addEventListener("hashchange", () => {
    if (authReplyPresent()) return;
    state.route = currentRoute();
    window.scrollTo(0, 0);
    render();
    if (state.route === "gym" && state.viewWorkout) {
      document.querySelector(`[data-workout="${CSS.escape(state.viewWorkout)}"]`)?.scrollIntoView({ block: "center" });
    }
    state.viewWorkout = null;
  });
  async function raceModels() {
    if (!state.arenaPhoto) {
      $("#arenaResults").innerHTML = '<p class="note">Choose a photo first.</p>';
      return;
    }
    const results = $("#arenaResults");
    const labelKcal = Number($("#truth")?.value) || null;
    results.innerHTML = '<p><span class="spin"></span> Running the race...</p>';
    try {
      const data = await api(
        "/api/arena",
        {
          photo_b64: state.arenaPhoto,
          truth: labelKcal,
            },
        true,
      );
      const models = data.results || [];
      results.innerHTML = `${mock ? `<p class="note">Practice mode: sample result, not a real model.</p>` : ""}${models.length
        ? `<div class="grid models">${models
            .map((item) => {
              const low = item.kcal_low ?? item.low;
              const high = item.kcal_high ?? item.high;
              const cost = item.cost_usd ?? item.cost ?? 0;
              const seconds = item.total_s ?? item.seconds ?? item.elapsed_seconds ?? "-";
              return `<article class="model">
        <b>${esc(item.label || item.model || "Model")}</b>
        <span class="k">${low == null ? "Unavailable" : `${fmt(low)}${Number(low) === Number(high) ? "" : ` to ${fmt(high)}`} kcal`}</span>
        <div class="bar">
        <i style="width:${low == null ? 0 : Math.min(100, (Number(high) / 4000) * 100)}%">
        </i>
        </div>
        <span>${esc(seconds)} sec · $${esc(cost)}</span>${labelKcal && low != null ? `
        <span class="note">Label says ${fmt(labelKcal)} kcal: ${Number(low) <= labelKcal && labelKcal <= Number(high) ? "inside the range" : "outside the range"}</span>` : ""}
        </article>`;
            })
            .join("")}</div>`
        : `<p class="note">${esc(data.note || "No model was available.")}</p>`}`;
    } catch (error) {
      showError(results, error, "race");
    }
  }
  initialize();
})();
