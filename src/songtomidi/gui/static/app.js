/* SongToMIDI window. Talks to the local SongToMIDI process over HTTP (see gui/server.py), or to the example backend
   of the test page (window.SONGTOMIDI_EXAMPLE). The views: song, quality, making, done, yamaha (the keyboard style). */
"use strict";

(function () {
  const root = document.documentElement;
  const $ = (id) => document.getElementById(id);
  const VIEW_ORDER = ["song", "quality", "making", "done", "yamaha"];
  const STEMS = { vocals: "Vocals", drums: "Drums", bass: "Bass", guitar: "Guitar", piano: "Piano", other: "Other", song: "Whole song" };
  const AUDIO = /\.(mp3|wav|flac|m4a|ogg|opus|aac|aiff?|wma|webm|mp4)$/i;

  // ---- The backend --------------------------------------------------------------------------------------------------
  const api = window.SONGTOMIDI_EXAMPLE || httpApi();

  function httpApi() {
    const token = new URLSearchParams(location.search).get("t") || "";
    /* Asks the server. A refusal is an ApiError with the server's words; no answer at all is an ApiError with `gone`. */
    async function ask(path, init) {
      init.headers = Object.assign({ "X-SongToMIDI": token }, init.headers);
      let res;
      try { res = await fetch(path, init); } catch (e) {
        if (e.name === "AbortError") throw e;
        throw new ApiError("SongToMIDI stopped answering. Close this window and start SongToMIDI again.", "", true);
      }
      if (res.ok) return res;
      const data = await res.json().catch(() => ({}));
      throw new ApiError(data.message || "SongToMIDI could not do this (problem " + res.status + ").", data.hint, false, res.status, data.code);
    }
    const asJson = (body) => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const get = (path, signal) => ask(path, { signal }).then((r) => r.json());
    const post = (path, body = {}) => ask(path, asJson(body)).then((r) => r.json());
    const sound = (path, init = {}) => ask(path, init).then((r) => r.arrayBuffer());
    const sendFile = (path, file) => ask(path, { method: "POST", headers: { "Content-Type": "application/octet-stream", "X-File-Name": encodeURIComponent(file.name) }, body: file }).then((r) => r.json());
    const x = encodeURIComponent;
    return {
      hello: (page) => get("/api/hello?page=" + x(page)),
      search: (q, wide, signal) => get("/api/search?q=" + x(q) + (wide ? "&wide=1" : ""), signal),
      quick: (q, signal) => get("/api/search?quick=1&q=" + x(q), signal),
      preview: (song, how) => get("/api/preview?song=" + x(song) + (how ? "&" + how + "=1" : "")),         // how: "warm" or "whole"
      previewSrc: (id) => "/api/preview-audio?id=" + x(id) + "&t=" + x(token),
      resolve: (text) => post("/api/resolve", { text }),
      upload: (file) => sendFile("/api/upload", file),
      pickFile: () => post("/api/pick-file"),
      pickFolder: (current) => post("/api/pick-folder", { current }),
      checkFolder: (folder) => post("/api/check-folder", { folder }),
      options: (song) => get("/api/options?song=" + x(song)),
      start: (job) => post("/api/start", job),
      run: (have) => post("/api/run", { have }),           // not in the address: it can be longer than an address may be
      stop: () => post("/api/stop"),
      save: (job) => post("/api/save", job),
      openFolder: (kind) => post("/api/open-folder", { kind }),
      openLog: () => post("/api/open-log"),
      savePrefs: (prefs) => post("/api/prefs", prefs),
      printScore: () => post("/api/print-score"),
      yamaha: () => get("/api/yamaha"),
      yamahaLoud: (choice) => post("/api/yamaha-loud", choice),
      yamahaKeep: (choice) => post("/api/yamaha-choice", choice),
      yamahaApp: () => post("/api/yamaha-app"),
      keyboardFiles: (folder, calm) => get("/api/keyboard-files?folder=" + x(folder) + (calm ? "&calm=1" : "")),
      keyboardSend: (kind, choice) => post("/api/keyboard-send", { kind, choice }),
      keyboardDo: (body) => post("/api/keyboard-do", body),
      lyrics: (choice) => post("/api/lyrics", choice),
      printLyrics: (choice) => post("/api/print-lyrics", choice),
      yamahaSounds: () => get("/api/yamaha-sounds"),
      yamahaPiece: (choice, name, part, line = null, slow = null) => sound("/api/yamaha-piece", asJson(Object.assign({ name, part, line, slow }, choice))),
      yamahaExample: (track, kind) => sound("/api/yamaha-example?track=" + x(track) + "&kind=" + x(kind)),
      yamahaSound: (stem, from, to, loop, like) => sound("/api/yamaha-sound?stem=" + x(stem) + "&from=" + from + "&to=" + to + (loop ? "&loop=1" : "") + (like ? "&likeFrom=" + like[0] + "&likeTo=" + like[1] : "")),
      yamahaOriginal: (parts, first, asked) => post("/api/yamaha-original", { parts, first, asked }),
      history: () => get("/api/history"),
      historyOpen: (id) => post("/api/history-open", { id }),
      historyFiles: (id) => post("/api/history-files", { id }),
      historyRemove: (id) => post("/api/history-remove", { id }),
      historyBringBack: (id) => post("/api/history-bring-back", { id }),
      ping: (page) => post("/api/ping", { page }),
      update: () => get("/api/update"),
      checkUpdate: () => post("/api/update-check", { force: true }),
      installUpdate: () => post("/api/update-install"),
      repair: (gpu) => post("/api/repair", { gpu }),
      hardwareCheck: () => post("/api/hardware-check"),
      quit: () => post("/api/quit"),
      bye: (page) => navigator.sendBeacon("/api/bye?page=" + x(page) + "&t=" + x(token)),
    };
  }

  class ApiError extends Error {
    constructor(text, hint = "", gone = false, status = 0, code = "") { super(text); Object.assign(this, { hint, gone, status, code }); }
  }
  /* The words of a problem for the user: the message and the next step (the hint). An error of the browser itself has no
     words for the user: then `other`. */
  function words(e, other) {
    if (e instanceof Error && e.hint === undefined) return other || "SongToMIDI could not do this. Try again.";
    return e.hint ? e.message + " " + e.hint : e.message || "";
  }

  // ---- Small helpers ------------------------------------------------------------------------------------------------
  const numberFmt = new Intl.NumberFormat("en-US");
  const n = (v) => numberFmt.format(v);
  const plural = new Intl.PluralRules("en-US");
  /* "1 note", "2 notes" */
  const amount = (k, word) => n(k) + " " + word + (plural.select(k) === "one" ? "" : "s");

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
    const min = Math.round(sec / 60);
    if (!min) return "less than 1\u00a0min";
    if (min < 60) return "about " + min + "\u00a0min";
    return "about " + Math.floor(min / 60) + "\u00a0h " + (min % 60) + "\u00a0min";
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
  /* Words for a screen reader only: what the others see in the page */
  const say = (text) => { $("said").textContent = ""; setTimeout(() => setText($("said"), text), 50); };
  /* A problem in a line of text: with its sign, not with a colour alone */
  function setProblem(node, text) {
    node.setAttribute("role", text ? "alert" : "status");
    if (!text) setText(node, "");
    else node.replaceChildren(icon("error"), el("span", null, text));
  }
  /* The name of a track in the window. In the files, the two words have a dot between them. */
  const trackName = (name) => name.replace(/ · /g, ", ");

  /* The colour of a track: a token (tokens.css). The swatch shows it next to the name of the track. */
  const toneOf = (stem) => "--" + (STEMS[stem] ? stem : "other");
  function swatch(stem) {
    const s = el("span", "swatch");
    s.style.setProperty("--c", "var(" + toneOf(stem) + ")");
    return s;
  }
  /* "Listen" on a song or a sound. now: "" (nothing plays), "loading" or "playing"; name: what it plays. */
  function listenButton(name) {
    const b = el("button", "btn quiet listen");
    b.type = "button";
    b.dataset.name = name;
    paintListen(b, "");
    return b;
  }
  function paintListen(b, now) {
    if (b.dataset.state === now) return;
    b.dataset.state = now;
    b.replaceChildren(icon(now === "playing" ? "stop" : now ? "busy" : "play", now === "loading" ? "busy" : ""),
      document.createTextNode(now === "playing" ? "Stop" : now ? "Loading" : "Listen"));
    b.setAttribute("aria-busy", String(now === "loading"));
    b.setAttribute("aria-label", (now ? "Stop " : "Listen to ") + b.dataset.name);
  }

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

  function artNode(node, song) {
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
  }

  // ---- App state ----------------------------------------------------------------------------------------------------
  const state = {
    view: "song",
    song: null,          // chosen song
    options: null,       // /api/options answer
    choice: { quality: null, folder: "", save: [] },   // folder and save (the kinds of file): kept between sessions
    run: null,           // last /api/run snapshot
    running: false,
    have: new Set(),     // data the window already has (envelopes and note rolls)
    data: {},            // "env:vocals" -> array, "roll:vocals" -> array
    stemsShown: false,
    live: {},                    // what the running step found so far: the loudness of each instrument,
    drafts: {},                  // and the first draft of the notes of each track
    signaturePlays: 0,
    signatureThisSession: false,
    scoreOn: false,      // "Show score sheet" (Settings), kept between sessions
    scoreHide: new Set(), // the parts left out of the score sheet (part names: "Drums"), kept between sessions
    splitOn: true,       // "Split instruments into parts" (Settings), kept between sessions
    keyboard: "",        // the Yamaha keyboard (Settings): "" (not chosen yet), "none", "other" (not in the list), or a model
    plugged: null,       // the keyboard on the USB cable: { model: its own name, keyboard: its value in the list }
    sending: "",         // the kind of file that goes to the keyboard now: "style" or "lyrics"
    sendingFor: null,    // ... and its song
    lyrics: null,        // the lyrics with chords that this result shows: { key: the key and first beat they are for }
    styleOpen: false,    // the user made a keyboard style from this result: step 4 shows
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
  /* The window fades from one theme to the other as one picture (the browser's view transition). Without that function,
     or with Motion off, the change is instant. */
  function changeTheme(theme) {
    const go = () => { if (theme) root.dataset.theme = theme; applyDisplay(); };
    if (!document.startViewTransition || document.hidden || !ms("--dur-theme")) { go(); return; }
    const fade = document.startViewTransition(go);
    for (const p of [fade.ready, fade.finished]) p.catch(() => {});        // a second change ends the first fade
  }
  darkQuery.addEventListener("change", () => { if (root.dataset.theme === "system") changeTheme(); savePrefs(); });      // savePrefs: the title bar follows
  lessMotionQuery.addEventListener("change", applyDisplay);

  function savePrefs(now) {              // now: a value that the page shows a moment later (changeTheme)
    const prefs = Object.assign({ theme: root.dataset.theme, text: root.dataset.text, motion: root.dataset.motion, score: state.scoreOn ? "on" : "off",
      split: state.splitOn ? "on" : "off", scoreHide: Array.from(state.scoreHide), signaturePlays: state.signaturePlays }, now);
    try { localStorage.setItem("songtomidi-display", JSON.stringify(prefs)); } catch { /* no storage */ }
    return api.savePrefs(prefs).catch(() => {});
  }

  /* The keyboards whose sounds SongToMIDI knows: the style file has the sounds of the user's keyboard. */
  const KEYBOARDS = ["PSR-SX720", "PSR-SX920", "PSR-SX620", "PSR-SX900", "PSR-SX700", "PSR-SX600", "Genos2", "Genos", "PSR-A5000", "PSR-A700", "PSR-E583", "PSR-E483", "PSR-E383", "PSR-EW320", "PSR-I300", "EZ-310"];
  /* "Yamaha keyboard" in Settings: the one on the cable, with no choice; else the last one that was connected, or the user's own choice */
  function paintKeyboard() {
    const select = $("set-keyboard");
    select.hidden = !!state.plugged;
    $("set-plugged").hidden = !state.plugged;
    setText($("set-plugged"), state.plugged ? state.plugged.model + " is connected." : "");
    select.replaceChildren(...KEYBOARDS.map((k) => new Option(k, k)), new Option("Another model", "other"), new Option("I do not have one", "none"));
    if (!state.keyboard) select.prepend(new Option("Automatic: connect your keyboard", ""));
    select.value = state.keyboard;
  }
  async function setKeyboard(value) {
    state.keyboard = value;
    paintKeyboard();
    if (value === "none" && state.view === "yamaha") show("done");
    updateSteps();
    const kept = await api.savePrefs({ keyboard: value }).catch(() => null);
    if (state.keyboard !== value) return;            // the user chose another one in the meantime
    if (kept) state.choice.save = kept.save;         // the first keyboard: its style is one of the files to save
    if (yamahaReady()) await yamaha.keyboardChanged();
    await refreshDone();
  }
  /* A keyboard comes and goes while the window is open (the ping says which one is there). It is then the keyboard of the styles. */
  function setPlugged(now) {
    const was = state.plugged;
    state.plugged = now;
    keyboard.copied(now && now.copied);
    if ((now && now.model) === (was && was.model)) return;
    $("plug-btn").hidden = !now;
    paintKeyboard();
    if (now) {
      setText($("plug-name"), now.model);
      say(now.model + " is connected");
      if (state.keyboard !== now.keyboard) setKeyboard(now.keyboard);
    }
    keyboard.changed();
    setText($("save-note"), "");              // "The keyboard is not connected" is not true any more
    if (state.run && state.run.final) renderSave();
  }
  /* Send the style of this song, or its lyrics with chords, to the keyboard */
  const SENT = { style: "Sent. On the keyboard, it is in the styles, under USER.",
    lyrics: "Sent. On the keyboard, touch MENU and Text Viewer. The file is under USER." };
  async function sendToKeyboard(kind) {
    const song = state.song, note = $("save-note");
    state.sending = kind;
    state.sendingFor = song;
    setText(note, "");
    renderSave();
    let problem = "", files = [];
    try { files = (await api.keyboardSend(kind, yamaha.choices())).files; } catch (e) { problem = words(e); }
    state.sending = "";
    if (state.song !== song) { if (state.run && state.run.final) renderSave(); return; }                // the window shows another song now
    if (files.length) state.run.final.files = files;
    renderSave();
    if (problem) setProblem(note, problem); else setText(note, SENT[kind]);
  }
  const yamahaReady = () => state.keyboard !== "none" && !!((state.run && state.run.final) || {}).yamaha && ofThisSong();
  $("set-keyboard").addEventListener("change", (e) => setKeyboard(e.target.value));

  /* Settings: a drawer on the right side (COMP-13), the one home of each setting (NAV-07). Each setting applies at
     once (COMP-28). */
  const drawer = $("settings"), drawerBtn = $("settings-btn");
  function syncSettings() {
    for (const name of ["theme", "motion"]) {
      for (const r of drawer.querySelectorAll('input[name="' + name + '"]')) r.checked = r.value === root.dataset[name];
    }
    $("text-large").checked = root.dataset.text === "large";
    scoreOn.checked = state.scoreOn;
    splitOn.checked = state.splitOn;
    paintKeyboard();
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
  closesWith(drawer, $("settings-close"), closeSettings);
  drawer.addEventListener("change", (e) => {
    const r = e.target;
    if (r.name === "theme") { changeTheme(r.value); savePrefs({ theme: r.value }); return; }
    if (r.name === "motion") root.dataset.motion = r.value;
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
    if (name === "done") return !!state.run && state.run.status === "finished" && ofThisSong();
    if (name === "yamaha") return state.styleOpen && yamahaReady() && yamaha.ready();       // only after "Make keyboard style"
    return false;
  }

  /* A new song was chosen: the result of the song before it is in the history */
  const ofThisSong = () => !!state.song && !!state.run && !!state.run.song && state.run.song.id === state.song.id;

  /* A double click is one click. The first press can open a view, a drawer or another button in the same place: the second press must not choose a
     thing there that the user has not seen yet. */
  const TWICE_MS = 500, TWICE_PX = 8;
  let changedAt = -TWICE_MS, press = { at: -TWICE_MS, x: 0, y: 0 }, second = false;
  const screenChanged = () => { changedAt = performance.now(); };
  const swallow = (e) => { e.preventDefault(); e.stopPropagation(); };
  window.addEventListener("pointerdown", (e) => {
    const now = performance.now();
    second = now - press.at < TWICE_MS && changedAt > press.at && Math.hypot(e.clientX - press.x, e.clientY - press.y) < TWICE_PX;
    if (second) swallow(e); else press = { at: now, x: e.clientX, y: e.clientY };
  }, true);
  window.addEventListener("click", (e) => { if (second && e.detail) swallow(e); }, true);        // detail 0: the keyboard

  /* Address of each view. "settings" is not used as an address: the artifact viewer keeps that name for itself. */
  const HASH = { song: "song", quality: "quality", making: "making", done: "done", yamaha: "style" };
  const viewOfHash = (h) => Object.keys(HASH).find((k) => HASH[k] === h);

  function show(name, opts) {
    opts = opts || {};
    const next = views[name], prev = views[state.view];
    if (!opts.fromHistory && location.hash !== "#" + HASH[name]) history[opts.replace ? "replaceState" : "pushState"](null, "", "#" + HASH[name]);
    if (state.view === "yamaha" && name !== "yamaha") yamaha.stop();
    if (name !== "song") stopPreview();     // the sound of a search result plays only in the Song view
    clearTimeout(startTimer);               // the user went somewhere else: a start that waits for the downloader does not follow
    if (name === "song") dropFailedRun();
    if (name === "quality") fillQuality();
    if (prev === next) { updateSteps(); return; }
    // Finish a running transition at once (MOT-07).
    clearTimeout(viewTimer);
    if (leavingView) { leavingView.hidden = true; leavingView.classList.remove("leaving"); leavingView.inert = false; }
    const dir = VIEW_ORDER.indexOf(name) >= VIEW_ORDER.indexOf(state.view) ? 1 : -1;
    state.view = name;
    screenChanged();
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
    markOver();
    if (name !== "song" && name !== "quality") requestAnimationFrame(redrawAll);
  }

  function updateSteps() {
    const where = { song: 0, quality: 1, making: 2, done: 2, yamaha: 3 }[state.view];
    const finished = canGo("done");
    setText($("step-3"), finished ? "Save" : "Convert");
    $("step-style").hidden = !(finished && state.styleOpen && yamahaReady());
    for (const b of document.querySelectorAll(".step")) {
      const i = ["song", "quality", "making", "yamaha"].indexOf(b.dataset.step);
      const done = i < where && (i !== 2 || state.run.final.files.some((f) => f.name));      // step 3, "Save": when a file is saved
      if (i === where) b.setAttribute("aria-current", "step"); else b.removeAttribute("aria-current");
      const target = b.dataset.step === "making" && finished ? "done" : b.dataset.step;
      b.disabled = !canGo(target) && i !== where;
      const label = b.querySelector(".step-word").textContent + (done ? ", done" : i === where ? ", current step" : "");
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
  for (const b of document.querySelectorAll("[data-go]")) b.addEventListener("click", () => { if (canGo(b.dataset.go)) show(b.dataset.go); });
  $("brand").addEventListener("click", (e) => { e.preventDefault(); if (canGo("song")) show("song", { focus: $("q") }); });
  function followHash() {
    const name = viewOfHash(location.hash.slice(1));
    if (name && canGo(name)) show(name, { fromHistory: true });
    else if (location.hash !== "#" + HASH[state.view]) history.replaceState(null, "", "#" + HASH[state.view]);
  }
  window.addEventListener("popstate", followHash);
  window.addEventListener("hashchange", followHash);

  /* A failed run is left behind when the user goes on to another song; a saved one stays until a new start. */
  function dropFailedRun() {
    if (state.run && !state.running && state.run.status !== "finished") state.run = null;
  }

  // ---- 1. Song ------------------------------------------------------------------------------------------------------
  const q = $("q"), results = $("results"), msg = $("search-message");
  let found = [], active = -1, stale = false, searchSeq = 0, searchTimer = 0, slowTimer = 0, firstTimer = 0;

  // As search.link_in: also a link with no "https://", or with words around it
  const looksLikeLink = (t) => /https?:\/\/\S/i.test(t) || /^spotify:\w+:\w/i.test(t.trim()) || /^([a-z0-9-]+\.)+[a-z]{2,}\/\S+$/i.test(t.trim());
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
      line.append(icon("error"), el("span", null, text));
      msg.appendChild(line);
    } else {
      msg.appendChild(el("p", null, text));
    }
    if (actions.length) {
      const row = el("div", "buttons");
      for (const a of actions) {
        const b = el("button", "btn secondary", a.label);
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
    b.addEventListener("click", () => { q.focus(); runSearch(text, true); });          // this button goes away
    more.append(b);
    more.hidden = false;
  }

  function showResults(list) {
    stale = false;
    // A refresh of the same search (SoundCloud answered) keeps the row that the user selected with the arrow keys.
    const was = active >= 0 && found[active] ? found[active].title + "\n" + found[active].artist : null;
    const before = found, focus = results.contains(document.activeElement) ? document.activeElement.dataset.key : "";
    found = list;
    // The same songs again, perhaps now with their lengths: the rows stay, so that a click between two answers is not lost
    if (list.length === before.length && list.length === results.children.length && list.every((s, i) => previewKey(s) === previewKey(before[i]) && s.kind === before[i].kind && !s.path === !before[i].path)) {
      list.forEach((s, i) => paintLength(results.children[i].querySelector(".result-len"), s));
      paintTime();
      return;
    }
    active = -1;
    // A song that stays keeps its picture: a new one would blink while it loads
    const art0 = new Map(Array.from(results.children, (li) => [li.dataset.thumb, li.querySelector(".art")]));
    results.replaceChildren();
    list.forEach((s, i) => {
      const li = el("li", "result");
      li.id = "r-" + i;
      li.dataset.thumb = s.thumb || "";
      li.setAttribute("role", "row");
      li.setAttribute("aria-selected", "false");
      let art = s.thumb && art0.get(s.thumb);
      if (art && !art.isConnected) art0.delete(s.thumb);
      else { art = el("div", "art"); artNode(art, s); }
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
      text.setAttribute("role", "gridcell");
      const len = el("div", "result-len");
      len.setAttribute("role", "gridcell");
      if (!s.path) len.dataset.key = previewKey(s);
      paintLength(len, s);
      li.append(art, text, len);
      if (!s.path) {
        // Listen before the choice: the right recording, not a live version or a cover
        const b = listenButton(s.title);
        b.dataset.key = previewKey(s);
        b.addEventListener("click", (e) => { e.stopPropagation(); togglePreview(found[i]); });
        b.addEventListener("pointerdown", (e) => e.stopPropagation());
        // The pointer rests on the row: ask YouTube about the song now, so the sound starts at once after the click
        // (after 150 ms: a pointer that only moves over the list must not ask YouTube for every song)
        let rest = 0;
        li.addEventListener("pointerenter", () => { rest = setTimeout(() => warmPreview(found[i]), 150); });
        li.addEventListener("pointerleave", () => clearTimeout(rest));
        b.addEventListener("focus", () => warmPreview(found[i]));
        const cell = el("div");
        cell.setAttribute("role", "gridcell");
        cell.append(b);
        li.appendChild(cell);
      } else {
        li.classList.add("no-listen");
      }
      li.addEventListener("click", () => choose(found[i]));
      li.addEventListener("pointermove", () => setActive(i, false));
      results.appendChild(li);
    });
    results.hidden = list.length === 0;
    // The user stopped typing: the first songs are ready before the pointer comes to them
    clearTimeout(firstTimer);
    firstTimer = setTimeout(() => found.slice(0, 3).filter((s) => !s.path).forEach(warmPreview), 700);
    // The song that plays stays in the list, or it stops
    if (preview.key && !list.some((s) => previewKey(s) === preview.key)) stopPreview();
    paintPreview();
    q.setAttribute("aria-expanded", String(list.length > 0));
    q.removeAttribute("aria-activedescendant");
    const back = focus && [...results.querySelectorAll("button.listen")].find((b) => b.dataset.key === focus);
    if (focus) (back || q).focus();
    if (was) {
      const i = list.findIndex((s) => s.title + "\n" + s.artist === was);
      if (i >= 0) setActive(i, false);
    }
  }

  function paintLength(len, s) {
    len.dataset.length = s.length || "";
    setText(len, s.length || "");
    if (s.length) len.setAttribute("aria-label", "Length " + s.length);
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

  // ---- The quick list: the most-played songs for these letters, from the list in the app (some ms). They show at
  // once; the full search (about 0.5 s) keeps them in place, adds their lengths and puts more songs below them.
  let quickSeq = 0, quickShown = 0, fullFor = "", quickWaits = [];
  async function runQuick(text) {
    const seq = ++quickSeq, stop = new AbortController();
    quickWaits.push(stop);                     // the web view has 6 connections for all requests: 2 for this list
    if (quickWaits.length > 2) quickWaits.shift().abort();
    try {
      const r = await api.quick(text, stop.signal);
      // While the user types fast, the songs for the first letters show too: they are close, and they come now
      const now = q.value.trim();
      if (seq <= quickShown || fullFor === now || !now.startsWith(text) || !r.songs.length) return;
      quickShown = seq;
      showResults(r.songs);
      stale = text !== now;                    // Enter must not pick from the list for the first letters
    } catch { /* only a head start: the full search shows the problem, if there is one */ }
    quickWaits = quickWaits.filter((x) => x !== stop);
  }
  function stopQuick() {
    quickShown = ++quickSeq;                   // the answers that still come are not needed
  }

  // ---- Listen to a result before the choice ------------------------------------------------------------------------
  const player = new Audio();
  player.preload = "auto";
  const preview = { key: null, state: "", seq: 0 };
  // The same song has a new id in each answer: its words and its picture tell that it is the same one
  const previewKey = (s) => [s.title, s.artist, s.thumb].join("\n");
  const NO_PREVIEW = "SongToMIDI cannot play this song. Select the song to convert it.";

  function paintPreview() {
    for (const b of results.querySelectorAll("button.listen")) paintListen(b, b.dataset.key === preview.key ? preview.state : "");
    paintTime();
  }
  function paintTime() {
    for (const len of results.querySelectorAll(".result-len[data-key]")) {
      const mine = len.dataset.key === preview.key && preview.state === "playing";
      const text = mine ? clock(player.currentTime) + (len.dataset.length ? " / " + len.dataset.length : "") : len.dataset.length;
      if (len.textContent !== text) len.textContent = text;
    }
  }

  async function playPreview(s, seq, how) {
    const r = await api.preview(s.id, how);
    if (seq !== preview.seq) return;
    player.src = api.previewSrc(r.id);
    await player.play();
  }
  async function startPreview(s) {
    const seq = ++preview.seq;
    preview.key = previewKey(s);
    preview.state = "loading";
    paintPreview();
    try {
      try { await playPreview(s, seq); }
      catch (e) {
        if (e.name !== "NotSupportedError") throw e;
        await playPreview(s, seq, "whole");                    // this web view cannot play a file that still grows
      }
      if (seq !== preview.seq) return;
      preview.state = "playing";
      paintPreview();
    } catch (e) {
      if (seq !== preview.seq) return;
      stopPreview();
      message("error", e.name === "NotAllowedError" ? "The window did not let SongToMIDI play the sound. Click Listen again." : words(e, NO_PREVIEW));
    }
  }
  const warmed = new Set();
  function warmPreview(s) {
    const key = previewKey(s);
    if (warmed.has(key) || warmed.size > 40) return;
    warmed.add(key);
    api.preview(s.id, "warm").catch(() => warmed.delete(key));
  }
  function togglePreview(s) {
    const on = preview.key === previewKey(s);
    stopPreview();
    if (!on) startPreview(s);
  }
  function stopPreview() {
    preview.seq++;
    preview.key = null;
    preview.state = "";
    if (player.getAttribute("src")) { player.pause(); player.removeAttribute("src"); player.load(); }
    paintPreview();
  }
  player.addEventListener("ended", stopPreview);
  player.addEventListener("timeupdate", paintTime);
  player.addEventListener("error", () => {
    if (preview.state === "playing") { stopPreview(); message("error", NO_PREVIEW); }
  });

  // The quick search first (YouTube Music, about half a second). When nothing matches the words well, the wide search
  // follows at once (all of YouTube and SoundCloud too). There is always a next step: other spellings, a link or a file.
  let pendingSince = 0;
  async function runSearch(text, wide, again) {
    const seq = ++searchSeq;
    if (!again) { pendingSince = 0; warmed.clear(); }
    if (searchAbort) searchAbort.abort();
    searchAbort = new AbortController();
    clearTimeout(slowTimer);
    slowTimer = again ? 0 : setTimeout(() => {
      if (seq !== searchSeq) return;
      message("info", wide ? "Searching YouTube Music, YouTube and SoundCloud…" : "Searching…");
      slowTimer = setTimeout(() => { if (seq === searchSeq) message("info", "The search takes longer than usual. SongToMIDI waits for the answer."); }, 7000);
    }, wide ? 0 : 600);
    if (wide && !again) moreButton("");
    try {
      const r = await api.search(text, wide, searchAbort.signal);
      if (seq !== searchSeq) return;
      clearTimeout(slowTimer);
      fullFor = text;
      const list = r.songs;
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
        const tries = r.suggestions.map((t) => ({ label: "Search for “" + t + "”", run: () => { q.value = t; runSearch(t); q.focus(); } }));
        message("info", "SongToMIDI found no song for “" + text + "”. Check the spelling, or type fewer words.", tries);
        moreButton("");
        return;
      }
      if (r.weak) message("info", "These are the closest results.");
      else { message("", ""); say(amount(list.length, "song") + " found"); }
      moreButton(r.wide ? "" : text);
    } catch (e) {
      if (seq !== searchSeq) return;                     // also a search that was stopped (AbortError)
      clearTimeout(slowTimer);
      fullFor = text;
      showResults([]);
      moreButton("");
      message("error", words(e), { label: "Search again", run: () => runSearch(text, wide) });
    }
  }

  q.addEventListener("input", (e) => {
    clearTimeout(searchTimer);
    fullFor = "";
    // The list on screen is for the old words: Enter must not pick from it unless the user moves to a row.
    stale = true;
    setActive(-1);
    const text = q.value.trim();
    if (!text || looksLikeLink(text) || looksLikePath(text)) {
      searchSeq++;
      stopQuick();
      if (searchAbort) searchAbort.abort();
      clearTimeout(slowTimer);
      showResults([]);
      moreButton("");
      // A pasted link is complete: open it at once
      if (looksLikeLink(text) && ["insertFromPaste", "insertFromDrop"].includes(e.inputType)) { resolveText(text); return; }
      message("info", looksLikeLink(text) ? "Press Enter to open this link." : looksLikePath(text) ? "Press Enter to open this file." : "");
      return;
    }
    // The quick list after each key (one small request), the full search after a short pause in the typing (it asks
    // YouTube Music up to four questions, and fast typing must not queue them for every part of a word).
    runQuick(text);
    searchTimer = setTimeout(() => runSearch(text), 180);
  });

  q.addEventListener("keydown", (e) => {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === "ArrowDown" && found.length) { e.preventDefault(); setActive(Math.min(found.length - 1, active + 1), true); }
    else if (e.key === "ArrowUp" && found.length) { e.preventDefault(); setActive(Math.max(0, active - 1), true); }
    else if (e.key === "Escape") { if (q.value) { e.preventDefault(); q.value = ""; q.dispatchEvent(new Event("input")); } }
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
      if (seq === searchSeq) choose(r.song);
    } catch (e) {
      if (seq === searchSeq) message("error", words(e));
    }
  }

  $("open-file").addEventListener("click", async () => {
    const was = state.song;
    try {
      const r = await api.pickFile();
      if (state.song !== was) return;         // the user chose another song while the file window was open
      if (r.song) choose(r.song);
      else if (r.unsupported) message("info", "This window cannot open a file picker. Drag the audio file into this window.");
    } catch (e) { if (e.code !== "dialog") message("error", words(e)); }           // "dialog": the file window is open already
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
      if (seq === searchSeq) choose(r.song);
    } catch (err) { if (seq === searchSeq) message("error", words(err)); }
  });

  // ---- 2. Quality ---------------------------------------------------------------------------------------------------
  /* Another song (null: none): the search for one ends, and its choices start again. */
  function setSong(song) {
    searchSeq++;                            // the answers that come after this choice are old
    if (searchAbort) searchAbort.abort();
    stopQuick();
    clearTimeout(searchTimer);
    clearTimeout(slowTimer);
    message("", "");
    document.title = "SongToMIDI";
    dropFailedRun();
    state.song = song;
    state.options = null;
    state.choice.quality = null;
  }
  function choose(song) {
    if (state.running) return;              // a late answer (an upload, a link) must not change a running conversion
    setSong(song);
    show("quality");
  }

  /* The Quality view of state.song: also of a song from the history, or after the page was opened again. */
  function fillQuality() {
    const song = state.song;
    artNode($("set-art"), song);
    setText($("set-title"), song.title);
    // Where it comes from only when that is a surprise: a video, SoundCloud or a file
    const from = song.path ? "an audio file" : song.kind === "Video" ? "a video" : song.kind === "SoundCloud" ? "from SoundCloud" : "";
    const line = [song.artist, song.length, from].filter(Boolean).join(", ");
    setText($("set-source"), line.charAt(0).toUpperCase() + line.slice(1));
    renderQuality();
    if (!state.options) loadOptions(song);
  }

  let asking = null;                        // the song whose options are on their way
  async function loadOptions(song) {
    if (asking === song) return;
    asking = song;
    let o;
    try { o = await api.options(song.id); } catch (e) { o = { error: e }; }
    if (asking === song) asking = null;
    if (state.song !== song) return;
    if (o.error && o.error.status === 503) {  // PyTorch is still starting (the first start can take minutes): ask again
      setProblem($("hw-line"), words(o.error));
      setTimeout(() => { if (state.song === song && !state.options) loadOptions(song); }, 3000);
      return;
    }
    state.options = o;
    if (!o.error) {
      if (!o.qualities.some((x) => x.key === state.choice.quality)) state.choice.quality = o.recommended;
    }
    renderQuality();
  }

  function renderQuality() {
    const box = $("quality"), hw = $("hw-line"), o = state.options;
    box.replaceChildren();
    for (const old of hw.parentNode.querySelectorAll(".group-note.extra")) old.remove();
    hw.className = "group-note";
    hw.replaceChildren();
    if (!o) {
      box.appendChild(el("p", "choices-wait", "Checking what this computer can do…"));
      updateMake();
      return;
    }
    if (o.error) {
      hw.className = "group-note caution problem-note";
      const canFix = o.error.code === "hardware" && updateInfo.canInstall;
      hw.append(icon("error"), el("span", null, canFix ? o.error.message : words(o.error)));
      const row = el("div", "buttons extra group-note");
      const again = el("button", "btn secondary", "Check again");
      again.type = "button";
      again.addEventListener("click", async () => {
        const song = state.song;
        state.options = null;
        renderQuality();
        try { await api.hardwareCheck(); } catch { /* the next question shows the problem */ }
        if (state.song === song) loadOptions(song);
      });
      const logBtn = el("button", "btn quiet", "Open the log file");
      logBtn.type = "button";
      logBtn.addEventListener("click", () => api.openLog().catch(() => {}));
      row.append(again, logBtn);
      if (canFix) {
        const fix = el("button", "btn quiet", "Repair SongToMIDI");
        fix.type = "button";
        fix.addEventListener("click", () => repair(false));
        row.append(fix);
      }
      hw.after(row);
      updateMake();
      return;
    }
    // The times are for this song on this computer: a line about them only when they are not
    if (o.length_known === false) hw.textContent = "The length of this file is not known. The times are for a song of " + clock(o.song_seconds) + ".";
    for (const text of [o.length_note, o.hardware.note]) {
      if (!text) continue;
      const note = el("p", "group-note caution extra");
      note.append(icon("alert"), el("span", null, text));
      hw.after(note);
      /* A graphics card that SongToMIDI does not use yet: one click sets it up (the installer finds a PyTorch that
         runs on the card; SongToMIDI closes and opens again). */
      if (text === o.hardware.note && o.hardware.action === "gpu" && updateInfo.canInstall) {
        const use = el("button", "btn secondary", "Use graphics card");     // at the end of the note: no extra row
        use.type = "button";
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
        name.append(el("span", "choice-tag", "Recommended"));
      }
      // "Split instruments into parts" adds the voices model (one-time download) and the time to split the vocals.
      const mb = m.download_mb + (state.splitOn ? m.voices_mb : 0);
      head.append(name, el("span", "choice-time", about(state.splitOn ? m.seconds : m.seconds_one)));
      body.append(head, el("span", "choice-desc", m.blurb + (mb ? " Downloads " + n(mb) + "\u00a0MB one time." : "")));
      label.append(input, body);
      box.appendChild(label);
    }
    updateMake();
  }

  function updateMake() {
    const o = state.options;
    $("make").disabled = !(o && o.qualities && o.qualities.some((x) => x.key === state.choice.quality));
    $("make-note").replaceChildren();
    markOver();
  }
  /* The button row at the bottom of a view has an edge only while the page is under it. */
  function markOver() {
    const row = views[state.view].querySelector(".action-bar");
    if (row) row.toggleAttribute("data-over", row.previousElementSibling.getBoundingClientRect().bottom > row.getBoundingClientRect().top + 1);
  }
  window.addEventListener("scroll", markOver, { passive: true });
  window.addEventListener("resize", markOver);
  for (const v of [views.quality, views.yamaha]) new ResizeObserver(markOver).observe(v);

  const scoreOn = $("score-on");
  /* "Show score sheet" applies at once (COMP-28): a song that is done shows or hides its score now. */
  scoreOn.addEventListener("change", async () => {
    state.scoreOn = scoreOn.checked;
    await savePrefs();
    if (!(await refreshDone())) return;
    renderScore();
    // The sheet is below the tracks: bring it into view, also behind the open drawer, so the change is seen at once.
    if (!$("score").hidden && state.view === "done") goToScore(false);
  });

  const splitOn = $("split-on");
  /* "Split instruments into parts" applies at once (COMP-28): the Quality view shows the new times and downloads, and a
     conversion that runs now uses it in the steps that did not start yet. */
  splitOn.addEventListener("change", async () => {
    state.splitOn = splitOn.checked;
    if (state.options) renderQuality();
    await savePrefs();
  });

  /* New data of the run: the sounds and the notes. The server sends each part of it one time. */
  function takeData(snap) {
    document.title = snap.title;
    for (const [k, v] of Object.entries(snap.data)) { if (!keepLive(k, v)) state.data[k] = v; state.have.add(k); }
  }

  /* After a change of the result (score sheet on or off, its parts, the style): get it again, because a file on the disk can be old
     now. -> true when the result view, on the screen or not, has the new result. */
  async function refreshDone() {
    const run = state.run;
    if (!run || run.status !== "finished") return false;
    let snap;
    try { snap = await api.run(Array.from(state.have)); } catch { return false; }
    if (snap.status !== "finished" || state.run !== run) return false;
    takeData(snap);
    state.run = snap;
    renderSave();
    if (state.lyrics && state.lyrics.key !== lyricsKey()) showLyrics();         // another key on the style page
    return true;
  }

  /* The sheet is below the tracks, out of view at 1280 x 720: "Show lyrics" and the switch bring it into view.
     renderScore draws in the next frame; scroll in the frame after it, when the page has the height of the sheet. */
  function goToScore(focus) {
    requestAnimationFrame(() => requestAnimationFrame(() => {
      $("score").scrollIntoView({ block: "start", behavior: root.dataset.motionEffective === "full" ? "smooth" : "auto" });
      if (focus) $("score-h").focus({ preventScroll: true });
    }));
  }

  $("make").addEventListener("click", () => start());

  let startTimer = 0;
  async function start() {
    clearTimeout(startTimer);
    const make = $("make");
    make.disabled = true;
    const song = state.song;
    try {
      await api.start({ song: song.id, quality: state.choice.quality, split: state.splitOn });
    } catch (e) {
      make.disabled = false;
      if (e.code === "running") { follow(NEW_RUN); return; }     // it runs already (a second click): show it
      if (e.code === "downloader") {                        // the downloader update takes about a minute: wait for it
        startProblem({ message: "Updating the YouTube downloader…", hint: "The conversion starts by itself when that is finished." });
        startTimer = setTimeout(start, 5000);
        return;
      }
      startProblem(e);
      return;
    }
    if (state.song !== song) setSong(song);                 // the user chose another song before the answer: this one is converted
    state.styleOpen = false;
    yamaha.forget();
    follow(NEW_RUN);
  }
  /* A problem with the start: next to "Convert song", or in the problem area after "Try again". */
  function startProblem(e) {
    if (state.view === "making") {
      showProblem(e, null);
      return;
    }
    setProblem($("make-note"), words(e));
  }

  // ---- 3. Making ------------------------------------------------------------------------------------------------------
  let pollTimer = 0, lastEtaPaint = 0;
  const NEW_RUN = { status: "running", steps: [], stems: [] };         // until the first answer of /api/run

  /* Show a conversion of state.song and follow it: a new one, or one that runs already. */
  function follow(run, opts) {
    state.run = run;
    state.running = true;
    state.options = null;                     // the models that it downloads are there the next time
    renderUpdate();
    state.have = new Set();
    state.data = {};
    state.stemsShown = false;
    state.openedAt = -PARTS_SEEN;
    state.live = {};
    state.drafts = {};
    $("coming").hidden = true;
    $("lanes").replaceChildren();
    $("rail").replaceChildren();
    setText($("now-title"), "Starting…");
    $("now-phase").replaceChildren();
    $("now-phase").dataset.v = "";
    setText($("now-ready"), "");
    setText($("now-note-wait"), "");
    $("problem").hidden = true;
    $("run-tracks").hidden = false;
    $("now").hidden = false;
    $("run-actions").hidden = false;
    $("stop").disabled = false;
    $("stop").removeAttribute("aria-busy");
    artNode($("run-art"), state.song);
    setText($("run-title"), state.song.title);
    setText($("run-artist"), state.song.artist);
    lastEtaPaint = 0;
    show("making", opts);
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
        state.running = false;
        showProblem({ message: e.message, hint: e.hint || "The log file has the details." }, null);
        return;
      }
      if (pollFails >= 3) setText($("now-note-wait"), "SongToMIDI does not answer at the moment. The window waits for it.");
      pollTimer = setTimeout(poll, e.gone ? POLL_BACKOFF[pollFails - 1] : 1000);
      return;
    }
    takeData(snap);
    if (!state.choice.quality) state.choice.quality = snap.job.quality;       // the page was opened again during the run
    state.run = snap;
    renderRun(snap);
    if (snap.status === "running" || snap.status === "stopping") pollTimer = setTimeout(poll, 250);
    else {
      /* The tracks of the file come less than 0.3 s before the end. When a lane opened into other tracks, keep them in
         view for a moment, so that the user sees which track each part comes from. */
      const hold = snap.status === "finished" && state.view === "making" && !document.hidden && ms("--dur-view-enter") ? state.openedAt + PARTS_SEEN - performance.now() : 0;
      if (hold > 0) { $("stop").disabled = true; pollTimer = setTimeout(() => finishRun(snap), hold); }
      else finishRun(snap);
    }
  }
  const PARTS_SEEN = 700;

  function finishRun(snap) {
    state.running = false;
    for (const d of [stopDialog, closeAsk]) closeModal(d);           // these questions are not needed any more
    renderUpdate();
    if (snap.status === "finished") { renderDone(snap); show("done"); say("Converted"); }
    else if (snap.status === "stopped") { state.run = null; show("quality"); }
    else showProblem(snap.error, snap);
    if (past.open) api.history().then(renderPast, () => {});         // its songs can be opened again, and the new one is there
  }

  function renderRun(snap) {
    renderRail(snap);
    // Between two steps, the next one is about to start: its words, not the words of the finished step
    const step = snap.steps.find((s) => s.status === "active") || snap.steps.find((s) => s.status === "failed") ||
      (snap.steps[0].status === "done" && nextStep(snap));
    if (step && snap.status !== "failed") {
      const phase = $("now-phase");
      const [text, detail, slow] = nowWords(step, snap), rest = [trackName(detail), slow ? SLOW : ""].filter(Boolean).join(". ");
      if (phase.dataset.v !== text + "|" + rest) {
        phase.dataset.v = text + "|" + rest;
        phase.replaceChildren(text);
        if (rest) phase.append(". ", el("span", "detail", rest));
      }
    }
    // The time left changes at most once a second (MOT-13).
    const now = performance.now();
    if (now - lastEtaPaint > 1000 && !(step && step.status === "waiting")) {
      lastEtaPaint = now;
      // the note writer cannot stop in the middle of a track: say so, so a long wait does not look like a fault
      const heading = (title, ready) => { setText($("now-title"), title); setText($("now-ready"), ready); };
      if (snap.status === "stopping") heading(step && step.key === "notes" ? "Stopping when this track is done…" : "Stopping…", "");
      else if (snap.remaining !== null && snap.remaining !== undefined) heading(etaText(snap.remaining), readyText(snap.remaining));
      else if (!$("now-ready").textContent) heading(step ? step.doing : "Starting…", "");       // no time yet; later, the last one stays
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
    renderLanes(snap);
  }

  function etaText(sec) {
    const left = about(Math.round(sec / 60) * 60);
    return sec < 60 ? "Less than 1\u00a0min left" : left.charAt(0).toUpperCase() + left.slice(1) + " left";
  }

  /* The time of day when the file is ready. It stays until the end, also in the last minute: a time that goes away looks like a fault
     (owner, 2026-12-28). */
  let readyAt = 0;
  function readyText(sec) {
    const round = sec > 900 ? 300000 : 60000, at = Date.now() + sec * 1000;
    if (Math.abs(at - readyAt) > round * 0.8) readyAt = Math.ceil(at / round) * round;       // no jumps to and fro
    return "Ready at about " + new Date(readyAt).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  }

  /* What happens now. The key comes from the engine (Step.now). */
  const NOW = {
    file: "Reading your audio file", ready: "Getting the audio ready",
    writer: "Getting the note writer, one time only", model: "Getting the instrument separator, one time only",
    "voices-model": "Getting the voice separator, one time only",
    check: "Checking the graphics part of this Mac, one time only",
    load: "Loading the instrument separator", "load-voices": "Loading the voice separator", "load-writer": "Loading the note writer",
    listen: "Separating the instruments", measure: "Measuring each instrument", tracks: "Finishing the instrument tracks",
    sides: "Splitting the left and the right guitar", voices: "Splitting the lead and backing vocals", combine: "Removing notes that leaked between the tracks",
    tunes: "Splitting melody and chords, and removing leaks", sounds: "Finding the nearest sounds",
    beats: "Finding the tempo and the beats", sections: "Finding the chords and the sections", save: "Getting the files ready to save",
  };
  const WRITE = ["Finding the notes", "Checking the notes", "Sorting the notes", "Finding the drum hits"];
  const SLOW = "The graphics card is full or does not answer, so the processor does this work. It is slower.";
  /* -> [the work, how far it is, true when it is slower than usual] */
  function nowWords(step, snap) {
    const now = step.now || {}, secs = snap.song_seconds, slow = !!now.slow;
    if (now.key === "write") {
      const stage = Math.max(0, Math.min(3, now.stage || 0));
      const whose = now.stems[0] === "song" || stage === 3 ? "" : ": " + now.stems.map((k) => STEMS[k] || k).join(", ") + (now.group ? ", " + now.group + " part" : "");
      return [WRITE[stage] + whose, "", slow];
    }
    const detail = now.key === "listen" ? (now.at !== null && secs ? clock(now.at * secs) + " of " + clock(secs) : "") : step.detail;
    return [now.key === "listen" && now.pass > 1 ? "Listening a second time" : NOW[now.key] || step.phase || step.doing, detail, slow];
  }
  const nextStep = (snap) => snap.steps.find((s) => s.status === "waiting" && !(s.key === "split" && state.choice.quality === "none"));

  const ownFile = () => !!(state.song && state.song.path);
  const stepTitle = (s) => (s.key === "download" && ownFile() ? "Open" : s.title);

  /* The steps as one progress bar in parts: a full part is done, the part that fills is the step that runs now. */
  function renderRail(snap) {
    const rail = $("rail");
    // "Do not separate" has no Separate step
    const steps = snap.steps.filter((s) => s.key !== "find" && s.status !== "skipped" && !(s.key === "split" && state.choice.quality === "none"));
    if (rail.children.length !== steps.length) {
      rail.replaceChildren();
      for (const s of steps) {
        const li = el("li");
        li.dataset.step = s.key;
        const track = el("span", "rail-bar"), word = el("span", "rail-word");
        track.append(el("i"));
        track.setAttribute("aria-hidden", "true");
        word.append(icon("check", "i-ok"), icon("close", "i-bad"), icon("busy", "i-now"), el("span", null, stepTitle(s)));
        li.append(track, word, el("span", "vh"));
        rail.appendChild(li);
      }
    }
    steps.forEach((s, i) => {
      const li = rail.children[i], fraction = s.fraction || 0, now = s.status === "active";
      li.dataset.state = s.status;
      li.querySelector("i").style.transform = "scaleX(" + (s.status === "done" ? 1 : now || s.status === "failed" ? fraction : 0) + ")";
      setText(li.lastChild, now ? "now, " + Math.min(99, Math.floor(fraction * 100)) + " percent" : { done: "done", failed: "failed" }[s.status] || "");
      if (now) li.setAttribute("aria-current", "step"); else li.removeAttribute("aria-current");
    });
  }

  function showProblem(error, snap) {
    $("now").hidden = true;
    $("run-actions").hidden = true;
    $("problem").hidden = false;
    $("run-tracks").hidden = !state.data["env:song"];       // no audio yet: an empty lane is a dead end
    setText($("problem-title"), error.message);
    setText($("problem-hint"), error.hint);
    setText($("problem-note"), "");
    setText($("now-note-wait"), "");
    $("now-note").hidden = true;
    $("now-note").dataset.v = "";
    $("open-log").hidden = !snap;
    const broken = /repair|do not load|cannot load|installer/i.test(words(error));
    $("problem-repair").hidden = !(broken && updateInfo.canInstall);
    updateSteps();
    $("retry").focus();
  }
  $("problem-repair").addEventListener("click", () => repair(false));
  $("retry").addEventListener("click", () => { if (!state.running) start(); });
  $("open-log").addEventListener("click", () => api.openLog().then((r) => setText($("problem-note"), (r && r.note) || ""), (e) => setProblem($("problem-note"), words(e))));

  // ---- Dialogs and drawers --------------------------------------------------------------------------------------------
  const modalTimers = new WeakMap();
  function openModal(d, focus) {
    clearTimeout(modalTimers.get(d));             // a close that is still running ends now
    if (d.classList.contains("leaving")) { d.classList.remove("leaving"); if (d.open) d.close(); }
    if (d.open) return;
    d.classList.add("entering");
    d.showModal();
    screenChanged();
    d.getBoundingClientRect();
    d.classList.remove("entering");
    focus.focus();
  }
  /* then: what gets the focus, when it is not the control that opened the dialog */
  function closeModal(d, then) {
    if (!d.open) return;
    clearTimeout(modalTimers.get(d));
    d.classList.add("leaving");
    modalTimers.set(d, setTimeout(() => { d.close(); d.classList.remove("leaving"); if (then) then.focus({ preventScroll: true }); }, Math.max(ms("--dur-modal-exit"), ms("--dur-scrim-exit"))));
  }
  /* A dialog or drawer closes with its button and with Escape, and a drawer also with a click on the dimmed page next to it
     (the drawer itself fills the whole dialog box). */
  function closesWith(d, button, close) {
    button.addEventListener("click", close);
    d.addEventListener("cancel", (e) => { e.preventDefault(); close(); });
    if (d.classList.contains("drawer")) d.addEventListener("click", (e) => { if (e.target === d) close(); });
    d.addEventListener("wheel", (e) => { if (e.target === d) e.preventDefault(); }, { passive: false });          // the page behind stays where it is
  }
  /* Tab and Shift+Tab stay in the open dialog or drawer (COMP-09): the browser lets the focus leave a modal dialog. */
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Tab") return;
    const top = [...document.querySelectorAll("dialog[open]")].pop();
    if (!top) return;
    const items = [...top.querySelectorAll("button, input, select, textarea, a[href], [tabindex]:not([tabindex='-1'])")]
      .filter((x) => !x.disabled && x.getClientRects().length && (x.type !== "radio" || x.checked));
    if (!items.length) return;
    const first = items[0], last = items[items.length - 1], at = document.activeElement;
    const lost = !top.contains(at) || !items.includes(at);
    if (e.shiftKey && (at === first || lost)) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && (at === last || (lost && !top.contains(at)))) { e.preventDefault(); first.focus(); }
  });

  // Stop, with one question: the work done cannot come back (STATE-07).
  const stopDialog = $("stop-dialog");
  $("stop").addEventListener("click", () => { if (state.running) openModal(stopDialog, $("stop-cancel")); });
  closesWith(stopDialog, $("stop-cancel"), () => { closeModal(stopDialog); $("stop").focus(); });
  $("stop-confirm").addEventListener("click", async () => {
    closeModal(stopDialog);
    const b = $("stop");
    b.disabled = true;
    b.setAttribute("aria-busy", "true");
    try { await api.stop(); } catch (e) { b.disabled = false; b.removeAttribute("aria-busy"); setProblem($("now-note-wait"), words(e)); }
  });

  // ---- Lanes: the song, its instruments, their notes ------------------------------------------------------------------
  /* One item for each lane under the song. A track that is split has a lane for each part ("Vocals · lead"). When the
     tracks of the file are known, the lanes are these tracks: the Saved view then shows the same list. */
  function laneItems(snap) {
    if ((snap.tracks || []).length && !snap.tracks.some((t) => t.stem === "song"))
      return snap.tracks.map((t, i) => ({ key: "final-" + i, stem: t.stem, title: trackName(t.name), status: "done", notes: t.notes }));
    const list = [];
    for (const s of snap.stems || []) {
      const title = STEMS[s.key] || s.title;
      if (s.key === "song") continue;
      if (!(s.parts || []).length) list.push(Object.assign({}, s, { stem: s.key, group: "", title }));
      else for (const p of s.parts) list.push({ key: s.key + "/" + p.name, stem: s.key, group: p.name, title: title + ", " + p.name, status: p.status, notes: p.notes, found: p.found });
    }
    return list;
  }

  function countLanes(box, count) {
    box.style.setProperty("--n", count);
    box.toggleAttribute("data-many", count > 7);
  }

  function renderLanes(snap) {
    const box = $("lanes");
    const showStems = (snap.stems || []).some((s) => s.key !== "song" && (state.data["env:" + s.key] || state.live[s.key]));
    renderComing(snap, showStems);
    const lanes = [{ key: "song", stem: "song", title: STEMS.song }].concat(showStems ? laneItems(snap) : []);
    const songStem = (snap.stems || []).find((s) => s.key === "song");
    const newOnes = [];
    const solo = box.hasAttribute("data-solo") && box.querySelector(".lane-plot");
    const was = solo ? solo.getBoundingClientRect() : null;
    box.toggleAttribute("data-solo", lanes.length === 1);
    countLanes(box, lanes.length);
    const old = new Map(Array.from(box.children, (lane) => [lane.dataset.stem, lane]));
    const changed = state.stemsShown && lanes.some((item) => !old.has(item.key));
    // Where each track was, before its lane opens into parts
    const places = changed ? Array.from(old.values(), (lane) => ({ tone: lane.dataset.tone, name: lane.querySelector(".lane-name").textContent, top: lane.getBoundingClientRect().top, size: sizes.get(lane.querySelector(".lane-plot")) })) : [];
    for (const item of lanes) {
      let lane = old.get(item.key);
      old.delete(item.key);
      if (!lane) {
        lane = makeLane(item.key, item.title, item.stem);
        box.appendChild(lane);
        if (item.key !== "song") newOnes.push(lane);
        const from = places.find((p) => p.tone === item.stem);
        if (from && from.size) sizes.set(lane.querySelector(".lane-plot"), from.size);      // drawn at once, no empty frame
      } else if (changed) box.appendChild(lane);              // the order of the list
      updateLane(lane, item, item.key === "song" ? songStem : item, snap);
    }
    for (const lane of old.values()) lane.remove();
    if (!newOnes.length) return;
    const names = places.map((p) => p.name);
    if (changed && lanes.some((item) => !names.includes(item.title))) state.openedAt = performance.now();
    if (!state.stemsShown) { state.stemsShown = true; signature(box, newOnes, was); }
    else openParts(box, places);
  }

  /* A track opens into its parts: each lane moves from the place of its track to its own place, like a view change. */
  function openParts(box, places) {
    const duration = ms("--dur-view-enter"), full = root.dataset.motionEffective === "full";
    if (!duration || state.view !== "making") return;
    const count = {};
    for (const lane of box.children) {
      const tone = lane.dataset.tone, list = places.filter((p) => p.tone === tone);
      const nth = count[tone] = (count[tone] || 0) + 1, from = list[Math.min(nth, list.length) - 1];
      if (!from) continue;
      const dy = from.top - lane.getBoundingClientRect().top, extra = nth > list.length;       // a lane that was not there
      if (full && (dy || extra)) lane.animate([{ transform: "translateY(" + dy + "px)", opacity: extra ? 0 : 1 }, { transform: "none", opacity: 1 }], { duration, easing: cssValue("--ease-out") });
      else if (extra) lane.animate([{ opacity: 0 }, { opacity: 1 }], { duration });
    }
  }

  /* Before the song opens into its tracks: which tracks come. */
  function renderComing(snap, shown) {
    const ul = $("coming"), split = snap.steps.find((s) => s.key === "split");
    const list = shown || !split || split.status !== "active" ? [] : (snap.stems || []).filter((s) => s.key !== "song");
    ul.hidden = !list.length;
    if (ul.children.length === list.length) return;
    ul.replaceChildren(...list.map((s) => {
      const li = el("li");
      li.append(swatch(s.key), STEMS[s.key] || s.title);
      return li;
    }));
  }

  /* key: which data the lane draws ("vocals", "vocals/lead", "final-0"); stem: the track it comes from, for the colour. */
  function makeLane(key, title, stem) {
    const lane = el("div", "lane");
    lane.dataset.stem = key;
    lane.dataset.tone = stem;
    const name = el("div", "lane-name");
    name.append(swatch(stem), el("span", null, title));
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

  function updateLane(lane, item, stem, snap) {
    const key = item.key;
    const value = lane.querySelector(".lane-value");
    const step = snap.steps.find((s) => s.status === "active" || s.status === "failed");
    const now = (step && step.status === "active" && step.now) || {};
    /* The value column has results only: the notes found, or why there are none. The words for the work are for screen
       readers; the picture shows it (drawPicture). */
    let st = "wave", text = "", work = "", mode = "still", at = null;
    const mine = now.stems ? now.stems.includes(item.stem) && (!now.group || now.group === item.group) : now.stem === item.stem && (now.group || "") === (item.group || "");
    if (stem && stem.skipped_reason) {
      st = "quiet";
      text = /almost silent/i.test(stem.skipped_reason) ? "Silent" : "Not readable";
    } else if (stem && stem.status === "done") {
      // The line reaches the end before the notes take the place of the sound, also when a graphics card did this work between two looks of the window
      const p = picture(lane);
      if (lane.dataset.state === "wave" && p.mode !== "write" && root.dataset.motionEffective === "full") Object.assign(p, { mode: "write", shown: 0, to: null });
      st = p.mode === "write" && p.shown !== null && p.shown < 1 ? "wave" : "notes";
      text = amount(stem.notes, "note");
    } else if (now.key === "write" && mine) {
      work = "Writing notes";
      mode = "write";
      at = now.at === undefined ? 0 : now.at;
      text = stem && stem.found ? amount(stem.found, "note") : "";
    } else if (now.key === "listen") { work = "Listening"; mode = key === "song" ? "read" : "fill"; at = now.at; }
    else if ((now.key === "voices" || now.key === "sides") && mine) { work = "Splitting"; mode = "read"; at = now.at; }
    else if (key === "song" && !state.data["env:song"]) { mode = "get"; at = now.key === "song" ? now.at || 0 : null; }
    else if (stem && stem.status === "waiting") {
      work = "Waiting";
    }
    if (lane.dataset.state !== st) lane.dataset.state = st;
    if (value.dataset.v !== text + "|" + work) {
      value.dataset.v = text + "|" + work;
      value.replaceChildren(text);
      if (work) value.append(el("span", "vh", " " + work));
    }
    aim(lane, mode, at);
    drawLane(lane);
  }

  // ---- The live pictures: what the running step finds, as it finds it -------------------------------------------------
  /* Everything that moves here is a result that just arrived (STATE-06, MOT-01): the line goes to the place that the
     work reached, a bar grows when its sound is measured, a note shows when it is found. New marks are darker for a
     moment and then take the colour of their track. When nothing arrives, nothing moves, and no frame is drawn. */
  const GROW = 420, FRESH = 1100, FRAME = 32;
  const RANGE = { song: [30, 90], vocals: [50, 76], drums: [36, 51], bass: [28, 52], guitar: [40, 76], piano: [40, 84], other: [40, 84] };

  function keepLive(key, value) {
    if (key.startsWith("live:")) {
      for (const [stem, list] of Object.entries(value.v)) {
        const all = state.live[stem] = state.live[stem] || [];
        list.forEach((v, i) => { all[value.at + i] = v; });
      }
      return true;
    }
    if (key.startsWith("draft:")) {
      const stem = key.split(":")[1], all = state.drafts[stem] = state.drafts[stem] || [];
      for (const v of value) all.push(v);
      return true;
    }
    return false;
  }

  const pictures = new WeakMap();
  function picture(lane) {
    let p = pictures.get(lane);
    if (!p) pictures.set(lane, p = { mode: "still", shown: null, from: 0, to: null, start: 0, time: 0, sample: 0, bars: [], notes: [] });
    return p;
  }

  /* The line of a lane goes to `at` (0 to 1; null: no line). It takes about as long as the last piece of work took, so
     it moves evenly; it never goes past the work that is done. */
  function aim(lane, mode, at) {
    const p = picture(lane), now = performance.now(), full = root.dataset.motionEffective === "full";
    const moving = p.shown !== null && p.shown < 1 && p.mode !== "get" && p.mode !== "still";
    if (at === null || at === undefined) {
      if (moving && full && (mode === "still" || mode === p.mode)) {        // the work on this lane is over: go to the end
        if (p.to !== 1) Object.assign(p, { from: p.shown, to: 1, start: now, time: 800 - 400 * p.shown });
        return;
      }
      if (mode !== p.mode || p.shown === null || p.shown >= 1) Object.assign(p, { mode, shown: null, to: null });
      return;
    }
    if (mode !== p.mode || p.shown === null || at < p.to - 0.02) {           // new work, or the next pass
      // The notes of a track start at its left edge, also when a graphics card did the first part before the window looked
      Object.assign(p, { mode, shown: full && (at < 0.2 || mode === "write") ? 0 : at, to: null, sample: now - 300 });
    }
    if (at === p.to) return;
    const time = full ? Math.max(250, Math.min(2500, (now - p.sample) * 0.9)) : 0;
    Object.assign(p, { from: p.shown, to: at, start: now, time, sample: now });
  }

  function advance(p, now) {
    if (p.to === null || p.shown === null) return false;
    const k = p.time ? Math.min(1, (now - p.start) / p.time) : 1;
    p.shown = p.from + (p.to - p.from) * k;
    return k < 1;
  }

  let frame = 0, lastFrame = 0;
  function animate(now) {
    frame = 0;
    if (now - lastFrame < FRAME) { frame = requestAnimationFrame(animate); return; }     // about 30 pictures a second
    lastFrame = now;
    for (const lane of document.querySelectorAll('#lanes .lane[data-moving]')) drawLane(lane, true);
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
    try { ro.observe(plot, { box: "device-pixel-content-box" }); } catch { ro.observe(plot); }
  }

  function drawLane(lane, force) {
    const key = lane.dataset.stem, stem = lane.dataset.tone;
    const size = sizes.get(lane.querySelector(".lane-plot"));
    if (!size || !size[0]) return;
    if (key.startsWith("final-")) { drawFinalLane(lane, size, force); return; }
    const [w, h] = size, p = picture(lane), now = performance.now();
    const env = state.data["env:" + key] || state.live[key], draft = state.drafts[key];
    const roll = state.data["roll:" + key];
    const sig = [w, h, env ? env.length + (state.data["env:" + key] ? "e" : "l") : "", draft ? draft.length : "", !!roll, p.mode, p.to, root.dataset.scheme].join("|");
    if (!force && lane.dataset.drawn === sig) return;
    lane.dataset.drawn = sig;
    const tone = colour(toneOf(stem));
    const wave = lane.querySelector(".wave"), rc = lane.querySelector(".roll");
    for (const c of [wave, rc]) { if (c.width !== w || c.height !== h) { c.width = w; c.height = h; } }
    const seconds = state.run ? state.run.song_seconds : 0;
    let moving = advance(p, now);
    moving = drawPicture(wave, p, env, p.mode === "write" || roll ? draft : null, tone, stem, seconds, now) || moving;
    if (roll) drawRoll(rc, roll, tone, seconds, noteRange(stem, roll));
    lane.toggleAttribute("data-moving", moving);
    if (moving && !frame) frame = requestAnimationFrame(animate);
  }

  /* A track of the finished file: its colour and its notes come from the track, not from a stem. */
  function drawFinalLane(lane, [w, h], force) {
    if (!state.run) return;
    const roll = state.data["final:" + lane.dataset.stem.slice(6)];
    const sig = [w, h, root.dataset.scheme, !!roll].join("|");
    if (!force && lane.dataset.drawn === sig) return;
    lane.dataset.drawn = sig;
    const c = lane.querySelector(".roll");
    if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
    if (roll) drawRoll(c, roll, colour(toneOf(lane.dataset.tone)), state.run.song_seconds);
  }

  function noteRange(key, ...rolls) {
    let [lo, hi] = RANGE[key] || [36, 88];
    for (const r of rolls) for (let i = 2; r && i < r.length; i += 3) { if (r[i] < lo) lo = r[i]; if (r[i] > hi) hi = r[i]; }
    return [lo, hi];
  }

  /* One lane: its sound as bars, and the notes found in it so far. p.mode:
     get: the song arrives (a line that gets longer);   still: the sound of the track;
     fill: the track gets its sound, up to the line;    read: the line goes through the sound;
     write: behind the line, the sound gives way to its notes. -> true while something still moves */
  function drawPicture(c, p, env, draft, tone, key, seconds, now) {
    const g = c.getContext("2d");
    g.clearRect(0, 0, c.width, c.height);
    const dpr = devicePixelRatio || 1, full = root.dataset.motionEffective === "full";
    const step = Math.max(2, Math.round(3 * dpr)), barW = Math.max(1, step - Math.round(dpr));
    const cols = Math.floor(c.width / step), mid = c.height / 2, amp = c.height / 2 - 4 * dpr;
    const muted = colour("--line-strong"), text = colour("--text");
    const line = p.shown === null ? (p.mode === "write" ? 1 : null) : p.shown;
    const count = env ? (state.data["env:song"] || env).length : 0;
    let moving = false;
    const paint = (i, half, fill, alpha) => {
      g.globalAlpha = alpha;
      g.fillStyle = fill;
      g.fillRect(i * step, Math.round(mid - half), barW, Math.max(1, Math.round(half * 2)));
    };
    for (let i = 0; i < cols; i++) {
      const at = i / cols, behind = line !== null && at <= line;
      let v = null;
      if (count) {
        const a = Math.floor(at * count), b = Math.max(a + 1, Math.floor(((i + 1) / cols) * count));
        for (let j = a; j < b; j++) if (env[j] !== undefined) v = Math.max(v || 0, env[j]);
      }
      if (v === null || (p.mode === "fill" && !behind && p.bars[i] === undefined)) {       // no sound yet: a quiet line
        paint(i, p.mode === "get" && behind ? 3 * dpr : dpr * 0.5, p.mode === "get" && behind ? tone : muted, 1);
        continue;
      }
      // A bar grows when its sound shows for the first time. The first picture of the song grows from the left.
      if (p.bars[i] === undefined) p.bars[i] = !full ? -1e6 : p.mode === "fill" ? now : key === "song" ? now + at * 500 : -1e6;
      const age = now - p.bars[i], grown = 1 - Math.pow(1 - Math.max(0, Math.min(1, age / GROW)), 3);
      const half = Math.max(dpr * 0.5, v * amp * grown);
      const alpha = p.mode === "write" ? (behind ? 0.18 : 1) : p.mode === "fill" && !behind ? 0.4 : 1;
      paint(i, half, p.mode === "read" && line !== null && !behind ? muted : tone, alpha);
      if (age < FRESH) {
        moving = true;
        if (p.mode === "fill") paint(i, half, text, 0.55 * (1 - Math.max(0, age) / FRESH));
      }
    }
    if (draft && seconds) {
      const [lo, hi] = noteRange(key, draft), pad = 4 * dpr;
      const rowH = (c.height - 2 * pad) / (hi - lo + 1), blockH = Math.max(1.5 * dpr, Math.min(4 * dpr, rowH));
      for (let i = 0, k = 0; i < draft.length; i += 3, k++) {
        const at = draft[i] / seconds;
        if (p.notes[k] === undefined) {
          if (line !== null && at > line) continue;
          p.notes[k] = full ? now : -1e6;
        }
        const age = now - p.notes[k], grown = Math.min(1, age / GROW);
        const x = at * c.width, w = Math.max(2 * dpr, (draft[i + 1] / seconds - at) * c.width * grown);
        const y = c.height - pad - (draft[i + 2] - lo + 0.5) * rowH - blockH / 2;
        g.globalAlpha = 1;
        g.fillStyle = tone;
        g.fillRect(x, y, w, blockH);
        if (age < FRESH) {
          moving = true;
          g.globalAlpha = 1 - age / FRESH;
          g.fillStyle = text;
          g.fillRect(x, y, w, blockH);
        }
      }
    }
    g.globalAlpha = 1;
    if (p.shown && p.shown < 1 && p.mode !== "get" && p.mode !== "still") {
      g.fillStyle = text;
      g.fillRect(Math.round(p.shown * c.width), 0, Math.max(1, Math.round(1.5 * dpr)), c.height);
    }
    return moving;
  }

  /* roll: flat array [onset, offset, pitch, ...] in seconds and MIDI note numbers. */
  function drawRoll(c, roll, tone, seconds, range) {
    const g = c.getContext("2d");
    g.clearRect(0, 0, c.width, c.height);
    if (!roll.length || !seconds) return;
    let lo = 127, hi = 0;
    for (let i = 2; i < roll.length; i += 3) { lo = Math.min(lo, roll[i]); hi = Math.max(hi, roll[i]); }
    if (range) [lo, hi] = range;                       // the same rows as the first draft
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
    yamaha.draw();
  }

  /* The signature moment (DESIGN.md section 5): the song lane opens into its instrument lanes. */
  function signature(box, lanes, was) {
    const songLane = box.querySelector('.lane[data-stem="song"]');
    if (!songLane || state.view !== "making") return;
    const full = !state.signatureThisSession && state.signaturePlays < 10 && root.dataset.motionEffective === "full";
    const dur = full ? ms("--dur-signature") : Math.min(150, ms("--dur-signature"));
    if (!dur) return;
    const from = songLane.getBoundingClientRect().top;
    const easing = full ? cssValue("--ease-signature") : "linear";
    if (full && was) {          // the tall picture of the whole song closes to the height of one lane
      const plot = songLane.querySelector(".lane-plot"), to = plot.getBoundingClientRect();
      plot.animate([{ transformOrigin: "right top", transform: "scale(" + was.width / to.width + ", " + was.height / to.height + ")" },
        { transformOrigin: "right top", transform: "none" }], { duration: dur, easing });
      songLane.querySelector(".lane-name").animate([{ opacity: 0 }, { opacity: 0, offset: 0.5 }, { opacity: 1 }], { duration: dur });
    }
    lanes.forEach((lane, i) => {
      const dy = from - lane.getBoundingClientRect().top;
      const frames = full ? [{ transform: "translateY(" + dy + "px)", opacity: 0 }, { transform: "none", opacity: 1 }] : [{ opacity: 0 }, { opacity: 1 }];
      lane.animate(frames, { duration: dur, delay: full ? i * ms("--stagger-signature") : 0, easing, fill: "backwards" });
    });
    if (full) { state.signatureThisSession = true; state.signaturePlays++; savePrefs(); }
  }

  // ---- 3b. The result ---------------------------------------------------------------------------------------------------
  function renderDone(snap) {
    const f = snap.final;
    state.lyrics = null;
    artNode($("done-art"), state.song);
    setText($("done-h"), state.song.title);
    setText($("done-artist"), state.song.artist);
    setText($("done-music"), f.music);      // for a music program that does not read it from the file
    setText($("done-note"), f.note);
    setText($("save-note"), "");
    const box = $("final-lanes");
    box.replaceChildren();
    f.tracks.forEach((t, i) => {
      const lane = makeLane("final-" + i, trackName(t.name), t.stem);
      lane.dataset.state = "notes";
      const value = lane.querySelector(".lane-value");
      setText(value, amount(t.notes, "note"));
      box.appendChild(lane);
    });
    countLanes(box, Math.max(1, f.tracks.length));
    const removed = f.removed;
    $("removed").hidden = !removed.length;
    $("removed").open = false;
    // Whole parts (leaks, ringing drums) and single notes (heard from another track, ghost notes): count the notes. The
    // notes of a part that moved into another track are in the file.
    const out = removed.reduce((a, r) => a + (r.moved ? 0 : r.notes), 0);
    setText($("removed-summary"), out ? "Left out: " + amount(out, "note") : "Notes in another track");
    const ul = $("removed-list");
    ul.replaceChildren();
    for (const r of removed) {
      const li = el("li");
      li.append(el("span", null, trackName(r.name)), el("span", "count", amount(r.notes, "note")), el("span", "why", r.reason));
      ul.appendChild(li);
    }
    renderSave();
    renderFolder();
    updateSteps();
    requestAnimationFrame(redrawAll);
    renderScore();
  }

  /* "Save as": the kinds of file, what each one is for, and the folder. SongToMIDI saves nothing by itself.
     kind: [name, how the name of the file ends, what it is for] */
  const FILES = {
    midi: ["MIDI file", ".mid", "For a music program, such as BandLab"],
    style: ["Keyboard style", ".sty", ""],
    lyrics: ["Lyrics with chords", ".txt", ""],
    app: ["MIDI file for Yamaha’s app", ".mid", "Only for the app “MIDI Song to Style”"],
    score: ["Score sheet", ".musicxml", "To read and print the notes in MuseScore"],
    mp3: ["Recording", ".mp3", "The original song, in time with the MIDI file"],
    tracks: ["Instrument sounds", ".wav", "One audio file for each instrument, to mix or mute"],
  };
  const isSaved = (f) => !!f.name && f.folder === state.choice.folder;          // in this folder
  const folderName = (path) => path.split(/[\\/]/).filter(Boolean).pop() || path;
  const chosen = (f) => state.choice.save.includes(f.kind);
  function renderSave() {
    const list = $("save-list"), now = JSON.stringify([state.run.final.files, state.choice.folder, state.sending, styleFor(), !!state.plugged, state.keyboard, !!sheetView()]);
    // Nothing changed: the rows stay. New ones between the press and the release of the mouse would lose the click with which the user comes back
    if (list.dataset.now === now) {
      for (const f of state.run.final.files) $("save-" + f.kind).checked = chosen(f);
      paintSave();
      return;
    }
    list.dataset.now = now;
    const focus = document.activeElement && list.contains(document.activeElement) ? document.activeElement.id : "";
    list.replaceChildren(...state.run.final.files.map((f) => {
      const [name, end, use] = FILES[f.kind], li = el("li", "save-row"), label = el("label", "choice"), input = el("input");
      input.type = "checkbox";
      input.id = "save-" + f.kind;
      input.checked = chosen(f);
      input.addEventListener("change", () => {
        const here = state.run.final.files.map((x) => x.kind);        // a kind that this song cannot give stays chosen for the next one
        state.choice.save = state.choice.save.filter((k) => !here.includes(k)).concat(here.filter((k) => $("save-" + k).checked));
        api.savePrefs({ save: state.choice.save }).catch(() => {});
        setText($("save-note"), "");
        paintSave();
      });
      const body = el("span", "choice-body"), head = el("span", "choice-head"), title = el("span", "choice-name", name);
      title.append(" ", el("span", "choice-end", end));
      head.append(title);
      for (const word of [f.name && (isSaved(f) ? "Saved" : "Saved in " + folderName(f.folder)), f.sent && "Sent"].filter(Boolean)) {
        const done = el("span", "choice-saved", word);
        done.prepend(icon("check"));
        head.append(done);
      }
      body.append(head, el("span", "choice-desc", use || (f.kind === "lyrics" ? "To sing and play" + (styleFor() ? " with the " + styleFor() : "")
        : "The accompaniment for " + (styleFor() ? "the " + styleFor() : "a Yamaha keyboard"))));
      label.append(input, body);
      li.append(label);
      const tools = f.kind === "style" ? styleTools(f) : f.kind === "lyrics" ? lyricTools(f) : [];
      if (tools.length) li.append(tools[0]);
      if (tools.length > 1) { const row = el("div", "save-tools"); row.append(...tools.slice(1)); li.append(row); }
      return li;
    }));
    if (focus && $(focus)) $(focus).focus();
    paintSave();
  }
  /* The keyboard that the style is for: the one on the cable with its own name, or the one in Settings */
  const styleFor = () => (state.plugged ? state.plugged.model : KEYBOARDS.includes(state.keyboard) ? state.keyboard : "");
  /* In the row of the keyboard style: the way to its page, and the way to the connected keyboard */
  function styleTools(f) {
    const open = el("button", "btn secondary", "Edit");
    open.setAttribute("aria-label", "Edit the keyboard style");
    open.type = "button";
    open.id = "to-yamaha";
    open.addEventListener("click", () => yamaha.open());
    return [open, ...sendButton(f)];
  }
  function sendButton(f) {
    if (!state.plugged || f.sent) return [];
    const send = el("button", "btn secondary", state.sending === f.kind && state.sendingFor === state.song ? "Sending…" : "Send to " + state.plugged.model);
    send.type = "button";
    send.id = "send-" + f.kind;
    send.disabled = !!state.sending;
    send.addEventListener("click", () => sendToKeyboard(f.kind));
    return [send];
  }
  /* The lyrics: the score sheet, when it is there, has its own choice between the notes and the lyrics */
  function lyricTools(f) {
    if (sheetView()) return sendButton(f);
    const open = el("button", "btn secondary", "Show lyrics");
    open.type = "button";
    open.id = "open-lyrics";
    open.addEventListener("click", async () => { if (await showLyrics()) goToScore(true); });
    return [open, ...sendButton(f)];
  }
  let saving = false;
  function paintSave() {
    if (!state.run || !state.run.final) return;            // the same song is converted again
    const files = state.run.final.files, open = files.filter((f) => chosen(f) && !isSaved(f)), saved = files.filter((f) => f.name), done = saved.length > 0 && !open.length;
    const b = $("save");
    setText(b, open.length > 1 || open.some((f) => f.kind === "tracks") ? "Save files" : "Save file");
    b.disabled = saving || !open.length;
    b.hidden = done;
    if (!files.some(chosen)) setText($("save-note"), "Choose a file.");
    else if ($("save-note").textContent === "Choose a file.") setText($("save-note"), "");
    // One main action (COMP-01): when all chosen files are saved, it is the way to them
    if ($("show-folder").hidden === done) screenChanged();
    $("show-folder").hidden = !done;
    $("way-keyboard").hidden = !!state.plugged || !saved.some((f) => f.kind === "style");
    $("way-app").hidden = !saved.some((f) => f.kind === "app");
    $("ways").hidden = $("way-keyboard").hidden && $("way-app").hidden;
  }
  /* Save these kinds of file. -> "", or the problem in words for the user */
  async function saveFiles(kinds) {
    const folder = state.choice.folder;
    let r;
    try { r = await api.save({ kinds, folder, choice: yamaha.choices() }); } catch (e) { return words(e); }
    if (state.run && state.run.final && r.files.length) {
      if (state.choice.folder === folder) state.choice.folder = r.folder;           // else the user chose another one in the meantime
      state.run.final.files = r.files;
      renderSave();
      renderFolder();
    }
    return r.problem;
  }
  $("save").addEventListener("click", async () => {
    const b = $("save"), song = state.song, files = state.run.final.files, busy = icon("busy", "busy");
    b.disabled = saving = true;
    b.setAttribute("aria-busy", "true");
    const late = setTimeout(() => b.prepend(busy), 1000);           // a short save shows no sign of work
    setText($("save-note"), "");
    const problem = await saveFiles(files.filter((f) => chosen(f) && !isSaved(f)).map((f) => f.kind));
    saving = false;
    b.removeAttribute("aria-busy");
    clearTimeout(late);
    busy.remove();                             // it is gone already when the button got another text
    if (state.song !== song) { if (!$("save").hidden && state.run && state.run.final) paintSave(); return; }      // the window shows another song now
    paintSave();
    setProblem($("save-note"), problem);
    if (problem) $("save-note").scrollIntoView({ block: "nearest" });
    else say("Saved");
    if (document.activeElement === document.body) (b.hidden ? $("show-folder") : b).focus();
  });
  /* A file that is not there any more: the list then has "Save file" again. */
  const showFolder = (kind, note) => api.openFolder(kind).then((r) => setText(note, r.note || ""), (e) => { setProblem(note, words(e)); refreshDone(); });
  window.addEventListener("focus", () => { if (state.view === "done") refreshDone(); });          // the user can have moved a file
  $("show-folder").addEventListener("click", () => showFolder("", $("save-note")));

  function renderFolder() {
    const box = $("folder-path");
    if (box.textContent !== (state.choice.folder || "")) box.replaceChildren(pathNode(state.choice.folder));
  }
  function setFolder(folder) {
    state.choice.folder = folder;
    $("folder-typed").hidden = true;
    renderFolder();
    renderSave();
    setText($("save-note"), "");
    api.savePrefs({ folder }).catch(() => {});
  }
  async function changeFolder() {
    try {
      const r = await api.pickFolder(state.choice.folder);
      if (r.folder) setFolder(r.folder);
      else if (r.unsupported) typeFolder("");
    } catch (e) { if (e.code !== "dialog") typeFolder(words(e)); }
    if (document.activeElement === document.body) $("change-folder").focus();
  }
  /* A browser window has no folder picker: the user types the path. */
  function typeFolder(problem) {
    setProblem($("folder-help"), problem);
    $("folder-input").setAttribute("aria-invalid", String(!!problem));
    if (!$("folder-typed").hidden) return;
    $("folder-typed").hidden = false;
    $("folder-input").value = state.choice.folder;
    $("folder-input").focus();
  }
  $("change-folder").addEventListener("click", changeFolder);
  async function useTypedFolder() {
    const value = $("folder-input").value.trim();
    if (!value) return;
    try {
      setFolder((await api.checkFolder(value)).folder);
      $("change-folder").focus();
    } catch (e) { typeFolder(words(e)); }
  }
  $("folder-use").addEventListener("click", useTypedFolder);
  $("folder-input").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); useTypedFolder(); } });

  /* What to do with a file for the keyboard or for Yamaha's app, step by step */
  for (const [name, kind] of [["keyboard", "style"], ["app", "app"]]) {
    const way = $("to-" + name), note = $("to-" + name + "-note");
    $("way-" + name).addEventListener("click", () => {
      setText($(name + "-file"), state.run.final.files.find((f) => f.kind === kind).name);
      setText(note, "");
      openModal(way, $("to-" + name + "-h"));
      way.querySelector(".drawer-body").scrollTop = 0;
    });
    closesWith(way, $("to-" + name + "-close"), () => closeModal(way));
    $(name + "-folder").addEventListener("click", () => showFolder(kind, note));
  }
  $("app-get").addEventListener("click", () => api.yamahaApp().catch((e) => setProblem($("to-app-note"), words(e))));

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
      label.append(input, swatch(part.stem), el("span", null, part.name));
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
    await refreshDone();           // a saved MusicXML file has other parts now
  });

  /* Draws the sheet at the width of its box (more bars on a line in a wide window), or for paper. */
  function drawSheet(print) {
    const view = state.data.score;
    if (state.sheet) { state.sheet.destroy(); state.sheet = null; }
    if (!view) return;
    const shown = Object.assign({}, view, { parts: chosenParts(view) });
    const draw = () => {
      if (state.sheet) state.sheet.destroy();
      state.sheet = window.SongToMIDIScore.render($("sheet-systems"), shown, print);
      sheetWidth = $("sheet-systems").clientWidth;
    };
    if (print) draw(); else requestAnimationFrame(draw);
  }
  // A new window size: draw the lines again for the new width (after the size stays the same for 200 ms).
  let sheetWidth = 0, sheetTimer = 0;
  new ResizeObserver(() => {
    const w = $("sheet-systems").clientWidth;
    if (!w || $("score").hidden || state.lyrics || document.body.dataset.print || Math.abs(w - sheetWidth) < 24) return;
    clearTimeout(sheetTimer);
    sheetTimer = setTimeout(drawSheet, 200);
  }).observe($("sheet-systems"));

  /* The score sheet, when "Show score sheet" is on: the notes, or the lyrics with the chords above the words. The lyrics can also show without the
     score sheet. */
  const sheetView = () => state.run.final.score && state.data.score;
  function renderScore() {
    const box = $("score"), view = sheetView(), sung = !!state.lyrics;
    if (state.sheet) { state.sheet.destroy(); state.sheet = null; }
    box.hidden = !view && !sung;
    setText($("score-note"), "");
    if (box.hidden) return;
    $("score-show").hidden = !view || !state.run.final.files.some((x) => x.kind === "lyrics");
    $("show-lyrics").checked = sung;
    $("show-notes").checked = !sung;
    setText($("score-h"), view ? "Score sheet" : "Lyrics with chords");
    setText($("print-score-word"), sung ? "Print chords" : "Print score");
    $("sheet-lyrics").hidden = $("sheet-facts").hidden = !sung;
    $("sheet-systems").hidden = sung;
    $("score-parts").hidden = sung;
    setText($("sheet-title"), (view || state.song).title);
    setText($("sheet-artist"), (view || state.song).artist);
    $("sheet-artist").hidden = !$("sheet-artist").textContent;
    if (sung) return;
    renderParts(view);
    $("sheet-systems").setAttribute("aria-label", "Score sheet: " + window.SongToMIDIScore.describe(view));
    drawSheet();
  }
  const lyricsKey = () => { const c = yamaha.choices() || {}; return [c.shift || 0, c.beat || 0].join(); };
  /* The lyrics come from the internet one time, when the user wants them. -> true when they show */
  let lyricsAsked = 0;
  async function showLyrics() {
    const mine = ++lyricsAsked, run = state.run, song = state.song, note = $("score").hidden ? $("save-note") : $("score-note");
    let sheet;
    setText(note, "Getting the lyrics…");
    try { sheet = await api.lyrics(yamaha.choices() || {}); } catch (e) {
      if (state.song !== song || mine !== lyricsAsked) return false;
      state.lyrics = null;
      renderScore();                                   // the notes again
      setProblem(note, words(e));
      return false;
    }
    if (state.song !== song || mine !== lyricsAsked || !state.run || (run !== state.run && !state.run.final)) return false;
    state.lyrics = { key: lyricsKey() };
    setText(note, "");
    renderScore();
    setText($("sheet-facts"), [sheet.key, sheet.time + " time", sheet.tempo + " BPM"].join(", "));
    window.SongToMIDILyrics($("sheet-lyrics"), sheet);
    return true;
  }
  $("show-lyrics").addEventListener("change", showLyrics);
  $("show-notes").addEventListener("change", () => { lyricsAsked++; state.lyrics = null; renderScore(); });

  $("print-score").addEventListener("click", async () => {
    setText($("score-note"), "");
    if (state.native && state.lyrics) {
      try { await api.printLyrics(yamaha.choices() || {}); setText($("score-note"), "The chords open in your web browser. Print them from there."); }
      catch (e) { setProblem($("score-note"), words(e)); }
      return;
    }
    if (state.native) {
      try { await api.printScore(); setText($("score-note"), "The score opens in your web browser. Print it from there."); }
      catch (e) { setProblem($("score-note"), words(e)); }
      return;
    }
    document.body.dataset.print = "score";
    if (!state.lyrics) drawSheet(true);
    const done = () => {
      if (!document.body.dataset.print) return;
      delete document.body.dataset.print;
      window.removeEventListener("afterprint", done);
      if (!state.lyrics) drawSheet();
    };
    window.addEventListener("afterprint", done);
    window.print();
    setTimeout(done, 1000);
  });

  // The keyboard style page (yamaha.js)
  const yamaha = window.SongToMIDIYamaha.start({ $, el, icon, api, state, colour, clock, words, setText, setProblem, amount, trackName, show, artNode, toneOf, swatch, listenButton, paintListen,
    openModal, closeModal, closesWith, refreshDone });

  $("again").addEventListener("click", () => {
    state.run = null;
    state.styleOpen = false;
    setSong(null);
    q.value = "";
    showResults([]);
    show("song", { focus: q });
  });

  /* A finished result that the window did not follow: from the history, or finished while the window was closed */
  function showResult(snap) {
    yamaha.forget();
    setSong(snap.song);
    state.have = new Set();
    state.data = {};
    takeData(snap);
    state.run = snap;
    state.styleOpen = false;
    renderDone(snap);
  }

  // ---- History: the last songs ----------------------------------------------------------------------------------------
  const past = $("history"), pastBtn = $("history-btn");
  const size = (bytes) => (bytes >= 1e9 ? (bytes / 1e9).toFixed(1) + "\u00a0GB" : bytes >= 1e6 ? Math.round(bytes / 1e6) + "\u00a0MB" : Math.ceil(bytes / 1e3) + "\u00a0kB");
  function when(seconds) {
    const d = new Date(seconds * 1000), day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
    const days = Math.round((day(new Date()) - day(d)) / 864e5), time = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
    if (days < 1) return "Today, " + time;
    if (days < 2) return "Yesterday, " + time;
    return days < 7 ? d.toLocaleDateString("en", { weekday: "long" }) + ", " + time : d.toLocaleDateString("en", { day: "numeric", month: "long" });
  }
  function renderPast(got) {
    $("pasts").replaceChildren(...got.songs.map((s) => {
      const li = el("li", "past"), art = el("div", "art"), text = el("div", "past-text"), row = el("div", "buttons");
      artNode(art, s.song);
      const title = el("p", "past-title", s.song.title);
      title.id = "past-" + s.id;
      text.append(title, el("p", "past-sub", s.song.artist ? s.song.artist + ", " + when(s.made).replace(/^(Today|Yesterday)/, (x) => x.toLowerCase()) : when(s.made)));
      if (s.unsaved) text.append(el("p", "past-sub", "Not saved"));
      const bytes = el("p", "past-size num", size(s.bytes));
      const open = el("button", "btn secondary", "Open");
      open.disabled = got.busy;
      open.addEventListener("click", () => openPast(s, open));
      const files = el("button", "btn quiet", "Show files");
      files.hidden = !s.there;
      files.addEventListener("click", () => api.historyFiles(s.id).then((r) => setText($("history-note"), r.note || ""), (e) => setProblem($("history-note"), words(e))));
      const remove = el("button", "btn quiet", "Remove");
      remove.addEventListener("click", async (click) => {
        if (click.detail > 1) return;                    // a double click: the next song is under the pointer now
        try {
          renderPast(await api.historyRemove(s.id));
          const note = $("history-note"), back = el("button", "btn quiet", "Undo");
          back.type = "button";
          back.addEventListener("click", async () => {
            try { renderPast(await api.historyBringBack(s.id)); setText(note, ""); $("history-h").focus(); } catch (e) { setProblem(note, words(e)); }
          });
          note.replaceChildren("Removed “" + s.song.title + "”." + (s.there ? " The saved files stay. " : " "), back);
          back.focus();
        } catch (e) { setProblem($("history-note"), words(e)); }
      });
      for (const b of [open, files, remove]) { b.type = "button"; b.setAttribute("aria-describedby", title.id); row.append(b); }
      li.append(art, text, bytes, row);
      return li;
    }));
    const wait = "You can open a song when the conversion is done.", note = $("history-note");
    if (got.busy && got.songs.length) setText(note, wait); else if (note.textContent === wait) setText(note, "");
  }
  async function openHistory() {
    setText($("history-note"), "");
    try { renderPast(await api.history()); } catch (e) { setProblem($("history-note"), words(e)); }
    openModal(past, $("history-h"));
  }
  function closeHistory() {
    closeModal(past);
    pastBtn.focus();
  }
  async function openPast(s, button) {
    button.disabled = true;
    try {
      showResult(await api.historyOpen(s.id));
      show("done");
      closeModal(past, $("done-h"));
    } catch (e) {
      button.disabled = false;
      if (past.open) setProblem($("history-note"), words(e)); else notice(words(e));
    }
  }
  pastBtn.addEventListener("click", openHistory);

  // The files of the keyboard on the USB cable (keyboard.js)
  const keyboard = window.SongToMIDIKeyboard.start({ $, el, icon, api, state, size, amount, words, setText, setProblem, openModal, closeModal, closesWith, folderName, showFolder,
    filesOf: (files) => { if (state.run && state.run.final) { state.run.final.files = files; renderSave(); } } });
  closesWith(past, $("history-close"), closeHistory);

  // ---- Version, updates, notices from the last session, closing --------------------------------------------------------
  let updateInfo = { state: "idle", canInstall: false }, updateTimer = 0;            // until /api/hello answers
  function renderUpdate(info) {
    if (info) updateInfo = info;
    const u = updateInfo;
    if (u.current) setText($("version"), "SongToMIDI " + u.current);
    const line = $("update-line"), btn = $("update-btn");
    let text = "", label = "Check for updates", busy = false, hide = false;
    if (u.state === "checking") { text = "Checking for updates…"; busy = true; }
    else if (u.state === "available" && !u.canInstall) { text = "Version " + u.latest + " is ready on GitHub. The README tells how to get it."; hide = true; }
    else if (u.state === "available") {
      label = "Install update";
      text = state.running ? "Version " + u.latest + " is ready. Install it when the conversion is done."
        : "Version " + u.latest + " is ready. SongToMIDI closes for a moment to install it.";
    }
    else if (u.state === "downloading") { label = "Install update"; busy = true; text = "Downloading the update" + (typeof u.progress === "number" ? ": " + Math.floor(u.progress * 100) + "\u00a0%" : "…"); }
    else if (u.state === "repairing") { busy = true; text = "Starting the repair…"; }
    else if (u.state === "starting") { label = "Install update"; busy = true; text = "SongToMIDI closes now and opens again when the installer is finished."; }
    else if (u.state === "current") text = "This is the newest version.";
    else if (u.state === "failed") text = u.message;
    setText(line, text);
    setText(btn, label);
    btn.hidden = hide;
    btn.disabled = busy || (label === "Install update" && state.running);
    if (busy) btn.setAttribute("aria-busy", "true"); else btn.removeAttribute("aria-busy");
    const fix = $("repair-btn");
    $("repair-group").hidden = !u.canInstall;
    fix.disabled = busy || state.running;
  }
  /* The three jobs of the installer. For each one SongToMIDI closes and opens again. */
  const JOBS = {
    update: { label: "Install update", ask: () => api.installUpdate(), closing: "SongToMIDI is being updated. It opens again by itself when the update is installed." },
    repair: { label: "Repair SongToMIDI", ask: () => api.repair(false), closing: "SongToMIDI is being repaired. It opens again by itself when the repair is done." },
    gpu: { label: "Use graphics card", ask: () => api.repair(true), closing: "SongToMIDI sets up the graphics card. It opens again by itself when this is done." },
  };
  async function install(job) {
    if (state.running) return;
    try { renderUpdate(await job.ask()); watchUpdate(job); }
    catch (e) { installFailed(Object.assign({}, updateInfo, { state: "failed", message: words(e) }), job); }
  }
  /* Repair: the installer of this copy installs every part again. gpu: it also sets up the graphics card. */
  const repair = (gpu) => install(gpu ? JOBS.gpu : JOBS.repair);
  $("repair-btn").addEventListener("click", () => repair(false));
  /* An update or a repair that did not start: say so where the user looks. Settings has its text at the version. */
  function installFailed(u, job) {
    renderUpdate(u);
    if (state.options) renderQuality();                       // "Use graphics card" can be clicked again
    if (drawer.open) return;
    if (state.view === "song") notice(u.message || "The installer did not start.", { label: job.label, run: () => install(job) });
    else openSettings($(job === JOBS.update ? "update-btn" : "repair-btn"));
  }
  $("update-btn").addEventListener("click", async () => {
    const u = updateInfo;
    if (u.state === "available" && u.canInstall) return install(JOBS.update);
    renderUpdate(Object.assign({}, u, { state: "checking" }));
    try { renderUpdate(await api.checkUpdate()); }
    catch (e) { renderUpdate(Object.assign({}, u, { state: "failed", message: words(e) })); }
    // The button was disabled while it checked, so the focus left it: give it back while Settings is open.
    if (drawer.open && document.activeElement === document.body) $("update-btn").focus();
  });
  function watchUpdate(job) {
    clearTimeout(updateTimer);
    const bye = () => closedScreen(job.closing);
    api.update().then((u) => {
      renderUpdate(u);
      if (u.state === "downloading" || u.state === "repairing") updateTimer = setTimeout(() => watchUpdate(job), 500);
      else if (u.state === "starting") bye();
      else if (u.state === "failed") installFailed(u, job);
    }, bye);
  }

  function notice(text, action) {
    $("notice").hidden = !text;
    setText($("notice-text"), text);
    const b = $("notice-action");
    b.hidden = !action;
    if (action) { setText(b, action.label); b.onclick = () => { notice(""); action.run(); }; }
  }
  $("notice-close").addEventListener("click", () => { notice(""); q.focus(); });
  function showStartNotice(h) {
    if (h.updated) {
      const places = { desktop: "on your desktop", start: "in the Start menu", apps: "in your Applications folder", menu: "in the menu of your apps" };
      const icons = (h.updated.icons || []).map((p) => places[p]).filter(Boolean);
      if (h.updated.ok && h.updated.first) notice(icons.length ? "SongToMIDI has an icon " + icons.join(" and ") + "." : "");
      else if (h.updated.ok && h.updated.gpu_asked) notice(h.updated.gpu && h.updated.gpu !== "none"
        ? "SongToMIDI now uses the graphics card: " + h.updated.gpu.replace(/^NVIDIA /, "") + "."
        : (h.updated.gpu_reason || "SongToMIDI still uses the processor."));
      else if (h.updated.ok) notice(h.updated.repair ? "SongToMIDI is repaired." : "SongToMIDI is updated to version " + h.updated.version + ".");
      else notice((h.updated.repair ? "The repair did not finish: " : "The update did not finish: ") + (h.updated.message || "the installer stopped.")
        + (h.updated.repair ? "" : " This is still version " + h.version + "."));
    } else if (h.run && h.run.status === "failed") {
      // A conversion failed while the window was closed
      const song = h.run.song;
      notice("“" + song.title + "” was not converted. " + words(h.run.error), { label: "Convert it again", run: () => choose(song) });
    } else if (h.interrupted) {
      const it = h.interrupted, name = "“" + it.title + "”";
      if (it.song) notice("SongToMIDI closed before " + name + " was converted.", { label: "Convert it again", run: () => choose(it.song) });
      else notice("SongToMIDI closed before " + name + " was converted. The audio file is not in its folder any more.");
    } else if (h.unsaved) {
      notice("“" + h.unsaved.title + "” is converted, but not saved.", { label: "Open it", run: () => openPast(h.unsaved, pastBtn).then(() => { pastBtn.disabled = false; }) });
    } else if (h.update.state === "available" && h.update.canInstall) {
      notice("Version " + h.update.latest + " of SongToMIDI is ready. SongToMIDI closes for a moment to install it.", { label: JOBS.update.label, run: () => install(JOBS.update) });
    }
  }

  function closedScreen(text) {
    state.closed = true;
    clearTimeout(pollTimer);
    yamaha.stop();
    stopPreview();
    for (const d of document.querySelectorAll("dialog[open]")) d.close();
    for (const node of document.querySelectorAll("header, main")) node.inert = true;
    setText($("closed-text"), text);
    $("closed").hidden = false;
  }
  // The native window asks before it closes during a conversion (server.py calls this).
  const closeAsk = $("close-dialog");
  window.SongToMIDIAskClose = () => openModal(closeAsk, $("close-cancel"));
  closesWith(closeAsk, $("close-cancel"), () => closeModal(closeAsk));
  $("close-confirm").addEventListener("click", async () => {
    closedScreen("SongToMIDI is closed. You can close this window.");
    try { await api.quit(); } catch { /* closed already */ }
  });
  // A browser window: the browser asks before it closes during a conversion.
  window.addEventListener("beforeunload", (e) => { if (state.running && !state.native && !state.closed) { e.preventDefault(); e.returnValue = ""; } });

  // ---- Start --------------------------------------------------------------------------------------------------------
  async function hello(tries) {
    try {
      const h = await api.hello(PAGE);
      state.signaturePlays = h.prefs.signaturePlays;
      state.scoreOn = h.prefs.score === "on";
      state.splitOn = h.prefs.split !== "off";
      state.keyboard = h.prefs.keyboard;
      state.scoreHide = new Set(h.prefs.scoreHide);
      state.choice.save = h.prefs.save;
      state.choice.folder = h.folder;
      state.native = h.native;
      $("example-tag").hidden = !h.example;
      renderUpdate(h.update);
      setPlugged(h.keyboard);
      showStartNotice(h);
      if (h.run && (h.run.status === "running" || h.run.status === "stopping")) {
        // The window was opened again while a run was busy: show it.
        setSong(h.run.song);
        follow(h.run, { replace: true });
      } else if (h.run && h.run.status === "finished") {
        // The conversion was finished while the window was closed: show it.
        showResult(h.run);
        show("done", { replace: true });
      }
    } catch (e) {
      // SongToMIDI can still be starting on a busy computer: ask again a few times before showing a problem
      if (e.gone && tries < 5) { setTimeout(() => hello(tries + 1), 1000 * (tries + 1)); return; }
      message("error", words(e));
    }
  }
  /* This page, among the windows of SongToMIDI that are open: an older page closes its view when a newer one opens. */
  const PAGE = Math.random().toString(36).slice(2, 12);

  history.replaceState(null, "", "#song");
  updateSteps();
  q.focus();
  hello(0);
  window.addEventListener("pagehide", () => api.bye(PAGE));
  // An open page says so every 3 s, so a second start can tell whether this window is still open. The answer says which keyboard is connected.
  setInterval(() => {
    if (state.closed) return;
    api.ping(PAGE).then((r) => {
      if (!r.current && !state.running) closedScreen("SongToMIDI is open in another window. You can close this window.");
      else setPlugged(r.keyboard);
    }, () => {});
  }, 3000);
})();
