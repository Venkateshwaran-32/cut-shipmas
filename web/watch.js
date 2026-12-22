/*
 * CUT watch connection: today's steps, active calories, distance and sleep from a watch.
 *
 * Route A: Fitbit or Pixel Watch through Google Health. The Google token lives in memory only.
 * Route B: Garmin or Polar through Junction's hosted connect page.
 *
 * web/app.js talks to this file only through window.CutWatch:
 * init(ctx), todayHtml(), cardHtml(), handleAction(action, element), clearLocal(), onUser(user),
 * history(n).
 */
(function () {
  "use strict";

  const DAYS_KEY = "cutWatchDays";
  const GOOGLE_KEY = "cutWatchGoogle";
  const REF_KEY = "cutWatchRef";
  const PROVIDER_KEY = "cutWatchProvider";
  const ALL_KEYS = [DAYS_KEY, GOOGLE_KEY, REF_KEY, PROVIDER_KEY];

  const GSI_URL = "https://accounts.google.com/gsi/client";
  const GOOGLE_SCOPE = "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly";
  // Sleep permission. Empty string: only the activity scope is requested, exactly as before.
  const GOOGLE_SLEEP_SCOPE = "";
  const SLEEP_STATES = ["ok", "none", "not_granted", "error"];
  const RETURN_PARAMS = ["state", "provider", "error_type", "error"];
  const DAY_PATTERN = /^\d{4}-\d{2}-\d{2}$/;
  const SLUG_PATTERN = /^[a-z0-9_]{1,30}$/;
  const PRACTICE_SOURCE = "Practice sample";
  // Practice mode only: the six days before today, oldest first.
  const PRACTICE_PAST = [
    { steps: 6120, active_kcal: 365, distance_km: 4.4, sleep_minutes: 412 },
    { steps: 9480, active_kcal: 590, distance_km: 6.8, sleep_minutes: 455 },
    { steps: 5310, active_kcal: 310, distance_km: 3.8, sleep_minutes: 388 },
    { steps: 10840, active_kcal: 640, distance_km: 7.8, sleep_minutes: 440 },
    { steps: 7650, active_kcal: 455, distance_km: 5.5, sleep_minutes: 468 },
    { steps: 8890, active_kcal: 540, distance_km: 6.4, sleep_minutes: 395 },
  ];
  const HISTORY_DEFAULT = 7;
  const HISTORY_MAX = 90;

  const KEEP_DAYS = 14;
  const POLL_MS = 20000;
  const MAX_POLLS = 6;
  const REQUEST_TIMEOUT_MS = 30000;
  const GSI_TIMEOUT_MS = 15000;
  const TOKEN_WAIT_MS = 120000;
  const LEAVE_WAIT_MS = 8000;
  const FRESH_MS = 60000;

  // Busy levels: QUIET is a background poll (button stays usable), SHOWN disables the button.
  const IDLE = 0;
  const QUIET = 1;
  const SHOWN = 2;

  const TEXT = {
    googleLoad: "Could not load Google sign-in. Check your connection.",
    googleReady: "Google sign-in is ready now. Tap again to connect.",
    googleDenied: "Google did not allow the connection. Try again.",
    googleBlocked: "The Google window was blocked. Allow pop-ups for this site and try again.",
    again: "Please connect again.",
    badReply: "The server did not answer properly. Try again.",
    network: "Could not connect. Check your connection and try again.",
    generic: "Something went wrong. Try again.",
    returnFailed: "The watch connection did not finish. Try again.",
    noProvider: "No watch is connected yet. Tap Connect to choose one.",
    todayEmpty: "Connect a watch to see steps, calories burned and sleep here.",
    todayEmptyNoSleep: "Connect a watch to see steps, calories burned and distance here.",
    todayOff: "Watch connection is not available right now.",
    sleepNotShared: "Sleep is not shared yet. Reconnect your watch on Profile to add it.",
    googleOff: "Disconnected on this phone.",
    junctionOff: "Forgotten on this phone only.",
  };

  const FALLBACK = {
    watch_full: "All tester slots for watch connection are used up.",
    watch_off: "Watch connection is not available right now.",
    watch_failed: "Could not read the watch data. Try again.",
    watch_not_allowed: "Google has not allowed this account yet.",
  };

  const STYLE = [
    ".cw-card h2{margin-bottom:12px}",
    ".cw-row{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px 12px;",
    "padding:14px 0;border-top:1px solid var(--alt)}",
    ".cw-who{flex:1 1 150px;min-width:0}",
    ".cw-name{font-weight:700}",
    ".cw-msg{margin:0 0 12px}",
    ".cw-notes{border-top:1px solid var(--alt);padding-top:6px}",
    ".cw-notes p{margin:6px 0 0}",
    ".cw-today h2{margin-bottom:12px}",
    ".cw-today .cw-lead{margin:0 0 14px}",
    ".cw-today .cw-msg{margin:10px 0 0}",
    ".cw-tiles{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}",
    ".cw-tile{min-width:0;background:var(--alt);border-radius:18px;padding:12px 14px}",
    ".cw-num{font-weight:900;font-size:clamp(22px,7vw,28px);line-height:1.15;letter-spacing:-.03em;",
    "font-variant-numeric:tabular-nums}",
    ".cw-unit{font-size:13px;font-weight:700;letter-spacing:0;color:var(--ink-2)}",
    ".cw-label{margin-top:3px;font-size:13px;font-weight:700;color:var(--ink-2)}",
    ".cw-foot{margin-top:6px;min-height:44px}",
    ".cw-hint{margin:2px 0 0}",
    ".cw-today a.link{display:inline-flex;align-items:center;text-decoration:none}",
    ".cw-sync:disabled{opacity:.55}",
  ].join("");

  let ctx = null;
  let providerName = "";
  let accountRead = "";
  let epoch = 0;
  const cfg = { google: "", junction: false };
  const memory = {};
  const busy = { google: IDLE, junction: IDLE };
  const runs = { google: 0, junction: 0 };
  const messages = { google: "", junction: "" };
  const google = { token: "", expires: 0, request: 0, waiting: 0, timer: 0, loading: null };
  const poll = { left: 0, timer: 0, due: false, fresh: false };

  /* ---------- small helpers ---------- */

  function has(object, key) {
    return Object.prototype.hasOwnProperty.call(object, key);
  }

  function esc(value) {
    if (ctx && typeof ctx.esc === "function") {
      return ctx.esc(value);
    }
    const map = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
    return String(value == null ? "" : value).replace(/[&<>"']/g, (char) => map[char]);
  }

  function fmt(value) {
    if (ctx && typeof ctx.fmt === "function") {
      return ctx.fmt(value);
    }
    return Number(value).toLocaleString("en-US");
  }

  function rerender() {
    if (!ctx || typeof ctx.rerender !== "function") {
      return;
    }
    try {
      ctx.rerender();
    } catch (error) {
      console.warn("Watch: the page could not be redrawn.", error);
    }
  }

  function toast(message) {
    if (!ctx || typeof ctx.toast !== "function") {
      return;
    }
    try {
      ctx.toast(message);
    } catch (error) {
      console.warn("Watch: the toast could not be shown.", error);
    }
  }

  function later(task) {
    setTimeout(task, 0);
  }

  function today() {
    return ctx.dayKey();
  }

  function num(value) {
    if (value === null || value === undefined || value === "") {
      return null;
    }
    const number = Number(value);
    return Number.isFinite(number) && number >= 0 ? number : null;
  }

  function whole(value) {
    const number = num(value);
    return number === null ? null : Math.round(number);
  }

  function sleepState(value) {
    return typeof value === "string" && SLEEP_STATES.indexOf(value) >= 0 ? value : "";
  }

  // The day that is `back` days before `day` ("YYYY-MM-DD"), in the phone's own calendar.
  function dayBefore(day, back) {
    const parts = day.split("-").map(Number);
    const date = new Date(parts[0], parts[1] - 1, parts[2] - back, 12);
    const month = String(date.getMonth() + 1).padStart(2, "0");
    return date.getFullYear() + "-" + month + "-" + String(date.getDate()).padStart(2, "0");
  }

  function shortText(value, limit) {
    return typeof value === "string" ? value.trim().slice(0, limit) : "";
  }

  function title(slug) {
    return slug
      .split("_")
      .filter(Boolean)
      .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
      .join(" ");
  }

  function clock(stamp) {
    const date = new Date(stamp);
    if (Number.isNaN(date.getTime())) {
      return "";
    }
    return String(date.getHours()).padStart(2, "0") + ":" + String(date.getMinutes()).padStart(2, "0");
  }

  /* ---------- storage (practice mode stays in memory) ---------- */

  function readKey(key) {
    if (!(ctx && ctx.mock)) {
      try {
        const value = localStorage.getItem(key);
        if (value !== null) {
          return value;
        }
      } catch (error) {
        // Storage is blocked: use the in-memory copy below.
      }
    }
    return has(memory, key) ? memory[key] : null;
  }

  function writeKey(key, value) {
    if (!(ctx && ctx.mock)) {
      try {
        localStorage.setItem(key, value);
        delete memory[key];
        return;
      } catch (error) {
        // Storage is blocked or full: keep it in memory for this visit.
      }
    }
    memory[key] = value;
  }

  function removeKey(key) {
    delete memory[key];
    if (ctx && ctx.mock) {
      return;
    }
    try {
      localStorage.removeItem(key);
    } catch (error) {
      // Nothing to remove when storage is blocked.
    }
  }

  function readDays() {
    const days = {};
    let parsed = null;
    try {
      parsed = JSON.parse(readKey(DAYS_KEY) || "{}");
    } catch (error) {
      parsed = null;
    }
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return days;
    }
    Object.keys(parsed).forEach((day) => {
      const record = parsed[day];
      if (DAY_PATTERN.test(day) && record && typeof record === "object" && record.day === day) {
        // Records saved before sleep existed come back with no sleep value and no status.
        record.sleep_minutes = whole(record.sleep_minutes);
        record.sleep_status = sleepState(record.sleep_status);
        days[day] = record;
      }
    });
    return days;
  }

  function writeDays(days) {
    const kept = {};
    Object.keys(days)
      .sort()
      .reverse()
      .slice(0, KEEP_DAYS)
      .forEach((day) => {
        kept[day] = days[day];
      });
    writeKey(DAYS_KEY, JSON.stringify(kept));
  }

  function todayRecord() {
    const record = readDays()[today()];
    return record || null;
  }

  /* ---------- connection state ---------- */

  function googleConnected() {
    return Boolean(cfg.google) && readKey(GOOGLE_KEY) === "1";
  }

  function storedProvider() {
    const slug = readKey(PROVIDER_KEY);
    return typeof slug === "string" && SLUG_PATTERN.test(slug) ? slug : "";
  }

  function junctionConnected() {
    return cfg.junction && Boolean(readKey(REF_KEY)) && Boolean(storedProvider());
  }

  function providerLabel() {
    if (providerName) {
      return providerName;
    }
    const slug = storedProvider();
    return slug && slug !== "watch" && slug !== "practice" ? title(slug) : "your watch";
  }

  function forgetJunction() {
    removeKey(REF_KEY);
    removeKey(PROVIDER_KEY);
    providerName = "";
  }

  /* ---------- day records ---------- */

  function looksLikeWatch(watch, day) {
    if (!watch || typeof watch !== "object" || Array.isArray(watch)) {
      return false;
    }
    return watch.day === undefined || watch.day === null || watch.day === day;
  }

  function isLive(route) {
    return route === "google" || route === "junction";
  }

  function saveToAccount(record) {
    if (ctx.mock || record.route === "practice") {
      return;
    }
    const user = typeof ctx.getUser === "function" ? ctx.getUser() : null;
    const client = typeof ctx.getClient === "function" ? ctx.getClient() : null;
    if (!user || !client) {
      return;
    }
    // Only the columns the cut_days table has. Sleep stays on the phone: an unknown column fails the save.
    const row = {
      day: record.day,
      steps: whole(record.steps),
      active_kcal: whole(record.active_kcal),
      distance_km: num(record.distance_km),
      source: record.source,
      synced_at: record.synced_at,
    };
    const warn = (detail) => {
      console.warn("Watch: today's numbers were kept on this phone but not saved to the account.", detail);
    };
    try {
      const request = client.from("cut_days").upsert(row, { onConflict: "user_id,day" });
      Promise.resolve(request).then((reply) => {
        if (reply && reply.error) {
          warn(reply.error.message || reply.error);
        }
      }, warn);
    } catch (error) {
      warn(error);
    }
  }

  function keepRecord(watch, day, route) {
    const record = {
      day: day,
      steps: whole(watch.steps),
      active_kcal: whole(watch.active_kcal),
      distance_km: num(watch.distance_km),
      source: shortText(watch.source, 40) || "Watch",
      synced_at: new Date().toISOString(),
      route: route,
      sleep_minutes: whole(watch.sleep_minutes),
      sleep_status: sleepState(watch.sleep_status),
    };
    if (num(watch.total_kcal) !== null) {
      record.total_kcal = whole(watch.total_kcal);
    }
    const days = readDays();
    const old = days[day];
    // A reply that says nothing about sleep (Garmin, Polar) keeps the sleep a real watch already gave today.
    if (old && isLive(old.route) && isLive(route) && !record.sleep_status && old.sleep_status) {
      record.sleep_minutes = whole(old.sleep_minutes);
      record.sleep_status = sleepState(old.sleep_status);
    }
    // Two watches synced in the same minute: keep the one that counted more steps.
    const rival = old && old.route !== route && isLive(old.route) && isLive(route);
    const recent = rival && Date.now() - new Date(old.synced_at).getTime() < FRESH_MS;
    if (recent && (num(old.steps) || 0) > (record.steps || 0)) {
      return;
    }
    days[day] = record;
    writeDays(days);
    saveToAccount(record);
  }

  function loadAccountDay() {
    if (!ctx || ctx.mock || typeof ctx.getClient !== "function") {
      return;
    }
    const client = ctx.getClient();
    const day = today();
    if (!client || todayRecord() || accountRead === day) {
      return;
    }
    const run = epoch;
    const done = () => {
      accountRead = "";
    };
    accountRead = day;
    try {
      const request = client.from("cut_days").select("*").eq("day", day).maybeSingle();
      Promise.resolve(request).then((reply) => {
        done();
        if (run !== epoch || !reply) {
          return;
        }
        if (reply.error) {
          console.warn("Watch: could not read today's numbers from the account.", reply.error.message || reply.error);
          return;
        }
        const row = reply.data;
        if (!row || typeof row !== "object" || row.day !== day || todayRecord()) {
          return;
        }
        const days = readDays();
        days[day] = {
          day: day,
          steps: whole(row.steps),
          active_kcal: whole(row.active_kcal),
          distance_km: num(row.distance_km),
          source: shortText(row.source, 40) || "Watch",
          synced_at: shortText(row.synced_at, 40),
          route: "account",
          sleep_minutes: whole(row.sleep_minutes),
          sleep_status: sleepState(row.sleep_status),
        };
        writeDays(days);
        rerender();
      }, done);
    } catch (error) {
      done();
      console.warn("Watch: could not read today's numbers from the account.", error);
    }
  }

  /* ---------- requests ---------- */

  // Never rejects. Resolves to {kind: "ok", data}, {kind: "refused", status, error, message},
  // {kind: "garbled"} for a reply that is not JSON, or {kind: "network"} when nothing came back.
  function post(path, body, extraHeaders) {
    const headers = Object.assign({ "Content-Type": "application/json" }, extraHeaders || {});
    const controller = typeof AbortController === "function" ? new AbortController() : null;
    const options = { method: "POST", headers: headers, body: JSON.stringify(body), credentials: "same-origin" };
    if (controller) {
      options.signal = controller.signal;
    }
    const timer = setTimeout(() => {
      if (controller) {
        controller.abort();
      }
    }, REQUEST_TIMEOUT_MS);
    const read = (response) => response.text().then((text) => ({ status: response.status, text: text }));
    const sort = (reply) => {
      let data = null;
      try {
        data = JSON.parse(reply.text);
      } catch (error) {
        return { kind: "garbled" };
      }
      if (!data || typeof data !== "object" || Array.isArray(data)) {
        return { kind: "garbled" };
      }
      if (reply.status >= 200 && reply.status < 300 && data.ok === true) {
        return { kind: "ok", data: data };
      }
      return {
        kind: "refused",
        status: reply.status,
        error: shortText(data.error, 40),
        message: shortText(data.message, 200),
      };
    };
    return Promise.resolve()
      .then(() => fetch(path, options))
      .then(read)
      .then(sort)
      .catch(() => ({ kind: "network" }))
      .then((result) => {
        clearTimeout(timer);
        return result;
      });
  }

  function failureText(reply) {
    if (reply.kind === "network") {
      return TEXT.network;
    }
    if (reply.kind === "refused") {
      return reply.message || FALLBACK[reply.error] || TEXT.generic;
    }
    return TEXT.badReply;
  }

  /* ---------- practice mode ---------- */

  function practice(route) {
    if (route === "google") {
      writeKey(GOOGLE_KEY, "1");
    } else {
      writeKey(REF_KEY, "practice");
      writeKey(PROVIDER_KEY, "practice");
    }
    messages[route] = "";
    const sample = {
      source: PRACTICE_SOURCE,
      steps: 8204,
      active_kcal: 512,
      distance_km: 5.9,
      sleep_minutes: 437,
      sleep_status: "ok",
    };
    keepRecord(sample, today(), "practice");
    practicePast();
    rerender();
  }

  // Sample numbers for the six days before today, so the history view has something to show.
  function practicePast() {
    if (!ctx || !ctx.mock) {
      return;
    }
    const days = readDays();
    const now = today();
    PRACTICE_PAST.forEach((sample, index) => {
      const day = dayBefore(now, PRACTICE_PAST.length - index);
      days[day] = {
        day: day,
        steps: sample.steps,
        active_kcal: sample.active_kcal,
        distance_km: sample.distance_km,
        source: PRACTICE_SOURCE,
        synced_at: new Date().toISOString(),
        route: "practice",
        sleep_minutes: sample.sleep_minutes,
        sleep_status: "ok",
      };
    });
    writeDays(days);
  }

  /* ---------- route A: Google Health ---------- */

  function googleOauth() {
    const accounts = window.google && window.google.accounts;
    const oauth = accounts && accounts.oauth2;
    return oauth && typeof oauth.initTokenClient === "function" ? oauth : null;
  }

  // Resolves to true when Google sign-in is usable. A failed load resets itself so the next tap loads again.
  function loadGsi() {
    if (googleOauth()) {
      return Promise.resolve(true);
    }
    if (google.loading) {
      return google.loading;
    }
    google.loading = new Promise((resolve) => {
      const script = document.createElement("script");
      let settled = false;
      let timer = 0;
      const finish = (loaded) => {
        if (settled) {
          return;
        }
        settled = true;
        clearTimeout(timer);
        google.loading = null;
        if (!loaded) {
          script.remove();
        }
        resolve(loaded);
      };
      timer = setTimeout(() => finish(false), GSI_TIMEOUT_MS);
      script.src = GSI_URL;
      script.async = true;
      script.onload = () => finish(Boolean(googleOauth()));
      script.onerror = () => finish(false);
      document.head.appendChild(script);
    });
    return google.loading;
  }

  // The connect request asks for sleep as well once GOOGLE_SLEEP_SCOPE is filled in.
  function connectScope() {
    return GOOGLE_SLEEP_SCOPE ? GOOGLE_SCOPE + " " + GOOGLE_SLEEP_SCOPE : GOOGLE_SCOPE;
  }

  // Only the activity scope is required: someone who declines sleep still connects.
  function scopeGranted(oauth, reply) {
    if (!oauth || typeof oauth.hasGrantedAllScopes !== "function") {
      return true;
    }
    try {
      return oauth.hasGrantedAllScopes(reply, GOOGLE_SCOPE) !== false;
    } catch (error) {
      return true;
    }
  }

  function googleStop(message) {
    busy.google = IDLE;
    messages.google = message;
    rerender();
  }

  function googleFetch() {
    const run = runs.google;
    const day = today();
    busy.google = SHOWN;
    rerender();
    post("/api/watch/google", { day: day }, { "X-Google-Token": google.token }).then((reply) => {
      if (run !== runs.google) {
        return;
      }
      if (reply.kind === "ok" && looksLikeWatch(reply.data.watch, day)) {
        writeKey(GOOGLE_KEY, "1");
        keepRecord(reply.data.watch, day, "google");
        googleStop("");
        return;
      }
      if (reply.kind === "ok") {
        googleStop(TEXT.badReply);
        return;
      }
      if (reply.kind === "refused" && (reply.status === 401 || reply.error === "watch_sign_in_again")) {
        google.token = "";
        removeKey(GOOGLE_KEY);
        googleStop(TEXT.again);
        return;
      }
      googleStop(failureText(reply));
    });
  }

  function onGoogleToken(id, run, oauth, reply) {
    if (run !== runs.google || id !== google.request || google.waiting !== id) {
      return;
    }
    google.waiting = 0;
    clearTimeout(google.timer);
    const token = reply && !reply.error && typeof reply.access_token === "string" ? reply.access_token : "";
    if (!token || !scopeGranted(oauth, reply)) {
      // One message, then stop. A new popup opens only on the next tap.
      googleStop(TEXT.googleDenied);
      return;
    }
    const seconds = num(reply.expires_in) || 3600;
    google.token = token;
    google.expires = Date.now() + Math.max(seconds - 60, 60) * 1000;
    googleFetch();
  }

  function onGoogleError(id, run, problem) {
    if (run !== runs.google || id !== google.request || google.waiting !== id) {
      return;
    }
    google.waiting = 0;
    clearTimeout(google.timer);
    const blocked = problem && problem.type === "popup_failed_to_open";
    googleStop(blocked ? TEXT.googleBlocked : TEXT.googleDenied);
  }

  // Runs inside the tap: nothing may be awaited before requestAccessToken() or the popup is blocked.
  function requestGoogleToken(oauth) {
    google.request += 1;
    const id = google.request;
    const run = runs.google;
    google.waiting = id;
    busy.google = SHOWN;
    try {
      const client = oauth.initTokenClient({
        client_id: cfg.google,
        scope: connectScope(),
        callback: (reply) => onGoogleToken(id, run, oauth, reply),
        error_callback: (problem) => onGoogleError(id, run, problem),
      });
      client.requestAccessToken();
    } catch (error) {
      google.waiting = 0;
      googleStop(TEXT.googleDenied);
      return;
    }
    clearTimeout(google.timer);
    google.timer = setTimeout(() => {
      // Google never answered: free the button. A late answer to this same request is still accepted.
      if (google.waiting === id && run === runs.google) {
        busy.google = IDLE;
        rerender();
      }
    }, TOKEN_WAIT_MS);
    rerender();
  }

  function googleTap() {
    if (!cfg.google || busy.google !== IDLE) {
      return;
    }
    messages.google = "";
    if (ctx.mock) {
      practice("google");
      return;
    }
    if (google.token && Date.now() < google.expires) {
      googleFetch();
      return;
    }
    google.token = "";
    const oauth = googleOauth();
    if (oauth) {
      requestGoogleToken(oauth);
      return;
    }
    const run = runs.google;
    busy.google = SHOWN;
    rerender();
    loadGsi().then((loaded) => {
      if (run !== runs.google) {
        return;
      }
      googleStop(loaded ? TEXT.googleReady : TEXT.googleLoad);
    });
  }

  function googleDisconnect() {
    if (!cfg.google) {
      return;
    }
    runs.google += 1;
    clearTimeout(google.timer);
    google.token = "";
    google.expires = 0;
    google.waiting = 0;
    removeKey(GOOGLE_KEY);
    googleStop(TEXT.googleOff);
  }

  /* ---------- route B: Junction (Garmin, Polar) ---------- */

  function stopPolling() {
    clearTimeout(poll.timer);
    poll.timer = 0;
    poll.left = 0;
    poll.due = false;
    poll.fresh = false;
  }

  function pollTick() {
    poll.timer = 0;
    if (poll.left <= 0 || busy.junction !== IDLE || !ctx) {
      return;
    }
    if (document.visibilityState === "hidden") {
      poll.due = true;
      return;
    }
    poll.left -= 1;
    junctionSync(true);
  }

  function armPoll() {
    clearTimeout(poll.timer);
    poll.timer = setTimeout(pollTick, POLL_MS);
  }

  function rememberProviders(list) {
    const rows = Array.isArray(list) ? list.filter((row) => row && typeof row === "object") : [];
    const first = rows.length ? rows[0] : null;
    if (!first) {
      return 0;
    }
    providerName = shortText(first.name, 40);
    if (typeof first.slug === "string" && SLUG_PATTERN.test(first.slug)) {
      writeKey(PROVIDER_KEY, first.slug);
    } else if (!storedProvider()) {
      writeKey(PROVIDER_KEY, "watch");
    }
    return rows.length;
  }

  // Returns true when today's numbers arrived.
  function readDayReply(reply, day, shown) {
    if (reply.kind === "refused" && reply.status === 400 && reply.error === "bad_request") {
      stopPolling();
      forgetJunction();
      messages.junction = TEXT.again;
      return false;
    }
    if (reply.kind !== "ok") {
      stopPolling();
      messages.junction = failureText(reply);
      return false;
    }
    const watch = reply.data.watch;
    const linked = rememberProviders(reply.data.providers);
    if (watch !== null && watch !== undefined) {
      stopPolling();
      if (!looksLikeWatch(watch, day)) {
        messages.junction = TEXT.badReply;
        return false;
      }
      messages.junction = "";
      keepRecord(watch, day, "junction");
      return true;
    }
    if (!linked && !poll.fresh) {
      stopPolling();
      removeKey(PROVIDER_KEY);
      messages.junction = TEXT.noProvider;
      return false;
    }
    const waiting = "No data for today yet: it can take a few minutes after connecting.";
    messages.junction = "Connected to " + providerLabel() + ". " + waiting;
    if (shown) {
      poll.left = MAX_POLLS;
    }
    if (poll.left > 0) {
      armPoll();
    } else {
      poll.fresh = false;
    }
    return false;
  }

  function junctionSync(quiet) {
    const ref = readKey(REF_KEY);
    if (!ref) {
      stopPolling();
      forgetJunction();
      messages.junction = TEXT.again;
      rerender();
      return;
    }
    const run = runs.junction;
    const day = today();
    busy.junction = quiet ? QUIET : SHOWN;
    if (!quiet) {
      messages.junction = "";
      rerender();
    }
    post("/api/watch/day", { ref: ref, day: day }).then((reply) => {
      if (run !== runs.junction) {
        return;
      }
      const shown = busy.junction === SHOWN;
      const before = messages.junction;
      busy.junction = IDLE;
      const arrived = readDayReply(reply, day, shown);
      if (shown || arrived || messages.junction !== before) {
        rerender();
      }
    });
  }

  // A tap during a background poll just turns that request into a visible one.
  function junctionBusy() {
    if (busy.junction === QUIET) {
      busy.junction = SHOWN;
      rerender();
      return true;
    }
    return busy.junction !== IDLE;
  }

  function junctionTap() {
    if (!cfg.junction || junctionBusy()) {
      return;
    }
    if (ctx.mock) {
      practice("junction");
      return;
    }
    junctionSync(false);
  }

  function junctionConnect() {
    if (!cfg.junction || junctionBusy()) {
      return;
    }
    if (ctx.mock) {
      practice("junction");
      return;
    }
    stopPolling();
    const run = runs.junction;
    const ref = readKey(REF_KEY);
    const body = { return_to: location.origin + "/" };
    if (ref) {
      body.ref = ref;
    }
    messages.junction = "";
    busy.junction = SHOWN;
    rerender();
    post("/api/watch/link", body).then((reply) => {
      if (run !== runs.junction) {
        return;
      }
      const data = reply.kind === "ok" ? reply.data : {};
      const link = typeof data.link_url === "string" && /^https:\/\//i.test(data.link_url) ? data.link_url : "";
      if (link && typeof data.ref === "string" && data.ref) {
        writeKey(REF_KEY, data.ref);
        // The button stays busy while the browser leaves for Junction's page.
        setTimeout(() => {
          if (run === runs.junction && busy.junction === SHOWN) {
            busy.junction = IDLE;
            rerender();
          }
        }, LEAVE_WAIT_MS);
        location.href = link;
        return;
      }
      busy.junction = IDLE;
      messages.junction = reply.kind === "ok" ? TEXT.badReply : failureText(reply);
      rerender();
    });
  }

  function junctionDisconnect() {
    if (!cfg.junction) {
      return;
    }
    runs.junction += 1;
    stopPolling();
    forgetJunction();
    busy.junction = IDLE;
    messages.junction = TEXT.junctionOff;
    rerender();
  }

  /* ---------- coming back from Junction's page ---------- */

  function decodePart(text) {
    try {
      return decodeURIComponent(text.replace(/\+/g, " "));
    } catch (error) {
      return "";
    }
  }

  // Everything read here comes from the address bar and is untrusted text.
  function readReturn() {
    const found = {};
    const kept = [];
    location.search
      .replace(/^\?/, "")
      .split("&")
      .forEach((pair) => {
        if (!pair) {
          return;
        }
        const cut = pair.indexOf("=");
        const name = decodePart(cut < 0 ? pair : pair.slice(0, cut));
        if (RETURN_PARAMS.indexOf(name) < 0) {
          kept.push(pair);
          return;
        }
        if (!has(found, name)) {
          found[name] = decodePart(cut < 0 ? "" : pair.slice(cut + 1));
        }
      });
    const finished = found.state === "success" || found.state === "error";
    if (!finished || !(has(found, "provider") || has(found, "error_type"))) {
      return null;
    }
    return { state: found.state, provider: found.provider || "", errorType: found.error_type || "", kept: kept };
  }

  function cleanAddress(kept) {
    const query = kept.length ? "?" + kept.join("&") : "";
    try {
      history.replaceState(history.state, "", location.pathname + query + location.hash);
    } catch (error) {
      console.warn("Watch: could not tidy the address.", error);
    }
  }

  function handleReturn() {
    const back = readReturn();
    if (!back) {
      return;
    }
    cleanAddress(back.kept);
    if (ctx.mock || !cfg.junction) {
      return;
    }
    if (back.state === "success" && readKey(REF_KEY)) {
      const slug = SLUG_PATTERN.test(back.provider) ? back.provider : "watch";
      const name = slug === "watch" ? "Watch" : title(slug);
      writeKey(PROVIDER_KEY, slug);
      providerName = "";
      poll.fresh = true;
      later(() => {
        toast(name + " connected. First data can take a few minutes.");
        if (busy.junction === IDLE) {
          junctionSync(false);
        }
      });
      return;
    }
    if (back.errorType) {
      console.warn("Watch: the connection page reported a problem:", back.errorType.slice(0, 60));
    }
    later(() => {
      messages.junction = TEXT.returnFailed;
      toast(TEXT.returnFailed);
      rerender();
    });
  }

  /* ---------- HTML ---------- */

  function addStyle() {
    if (document.getElementById("cw-style")) {
      return;
    }
    const style = document.createElement("style");
    style.id = "cw-style";
    style.textContent = STYLE;
    document.head.appendChild(style);
  }

  function messageHtml(text) {
    return text ? `<div class="banner cw-msg" role="status">${esc(text)}</div>` : "";
  }

  function mainButton(label, action, working) {
    const text = working ? "Syncing..." : label;
    const off = working ? " disabled" : "";
    return `<button class="btn lime" data-action="${action}"${off}>${text}</button>`;
  }

  function stateLine(route, connected) {
    if (!connected) {
      return "Not connected";
    }
    if (ctx.mock) {
      return "Practice mode: sample numbers, not a real watch";
    }
    const record = todayRecord();
    const time = record && record.route === route ? clock(record.synced_at) : "";
    const who = route === "junction" ? "Connected to " + providerLabel() : "Connected";
    return time ? who + ". Synced today at " + time : who;
  }

  function rowHtml(route, name, connected) {
    const working = busy[route] === SHOWN;
    const main = connected
      ? mainButton("Sync now", "watch-" + route + "-sync", working)
      : mainButton("Connect", "watch-" + route + "-connect", working);
    const off = connected ? `<button class="link" data-action="watch-${route}-disconnect">Disconnect</button>` : "";
    return [
      '<div class="cw-row">',
      `<div class="cw-who"><div class="cw-name">${esc(name)}</div>`,
      `<div class="note">${esc(stateLine(route, connected))}</div></div>`,
      `<div class="row">${main}${off}</div>`,
      "</div>",
      messageHtml(messages[route]),
    ].join("");
  }

  function noteHtml(text) {
    return `<p class="small">${esc(text)}</p>`;
  }

  function cardHtml() {
    if (!ctx || (!cfg.google && !cfg.junction)) {
      return "";
    }
    const parts = ['<section class="card cw-card">', "<h2>Watch</h2>"];
    if (cfg.google) {
      parts.push(rowHtml("google", "Fitbit or Pixel Watch", googleConnected()));
    }
    if (cfg.junction) {
      parts.push(rowHtml("junction", "Garmin or Polar", junctionConnected()));
    }
    parts.push('<div class="cw-notes">');
    if (ctx.mock) {
      parts.push(noteHtml("Practice mode: Connect shows sample numbers. No real watch is contacted."));
    }
    if (cfg.google) {
      parts.push(noteHtml("Google limits this to invited testers until it has reviewed the app."));
    }
    if (cfg.junction) {
      parts.push(
        noteHtml("Garmin and Polar connect through Junction, a third-party service. Your watch data passes through it."),
      );
      parts.push(noteHtml("Disconnect for Garmin or Polar only forgets the watch on this phone."));
    }
    parts.push(noteHtml("Apple Watch cannot connect to a web page."));
    parts.push("</div>", "</section>");
    return parts.join("");
  }

  function unitHtml(text) {
    return ` <span class="cw-unit">${esc(text)}</span>`;
  }

  // Returns the HTML for one figure, or "" when there is no value.
  function countHtml(value, unit, decimals) {
    const number = num(value);
    if (number === null) {
      return "";
    }
    const text = decimals ? (Math.round(number * 10) / 10).toFixed(1) : fmt(Math.round(number));
    return esc(text) + (unit ? unitHtml(unit) : "");
  }

  // 437 minutes reads as "7 h 17 m".
  function sleepHtml(record) {
    const minutes = record.sleep_status === "not_granted" ? null : whole(record.sleep_minutes);
    if (minutes === null) {
      return "";
    }
    return esc(Math.floor(minutes / 60)) + unitHtml("h") + " " + esc(minutes % 60) + unitHtml("m");
  }

  function tileHtml(label, valueHtml) {
    const value = valueHtml || "-";
    return `<div class="cw-tile"><div class="cw-num">${value}</div><div class="cw-label">${esc(label)}</div></div>`;
  }

  function todayMessages() {
    const texts = [];
    ["google", "junction"].forEach((route) => {
      if (messages[route] && texts.indexOf(messages[route]) < 0) {
        texts.push(messages[route]);
      }
    });
    return texts.map(messageHtml).join("");
  }

  function todayHtml() {
    if (!ctx) {
      return "";
    }
    const record = todayRecord();
    const connected = googleConnected() || junctionConnected();
    const available = Boolean(cfg.google) || cfg.junction;
    const working = busy.google === SHOWN || busy.junction === SHOWN;
    const off = working ? " disabled" : "";
    const parts = ['<section class="card cw-today">', "<h2>Your body today</h2>"];
    if (record) {
      const time = clock(record.synced_at);
      const source = shortText(record.source, 40) || "Watch";
      const from = time ? source + ", synced " + time : source;
      let side = "";
      if (connected) {
        side = `<button class="link cw-sync" data-action="watch-sync"${off}>${working ? "Syncing..." : "Sync"}</button>`;
      } else if (available) {
        side = '<a class="link" href="#profile">Connect a watch</a>';
      }
      parts.push(
        '<div class="cw-tiles">',
        tileHtml("Steps", countHtml(record.steps, "", false)),
        tileHtml("Active burn", countHtml(record.active_kcal, "kcal", false)),
        tileHtml("Distance", countHtml(record.distance_km, "km", true)),
        // Sleep shows only when it can exist: the sleep permission is on, or this record has a value.
        (GOOGLE_SLEEP_SCOPE || typeof record.sleep_minutes === "number") ? tileHtml("Sleep", sleepHtml(record)) : "",
        "</div>",
        `<div class="between cw-foot"><div class="small">${esc(from)}</div>${side}</div>`,
      );
      if (GOOGLE_SLEEP_SCOPE && record.sleep_status === "not_granted") {
        parts.push(`<p class="small cw-hint">${esc(TEXT.sleepNotShared)}</p>`);
      }
    } else if (connected) {
      const label = working ? "Syncing..." : "Sync your watch";
      parts.push(`<button class="btn soft" data-action="watch-sync"${off}>${label}</button>`);
    } else if (available) {
      // The connect card lives on Profile: Google sign-in never starts from Today.
      parts.push(
        `<p class="muted cw-lead">${esc(GOOGLE_SLEEP_SCOPE ? TEXT.todayEmpty : TEXT.todayEmptyNoSleep)}</p>`,
        '<a class="btn soft" href="#profile">Connect a watch</a>',
      );
    } else {
      parts.push(`<p class="muted cw-lead">${esc(TEXT.todayOff)}</p>`);
    }
    parts.push(todayMessages(), "</section>");
    return parts.join("");
  }

  // The last n days including today, oldest first, from the records kept on this phone. No network call.
  function history(n) {
    if (!ctx) {
      return [];
    }
    const asked = Math.floor(Number(n));
    const count = Number.isFinite(asked) && asked >= 1 ? Math.min(asked, HISTORY_MAX) : HISTORY_DEFAULT;
    const list = [];
    try {
      const days = readDays();
      const now = today();
      for (let back = count - 1; back >= 0; back -= 1) {
        const day = dayBefore(now, back);
        const record = days[day] || {};
        list.push({
          day: day,
          steps: whole(record.steps),
          active_kcal: whole(record.active_kcal),
          distance_km: num(record.distance_km),
          sleep_minutes: record.sleep_status === "not_granted" ? null : whole(record.sleep_minutes),
        });
      }
    } catch (error) {
      console.warn("Watch: the history could not be read.", error);
      return [];
    }
    return list;
  }

  /* ---------- the contract ---------- */

  function syncAll() {
    if (googleConnected()) {
      googleTap();
    }
    if (junctionConnected()) {
      junctionTap();
    }
  }

  const ACTIONS = {
    "watch-google-connect": googleTap,
    "watch-google-sync": googleTap,
    "watch-google-disconnect": googleDisconnect,
    "watch-junction-connect": junctionConnect,
    "watch-junction-sync": junctionTap,
    "watch-junction-disconnect": junctionDisconnect,
    "watch-sync": syncAll,
  };

  function handleAction(action) {
    if (typeof action !== "string" || !has(ACTIONS, action)) {
      return false;
    }
    if (!ctx) {
      return true;
    }
    try {
      ACTIONS[action]();
    } catch (error) {
      console.warn("Watch: the action could not finish.", error);
    }
    return true;
  }

  function resetMemory() {
    epoch += 1;
    runs.google += 1;
    runs.junction += 1;
    stopPolling();
    clearTimeout(google.timer);
    google.token = "";
    google.expires = 0;
    google.waiting = 0;
    busy.google = IDLE;
    busy.junction = IDLE;
    messages.google = "";
    messages.junction = "";
    providerName = "";
    accountRead = "";
    Object.keys(memory).forEach((key) => {
      delete memory[key];
    });
  }

  function clearLocal() {
    resetMemory();
    ALL_KEYS.forEach((key) => {
      try {
        localStorage.removeItem(key);
      } catch (error) {
        // Nothing to remove when storage is blocked.
      }
    });
    // Redraw after app.js has finished its own clean-up.
    later(rerender);
  }

  function onUser(user) {
    if (!ctx || !user) {
      return;
    }
    loadAccountDay();
  }

  function init(context) {
    if (ctx) {
      resetMemory();
    }
    ctx = context && typeof context === "object" ? context : null;
    cfg.google = "";
    cfg.junction = false;
    if (!ctx) {
      return;
    }
    const watch = ctx.status && typeof ctx.status === "object" ? ctx.status.watch : null;
    if (watch && typeof watch === "object") {
      cfg.google = typeof watch.google_client_id === "string" ? watch.google_client_id.trim() : "";
      cfg.junction = watch.junction === true;
    }
    addStyle();
    if (cfg.google && !ctx.mock) {
      loadGsi();
    }
    handleReturn();
    if (typeof ctx.getUser === "function" && ctx.getUser()) {
      loadAccountDay();
    }
  }

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState !== "hidden" && poll.due) {
      poll.due = false;
      pollTick();
    }
  });

  // Back from Junction's page through the browser's back button: the page is restored as it was left.
  window.addEventListener("pageshow", (event) => {
    if (event.persisted && ctx && busy.junction !== IDLE) {
      runs.junction += 1;
      busy.junction = IDLE;
      rerender();
    }
  });

  window.CutWatch = {
    init: init,
    todayHtml: todayHtml,
    cardHtml: cardHtml,
    handleAction: handleAction,
    clearLocal: clearLocal,
    onUser: onUser,
    history: history,
  };
})();
