/* SongToMIDI window. Talks to the local SongToMIDI process over HTTP (see gui/server.py), or to the example backend
   of the test page (window.SONGTOMIDI_EXAMPLE). The views: song, quality, making, done. */
"use strict";

(function () {
  const root = document.documentElement;
  const $ = (id) => document.getElementById(id);
  const VIEW_ORDER = ["song", "quality", "making", "done"];
  const STEMS = { vocals: "Vocals", drums: "Drums", bass: "Bass", guitar: "Guitar", piano: "Piano", other: "Other", song: "Whole song" };
  const AUDIO = /\.(mp3|wav|flac|m4a|ogg|opus|aac|aiff?|wma|webm|mp4)$/i;

  // ---- The backend --------------------------------------------------------------------------------------------------
  const api = window.SONGTOMIDI_EXAMPLE || httpApi();

  function httpApi() {
    const token = new URLSearchParams(location.search).get("t") || "";
    async function call(path, body, raw, signal) {
      const init = { method: body === undefined ? "GET" : "POST", headers: { "X-SongToMIDI": token }, signal };
      if (raw) { init.body = raw.data; init.headers["Content-Type"] = "application/octet-stream"; init.headers["X-File-Name"] = encodeURIComponent(raw.name); }
      else if (body !== undefined) { init.body = JSON.stringify(body); init.headers["Content-Type"] = "application/json"; }
      let res;
      try { res = await fetch(path, init); } catch (e) {
        if (e && e.name === "AbortError") throw e;
        throw new ApiError("SongToMIDI stopped answering. Close this window and start SongToMIDI again.", "", true);
      }
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new ApiError(data.message || "SongToMIDI could not do this (problem " + res.status + ").", data.hint || "", false, res.status, data.code);
      return data;
    }
    return {
      hello: (page) => call("/api/hello?page=" + encodeURIComponent(page || "")),
      search: (q, wide, signal) => call("/api/search?q=" + encodeURIComponent(q) + (wide ? "&wide=1" : ""), undefined, null, signal),
      quick: (q, signal) => call("/api/search?quick=1&q=" + encodeURIComponent(q), undefined, null, signal),
      preview: (song) => call("/api/preview?song=" + encodeURIComponent(song)),
      previewSrc: (id) => "/api/preview-audio?id=" + encodeURIComponent(id) + "&t=" + encodeURIComponent(token),
      resolve: (text) => call("/api/resolve", { text }),
      upload: (file) => call("/api/upload", null, { name: file.name, data: file }),
      pickFile: () => call("/api/pick-file", {}),
      pickFolder: (current) => call("/api/pick-folder", { current }),
      checkFolder: (folder) => call("/api/check-folder", { folder }),
      options: (song) => call("/api/options?song=" + encodeURIComponent(song)),
      start: (job) => call("/api/start", job),
      run: (have) => call("/api/run?have=" + encodeURIComponent(have.join(","))),
      stop: () => call("/api/stop", {}),
      openFolder: () => call("/api/open-folder", {}),
      openLog: () => call("/api/open-log", {}),
      savePrefs: (prefs) => call("/api/prefs", prefs),
      printScore: () => call("/api/print-score", {}),
      ping: (page) => call("/api/ping", { page: page || "" }),
      update: () => call("/api/update"),
      checkUpdate: () => call("/api/update-check", { force: true }),
      installUpdate: () => call("/api/update-install", {}),
      repair: (gpu) => call("/api/repair", gpu ? { gpu: true } : {}),
      hardwareCheck: () => call("/api/hardware-check", {}),
      quit: () => call("/api/quit", {}),
      bye: () => navigator.sendBeacon && navigator.sendBeacon("/api/bye?t=" + encodeURIComponent(token)),
    };
  }

  class ApiError extends Error {
    constructor(message, hint, gone, status, code) { super(message); this.hint = hint || ""; this.gone = !!gone; this.status = status || 0; this.code = code || ""; }
  }
  /* The words of a problem for the user: the message and the next step (the hint). */
  function words(e) {
    if (!e) return "";
    const text = e.message || String(e);
    return e.hint ? text + " " + e.hint : text;
  }
  /* This page, among the windows of SongToMIDI that are open: an older page closes its view when a newer one opens. */
  const PAGE = Math.random().toString(36).slice(2, 12);

  // ---- Small helpers ------------------------------------------------------------------------------------------------
  const numberFmt = new Intl.NumberFormat("en-US");
  const n = (v) => numberFmt.format(v);

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }
  function icon(name, cls) {
    const ns = "http://www.w3.org/2000/svg";
    const s = document.createElementNS(ns, "svg");
    s.setAttribute("class", "icon" + (cls ? " " + cls : ""));
    s.setAttribute("aria-hidden", "true");
    const u = document.createElementNS(ns, "use");
    u.setAttribute("href", "#i-" + name);
    s.appendChild(u);
    return s;
  }
  function clock(sec) {
    if (sec === null || sec === undefined) return "";
    const s = Math.round(sec);
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
    return h ? h + ":" + String(m).padStart(2, "0") + ":" + String(r).padStart(2, "0") : m + ":" + String(r).padStart(2, "0");
  }
  function about(sec) {
    if (sec === null || sec === undefined) return "";
    const s = Math.max(1, Math.round(sec));
    if (s < 60) return "about " + s + "\u00a0s";
    if (s < 3600) return "about " + Math.round(s / 60) + "\u00a0min";
    return "about " + Math.floor(s / 3600) + "\u00a0h " + Math.round((s % 3600) / 60) + "\u00a0min";
  }
  function ms(name) {
    const v = getComputedStyle(root).getPropertyValue(name).trim();
    return v.endsWith("ms") ? parseFloat(v) : v.endsWith("s") ? parseFloat(v) * 1000 : 0;
  }
  function cssValue(name) { return getComputedStyle(root).getPropertyValue(name).trim(); }
  /* A folder path that breaks only after a separator, so a name is not cut in two. */
  function pathNode(text) {
    const f = document.createDocumentFragment();
    String(text || "").split(/(?<=[\\/])/).forEach((part, i) => { if (i) f.appendChild(document.createElement("wbr")); f.append(part); });
    return f;
  }
  function setText(node, text) { if (node.textContent !== text) node.textContent = text; }

  /* Resolve a colour token to a value a canvas accepts (the probe gets the computed colour). */
  const probe = el("span");
  probe.hidden = true;
  document.body.appendChild(probe);
  const colourCache = new Map();
  function colour(token) {
    const key = token + "|" + root.dataset.scheme;
    if (!colourCache.has(key)) {
      probe.hidden = false;
      probe.style.color = "var(" + token + ")";
      colourCache.set(key, getComputedStyle(probe).color);
      probe.hidden = true;
    }
    return colourCache.get(key);
  }

  function artNode(node, song, large) {
    node.replaceChildren();
    if (song && song.thumb) {
      const img = el("img");
      img.alt = "";
      img.decoding = "async";
      img.referrerPolicy = "no-referrer";
      img.src = song.thumb;
      img.onerror = () => { node.replaceChildren(icon("note")); };
      node.appendChild(img);
    } else {
      node.appendChild(icon(song && song.path ? "file" : "note"));
    }
    node.classList.toggle("large", !!large);
  }

  // ---- App state ----------------------------------------------------------------------------------------------------
  const state = {
    view: "song",
    song: null,          // chosen song
    options: null,       // /api/options answer
    choice: { quality: null, keep: "midi", folder: "" },   // keep and folder: Settings, kept between sessions
    run: null,           // last /api/run snapshot
    running: false,
    have: new Set(),     // data the window already has (envelopes and note rolls)
    data: {},            // "env:vocals" -> array, "roll:vocals" -> array
    stemsShown: false,
    signaturePlays: 0,
    signatureThisSession: false,
    scoreOn: false,      // "Show score sheet" (Settings), kept between sessions
    scoreHide: new Set(), // the parts left out of the score sheet (part names: "Drums"), kept between sessions
    splitOn: true,       // "Split instruments into parts" (Settings), kept between sessions
    native: false,       // the pywebview window, which cannot print: printing goes to the web browser
    sheet: null,         // the drawn score sheet
    closed: false,       // SongToMIDI was closed (Stop and close, or an update): the page waits to be closed
  };

  // ---- Display settings ---------------------------------------------------------------------------------------------
  const darkQuery = matchMedia("(prefers-color-scheme: dark)");
  const lessMotionQuery = matchMedia("(prefers-reduced-motion: reduce)");

  function applyDisplay() {
    root.setAttribute("data-switching", "");
    const t = root.dataset.theme;
    root.dataset.scheme = t === "dark" || (t === "system" && darkQuery.matches) ? "dark" : "light";
    const m = root.dataset.motion;
    root.dataset.motionEffective = m === "off" ? "off" : m === "reduced" ? "reduced" : lessMotionQuery.matches ? "reduced" : "full";
    getComputedStyle(root).color;   // apply the new values with no transition
    root.removeAttribute("data-switching");
    colourCache.clear();
    redrawAll();
  }
  darkQuery.addEventListener("change", applyDisplay);
  lessMotionQuery.addEventListener("change", applyDisplay);

  function savePrefs() {
    const prefs = { theme: root.dataset.theme, text: root.dataset.text, motion: root.dataset.motion, score: state.scoreOn ? "on" : "off",
      split: state.splitOn ? "on" : "off", scoreHide: Array.from(state.scoreHide), keep: state.choice.keep, signaturePlays: state.signaturePlays };
    try { localStorage.setItem("songtomidi-display", JSON.stringify(prefs)); } catch (e) { /* no storage */ }
    return api.savePrefs(prefs).catch(() => {});
  }

  /* Settings: a drawer on the right side (COMP-13), the one home of each setting (NAV-07). Each setting applies at
     once (COMP-28). The Quality view shows the save folder as a link row to it. */
  const drawer = $("settings"), drawerBtn = $("settings-btn");
  function syncSettings() {
    for (const name of ["theme", "motion"]) {
      for (const r of drawer.querySelectorAll('input[name="' + name + '"]')) r.checked = r.value === root.dataset[name];
    }
    $("text-large").checked = root.dataset.text === "large";
    scoreOn.checked = state.scoreOn;
    splitOn.checked = state.splitOn;
    renderKeep();
    renderFolder();
  }
  function openSettings(focus) {
    syncSettings();
    openModal(drawer, focus || $("settings-h"));
    drawer.querySelector(".drawer-body").scrollTop = 0;
    if (focus) focus.scrollIntoView({ block: "nearest" });
  }
  function closeSettings() {
    closeModal(drawer);
    drawerBtn.focus();
  }
  drawerBtn.addEventListener("click", () => openSettings());
  $("settings-close").addEventListener("click", closeSettings);
  drawer.addEventListener("cancel", (e) => { e.preventDefault(); closeSettings(); });
  // A click on the dimmed page next to the drawer closes it (the drawer itself fills the whole dialog box).
  drawer.addEventListener("click", (e) => { if (e.target === drawer) closeSettings(); });
  drawer.addEventListener("change", (e) => {
    const r = e.target;
    if (r.name === "theme" || r.name === "motion") root.dataset[r.name] = r.value;
    else if (r.id === "text-large") root.dataset.text = r.checked ? "large" : "standard";
    else return;
    applyDisplay();
    savePrefs();
  });

  /* The header shows its hairline only while content is under it (SURF-26). */
  const bar = document.querySelector(".bar");
  const markScrolled = () => bar.toggleAttribute("data-scrolled", window.scrollY > 0);
  window.addEventListener("scroll", markScrolled, { passive: true });
  markScrolled();

  // ---- Views and the step indicator ---------------------------------------------------------------------------------
  const views = {};
  for (const v of document.querySelectorAll(".view")) views[v.dataset.view] = v;
  let viewTimer = 0, leavingView = null;

  function canGo(name) {
    if (name === "song") return !state.running;
    if (name === "quality") return !!state.song && !state.running;
    if (name === "making") return !!state.run && !(state.run.status === "finished");
    if (name === "done") return !!state.run && state.run.status === "finished";
    return false;
  }

  /* Address of each view. "settings" is not used as an address: the artifact viewer keeps that name for itself. */
  const HASH = { song: "song", quality: "quality", making: "making", done: "done" };
  const viewOfHash = (h) => Object.keys(HASH).find((k) => HASH[k] === h);

  function show(name, opts) {
    opts = opts || {};
    const next = views[name], prev = views[state.view];
    if (!next) return;
    if (!opts.fromHistory && location.hash !== "#" + HASH[name]) history[opts.replace ? "replaceState" : "pushState"](null, "", "#" + HASH[name]);
    if (name !== "song") stopPreview();     // the sound of a search result plays only in the Song view
    if (prev === next) { updateSteps(); return; }
    // Finish a running transition at once (MOT-07).
    clearTimeout(viewTimer);
    if (leavingView) { leavingView.hidden = true; leavingView.classList.remove("leaving"); leavingView.inert = false; }
    const dir = VIEW_ORDER.indexOf(name) >= VIEW_ORDER.indexOf(state.view) ? 1 : -1;
    state.view = name;
    for (const node of [prev, next]) node.style.setProperty("--dir", dir);
    prev.classList.add("leaving");
    prev.inert = true;
    leavingView = prev;
    next.hidden = false;
    next.classList.add("entering");
    next.getBoundingClientRect();
    next.classList.remove("entering");
    viewTimer = setTimeout(() => {
      prev.hidden = true;
      prev.classList.remove("leaving");
      prev.inert = false;
      leavingView = null;
    }, ms("--dur-view-exit"));
    window.scrollTo(0, 0);
    updateSteps();
    const focusTarget = opts.focus || next.querySelector("h1");
    if (focusTarget) focusTarget.focus({ preventScroll: true });
    if (name === "quality") updateMake();
    if (name === "making" || name === "done") requestAnimationFrame(redrawAll);
  }

  function updateSteps() {
    const where = { song: 0, quality: 1, making: 2, done: 2 }[state.view];
    const finished = state.run && state.run.status === "finished";
    for (const b of document.querySelectorAll(".step")) {
      const i = ["song", "quality", "making"].indexOf(b.dataset.step);
      const done = i < where || (i === 2 && finished);
      b.dataset.state = done ? "done" : "";
      if (i === where) b.setAttribute("aria-current", "step"); else b.removeAttribute("aria-current");
      const target = b.dataset.step === "making" && finished ? "done" : b.dataset.step;
      b.disabled = !canGo(target) && i !== where;
      let label = b.querySelector(".step-word").textContent + (done ? ", done" : i === where ? ", current step" : "");
      b.setAttribute("aria-label", label);
    }
  }

  for (const b of document.querySelectorAll(".step")) {
    b.addEventListener("click", () => {
      const finished = state.run && state.run.status === "finished";
      const target = b.dataset.step === "making" && finished ? "done" : b.dataset.step;
      if (canGo(target)) show(target);
    });
  }
  for (const b of document.querySelectorAll("[data-go]")) b.addEventListener("click", () => { if (canGo(b.dataset.go)) { resetRunIfOver(); show(b.dataset.go); } });
  $("brand").addEventListener("click", (e) => { e.preventDefault(); if (canGo("song")) { resetRunIfOver(); show("song", { focus: $("q") }); } });
  function followHash() {
    const name = viewOfHash(location.hash.slice(1));
    if (name && canGo(name)) show(name, { fromHistory: true });
    else if (location.hash !== "#" + HASH[state.view]) history.replaceState(null, "", "#" + HASH[state.view]);
  }
  window.addEventListener("popstate", followHash);
  window.addEventListener("hashchange", followHash);

  function resetRunIfOver() {
    if (state.run && !state.running && state.run.status !== "running") {
      // A failed or stopped run is left behind when the user goes back; a saved run stays until a new start.
      if (state.run.status !== "finished") { state.run = null; }
    }
  }

  // ---- 1. Song ------------------------------------------------------------------------------------------------------
  const q = $("q"), results = $("results"), msg = $("search-message");
  let found = [], active = -1, stale = false, searchSeq = 0, searchTimer = 0, slowTimer = 0;

  function looksLikeLink(t) { return /^https?:\/\//i.test(t.trim()) || /^spotify:/i.test(t.trim()); }
  // A path is never sent to the search on the internet (it has the user's name and folders in it). "AC/DC" is no path.
  function looksLikePath(t) {
    const s = t.trim().replace(/^["']|["']$/g, "");
    return (AUDIO.test(s) && /[\\/]/.test(s)) || /^(~|\/|\\|\.{1,2}[\\/]|[A-Za-z]:[\\/]|file:|%[A-Za-z]+%)/.test(s) || s.includes("\\");
  }

  function message(kind, text, action) {
    msg.replaceChildren();
    if (!text) return;
    const actions = Array.isArray(action) ? action : action ? [action] : [];
    if (kind === "error") {
      const line = el("p", "error-line");
      line.append(icon("alert"), el("span", null, text));
      msg.appendChild(line);
    } else {
      msg.appendChild(el("p", null, text));
    }
    if (actions.length) {
      const row = el("div", "buttons");
      for (const a of actions) {
        const b = el("button", "btn " + (a.quiet ? "quiet" : "secondary"), a.label);
        b.type = "button";
        b.addEventListener("click", a.run);
        row.appendChild(b);
      }
      msg.appendChild(row);
    }
  }

  // Under the results: a way to search more places when the song is not in the list.
  const more = $("search-more");
  function moreButton(text) {
    more.replaceChildren();
    if (!text) { more.hidden = true; return; }
    const b = el("button", "btn quiet", "Search more places");
    b.type = "button";
    b.addEventListener("click", () => runSearch(text, true));
    more.append(el("p", "hint", "Is your song not in the list?"), b);
    more.hidden = false;
  }

  function showResults(list) {
    stale = false;
    // A refresh of the same search (SoundCloud answered) keeps the row that the user selected with the arrow keys.
    const was = active >= 0 && found[active] ? found[active].title + "\n" + found[active].artist : null;
    found = list;
    active = -1;
    results.replaceChildren();
    list.forEach((s, i) => {
      const li = el("li", "result");
      li.id = "r-" + i;
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", "false");
      const art = el("div", "art");
      artNode(art, s);
      const text = el("div");
      text.append(el("div", "result-title", s.title));
      const sub = [s.artist, s.album].filter(Boolean).join(", ");
      const kind = s.kind === "Video" ? "Video" : s.kind === "SoundCloud" ? "SoundCloud" : "";
      if (sub || kind) {
        const line = el("div", "result-sub");
        if (kind) line.append(el("span", "tag", kind));
        if (sub) line.append(document.createTextNode(sub));
        text.append(line);
      }
      const len = el("div", "result-len", s.length || "");
      if (s.length) len.setAttribute("aria-label", "Length " + s.length);
      li.append(art, text, len);
      if (!s.path) {
        // Listen before the choice: the right recording, not a live version or a cover
        const b = el("button", "btn quiet listen");
        b.type = "button";
        b.dataset.key = previewKey(s);
        b.addEventListener("click", (e) => { e.stopPropagation(); togglePreview(s); });
        b.addEventListener("pointerdown", (e) => e.stopPropagation());
        // The pointer on the button: find the sound now (2 to 5 s), so it starts sooner after the click
        // (after 300 ms on it: a pointer that only moves over the list must not ask YouTube for every song)
        let rest = 0;
        b.addEventListener("pointerenter", () => { rest = setTimeout(() => warmPreview(s), 300); });
        b.addEventListener("pointerleave", () => clearTimeout(rest));
        b.addEventListener("focus", () => warmPreview(s));
        li.appendChild(b);
        len.dataset.key = b.dataset.key;
        len.dataset.length = s.length || "";
      } else {
        li.classList.add("no-listen");
      }
      li.addEventListener("click", () => choose(s));
      li.addEventListener("pointermove", () => setActive(i, false));
      results.appendChild(li);
    });
    results.hidden = list.length === 0;
    // The song that plays stays in the list, or it stops
    if (preview.key && !list.some((s) => previewKey(s) === preview.key)) stopPreview();
    paintListen();
    q.setAttribute("aria-expanded", String(list.length > 0));
    q.removeAttribute("aria-activedescendant");
    if (was) {
      const i = list.findIndex((s) => s.title + "\n" + s.artist === was);
      if (i >= 0) setActive(i, false);
    }
  }

  function setActive(i, scroll) {
    const rows = results.children;
    if (active >= 0 && rows[active]) { rows[active].classList.remove("active"); rows[active].setAttribute("aria-selected", "false"); }
    active = i;
    if (i >= 0 && rows[i]) {
      rows[i].classList.add("active");
      rows[i].setAttribute("aria-selected", "true");
      q.setAttribute("aria-activedescendant", rows[i].id);
      if (scroll) rows[i].scrollIntoView({ block: "nearest" });
    } else {
      q.removeAttribute("aria-activedescendant");
    }
  }

  let searchAbort = null;

  // ---- The quick list: the songs that YouTube Music shows under its own search field (about 0.1 s). They show at
  // once; the full search (about 0.5 s, with the lengths) replaces them.
  let quickSeq = 0, quickTimer = 0, quickAbort = null, fullFor = "";
  async function runQuick(text) {
    const seq = ++quickSeq;
    if (quickAbort) quickAbort.abort();
    const abort = typeof AbortController === "function" ? new AbortController() : null;
    quickAbort = abort;
    try {
      const r = await (api.quick ? api.quick(text, abort ? abort.signal : undefined) : { songs: [] });
      if (seq !== quickSeq || fullFor === text || q.value.trim() !== text) return;
      if (r.songs && r.songs.length) showResults(r.songs);
    } catch (e) { /* only a head start: the full search shows the problem, if there is one */ }
  }
  function stopQuick() {
    quickSeq++;
    clearTimeout(quickTimer);
    if (quickAbort) quickAbort.abort();
  }

  // ---- Listen to a result before the choice ------------------------------------------------------------------------
  const player = new Audio();
  player.preload = "auto";
  const preview = { key: null, state: "idle", seq: 0, song: null, retried: false };
  function previewKey(s) { return s.url || s.id; }

  function paintListen() {
    for (const b of results.querySelectorAll("button.listen")) {
      const on = b.dataset.key === preview.key ? preview.state : "idle";
      if (b.dataset.state === on) continue;
      b.dataset.state = on;
      const title = b.closest(".result").querySelector(".result-title").textContent;
      b.replaceChildren(icon(on === "playing" ? "stop" : on === "loading" ? "busy" : "play", on === "loading" ? "busy" : ""),
        document.createTextNode(on === "idle" ? "Listen" : on === "loading" ? "Loading" : "Stop"));
      b.setAttribute("aria-busy", String(on === "loading"));
      b.setAttribute("aria-label", (on === "idle" ? "Listen to " : "Stop ") + title);
    }
    paintTime();
  }
  function paintTime() {
    for (const len of results.querySelectorAll(".result-len[data-key]")) {
      const mine = len.dataset.key === preview.key && preview.state === "playing";
      const text = mine ? clock(player.currentTime) + (len.dataset.length ? " / " + len.dataset.length : "") : len.dataset.length;
      if (len.textContent !== text) len.textContent = text;
    }
  }

  async function startPreview(s, again) {
    const seq = ++preview.seq;
    preview.key = previewKey(s);
    preview.song = s;
    preview.state = "loading";
    paintListen();
    try {
      const r = await api.preview(s.id);
      if (seq !== preview.seq) return;
      player.src = api.previewSrc(r.id);
      await player.play();
      if (seq !== preview.seq) return;
      preview.retried = !!again;
      preview.state = "playing";
      paintListen();
    } catch (e) {
      if (seq !== preview.seq) return;
      stopPreview();
      message("error", e && e.name === "NotAllowedError" ? "The window did not let SongToMIDI play the sound. Click Listen again."
        : e instanceof ApiError ? words(e) : "SongToMIDI cannot play this song. Select the song to make the MIDI file.");
    }
  }
  const warmed = new Set();
  function warmPreview(s) {
    if (warmed.has(s.id) || warmed.size > 40 || !api.preview) return;
    warmed.add(s.id);
    api.preview(s.id).catch(() => warmed.delete(s.id));
  }
  function togglePreview(s) {
    if (preview.key === previewKey(s) && preview.state !== "idle") { stopPreview(); return; }
    stopPreview();
    startPreview(s, false);
  }
  function stopPreview() {
    preview.seq++;
    preview.key = null;
    preview.song = null;
    preview.state = "idle";
    if (player.getAttribute("src")) { player.pause(); player.removeAttribute("src"); player.load(); }
    paintListen();
  }
  player.addEventListener("ended", stopPreview);
  player.addEventListener("timeupdate", paintTime);
  player.addEventListener("error", () => {
    if (preview.state !== "playing" || !preview.song) return;
    // The stream address of YouTube expires after some hours: find a new one once
    const s = preview.song;
    if (preview.retried) { stopPreview(); message("error", "SongToMIDI cannot play this song. Select the song to make the MIDI file."); return; }
    startPreview(s, true);
  });

  // The quick search first (YouTube Music, about half a second). When nothing matches the words well, the wide search
  // follows at once (all of YouTube and SoundCloud too). There is always a next step: other spellings, a link or a file.
  let pendingSince = 0;
  async function runSearch(text, wide, again) {
    const seq = ++searchSeq;
    if (!again) pendingSince = 0;
    if (searchAbort) searchAbort.abort();
    const abort = typeof AbortController === "function" ? new AbortController() : null;
    searchAbort = abort;
    clearTimeout(slowTimer);
    slowTimer = again ? 0 : setTimeout(() => {
      if (seq !== searchSeq) return;
      message("info", wide ? "Searching YouTube Music, YouTube and SoundCloud…" : "Searching…");
      slowTimer = setTimeout(() => { if (seq === searchSeq) message("info", "The search takes longer than usual. SongToMIDI waits for the answer."); }, 7000);
    }, wide ? 0 : 600);
    if (wide && !again) moreButton("");
    try {
      const r = await api.search(text, !!wide, abort ? abort.signal : undefined);
      if (seq !== searchSeq) return;
      clearTimeout(slowTimer);
      fullFor = text;
      const list = r.songs || [];
      if (!r.wide && (!list.length || r.weak)) {
        if (list.length) showResults(list);
        runSearch(text, true);
        return;
      }
      showResults(list);
      if (r.pending) {           // SoundCloud is slower: show what there is, then ask again (for 20 s at most)
        if (!pendingSince) pendingSince = Date.now();
        if (Date.now() - pendingSince < 20000) {
          message("info", list.length ? "SongToMIDI still searches SoundCloud…" : "Searching SoundCloud…");
          setTimeout(() => { if (seq === searchSeq) runSearch(text, true, true); }, 800);
          return;
        }
      }
      if (!list.length) {
        const tries = (r.suggestions || []).map((t) => ({ label: "Search for “" + t + "”", run: () => { q.value = t; runSearch(t); q.focus(); } }));
        message("info", "SongToMIDI found no song for “" + text + "”. Check the spelling, or type fewer words. You can also paste a link to the song, or open an audio file.", tries);
        moreButton("");
        return;
      }
      if (r.weak) message("info", "These are the closest results. If your song is not here, paste a link to the song, or open an audio file.");
      else if (r.artist) message("info", "Songs by " + r.artist);
      else message("", "");
      moreButton(r.wide ? "" : text);
    } catch (e) {
      if (seq !== searchSeq || (e && e.name === "AbortError")) return;
      clearTimeout(slowTimer);
      fullFor = text;
      showResults([]);
      moreButton("");
      message("error", words(e), { label: "Search again", run: () => runSearch(text, wide) });
    }
  }

  q.addEventListener("input", () => {
    clearTimeout(searchTimer);
    stopQuick();
    fullFor = "";
    // The list on screen is for the old words: Enter must not pick from it unless the user moves to a row.
    stale = true;
    setActive(-1);
    const text = q.value.trim();
    if (text.length < 3 || looksLikeLink(text) || looksLikePath(text)) {
      searchSeq++;
      if (searchAbort) searchAbort.abort();
      clearTimeout(slowTimer);
      showResults([]);
      moreButton("");
      message("info", looksLikeLink(text) ? "Press Enter to open this link." : looksLikePath(text) ? "Press Enter to open this file." : "");
      return;
    }
    // The quick list after each key (one small request), the full search after a short pause in the typing (it asks
    // YouTube Music three questions, and fast typing must not queue them for every part of a word).
    quickTimer = setTimeout(() => runQuick(text), 60);
    searchTimer = setTimeout(() => runSearch(text), 300);
  });

  q.addEventListener("keydown", (e) => {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === "ArrowDown" && found.length) { e.preventDefault(); setActive(Math.min(found.length - 1, active + 1), true); }
    else if (e.key === "ArrowUp" && found.length) { e.preventDefault(); setActive(Math.max(0, active - 1), true); }
    else if (e.key === "Escape") { if (found.length) { e.preventDefault(); showResults([]); } }
    else if (e.key === "Enter") {
      e.preventDefault();
      const text = q.value.trim();
      if (active >= 0 && found[active]) choose(found[active]);
      else if (looksLikeLink(text) || looksLikePath(text)) resolveText(text);
      else if (found.length === 1 && !stale) choose(found[0]);
      else if (text) { clearTimeout(searchTimer); runSearch(text); }
    }
  });

  async function resolveText(text) {
    const seq = ++searchSeq;
    if (searchAbort) searchAbort.abort();
    moreButton("");
    message("info", looksLikeLink(text) ? "Reading the link…" : "Opening the file…");
    try {
      const r = await api.resolve(text);
      if (seq !== searchSeq) return;
      message("", "");
      choose(r.song);
    } catch (e) {
      if (seq === searchSeq) message("error", words(e));
    }
  }

  $("open-file").addEventListener("click", async () => {
    try {
      const r = await api.pickFile();
      if (r.song) choose(r.song);
      else if (r.unsupported) message("info", "This window cannot open a file picker. Drag the audio file into this window.");
    } catch (e) { message("error", words(e)); }
  });

  // Drag and drop of an audio file anywhere in the window.
  const drop = $("drop");
  let dragDepth = 0;
  const hasFiles = (e) => e.dataTransfer && Array.from(e.dataTransfer.types || []).includes("Files");
  window.addEventListener("dragenter", (e) => { if (!hasFiles(e) || state.running) return; e.preventDefault(); dragDepth++; drop.hidden = false; });
  window.addEventListener("dragover", (e) => { if (hasFiles(e)) e.preventDefault(); });
  window.addEventListener("dragleave", () => { dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) drop.hidden = true; });
  window.addEventListener("drop", async (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    dragDepth = 0;
    drop.hidden = true;
    if (state.running) return;
    const file = e.dataTransfer.files[0];
    if (state.view !== "song") show("song");
    if (!file || !AUDIO.test(file.name)) { message("error", "SongToMIDI opens audio files only: MP3, WAV, FLAC, M4A, OGG, OPUS, AAC, AIFF, WMA, WEBM or MP4."); return; }
    const seq = ++searchSeq;
    message("info", "Reading " + file.name + "…");
    try {
      const r = await api.upload(file);
      if (seq !== searchSeq) return;
      message("", "");
      choose(r.song);
    } catch (err) { if (seq === searchSeq) message("error", words(err)); }
  });

  // ---- 2. Quality ---------------------------------------------------------------------------------------------------
  const KEEP = [
    ["midi", "Only the MIDI file", []],
    ["mp3", "The MIDI file and the song as MP3 (320 kbps)", ["the song as MP3"]],
    ["all", "MIDI, MP3 and a WAV file for each instrument and part", ["the song as MP3", "a WAV file for each instrument and part"]],
  ];

  function choose(song) {
    if (state.running || !song) return;     // a late answer (an upload, a link) must not change a running conversion
    searchSeq++;                            // and answers that come after this choice are old
    if (searchAbort) searchAbort.abort();
    stopQuick();
    stopPreview();
    clearTimeout(searchTimer);
    clearTimeout(slowTimer);
    state.song = song;
    state.options = null;
    state.choice.quality = null;
    artNode($("set-art"), song);
    setText($("set-title"), song.title);
    // A sentence, not "A · B · C" (TELL-11): "Eagles. 6:31 long, from YouTube Music."
    const from = song.path ? "a file on this computer" : "from YouTube Music";
    setText($("set-source"), (song.artist ? song.artist + ". " : "") + (song.length ? song.length + " long, " + from : from.charAt(0).toUpperCase() + from.slice(1)) + ".");
    renderQuality();
    show("quality");
    loadOptions(song);
  }

  async function loadOptions(song) {
    const wait = setTimeout(() => { if (state.song === song && !state.options) setText($("hw-line"), "Checking what this computer can do…"); }, 400);
    try {
      const o = await api.options(song.id);
      clearTimeout(wait);
      if (state.song !== song) return;
      state.options = o;
      if (!state.choice.quality || !o.qualities.some((x) => x.key === state.choice.quality)) state.choice.quality = o.recommended;
      if (!state.choice.folder) state.choice.folder = o.folder;
      renderQuality();
    } catch (e) {
      clearTimeout(wait);
      if (state.song !== song) return;
      if (e.status === 503) {                 // PyTorch is still starting (the first start can take minutes): ask again
        setText($("hw-line"), words(e));
        setTimeout(() => { if (state.song === song && !state.options) loadOptions(song); }, 3000);
        return;
      }
      state.options = { error: e };
      renderQuality();
    }
  }

  function renderQuality() {
    const box = $("quality"), hw = $("hw-line"), o = state.options;
    box.replaceChildren();
    for (const old of hw.parentNode.querySelectorAll(".group-note.extra")) old.remove();
    hw.className = "group-note";
    hw.replaceChildren();
    if (!o) {
      hw.textContent = "";
      box.appendChild(el("p", "choices-wait", "The time for each choice shows when the check of this computer is complete."));
      updateMake();
      return;
    }
    if (o.error) {
      hw.className = "group-note caution";
      hw.append(icon("alert"), el("span", null, words(o.error)));
      const row = el("div", "buttons extra group-note");
      const again = el("button", "btn secondary", "Check again");
      again.type = "button";
      again.addEventListener("click", async () => {
        const song = state.song;
        state.options = null;
        renderQuality();
        setText($("hw-line"), "Checking what this computer can do…");
        try { await api.hardwareCheck(); } catch (e) { /* the next question shows the problem */ }
        if (song) loadOptions(song);
      });
      const logBtn = el("button", "btn quiet", "Open the log file");
      logBtn.type = "button";
      logBtn.addEventListener("click", () => api.openLog().catch(() => {}));
      row.append(again, logBtn);
      if (o.error.code === "hardware" && updateInfo && updateInfo.canInstall) row.append(repairButton());
      hw.after(row);
      updateMake();
      return;
    }
    hw.textContent = (o.length_known === false
      ? "The length of this file is not known, so the times are for a song of " + clock(o.song_seconds) + " on this computer"
      : "Times for this song on this computer") + " (" + o.hardware.name + ").";
    for (const text of [o.length_note, o.hardware.note]) {
      if (!text) continue;
      const note = el("p", "group-note caution extra");
      note.append(icon("alert"), el("span", null, text));
      hw.after(note);
      /* A graphics card that SongToMIDI does not use yet: one click sets it up (the installer finds a PyTorch that
         runs on the card; SongToMIDI closes and opens again). */
      if (text === o.hardware.note && o.hardware.action === "gpu" && updateInfo && updateInfo.canInstall) {
        const use = el("button", "btn secondary", "Use graphics card");     // at the end of the note: no extra row
        use.type = "button";
        use.disabled = state.running;
        use.addEventListener("click", () => { use.disabled = true; use.setAttribute("aria-busy", "true"); repair(true); });
        note.append(use);
      }
    }
    for (const m of o.qualities) {
      const label = el("label", "choice");
      const input = el("input");
      input.type = "radio";
      input.name = "quality";
      input.value = m.key;
      input.checked = m.key === state.choice.quality;
      input.addEventListener("change", () => { state.choice.quality = m.key; updateMake(); });
      const body = el("span", "choice-body");
      const head = el("span", "choice-head");
      const name = el("span", "choice-name", m.label);
      if (m.key === o.recommended) {
        const tag = el("span", "choice-tag");
        tag.append(icon("check"), el("span", null, "Recommended"));
        name.append(tag);
      }
      // "Split instruments into parts" adds the voices model (one-time download) and the time to split the vocals.
      const mb = (m.download_mb || 0) + (state.splitOn ? m.voices_mb || 0 : 0);
      head.append(name, el("span", "choice-time", about(state.splitOn || m.seconds_one == null ? m.seconds : m.seconds_one)));
      body.append(head, el("span", "choice-desc", m.blurb + (mb ? " The first use downloads " + n(mb) + "\u00a0MB." : "")));
      label.append(input, body);
      box.appendChild(label);
    }
    updateMake();
  }

  function renderKeep() {
    const box = $("keep");
    box.replaceChildren();
    for (const [key, name] of KEEP) {
      const label = el("label", "opt");
      const input = el("input");
      input.type = "radio";
      input.name = "keep";
      input.value = key;
      input.checked = key === state.choice.keep;
      input.addEventListener("change", () => { state.choice.keep = key; savePrefs(); updateMake(); });
      label.append(input, name);
      box.appendChild(label);
    }
  }

  function renderFolder() {
    const box = $("folder-path");
    if (box.textContent !== (state.choice.folder || "")) box.replaceChildren(pathNode(state.choice.folder));
    updateMake();
  }
  function setFolder(folder) {
    state.choice.folder = folder;
    renderFolder();
    api.savePrefs({ folder }).catch(() => {});
  }

  /* Next to "Make MIDI file": what is saved and where. The time is on the chosen row above. */
  function updateMake() {
    const o = state.options, make = $("make"), note = $("make-note");
    const m = o && o.qualities && o.qualities.find((x) => x.key === state.choice.quality);
    make.disabled = !m;
    note.replaceChildren();
    if (m) {
      const more = (KEEP.find((k) => k[0] === state.choice.keep) || KEEP[0])[2].slice();
      if (state.scoreOn) more.push("the score sheet as a MusicXML file");
      const where = el("strong");
      where.append(pathNode(state.choice.folder || o.folder));
      note.append("Saves ", el("strong", null, o.file_name || "the MIDI file"));
      more.forEach((x, i) => note.append((i === more.length - 1 ? " and " : ", ") + x));
      note.append(" in ", where);
    }
    else if (o && o.error) note.textContent = "Not possible until the problem above is solved.";
    else note.textContent = "Checking what this computer can do…";
  }

  async function changeFolder(from) {
    try {
      const r = await api.pickFolder(state.choice.folder);
      if (r.folder) setFolder(r.folder);
      else if (r.unsupported) {
        if (!drawer.open) openSettings($("folder-input"));
        $("folder-typed").hidden = false;
        $("folder-input").value = state.choice.folder;
        $("folder-input").focus();
      }
    } catch (e) {
      if (!drawer.open) openSettings();
      showFolderProblem(words(e));
    }
    if (from && document.activeElement === document.body) from.focus();
  }
  $("change-folder").addEventListener("click", () => changeFolder($("change-folder")));
  $("bar-folder").addEventListener("click", () => changeFolder($("bar-folder")));
  async function useTypedFolder() {
    const value = $("folder-input").value.trim();
    if (!value) return;
    try {
      const r = await api.checkFolder(value);
      setFolder(r.folder);
      $("folder-typed").hidden = true;
      $("change-folder").focus();
    } catch (e) { showFolderProblem(words(e)); }
  }
  function showFolderProblem(text) {
    const help = $("folder-typed").querySelector(".field-help");
    $("folder-typed").hidden = false;
    help.textContent = text;
  }
  $("folder-use").addEventListener("click", useTypedFolder);
  $("folder-input").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); useTypedFolder(); } });

  const scoreOn = $("score-on");
  /* "Show score sheet" applies at once (COMP-28): a song that is done shows or hides its score now, and SongToMIDI
     saves the MusicXML file if it is not saved yet. A song in progress uses the new value when it is done. */
  scoreOn.addEventListener("change", async () => {
    state.scoreOn = scoreOn.checked;
    updateMake();
    await savePrefs();
    if (!(await refreshDone())) return;
    renderScore(state.run.final || {});
    // The sheet is below the tracks: bring it into view, also behind the open drawer, so the change is seen at once.
    if (!$("score").hidden) goToScore(false);
  });

  const splitOn = $("split-on");
  /* "Split instruments into parts" applies at once (COMP-28): the Quality view shows the new times and downloads, and a
     conversion that runs now uses it in the steps that did not start yet. */
  splitOn.addEventListener("change", async () => {
    state.splitOn = splitOn.checked;
    if (state.options && !state.options.error) renderQuality();
    await savePrefs();
  });

  /* After a change in the Done view (score sheet on or off, the parts): get the result again, because SongToMIDI saved
     or wrote the MusicXML file again. -> true when the Done view shows the new result. */
  async function refreshDone() {
    if (state.view !== "done" || !state.run || state.run.status !== "finished") return false;
    let snap;
    try { snap = await api.run(Array.from(state.have)); } catch (e) { return false; }
    if (snap.status !== "finished" || state.view !== "done") return false;
    for (const [k, v] of Object.entries(snap.data || {})) { state.data[k] = v; state.have.add(k); }
    state.run = snap;
    renderExtras(snap.final || {});
    setText($("done-note"), (snap.final || {}).note || "");
    return true;
  }

  /* The sheet is below the tracks, out of view at 1280 x 720: "Go to score sheet" and the switch bring it into view.
     renderScore draws in the next frame; scroll in the frame after it, when the page has the height of the sheet. */
  function goToScore(focus) {
    requestAnimationFrame(() => requestAnimationFrame(() => {
      $("score").scrollIntoView({ block: "start", behavior: root.dataset.motionEffective === "full" ? "smooth" : "auto" });
      if (focus) $("score-h").focus({ preventScroll: true });
    }));
  }
  $("to-score").addEventListener("click", () => goToScore(true));

  $("make").addEventListener("click", () => start());

  let startTimer = 0;
  async function start() {
    clearTimeout(startTimer);
    if (!state.song) return;
    if (!state.choice.quality) {               // the page was opened again during the run: choose again
      show("quality");
      if (!state.options) loadOptions(state.song);
      return;
    }
    const make = $("make");
    make.disabled = true;
    try {
      await api.start({ song: state.song.id, quality: state.choice.quality, keep: state.choice.keep, folder: state.choice.folder, score: state.scoreOn, split: state.splitOn });
    } catch (e) {
      make.disabled = false;
      if (e.code === "running") { resumeRun(); return; }      // it runs already (a second click): show it
      if (e.code === "downloader") {                        // the downloader update takes about a minute: wait for it
        startProblem({ message: "Updating the YouTube downloader…", hint: "The conversion starts by itself when that is finished." });
        startTimer = setTimeout(start, 5000);
        return;
      }
      startProblem(e);
      return;
    }
    beginRun();
  }
  /* A problem with the start: next to the Make button, or in the problem area after "Try again". */
  function startProblem(e) {
    if (state.view === "making") {
      showProblem({ message: e.message, hint: e.hint }, null);
      return;
    }
    const note = $("make-note");
    note.replaceChildren();
    note.append(icon("alert"), el("span", null, words(e)));
  }
  /* A conversion runs already: show it and follow it. */
  function resumeRun() {
    state.run = { status: "running", steps: [], stems: [] };
    state.running = true;
    renderUpdate();
    $("problem").hidden = true;
    $("run-tracks").hidden = false;
    $("now").hidden = false;
    $("run-actions").hidden = false;
    $("stop").disabled = false;
    if (state.song) { artNode($("run-art"), state.song); setText($("run-title"), state.song.title); setText($("run-artist"), state.song.artist || ""); }
    show("making");
    poll();
  }

  // ---- 3. Making ------------------------------------------------------------------------------------------------------
  let pollTimer = 0, lastEtaPaint = 0;

  function beginRun() {
    state.run = { status: "running", steps: [], stems: [] };
    state.running = true;
    renderUpdate();
    state.have = new Set();
    state.data = {};
    state.stemsShown = false;
    $("lanes").replaceChildren();
    $("progress-fill").dataset.step = "";
    $("problem").hidden = true;
    $("run-tracks").hidden = false;
    $("now").hidden = false;
    $("run-actions").hidden = false;
    $("stop").disabled = false;
    $("stop").removeAttribute("aria-busy");
    artNode($("run-art"), state.song);
    setText($("run-title"), state.song.title);
    setText($("run-artist"), state.song.artist || "");
    lastEtaPaint = 0;
    show("making");
    poll();
  }

  let pollFails = 0;
  const POLL_BACKOFF = [500, 1000, 2000, 3000, 4000, 5000];     // about 15 s in all before the window gives up
  async function poll() {
    clearTimeout(pollTimer);
    let snap;
    try {
      snap = await api.run(Array.from(state.have));
      pollFails = 0;
      setText($("now-note-wait"), "");
    } catch (e) {
      if (state.closed) return;
      pollFails++;
      // One lost answer is not a stopped SongToMIDI (a busy computer, a short sleep): ask again a few times
      const limit = e.gone ? POLL_BACKOFF.length : 10;
      if (pollFails > limit) {
        showProblem({ message: e.message, hint: e.hint || "The log file has the details." }, null);
        state.running = false; updateSteps(); return;
      }
      if (pollFails >= 3) setText($("now-note-wait"), "SongToMIDI does not answer at the moment. The window waits for it.");
      pollTimer = setTimeout(poll, e.gone ? POLL_BACKOFF[pollFails - 1] : 1000);
      return;
    }
    for (const [k, v] of Object.entries(snap.data || {})) { state.data[k] = v; state.have.add(k); }
    if (snap.job && !state.choice.quality) Object.assign(state.choice, snap.job);
    state.run = snap;
    renderRun(snap);
    if (snap.status === "running" || snap.status === "stopping") pollTimer = setTimeout(poll, 250);
    else finishRun(snap);
  }

  function finishRun(snap) {
    state.running = false;
    if (stopDialog.open) closeModal(stopDialog);           // the question is not needed any more
    renderUpdate();
    if (snap.status === "finished") { renderDone(snap); show("done"); }
    else if (snap.status === "stopped") { state.run = null; show("quality"); }
    else if (snap.status === "failed") { showProblem(snap.error, snap); updateSteps(); }
    else updateSteps();
  }

  function renderRun(snap) {
    renderRail(snap);
    const step = snap.steps.find((s) => s.status === "active") || snap.steps.find((s) => s.status === "failed");
    if (step && snap.status !== "failed") {
      setText($("now-title"), step.doing);
      const phase = $("now-phase");
      const text = step.phase || "";
      const detail = step.detail || "";
      if (phase.dataset.v !== text + "|" + detail) {
        phase.dataset.v = text + "|" + detail;
        phase.replaceChildren(text);
        if (detail) phase.append(text ? ". " : "", el("span", "detail", detail.replace(/ · /g, ", ")));
      }
      const pct = Math.round((step.fraction || 0) * 100);
      const fill = $("progress-fill");
      if (fill.dataset.step !== step.key) {      // a new step starts from its own 0, with no backward slide
        fill.dataset.step = step.key;
        fill.style.transition = "none";
        fill.style.transform = "scaleX(" + (step.fraction || 0) + ")";
        fill.getBoundingClientRect();
        fill.style.transition = "";
      } else fill.style.transform = "scaleX(" + (step.fraction || 0) + ")";
      $("progress").setAttribute("aria-valuenow", String(pct));
      $("progress").setAttribute("aria-valuetext", pct + " percent of this step");
    }
    // The time left changes at most once a second (MOT-13).
    const now = performance.now();
    if (now - lastEtaPaint > 1000 || !$("eta-value").textContent) {
      lastEtaPaint = now;
      if (snap.status === "stopping") {
        // the note writer cannot stop in the middle of a track: say so, so a long wait does not look like a fault
        setText($("eta-value"), "");
        setText($("eta-label"), step && step.key === "notes" ? "Stopping when this track is done…" : "Stopping…");
      }
      else if (snap.remaining !== null && snap.remaining !== undefined) {
        setText($("eta-value"), etaValue(snap.remaining));
        setText($("eta-label"), "left (estimated)");
      } else { setText($("eta-value"), ""); setText($("eta-label"), ""); }
    }
    const note = $("now-note");
    const noteText = snap.status !== "running" ? "" : snap.silent
      ? "SongToMIDI has not reported progress for more than a minute. If nothing changes in a few minutes, click Stop."
      : snap.slow ? "This step takes longer than expected. The computer can be busy with other programs. You can keep waiting." : "";
    if (note.dataset.v !== noteText) {
      note.dataset.v = noteText;
      note.replaceChildren();
      if (noteText) note.append(icon("alert"), el("span", null, noteText));
      note.hidden = !noteText;
    }
    renderLanes(snap, $("lanes"), false);
  }

  function etaValue(sec) {
    const s = Math.max(0, Math.round(sec));
    if (s < 60) return "< 1\u00a0min";
    if (s < 3600) return Math.round(s / 60) + "\u00a0min";
    return Math.floor(s / 3600) + "\u00a0h " + Math.round((s % 3600) / 60) + "\u00a0min";
  }

  function renderRail(snap) {
    const rail = $("rail");
    const steps = snap.steps.filter((s) => s.key !== "find");
    if (rail.children.length !== steps.length) {
      rail.replaceChildren();
      for (const s of steps) {
        const li = el("li");
        const mark = el("span", "rail-mark");
        mark.append(icon("check", "i-ok"), icon("close", "i-bad"));
        li.append(mark, el("span", "rail-word", s.title), el("span", "rail-state"));
        rail.appendChild(li);
      }
    }
    steps.forEach((s, i) => {
      const li = rail.children[i];
      li.dataset.state = s.status === "done" ? "done" : s.status;
      const word = { done: "Done", active: "Now", failed: "Failed", skipped: "Skipped", waiting: "" }[s.status] || "";
      setText(li.querySelector(".rail-state"), word);
      if (s.status === "active") li.setAttribute("aria-current", "step"); else li.removeAttribute("aria-current");
    });
  }

  function showProblem(error, snap) {
    $("now").hidden = true;
    $("run-actions").hidden = true;
    $("problem").hidden = false;
    $("run-tracks").hidden = !state.data["env:song"];       // no audio yet: an empty lane is a dead end
    const failed = snap && snap.steps.find((s) => s.status === "failed");
    setText($("problem-title"), failed ? failed.title + " failed" : "The conversion stopped");
    setText($("problem-text"), (error && error.message) || "");
    setText($("problem-hint"), (error && error.hint) || "");
    setText($("problem-note"), "");
    $("open-log").hidden = !snap;
    const broken = /repair|do not load|cannot load|installer/i.test(words(error));
    $("problem-repair").hidden = !(broken && updateInfo && updateInfo.canInstall);
    $("retry").focus();
  }
  $("problem-repair").addEventListener("click", () => repair());
  $("retry").addEventListener("click", () => { if (!state.running) start(); });
  $("open-log").addEventListener("click", () => api.openLog().then((r) => setText($("problem-note"), (r && r.note) || ""), (e) => setText($("problem-note"), words(e))));

  // Stop, with one question: the work done cannot come back (STATE-07).
  const stopDialog = $("stop-dialog");
  const modalTimers = new WeakMap();
  function openModal(d, focus) {
    clearTimeout(modalTimers.get(d));             // a close that is still running ends now
    if (d.classList.contains("leaving")) { d.classList.remove("leaving"); if (d.open) d.close(); }
    if (d.open) return;
    d.classList.add("entering");
    d.showModal();
    d.getBoundingClientRect();
    d.classList.remove("entering");
    focus.focus();
  }
  function closeModal(d) {
    if (!d.open) return;
    d.classList.add("leaving");
    modalTimers.set(d, setTimeout(() => { d.close(); d.classList.remove("leaving"); }, ms("--dur-modal-exit")));
  }
  /* Tab and Shift+Tab stay in the open dialog or drawer (COMP-09): the browser lets the focus leave a modal dialog. */
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Tab") return;
    const top = [...document.querySelectorAll("dialog[open]")].pop();
    if (!top) return;
    const items = [...top.querySelectorAll("button, input, select, textarea, [href], [tabindex]:not([tabindex='-1'])")]
      .filter((x) => !x.disabled && x.getClientRects().length && (x.type !== "radio" || x.checked));
    if (!items.length) return;
    const first = items[0], last = items[items.length - 1], at = document.activeElement;
    const lost = !top.contains(at) || !items.includes(at);
    if (e.shiftKey && (at === first || lost)) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && (at === last || (lost && !top.contains(at)))) { e.preventDefault(); first.focus(); }
  });
  $("stop").addEventListener("click", () => { if (state.running) openModal(stopDialog, $("stop-cancel")); });
  const closeDialog = () => closeModal(stopDialog);
  $("stop-cancel").addEventListener("click", () => { closeDialog(); $("stop").focus(); });
  stopDialog.addEventListener("cancel", (e) => { e.preventDefault(); closeDialog(); $("stop").focus(); });
  $("stop-confirm").addEventListener("click", async () => {
    closeDialog();
    const b = $("stop");
    b.disabled = true;
    b.setAttribute("aria-busy", "true");
    try { await api.stop(); } catch (e) { b.disabled = false; b.removeAttribute("aria-busy"); }
  });

  // ---- Lanes: the song, its instruments, their notes ------------------------------------------------------------------
  function laneOrder(snap) {
    const list = [{ key: "song", title: STEMS.song }];
    for (const s of snap.stems || []) if (s.key !== "song") list.push(s);
    return list;
  }

  function renderLanes(snap, box) {
    const showStems = (snap.stems || []).some((s) => s.key !== "song" && state.data["env:" + s.key]);
    const lanes = showStems ? laneOrder(snap) : [{ key: "song", title: STEMS.song }];
    const songStem = (snap.stems || []).find((s) => s.key === "song");
    const newOnes = [];
    for (const item of lanes) {
      let lane = box.querySelector('.lane[data-stem="' + item.key + '"]');
      if (!lane) {
        lane = makeLane(item.key, STEMS[item.key] || item.title);
        box.appendChild(lane);
        if (item.key !== "song") newOnes.push(lane);
      }
      const stem = item.key === "song" ? songStem : item;
      updateLane(lane, item.key, stem, snap);
    }
    if (newOnes.length && !state.stemsShown) { state.stemsShown = true; signature(box, newOnes); }
  }

  function makeLane(key, title) {
    const lane = el("div", "lane");
    lane.dataset.stem = key;
    const name = el("div", "lane-name");
    const sw = el("span", "swatch");
    sw.style.setProperty("--c", "var(--" + (STEMS[key] ? key : "other") + ")");
    name.append(sw, el("span", null, title));
    const plot = el("div", "lane-plot");
    const wave = el("canvas", "wave"), roll = el("canvas", "roll");
    wave.setAttribute("aria-hidden", "true");
    roll.setAttribute("aria-hidden", "true");
    plot.append(wave, roll);
    const value = el("div", "lane-value");
    lane.append(name, plot, value);
    observe(plot);
    return lane;
  }

  function updateLane(lane, key, stem, snap) {
    const value = lane.querySelector(".lane-value");
    const split = snap.steps.find((s) => s.key === "split");
    const dl = snap.steps.find((s) => s.key === "download");
    let st = "wave", text = "", bar = null;
    if (key === "song") {
      if (!state.data["env:song"]) text = dl && dl.status === "active" ? "Downloading" : "Waiting for the audio";
      else if (split && split.status === "active") { text = "Listening"; bar = split.fraction; }
      else if (stem && stem.status === "active") { text = "Writing notes"; bar = stem.fraction; }
      else if (stem && stem.status === "done") { st = "notes"; text = n(stem.notes) + " notes"; }
      else text = clock(snap.song_seconds);
      lane.dataset.playhead = split && split.status === "active" ? String(split.fraction || 0) : "";
    } else if (stem.skipped_reason) {
      st = "quiet";
      text = /almost silent/i.test(stem.skipped_reason) ? "Almost silent: no notes" : "No notes: the track could not be read";
    } else if (stem.status === "active") { text = "Writing notes"; bar = stem.fraction; }
    else if (stem.status === "done") { st = "notes"; text = n(stem.notes) + " notes"; }
    else text = "Waiting";
    if (lane.dataset.state !== st) lane.dataset.state = st;
    const sig = text + "|" + (bar === null ? "" : Math.round(bar * 100));
    if (value.dataset.v !== sig) {
      value.dataset.v = sig;
      value.replaceChildren(st === "notes" ? el("strong", null, text) : text);
      if (bar !== null) {
        const b = el("span", "lane-bar"), i = el("i");
        i.style.transform = "scaleX(" + bar + ")";
        b.appendChild(i);
        value.appendChild(b);
      }
    }
    drawLane(lane);
  }

  // Canvas drawing at the real device pixel size (ICON-29).
  const sizes = new WeakMap();
  const ro = new ResizeObserver((entries) => {
    for (const e of entries) {
      const box = e.devicePixelContentBoxSize && e.devicePixelContentBoxSize[0];
      const w = box ? box.inlineSize : Math.round(e.contentRect.width * devicePixelRatio);
      const h = box ? box.blockSize : Math.round(e.contentRect.height * devicePixelRatio);
      sizes.set(e.target, [w, h]);
      const lane = e.target.closest(".lane");
      if (lane) drawLane(lane, true);
    }
  });
  function observe(plot) {
    try { ro.observe(plot, { box: "device-pixel-content-box" }); } catch (e) { ro.observe(plot); }
  }

  function drawLane(lane, force) {
    const key = lane.dataset.stem;
    const plot = lane.querySelector(".lane-plot");
    const size = sizes.get(plot);
    if (!size || !size[0]) return;
    const [w, h] = size;
    const env = state.data["env:" + key];
    const roll = state.data["roll:" + key] || state.data["final:" + key];
    const head = lane.dataset.playhead || "";
    const sig = [w, h, !!env, !!roll, head.slice(0, 5), root.dataset.scheme].join("|");
    if (!force && lane.dataset.drawn === sig) return;
    lane.dataset.drawn = sig;
    const tone = key === "song" ? "--song" : "--" + (STEMS[key] ? key : "other");
    const wave = lane.querySelector(".wave"), rc = lane.querySelector(".roll");
    for (const c of [wave, rc]) { if (c.width !== w || c.height !== h) { c.width = w; c.height = h; } }
    drawWave(wave, env, colour(tone), head === "" ? null : parseFloat(head));
    if (roll) drawRoll(rc, roll, colour(tone), state.run ? state.run.song_seconds : 0);
  }

  function drawWave(c, env, tone, upto) {
    const g = c.getContext("2d");
    g.clearRect(0, 0, c.width, c.height);
    if (!env || !env.length) return;
    const dpr = devicePixelRatio || 1;
    const step = Math.max(2, Math.round(3 * dpr)), barW = Math.max(1, step - Math.round(dpr));
    const cols = Math.floor(c.width / step);
    const mid = c.height / 2, amp = c.height / 2 - 4 * dpr;
    const muted = colour("--line-strong");
    for (let i = 0; i < cols; i++) {
      const a = Math.floor((i * env.length) / cols), b = Math.max(a + 1, Math.floor(((i + 1) * env.length) / cols));
      let v = 0;
      for (let j = a; j < b; j++) v = Math.max(v, env[j]);
      const half = Math.max(dpr * 0.75, v * amp);
      g.fillStyle = upto === null || i / cols <= upto ? tone : muted;
      g.fillRect(i * step, Math.round(mid - half), barW, Math.max(1, Math.round(half * 2)));
    }
    if (upto !== null) {
      g.fillStyle = colour("--text");
      g.fillRect(Math.round(upto * c.width), 0, Math.max(1, Math.round(1.5 * dpr)), c.height);
    }
  }

  /* roll: flat array [onset, offset, pitch, ...] in seconds and MIDI note numbers. */
  function drawRoll(c, roll, tone, seconds) {
    const g = c.getContext("2d");
    g.clearRect(0, 0, c.width, c.height);
    if (!roll.length || !seconds) return;
    let lo = 127, hi = 0;
    for (let i = 2; i < roll.length; i += 3) { lo = Math.min(lo, roll[i]); hi = Math.max(hi, roll[i]); }
    const dpr = devicePixelRatio || 1, pad = 4 * dpr;
    const span = Math.max(12, hi - lo + 1);
    const rowH = (c.height - 2 * pad) / span;
    const blockH = Math.max(dpr, Math.min(4 * dpr, rowH));
    g.fillStyle = tone;
    for (let i = 0; i < roll.length; i += 3) {
      const x = (roll[i] / seconds) * c.width;
      const wpx = Math.max(1.5 * dpr, ((roll[i + 1] - roll[i]) / seconds) * c.width);
      const y = c.height - pad - (roll[i + 2] - lo + 0.5 + (span - (hi - lo + 1)) / 2) * rowH - blockH / 2;
      g.fillRect(x, y, wpx, blockH);
    }
  }

  function redrawAll() {
    for (const lane of document.querySelectorAll(".lane")) drawLane(lane, true);
  }

  /* The signature moment (DESIGN.md section 5): the song lane opens into its instrument lanes. */
  function signature(box, lanes) {
    const songLane = box.querySelector('.lane[data-stem="song"]');
    if (!songLane || state.view !== "making") return;
    const full = !state.signatureThisSession && state.signaturePlays < 10 && root.dataset.motionEffective === "full";
    const dur = full ? ms("--dur-signature") : Math.min(150, ms("--dur-signature"));
    if (!dur) return;
    const from = songLane.getBoundingClientRect().top;
    const easing = full ? cssValue("--ease-signature") : "linear";
    lanes.forEach((lane, i) => {
      const dy = from - lane.getBoundingClientRect().top;
      const frames = full ? [{ transform: "translateY(" + dy + "px)", opacity: 0 }, { transform: "none", opacity: 1 }] : [{ opacity: 0 }, { opacity: 1 }];
      lane.animate(frames, { duration: dur, delay: full ? i * ms("--stagger-signature") : 0, easing: easing, fill: "backwards" });
    });
    if (full) { state.signatureThisSession = true; state.signaturePlays++; savePrefs(); }
  }

  // ---- 3b. Saved --------------------------------------------------------------------------------------------------------
  function renderDone(snap) {
    const f = snap.final || {};
    const facts = $("facts");
    facts.replaceChildren();
    const rows = [["File", f.file], ["Folder", f.folder]];
    for (const [k, v] of rows) { const dd = el("dd"); dd.append(pathNode(v)); facts.append(el("dt", null, k), dd); }
    // What a music program needs (BandLab reads the tempo; some programs ask for it): as the MIDI file has it.
    if (f.music) facts.append(el("dt", null, "Tempo and key"), el("dd", null, f.music));
    setText($("done-note"), f.note || "");
    const box = $("final-lanes");
    box.replaceChildren();
    (f.tracks || []).forEach((t, i) => {
      const lane = makeLane("final-" + i, t.name);
      const sw = lane.querySelector(".swatch");
      sw.style.setProperty("--c", "var(--" + (STEMS[t.stem] && t.stem !== "song" ? t.stem : t.stem === "song" ? "song" : "other") + ")");
      lane.dataset.state = "notes";
      lane.dataset.tone = t.stem;
      const value = lane.querySelector(".lane-value");
      value.appendChild(el("strong", null, n(t.notes) + " notes"));
      box.appendChild(lane);
    });
    const removed = f.removed || [];
    $("removed").hidden = !removed.length;
    $("removed").open = false;
    // Whole parts (leaks, ringing drums) and single notes (heard from another track, ghost notes): count the notes.
    setText($("removed-summary"), "Left out of the file (" + n(removed.reduce((a, r) => a + (r.notes || 0), 0)) + " notes)");
    const ul = $("removed-list");
    ul.replaceChildren();
    for (const r of removed) {
      const li = el("li");
      li.append(el("span", null, r.name), el("span", "count", n(r.notes) + " notes"), el("span", "why", r.reason));
      ul.appendChild(li);
    }
    renderExtras(f);
    requestAnimationFrame(redrawAll);
    renderScore(f);
  }

  function renderExtras(f) {
    const extras = f.extras || [];
    $("extras").hidden = !extras.length;
    const xl = $("extras-list");
    xl.replaceChildren();
    for (const x of extras) {
      const li = el("li");
      li.append(icon(x.kind === "folder" ? "folder" : "file"), el("span", null, x.name));
      xl.appendChild(li);
    }
  }

  // The parts that the score sheet shows: all but the parts left out (all, when that leaves none of this song).
  function chosenParts(view) {
    const parts = view.parts.filter((p) => !state.scoreHide.has(p.name));
    return parts.length ? parts : view.parts;
  }

  // "Parts in the score": a checkbox for each part, in the colour of its lane. The choice applies at once (COMP-28).
  function renderParts(view) {
    const list = $("score-parts-list"), shown = new Set(chosenParts(view));
    list.replaceChildren();
    $("score-parts").hidden = view.parts.length < 2;
    for (const part of view.parts) {
      const label = el("label", "opt part-opt");
      const input = el("input");
      input.type = "checkbox";
      input.value = part.name;
      input.checked = shown.has(part);
      const sw = el("span", "swatch");
      sw.style.setProperty("--c", "var(--" + (STEMS[part.stem] ? part.stem : "other") + ")");
      label.append(input, sw, el("span", null, part.name));
      list.appendChild(label);
    }
  }

  $("score-parts-list").addEventListener("change", async (e) => {
    const boxes = Array.from($("score-parts-list").querySelectorAll("input"));
    if (!boxes.some((b) => b.checked)) {
      e.target.checked = true;
      setText($("score-note"), "Keep at least one part in the score.");
      return;
    }
    setText($("score-note"), "");
    for (const b of boxes) { if (b.checked) state.scoreHide.delete(b.value); else state.scoreHide.add(b.value); }
    drawSheet();
    await savePrefs();
    await refreshDone();           // the MusicXML file now has the same parts
  });

  /* Draws the sheet at the width of its box (more bars on a line in a wide window), or at paper width to print. */
  function drawSheet(opts) {
    const view = state.data.score;
    if (state.sheet) { state.sheet.destroy(); state.sheet = null; }
    if (!view) return;
    const shown = Object.assign({}, view, { parts: chosenParts(view) });
    const draw = () => {
      if (!window.SongToMIDIScore) { setText($("score-note"), "The score sheet cannot be shown: the notation part of SongToMIDI did not load."); return; }
      if (state.sheet) { state.sheet.destroy(); state.sheet = null; }
      state.sheet = window.SongToMIDIScore.render($("sheet-systems"), shown, opts);
      sheetWidth = $("sheet-systems").clientWidth;
    };
    if (opts) draw(); else requestAnimationFrame(draw);
  }
  // A new window size: draw the lines again for the new width (after the size stays the same for 200 ms).
  let sheetWidth = 0, sheetTimer = 0;
  new ResizeObserver(() => {
    const w = $("sheet-systems").clientWidth;
    if (!w || $("score").hidden || document.body.dataset.print || Math.abs(w - sheetWidth) < 24) return;
    clearTimeout(sheetTimer);
    sheetTimer = setTimeout(() => drawSheet(), 200);
  }).observe($("sheet-systems"));

  // The score sheet, when "Show score sheet" is on.
  function renderScore(f) {
    const box = $("score"), view = state.data.score;
    if (state.sheet) { state.sheet.destroy(); state.sheet = null; }
    box.hidden = !(f.score && view);
    $("to-score").hidden = box.hidden;
    setText($("score-note"), "");
    if (box.hidden) return;
    renderParts(view);
    setText($("sheet-title"), view.title || "");
    setText($("sheet-artist"), view.artist || "");
    $("sheet-artist").hidden = !view.artist;
    const facts = window.SongToMIDIScore ? window.SongToMIDIScore.describe(view) : "";
    setText($("score-facts"), facts);
    $("sheet-systems").setAttribute("aria-label", "Score sheet: " + facts);
    drawSheet();
  }

  $("print-score").addEventListener("click", async () => {
    setText($("score-note"), "");
    if (state.native) {
      try { await api.printScore(); setText($("score-note"), "The score opens in your web browser. Print it from there."); }
      catch (e) { setText($("score-note"), words(e)); }
      return;
    }
    document.body.dataset.print = "score";
    drawSheet({ all: true, width: 670 });          // the width of the paper, as on the print page (print.js)
    const done = () => {
      if (!document.body.dataset.print) return;
      delete document.body.dataset.print;
      window.removeEventListener("afterprint", done);
      drawSheet();
    };
    window.addEventListener("afterprint", done);
    window.print();
    setTimeout(done, 1000);
  });

  // Final lanes take their colour and roll from the track, not from a stem key.
  const baseDraw = drawLane;
  drawLane = function (lane, force) {
    if (!lane.dataset.stem.startsWith("final-")) return baseDraw(lane, force);
    const plot = lane.querySelector(".lane-plot"), size = sizes.get(plot);
    if (!size || !size[0] || !state.run || !state.run.final) return;
    const i = Number(lane.dataset.stem.slice(6)), t = state.run.final.tracks[i];
    const roll = state.data["final:" + i];
    const sig = size.join("|") + "|" + root.dataset.scheme + "|" + !!roll;
    if (!force && lane.dataset.drawn === sig) return;
    lane.dataset.drawn = sig;
    const rc = lane.querySelector(".roll");
    if (rc.width !== size[0] || rc.height !== size[1]) { rc.width = size[0]; rc.height = size[1]; }
    const tone = t.stem === "song" ? "--song" : "--" + (STEMS[t.stem] ? t.stem : "other");
    if (roll) drawRoll(rc, roll, colour(tone), state.run.song_seconds);
  };

  $("show-folder").addEventListener("click", () => api.openFolder().then(
    (r) => { if (r && r.note) setText($("show-folder-note"), r.note); else setText($("show-folder-note"), ""); },
    (e) => setText($("show-folder-note"), words(e))));
  $("again").addEventListener("click", () => {
    state.run = null;
    state.song = null;
    q.value = "";
    showResults([]);
    message("", "");
    show("song", { focus: q });
  });

  // ---- Version, updates, notices from the last session, closing --------------------------------------------------------
  let updateInfo = null, updateTimer = 0;
  function renderUpdate(info, version) {
    if (info) updateInfo = info;
    const u = updateInfo;
    if (!u) { if (version) setText($("version"), "SongToMIDI " + version); return; }
    setText($("version"), "SongToMIDI " + u.current);
    const line = $("update-line"), btn = $("update-btn");
    let text = "", label = "Check for updates", busy = false, hide = false;
    if (u.state === "checking") { text = "Checking for updates…"; busy = true; }
    else if (u.state === "available" && !u.canInstall) { text = "Version " + u.latest + " is ready on GitHub. The README tells how to get it."; hide = true; }
    else if (u.state === "available") {
      label = "Install update";
      text = state.running ? "Version " + u.latest + " is ready. Install it when the MIDI file is made."
        : "Version " + u.latest + " is ready. SongToMIDI closes for a moment to install it.";
    }
    else if (u.state === "downloading") { label = "Install update"; busy = true; text = "Downloading the update" + (typeof u.progress === "number" ? ": " + Math.round(u.progress * 100) + " %" : "…"); }
    else if (u.state === "repairing") { busy = true; text = "Starting the repair…"; }
    else if (u.state === "starting") { label = "Install update"; busy = true; text = "SongToMIDI closes now and opens again when the installer is finished."; }
    else if (u.state === "current") text = "This is the newest version.";
    else if (u.state === "failed") text = u.message || "";
    setText(line, text);
    setText(btn, label);
    btn.hidden = hide;
    btn.disabled = busy || (label === "Install update" && state.running);
    if (busy) btn.setAttribute("aria-busy", "true"); else btn.removeAttribute("aria-busy");
    const fix = $("repair-btn");
    fix.hidden = !u.canInstall;
    fix.disabled = busy || state.running;
  }
  async function installUpdate() {
    try { renderUpdate(await api.installUpdate()); watchUpdate(); }
    catch (e) { updateFailed(Object.assign({}, updateInfo, { state: "failed", message: words(e) }), installUpdate); }
  }
  /* Repair: the installer of this copy installs every part again; SongToMIDI closes and opens again. */
  async function repair(gpu) {
    if (state.running) return;
    const again = gpu === true ? Object.assign(() => repair(true), { label: "Use graphics card",
      closing: "SongToMIDI sets up the graphics card. It opens again by itself when this is done." }) : repair;
    try { renderUpdate(await api.repair(gpu === true)); watchUpdate(again); }
    catch (e) { updateFailed(Object.assign({}, updateInfo, { state: "failed", message: words(e) }), again); }
  }
  function repairButton() {
    const b = el("button", "btn quiet", "Repair SongToMIDI");
    b.type = "button";
    b.addEventListener("click", () => repair());
    return b;
  }
  $("repair-btn").addEventListener("click", () => repair());
  /* An update or a repair that did not start: say so where the user looks (Settings can be closed). */
  function updateFailed(u, again) {
    renderUpdate(u);
    if (!drawer.open) notice(u.message || "The installer did not start.", { label: again.label || (again === repair ? "Repair SongToMIDI" : "Install update"), run: again });
  }
  $("update-btn").addEventListener("click", async () => {
    const u = updateInfo;
    if (u && u.state === "available" && u.canInstall) return installUpdate();
    renderUpdate(Object.assign({}, u, { state: "checking" }));
    try { renderUpdate(await api.checkUpdate()); }
    catch (e) { renderUpdate(Object.assign({}, u, { state: "failed", message: words(e) })); }
    // The button was disabled while it checked, so the focus left it: give it back while Settings is open.
    if (drawer.open && (document.activeElement === document.body || !document.activeElement)) $("update-btn").focus();
  });
  function watchUpdate(repairing) {
    clearTimeout(updateTimer);
    const bye = () => closedScreen(repairing && repairing.closing ? repairing.closing : repairing
      ? "SongToMIDI is being repaired. It opens again by itself when the repair is done."
      : "SongToMIDI is being updated. It opens again by itself when the update is installed.");
    api.update().then((u) => {
      renderUpdate(u);
      if (u.state === "downloading" || u.state === "repairing") updateTimer = setTimeout(() => watchUpdate(repairing), 500);
      else if (u.state === "starting") bye();
      else if (u.state === "failed") updateFailed(u, typeof repairing === "function" ? repairing : repairing ? repair : installUpdate);
    }, bye);
  }

  function notice(text, action) {
    $("notice").hidden = !text;
    setText($("notice-text"), text || "");
    const b = $("notice-action");
    b.hidden = !action;
    if (action) { setText(b, action.label); b.onclick = () => { notice(""); action.run(); }; }
  }
  $("notice-close").addEventListener("click", () => { notice(""); q.focus(); });
  function showStartNotice(h) {
    if (h.updated) {
      if (h.updated.ok && h.updated.gpu_asked) notice(h.updated.gpu && h.updated.gpu !== "none"
        ? "SongToMIDI now uses the graphics card: " + h.updated.gpu.replace(/^NVIDIA /, "") + "."
        : (h.updated.gpu_reason || "SongToMIDI still uses the processor."));
      else if (h.updated.ok) notice(h.updated.repair ? "SongToMIDI is repaired." : "SongToMIDI is updated to version " + h.updated.version + ".");
      else notice((h.updated.repair ? "The repair did not finish: " : "The update did not finish: ") + (h.updated.message || "the installer stopped.")
        + (h.updated.repair ? "" : " This is still version " + h.version + "."));
    } else if (h.run && h.run.status === "failed" && h.run.song) {
      // A conversion failed while the window was closed
      const song = h.run.song, err = h.run.error || {};
      notice("The MIDI file for “" + song.title + "” was not made. " + words(err), { label: "Make it again", run: () => choose(song) });
    } else if (h.interrupted) {
      const it = h.interrupted, name = "“" + it.title + "”";
      if (it.song) notice("SongToMIDI closed before the MIDI file for " + name + " was finished. Nothing was saved.", { label: "Make it again", run: () => choose(it.song) });
      else notice("SongToMIDI closed before the MIDI file for " + name + " was finished. Nothing was saved, and the audio file is not in its folder any more.");
    } else if (h.update && h.update.state === "available" && h.update.canInstall) {
      notice("Version " + h.update.latest + " of SongToMIDI is ready. SongToMIDI closes for a moment to install it.", { label: "Install update", run: installUpdate });
    }
  }

  function closedScreen(text) {
    state.closed = true;
    clearTimeout(pollTimer);
    setText($("closed-text"), text);
    $("closed").hidden = false;
  }
  // The native window asks before it closes during a conversion (server.py calls this).
  const closeAsk = $("close-dialog");
  window.SongToMIDIAskClose = () => openModal(closeAsk, $("close-cancel"));
  $("close-cancel").addEventListener("click", () => closeModal(closeAsk));
  closeAsk.addEventListener("cancel", (e) => { e.preventDefault(); closeModal(closeAsk); });
  $("close-confirm").addEventListener("click", async () => {
    closeModal(closeAsk);
    closedScreen("SongToMIDI is closed. You can close this window.");
    try { await api.quit(); } catch (e) { /* closed already */ }
  });
  // A browser window: the browser asks before it closes during a conversion.
  window.addEventListener("beforeunload", (e) => { if (state.running && !state.native && !state.closed) { e.preventDefault(); e.returnValue = ""; } });

  // ---- Start --------------------------------------------------------------------------------------------------------
  async function hello(tries) {
    tries = tries || 0;
    try {
      const h = await api.hello(PAGE);
      if (h.prefs && typeof h.prefs.signaturePlays === "number") state.signaturePlays = h.prefs.signaturePlays;
      if (h.prefs) {
        state.scoreOn = h.prefs.score === "on";
        state.splitOn = h.prefs.split !== "off";
        state.scoreHide = new Set(Array.isArray(h.prefs.scoreHide) ? h.prefs.scoreHide : []);
        if (KEEP.some((k) => k[0] === h.prefs.keep)) state.choice.keep = h.prefs.keep;
      }
      if (h.folder && !state.choice.folder) state.choice.folder = h.folder;
      state.native = !!h.native;
      if (h.example) $("example-tag").hidden = false;
      renderUpdate(h.update, h.version);
      showStartNotice(h);
      if (h.run && (h.run.status === "running" || h.run.status === "stopping")) {
        // The window was opened again while a run was busy: show it.
        state.song = h.run.song;
        artNode($("run-art"), state.song);
        setText($("run-title"), state.song.title);
        setText($("run-artist"), state.song.artist || "");
        state.run = h.run;
        state.running = true;
        if (h.run.job) Object.assign(state.choice, h.run.job);
        show("making", { replace: true });
        poll();
      } else if (h.run && h.run.status === "finished") {
        // The MIDI file was finished while the window was closed: show it.
        state.song = h.run.song;
        state.have = new Set();
        state.data = {};
        for (const [k, v] of Object.entries(h.run.data || {})) { state.data[k] = v; state.have.add(k); }
        state.run = h.run;
        renderDone(h.run);
        show("done", { replace: true });
      }
    } catch (e) {
      // SongToMIDI can still be starting on a busy computer: ask again a few times before showing a problem
      if (e.gone && tries < 5) { setTimeout(() => hello(tries + 1), 1000 * (tries + 1)); return; }
      message("error", words(e));
    }
  }

  history.replaceState(null, "", "#song");
  updateSteps();
  q.focus();
  hello();
  window.addEventListener("pagehide", () => { if (api.bye) api.bye(); });
  // An open page says so every 20 s, so a second start can tell whether this window is still open.
  setInterval(() => {
    if (state.running || state.closed || !api.ping) return;
    api.ping(PAGE).then((r) => {
      if (r && r.current === false) closedScreen("SongToMIDI is open in another window. You can close this window.");
    }, () => {});
  }, 20000);
})();
