/* The Yamaha screen (DESIGN.md 4.16): the sections of the song for a style. The user sees them, moves them by bars, listens
   to them, gives each track a part and a sound, and saves the MIDI file for Yamaha's MIDI Song to Style app.
   app.js gives this file its helpers (SongToMIDIYamaha.start). */
"use strict";

window.SongToMIDIYamaha = (function () {
  const LENGTHS = [1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 24, 32];
  const SHARP = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"];
  const FLAT = ["C", "D♭", "D", "E♭", "E", "F", "G♭", "G", "A♭", "A", "B♭", "B"];

  function start(app) {
    const { $, el, icon, api, state, colour, words, setText, n } = app;
    let v = null;                 // /api/yamaha: the song as bars, sections, chords and tracks
    let sections = [], active = "", shift = 0, beat = 0, parts = {}, sounds = {}, saved = "";
    let dirty = false;

    // ---- The data -------------------------------------------------------------------------------------------------
    async function load() {
      const button = $("to-yamaha");
      button.disabled = true;
      try {
        const fresh = !v || v.song !== state.song;
        const got = await api.yamaha();
        got.song = state.song;
        v = got;
        if (fresh) {
          sections = got.sections.map((s) => Object.assign({}, s));
          active = (sections.find((s) => s.name === "Main A") || sections[0] || {}).name || "";
          shift = 0; beat = 0; parts = {}; sounds = {}; saved = got.file || ""; dirty = false;
          for (const t of got.tracks) parts[t.id] = t.part;
        }
        render();
        app.show("yamaha");
        requestAnimationFrame(draw);
      } catch (e) {
        setText($("done-note"), words(e));
      }
      button.disabled = false;
    }

    const lines = () => v.lines.map((x) => x + beat).filter((x) => x < v.beats.length);
    const bars = () => lines().length - 1;
    const timeOf = (bar) => v.beats[lines()[Math.max(0, Math.min(bars(), bar))]];
    const current = () => sections.find((s) => s.name === active);
    const choice = () => ({ sections, shift, beat, parts, voices: sounds });
    const barsText = (k) => k + (k === 1 ? " bar" : " bars");

    function chordName(c) {
      const key = v.keys.find((k) => k.shift === shift), names = key && key.flats ? FLAT : SHARP;
      return names[(c[0] + shift + 12) % 12] + v.chordTypes[c[1]] + (c[2] >= 0 ? "/" + names[(c[2] + shift + 12) % 12] : "");
    }
    /* The chords of a bar: [{ name, at: 0 to 1 }], only where the chord changes. */
    function chordsIn(bar) {
      const l = lines(), out = [];
      let before = null;
      for (let i = l[bar]; i < l[bar + 1]; i++) {
        const c = v.chords[i], name = c ? chordName(c) : "";
        if (name && name !== before) out.push({ name, at: (i - l[bar]) / (l[bar + 1] - l[bar]) });
        before = name;
      }
      return out;
    }

    function changed() {
      dirty = true;
      setText($("yam-note"), "");
      renderSaved();
      render();
      askVolumes();
    }

    // ---- The whole view ---------------------------------------------------------------------------------------------
    function render() {
      const keep = sections.map((s) => s.name);
      sections.sort((a, b) => v.names.indexOf(a.name) - v.names.indexOf(b.name));
      if (!keep.includes(active)) active = keep[0] || "";
      app.artNode($("yam-art"), state.song);
      const key = v.keys.find((k) => k.shift === shift) || v.keys[0];
      setText($("yam-song"), [v.title, Math.round(v.tempo) + " BPM", v.time + " time", key.name].filter(Boolean).join(", "));
      const unsure = $("yam-unsure");
      unsure.hidden = v.sure >= 0.85;
      renderMap();
      renderList();
      renderDetail();
      renderTracks();
      renderChoices();
      renderSaved();
      draw();
    }

    // The song: its sound, and over it the phrases with the Main section that they sound like
    function renderMap() {
      const map = $("yam-map"), end = v.seconds, names = { intro: "Intro", ending: "Ending" };
      map.replaceChildren();
      for (const [a, b, tag] of v.phrases) {
        if (a >= bars()) continue;
        const from = timeOf(a) / end, to = timeOf(b) / end, room = (map.clientWidth || 880) * (to - from);
        const box = el("span", "yam-phrase", names[tag] ? (room < 56 ? "" : names[tag]) : tag);
        box.style.left = from * 100 + "%";
        box.style.width = (to - from) * 100 + "%";
        const mine = active.endsWith(" " + tag) || (tag === "intro" && active.startsWith("Intro")) || (tag === "ending" && active.startsWith("Ending"));
        box.toggleAttribute("data-on", mine);
        map.appendChild(box);
      }
      const s = current(), mark = $("yam-here");
      mark.hidden = !s;
      if (s) {
        mark.style.left = (timeOf(s.bar) / end) * 100 + "%";
        mark.style.width = ((timeOf(s.bar + s.bars) - timeOf(s.bar)) / end) * 100 + "%";
      }
    }

    // One button for each section, in the order of the keyboard's panel, and the menu to add one
    const add = $("yam-add");
    function renderList() {
      const list = $("yam-list"), had = list.contains(document.activeElement);
      list.replaceChildren();
      for (const s of sections) {
        const b = el("button", "yam-tab");
        b.type = "button";
        b.setAttribute("aria-pressed", String(s.name === active));
        b.append(el("span", "yam-tab-name", s.name), el("span", "yam-tab-bars", barsText(s.bars)));
        b.addEventListener("click", () => { stop(); active = s.name; render(); });
        list.appendChild(b);
        if (had && s.name === active) b.focus();
      }
      const missing = v.names.filter((x) => !sections.some((s) => s.name === x));
      add.replaceChildren(new Option("Add a section", ""), ...missing.map((x) => new Option(x, x)));
      add.value = "";
      add.disabled = !missing.length;
      list.appendChild(add);
    }

    // ---- One section --------------------------------------------------------------------------------------------------
    /* The bars that the picture shows: the section with 2 bars on each side, and 8 bars at least. */
    function range() {
      const s = current(), side = Math.max(2, Math.ceil((8 - s.bars) / 2));
      const from = Math.max(0, Math.min(s.bar - side, bars() - Math.min(bars(), s.bars + 2 * side)));
      return [from, Math.min(bars(), from + s.bars + 2 * side)];
    }

    function renderDetail() {
      const box = $("yam-detail"), s = current();
      box.hidden = !s;
      if (!s) return;
      const one = v.oneBar.includes(s.name);
      setText($("yam-name"), s.name);
      setText($("yam-bars"), s.bars === 1 ? "Bar " + (s.bar + 1) : "Bars " + (s.bar + 1) + "–" + (s.bar + s.bars));
      $("yam-earlier").disabled = s.bar < 1;
      $("yam-later").disabled = s.bar + s.bars >= bars();
      const length = $("yam-length"), most = bars() - s.bar;
      const all = LENGTHS.concat(s.bars).filter((x, i, a) => x <= most && a.indexOf(x) === i).sort((a, b) => a - b);
      length.replaceChildren(...all.map((x) => new Option(barsText(x), x)));
      length.value = s.bars;
      length.disabled = one;
      $("yam-remove").disabled = sections.length < 2;
      $("yam-listen").hidden = !v.audio;
      const [from, to] = range(), t0 = timeOf(from), t1 = timeOf(to), top = $("yam-ruler");
      const place = (t) => ((t - t0) / (t1 - t0)) * 100 + "%";
      top.replaceChildren();
      for (let b = from; b < to; b++) {
        const cell = el("span", "yam-bar");
        cell.style.left = place(timeOf(b));
        cell.style.width = ((timeOf(b + 1) - timeOf(b)) / (t1 - t0)) * 100 + "%";
        cell.toggleAttribute("data-out", b < s.bar || b >= s.bar + s.bars);
        cell.append(el("span", "yam-bar-n", b + 1));
        const names = chordsIn(b), many = to - from > 14;
        for (const c of many ? names.slice(0, 1) : names) {
          const name = el("span", "yam-chord", c.name);
          name.style.left = c.at * 100 + "%";
          cell.append(name);
        }
        top.appendChild(cell);
      }
      const frame = $("yam-frame");
      frame.style.left = place(timeOf(s.bar));
      frame.style.width = ((timeOf(s.bar + s.bars) - timeOf(s.bar)) / (t1 - t0)) * 100 + "%";
      frame.toggleAttribute("data-one", one);
      const chords = [];
      for (let b = s.bar; b < s.bar + s.bars; b++) chords.push(chordsIn(b).map((c) => c.name).join(" ") || "same chord");
      $("yam-plot").setAttribute("aria-label", s.name + ", bars " + (s.bar + 1) + " to " + (s.bar + s.bars) + ". Chords: " + chords.join(", "));
    }

    function move(bar, count) {
      const s = current();
      if (!s) return;
      if (v.oneBar.includes(s.name)) count = 1;
      count = Math.max(1, Math.min(32, bars(), count));
      bar = Math.max(0, Math.min(bars() - count, bar));
      if (bar === s.bar && count === s.bars) return;
      s.bar = bar;
      s.bars = count;
      changed();
      if (playing) play();                 // the loop follows the new bars
    }
    $("yam-earlier").addEventListener("click", () => { const s = current(); move(s.bar - 1, s.bars); });
    $("yam-later").addEventListener("click", () => { const s = current(); move(s.bar + 1, s.bars); });
    $("yam-length").addEventListener("change", (e) => { const s = current(); move(s.bar, Number(e.target.value)); });
    $("yam-remove").addEventListener("click", () => {
      stop();
      const at = sections.findIndex((s) => s.name === active);
      sections.splice(at, 1);
      active = (sections[at] || sections[at - 1]).name;
      changed();
      $("yam-list").querySelector('[aria-pressed="true"]').focus();
    });
    add.addEventListener("change", (e) => {
      const name = e.target.value, s = current();
      if (!name) return;
      stop();
      const count = v.oneBar.includes(name) ? 1 : Math.min(4, bars());
      const letter = name.slice(-1), phrase = v.phrases.find((p) => p[2] === letter) || (name.startsWith("Ending") && v.phrases[v.phrases.length - 1]) || (name.startsWith("Intro") && v.phrases[0]);
      let bar = phrase ? (name.startsWith("Main") || name.startsWith("Intro") ? phrase[0] : phrase[1] - count) : s ? s.bar : 0;
      bar = Math.max(0, Math.min(bars() - count, bar));
      sections.push({ name, bar, bars: count });
      active = name;
      changed();
      $("yam-list").querySelector('[aria-pressed="true"]').focus();
    });

    // The frame around the section: drag it, or one of its ends. It jumps from bar line to bar line.
    const plot = $("yam-plot"), frame = $("yam-frame");
    frame.addEventListener("pointerdown", (e) => {
      if (e.button) return;
      const s = current(), end = e.target.dataset.end || "", rect = plot.getBoundingClientRect();
      const [from, to] = range(), first = { bar: s.bar, bars: s.bars };
      const t0 = timeOf(from), t1 = timeOf(to);
      const barAt = (x) => {
        const t = t0 + ((x - rect.left) / rect.width) * (t1 - t0);
        let best = from;
        for (let b = from; b <= to; b++) if (Math.abs(timeOf(b) - t) < Math.abs(timeOf(best) - t)) best = b;
        return best;
      };
      const grab = barAt(e.clientX);
      let now = first;
      e.preventDefault();
      frame.setPointerCapture(e.pointerId);
      frame.toggleAttribute("data-drag", true);
      const go = (x) => {
        const b = barAt(x);
        if (end === "start") { const last = first.bar + first.bars, a = Math.min(last - 1, b); now = { bar: a, bars: last - a }; }
        else if (end === "end") now = { bar: first.bar, bars: Math.max(1, b - first.bar) };
        else now = { bar: Math.max(from, Math.min(to - first.bars, first.bar + b - grab)), bars: first.bars };
        frame.style.left = ((timeOf(now.bar) - t0) / (t1 - t0)) * 100 + "%";
        frame.style.width = ((timeOf(now.bar + now.bars) - timeOf(now.bar)) / (t1 - t0)) * 100 + "%";
      };
      const drag = (ev) => go(ev.clientX);
      const done = () => {
        frame.removeEventListener("pointermove", drag);
        frame.removeEventListener("pointerup", done);
        frame.removeEventListener("pointercancel", done);
        frame.toggleAttribute("data-drag", false);
        move(now.bar, now.bars);
      };
      frame.addEventListener("pointermove", drag);
      frame.addEventListener("pointerup", done);
      frame.addEventListener("pointercancel", done);
    });

    // ---- The pictures ---------------------------------------------------------------------------------------------------
    function canvas(c) {
      const r = c.getBoundingClientRect(), d = devicePixelRatio || 1, w = Math.round(r.width * d), h = Math.round(r.height * d);
      if (!w || !h) return null;
      if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
      const g = c.getContext("2d");
      g.clearRect(0, 0, w, h);
      return { g, w, h, d };
    }

    function draw() {
      if (!v || state.view !== "yamaha") return;
      drawSong();
      drawSection();
    }

    function drawSong() {
      const p = canvas($("yam-wave")), env = state.data["env:song"];
      if (!p || !env || !env.length) return;
      const { g, w, h, d } = p, step = Math.max(2, Math.round(3 * d)), bar = Math.max(1, step - Math.round(d));
      const s = current(), a = s ? timeOf(s.bar) / v.seconds : 0, b = s ? timeOf(s.bar + s.bars) / v.seconds : 0;
      const soft = colour("--line-strong"), strong = colour("--accent");
      for (let i = 0; i < w / step; i++) {
        const at = (i * step) / w, half = Math.max(d * 0.5, env[Math.min(env.length - 1, Math.floor(at * env.length))] * (h / 2 - 3 * d));
        g.fillStyle = s && at >= a && at < b ? strong : soft;
        g.fillRect(i * step, Math.round(h / 2 - half), bar, Math.max(1, Math.round(half * 2)));
      }
    }

    /* The notes of the tracks that are in the style, in the colours of their lanes; the drums are the rows at the bottom. */
    function drawSection() {
      const s = current(), p = s && canvas($("yam-notes"));
      if (!p) return;
      const { g, w, h, d } = p, [from, to] = range(), t0 = timeOf(from), t1 = timeOf(to), l = lines();
      const x = (t) => ((t - t0) / (t1 - t0)) * w;
      for (let i = l[from]; i <= l[to]; i++) {
        const isBar = l.includes(i);
        g.fillStyle = colour(isBar ? "--line-strong" : "--line");
        g.fillRect(Math.round(x(v.beats[i])), 0, Math.max(1, Math.round(isBar ? 1.5 * d : d)), h);
      }
      const tracks = ((state.run && state.run.final) || {}).tracks || [], rows = [];
      let lo = 127, hi = 0;
      tracks.forEach((t, i) => {
        const mine = v.tracks.filter((q) => q.name === t.name || (q.drums && t.stem === "drums"));
        const roll = state.data["final:" + i];
        if (!roll || !mine.some((q) => parts[q.id])) return;
        const drums = mine.some((q) => q.drums), out = [];
        for (let k = 0; k < roll.length; k += 3) if (roll[k + 1] > t0 && roll[k] < t1) {
          out.push([roll[k], roll[k + 1], roll[k + 2]]);
          if (!drums) { lo = Math.min(lo, roll[k + 2]); hi = Math.max(hi, roll[k + 2]); }
        }
        rows.push({ drums, out, tone: colour(app.toneOf(t.stem)) });
      });
      const pad = 6 * d, kit = rows.some((r) => r.drums) ? h * 0.24 : 0, room = h - kit - 2 * pad, span = Math.max(12, hi - lo + 1);
      const row = room / span, size = Math.max(2 * d, Math.min(6 * d, row));
      const lane = (q) => ([35, 36].includes(q) ? 3 : [37, 38, 39, 40].includes(q) ? 2 : [41, 43, 45, 47, 48, 50].includes(q) ? 1 : 0);
      for (const r of rows) {
        g.fillStyle = r.tone;
        for (const [a, b, q] of r.out) {
          if (r.drums) g.fillRect(x(a), h - kit + (lane(q) + 0.5) * (kit / 4) - 2 * d, Math.max(2 * d, 4 * d), 4 * d);
          else g.fillRect(x(a), pad + (hi - q + 0.5) * row - size / 2, Math.max(2 * d, x(b) - x(a) - d), size);
        }
      }
    }
    new ResizeObserver(() => { if (v && state.view === "yamaha") renderMap(); draw(); }).observe($("yam-plot"));

    // ---- Listen: the bars of the section as a loop, exact to the sample ---------------------------------------------------
    let audio = null, source = null, playing = false, startedAt = 0, seconds = 0, asked = 0, tick = 0;
    function paintListen(on) {
      const b = $("yam-listen");
      b.replaceChildren(icon(on === "playing" ? "stop" : on === "loading" ? "busy" : "play", on === "loading" ? "busy" : ""),
        on === "playing" ? "Stop" : on === "loading" ? "Loading" : "Listen");
      b.toggleAttribute("aria-busy", on === "loading");
      if (on === "loading") b.setAttribute("aria-busy", "true");
    }
    async function play() {
      const s = current(), mine = ++asked;
      if (!s) return;
      try {
        audio = audio || new (window.AudioContext || window.webkitAudioContext)();
        if (audio.state === "suspended") audio.resume();
        if (!playing) paintListen("loading");
        const raw = await api.yamahaSound(timeOf(s.bar), timeOf(s.bar + s.bars));
        const buffer = await audio.decodeAudioData(raw);
        if (mine !== asked) return;
        end();
        source = audio.createBufferSource();
        source.buffer = buffer;
        source.loop = true;
        source.connect(audio.destination);
        source.start();
        startedAt = audio.currentTime;
        seconds = buffer.duration;
        playing = true;
        paintListen("playing");
        follow();
      } catch (e) {
        if (mine !== asked) return;
        stop();
        setText($("yam-listen-note"), words(e) || "SongToMIDI cannot play this section.");
      }
    }
    function end() {
      if (source) { try { source.stop(); } catch (e) { /* it did not start */ } source.disconnect(); source = null; }
    }
    function stop() {
      asked++;
      end();
      playing = false;
      cancelAnimationFrame(tick);
      $("yam-line").hidden = true;
      setText($("yam-listen-note"), "");
      if (v) paintListen("");
    }
    /* The line shows the place of the sound that the user hears now. */
    function follow() {
      cancelAnimationFrame(tick);
      const s = current(), line = $("yam-line");
      if (!playing || !s) return;
      const late = audio.outputLatency || audio.baseLatency || 0;
      const at = Math.max(0, audio.currentTime - startedAt - late) % seconds, [from, to] = range(), t0 = timeOf(from);
      line.hidden = false;
      line.style.left = ((timeOf(s.bar) + at - t0) / (timeOf(to) - t0)) * 100 + "%";
      tick = requestAnimationFrame(follow);
    }
    $("yam-listen").addEventListener("click", () => { if (playing) stop(); else { setText($("yam-listen-note"), ""); play(); } });

    // ---- Parts and sounds ---------------------------------------------------------------------------------------------------
    function renderTracks() {
      const box = $("yam-tracks"), focus = document.activeElement && document.activeElement.id;
      box.replaceChildren();
      for (const t of v.tracks) {
        const row = el("div", "yam-track"), name = el("span", "lane-name"), sw = el("span", "swatch");
        sw.style.setProperty("--c", "var(" + app.toneOf(t.stem) + ")");
        name.append(sw, el("span", null, t.name));
        const part = el("select", "select"), sound = el("select", "select"), volume = el("input", "text-field num");
        const cell = el("label", "yam-volume");
        part.id = "yam-part-" + t.id;
        sound.id = "yam-sound-" + t.id;
        part.setAttribute("aria-label", "Part of the style for " + t.name);
        sound.setAttribute("aria-label", "Sound for " + t.name);
        volume.id = "yam-volume-" + t.id;
        volume.type = "number";
        volume.min = 1;
        volume.max = 127;
        volume.setAttribute("aria-label", "Volume for " + t.name);
        volume.disabled = !parts[t.id];
        volume.dataset.part = parts[t.id] || "";
        cell.append(el("span", null, "Volume"), volume);
        part.append(new Option("Leave out", ""), ...v.parts.filter((p) => v.drumParts.includes(p[0]) === t.drums).map((p) => new Option(p[1], p[0])));
        part.value = parts[t.id] || "";
        sound.append(...t.voices.map((x) => new Option(x.name, x.id)));
        if (sounds[t.id] && t.voices.some((x) => x.id === sounds[t.id])) sound.value = sounds[t.id];
        sound.disabled = !part.value;
        row.toggleAttribute("data-out", !part.value);
        part.addEventListener("change", () => { parts[t.id] = part.value; changed(); });
        sound.addEventListener("change", () => { sounds[t.id] = sound.value; changed(); });
        volume.addEventListener("change", () => {
          const value = volume.value.trim() === "" || !Number.isFinite(volume.valueAsNumber) ? null : Math.max(1, Math.min(127, Math.round(volume.valueAsNumber)));
          dirty = true;
          renderSaved();
          askVolumes({ part: volume.dataset.part, value });
        });
        row.append(name, part, sound, cell);
        box.appendChild(row);
      }
      paintVolumes();
      if (focus && focus.startsWith("yam-") && $(focus)) $(focus).focus();
      // Two tracks in one part: say what the keyboard does with them
      const shared = v.parts.map(([id, name]) => [name, v.tracks.filter((t) => parts[t.id] === id).map((t) => t.name)]).filter((x) => x[1].length > 1);
      setText($("yam-shared"), shared.map(([name, list]) => list.slice(0, -1).join(", ") + " and " + list[list.length - 1] + " are both in " + name + ". The keyboard plays them with one sound: " + list[0] + ".").join(" "));
    }

    /* The volume of each part, as the mixer of the keyboard shows it. set: a volume that the user typed; an empty field gives the
       automatic volume again. */
    let volumesAsked = 0, volumesBusy = Promise.resolve();
    const askVolumes = (set) => (volumesBusy = volumesBusy.then(() => getVolumes(set)));     // one after the other
    async function getVolumes(set) {
      const mine = ++volumesAsked;
      try {
        const got = await api.yamahaVolumes(Object.assign(choice(), set ? { set } : {}));
        v.volumes = got.volumes;
        if (mine !== volumesAsked) return;
      } catch (e) { setText($("yam-note"), words(e)); }
      paintVolumes();
    }
    function paintVolumes() {
      for (const f of $("yam-tracks").querySelectorAll("input[data-part]")) {
        const known = v.volumes[f.dataset.part];
        f.value = known ? known.now : "";
        f.placeholder = known ? known.auto : "";
      }
    }

    // ---- Key, first beat, keyboard --------------------------------------------------------------------------------------------
    function renderChoices() {
      const key = $("yam-key");
      key.replaceChildren(...v.keys.map((k) => new Option(k.name + (k.shift ? (k.easy ? " (white keys)" : "") : " (song)"), k.shift)));
      key.value = shift;
      const first = $("yam-beat");
      first.replaceChildren(...Array.from({ length: v.meter }, (_, i) => new Option(i ? i + (i === 1 ? " beat" : " beats") + " later" : "As found", i)));
      first.value = beat;
      const kb = $("yam-keyboard");
      app.keyboardOptions(kb, v.keyboards);
      kb.value = v.keyboard;
    }
    $("yam-key").addEventListener("change", (e) => { shift = Number(e.target.value); changed(); });
    $("yam-beat").addEventListener("change", (e) => {
      stop();
      beat = Number(e.target.value);
      for (const s of sections) { s.bar = Math.min(s.bar, bars() - 1); s.bars = Math.min(s.bars, bars() - s.bar); }
      changed();
    });
    $("yam-keyboard").addEventListener("change", (e) => app.setKeyboard(e.target.value));
    async function keyboardChanged() {              // also from Settings: the sounds of the other keyboard
      if (!v || state.view !== "yamaha") return;
      try {
        const got = await api.yamaha();
        v.keyboard = got.keyboard;
        v.tracks = got.tracks;
        v.volumes = got.volumes;
        sounds = {};
        changed();
      } catch (e) { setText($("yam-note"), words(e)); }
    }

    // ---- Save and print ---------------------------------------------------------------------------------------------------------
    function renderSaved() {
      const box = $("yam-next");
      box.hidden = !saved;
      if (saved) { setText($("yam-file"), saved); $("yam-again").hidden = !dirty; }
    }
    $("yam-save").addEventListener("click", async () => {
      const b = $("yam-save");
      b.disabled = true;
      setText($("yam-note"), "");
      try {
        await volumesBusy;                   // a volume that the user typed just before the click
        const r = await api.yamahaSave(choice());
        const first = !saved;
        saved = r.file;
        dirty = false;
        renderSaved();
        setText($("yam-note"), first ? "Saved next to the MIDI file." : "Saved again.");
        if (first) $("yam-next").scrollIntoView({ block: "nearest", behavior: document.documentElement.dataset.motionEffective === "full" ? "smooth" : "auto" });
        app.savedFile();
      } catch (e) { setText($("yam-note"), words(e)); }
      b.disabled = false;
      b.focus();
    });
    $("yam-print").addEventListener("click", async () => {
      setText($("yam-note"), "");
      try { await api.printChords(choice()); setText($("yam-note"), "The chords open in your web browser. Print them from there."); }
      catch (e) { setText($("yam-note"), words(e)); }
    });
    $("yam-folder").addEventListener("click", () => api.openFolder().then(() => {}, (e) => setText($("yam-note"), words(e))));
    $("yam-back").addEventListener("click", () => app.show("done"));
    $("to-yamaha").addEventListener("click", load);

    // The button row has an edge only while the page scrolls under it, as in the Quality view
    const row = $("yam-bar");
    function edge() {
      if (state.view === "yamaha") row.toggleAttribute("data-over", document.documentElement.scrollHeight - window.innerHeight - window.scrollY > 8);
    }
    window.addEventListener("scroll", edge, { passive: true });
    new ResizeObserver(edge).observe($("view-yamaha"));

    return { stop, draw, keyboardChanged, ready: () => !!v && !!state.run && v.song === state.song };
  }

  return { start };
})();
