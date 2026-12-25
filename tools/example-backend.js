/* Example backend for the SongToMIDI test page (tools/build_test_page.py). It answers like gui/server.py, with
   simulated songs, times, sounds and notes, so the navigation can be tested in a browser. Nothing is downloaded
   or saved. A run takes about 45 s. Search for "fail" to get a song whose download fails. */
"use strict";

(function () {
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
  const MODELS = [
    ["best", "Best quality", "Six clean tracks: vocals, drums, bass, guitar, piano and the rest.", 700, 0.20, ["vocals", "drums", "bass", "guitar", "piano", "other"]],
    ["balanced", "Good quality", "The same six tracks, but the instruments mix more.", 0, 0.06, ["vocals", "drums", "bass", "guitar", "piano", "other"]],
    ["fast", "Quick", "Four tracks: vocals, drums, bass and the rest.", 0, 0.04, ["vocals", "drums", "bass", "other"]],
    ["none", "Do not separate", "Notes from the whole song at once. The instruments are often mixed up.", 0, 0, []],
  ];
  const STEPS = [
    ["find", "Find", "Finding the song", "Finds the song you typed, so that the correct recording is downloaded."],
    ["download", "Download", "Getting the song", "Downloads the audio at the highest quality available and saves a 320 kbps MP3 of it."],
    ["split", "Separate", "Separating the instruments", "A separation model splits the song into one audio track for each instrument, like a cake that is taken apart into its ingredients."],
    ["notes", "Notes", "Writing down the notes", "Finds every note in each instrument track: when it starts, how long it lasts and how high it is."],
    ["combine", "Combine", "Putting it all together", "Puts the notes of all instruments into one MIDI file and removes stray sounds that leaked from one track into another."],
    ["save", "Save", "Saving the MIDI file", "Writes the MIDI file to the folder you chose."],
  ];
  const TITLES = { vocals: "Vocals", drums: "Drums", bass: "Bass", guitar: "Guitar", piano: "Piano", other: "Other", song: "Song" };
  // Simulated durations of each step in seconds of real time (the time shown is scaled to the example estimate).
  const SIM = { download: 4, split: 14, notePerStem: 4, combine: 1.2, save: 0.6 };

  const VERSION = "0.13.0";
  const update = { state: "idle" };
  const updateInfo = () => ({ current: VERSION, latest: VERSION, state: update.state, message: "", progress: null, canInstall: false });
  const songs = new Map();
  let nextId = 1, firstUse = true, folder = "C:\\Users\\You\\Music\\SongToMIDI", run = null;
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));

  let previewUrl = "";
  function keep(s) {
    const id = "ex" + nextId++;
    const song = { id, title: s[0], artist: s[1], album: s[2], seconds: s[3], length: clock(s[3]), thumb: "", path: !!s[4], kind: s[5] || "Song" };
    songs.set(id, song);
    return song;
  }
  function clock(sec) { const s = Math.round(sec); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); }
  function fail(message, hint) { const e = new Error(message); e.hint = hint || ""; throw e; }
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
      return { key: d[0], title: d[1], doing: d[2], explain: d[3], status, fraction, summary: "", phase: "", detail: "", now: {}, fact: "", _start: start, _len: len };
    });
    if (R.stopAt && now >= R.stopAt) R.status = "stopped";
    if (R.fails && t >= 2.2) { R.status = "failed"; }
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
      if (s.status === "done") s.fact = { download: clock(secs) + " long", split: heard.length + " tracks" }[s.key] || "";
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
          const all = (fr - listenFrom) / (voicesFrom - listenFrom) * passes, pass = Math.floor(all), at = Math.floor((all - pass) * 30) / 30;
          s.phase = "Listening and pulling the instruments apart";
          s.now = { key: "listen", at, pass: pass + 1, passes, then: "voices" };
        } else { s.phase = "Splitting lead and backing vocals"; s.now = { key: "voices", stem: "vocals", at: Math.floor((fr - voicesFrom) / (1 - voicesFrom) * 20) / 20 }; }
        live.push(Math.max(0, Math.min(30, Math.floor((fr - listenFrom) / (voicesFrom - listenFrom) * passes * 30))));
      } else if (s.key === "notes") {
        const todo = stemKeys.length ? stemKeys.filter((k) => k !== "piano") : ["song"];
        const i = Math.min(todo.length - 1, Math.floor(s.fraction * todo.length));
        s.phase = "Track " + (i + 1) + " of " + todo.length + ": " + (TITLES[todo[i]] || "Song");
        const own = s.fraction * todo.length - i, stage = todo[i] === "drums" ? 3 : own < 0.8 ? 0 : own < 0.87 ? 1 : 2;
        s.now = { key: "write", stem: todo[i], group: todo[i] === "vocals" && R.split ? "lead" : "", n: i + 1, of: todo.length, stage, at: stage ? null : Math.floor(own / 0.8 * 24) / 24 };
        if (s.now.group) {
          const second = own >= 0.5, half = second ? own * 2 - 1 : own * 2, st = half < 0.8 ? 0 : half < 0.9 ? 1 : 2;
          Object.assign(s.now, { group: second ? "backing" : "lead", stage: st, at: st ? null : Math.floor(half / 0.8 * 24) / 24 });
        }
      } else if (s.key === "combine") { s.phase = "Joining the tracks and removing leaks"; s.now = { key: s.fraction < 0.6 ? "combine" : s.fraction < 0.8 ? "sounds" : "beats" }; }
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
      const upTo = i + 1 === nowNotes.n && half === 0 && second ? 24 : i + 1 === nowNotes.n && half === 1 && !second ? 0 : k === "drums" ? 0 : notesStep.status === "done" || i + 1 < nowNotes.n ? 24 : i + 1 === nowNotes.n ? (nowNotes.stage ? 24 : nowNotes.at * 24) : 0;
      const all = k.includes("/") ? halves[k.slice(7)] : R.rolls[k], piece = Array.from({ length: 24 }, () => []);
      found[k] = 0;
      if (!upTo) return;
      for (let j = 0; j < all.length; j += 3) {
        const at = Math.min(23, Math.floor(all[j] / secs * 24));
        if (at < upTo) { piece[at].push(all[j], all[j + 1], all[j + 2]); found[k]++; }
      }
      piece.forEach((v, at) => { if (at < upTo && v.length) add("draft:" + k + ":" + at, v); });
    }));
    if (split.status === "active") {
      for (let c = 0; c < (live[0] || 0); c++) {
        const v = {};
        for (const k of stemKeys) v[k] = R.env[k].slice(c * 8, c * 8 + 8);
        add("live:" + c, { at: c * 8, v });
      }
      for (const k of stemKeys) stems.push({ key: k, title: TITLES[k], status: "waiting", notes: 0, found: 0, presence: null, skipped_reason: "", fraction: 0 });
    }
    if (dl.status === "done" || (dl.status === "active" && dl.fraction > 0.9)) add("env:song", R.env.song);
    if (!stemKeys.length) {
      const st = notesStep.status === "done" ? "done" : notesStep.status === "active" ? "active" : "waiting";
      stems.push({ key: "song", title: "Song", status: st, found: found.song || 0, notes: st === "done" ? R.rolls.song.length / 3 : 0, presence: 1, skipped_reason: "", fraction: notesStep.fraction });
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
        stems.push({ key: k, title: TITLES[k], parts, status: st, found: found[k] || 0, notes: st === "done" ? R.rolls[k].length / 3 : 0, presence: quiet ? 0.02 : 0.5,
          skipped_reason: quiet ? "almost silent: this song has no real part for it" : "", fraction: st === "active" ? Math.min(0.95, local) : st === "done" ? 1 : 0 });
      }
    }

    if (notesStep.status !== "waiting") {
      const sum = stems.reduce((a, s) => a + (s.notes || s.found || 0), 0);
      notesStep.fact = sum ? sum.toLocaleString("en-US") + " notes" : "";
    }

    let remaining = null;
    if (current) remaining = (current.len * (1 - (t - current.start) / current.len) + steps.filter((s) => s.status === "waiting").reduce((a, s) => a + s._len, 0)) * scale;

    let final = null, tracks = [];
    if (R.status === "finished" || steps[4].status === "done" || steps[4].fraction >= 0.9) {
      const keys = stemKeys.length ? stemKeys.filter((k) => k !== "piano") : ["song"];
      final = { file: niceName(R.song), folder: R.folder, notes: 0, tracks: [], removed: [], extras: [],
        music: "96 BPM, 4/4 time, G major" };          // the same as the example score sheet
      keys.forEach((k) => {
        const count = R.rolls[k].length / 3;
        if (k === "vocals" && R.split) {
          const { lead, backing } = halves;
          final.tracks.push({ name: "Vocals · lead", notes: lead.length / 3, stem: k }, { name: "Vocals · backing", notes: backing.length / 3, stem: k });
          add("final:" + (final.tracks.length - 2), lead);
          add("final:" + (final.tracks.length - 1), backing);
        } else if (k === "guitar" && R.split) {
          // ... and the Guitar track into melody and chords
          const roll = R.rolls[k], melody = [], chords = [];
          for (let j = 0; j < roll.length; j += 3) (roll[j] < secs * 0.35 ? melody : chords).push(...roll.slice(j, j + 3));
          final.tracks.push({ name: "Guitar · melody", notes: melody.length / 3, stem: k }, { name: "Guitar · chords", notes: chords.length / 3, stem: k });
          add("final:" + (final.tracks.length - 2), melody);
          add("final:" + (final.tracks.length - 1), chords);
        } else {
          final.tracks.push({ name: k === "song" ? "Song" : TITLES[k], notes: count, stem: k });
          add("final:" + (final.tracks.length - 1), R.rolls[k]);
        }
        final.notes += count;
      });
      if (stemKeys.length) {
        final.removed.push({ name: "Vocals · Drums", notes: 51, reason: "drum sounds that leaked in; the Drums track has the real ones" });
        final.removed.push({ name: "Other · synth lead", notes: 5, reason: "only 5 notes: a leak, not a real part" });
        final.removed.push({ name: "Guitar", notes: 14, reason: "notes of the Vocals track heard in this track: the same notes are at least 4 times louder there" });
        final.removed.push({ name: "Bass", notes: 3, reason: "ghost notes: very short, unsure and with no other notes near them" });
      }
      tracks = final.tracks;
      if (R.status !== "finished") final = null;
    }
    if (final) {
      const base = niceName(R.song).replace(/\.mid$/, "");
      if (R.keep !== "midi") final.extras.push({ name: base + ".mp3", kind: "file" });
      if (R.keep === "all" && stemKeys.length) final.extras.push({ name: base + " - instrument tracks", kind: "folder" });
      // Like the real app: "Show score sheet" applies at once, also after the run; the MusicXML file stays once saved.
      final.yamaha = true;
      if (yamahaFile) final.extras.push({ name: yamahaFile, kind: "file" });
      final.score = !!(R.score && window.SONGTOMIDI_EXAMPLE_SCORE);
      if (final.score) R.xml = true;
      if (R.xml) final.extras.push({ name: base + ".musicxml", kind: "file" });
      if (final.score) {
        add("score", Object.assign({}, window.SONGTOMIDI_EXAMPLE_SCORE, { title: R.song.title, artist: R.song.artist || "" }));
      }
    }

    const status = R.status || (R.stopAt ? "stopping" : "running");
    return {
      status,
      steps: steps.map(({ _start, _len, ...s }) => ({ ...s, fraction: Math.round(s.fraction * 10000) / 10000 })),
      remaining, stems, tracks, final,
      song: R.song, song_seconds: secs,
      elapsed: Math.min(t, at) * scale,
      error: status === "failed" ? { message: "YouTube did not let SongToMIDI download this song, and SongToMIDI found no other copy.", hint: "This can happen on a VPN or on a shared network. Wait a few minutes, then try again. You can also open an audio file of the song.\n(Details: this is an example failure.)" } : null,
      data,
    };
  }

  /* The Yamaha screen: 96 BPM, 4 bars of G D Em C, phrases of 8 bars. */
  let keyboard = "", yamahaFile = "";
  const yamahaTyped = {};
  function yamaha() {
    const base = window.SONGTOMIDI_EXAMPLE_YAMAHA[keyboard === "PSR-SX720" ? keyboard : ""], secs = run.song.seconds, beat = 60 / 96;
    const count = Math.floor((secs - 1) / beat / 4), beats = [], lines = [], chords = [], phrases = [];
    for (let i = 0; i <= count * 4; i++) { beats.push(0.8 + i * beat); if (i % 4 === 0) lines.push(i); }
    for (let i = 0; i < count * 4; i++) chords.push([[7, 0, -1], [2, 0, -1], [4, 1, -1], [0, 0, -1]][Math.floor(i / 4) % 4]);
    const order = ["intro", "A", "A", "C", "A", "C", "B", "C"];
    for (let b = 0, i = 0; b < count; i++) { const n = i ? Math.min(8, count - b) : 4; const tag = b + n >= count ? "ending" : order[i] || "D"; phrases.push([b, b + n, tag, { intro: "intro", ending: "ending", A: "verse", B: "bridge", C: "chorus" }[tag] || "solo", b, Math.min(4, n), Math.max(0, b - 1)]); b += n; }
    const at = (tag) => (phrases.find((p) => p[2] === tag) || phrases[1]);
    const sections = [{ name: "Intro 1", bar: 0, bars: 4 }];
    for (const x of ["A", "B", "C", "D"]) sections.push({ name: "Main " + x, bar: at(x)[0], bars: 4 }, { name: "Fill " + x, bar: at(x)[1] - 1, bars: 1 });
    sections.push({ name: "Ending 1", bar: count - 4, bars: 4 });
    return Object.assign({}, base, { tempo: 96, compound: false, roles: { "Main A": "verse", "Main B": "bridge", "Main C": "chorus", "Main D": "solo" }, title: run.song.title, artist: run.song.artist, seconds: secs, beats, lines, chords, phrases, sections, keyboard, choice: kept,
      audio: ["vocals", "drums", "bass", "guitar", "piano", "other"].filter((k) => base.tracks.some((t) => t.stem === k)), file: yamahaFile });
  }

  function newRun(song, job, t0) {
    const m = MODELS.find((x) => x[0] === job.quality), seed = seedOf(song.title + song.artist), env = {}, rolls = {};
    for (const k of ["song", ...m[5]]) env[k] = envelope(seed + k.length, SHAPES[k]);
    for (const k of m[5].length ? m[5] : ["song"]) rolls[k] = roll(seed, k, song.seconds);
    return { song, model: m, keep: job.keep, folder: job.folder, score: job.score === true, split: job.split !== false && m[0] !== "none", t0, env, rolls, status: null,
      stopAt: 0, fails: song.title === FAIL[0], firstUse, estimate: estimate(m, song.seconds, job.split !== false) };
  }
  let kept = null, removed = null;
  const pasts = [["Africa", 26], ["Take It Easy", 5]].map(([title, hours], i) => {
    const song = CATALOGUE.find((s) => s[0] === title);
    return song && { id: "example" + i, run: newRun(keep(song), { quality: "best", keep: "midi", folder }, -1e9), choice: null, file: "", used: Date.now() / 1000 - hours * 3600 };
  }).filter(Boolean);
  function remember(now) {
    if (pasts.some((p) => p.run === now)) return;
    const old = pasts.findIndex((p) => p.run.song.title === now.song.title);
    if (old >= 0) pasts.splice(old, 1);
    pasts.push({ id: "past" + Math.round(now.t0), run: now, choice: null, file: "", used: Date.now() / 1000 });
    pasts.sort((a, b) => b.used - a.used).splice(3);
  }
  function pastList() {
    const list = pasts.slice().sort((a, b) => b.used - a.used).map((p) => ({ id: p.id, song: p.run.song, used: p.used, bytes: Math.round(p.run.song.seconds * 92e3), open: p.run === run,
      style: !!(p.choice || p.file), there: true, fileBytes: p.run.keep === "midi" ? 31e3 : p.run.song.seconds * 40e3 }));
    return { songs: list, bytes: list.reduce((a, x) => a + x.bytes, 0), busy: false };
  }

  function prefs() {
    try { return JSON.parse(localStorage.getItem("songtomidi-display") || "null") || {}; } catch (e) { return {}; }
  }

  window.SONGTOMIDI_EXAMPLE = {
    async hello() { return { prefs: prefs(), folder, run: null, example: true, version: VERSION, update: updateInfo(), interrupted: null, updated: null }; },
    async search(q, wide) {
      // Like the real search: the quick search, then the wide search when nothing matches well. "jerma rats" is found
      // only by the wide search (a video); words that match nothing give spelling suggestions.
      await wait(wide ? 900 + Math.random() * 600 : 250 + Math.random() * 300);
      const words = q.toLowerCase().split(/\s+/).filter(Boolean);
      const hit = (s) => words.every((w) => (s[0] + " " + s[1] + " " + s[2]).toLowerCase().includes(w));
      const pool = wide ? CATALOGUE.concat(WIDE) : CATALOGUE;
      let list = pool.filter(hit);
      const weak = !list.length;
      if (!list.length) list = pool.filter((s) => words.some((w) => w.length > 2 && (s[0] + " " + s[1]).toLowerCase().includes(w)));
      if (/fail|error/.test(q.toLowerCase())) list = [FAIL, ...list];
      const artist = (CATALOGUE.find((s) => s[1].toLowerCase() === q.trim().toLowerCase()) || [])[1] || "";
      const suggestions = wide && !list.length ? ["hotel california eagles", "hotel california"] : [];
      return { songs: list.slice(0, 8).map(keep), artist, weak: weak && list.length > 0 || (!wide && !list.length), wide: !!wide, suggestions };
    },
    async quick(q) {
      // Like YouTube Music's list under its search field: at once, a few songs, no lengths
      await wait(60 + Math.random() * 60);
      const words = q.toLowerCase().split(/\s+/).filter(Boolean);
      const list = CATALOGUE.filter((s) => words.every((w) => (s[0] + " " + s[1]).toLowerCase().includes(w))).slice(0, 4);
      return { songs: list.map((s) => ({ ...keep(s), seconds: null, length: "" })), quick: true };
    },
    async preview(id) {
      await wait(700);
      if (!songs.has(id)) fail("That song is no longer in the list. Search for it again.");
      return { id };
    },
    previewSrc(id) {
      // An example sound: 20 s of a soft chord (the real window plays the song)
      if (!previewUrl) {
        const rate = 22050, n = rate * 20, buf = new ArrayBuffer(44 + n * 2), v = new DataView(buf);
        const text = (o, t) => { for (let i = 0; i < t.length; i++) v.setUint8(o + i, t.charCodeAt(i)); };
        text(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); text(8, "WAVEfmt "); v.setUint32(16, 16, true);
        v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true);
        v.setUint16(32, 2, true); v.setUint16(34, 16, true); text(36, "data"); v.setUint32(40, n * 2, true);
        for (let i = 0; i < n; i++) {
          const t = i / rate, beat = (t % 0.5) / 0.5;
          const x = (Math.sin(2 * Math.PI * 220 * t) + Math.sin(2 * Math.PI * 277.2 * t) + Math.sin(2 * Math.PI * 329.6 * t)) / 3;
          v.setInt16(44 + i * 2, Math.round(x * Math.exp(-3 * beat) * 6000), true);
        }
        previewUrl = URL.createObjectURL(new Blob([buf], { type: "audio/wav" }));
      }
      return previewUrl;
    },
    async resolve(text) {
      await wait(500);
      if (/^https?:|^spotify:/i.test(text)) return { song: keep(CATALOGUE[0]) };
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
        hardware: { name: "NVIDIA GeForce RTX 3060 with 12 GB, a graphics card", device: "cuda", note: "" },
        recommended: "best",
        qualities: MODELS.map((m) => ({ key: m[0], label: m[1], blurb: m[2], seconds: estimate(m, secs), seconds_one: estimate(m, secs, false),
          download_mb: m[0] === "best" && firstUse ? m[3] : 0, voices_mb: m[0] === "best" && firstUse ? 913 : 0 })),
        folder, file_name: niceName(song), song_seconds: secs,
        length_note: secs > 900 ? "This recording is " + Math.round(secs / 60) + " minutes long. A long recording takes much more time and memory than a song." : "",
      };
    },
    async start(job) {
      yamahaFile = "";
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
    // the last 3 songs, in the memory of this page only
    async history() { await wait(30); return pastList(); },
    async historyOpen(id) {
      await wait(120);
      const p = pasts.find((x) => x.id === id);
      run = p.run; kept = p.choice; yamahaFile = p.file; p.used = Date.now() / 1000;
      return Object.assign(snapshot([]), { style: !!(p.choice || p.file) });
    },
    async historyFiles() { return { note: "Example only: in the app, this opens the folder with the files." }; },
    async historyRemove(id) { const at = pasts.findIndex((x) => x.id === id); removed = pasts.splice(at, 1)[0]; return pastList(); },
    async historyBringBack() { pasts.push(removed); return pastList(); },
    async stop() { if (run && !run.status) run.stopAt = performance.now() + 700; return { ok: true }; },
    async openFolder() { return { note: "Example only: in the app, this opens the folder " + (run ? run.folder : folder) + " with the file selected." }; },
    async openLog() { return { note: "Example only: in the app, this opens the log file." }; },
    async savePrefs(p) {
      if (p && typeof p.folder === "string") folder = p.folder;
      if (p && typeof p.keyboard === "string") keyboard = p.keyboard;
      if (p && run && (p.score === "on" || p.score === "off")) run.score = p.score === "on";
      return { ok: true };
    },
    async printScore() { return { ok: true }; },
    async yamaha() { await wait(60); return yamaha(); },
    async yamahaSounds() { await wait(60); return window.SONGTOMIDI_EXAMPLE_SOUNDS[keyboard === "PSR-SX720" ? keyboard : ""]; },
    async yamahaExample(track) { return this.yamahaSound(yamaha().tracks.find((t) => t.id === track).stem, 13.3, 21.3); },
    async yamahaPiece(choice, name, part) {                   // the same simple sounds, one tone for each part
      const y = yamaha(), s = choice.sections.find((x) => x.name === name), at = (b) => y.beats[y.lines[b] + (choice.beat || 0)];
      const t = y.tracks.find((q) => choice.parts[q.id] === part);
      return this.yamahaSound(t.stem, at(s.bar), at(s.bar + s.bars));
    },
    async yamahaKeep(choice) { kept = JSON.parse(JSON.stringify(choice)); const p = pasts.find((x) => x.run === run); if (p) p.choice = kept; return { ok: true }; },
    async yamahaApp() { window.open("https://usa.yamaha.com/support/updates/midi-song-win.html", "_blank", "noopener"); return { ok: true }; },
    async yamahaSave() { await wait(200); yamahaFile = niceName(run.song).replace(/\.mid$/, " (Yamaha).mid"); return { file: yamahaFile, folder: run.folder }; },
    async yamahaVolumes(choice) {
      await wait(30);
      const base = window.SONGTOMIDI_EXAMPLE_YAMAHA[""].volumes, out = {};
      if (choice.set) yamahaTyped[choice.set.part] = choice.set.value;
      for (const part of Object.values(choice.parts)) if (part) {
        const auto = (base[part] || { auto: 66 }).auto;
        out[part] = { auto, now: yamahaTyped[part] || auto, key: part };
      }
      return { volumes: out };
    },
    async yamahaSound(stem, from, to) {
      // simple sounds, exact in time: drums, bass, chords and a tune over G D Em C, so that each piece and each switch can be heard
      await wait(40);
      const rate = 22050, n = Math.round((to - from) * rate), buf = new ArrayBuffer(44 + n * 2), v = new DataView(buf), beat = 60 / 96;
      const text = (o, t) => { for (let i = 0; i < t.length; i++) v.setUint8(o + i, t.charCodeAt(i)); };
      text(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); text(8, "WAVEfmt "); v.setUint32(16, 16, true);
      v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true);
      v.setUint16(32, 2, true); v.setUint16(34, 16, true); text(36, "data"); v.setUint32(40, n * 2, true);
      const sin = (f, t) => Math.sin(2 * Math.PI * f * t), first = Math.round((from - 0.8) / beat);
      const chords = [[98, 1, 1.25, 1.5], [73.4, 1, 1.26, 1.5], [82.4, 1, 1.19, 1.5], [65.4, 1, 1.26, 1.5]];
      for (let i = 0; i < n; i++) {
        const t = i / rate, k = Math.floor(t / beat + 1e-6), u = t - k * beat, h = u % (beat / 2), b = (first + k) % 16, c = chords[Math.floor(b / 4)];
        let x = 0;
        if (stem === "drums") x = (b % 2 ? 0.5 * (Math.random() - 0.5) * Math.exp(-18 * u) : sin(55, u) * Math.exp(-9 * u)) + 0.12 * (Math.random() - 0.5) * Math.exp(-90 * h);
        else if (stem === "bass") x = 0.7 * sin(c[0], u) * Math.exp(-3 * u);
        else if (stem === "guitar") x = 0.16 * [1, 2, 3].reduce((a, j) => a + sin(c[0] * 4 * c[j], h), 0) * Math.exp(-6 * h);
        else if (stem === "other") x = 0.08 * [1, 2, 3].reduce((a, j) => a + sin(c[0] * 2 * c[j], t), 0);
        else x = 0.2 * sin(c[0] * 4 * [1, 1.5, 1.25, 2][b % 4], u) * Math.exp(-2 * u);
        v.setInt16(44 + i * 2, Math.round(Math.max(-1, Math.min(1, x)) * 12000), true);
      }
      return buf;
    },
    async printChords() { fail("Example only: in the app, this opens the chords in the web browser."); },
    async ping() { return { ok: true }; },
    async update() { return updateInfo(); },
    async checkUpdate() { await wait(900); update.state = "current"; return updateInfo(); },
    async installUpdate() { fail("Example only: the test page cannot install updates."); },
    async repair() { fail("Example only: the test page cannot repair SongToMIDI."); },
    async hardwareCheck() { return { ok: true }; },
    async quit() { return { ok: true }; },
  };
})();
