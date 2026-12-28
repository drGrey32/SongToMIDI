/* Example backend for the SongToMIDI test page (tools/build_test_page.py). It answers like gui/server.py, with
   simulated songs, times, sounds and notes, so the navigation can be tested in a browser. Nothing is downloaded
   or saved. A run takes about 10 s. Search for "fail" to get a song whose download fails. */
"use strict";

(function () {
  const { VERSION, QUALITIES, SCORE, SOUNDS, STYLE, POPULAR } = window.SONGTOMIDI_EXAMPLE_DATA;       // made by tools/build_test_page.py
  const CATALOGUE = [
    ["Hotel California", "Eagles", "Hotel California (2013 Remaster)", 391],
    ["Hotel California (Live)", "Eagles", "Hell Freezes Over", 433],
    ["Take It Easy", "Eagles", "Eagles (2013 Remaster)", 211],
    ["Dreams", "Fleetwood Mac", "Rumours", 257],
    ["Go Your Own Way", "Fleetwood Mac", "Rumours", 223],
    ["Africa", "TOTO", "Toto IV", 295],
    ["Hold the Line", "TOTO", "Toto", 236],
    ["Wonderwall", "Oasis", "(What's the Story) Morning Glory?", 258],
    ["Don't Look Back in Anger", "Oasis", "(What's the Story) Morning Glory?", 289],
    ["Sweet Home Alabama", "Lynyrd Skynyrd", "Second Helping", 284],
    ["Brown Eyed Girl", "Van Morrison", "Blowin' Your Mind!", 183],
    ["Piano Man", "Billy Joel", "Piano Man", 339],
    ["Your Song", "Elton John", "Elton John", 241],
    ["Superstition", "Stevie Wonder", "Talking Book", 266],
    ["Englishman in New York", "Sting", "...Nothing Like the Sun", 265],
  ];
  const WIDE = [
    ["Rats Song - Jerma985", "Schmerbe Productions", "", 17, false, "Video"],
    ["Hotel California (Unplugged cover)", "Garage demo band", "", 402, false, "SoundCloud"],
  ];
  const FAIL = ["Blocked recording (example of a failed download)", "Example artist", "", 200];
  /* The qualities with their words come from the app (separate.MODELS); here, the size of the download (MB) and the speed. */
  const COSTS = { best: [700, 0.20], balanced: [0, 0.06], fast: [0, 0.04], none: [0, 0] };
  const MODELS = QUALITIES.map(([key, label, blurb, stems]) => [key, label, blurb, ...COSTS[key], stems]);
  const STEPS = [
    ["find", "Find", "Finding the song"],
    ["download", "Download", "Getting the song"],
    ["split", "Separate", "Separating the instruments"],
    ["notes", "Notes", "Writing down the notes"],
    ["combine", "Combine", "Putting it all together"],
    ["save", "Finish", "Writing the MIDI file"],
  ];
  const TITLES = { vocals: "Vocals", drums: "Drums", bass: "Bass", guitar: "Guitar", piano: "Piano", other: "Other", song: "Song" };
  // Simulated durations of each step in seconds of real time: a conversion needs about 10 s, and each step shows (the time shown is scaled to the
  // example estimate).
  const SIM = { download: 1, split: 3.5, notePerStem: 0.9, combine: 0.5, save: 0.2 };

  const update = { state: "idle" };
  const updateInfo = () => ({ current: VERSION, latest: VERSION, state: update.state, message: "", progress: null, canInstall: false });
  const songs = new Map();
  let keyboard = "", hidden = [], chosen = null;        // the settings of the user
  const ofKeyboard = (lists) => lists[keyboard] || lists[""];
  /* The keyboard on the USB cable. In the artifact (a page in a frame), one comes after 8 s. */
  let plugged = null;
  const plug = (model) => { plugged = model ? { model, keyboard: model, copied: null } : null; };
  if (window !== window.top) setTimeout(plug, 8000, "PSR-SX720");
  /* { path: size, or null for a folder }. The paths go to the page as in the app: hexadecimal digits */
  const onKeyboard = { "0:\\Expansion": null, "0:\\MULTI PAD": null, "0:\\PLAYLIST": null, "0:\\REGIST": null, "0:\\SONG": null, "0:\\STYLE": null, "0:\\TEXT": null, "0:\\SONG\\MISC_IMP": null,
    "0:\\SONG\\My waltz.mid": 41200, "0:\\SONG\\MISC_IMP\\Old demo.mid": 11841, "0:\\STYLE\\60s Shuffle.sty": 48211, "0:\\STYLE\\Take It Easy - Eagles.sty": 39870,
    "0:\\REGIST\\Sunday.rgt": 212400, "0:\\PLAYLIST\\Band night.plt": 5200 };
  const FUNCTIONS = ["copy", "delete", "rename", "folder", "move"];
  const hex = (text) => Array.from(text, (c) => c.charCodeAt(0).toString(16).padStart(2, "0")).join(""), unhex = (path) => path.replace(/../g, (x) => String.fromCharCode(parseInt(x, 16)));
  const inFolder = (path) => Object.keys(onKeyboard).filter((p) => p.startsWith(path + "\\") && !p.slice(path.length + 1).includes("\\")).map((p) => {
    const isFolder = onKeyboard[p] === null, pack = p.includes("Expansion");
    return { name: p.slice(path.length + 1), path: hex(p), folder: isFolder, bytes: isFolder ? 4096 : onKeyboard[p], fixed: pack || (isFolder && path === "0:"), takes: isFolder && !pack };
  }).sort((a, b) => b.folder - a.folder || a.name.localeCompare(b.name));
  const FREE = 1061703680, folderNow = (path) => ({ path: hex(path), rows: inFolder(path), free: FREE });
  const kinds = () => chosen || (keyboard && keyboard !== "none" ? ["midi", "style"] : ["midi"]);
  let nextId = 1, firstUse = true, folder = "C:\\Users\\You\\Music\\SongToMIDI", run = null;
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));

  let previewUrl = "";
  /* The well-known songs for the words that are typed so far, the most-played one first: as search.strength and popular.find */
  const fold = (text) => text.replace(/(?<=\p{L})['’](?=\p{L})/gu, "").normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase().replaceAll("&", " and ").replace(/[^\p{L}\p{N}]+/gu, " ").trim();
  const LIST = POPULAR.concat(CATALOGUE.filter((s) => !POPULAR.some((x) => fold(x[0]) === fold(s[0]))).map((s) => [...s, 1]))
    .map((s) => ({ song: s.slice(0, 4), plays: s[4], title: fold(s[0].replace(/\s*[([][^)\]]*(remaster|official|version)[^)\]]*[)\]]/i, "")), artist: fold(s[1]) }));
  function strength(q, title, artist) {
    const bare = (x) => x.replace(/^(the|a|an) /, ""), starts = (x) => x.startsWith(q) || bare(x).startsWith(q), each = q.split(" "), all = " " + title + " " + artist + " ";
    if (!all.includes(" " + q)) return each.length < 2 || each.some((w) => !all.includes(" " + w)) ? 0 : each.length > 2 || each[each.length - 1].length > 2 ? 1 : 0.1;
    if (title === q || bare(title) === q) return 3;
    if (starts(title)) return 1;
    if (starts(artist)) return q.length > 2 && q !== "the" ? 1 : 0.02;
    if (q.length < 3) return 0;
    return (" " + artist + " ").includes(" " + q + " ") || !(" " + title).includes(" " + q) && !(" " + artist).includes(" " + q) ? 1 : 0.1;
  }
  const best = (q) => LIST.map((x) => [x.plays * strength(fold(q), x.title, x.artist), x.song]).filter((x) => x[0]).sort((a, b) => b[0] - a[0]).slice(0, 10).map((x) => x[1]);
  function keep(s) {
    const id = "ex" + nextId++;
    const song = { id, title: s[0], artist: s[1], album: s[2], seconds: s[3], length: clock(s[3]), thumb: "", path: !!s[4], kind: s[5] || "Song" };
    songs.set(id, song);
    return song;
  }
  function clock(sec) { const s = Math.round(sec); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); }
  function fail(message, hint = "") { throw Object.assign(new Error(message), { hint }); }
  function niceName(song) { return song.title.replace(/[<>:"/\\|?*]/g, "") + (song.artist ? " - " + song.artist : "") + ".mid"; }

  // A small seeded random generator, so one song gives the same example sound and notes each time.
  function rng(seed) { let x = seed >>> 0 || 1; return () => ((x = (x * 1664525 + 1013904223) >>> 0) / 4294967296); }
  function seedOf(text) { let h = 2166136261; for (const c of text) h = Math.imul(h ^ c.charCodeAt(0), 16777619); return h >>> 0; }

  function envelope(seed, shape) {
    const r = rng(seed), out = [];
    for (let i = 0; i < 240; i++) {
      const t = i / 240;
      const section = t < 0.08 ? 0.35 : t < 0.3 ? 0.65 : t < 0.45 ? 0.95 : t < 0.62 ? 0.7 : t < 0.82 ? 1 : t < 0.94 ? 0.8 : 0.3;
      const v = shape(t, section) * (0.75 + 0.25 * Math.sin(i * 0.9 + seed % 7)) * (0.8 + 0.4 * r());
      out.push(Math.round(Math.max(0, Math.min(1, v)) * 1000) / 1000);
    }
    return out;
  }
  const SHAPES = {
    song: (t, s) => s,
    vocals: (t, s) => (t < 0.08 || (t > 0.45 && t < 0.52) ? 0.05 : s * 0.85),
    drums: (t, s) => (t < 0.06 ? 0.05 : 0.6 + 0.3 * s),
    bass: (t, s) => (t < 0.08 ? 0.1 : 0.5 + 0.2 * s),
    guitar: (t, s) => 0.3 + 0.5 * s,
    piano: () => 0.03,
    other: (t, s) => 0.15 + 0.3 * s,
  };
  function roll(seed, key, seconds) {
    const r = rng(seed + key.length * 101), notes = [];
    const spec = {
      vocals: [60, 12, 0.45, 0.4], drums: [36, 10, 0.5, 0.1], bass: [36, 12, 0.5, 0.45], guitar: [52, 14, 0.7, 0.6],
      piano: [55, 18, 0.9, 0.8], other: [64, 20, 1.2, 0.9], song: [48, 30, 0.2, 0.3],
    }[key];
    let t = key === "drums" ? 4 : 2, p = spec[0] + 5;
    while (t < seconds - 2 && notes.length < 9000) {
      const quiet = key === "vocals" && t / seconds > 0.45 && t / seconds < 0.52;
      if (!quiet) {
        if (key === "drums") { for (const d of [36, 42, r() > 0.5 ? 38 : 42]) notes.push(t, t + 0.1, d); }
        else {
          p = Math.max(spec[0], Math.min(spec[0] + spec[1], p + Math.round((r() - 0.5) * 6)));
          notes.push(t, t + spec[3] * (0.6 + r()), p);
          if (key === "guitar" || key === "piano") notes.push(t, t + spec[3], p + 4, t, t + spec[3], p + 7);
        }
      }
      t += spec[2] * (0.6 + r() * 0.8);
    }
    return notes.map((v, i) => (i % 3 === 2 ? v : Math.round(v * 1000) / 1000));
  }

  function estimate(m, secs, split) {
    const voices = split === false || m[0] === "none" ? 0 : 8 + (m[0] === "best" ? 0.2 : 0.05) * secs + (m[0] === "best" && firstUse ? 180 : 0);
    const sep = m[0] === "none" ? 0 : 8 + m[4] * secs + (m[0] === "best" && firstUse ? 140 : 0);
    const notes = 10 + 0.08 * secs * ((m[5].length || 1) + (voices ? 1 : 0));
    return Math.round(15 + sep + voices + notes + 3);
  }

  function snapshot(have) {
    const now = performance.now(), R = run, data = {};
    const add = (k, v) => { if (v && !have.includes(k)) data[k] = v; };
    const t = (now - R.t0) / 1000;
    const stemKeys = R.model[5];
    const plan = [["find", 0.1], ["download", SIM.download], ["split", stemKeys.length ? SIM.split : 0],
      ["notes", SIM.notePerStem * Math.max(1, stemKeys.filter((k) => k !== "piano").length)], ["combine", SIM.combine], ["save", SIM.save]];
    let at = 0, current = null;
    const steps = STEPS.map((d, i) => {
      const len = plan[i][1], start = at, end = at + len;
      at = end;
      let status = "waiting", fraction = 0;
      if (d[0] === "split" && !len) status = t >= start ? "skipped" : "waiting";
      else if (t >= end) { status = "done"; fraction = 1; }
      else if (t >= start) { status = "active"; fraction = (t - start) / len; current = { key: d[0], start, len }; }
      return { key: d[0], title: d[1], doing: d[2], status, fraction, phase: "", detail: "", now: {}, _start: start, _len: len };
    });
    if (R.stopAt && now >= R.stopAt) R.status = "stopped";
    if (R.fails && t >= 0.1 + SIM.download / 2) { R.status = "failed"; }
    if (!R.status && t >= at) R.status = "finished";
    if (R.status === "failed") {
      const s = steps[1]; s.status = "failed";
      for (const x of steps.slice(2)) { x.status = "waiting"; x.fraction = 0; }
    }

    // "Split instruments into parts": the example splits the Vocals track into lead and backing vocals. As the real
    // note writer does, the lead vocals come first, then the backing vocals.
    const halves = { lead: [], backing: [] };
    if (stemKeys.length && R.split) for (let j = 0; j < R.rolls.vocals.length; j += 3) halves[j / 3 % 3 === 2 ? "backing" : "lead"].push(...R.rolls.vocals.slice(j, j + 3));

    // Live text of the running step, with example numbers.
    const secs = R.song.seconds, scale = R.estimate / at;
    const live = [], first = R.model[0] === "best" && R.firstUse, passes = R.model[0] === "best" ? 1 : 2;
    const heard = stemKeys.filter((k) => k !== "piano"), voicesFrom = R.split ? 0.82 : 1, listenFrom = first ? 0.35 : 0.06;
    for (const s of steps) {
      if (s.status !== "active") continue;
      if (s.key === "download") {
        const mb = 9.4, done = Math.min(mb, s.fraction / 0.8 * mb);
        s.phase = s.fraction < 0.8 ? "Downloading the best-quality audio" : "Making a high-quality MP3 (320 kbps)";
        s.detail = s.fraction < 0.8 ? done.toFixed(1) + " MB of " + mb.toFixed(1) + " MB, 2.3 MB/s" : "";
        s.now = s.fraction < 0.8 ? { key: "song", at: done / mb } : { key: "ready" };
      } else if (s.key === "split") {
        const fr = s.fraction;
        if (first && fr < 0.3) { s.phase = "Getting the separation model (one-time download)"; s.detail = Math.round(fr / 0.3 * 700) + " MB of 700 MB"; s.now = { key: "model", at: fr / 0.3 }; }
        else if (fr < listenFrom) { s.phase = "Loading the separation model"; s.now = { key: "load" }; }
        else if (fr < voicesFrom) {
          // Like the real models: the sound comes in pieces, each a little after the other
          const all = (fr - listenFrom) / (voicesFrom - listenFrom) * passes, pass = Math.floor(all), done = Math.floor((all - pass) * 30) / 30;
          s.phase = "Listening and pulling the instruments apart";
          s.now = { key: "listen", at: done, pass: pass + 1, then: "voices" };
        } else { s.phase = "Splitting lead and backing vocals"; s.now = { key: "voices", stem: "vocals", at: Math.floor((fr - voicesFrom) / (1 - voicesFrom) * 20) / 20 }; }
        live.push(Math.max(0, Math.min(30, Math.floor((fr - listenFrom) / (voicesFrom - listenFrom) * passes * 30))));
      } else if (s.key === "notes") {
        const todo = stemKeys.length ? stemKeys.filter((k) => k !== "piano") : ["song"];
        const i = Math.min(todo.length - 1, Math.floor(s.fraction * todo.length));
        s.phase = "Track " + (i + 1) + " of " + todo.length + ": " + (TITLES[todo[i]] || "Song");
        const own = s.fraction * todo.length - i, stage = todo[i] === "drums" ? 3 : own < 0.8 ? 0 : own < 0.87 ? 1 : 2;
        s.now = { key: "write", stems: [todo[i]], group: todo[i] === "vocals" && R.split ? "lead" : "", n: i + 1, of: todo.length, stage, at: stage === 3 ? Math.floor(own * 24) / 24 : stage ? null : Math.floor(own / 0.8 * 24) / 24 };
        if (s.now.group) {
          const second = own >= 0.5, half = second ? own * 2 - 1 : own * 2, st = half < 0.8 ? 0 : half < 0.9 ? 1 : 2;
          Object.assign(s.now, { group: second ? "backing" : "lead", stage: st, at: st ? null : Math.floor(half / 0.8 * 24) / 24 });
        }
      } else if (s.key === "combine") { s.phase = "Joining the tracks and removing leaks"; s.now = { key: s.fraction < 0.6 ? (R.split ? "tunes" : "combine") : s.fraction < 0.8 ? "sounds" : "beats" }; }
      else if (s.key === "save") { s.phase = "Writing the MIDI file"; s.now = { key: "save" }; }
    }

    // Sound and notes appear as the steps finish.
    const dl = steps[1], split = steps[2], notesStep = steps[3];
    const stems = [];
    // The first draft of the notes, in 24 pieces, up to where the note writer is
    const nowNotes = notesStep.status === "active" ? notesStep.now : {};
    const found = {};
    const keysOf = (k) => k === "vocals" && R.split ? ["vocals/lead", "vocals/backing"] : [k];
    (stemKeys.length ? heard : ["song"]).forEach((stem, i) => keysOf(stem).forEach((k, half) => {
      const second = nowNotes.group === "backing";
      const upTo = i + 1 === nowNotes.n && half === 0 && second ? 24 : i + 1 === nowNotes.n && half === 1 && !second ? 0 : k === "drums" && i + 1 === nowNotes.n ? (nowNotes.at > 0.17 ? 24 : 0) : notesStep.status === "done" || i + 1 < nowNotes.n ? 24 : i + 1 === nowNotes.n ? (nowNotes.stage ? 24 : nowNotes.at * 24) : 0;
      const all = k.includes("/") ? halves[k.slice(7)] : R.rolls[k], piece = Array.from({ length: 24 }, () => []);
      found[k] = 0;
      if (!upTo) return;
      for (let j = 0; j < all.length; j += 3) {
        const column = Math.min(23, Math.floor(all[j] / secs * 24));
        if (column < upTo) { piece[column].push(all[j], all[j + 1], all[j + 2]); found[k]++; }
      }
      piece.forEach((v, column) => { if (column < upTo && v.length) add("draft:" + k + ":" + column, v); });
    }));
    if (split.status === "active") {
      for (let c = 0; c < (live[0] || 0); c++) {
        const v = {};
        for (const k of stemKeys) v[k] = R.env[k].slice(c * 8, c * 8 + 8);
        add("live:" + c, { at: c * 8, v });
      }
      for (const k of stemKeys) stems.push({ key: k, title: TITLES[k], status: "waiting", notes: 0, found: 0, parts: [], skipped_reason: "" });
    }
    if (dl.status === "done" || (dl.status === "active" && dl.fraction > 0.9)) add("env:song", R.env.song);
    if (!stemKeys.length) {
      const st = notesStep.status === "done" ? "done" : notesStep.status === "active" ? "active" : "waiting";
      stems.push({ key: "song", title: "Song", status: st, found: found.song || 0, notes: st === "done" ? R.rolls.song.length / 3 : 0, parts: [], skipped_reason: "" });
      if (st === "done") add("roll:song", R.rolls.song);
    } else if (split.status === "done") {
      const todo = stemKeys.filter((k) => k !== "piano");
      todo.forEach((k) => add("env:" + k, R.env[k]));
      add("env:piano", stemKeys.includes("piano") ? R.env.piano : null);
      for (const k of stemKeys) {
        const quiet = k === "piano";
        const j = todo.indexOf(k), per = notesStep._len / todo.length;
        const local = (t - notesStep._start - j * per) / per;
        const st = quiet ? "waiting" : notesStep.status === "done" || local >= 1 ? "done" : local >= 0 && notesStep.status === "active" ? "active" : "waiting";
        if (st === "done") add("roll:" + k, R.rolls[k]);
        const parts = keysOf(k).length < 2 ? [] : ["lead", "backing"].map((name) => {
          const notes = halves[name], second = nowNotes.group === "backing";
          const ps = st === "done" || (st === "active" && name === "lead" && second) ? "done" : st === "active" && (name === "lead") === !second ? "active" : "waiting";
          add("env:vocals/" + name, R.env.vocals.map((v, c) => v * (name === "lead" ? 0.9 : 0.35 + 0.15 * Math.sin(c / 9))));
          if (ps === "done") add("roll:vocals/" + name, notes);
          return { name, status: ps, notes: ps === "done" ? notes.length / 3 : 0, found: found["vocals/" + name] || 0 };
        });
        if (parts.length) found[k] = parts.reduce((a, p) => a + p.found, 0);
        stems.push({ key: k, title: TITLES[k], parts, status: st, found: found[k] || 0, notes: st === "done" ? R.rolls[k].length / 3 : 0,
          skipped_reason: quiet ? "almost silent: this song has no real part for it" : "" });
      }
    }


    let remaining = null;
    if (current) remaining = (current.len * (1 - (t - current.start) / current.len) + steps.filter((s) => s.status === "waiting").reduce((a, s) => a + s._len, 0)) * scale;

    let final = null, tracks = [];
    if (R.status === "finished" || steps[4].status === "done" || steps[4].fraction >= 0.9) {
      const keys = stemKeys.length ? stemKeys.filter((k) => k !== "piano") : ["song"];
      final = { tracks: [], removed: [], files: [], note: "",
        music: "96 BPM, 4/4 time, G major" };          // the same as the example score sheet
      keys.forEach((k) => {
        if (k === "vocals" && R.split) {
          const { lead, backing } = halves;
          final.tracks.push({ name: "Lead vocals", notes: lead.length / 3, stem: k }, { name: "Backing vocals", notes: backing.length / 3, stem: k });
          add("final:" + (final.tracks.length - 2), lead);
          add("final:" + (final.tracks.length - 1), backing);
        } else if (k === "guitar" && R.split) {
          // ... and the Guitar track into melody and chords
          const all = R.rolls[k], melody = [], chords = [];
          for (let j = 0; j < all.length; j += 3) (all[j] < secs * 0.35 ? melody : chords).push(...all.slice(j, j + 3));
          final.tracks.push({ name: "Electric lead guitar", notes: melody.length / 3, stem: k }, { name: "Strummed acoustic guitar", notes: chords.length / 3, stem: k });
          add("final:" + (final.tracks.length - 2), melody);
          add("final:" + (final.tracks.length - 1), chords);
        } else {
          final.tracks.push({ name: k === "other" ? "Strings" : TITLES[k], notes: R.rolls[k].length / 3, stem: k });
          add("final:" + (final.tracks.length - 1), R.rolls[k]);
        }
      });
      if (stemKeys.length) {
        final.removed.push({ name: "Vocals · Drums", notes: 51, reason: "Drums that leaked into this track" });
        final.removed.push({ name: "Other · synth lead", notes: 5, reason: "Too few notes for a part" });
        final.removed.push({ name: "Guitar", notes: 14, reason: "Notes that leaked in from the Vocals track" });
        final.removed.push({ name: "Bass", notes: 3, reason: "Ghost notes: very short, with no other notes near them" });
        for (const x of final.removed) x.moved = false;
      }
      tracks = final.tracks;
      if (R.status !== "finished") final = null;
    }
    if (final) {
      final.files = filesOf(R);
      final.yamaha = true;
      final.score = R.score;             // "Show score sheet" applies at once, also after the run
      if (final.score) add("score", Object.assign({}, SCORE, { title: R.song.title, artist: R.song.artist }));
    }

    const status = R.status || (R.stopAt ? "stopping" : "running");
    return {
      status, title: status === "finished" || status === "running" ? { finished: "Ready", running: "Converting" }[status] + ": " + R.song.title : "SongToMIDI",
      steps: steps.map(({ _start, _len, ...s }) => ({ ...s, fraction: Math.round(s.fraction * 10000) / 10000 })),
      remaining, stems, tracks, final,
      song: R.song, job: { quality: R.model[0] }, song_seconds: secs, silent: false, slow: false,
      error: status === "failed" ? { message: "YouTube did not let SongToMIDI download this song, and SongToMIDI found no other copy.", hint: "This can happen on a VPN or on a shared network. Wait a few minutes, then try again. You can also open an audio file of the song.\n(Details: this is an example failure.)" } : null,
      data,
    };
  }

  /* The Yamaha screen: 96 BPM, 4 bars of G D Em C, phrases of 8 bars. */

  /* The files that the user saved: R.saved = { kind: { name, folder, state } } (saving.py, Backend.save) */
  const ENDS = { midi: ".mid", style: ".sty", lyrics: " - lyrics and chords.txt", app: " (Yamaha).mid", score: ".musicxml", mp3: ".mp3", tracks: " - instrument sounds" };
  const stateOf = (kind) => (kind === "score" ? JSON.stringify(hidden) : kind === "style" || kind === "app" ? JSON.stringify([kept || {}, keyboard]) : kind === "lyrics" ? String((kept && kept.shift) || 0) : "");
  function filesOf(R) {
    const shown = Object.keys(ENDS).filter((k) => (keyboard !== "none" || !["style", "app"].includes(k)) && (k !== "tracks" || R.model[5].length));
    return shown.map((kind) => { const f = R.saved[kind]; return Object.assign({ kind, name: "", folder: "" }, f && f.state === stateOf(kind) && { name: f.name, folder: f.folder }, ["style", "lyrics"].includes(kind) && { sent: isSent(R, kind) }); });
  }
  const isSent = (R, kind) => (R.sent || {})[kind] === stateOf(kind);
  /* Lyrics with chords (lyrics.py, sheet): invented words, with the chords of the example style */
  const LINES = [["These words are ", "only an example, ", "so read them as ", "a test"], ["The chords are ", "over the words ", "where the hand ", "comes to rest"],
    ["Sing the next ", "line of the song ", "when the bar ", "goes around"], ["And the chord ", "always changes ", "above its ", "own sound"]];
  function lyrics(choice) {
    const y = yamaha(), shift = (choice && choice.shift) || 0, name = (i) => y.chordNames[shift][y.chords[i].join()], count = {}, parts = [];
    const NAMES = { intro: "Intro", ending: "Ending", verse: "Verse", chorus: "Chorus", bridge: "Bridge", solo: "Interlude" };
    for (const [a, b, , role] of y.phrases) {
      const bars = []; for (let k = a; k < b; k++) bars.push([name(k * 4)]);
      const sung = ["verse", "chorus", "bridge"].includes(role), start = role === "chorus" ? 2 : 0, lines = [];
      count[role] = (count[role] || 0) + 1;
      for (let k = 0; k < bars.length; k += 4) lines.push(sung ? { cells: LINES[(start + k / 4) % 4].map((w, i) => [(bars[k + i] || [""])[0], w]) } : { bars: bars.slice(k, k + 4) });
      parts.push({ name: NAMES[role] + (sung ? " " + count[role] : ""), lines });
    }
    return { title: run.song.title, artist: run.song.artist, key: y.keys.find((k) => k.shift === shift).name, time: "4/4", tempo: 96, parts };
  }
  /* As yamaha.loud: all instruments are as loud as the others. The drums start in Main B, and the strings play from Main C on */
  const loudOf = (sections, parts) => Object.fromEntries(sections.map((s) => [s.name, Object.fromEntries(Object.values(parts)
    .filter((part) => part && !(part === "Pad" && /[AB]$/.test(s.name)) && !(part === "Rhy2" && s.name === "Main A")).map((part) => [part, 0]))]));
  function yamaha() {
    const base = ofKeyboard(STYLE), secs = run.song.seconds, beat = 60 / 96;
    const count = Math.floor((secs - 1) / beat / 4), beats = [], lines = [], chords = [], phrases = [];
    for (let i = 0; i <= count * 4; i++) { beats.push(0.8 + i * beat); if (i % 4 === 0) lines.push(i); }
    for (let i = 0; i < count * 4; i++) chords.push([[7, 0, -1], [2, 0, -1], [4, 1, -1], [0, 0, -1]][Math.floor(i / 4) % 4]);
    const order = ["intro", "A", "B", "C", "B", "C", "D", "C"];
    for (let b = 0, i = 0; b < count; i++) { const n = i ? Math.min(8, count - b) : 4; const tag = b + n >= count ? "ending" : order[i] || "BC"[i % 2]; phrases.push([b, b + n, tag, { intro: "intro", ending: "ending", D: "solo", C: "chorus" }[tag] || "verse", b, n, Math.max(0, b - 1)]); b += n; }
    const at = (tag) => (phrases.find((p) => p[2] === tag) || phrases[1]);
    const mine = Object.values((kept && kept.chosen) || {}), every = ofKeyboard(SOUNDS);
    const names = Object.fromEntries([...every.notes, ...every.drums].flatMap((g) => g[1]).filter((x) => mine.includes(x[0])).map((x) => [x[0], x[1]]));
    const sections = [{ name: "Intro 1", bar: 0, bars: 4 }, { name: "Intro 2", bar: 2, bars: 2 }, { name: "Intro 3", bar: at("D")[0], bars: 8 }];
    for (const x of ["A", "B", "C", "D"]) sections.push({ name: "Main " + x, bar: at(x)[4], bars: at(x)[5] }, { name: "Fill " + x, bar: at(x)[6], bars: 1 });
    sections.push({ name: "Break", bar: at("C")[4], bars: 1 }, { name: "Ending 1", bar: count - 5, bars: 5 }, { name: "Ending 2", bar: count - 2, bars: 2 }, { name: "Ending 3", bar: count - 9, bars: 9 });
    return Object.assign({}, base, { tempo: 96, compound: false, roles: { "Main A": "verse", "Main B": "verse", "Main C": "chorus", "Main D": "solo" }, looks: { "Main A": "without drums", "Main B": "with drums" }, final: [count - 1, count], stop: at("C")[4], seconds: secs, beats, lines, chords, phrases, sections, keyboard, soundNames: names, choice: kept || {},
      slows: {}, loud: loudOf((kept && kept.sections) || sections, Object.fromEntries(base.tracks.map((t) => [t.id, kept && kept.parts && t.id in kept.parts ? kept.parts[t.id] : t.part]))),
      audio: ["vocals", "drums", "bass", "guitar", "piano", "other"].filter((k) => base.tracks.some((t) => t.stem === k)) });
  }

  function newRun(song, job, t0) {
    const m = MODELS.find((x) => x[0] === job.quality), seed = seedOf(song.title + song.artist), env = {}, rolls = {};
    for (const k of ["song", ...m[5]]) env[k] = envelope(seed + k.length, SHAPES[k]);
    for (const k of m[5].length ? m[5] : ["song"]) rolls[k] = roll(seed, k, song.seconds);
    return { song, model: m, saved: {}, score: prefs().score === "on", split: job.split !== false && m[0] !== "none", t0, env, rolls, status: null,
      stopAt: 0, fails: song.title === FAIL[0], firstUse, estimate: estimate(m, song.seconds, job.split !== false) };
  }
  let kept = null, removed = null;
  const pasts = [["Africa", 26], ["Take It Easy", 5]].map(([title, hours], i) => {
    const song = CATALOGUE.find((s) => s[0] === title);
    return song && { id: "example" + i, run: newRun(keep(song), { quality: "best" }, -1e9), choice: null, used: Date.now() / 1000 - hours * 3600 };
  }).filter(Boolean);
  function remember(now) {
    if (pasts.some((p) => p.run === now)) return;
    const old = pasts.findIndex((p) => p.run.song.title === now.song.title);
    if (old >= 0) pasts.splice(old, 1);
    pasts.push({ id: "past" + Math.round(now.t0), run: now, choice: null, used: Date.now() / 1000 });
    pasts.sort((a, b) => b.used - a.used).splice(6);
  }
  function pastList() {
    const list = pasts.slice().sort((a, b) => b.used - a.used).map((p) => ({ id: p.id, song: p.run.song, made: p.used, bytes: Math.round(p.run.song.seconds * 92e3), there: Object.keys(p.run.saved).length > 0, unsaved: !Object.keys(p.run.saved).length }));
    return { songs: list, busy: false };
  }

  /* A WAV file (mono, 16 bits) of the samples that sound(seconds) gives, from -1 to 1. */
  function wave(seconds, sound) {
    const rate = 22050, n = Math.round(seconds * rate), buf = new ArrayBuffer(44 + n * 2), v = new DataView(buf);
    const text = (at, s) => { for (let i = 0; i < s.length; i++) v.setUint8(at + i, s.charCodeAt(i)); };
    text(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); text(8, "WAVEfmt "); v.setUint32(16, 16, true);
    v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true);
    v.setUint16(32, 2, true); v.setUint16(34, 16, true); text(36, "data"); v.setUint32(40, n * 2, true);
    for (let i = 0; i < n; i++) v.setInt16(44 + i * 2, Math.round(Math.max(-1, Math.min(1, sound(i / rate))) * 12000), true);
    return buf;
  }

  function prefs() {
    const usual = { score: "off", split: "on", keyboard: "", scoreHide: [], signaturePlays: 0 };
    try { return Object.assign(usual, { save: kinds() }, JSON.parse(localStorage.getItem("songtomidi-display"))); } catch { return Object.assign(usual, { save: kinds() }); }
  }

  window.SONGTOMIDI_EXAMPLE = {
    async hello() { return { prefs: prefs(), folder, run: null, example: true, native: false, version: VERSION, update: updateInfo(), interrupted: null, updated: null, keyboard: plugged }; },
    async search(q, wide) {
      // Like the real search: the well-known songs, then the wide search when nothing matches well. "jerma rats" is found
      // only by the wide search (a video); words that match nothing give spelling suggestions.
      await wait(wide ? 900 + Math.random() * 600 : 250 + Math.random() * 300);
      const words = q.toLowerCase().split(/\s+/).filter(Boolean);
      let list = best(q);
      const weak = !list.length;
      if (wide) list = list.concat(WIDE.filter((s) => words.some((w) => w.length > 2 && (s[0] + " " + s[1]).toLowerCase().includes(w))));
      if (/fail|error/.test(q.toLowerCase())) list = [FAIL, ...list];
      const suggestions = wide && !list.length ? ["hotel california eagles", "hotel california"] : [];
      return { songs: list.slice(0, 10).map(keep), weak: weak && list.length > 0 || (!wide && !list.length), wide: !!wide, pending: false, suggestions };
    },
    async quick(q) { return { songs: best(q).map(keep) }; },         // from the list in the app: at once
    async preview(id) {
      await wait(700);
      if (!songs.has(id)) fail("That song is no longer in the list. Search for it again.");
      return { id };
    },
    previewSrc() {
      // An example sound: 20 s of a soft chord (the real window plays the song)
      if (!previewUrl) {
        const buf = wave(20, (t) => (Math.sin(2 * Math.PI * 220 * t) + Math.sin(2 * Math.PI * 277.2 * t) + Math.sin(2 * Math.PI * 329.6 * t)) / 6 * Math.exp(-6 * (t % 0.5)));
        previewUrl = URL.createObjectURL(new Blob([buf], { type: "audio/wav" }));
      }
      return previewUrl;
    },
    async resolve(text) {
      await wait(500);
      if (/https?:|^spotify:|^[\w-]+\.[\w.-]+\//i.test(text)) return { song: keep(CATALOGUE[0]) };
      fail("There is no audio file at that path.", "Check the path, or drag the file into the window.");
    },
    async upload(file) {
      await wait(300);
      const base = file.name.replace(/\.[^.]+$/, "");
      const [artist, title] = base.includes(" - ") ? base.split(" - ", 2) : ["", base];
      return { song: keep([title, artist, "", 214, true]) };
    },
    async pickFile() { await wait(200); return { song: keep(["My recording", "", "", 187, true]) }; },
    async pickFolder() {
      await wait(200);
      folder = folder.endsWith("SongToMIDI") ? "D:\\Music\\MIDI files" : "C:\\Users\\You\\Music\\SongToMIDI";
      return { folder };
    },
    async checkFolder(f) { return { folder: f }; },
    async options(id) {
      await wait(700);
      const song = songs.get(id);
      const secs = song.seconds || 210;
      return {
        hardware: { note: "", action: "" },
        recommended: "best",
        qualities: MODELS.map((m) => ({ key: m[0], label: m[1], blurb: m[2], seconds: estimate(m, secs), seconds_one: estimate(m, secs, false),
          download_mb: m[0] === "best" && firstUse ? m[3] : 0, voices_mb: m[0] === "best" && firstUse ? 913 : 0 })),
        folder, song_seconds: secs, length_known: true,
        length_note: secs > 900 ? "This recording is " + Math.round(secs / 60) + " minutes long. A long recording takes much more time and memory than a song." : "",
      };
    },
    async start(job) {
      kept = null;
      run = newRun(songs.get(job.song), job, performance.now());
      return { ok: true };
    },
    async run(have) {
      await wait(20);
      const s = snapshot(have);
      if (s.status === "finished" && run.model[0] === "best") firstUse = false;
      if (s.status === "finished") remember(run);
      return s;
    },
    // the last 6 songs, in the memory of this page only
    async history() { await wait(30); return pastList(); },
    async historyOpen(id) {
      await wait(120);
      const p = pasts.find((x) => x.id === id);
      run = p.run; kept = p.choice; run.score = prefs().score === "on"; p.used = Date.now() / 1000;
      return snapshot([]);
    },
    async historyFiles() { return { note: "Example only: in the app, this opens the folder with the files." }; },
    async historyRemove(id) { const at = pasts.findIndex((x) => x.id === id); removed = pasts.splice(at, 1)[0]; return pastList(); },
    async historyBringBack() { pasts.push(removed); return pastList(); },
    async stop() { if (run && !run.status) run.stopAt = performance.now() + 700; return { ok: true }; },
    async openFolder() { return { note: "Example only: in the app, this opens the folder with the file selected." }; },
    async save(job) {
      if (job.choice) await this.yamahaKeep(job.choice);
      await wait(200);
      folder = job.folder;
      for (const kind of job.kinds) run.saved[kind] = { name: niceName(run.song).replace(/\.mid$/, ENDS[kind]), folder, state: stateOf(kind) };
      return { files: filesOf(run), folder, problem: "" };
    },
    async openLog() { return { note: "Example only: in the app, this opens the log file." }; },
    async savePrefs(p) {
      if (p && typeof p.folder === "string") folder = p.folder;
      if (p && typeof p.keyboard === "string") keyboard = p.keyboard;
      if (p && p.save) chosen = p.save;
      if (p && p.scoreHide) hidden = p.scoreHide;
      if (p && run && (p.score === "on" || p.score === "off")) run.score = p.score === "on";
      return { save: kinds() };
    },
    async printScore() { return { ok: true }; },
    async yamaha() { await wait(60); return yamaha(); },
    async yamahaSounds() { await wait(60); return ofKeyboard(SOUNDS); },
    async yamahaExample(track) { return this.example(yamaha().tracks.find((t) => t.id === track).stem, 13.3, 21.3); },
    async yamahaPiece(choice, name, part, line = null, slow = null) {      // simple sounds, another tone for each sound that the user chooses; then 2 s in which they ring out
      const y = yamaha(), s = choice.sections.find((x) => x.name === name), at = (b) => y.beats[y.lines[b] + (choice.beat || 0)];
      const t = y.tracks.find((q) => choice.parts[q.id] === part);
      const from = at(s.bar), end = at(s.bar + (line === null ? s.bars : line)), beat = 60 / 96;
      const id = (choice.chosen || {})[t.id] || "", quiet = name === "Main A" && t.drums, more = { tone: [...id].reduce((a, c) => (a * 31 + c.charCodeAt(0)) % 97, 0) / 97, quiet, home: name.startsWith("Ending") ? end - from - 4 * beat : null };
      if (slow !== null) return this.example(t.stem, from, end + 2, end, 0, slow, more);
      return line === null ? this.example(t.stem, from, end + 2, end, 0, null, more) : this.example(t.stem, end - beat, end + 2, end, beat, null, more);
    },
    async yamahaKeep(choice) { kept = JSON.parse(JSON.stringify(choice)); const p = pasts.find((x) => x.run === run); if (p) p.choice = kept; return { ok: true }; },
    async yamahaApp() { window.open("https://usa.yamaha.com/support/updates/midi-song-win.html", "_blank", "noopener"); return { ok: true }; },
    async yamahaLoud(choice) { await wait(30); return { loud: loudOf(choice.sections, choice.parts), slows: {} }; },
    /* end: no new notes after it. slow: it gets slower from here to its end (yamaha.slower). tone: the sound of the keyboard, 0 to 1. home: where
       the last chord of an ending starts */
    async yamahaOriginal(parts) { await wait(30); return { ready: parts.length, of: parts.length, getting: null, waits: false, failed: false }; },
    async yamahaSound(stem, from, to) { return this.example(stem, stem === "song" ? from - 0.05 : from, to); },            // the song: also LEAD (yamaha.js) before its start
    async example(stem, from, to, end = to, skip = 0, slow = null, { tone = 0, quiet = false, home = null } = {}) {
      // simple sounds, exact in time: drums, bass, chords and a tune over G D Em C, so that each piece and each switch can be heard
      await wait(40);
      const beat = 60 / 96, sin = (f, t) => (Math.sin(2 * Math.PI * f * t) + 0.8 * tone * Math.sin(4 * Math.PI * f * t) + (tone > 0.5 ? 0.5 * Math.sin(6 * Math.PI * f * t) : 0)) / (1 + tone), first = Math.round((from - 0.8) / beat);
      const chords = [[98, 1, 1.25, 1.5], [73.4, 1, 1.26, 1.5], [82.4, 1, 1.19, 1.5], [65.4, 1, 1.26, 1.5]];
      const long = end - from - slow, back = (t) => (slow === null || t <= slow ? t : t >= slow + 1.35 * long ? t - 0.35 * long : slow + (long / 0.7) * (Math.sqrt(1 + (1.4 * (t - slow)) / long) - 1));
      const all = stem === "song" ? ["drums", "bass", "guitar", "other"] : [stem];
      return wave(to - from - skip + (slow === null ? 0 : 0.35 * long), (time) => all.reduce((sum, x) => sum + one(time, x), 0) * (stem === "song" ? 0.4 : 1));
      function one(time, what) {
        const t = back(time + skip), stops = Math.exp(-12 * Math.max(0, t + from - end));
        if (quiet) return 0;
        const last = home !== null && t >= home, fades = last ? Math.min(1, Math.max(0, 2 - (t - home) / (2 * beat))) : 1;
        const k = last ? Math.round(home / beat) : Math.min(Math.floor(t / beat + 1e-6), Math.max(1, Math.round((end - from) / beat)) - 1), u = t - k * beat, h = last ? u : u % (beat / 2), b = last ? 0 : (first + k) % 16, c = chords[Math.floor(b / 4)];
        if (last && what !== "drums") return 0.16 * fades * (what === "bass" ? 3 * sin(c[0], u) : [1, 2, 3].reduce((a, j) => a + sin(c[0] * 4 * c[j], u), 0)) * Math.exp(-1.2 * u) * stops;
        if (what === "drums") return (b % 2 ? 0.5 * (Math.random() - 0.5) * Math.exp(-18 * u) : sin(55, u) * Math.exp(-9 * u)) + 0.12 * (Math.random() - 0.5) * Math.exp(-90 * h);
        if (what === "bass") return 0.7 * sin(c[0], u) * Math.exp(-3 * u) * stops;
        if (what === "guitar") return 0.16 * [1, 2, 3].reduce((a, j) => a + sin(c[0] * 4 * c[j], h), 0) * Math.exp(-6 * h) * stops;
        if (what === "other") return 0.08 * [1, 2, 3].reduce((a, j) => a + sin(c[0] * 2 * c[j], t), 0) * stops;
        return stops * 0.2 * sin(c[0] * 4 * [1, 1.5, 1.25, 2][b % 4], u) * Math.exp(-2 * u);
      }
    },
    async lyrics(choice) { if (choice.sections) await this.yamahaKeep(choice); await wait(600); return lyrics(choice); },
    async printLyrics() { fail("Example only: in the app, this opens the chords in the web browser."); },
    async ping() { return { ok: true, current: true, keyboard: plugged }; },
    plug,
    /* The user changes something on the keyboard itself. bytes: null for a folder, undefined: it is deleted */
    onKeyboard(path, bytes) { if (bytes === undefined) delete onKeyboard[path]; else onKeyboard[path] = bytes; },
    async keyboardFiles(path) {
      await wait(120);
      if (!plugged) fail("The keyboard is not connected.");
      if (path) return { folders: [folderNow(unhex(path))], files: [] };
      return { drives: [{ name: "USER", free: FREE, path: hex("0:"), folders: inFolder("0:") }], can: FUNCTIONS };
    },
    async keyboardDo(body) {
      await wait(500);
      if (!plugged) fail("The keyboard is not connected.");
      const path = unhex(body.path), at = path.lastIndexOf("\\"), parent = path.slice(0, at), old = path.slice(at + 1), end = onKeyboard[path] === null ? "" : (old.match(/\.[^.]*$/) || [""])[0];
      if (body.do === "copy") return { name: old, folder };
      const to = body.do === "folder" ? path : body.do === "move" ? unhex(body.to) : parent, named = to + "\\" + (body.do === "move" ? old : (body.name || "").trim() + (body.do === "rename" ? end : ""));
      if (body.do !== "delete" && named !== path && named in onKeyboard) fail("There is a file or a folder with this name already. Use another name.");
      if (body.do === "folder") onKeyboard[named] = null;
      else for (const p of Object.keys(onKeyboard).filter((x) => (x + "\\").startsWith(path + "\\"))) {
        const bytes = onKeyboard[p];
        delete onKeyboard[p];
        if (body.do !== "delete") onKeyboard[named + p.slice(path.length)] = bytes;
      }
      return { path: hex(named), folders: [...new Set(body.do === "move" ? [parent, to] : [to])].map(folderNow), files: [] };
    },
    async keyboardSend(kind, choice) {
      if (choice) await this.yamahaKeep(choice);
      await wait(900);
      if (!plugged) fail("The keyboard is not connected.");
      const words = kind === "lyrics", name = niceName(run.song).replace(/\.mid$/, words ? ".txt" : ".sty");
      onKeyboard["0:\\" + (words ? "TEXT" : "STYLE") + "\\" + name] = words ? 3120 : 44120;
      run.sent = Object.assign({}, run.sent, { [kind]: stateOf(kind) });
      return { files: filesOf(run), name };
    },
    bye() { return true; },
    async update() { return updateInfo(); },
    async checkUpdate() { await wait(900); update.state = "current"; return updateInfo(); },
    async installUpdate() { fail("Example only: the test page cannot install updates."); },
    async repair() { fail("Example only: the test page cannot repair SongToMIDI."); },
    async hardwareCheck() { return { ok: true }; },
    async quit() { return { ok: true }; },
  };
})();
