/* SongToMIDI window. Talks to the local SongToMIDI process over HTTP (see gui/server.py), or to the example backend
   of the test page (window.SONGTOMIDI_EXAMPLE). The views: song, settings, making, done. */
"use strict";

(function () {
  const root = document.documentElement;
  const $ = (id) => document.getElementById(id);
  const VIEW_ORDER = ["song", "settings", "making", "done"];
  const STEMS = { vocals: "Vocals", drums: "Drums", bass: "Bass", guitar: "Guitar", piano: "Piano", other: "Other", song: "Whole song" };
  const AUDIO = /\.(mp3|wav|flac|m4a|ogg|opus|aac|aiff?|wma|webm|mp4)$/i;

  // ---- The backend --------------------------------------------------------------------------------------------------
  const api = window.SONGTOMIDI_EXAMPLE || httpApi();

  function httpApi() {
    const token = new URLSearchParams(location.search).get("t") || "";
    async function call(path, body, raw) {
      const init = { method: body === undefined ? "GET" : "POST", headers: { "X-SongToMIDI": token } };
      if (raw) { init.body = raw.data; init.headers["Content-Type"] = "application/octet-stream"; init.headers["X-File-Name"] = encodeURIComponent(raw.name); }
      else if (body !== undefined) { init.body = JSON.stringify(body); init.headers["Content-Type"] = "application/json"; }
      let res;
      try { res = await fetch(path, init); } catch (e) { throw new ApiError("SongToMIDI stopped answering. Close this window and start SongToMIDI again.", "", true); }
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new ApiError(data.message || "The request failed (" + res.status + ").", data.hint || "");
      return data;
    }
    return {
      hello: () => call("/api/hello"),
      search: (q) => call("/api/search?q=" + encodeURIComponent(q)),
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
      ping: () => call("/api/ping", {}),
      bye: () => navigator.sendBeacon && navigator.sendBeacon("/api/bye?t=" + encodeURIComponent(token)),
    };
  }

  class ApiError extends Error {
    constructor(message, hint, gone) { super(message); this.hint = hint || ""; this.gone = !!gone; }
  }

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
  function took(sec) {
    const s = Math.round(sec || 0);
    return s < 60 ? s + "\u00a0s" : Math.floor(s / 60) + "\u00a0min " + String(s % 60).padStart(2, "0") + "\u00a0s";
  }
  function ms(name) {
    const v = getComputedStyle(root).getPropertyValue(name).trim();
    return v.endsWith("ms") ? parseFloat(v) : v.endsWith("s") ? parseFloat(v) * 1000 : 0;
  }
  function cssValue(name) { return getComputedStyle(root).getPropertyValue(name).trim(); }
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
    choice: { quality: null, keep: "midi", folder: "" },
    run: null,           // last /api/run snapshot
    running: false,
    have: new Set(),     // data the window already has (envelopes and note rolls)
    data: {},            // "env:vocals" -> array, "roll:vocals" -> array
    stemsShown: false,
    signaturePlays: 0,
    signatureThisSession: false,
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
    const prefs = { theme: root.dataset.theme, text: root.dataset.text, motion: root.dataset.motion, notes: root.dataset.notes, signaturePlays: state.signaturePlays };
    try { localStorage.setItem("songtomidi-display", JSON.stringify(prefs)); } catch (e) { /* no storage */ }
    api.savePrefs(prefs).catch(() => {});
  }

  const pop = $("display-pop"), popBtn = $("display-btn");
  let popTimer = 0;
  function openPop() {
    clearTimeout(popTimer);
    for (const name of ["theme", "text", "motion"]) {
      for (const r of pop.querySelectorAll('input[name="' + name + '"]')) r.checked = r.value === root.dataset[name];
    }
    pop.hidden = false;
    pop.classList.remove("leaving");
    pop.classList.add("entering");
    pop.getBoundingClientRect();
    pop.classList.remove("entering");
    popBtn.setAttribute("aria-expanded", "true");
    (pop.querySelector("input:checked") || pop.querySelector("input")).focus();
  }
  function closePop(returnFocus) {
    if (pop.hidden) return;
    popBtn.setAttribute("aria-expanded", "false");
    pop.classList.add("leaving");
    pop.inert = true;
    popTimer = setTimeout(() => { pop.hidden = true; pop.inert = false; pop.classList.remove("leaving"); }, ms("--dur-popup-exit"));
    if (returnFocus) popBtn.focus();
  }
  popBtn.addEventListener("click", () => (pop.hidden || pop.classList.contains("leaving") ? openPop() : closePop(true)));
  pop.addEventListener("change", (e) => {
    const r = e.target;
    root.dataset[r.name] = r.value;
    applyDisplay();
    savePrefs();
  });
  pop.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); closePop(true); } });

  /* Notes as blocks (a piano roll) or on a staff. The same choice in both views; kept with the display settings. */
  const noteSwitches = [$("notes-making"), $("notes-done")];
  function syncNotes() {
    for (const f of noteSwitches) for (const r of f.querySelectorAll("input")) r.checked = r.value === root.dataset.notes;
  }
  for (const f of noteSwitches) {
    f.addEventListener("change", (e) => {
      root.dataset.notes = e.target.value;
      syncNotes();
      savePrefs();
      redrawAll();
      const d = ms("--dur-state");
      if (d) for (const c of document.querySelectorAll('.lane[data-state="notes"] .roll')) c.animate([{ opacity: 0 }, { opacity: 1 }], { duration: d, easing: "linear" });
    });
  }
  syncNotes();

  /* The header shows its hairline only while content is under it (SURF-26). */
  const bar = document.querySelector(".bar");
  const markScrolled = () => bar.toggleAttribute("data-scrolled", window.scrollY > 0);
  window.addEventListener("scroll", markScrolled, { passive: true });
  markScrolled();
  document.addEventListener("pointerdown", (e) => {
    if (!pop.hidden && !pop.contains(e.target) && !popBtn.contains(e.target)) closePop(false);
  });

  // ---- Views and the step indicator ---------------------------------------------------------------------------------
  const views = {};
  for (const v of document.querySelectorAll(".view")) views[v.dataset.view] = v;
  let viewTimer = 0, leavingView = null;

  function canGo(name) {
    if (name === "song") return !state.running;
    if (name === "settings") return !!state.song && !state.running;
    if (name === "making") return !!state.run && !(state.run.status === "finished");
    if (name === "done") return !!state.run && state.run.status === "finished";
    return false;
  }

  /* Address of each view. "settings" is not used as an address: the artifact viewer keeps that name for itself. */
  const HASH = { song: "song", settings: "options", making: "making", done: "done" };
  const viewOfHash = (h) => Object.keys(HASH).find((k) => HASH[k] === h);

  function show(name, opts) {
    opts = opts || {};
    const next = views[name], prev = views[state.view];
    if (!next) return;
    if (!opts.fromHistory && location.hash !== "#" + HASH[name]) history[opts.replace ? "replaceState" : "pushState"](null, "", "#" + HASH[name]);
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
    if (name === "settings") updateMake();
    if (name === "making" || name === "done") requestAnimationFrame(redrawAll);
  }

  function updateSteps() {
    const where = { song: 0, settings: 1, making: 2, done: 2 }[state.view];
    const finished = state.run && state.run.status === "finished";
    for (const b of document.querySelectorAll(".step")) {
      const i = ["song", "settings", "making"].indexOf(b.dataset.step);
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
  let found = [], active = -1, searchSeq = 0, searchTimer = 0, slowTimer = 0;

  function looksLikeLink(t) { return /^https?:\/\//i.test(t.trim()) || /^spotify:/i.test(t.trim()); }
  function looksLikePath(t) { return AUDIO.test(t.trim().replace(/^["']|["']$/g, "")) && /[\\/]/.test(t); }

  function message(kind, text, action) {
    msg.replaceChildren();
    if (!text) return;
    if (kind === "error") {
      const line = el("p", "error-line");
      line.append(icon("alert"), el("span", null, text));
      msg.appendChild(line);
    } else {
      msg.appendChild(el("p", null, text));
    }
    if (action) {
      const row = el("div", "buttons");
      const b = el("button", "btn secondary", action.label);
      b.type = "button";
      b.addEventListener("click", action.run);
      row.appendChild(b);
      msg.appendChild(row);
    }
  }

  function showResults(list) {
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
      if (sub) text.append(el("div", "result-sub", sub));
      const len = el("div", "result-len", s.length || "");
      if (s.length) len.setAttribute("aria-label", "Length " + s.length);
      li.append(art, text, len);
      li.addEventListener("click", () => choose(s));
      li.addEventListener("pointermove", () => setActive(i, false));
      results.appendChild(li);
    });
    results.hidden = list.length === 0;
    q.setAttribute("aria-expanded", String(list.length > 0));
    q.removeAttribute("aria-activedescendant");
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

  async function runSearch(text) {
    const seq = ++searchSeq;
    clearTimeout(slowTimer);
    slowTimer = setTimeout(() => { if (seq === searchSeq) message("info", "Searching YouTube Music…"); }, 600);
    try {
      const list = await api.search(text);
      if (seq !== searchSeq) return;
      clearTimeout(slowTimer);
      showResults(list.songs || []);
      if (!list.songs || !list.songs.length) message("info", "No songs found for “" + text + "”. Type the song name and the artist, for example: hotel california eagles.");
      else message("", "");
    } catch (e) {
      if (seq !== searchSeq) return;
      clearTimeout(slowTimer);
      showResults([]);
      message("error", e.message, { label: "Search again", run: () => runSearch(text) });
    }
  }

  q.addEventListener("input", () => {
    clearTimeout(searchTimer);
    const text = q.value.trim();
    if (text.length < 3 || looksLikeLink(text) || looksLikePath(text)) {
      searchSeq++;
      clearTimeout(slowTimer);
      showResults([]);
      message("info", looksLikeLink(text) ? "Press Enter to open this link." : looksLikePath(text) ? "Press Enter to open this file." : "");
      return;
    }
    searchTimer = setTimeout(() => runSearch(text), 350);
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
      else if (found.length === 1) choose(found[0]);
      else if (text) { clearTimeout(searchTimer); runSearch(text); }
    }
  });

  async function resolveText(text) {
    const seq = ++searchSeq;
    message("info", looksLikeLink(text) ? "Reading the link…" : "Opening the file…");
    try {
      const r = await api.resolve(text);
      if (seq !== searchSeq) return;
      message("", "");
      choose(r.song);
    } catch (e) {
      if (seq === searchSeq) message("error", e.message + (e.hint ? " " + e.hint : ""));
    }
  }

  $("open-file").addEventListener("click", async () => {
    try {
      const r = await api.pickFile();
      if (r.song) choose(r.song);
      else if (r.unsupported) message("info", "This window cannot open a file picker. Drag the audio file into this window.");
    } catch (e) { message("error", e.message); }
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
    } catch (err) { if (seq === searchSeq) message("error", err.message); }
  });

  // ---- 2. Settings --------------------------------------------------------------------------------------------------
  const KEEP = [
    ["midi", "Only the MIDI file", ""],
    ["mp3", "The MIDI file and the song as MP3", "320 kbps"],
    ["all", "MIDI, MP3 and the audio of each instrument", "A folder of WAV files, one for each instrument"],
  ];

  function choose(song) {
    state.song = song;
    state.options = null;
    state.choice.quality = null;
    artNode($("set-art"), song, true);
    setText($("set-title"), song.title);
    setText($("set-artist"), song.artist || "");
    $("set-artist").hidden = !song.artist;
    const where = song.path ? "File on this computer" : "From YouTube Music";
    setText($("set-source"), song.length ? song.length + " long. " + where + "." : where + ".");
    renderQuality();
    renderKeep();
    show("settings");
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
      renderFolder();
    } catch (e) {
      clearTimeout(wait);
      if (state.song !== song) return;
      state.options = { error: e };
      renderQuality();
    }
  }

  function renderQuality() {
    const box = $("quality"), hw = $("hw-line"), o = state.options;
    box.replaceChildren();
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
      hw.append(icon("alert"), el("span", null, o.error.message + (o.error.hint ? " " + o.error.hint : "")));
      updateMake();
      return;
    }
    hw.textContent = "This computer: " + o.hardware.name + ". Times are for this " + clock(o.song_seconds) + " song from start to end.";
    if (o.hardware.note) {
      const note = el("p", "group-note caution");
      note.append(icon("alert"), el("span", null, o.hardware.note));
      hw.after(note);
      box.dataset.note = "1";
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
      head.append(el("span", "choice-name", m.label), el("span", "choice-time", about(m.seconds)));
      body.append(head, el("span", "choice-desc", m.blurb + (m.download_mb ? " The first use downloads " + n(m.download_mb) + "\u00a0MB once." : "")));
      if (m.key === o.recommended) {
        const tag = el("span", "choice-tag");
        tag.append(icon("check"), el("span", null, "Recommended for this computer"));
        body.append(tag);
      }
      label.append(input, body);
      box.appendChild(label);
    }
    updateMake();
  }

  function renderKeep() {
    const box = $("keep");
    box.replaceChildren();
    for (const [key, name, desc] of KEEP) {
      const label = el("label", "choice");
      const input = el("input");
      input.type = "radio";
      input.name = "keep";
      input.value = key;
      input.checked = key === state.choice.keep;
      input.addEventListener("change", () => { state.choice.keep = key; });
      const body = el("span", "choice-body");
      const head = el("span", "choice-head");
      head.append(el("span", "choice-name", name));
      body.append(head);
      if (desc) body.append(el("span", "choice-desc", desc));
      label.append(input, body);
      box.appendChild(label);
    }
  }

  function renderFolder() {
    setText($("folder-path"), state.choice.folder || "");
    setText($("file-name"), state.options && state.options.file_name ? state.options.file_name : "");
  }

  function updateMake() {
    const o = state.options, make = $("make"), note = $("total-time");
    const m = o && o.qualities && o.qualities.find((x) => x.key === state.choice.quality);
    make.disabled = !m;
    note.replaceChildren();
    if (m) note.append("Takes ", el("strong", "num", about(m.seconds)), " on this computer (estimated).");
    else if (o && o.error) note.textContent = "Not possible until the problem above is solved.";
    else note.textContent = "Checking what this computer can do…";
  }

  $("change-folder").addEventListener("click", async () => {
    try {
      const r = await api.pickFolder(state.choice.folder);
      if (r.folder) { state.choice.folder = r.folder; renderFolder(); }
      else if (r.unsupported) { $("folder-typed").hidden = false; $("folder-input").value = state.choice.folder; $("folder-input").focus(); }
    } catch (e) { showFolderProblem(e.message); }
  });
  async function useTypedFolder() {
    const value = $("folder-input").value.trim();
    if (!value) return;
    try {
      const r = await api.checkFolder(value);
      state.choice.folder = r.folder;
      renderFolder();
      $("folder-typed").hidden = true;
      $("change-folder").focus();
    } catch (e) { showFolderProblem(e.message); }
  }
  function showFolderProblem(text) {
    const help = $("folder-typed").querySelector(".field-help");
    $("folder-typed").hidden = false;
    help.textContent = text;
  }
  $("folder-use").addEventListener("click", useTypedFolder);
  $("folder-input").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); useTypedFolder(); } });

  $("make").addEventListener("click", () => start());

  async function start() {
    if (!state.song || !state.choice.quality) return;
    const make = $("make");
    make.disabled = true;
    try {
      await api.start({ song: state.song.id, quality: state.choice.quality, keep: state.choice.keep, folder: state.choice.folder });
    } catch (e) {
      make.disabled = false;
      $("total-time").textContent = e.message;
      return;
    }
    beginRun();
  }

  // ---- 3. Making ------------------------------------------------------------------------------------------------------
  let pollTimer = 0, lastEtaPaint = 0;

  function beginRun() {
    state.run = { status: "running", steps: [], stems: [] };
    state.running = true;
    state.have = new Set();
    state.data = {};
    state.stemsShown = false;
    $("lanes").replaceChildren();
    $("progress-fill").dataset.step = "";
    $("problem").hidden = true;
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

  async function poll() {
    clearTimeout(pollTimer);
    let snap;
    try {
      snap = await api.run(Array.from(state.have));
    } catch (e) {
      if (e.gone) { showProblem({ message: e.message, hint: "" }, null); state.running = false; updateSteps(); return; }
      pollTimer = setTimeout(poll, 1000);
      return;
    }
    for (const [k, v] of Object.entries(snap.data || {})) { state.data[k] = v; state.have.add(k); }
    state.run = snap;
    renderRun(snap);
    if (snap.status === "running" || snap.status === "stopping") pollTimer = setTimeout(poll, 250);
    else finishRun(snap);
  }

  function finishRun(snap) {
    state.running = false;
    if (snap.status === "finished") { renderDone(snap); show("done"); }
    else if (snap.status === "stopped") { state.run = null; show("settings"); }
    else if (snap.status === "failed") { showProblem(snap.error, snap); updateSteps(); }
    else updateSteps();
  }

  function renderRun(snap) {
    renderRail(snap);
    const step = snap.steps.find((s) => s.status === "active") || snap.steps.find((s) => s.status === "failed");
    if (step && snap.status !== "failed") {
      setText($("now-title"), step.doing);
      setText($("now-explain"), step.explain);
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
      if (snap.status === "stopping") { setText($("eta-value"), ""); setText($("eta-label"), "Stopping…"); }
      else if (snap.remaining !== null && snap.remaining !== undefined) {
        setText($("eta-value"), etaValue(snap.remaining));
        setText($("eta-label"), "left (estimated)");
      } else { setText($("eta-value"), ""); setText($("eta-label"), ""); }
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
    const failed = snap && snap.steps.find((s) => s.status === "failed");
    setText($("problem-title"), failed ? failed.title + " failed" : "The conversion stopped");
    setText($("problem-text"), (error && error.message) || "");
    setText($("problem-hint"), (error && error.hint) || "");
    $("open-log").hidden = !snap;
    $("retry").focus();
  }
  $("retry").addEventListener("click", () => { if (!state.running) start(); });
  $("open-log").addEventListener("click", () => api.openLog().then((r) => setText($("problem-note"), (r && r.note) || ""), (e) => setText($("problem-note"), e.message)));

  // Stop, with one question: the work done cannot come back (STATE-07).
  const stopDialog = $("stop-dialog");
  $("stop").addEventListener("click", () => {
    if (!state.running) return;
    stopDialog.classList.add("entering");
    stopDialog.showModal();
    stopDialog.getBoundingClientRect();
    stopDialog.classList.remove("entering");
    $("stop-cancel").focus();
  });
  function closeDialog() {
    stopDialog.classList.add("leaving");
    setTimeout(() => { stopDialog.close(); stopDialog.classList.remove("leaving"); }, ms("--dur-modal-exit"));
  }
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
    $("notes-making").hidden = !box.querySelector('.lane[data-state="notes"]');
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
      text = "Almost silent: no notes";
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
    const sig = [w, h, !!env, !!roll, head.slice(0, 5), root.dataset.scheme, root.dataset.notes].join("|");
    if (!force && lane.dataset.drawn === sig) return;
    lane.dataset.drawn = sig;
    const tone = key === "song" ? "--song" : "--" + (STEMS[key] ? key : "other");
    const wave = lane.querySelector(".wave"), rc = lane.querySelector(".roll");
    for (const c of [wave, rc]) { if (c.width !== w || c.height !== h) { c.width = w; c.height = h; } }
    drawWave(wave, env, colour(tone), head === "" ? null : parseFloat(head));
    if (roll) drawNotes(rc, roll, colour(tone), state.run ? state.run.song_seconds : 0, key === "drums");
  }

  function drawNotes(c, roll, tone, seconds, drums) {
    if (root.dataset.notes === "staff") drawStaff(c, roll, tone, seconds, drums);
    else drawRoll(c, roll, tone, seconds);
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

  /* The same notes on a five-line staff: a picture of the melody, not a full score. Each note is placed by its
     letter name (C D E F G A B), centred on the track's middle note; no clef, because the lane is too small for one.
     Drums use cross heads at the fixed places of a printed drum part. Notes too close to the one before are left out. */
  const LETTER = [0, 0, 1, 1, 2, 3, 3, 4, 4, 5, 5, 6];
  // General MIDI drum note -> place on the staff, in half spaces from the middle line.
  function drumPlace(p) {
    if (p <= 36) return -3;                         // bass drum: bottom space
    if (p === 38 || p === 40 || p === 37 || p === 39) return 1;   // snare: third space
    if (p === 42 || p === 44 || p === 46) return 5;  // hi-hat: above the staff
    if (p >= 49) return 6;                          // cymbals: above the hi-hat
    return p < 45 ? -1 : 3;                         // low and high toms
  }
  function drawStaff(c, roll, tone, seconds, drums) {
    const g = c.getContext("2d");
    g.clearRect(0, 0, c.width, c.height);
    if (!roll.length || !seconds) return;
    const dpr = devicePixelRatio || 1;
    const gap = Math.round(Math.min(c.height / 9, 6 * dpr));
    const mid = Math.round(c.height / 2) + 0.5;
    const line = Math.max(1, Math.round(dpr));
    g.fillStyle = colour("--line-strong");
    for (let k = -2; k <= 2; k++) g.fillRect(0, Math.round(mid + k * gap - line / 2), c.width, line);
    const notes = [];
    for (let i = 0; i < roll.length; i += 3) {
      const p = roll[i + 2];
      notes.push([roll[i], drums ? drumPlace(p) : Math.floor(p / 12) * 7 + LETTER[p % 12]]);
    }
    notes.sort((a, b) => a[0] - b[0]);
    const byPitch = notes.map((n) => n[1]).sort((a, b) => a - b);
    const centre = drums ? 0 : byPitch[Math.floor(byPitch.length / 2)];
    const maxOff = Math.floor((c.height / 2 - gap * 0.6) / (gap / 2));
    const rx = gap * 0.62, ry = gap * 0.46, minDx = rx * 3.4, stem = gap * 3;
    g.fillStyle = tone;
    g.strokeStyle = tone;
    g.lineWidth = Math.max(1, dpr);
    let last = -Infinity, lastT = -1;
    for (const [t, step] of notes) {
      const same = Math.abs(t - lastT) < 0.02;                      // notes that start together are drawn as a chord
      const x = same ? last : (t / seconds) * c.width + rx;
      if (!same && x - last < minDx) continue;
      last = x; lastT = t;
      const off = Math.max(-maxOff, Math.min(maxOff, step - centre));
      const y = mid - off * gap / 2;
      for (let k = 6; k <= Math.abs(off); k += 2) {               // ledger lines above or below the staff
        const ly = Math.round(mid - Math.sign(off) * k * gap / 2 - line / 2);
        g.fillStyle = colour("--line-strong"); g.fillRect(x - rx * 1.7, ly, rx * 3.4, line); g.fillStyle = tone;
      }
      if (drums) {
        g.beginPath(); g.moveTo(x - rx, y - ry); g.lineTo(x + rx, y + ry); g.moveTo(x - rx, y + ry); g.lineTo(x + rx, y - ry); g.stroke();
      } else {
        g.beginPath(); g.ellipse(x, y, rx, ry, -0.35, 0, Math.PI * 2); g.fill();
      }
      const up = drums || off < 0;                                  // stems up below the middle line, down above it; drums up
      const sx = up ? x + rx - g.lineWidth / 2 : x - rx + g.lineWidth / 2;
      g.beginPath(); g.moveTo(sx, y); g.lineTo(sx, up ? y - stem : y + stem); g.stroke();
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
    const rows = [["File", f.file], ["Folder", f.folder], ["Tracks", n((f.tracks || []).length)], ["Notes", n(f.notes || 0)], ["Time", took(snap.elapsed)]];
    for (const [k, v] of rows) facts.append(el("dt", null, k), el("dd", null, v));
    setText($("done-note"), "");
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
    setText($("removed-summary"), "Parts left out of the file (" + removed.length + ")");
    const ul = $("removed-list");
    ul.replaceChildren();
    for (const r of removed) {
      const li = el("li");
      li.append(el("span", null, r.name), el("span", "count", n(r.notes) + " notes"), el("span", "why", r.reason));
      ul.appendChild(li);
    }
    const extras = f.extras || [];
    $("extras").hidden = !extras.length;
    const xl = $("extras-list");
    xl.replaceChildren();
    for (const x of extras) {
      const li = el("li");
      li.append(icon(x.kind === "folder" ? "folder" : "file"), el("span", null, x.name));
      xl.appendChild(li);
    }
    requestAnimationFrame(redrawAll);
  }

  // Final lanes take their colour and roll from the track, not from a stem key.
  const baseDraw = drawLane;
  drawLane = function (lane, force) {
    if (!lane.dataset.stem.startsWith("final-")) return baseDraw(lane, force);
    const plot = lane.querySelector(".lane-plot"), size = sizes.get(plot);
    if (!size || !size[0] || !state.run || !state.run.final) return;
    const i = Number(lane.dataset.stem.slice(6)), t = state.run.final.tracks[i];
    const roll = state.data["final:" + i];
    const sig = size.join("|") + "|" + root.dataset.scheme + "|" + root.dataset.notes + "|" + !!roll;
    if (!force && lane.dataset.drawn === sig) return;
    lane.dataset.drawn = sig;
    const rc = lane.querySelector(".roll");
    if (rc.width !== size[0] || rc.height !== size[1]) { rc.width = size[0]; rc.height = size[1]; }
    const tone = t.stem === "song" ? "--song" : "--" + (STEMS[t.stem] ? t.stem : "other");
    if (roll) drawNotes(rc, roll, colour(tone), state.run.song_seconds, t.stem === "drums");
  };

  $("show-folder").addEventListener("click", () => api.openFolder().then((r) => setText($("done-note"), (r && r.note) || ""), (e) => setText($("done-note"), e.message)));
  $("again").addEventListener("click", () => {
    state.run = null;
    state.song = null;
    q.value = "";
    showResults([]);
    message("", "");
    show("song", { focus: q });
  });

  // ---- Start --------------------------------------------------------------------------------------------------------
  async function hello() {
    try {
      const h = await api.hello();
      if (h.prefs && typeof h.prefs.signaturePlays === "number") state.signaturePlays = h.prefs.signaturePlays;
      if (h.example) $("example-tag").hidden = false;
      if (h.run && (h.run.status === "running" || h.run.status === "stopping")) {
        // The window was opened again while a run was busy: show it.
        state.song = h.run.song;
        artNode($("run-art"), state.song);
        setText($("run-title"), state.song.title);
        setText($("run-artist"), state.song.artist || "");
        state.run = h.run;
        state.running = true;
        show("making", { replace: true });
        poll();
      }
    } catch (e) { message("error", e.message); }
  }

  history.replaceState(null, "", "#song");
  updateSteps();
  q.focus();
  hello();
  window.addEventListener("pagehide", () => { if (api.bye) api.bye(); });
  setInterval(() => { if (!state.running && api.ping) api.ping().catch(() => {}); }, 60000);
})();
