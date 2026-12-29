/* The keyboard style page (DESIGN.md 4.16): the song on top, under it the panel "Style control" of a Yamaha keyboard, then a mixer. A button of
   the panel does what the real one does (owner's manual of the PSR-SX720, pages 59 to 61): it acts when it goes down; a section is only chosen
   while the style stands still, and START/STOP starts it; an intro goes to the Main, a Main repeats, a fill goes to its Main, an ending stops.
   A click on a part of the song plays it at once. The page plays the notes of the style with the chosen sounds, or the recording to compare.
   In the mixer, each instrument has a switch, a sound and a level.
   app.js gives this file its helpers (SongToMIDIYamaha.start). */
"use strict";

window.SongToMIDIYamaha = (function () {
  const MAINS = ["Main A", "Main B", "Main C", "Main D"];
  const LENGTHS = [1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 24, 32];
  const START = ["Intro 1", "Intro 2", "Intro 3"], END = ["Ending 1", "Ending 2", "Ending 3"], ROMAN = { 1: "I", 2: "II", 3: "III" };
  const PITCHED = ["Bass", "Chd1", "Chd2", "Phr1", "Phr2", "Pad"];
  const ROLES = { verse: "Verse", lift: "Pre-chorus", chorus: "Chorus", bridge: "Bridge", solo: "Interlude", break: "Quiet part" };

  function start(app) {
    const { $, el, icon, api, state, colour, clock, words, setText, setProblem, amount, trackName, listenButton, paintListen } = app;
    let v = null;                 // /api/yamaha: the song as bars, pieces, chords and tracks
    let sections = [], active = "", shift = 0, beat = 0, parts = {}, sounds = {}, levels = {};      // levels: { instrument: dB next to the automatic level }
    let soundsOf = {}, removed = {};      // the sounds that the user chose for another keyboard, and the pieces that the user removed
    let editing = false, keepTimer = 0;
    let band = true, autoFill = true;      // the buttons ACMP and AUTO FILL IN
    let standby = false;                   // SYNC START is on: the keyboard waits for the first chord

    // ---- The data -------------------------------------------------------------------------------------------------
    /* Get the style of the song that the window shows, one time. */
    let loading = null;           // { song, done }: its answer is on the way
    function load() {
      if (v && v.song === state.song) return Promise.resolve();
      if (!loading || loading.song !== state.song) loading = { song: state.song, done: fetchStyle(state.song) };
      return loading.done;
    }
    async function fetchStyle(song) {
      let got;
      try { got = await api.yamaha(); } finally { if (loading && loading.song === song) loading = null; }
      if (state.song !== song) return;               // the window shows another song now
      const kept = got.choice || {};
      got.song = song;
      v = got;
      sections = (kept.sections || got.sections).map((s) => Object.assign({}, s));
      shift = kept.shift || 0;
      beat = kept.beat || 0;
      parts = {};
      sounds = {};
      levels = Object.assign({}, kept.levels);
      soundsOf = Object.assign({}, kept.others);
      removed = {};
      for (const t of got.tracks) {
        parts[t.id] = kept.parts && t.id in kept.parts ? kept.parts[t.id] : t.part;
      }
      // another keyboard since then: its own sounds, and the ones of the keyboard before it stay for later
      if (kept.keyboard === undefined || kept.keyboard === got.keyboard) sounds = Object.assign({}, kept.chosen);
      else { soundsOf[kept.keyboard] = kept.chosen || {}; sounds = Object.assign({}, soundsOf[got.keyboard]); }
      player.lastMain = "";
      active = main("Main A");
      band = autoFill = true;
      standby = false;
      for (const b of Object.values(only)) b.setAttribute("aria-pressed", "false");
      setEditing(false);
      setText($("yam-note"), "");
      paintLevels();                                 // the sound card still has the volumes of the song before it
    }
    async function open() {
      const song = state.song, from = state.view;
      try {
        await load();
        if (state.song !== song || state.view !== from) return;                     // the user went to another page in the meantime
        state.styleOpen = true;
        render();
        app.show("yamaha");
        if (hasSound() && active) fetchPiece(active, "style").catch(() => {});             // START/STOP then starts it at once
        voice = { waits: [], ready: new Set(), tries: 0, first: true };
        takeVoiceOut();
      } catch (e) {
        if (state.song !== song || state.view !== from) return;
        app.show("done");
        setProblem($("save-note"), words(e));
      }
    }

    const lines = () => v.lines.map((x) => x + beat).filter((x) => x < v.beats.length);
    const bars = () => lines().length - 1;
    const timeOf = (bar) => v.beats[lines()[Math.max(0, Math.min(bars(), bar))]];
    const find = (name) => sections.find((s) => s.name === name);
    const current = () => find(active);
    const choice = () => ({ sections, shift, beat, parts, levels, keyboard: v.keyboard, chosen: sounds, others: soundsOf });       // chosen: only what the user chose
    const found = (name) => v.sections.find((s) => s.name === name);            // where SongToMIDI put the piece
    const known = () => Object.keys(v.roles).length > 0;                          // a song that was not separated has no names of parts
    /* A part of the song: [first bar, bar after the last, letter, role, its best bars: first and how many, the bar of its fill] */
    const partAt = (bar) => v.phrases.find((p) => bar >= p[0] && bar < p[1]);
    function partName(p) {
      const edge = { intro: "Intro", ending: "Ending" }[p[2]];
      if (edge) return edge;
      if (!known()) return "Part " + p[2];
      return ROLES[p[3] === "verse" && v.roles["Main " + p[2]] === "lift" ? "lift" : p[3]] || "Part " + p[2];
    }
    /* What A to D are in the song: "Verse". */
    function role(name) {
      const s = find(name), first = found(name);
      if (!s || !known()) return "";
      if (first && s.bar === first.bar) { const look = v.looks[name] || ""; return (ROLES[v.roles[name]] || "") + (look.startsWith("with") ? " " : look && ", ") + look; }
      const p = partAt(s.bar);
      return p ? partName(p) : "";
    }
    const barsText = (k) => amount(k, "bar");
    const isFill = (name) => name.startsWith("Fill"), isMain = (name) => MAINS.includes(name);
    const letter = (name) => name.slice(-1);
    /* The name that the keyboard has for it: "Main A", "Fill A", "Intro I", "Break" */
    const spoken = (name) => (START.includes(name) || END.includes(name) ? name.slice(0, -1) + ROMAN[letter(name)] : name);

    /* The choices stay with the song (History). A file that the user saved or sent can be old now. */
    function keep() {
      const style = v;
      clearTimeout(keepTimer);
      keepTimer = setTimeout(() => api.yamahaKeep(choice()).then(() => { if (v === style) app.refreshDone(); }, () => {}), 300);
    }
    function changed() {
      setText($("yam-note"), "");
      repaint();
    }
    function repaint() {
      keep();
      render();
      askLoud();
      renew();
      takeVoiceOut();                                // another piece of the song can be in a button now
    }

    // ---- The whole page ---------------------------------------------------------------------------------------------
    function render() {
      if (!sections.some((s) => s.name === active)) active = (sections[0] || {}).name || "";
      app.artNode($("yam-art"), state.song);
      setText($("yam-h"), state.song.title);
      setText($("yam-artist"), state.song.artist);
      // the keyboard is found by itself: the one on the cable, or the last one
      setText($("yam-for"), v.keyboard ? "With the sounds of the " + v.keyboard : "With sounds that all Yamaha keyboards have." + (state.plugged ? "" : " Connect your keyboard to use its own."));
      renderPlace();
      renderMixer();
      renderChoices();
    }
    /* What depends on the section that is chosen or plays. The mixer and the lists do not: the user can have a slider in the hand. */
    function renderPlace() {
      renderPanel();
      renderSong();
      renderEditor();
      draw();
    }

    /* An engraved sign on a button of the keyboard */
    function sign(name) {
      const s = icon("plus");
      s.setAttribute("class", "sign");
      s.querySelector("use").setAttribute("href", "#" + name);
      return s;
    }

    // ---- The panel of the keyboard ------------------------------------------------------------------------------------
    /* A button acts when it goes down, not when it comes up, as on the keyboard. A short click also shows the way down and up. */
    const DOWN = 90;                 // ms
    function pushable(b, act) {
      const up = () => {
        const since = b.dataset.down;                 // another press can come before this one is up
        setTimeout(() => { if (b.dataset.down === since) b.removeAttribute("data-down"); }, Math.max(0, DOWN - (performance.now() - Number(since))));
      };
      b.addEventListener("pointerdown", (e) => {
        if (e.button) return;
        b.dataset.down = performance.now();
        act();
      });
      for (const x of ["pointerup", "pointercancel", "pointerleave"]) b.addEventListener(x, () => { if (b.hasAttribute("data-down")) up(); });
      // the keys of the computer, and a program that reads the page aloud
      b.addEventListener("click", (e) => { if (e.detail) return; b.dataset.down = performance.now(); act(); up(); });
    }
    const tiles = new Map();         // section name -> its button. A fill has none: its Main plays it
    const tileOf = (name) => tiles.get(isFill(name) ? "Main " + letter(name) : name);
    const engraved = (name) => (isMain(name) ? el("span", "cap-text", letter(name)) : sign(name === "Break" ? "k-break" : "k-" + letter(name)));
    for (const [box, names] of [["intro", START], ["main", MAINS], ["break", ["Break"]], ["ending", END]]) for (const name of names) {
      const b = el("button", "key"), cap = el("span", "cap");
      b.type = "button";
      b.dataset.piece = name;
      cap.append(el("i", "lamp"), engraved(name));
      b.append(cap);
      pushable(b, () => push(name));
      tiles.set(name, b);
      $("keys-" + box).append(b);
    }
    function renderPanel() {
      for (const [name, b] of tiles) {
        const there = !!find(name), adds = !there && editing, what = isMain(name) && role(name);
        b.toggleAttribute("data-has", there);                  // as on the keyboard: a button with no lamp has no content
        b.setAttribute("aria-disabled", String(!there && !editing));
        b.setAttribute("aria-label", (adds ? "Add " : "") + spoken(name) + (what ? ", " + what.toLowerCase() : "") + (there ? ", " + barsText(find(name).bars) : ""));
        if (b.hasAttribute("data-adds") !== adds) {
          b.toggleAttribute("data-adds", adds);
          b.firstChild.lastChild.replaceWith(adds ? icon("plus") : engraved(name));
        }
      }
      paintPlay();
    }
    /* Buttons for the hands of the player: their lamps and what they do to the style are here, the keys of the instrument are not. */
    const only = Object.fromEntries([...$("panel").querySelectorAll("[data-only]")].map((b) => [b.dataset.only, b]));
    const turn = (b) => { const on = b.getAttribute("aria-pressed") !== "true"; b.setAttribute("aria-pressed", String(on)); return on; };
    const tell = (text) => setText($("yam-now"), text);
    pushable(only.ots, () => tell(turn(only.ots) ? "OTS LINK: on the keyboard, Main A to D now also change the sound of your right hand." : "OTS LINK is off."));
    pushable(only.stop, () => {
      if (!band) tell("SYNC STOP needs ACMP.");
      else tell(turn(only.stop) ? "SYNC STOP: on the keyboard, the style now stops when you release the keys of your left hand." : "SYNC STOP is off.");
    });
    pushable($("yam-sync"), () => {
      const on = !!player.now || !!player.loading || !standby;          // while the style plays, it stops and waits (owner's manual, page 59)
      stop();
      standby = on;
      paintPlay();
      tell(on ? "SYNC START: on the keyboard, the style now starts with your first chord. Here, press START/STOP." : "SYNC START is off.");
    });
    pushable($("yam-acmp"), () => {
      band = !band;
      if (!band) only.stop.setAttribute("aria-pressed", "false");
      setText($("yam-note"), "");
      paintLevels();
      paintPlay();
      renderSong();
    });
    pushable($("yam-autofill"), () => { autoFill = !autoFill; paintPlay(); });

    /* A section button of the panel */
    function push(name) {
      if (!find(name)) {
        if (editing) add(name); else tell("This style has no " + spoken(name) + ". To add it, click “Change this piece”.");
        return;
      }
      const now = player.now;
      if (editing || now) { if (now && now.name === name && END.includes(name) && !editing) slowDown(); else play(name); return; }
      if (player.loading) stop();
      if (isMain(name)) player.lastMain = name;
      active = name;
      render();
    }
    /* This piece plays now, or next when the style plays */
    function play(name) {
      active = name;
      setText($("yam-note"), "");
      render();
      if (!hasSound()) return;
      if (editing || !player.now) begin(name); else queue(name);
    }

    /* A piece as far as the song has these bars */
    function fit(s) {
      s.bars = Math.max(1, Math.min(32, bars(), s.bars));
      s.bar = Math.max(0, Math.min(bars() - s.bars, s.bar));
      return s;
    }
    function add(name) {
      let s = removed[name] || found(name);            // it was removed: its place again
      if (!s) {
        const l = letter(name), count = v.oneBar.includes(name) ? 1 : 4, near = find("Main " + l) || current();
        const phrase = v.phrases.find((p) => p[2] === l) || (END.includes(name) && v.phrases[v.phrases.length - 1]) || (START.includes(name) && v.phrases[0]);
        s = { name, bars: phrase && MAINS.includes(name) ? phrase[5] : count,
          bar: phrase ? (MAINS.includes(name) ? phrase[4] : START.includes(name) ? phrase[0] : phrase[1] - count) : near ? near.bar : 0 };
      }
      const fill = isMain(name) && (removed["Fill " + letter(name)] || found("Fill " + letter(name)));
      sections.push(fit(Object.assign({}, s)), ...(fill && !find(fill.name) ? [fit(Object.assign({}, fill))] : []));
      sections.sort((a, b) => v.names.indexOf(a.name) - v.names.indexOf(b.name));
      active = name;
      changed();
      if (tileOf(name)) tileOf(name).focus();
      if (hasSound()) begin(name);
    }

    // ---- The song above the panel -------------------------------------------------------------------------------------
    function renderSong() {
      const box = $("yam-blocks"), end = v.seconds;
      box.replaceChildren();
      for (const part of v.phrases) {
        const [a, b, tag] = part;
        if (a >= bars()) continue;
        const name = tag === "intro" ? "Intro 1" : tag === "ending" ? "Ending 1" : "Main " + tag, there = !!find(name);
        const room = (box.clientWidth || 880) * ((timeOf(b) - timeOf(a)) / end), one = tag.length === 1 ? tag : "";
        const word = [editing || !known() ? "" : one, partName(part)].filter(Boolean).join(" · ");                  // "A · Verse"
        const block = el("button", "yam-block", room > 10 + word.length * 7.5 ? word : one);
        block.type = "button";
        block.tabIndex = -1;                                  // the same as the buttons below, for the mouse
        block.style.left = (timeOf(a) / end) * 100 + "%";
        block.style.width = ((timeOf(b) - timeOf(a)) / end) * 100 + "%";
        block.toggleAttribute("data-on", name === active || (isFill(active) && letter(active) === tag));
        block.disabled = !there && !editing;
        block.addEventListener("click", () => { if (editing) take(part); else play(name); });
        box.appendChild(block);
      }
      const s = current(), mark = $("yam-here");
      $("yam-unsure").hidden = v.sure >= 0.85;
      mark.hidden = !s;
      if (!s) { setText($("yam-now"), ""); return; }
      mark.style.left = (timeOf(s.bar) / end) * 100 + "%";
      mark.style.width = ((timeOf(s.bar + s.bars) - timeOf(s.bar)) / end) * 100 + "%";
      setText($("yam-now"), editing ? spoken(active) + ": " + barsText(s.bars) : !band ? "ACMP is off: only the drums play."
        : [purpose(active), leftHand(active)].filter(Boolean).join(" "));
    }
    /* What the button does on the keyboard, in one sentence */
    function purpose(name) {
      const then = after(name), me = spoken(name), count = find(name).bars;
      if (isMain(name)) return me + (role(name) ? " is the " + role(name).toLowerCase() + ". It" : "") + " repeats until you press another button.";
      if (START.includes(name)) return me + " plays " + barsText(count) + "." + (then ? " Then " + then + " starts." : "");
      if (END.includes(name)) return me + " plays " + barsText(count) + (songEnds(name) ? ", with the last chord of the song." : ".") + " Then the style stops.";
      if (isFill(name)) return "This is the fill: one bar that leads to " + main("Main " + letter(name)) + ".";
      return "Break is one bar " + (find(name).bar === v.stop ? "with a short stop" : "of the song") + ". Then " + (then || "the style") + " goes on.";
    }

    /* An ending that has the last chord of the song (a song that fades out has none) */
    const songEnds = (name) => { const s = find(name), last = s.bar + s.bars; return !!v.final && beat === 0 && s.bar < v.final[0] && v.final[0] < last && last <= v.final[1]; };

    /* The style follows the chords of the left hand. Only an intro and an ending have their own chords: they need the chord of the key. */
    const drumsOnly = (name) => Object.keys(v.loud[name] || {}).every((part) => v.drumParts.includes(part));
    function leftHand(name) {
      if ((!START.includes(name) && !END.includes(name)) || drumsOnly(name)) return "";
      return "Hold " + v.keys.find((k) => k.shift === shift).name.replace(" major", "").replace(" minor", "m") + " with your left hand.";
    }

    /* The line from the piece in the song to its button */
    function drawLink() {
      const box = $("yam-link"), t = tileOf(active), s = current(), path = box.querySelector("path");
      if (!t || !s) { path.setAttribute("d", ""); return; }
      const r = box.getBoundingClientRect(), k = t.getBoundingClientRect(), m = $("yam-here").getBoundingClientRect();
      const x = m.left + m.width / 2 - r.left, to = k.left + k.width / 2 - r.left, h = r.height;
      path.setAttribute("d", "M" + x + " 0 C" + x + " " + h * 0.8 + " " + to + " " + h * 0.2 + " " + to + " " + h);
    }

    // ---- Change the piece ------------------------------------------------------------------------------------------------
    function setEditing(on) {
      editing = on;
      $("yam-editor").hidden = !on;
      $("panel").toggleAttribute("data-edit", on);
      $("yam-edit").setAttribute("aria-expanded", String(on));
      setText($("yam-edit-word"), on ? "Done" : "Change this piece");
      $("yam-edit").querySelector("use").setAttribute("href", on ? "#i-check" : "#i-edit");
    }
    $("yam-edit").addEventListener("click", () => {
      stop();
      setEditing(!editing);
      render();
      if (editing) $("yam-editor").scrollIntoView({ block: "nearest", behavior: document.documentElement.dataset.motionEffective === "full" ? "smooth" : "auto" });
    });

    /* The bars that the picture shows: the piece with 2 bars on each side, and 8 bars at least. */
    function range() {
      const s = current(), side = Math.max(2, Math.ceil((8 - s.bars) / 2));
      const from = Math.max(0, Math.min(s.bar - side, bars() - Math.min(bars(), s.bars + 2 * side)));
      return [from, Math.min(bars(), from + s.bars + 2 * side)];
    }
    const chordName = (c) => v.chordNames[shift][c.join()];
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

    const lengths = () => { const s = current(), most = bars() - s.bar; return LENGTHS.concat(s.bars).filter((x, i, a) => x <= most && a.indexOf(x) === i).sort((a, b) => a - b); };
    function renderEditor() {
      const s = current();
      if (!s || !editing) return;
      const one = v.oneBar.includes(s.name), sizes = lengths(), at = sizes.indexOf(s.bars), focus = document.activeElement;
      $("yam-earlier").disabled = s.bar < 1;
      $("yam-later").disabled = s.bar + s.bars >= bars();
      $("yam-shorter").disabled = one || at < 1;
      $("yam-longer").disabled = one || at >= sizes.length - 1;
      $("yam-remove").disabled = !sections.some((q) => q !== s && !(isMain(s.name) && q.name === "Fill " + letter(s.name)));
      // The last step in one direction: the focus goes to the button for the other direction
      const pair = focus && focus.disabled && focus.closest(".pair");
      if (pair) (pair.querySelector("button:not(:disabled)") || $("yam-from")).focus();
      const word = spoken(s.name), first = found(s.name), pairOf = letter(s.name);
      $("yam-which").hidden = !isFill(s.name) && !isMain(s.name);
      setText($("yam-which-main-word"), "Main " + pairOf);
      setText($("yam-which-fill-word"), "Fill " + pairOf);
      $("yam-which-main").checked = !isFill(s.name);
      $("yam-which-fill").checked = isFill(s.name);
      setText($("yam-remove"), "Remove " + word);
      setText($("yam-restore"), "Restore " + word);
      $("yam-restore").hidden = !first || (first.bar === s.bar && first.bars === s.bars);
      const from0 = $("yam-from");
      from0.replaceChildren(...v.phrases.filter((p) => p[0] < bars()).map((p, i) => new Option(partName(p) + ", " + clock(Math.max(0, timeOf(p[0]))), i)));
      from0.value = Math.max(0, v.phrases.indexOf(partAt(isFill(s.name) ? Math.min(bars() - 1, s.bar + 1) : s.bar)));
      const clash = overlap(s);
      $("yam-overlap").hidden = !clash;
      setText($("yam-overlap-text"), clash);
      const [from, to] = range(), t0 = timeOf(from), t1 = timeOf(to), top = $("yam-ruler");
      const place = (t) => ((t - t0) / (t1 - t0)) * 100 + "%";
      top.replaceChildren();
      for (let b = from; b < to; b++) {
        const cell = el("span", "yam-bar");
        cell.style.left = place(timeOf(b));
        cell.style.width = ((timeOf(b + 1) - timeOf(b)) / (t1 - t0)) * 100 + "%";
        cell.toggleAttribute("data-out", b < s.bar || b >= s.bar + s.bars);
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
      for (let b = s.bar; b < s.bar + s.bars; b++) chords.push(chordsIn(b).map((c) => c.name).join(" ") || "no chord");
      $("yam-plot").setAttribute("aria-label", spoken(s.name) + ", bars " + (s.bar + 1) + " to " + (s.bar + s.bars) + ". Chords: " + chords.join(", "));
    }

    /* Two pieces with the same bars are no problem in the file. But a fill inside a piece that repeats comes back each time. The whole part
       that SongToMIDI found has the fills of the song: they belong there. */
    const asFound = (s) => { const f = found(s.name); return !!f && f.bar === s.bar && f.bars === s.bars; };
    function overlap(s) {
      const inside = (q, m) => q.bar >= m.bar && q.bar < m.bar + m.bars, one = (q) => isFill(q.name);
      if (one(s)) {
        const m = sections.find((q) => MAINS.includes(q.name) && inside(s, q) && !asFound(q));
        return m ? "This bar is also in " + m.name + ". " + m.name + " repeats, so you hear it each time. Move this bar, or make " + m.name + " shorter." : "";
      }
      if (!MAINS.includes(s.name)) return "";
      const f = sections.find((q) => one(q) && inside(q, s)), me = s.name;
      if (f && !asFound(s)) return me + " includes " + f.name + ". " + me + " repeats, so you hear it each time. Click Shorter, or choose another part.";
      // a very short song can have two Mains on the same bars: one of them with fewer instruments, or lighter drums (steps.py)
      const twin = sections.find((q) => q !== s && MAINS.includes(q.name) && !(asFound(q) && asFound(s)) && Math.min(q.bar + q.bars, s.bar + s.bars) - Math.max(q.bar, s.bar) >= Math.min(q.bars, s.bars) / 2);
      return twin ? me + " and " + twin.name + " have the same bars, so they sound the same." : "";
    }
    /* The fill of a letter goes with it to another part of the song, when the user did not move the fill */
    function carryFill(name, to) {
      const f = MAINS.includes(name) && find("Fill " + letter(name));
      if (!f) return;
      const auto = found(f.name), old = partAt(find(name).bar);
      if ((auto && f.bar === auto.bar) || (old && f.bar === old[6])) f.bar = Math.max(0, Math.min(bars() - 1, to));
    }
    /* This piece plays another part of the song: the whole part, or a fill the bar that leads into the part */
    function take(p) {
      const s = current(), one = v.oneBar.includes(s.name);
      carryFill(s.name, p[6]);
      put(one ? p[6] : p[4], one ? 1 : p[5]);
    }
    /* The active piece gets these bars, and plays from its new place at once. */
    function put(bar, count) {
      fit(Object.assign(current(), { bar, bars: count }));
      changed();
      if (hasSound()) begin(active);
    }
    $("yam-from").addEventListener("change", (e) => take(v.phrases[Number(e.target.value)]));
    $("yam-restore").addEventListener("click", () => {
      const s = current(), first = found(s.name), fill = MAINS.includes(s.name) && found("Fill " + letter(s.name));
      if (fill) carryFill(s.name, fill.bar);
      put(first.bar, first.bars);
      $("yam-from").focus();                          // this button goes away
    });
    $("yam-earlier").addEventListener("click", () => { const s = current(); put(s.bar - 1, s.bars); });
    $("yam-later").addEventListener("click", () => { const s = current(); put(s.bar + 1, s.bars); });
    const step = (by) => { const s = current(), sizes = lengths(); put(s.bar, sizes[sizes.indexOf(s.bars) + by]); };
    $("yam-shorter").addEventListener("click", () => step(-1));
    $("yam-longer").addEventListener("click", () => step(1));
    $("yam-remove").addEventListener("click", () => {
      stop();
      const gone = isMain(active) ? [active, "Fill " + letter(active)] : [active], at = sections.findIndex((s) => s.name === active);      // a fill needs its Main
      for (const s of sections.filter((x) => gone.includes(x.name))) removed[s.name] = s;
      sections = sections.filter((s) => !gone.includes(s.name));
      active = isFill(active) ? main("Main " + letter(active)) : (sections[at] || sections[at - 1] || {}).name || "";
      if (isFill(active)) active = main("Main " + letter(active));
      changed();
      if (tileOf(active)) tileOf(active).focus();
    });
    for (const x of [$("yam-which-main"), $("yam-which-fill")]) x.addEventListener("change", () => {
      const name = x.value + " " + letter(active);
      if (find(name)) play(name); else add(name);
      x.focus();
    });

    // The frame around the piece: drag it, or one of its ends. It jumps from bar line to bar line.
    const plot = $("yam-plot"), frame = $("yam-frame");
    frame.addEventListener("pointerdown", (e) => {
      if (e.button) return;
      const s = current(), one = v.oneBar.includes(s.name), end = e.target.dataset.end || "", rect = plot.getBoundingClientRect();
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
      const drag = (ev) => {
        const b = barAt(ev.clientX);
        if (one) now = { bar: Math.max(from, Math.min(to - 1, b)), bars: 1 };
        else if (end === "start") { const last = first.bar + first.bars, a = Math.min(last - 1, b); now = { bar: a, bars: last - a }; }
        else if (end === "end") now = { bar: first.bar, bars: Math.max(1, b - first.bar) };
        else now = { bar: Math.max(from, Math.min(to - first.bars, first.bar + b - grab)), bars: first.bars };
        frame.style.left = ((timeOf(now.bar) - t0) / (t1 - t0)) * 100 + "%";
        frame.style.width = ((timeOf(now.bar + now.bars) - timeOf(now.bar)) / (t1 - t0)) * 100 + "%";
      };
      const done = () => {
        frame.removeEventListener("pointermove", drag);
        frame.removeEventListener("pointerup", done);
        frame.removeEventListener("pointercancel", done);
        frame.toggleAttribute("data-drag", false);
        if (now.bar !== first.bar || now.bars !== first.bars) put(now.bar, now.bars);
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
    /* The sound of the song from t0 to t1 as bars, `tone(time)` gives the colour of each. */
    function wave(c, t0, t1, tone) {
      const p = canvas(c), env = state.data["env:song"];
      if (!p || !env || !env.length) return;
      const { g, w, h, d } = p, wide = Math.max(2, Math.round(3 * d)), bar = Math.max(1, wide - Math.round(d));
      for (let x = 0; x < w; x += wide) {
        const t = t0 + (x / w) * (t1 - t0), half = Math.max(d * 0.5, env[Math.min(env.length - 1, Math.floor((t / v.seconds) * env.length))] * (h / 2 - d));
        g.fillStyle = tone(t);
        g.fillRect(x, Math.round(h / 2 - half), bar, Math.max(1, Math.round(half * 2)));
      }
    }

    function draw() {
      if (!v || state.view !== "yamaha") return;
      const s = current(), strong = colour("--accent"), used = colour("--text-2"), rest = colour("--line");
      const span = (q) => [timeOf(q.bar), timeOf(q.bar + q.bars)], inside = ([a, b], t) => t >= a && t < b;
      // only the bars of the buttons are in the style: the rest of the song is faint
      const here = s ? span(s) : [0, 0], all = sections.map(span);
      wave($("yam-wave"), 0, v.seconds, (t) => (inside(here, t) ? strong : all.some((x) => inside(x, t)) ? used : rest));
      drawLink();
      if (editing) drawPiece();
    }

    /* The notes of the instruments that are on, in the colours of their tracks; the drums are the rows at the bottom. */
    function drawPiece() {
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
        const twins = tracks.slice(0, i).filter((q) => q.name === t.name).length, label = twins ? t.name + " " + (twins + 1) : t.name;      // as yamaha._labels
        const mine = v.tracks.filter((q) => q.label === label || (q.drums && t.stem === "drums"));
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
    let wide = 0;
    const sized = new ResizeObserver(() => {
      const now = $("yam-blocks").clientWidth;
      if (v && now && now !== wide) { wide = now; renderSong(); }            // the names of the parts, where there is room
      draw();
    });
    for (const id of ["yam-song", "yam-plot", "panel"]) sized.observe($(id));

    // ---- The player: it does what the keyboard does -----------------------------------------------------------------------
    /* now: the piece that sounds. next: the piece that starts at an exact moment (a bar line, or the end of `now`).
       queued: the button that the user pressed, until its piece starts. sounding: all that sounds or will sound, also what rings out.
       changes: how many times the user changed the sound of the style. */
    const player = { audio: null, out: null, stems: new Map(), shown: new Map(), shownAt: 0, now: null, next: null, queued: "", loading: "", loaded: new Map(), sounding: new Set(), left: 0, asked: 0, changes: 0, tick: 0, ahead: 0, clock: 0, rest: 0, songToo: false };
    /* What plays: "style", the notes of the style with the chosen sounds, or "song", the recording */
    const hear = () => ($("yam-hear-song").checked && v.audio.length ? "song" : "style");
    const hasSound = () => v.tracks.some((t) => t.notes);
    const beatS = () => (60 / v.tempo) * (v.compound ? 1.5 : 1);                       // the keyboard keeps one tempo
    const repeats = (name) => editing || isMain(name);
    const main = (name) => (find(name) ? name : (sections.find((s) => MAINS.includes(s.name)) || {}).name || "");
    function after(name) {
      if (END.includes(name)) return "";
      if (isFill(name)) return main("Main " + letter(name));
      return main(player.lastMain || "Main A");
    }

    const RATE = 44100;
    /* A time on a whole sample. Between two samples, the browser mixes them: a Main would lose its high tones in each round. */
    const whole = (s) => Math.round(s * RATE) / RATE;
    function context() {
      clearTimeout(player.rest);
      if (!player.audio) {
        player.audio = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: RATE });
        player.out = player.audio.createGain();                       // the whole style: silent while an example of a sound plays
        player.out.connect(player.audio.destination);
      }
      if (player.audio.state === "suspended") player.audio.resume();
      return player.audio;
    }
    /* One volume control for each instrument, so that a switch works at once, also in the middle of a bar */
    function stem(key) {
      if (!player.stems.has(key)) {
        const a = context(), gain = a.createGain(), side = a.createStereoPanner(), meter = a.createAnalyser();
        meter.fftSize = 512;
        gain.gain.value = loudness(key);
        side.pan.value = sideOf(key);
        gain.connect(side);
        side.connect(meter);
        meter.connect(player.out);
        if (key !== "song") {                                         // the keyboard has a little room on each sound
          const send = a.createGain();
          send.gain.value = v.drumParts.includes(key) ? 0.05 : 0.12;
          meter.connect(send);
          send.connect(reverb());
        }
        player.stems.set(key, { gain, side, meter });
      }
      return player.stems.get(key);
    }
    function reverb() {
      if (!player.reverb) {
        const a = context(), n = Math.round(1.3 * a.sampleRate), wall = a.createBuffer(2, n, a.sampleRate), soft = a.createBiquadFilter();
        for (let c = 0; c < 2; c++) { const x = wall.getChannelData(c); for (let i = 0; i < n; i++) x[i] = (Math.random() * 2 - 1) * Math.pow(10, (-3 * i) / n); }
        player.reverb = a.createConvolver();
        player.reverb.buffer = wall;
        soft.type = "lowpass";
        soft.frequency.value = 5000;
        player.reverb.connect(soft);
        soft.connect(player.out);
      }
      return player.reverb;
    }
    /* An instrument that is off is silent, and with ACMP off only the drums play. A level that the user moved counts here too. The original song is
       the whole recording: the switches and the levels are for the style. key: a part of the style, or "song" */
    const playersOf = (part) => v.tracks.filter((t) => parts[t.id] === part);
    /* Where an instrument is between left (-1) and right (1), as in the file: the place of the first one of its part. The original song has its own. */
    const sideOf = (key) => { const first = playersOf(key)[0]; return first ? (2 * first.pan) / 127 - 1 : 0; };
    function loudness(key) {
      if (key === "song") return 1;
      return playersOf(key).length && (band || v.drumParts.includes(key)) ? Math.pow(10, moved(key) / 20) : 0;
    }
    /* The piece whose loudness counts for the original song: a fill and a break are as loud there as the Main next to them, else the volume jumps. */
    function loudAs(name) {
      const at = find(name).bar, near = (x) => Math.abs(x.bar + x.bars / 2 - at);
      return isFill(name) ? main("Main " + letter(name)) || name : name === "Break" ? (sections.filter((x) => isMain(x.name)).sort((a, b) => near(a) - near(b))[0] || find(name)).name : name;
    }
    /* What makes the original song as loud as this section of the style: the server gives the song as loud as one instrument (minus.part) */
    function songGain(name) {
      let sum = 0;
      for (const [part, db] of Object.entries(v.loud[loudAs(name)] || {})) if (playersOf(part).length) sum += Math.pow(10, (db + moved(part)) / 10);
      return Math.sqrt(sum || 1);
    }
    function paintLevels() {
      if (!player.audio) return;
      const now = player.audio.currentTime;
      for (const [key, s] of player.stems) { s.gain.gain.setTargetAtTime(loudness(key), now, 0.015); s.side.pan.setTargetAtTime(sideOf(key), now, 0.015); }
      for (const p of [player.now, player.next]) if (p && p.song) for (const x of p.out) x.fits.gain.setTargetAtTime(songGain(p.name), now, 0.015);
    }

    /* The sound of a piece, one buffer for each instrument: [[key, buffer]] */
    function fetched(key, get) {
      if (!player.loaded.has(key)) {
        const one = get().then((x) => (player.audio || new OfflineAudioContext(2, 1, RATE)).decodeAudioData(x)).then((x) => { weigh(one, x); return x; });
        player.loaded.set(key, one);
        one.catch(() => player.loaded.delete(key));
      }
      const got = player.loaded.get(key);               // the last used one comes last
      player.loaded.delete(key);
      player.loaded.set(key, got);
      return got;
    }
    /* A whole verse of 6 instruments has about 40 MB: the pieces that were not used for the longest time go away. */
    const MOST_MB = 200, sizes = new WeakMap();
    function weigh(one, x) {
      sizes.set(one, x.length * x.numberOfChannels * 4 / 1e6);
      let sum = 0;
      for (const [key, p] of [...player.loaded].reverse()) if ((sum += sizes.get(p) || 0) > MOST_MB) player.loaded.delete(key);
    }
    /* The song without the voice (minus.py). The computer takes the voice out part by part: first the part that the user waits for, then the button that is
       chosen, then all others. waits: [{ part, resolve, reject }]; ready: the parts that are there; first: the page has opened a moment ago */
    let voice = null, voiceTimer = 0;
    const partOf = (s) => [timeOf(s.bar), timeOf(s.bar + s.bars)];
    const withoutVoice = (part) => (voice.ready.has(part.join()) ? Promise.resolve() : new Promise((resolve, reject) => { voice.waits.push({ part, resolve, reject }); takeVoiceOut(); }));
    async function takeVoiceOut() {
      clearTimeout(voiceTimer);
      const mine = voice;
      if (!mine || !v || !v.audio.length) return;
      if (mine.busy) { mine.again = true; return; }
      mine.busy = true;
      mine.again = false;
      const pieces = new Map([...mine.waits.map((w) => w.part), ...[current(), ...sections].filter(Boolean).map(partOf)].map((x) => [x.join(), x]));
      let got = null, problem = null;
      try { got = await api.yamahaOriginal([...pieces.values()], !!mine.first, $("yam-hear-song").checked); mine.tries = 0; } catch (e) { problem = e; mine.tries++; }
      mine.busy = false;
      if (voice !== mine) return;                               // another song is open
      if (got) {
        mine.first = false;
        mine.failed = got.failed;
        for (const key of [...pieces.keys()].slice(0, got.ready)) mine.ready.add(key);
      }
      const over = problem && (mine.tries > 5 || problem.status === 404), waits = mine.waits;
      mine.waits = over ? [] : waits.filter((w) => !mine.ready.has(w.part.join()));
      for (const w of waits) if (mine.ready.has(w.part.join())) w.resolve(); else if (over) w.reject(problem);
      paintVoice(over ? null : got);
      if (mine.again || mine.waits.length || (!over && (!got || (got.ready < got.of && !got.waits)))) voiceTimer = setTimeout(takeVoiceOut, mine.again ? 0 : got ? 700 : 2000);
    }
    function paintVoice(got) {
      const text = !got || got.waits ? "" : got.failed ? "SongToMIDI could not take the voice out completely. You can hear a soft rest of it." : got.ready === got.of ? ""
        : got.getting === null ? "Taking the voice out: " + got.ready + " of " + amount(got.of, "part") + " ready" : "Getting the model of Best quality, one time: " + Math.round(100 * got.getting) + " %";
      setText($("yam-voice"), text);
    }
    /* what: "style" or "song". Of a piece of the style: line, only what still sounds after this bar line; slow, it gets slower from this place (s) */
    function fetchPiece(name, what = hear(), line = null, slow = null) {
      if (what === "song") {
        const part = partOf(find(name)), like = partOf(find(loudAs(name))), loop = repeats(name);
        return Promise.all([withoutVoice(part), withoutVoice(like)]).then(() => fetched([state.song.id, part, like, loop, !!voice.failed, "song"].join("|"), () => api.yamahaSound("song", ...part, loop, like))).then((x) => [["song", x]]);
      }
      const used = v.parts.map((p) => p[0]).filter((p) => playersOf(p).length);
      return Promise.all(used.map(async (p) => [p, await fetchPart(name, p, sounds, line, slow)]));
    }
    /* One instrument of a piece of the style, with these sounds */
    function fetchPart(name, part, chosen, line = null, slow = null) {
      const mine = v.tracks.filter((t) => parts[t.id] === part).map((t) => t.id + "=" + soundOf(t, chosen).id), now = choice();
      // the bars of the other pieces count too: a fill has the instruments of its Main (yamaha._arrange)
      const key = [state.song.id, name, JSON.stringify([sections, parts]), beat, shift, part, mine.join(), line, slow].join("|");
      return fetched(key, () => api.yamahaPiece(Object.assign(now, { chosen: Object.assign({}, chosen) }), name, part, line, slow));
    }
    /* The sound that the user has chosen last: a change while it was on its way gets it again. */
    async function latest(get) {
      for (;;) {
        const before = player.changes, got = await get();
        if (before === player.changes) return got;
      }
    }
    /* A piece that is ready to start. Its buffers can be longer than the piece: the rest is what rings out after its end. */
    function piece(name, buffers, what = hear(), slow = null) {
      const s = find(name), l = lines(), from = timeOf(s.bar), to = timeOf(s.bar + s.bars), song = what === "song";
      // In the style each bar is a whole bar: a short bar of the song plays its beats again. slows: the bar lines of an ending that gets slower (s)
      const slows = !song && v.slows[name], seconds = whole(song ? (buffers.length ? buffers[0][1].duration - LEAD : to - from) : slows ? slows[s.bars] : s.bars * v.meter * beatS());
      const p = { name, song, buffers, seconds, loop: repeats(name), from, scale: (to - from) / seconds, out: [], bars: [], rings: new Map(), inSong: (at) => at,
        again: () => fetchPiece(name, what, null, slow) };
      for (let b = s.bar; b <= s.bar + s.bars; b++) p.bars.push(b === s.bar + s.bars ? seconds : whole(song ? v.beats[l[b]] - from : slows ? slows[b - s.bar] : ((b - s.bar) / s.bars) * seconds));
      return p;
    }
    const SOFT = 0.02;               // s: from one sound to another in the middle of a bar
    /* A piece of the original song has LEAD s of the song before its bar line (minus.part): it comes in there, over the end of the piece before it, and is there
       HIT s before the bar line. So the first beat is complete, and two pieces that follow each other in the song join as in the song. */
    const LEAD = 0.05, HIT = 0.015;
    /* One sound at an exact time of the sound card. skip: s, from this place in the buffer. gain: songGain. lead: s of the buffer before a loop starts */
    function emit(key, buffer, begins, skip, loop = 0, gain = 1, lead = 0) {
      const a = player.audio, source = a.createBufferSource(), fade = a.createGain(), fits = a.createGain(), one = { key, source, fade, fits };
      source.buffer = buffer;
      source.loop = loop > 0;
      source.loopStart = lead;
      source.loopEnd = lead + loop;
      source.connect(fade);
      fits.gain.value = gain;
      fade.connect(fits);
      fits.connect(stem(key).gain);
      source.start(begins, skip);
      player.sounding.add(one);
      source.addEventListener("ended", () => player.sounding.delete(one));
      return one;
    }
    /* Start a piece. skip: s, from this place in the piece */
    function launch(p, when, from = 0) {
      const begins = whole(when), skip = whole(from);
      p.begins = begins;
      p.at = begins - skip;                                     // when its start is (or was)
      const lead = p.song ? LEAD : 0, early = skip ? 0 : whole(Math.max(0, Math.min(lead, begins - player.audio.currentTime - 0.005)));
      p.out = p.buffers.map(([key, buffer]) => emit(key, buffer, begins - early, whole(skip + lead - early), p.loop ? p.seconds : 0, p.song ? songGain(p.name) : 1, lead));
      if (skip || early) fadeIn(p.out, begins - early, early ? Math.max(0.005, early - HIT) : SOFT);
      return p;
    }
    function fadeIn(list, at, long = SOFT) {
      for (const { fade } of list) { fade.gain.setValueAtTime(0, at); fade.gain.linearRampToValueAtTime(1, at + long); }
    }
    function fadeOut(list, at, long) {
      for (const { source, fade } of list) {
        fade.gain.cancelScheduledValues(0);
        fade.gain.setValueAtTime(1, Math.max(0, at - long));
        fade.gain.linearRampToValueAtTime(0, at);
        try { source.stop(at + 0.01); } catch { /* it did not start */ }
      }
    }
    /* `p` is silent at this time */
    function halt(p, at, long = 0.004) {
      if (!p) return;
      fadeOut(p.out, at, long);
      for (const [when, list] of p.rings) if (when > at) { fadeOut(list, player.audio.currentTime + 0.004, 0.004); p.rings.delete(when); }
    }
    /* What rings out after a bar line: a cymbal, or a string that stops. The page plays it one time for each bar line. */
    function ring(p, buffers, skip, at) {
      for (const when of [...p.rings.keys()]) if (when < player.audio.currentTime - 3) p.rings.delete(when);          // they rang out
      if (![...p.rings.keys()].some((x) => Math.abs(x - at) < 0.01)) p.rings.set(at, buffers.filter(([, b]) => b.duration > skip + 0.05).map(([key, b]) => emit(key, b, at, skip)));
    }
    /* The keyboard goes from `p` to another piece at a bar line: `line` bars after the start of `p`. The held notes stop there, and ring out. */
    function leave(p, at, line) {
      if (p.song) { halt(p, at - HIT, LEAD - HIT); return; }
      halt(p, at);
      const cut = (buffers, skip) => {
        ring(p, buffers, skip, at);
        for (const { source, fade } of p.out) {                  // the sound goes on in the ring: no fade
          fade.gain.cancelScheduledValues(0);
          fade.gain.setValueAtTime(1, player.audio.currentTime);
          try { source.stop(at); } catch { /* it did not start */ }
        }
      };
      if (line >= p.bars.length - 1) cut(p.buffers, p.seconds);
      else fetchPiece(p.name, "style", line).then((buffers) => { if (player.sounding.size && player.audio.currentTime < at - 0.01 && player.left === at) cut(buffers, 0); }, () => {});
      player.left = at;
    }

    const NO_SOUND = "SongToMIDI cannot play this piece.";
    async function begin(name) {
      const mine = ++player.asked;
      player.loading = name;
      paintPlay();
      try {
        const buffers = await latest(() => fetchPiece(name));
        if (mine !== player.asked) return;
        const a = context(), at = a.currentTime + 0.04;
        fadeOut(player.sounding, a.currentTime + 0.03, 0.03);
        player.left = 0;
        player.next = null;
        player.queued = "";
        turnOn(launch(piece(name, buffers), at));
      } catch (e) {
        if (mine === player.asked) { stop(); setProblem($("yam-note"), words(e, NO_SOUND)); }
      }
      if (mine === player.asked) player.loading = "";
      paintPlay();
    }
    /* Where `p` is at the time t: { bar, share of this bar, its bar lines before and after as times } */
    function placeIn(p, t) {
      const round = p.loop ? Math.max(0, Math.floor((t - p.at) / p.seconds)) * p.seconds : 0, at = Math.max(0, t - p.at - round);
      const bar = Math.max(0, Math.min(p.bars.length - 2, p.bars.findLastIndex((x) => x <= at + 1e-6)));
      return { bar, share: Math.min(1, (at - p.bars[bar]) / (p.bars[bar + 1] - p.bars[bar])), before: p.at + round + p.bars[bar], after: p.at + round + p.bars[bar + 1] };
    }
    /* Another sound, or an instrument on or off: the piece that plays goes on with it at once, and so does the one that comes next */
    async function renew() {
      const mine = ++player.changes, done = new Set();
      if (player.now && player.now.song) listenTo(player.now);
      try {
        for (let p; (p = [player.now, player.next].find((x) => x && !x.song && !done.has(x)));) {
          const buffers = await p.again();
          if (mine !== player.changes) return;
          if (p === player.now || p === player.next) exchange(p, buffers);
          done.add(p);
        }
      } catch (e) { if (mine === player.changes) setProblem($("yam-note"), words(e, NO_SOUND)); }
    }
    /* `p` goes on with these buffers at the same place. Only the instruments that changed start again. */
    function exchange(p, buffers) {
      const at = whole(Math.max(p.begins, player.audio.currentTime + 0.01)), had = new Map(p.buffers), has = new Map(buffers), skip = at - p.at;
      const other = (key) => had.get(key) !== has.get(key);
      fadeOut(p.out.filter((x) => other(x.key)), at + SOFT, SOFT);
      const more = buffers.filter(([key]) => other(key)).map(([key, buffer]) => emit(key, buffer, at, whole(p.loop ? skip % p.seconds : skip), p.loop ? p.seconds : 0));
      if (skip) fadeIn(more, at);
      p.out = p.out.filter((x) => !other(x.key)).concat(more);
      p.buffers = buffers;
      if (p === player.now && player.left > at + SOFT) fadeOut(more, player.left, 0.004);           // the next piece starts there
    }
    /* ENDING/rit.: the button of the ending that plays, pressed again, makes it slower and slower to its end (owner's manual, page 59). From the
       next beat; as yamaha.slower. */
    const RIT = 0.35;
    async function slowDown() {
      const now = player.now, mine = player.asked, a = player.audio, one = beatS();
      const from = whole(Math.ceil((a.currentTime + 0.2 - now.at) / one) * one), long = now.seconds - from;
      if (now.song || now.slow || long < one) return;
      now.slow = true;
      try {
        const buffers = await latest(() => fetchPiece(now.name, "style", null, from));
        if (mine !== player.asked || player.now !== now) return;
        const p = piece(now.name, buffers, "style", from), later = (at) => at + (at > from ? (RIT * (at - from) ** 2) / long : 0), t = a.currentTime + 0.03;
        Object.assign(p, { slow: true, seconds: whole(later(p.seconds)), bars: p.bars.map((x) => whole(later(x))), inSong: (at) => (at > from ? from + (long / (2 * RIT)) * (Math.sqrt(1 + (4 * RIT * (at - from)) / long) - 1) : at) });
        halt(now, t + SOFT, SOFT);
        player.next = launch(p, t, later(t - now.at));
      } catch (e) { if (mine === player.asked) setProblem($("yam-note"), words(e, NO_SOUND)); }
    }
    /* From the style to the original song, or back: at once, at the same place in the piece. The old sound plays until the new one is here. */
    async function swap() {
      player.songToo = true;
      if (player.loading) { begin(player.loading); return; }
      if (!player.now) return;
      const mine = ++player.asked, name = player.now.name;
      try {
        const buffers = await latest(() => fetchPiece(name));
        if (mine !== player.asked || !player.now) return;
        if (player.now.name !== name) { swap(); return; }                 // it went on to the next piece in the meantime
        const now = player.now, p = piece(name, buffers), t = player.audio.currentTime + 0.01, here = placeIn(now, t), waits = player.queued;
        halt(now, t + SOFT, SOFT);
        halt(player.next, player.audio.currentTime);
        player.next = null;
        player.left = 0;
        turnOn(launch(p, t, p.bars[here.bar] + here.share * (p.bars[here.bar + 1] - p.bars[here.bar])));
        if (waits && waits !== name) queue(waits);
      } catch (e) { if (mine === player.asked) { stop(); setProblem($("yam-note"), words(e, NO_SOUND)); } }
    }
    /* A piece that plays one time has the next one ready behind it. */
    function chain(p) {
      const name = after(p.name), mine = player.asked;
      if (!name) { p.last = true; return; }
      if (!p.loop) latest(() => fetchPiece(name)).then((buffers) => {
        if (player.now !== p || player.next || mine !== player.asked) return;
        const end = p.at + p.seconds;
        player.next = launch(piece(name, buffers), Math.max(end, player.audio.currentTime + 0.02));
        if (p.song && player.audio.currentTime < end - LEAD) halt(p, end - HIT, LEAD - HIT);
      }, (e) => { if (player.now === p) { stop(); setProblem($("yam-note"), words(e, NO_SOUND)); } });
    }
    /* `p` sounds from now on. */
    function turnOn(p) {
      player.now = p;
      if (isMain(p.name)) player.lastMain = p.name;
      if (p.name === player.queued) player.queued = "";
      if (!p.loop) chain(p);
      if (p.song) listenTo(p);
      if (active !== p.name) { active = p.name; renderPlace(); }
      cancelAnimationFrame(player.tick);
      if (!player.clock) player.clock = setInterval(conduct, 250);
      player.tick = requestAnimationFrame(follow);
      paintPlay();
      clearTimeout(player.ahead);
      player.ahead = setTimeout(prepare, 700, p);
    }
    /* While `p` plays: the other buttons are ready before the user wants them, so that no change comes a bar late, and then the other choice of "Play
       here", when the user has used it before: the server needs some seconds for it. */
    async function prepare(p) {
      const more = sections.map((s) => [s.name, p.song ? "song" : "style"]);
      if (p.song || player.songToo) more.push([p.name, p.song ? "style" : "song"]);
      for (const [name, what] of more) if (player.now === p && find(name) && (what === "style" || voice.ready.has(partOf(find(name)).join()))) await fetchPiece(name, what).catch(() => {});
    }
    /* A button pressed while the style plays: it starts at once within the first beat of a bar, else on the next bar line (Reference Manual, page 14).
       A Main gets its fill first with AUTO FILL IN; the Main that plays now, pressed again, always plays its fill. */
    async function queue(name) {
      const mine = ++player.asked, fill = "Fill " + letter(name), from = player.now.name, pressed = player.audio.currentTime;
      const first = isMain(name) && isMain(from) && find(fill) && (autoFill || name === from) ? fill : name;
      player.queued = name;
      paintPlay();
      try {
        const [buffers] = await latest(() => Promise.all([fetchPiece(first), fetchPiece(name)]));
        if (mine !== player.asked || !player.now) return;
        const now = player.now, t = player.audio.currentTime + 0.05, here = placeIn(now, pressed), p = piece(first, buffers), early = pressed - here.before < (here.after - here.before) / v.meter;
        halt(player.next, player.audio.currentTime);
        if (early && t < here.after - 0.1) {
          halt(now, t + SOFT, SOFT);
          player.next = launch(p, t, ((t - here.before) / (here.after - here.before)) * p.bars[1]);
          return;
        }
        const then = placeIn(now, t);
        leave(now, then.after, then.bar + 1);
        player.next = launch(p, then.after);
      } catch (e) {
        if (mine === player.asked) { stop(); setProblem($("yam-note"), words(e, NO_SOUND)); }
      }
    }
    function stop() {
      player.asked++;
      if (player.audio) fadeOut(player.sounding, player.audio.currentTime + 0.15, 0.15);
      player.left = 0;
      player.now = player.next = null;
      player.queued = player.loading = "";
      clearTimeout(player.ahead);
      clearInterval(player.clock);
      player.clock = 0;
      cancelAnimationFrame(player.tick);
      restLater();
      $("yam-line").hidden = $("yam-plot-line").hidden = true;
      player.shown.clear();
      for (const m of $("yam-strips").querySelectorAll(".level-now")) m.style.transform = "scaleX(0)";
      if (v) paintPlay();
    }
    /* The sound card rests when nothing sounds: else it works as long as the window is open. */
    function restLater() {
      clearTimeout(player.rest);
      player.rest = setTimeout(() => {
        if (!player.audio || player.now || player.loading || tried.source || player.audio.state !== "running") return;
        if (player.sounding.size) restLater(); else player.audio.suspend();
      }, 3000);
    }
    const heardNow = () => player.audio.currentTime - (player.audio.outputLatency || player.audio.baseLatency || 0);
    /* What comes next: the next piece sounds from now on, the ending is over, or a Main goes into its next round and its cymbals ring on. A clock
       calls it too, because a window that nobody sees has no frames. -> false: `player.now` is another one now, or none */
    function conduct() {
      const p = player.now;
      if (!p) return false;
      const a = player.audio, t = heardNow();
      if (player.next && t >= player.next.begins) { const n = player.next; player.next = null; turnOn(n); return false; }
      if (p.last && t >= p.at + p.seconds) {                     // the ending is over: the Main before it is chosen again
        player.now = null;
        stop();
        if (!editing) { active = main(player.lastMain || "Main A"); renderPlace(); }
        return false;
      }
      const end = whole(p.at + (Math.floor((a.currentTime - p.at) / p.seconds) + 1) * p.seconds);
      if (p.loop && !p.song && !player.next && end - a.currentTime < (document.hidden ? 1.5 : 0.4)) ring(p, p.buffers, p.seconds, end);
      return true;
    }
    /* Each frame: the place in the song, and how loud each instrument is now */
    function follow() {
      if (!conduct()) return;
      const p = player.now, t = heardNow();
      const at = p.loop ? Math.max(0, t - p.at) % p.seconds : Math.min(p.seconds, Math.max(0, t - p.at)), here = p.from + p.inSong(at) * p.scale;
      const line = $("yam-line");
      line.hidden = false;
      line.style.left = (here / v.seconds) * 100 + "%";
      if (editing && current()) {
        const [from, to] = range(), t0 = timeOf(from), t1 = timeOf(to), inside = $("yam-plot-line");
        inside.hidden = here < t0 || here > t1;
        inside.style.left = ((here - t0) / (t1 - t0)) * 100 + "%";
      }
      showLevels(p, t);
      player.tick = requestAnimationFrame(follow);
    }
    /* The live level of each instrument on its slider: up at once, and down as a meter on a mixer. It is information, so it moves in each motion mode,
       as the place in the song does (owner, 2026-12-29). The original song is one recording: there, each instrument shows what it plays at this place. */
    const FALLS = 1.6;               // of the whole meter in a second
    function showLevels(p, t) {
      const box = new Float32Array(512), wall = performance.now() / 1000, fall = FALLS * Math.min(0.1, wall - (player.shownAt || wall));
      player.shownAt = wall;
      for (const key of new Set(v.tracks.map((x) => parts[x.id]).filter(Boolean))) {
        let sound = box, gain = 1;
        if (!p.song) { if (player.stems.has(key)) player.stems.get(key).meter.getFloatTimeDomainData(box); } else {
          const own = p.plays && p.plays.buffers.find((x) => x[0] === key), here = placeIn(p, t);
          if (own) {
            const [a, b] = p.plays.bars.slice(here.bar), i = Math.floor((a + here.share * (b - a)) * RATE);
            sound = own[1].getChannelData(0).subarray(i, i + 512);
            gain = loudness(key);
          }
        }
        let sum = 0;
        for (const x of sound) sum += x * x;
        const db = 10 * Math.log10((gain * gain * sum) / 512 + 1e-9), now = Math.max(0, Math.min(1, (db + 50) / 42), (player.shown.get(key) || 0) - fall);
        player.shown.set(key, now);
        for (const q of playersOf(key)) {
          const m = $("yam-strips").querySelector('[data-track="' + q.id + '"] .level-now');
          if (m) m.style.transform = "scaleX(" + now.toFixed(3) + ")";
        }
      }
    }
    /* What the instruments play in this piece of the original song, for their levels */
    function listenTo(p) {
      fetchPiece(p.name, "style").then((buffers) => { if (find(p.name)) p.plays = piece(p.name, buffers, "style"); }, () => {});
    }

    /* The lamps (owner's manual, page 61): orange is the section that is chosen or plays, orange and flashing the one that comes next, or a Main
       while its fill plays; blue has content. -> "on", "next" or "" */
    function lampOf(name) {
      const now = player.now ? player.now.name : player.loading || active;
      if (isFill(now)) return name !== "Main " + letter(now) ? "" : player.now || player.loading ? "next" : "on";
      if (player.now && player.queued) return player.queued === name ? "next" : name === now ? "on" : "";
      return name === now ? "on" : !editing && !isMain(now) && name === after(now) ? "next" : "";
    }
    function paintPlay() {
      const b = $("yam-play"), on = !!player.now || !!player.loading;
      if (on) standby = false;
      b.disabled = !hasSound();
      b.toggleAttribute("data-on", on);
      b.setAttribute("aria-label", on ? "Stop" : "Start");
      $("yam-sync").setAttribute("aria-pressed", String(standby));
      $("yam-acmp").setAttribute("aria-pressed", String(band));
      $("yam-autofill").setAttribute("aria-pressed", String(autoFill));
      $("yam-hear").hidden = !v.audio.length;                 // the recording is not on this computer any more
      const plays = player.now ? player.now.name : "";
      for (const [name, tile] of tiles) {
        const lamp = find(name) ? lampOf(name) : "";
        if (find(name)) tile.setAttribute("aria-pressed", String(!!lamp)); else tile.removeAttribute("aria-pressed");
        tile.toggleAttribute("data-plays", plays === name);
        tile.toggleAttribute("data-waits", lamp === "next");
      }
    }
    for (const x of [$("yam-hear-style"), $("yam-hear-song")]) x.addEventListener("change", () => { swap(); takeVoiceOut(); });
    pushable($("yam-play"), () => {
      if (player.now || player.loading) {
        stop();
        if (!editing && (isFill(active) || END.includes(active))) active = main(isFill(active) ? "Main " + letter(active) : player.lastMain || "Main A");
        render();
        return;
      }
      if (active) begin(active);
    });

    // ---- The mixer: one row for each instrument, with a switch, its sound and its level ----------------------------------------
    const ICONS = { vocals: "vocals", drums: "drums", bass: "bass", guitar: "guitar", piano: "keys" };
    function renderMixer() {
      const box = $("yam-strips"), focus = document.activeElement && document.activeElement.id;
      // the instruments of the style first; the voice, which the user sings or plays, comes last
      box.replaceChildren(...v.tracks.filter((t) => t.part).concat(v.tracks.filter((t) => !t.part)).map((t) => {
        const row = el("div", "strip"), on = el("label", "strip-on"), input = el("input"), mark = el("span", "strip-icon"), sw = el("span", "switch");
        row.dataset.track = t.id;
        row.style.setProperty("--c", "var(" + app.toneOf(t.stem) + ")");
        input.type = "checkbox";
        input.id = "yam-on-" + t.id;
        input.setAttribute("role", "switch");
        input.checked = !!parts[t.id];
        input.addEventListener("change", () => switchInstrument(t, input.checked));
        mark.append(icon(ICONS[t.stem] || "other"));
        sw.setAttribute("aria-hidden", "true");
        const text = el("span", "strip-text");
        text.append(el("span", "strip-name", trackName(t.label)), el("span", "strip-where", parts[t.id] ? "" : t.why));
        on.append(input, sw, mark, text);
        row.append(on);
        if (parts[t.id]) row.append(soundButton(t), levelSlider(t));
        return row;
      }));
      paintSliders();
      if (focus && focus.startsWith("yam-") && box.querySelector("#" + focus)) $(focus).focus();
      // Two instruments in one part: say what the keyboard does with them
      const shared = v.parts.map(([id, name]) => [name, v.tracks.filter((t) => parts[t.id] === id).map((t) => trackName(t.label))]).filter((x) => x[1].length > 1);
      setText($("yam-shared"), shared.map(([name, list]) => name + " has " + list.length + " instruments. All play with the sound of " + list[0] + ".").join(" "));
    }
    function soundButton(t) {
      const b = el("button", "select yam-sound", soundOf(t).name);
      b.id = "yam-sound-" + t.id;
      b.type = "button";
      b.setAttribute("aria-haspopup", "dialog");
      b.setAttribute("aria-label", "Sound for " + trackName(t.label) + ": " + soundOf(t).name);
      b.addEventListener("click", () => openPick(t));
      return b;
    }
    /* A slider from 1 to 127. EQUAL is the automatic level of each instrument: there, all of them are equally loud. The mark shows it, and near it the
       slider goes there. The volumes in the file differ, because a piano at volume 100 is softer than a bass at volume 100 (balance.py). */
    const NEAR = 3, EQUAL = 100;
    /* How far the user moved the level of a part from the automatic one (dB), and where its slider is */
    const moved = (part) => { const t = v.tracks.find((x) => parts[x.id] === part); return (t && levels[t.id]) || 0; };
    const levelOf = (part) => Math.max(1, Math.min(127, Math.round(EQUAL * Math.pow(10, moved(part) / 40))));
    /* Where an instrument that is on plays, when it is not in each Main: "Only in Main B, Main D", or "Only in Intro I" */
    function where(part) {
      const at = sections.map((s) => s.name).filter((name) => !isFill(name) && v.loud[name] && part in v.loud[name]), mains = at.filter(isMain);
      if (!at.length) return "Has no notes in this style";
      return sections.every((s) => !isMain(s.name) || at.includes(s.name)) ? "" : "Only in " + (mains.length ? mains : at).map(spoken).join(", ");
    }
    function levelSlider(t) {
      const cell = el("div", "level"), slider = el("input"), id = parts[t.id];
      slider.type = "range";
      slider.id = "yam-level-" + t.id;
      slider.min = 1;
      slider.max = 127;
      slider.dataset.part = id;
      slider.setAttribute("aria-label", "Level of " + trackName(t.label));
      let byKey = false;
      slider.addEventListener("keydown", () => { byKey = true; });
      slider.addEventListener("pointerdown", () => { byKey = false; });
      slider.addEventListener("input", () => {
        const now = slider.valueAsNumber, back = now === EQUAL || (Math.abs(now - EQUAL) < NEAR && !byKey);      // the arrow keys go step by step
        for (const q of v.tracks) if (parts[q.id] === id) { if (back) delete levels[q.id]; else levels[q.id] = 40 * Math.log10(now / EQUAL); }
        paintSliders();
        paintLevels();
      });
      slider.addEventListener("change", () => { setText($("yam-note"), ""); keep(); });
      cell.append(el("i", "level-set"), el("i", "level-now"), el("i", "level-auto"), slider, el("output", "num"));
      return cell;
    }
    $("yam-levels").addEventListener("click", () => {
      levels = {};
      changed();
      $("yam-parts-h").focus();                         // this button goes away
    });
    function paintSliders() {
      $("yam-levels").hidden = !Object.keys(levels).some((id) => parts[id]);
      for (const f of $("yam-strips").querySelectorAll("input[data-part]")) {
        const cell = f.parentElement, now = levelOf(f.dataset.part), place = where(f.dataset.part);
        setText(cell.parentElement.querySelector(".strip-where"), place);
        cell.hidden = place.startsWith("Has");
        f.value = now;
        f.setAttribute("aria-valuetext", now + (now === EQUAL ? ", automatic" : ""));
        setText(cell.querySelector("output"), String(now));
        cell.style.setProperty("--at", (now - 1) / 126);
        cell.style.setProperty("--auto", (EQUAL - 1) / 126);
      }
    }
    const last = {};                 // the part that an instrument had before it was switched off
    function switchInstrument(t, on) {
      setText($("yam-shared"), "");
      if (on) {
        const used = new Set(Object.values(parts)), was = last[t.id] || { part: t.part, shared: v.tracks.some((x) => x !== t && x.part === t.part) };
        const order = [was.part, t.part].concat(t.drums ? v.drumParts.slice().reverse() : PITCHED).filter(Boolean);
        const free = was.part && was.shared ? was.part : order.find((p) => !used.has(p));
        if (!free) {
          renderMixer();
          setText($("yam-shared"), "A style has room for " + (t.drums ? "2 drum tracks" : "6 instruments and the drums") + ". Switch another one off first.");
          return;
        }
        parts[t.id] = free;
      } else {
        last[t.id] = { part: parts[t.id], shared: v.tracks.some((x) => x !== t && parts[x.id] === parts[t.id]) };
        parts[t.id] = "";
      }
      changed();
      paintLevels();
    }

    // ---- The sound of one instrument: the 5 nearest ones, each with an example, then all sounds of the keyboard --------------------
    const pick = $("yam-pick"), MOST = 60;
    let picking = null, picked = null, all = null;                  // the instrument; every sound of the keyboard: {keyboard, notes, drums}
    const tried = { asked: 0, source: null, button: null, loaded: new Map() };
    /* The sound that an instrument has now: {id, name, group, kind} */
    function soundOf(t, chosen = sounds) {
      const id = chosen[t.id];
      return (id && (t.voices.find((x) => x.id === id) || (v.soundNames[id] && { id, name: v.soundNames[id] }))) || t.voices[0];
    }
    function openPick(t) {                              // the style goes on: the user hears each sound in it
      fillPick(t);
      app.openModal(pick, $("yam-pick-h"));
      pick.querySelector(".drawer-body").scrollTop = 0;
    }
    function fillPick(t) {
      picking = t;
      setText($("yam-pick-h"), "Sound for " + trackName(t.label));
      setText($("yam-pick-note"), "");
      $("yam-near").replaceChildren(songRow(t), ...t.voices.map((x) => pickRow(t, x)));
      const place = $("yam-part");
      place.replaceChildren(...v.parts.filter((p) => v.drumParts.includes(p[0]) === t.drums).map((p) => new Option(p[1], p[0])));
      place.value = parts[t.id];
      $("yam-all-part").hidden = true;
      nearAhead(t);
      showAll(t).catch((e) => setProblem($("yam-pick-note"), words(e)));
    }
    /* While the style plays, the nearest sounds are ready before the user clicks one; another one, when the mouse is on it. */
    const ahead = (t, id) => (player.now && !player.now.song && parts[t.id] ? fetchPart(player.now.name, parts[t.id], Object.assign({}, sounds, { [t.id]: id })).catch(() => {}) : null);
    async function nearAhead(t) {
      for (const x of t.voices) if (picking === t) await ahead(t, x.id);
    }
    function closePick() {
      hush();
      app.closeModal(pick);
      picked = picking;
      picking = null;
    }
    pick.addEventListener("close", () => {            // the row is new when the sound changed: the browser cannot find the old button
      const back = picked && $("yam-sound-" + picked.id);
      if (back) back.focus({ preventScroll: true });
    });
    function example(t, kind, what) {
      const b = listenButton(what);
      b.addEventListener("click", () => listen(b, t, kind));
      return b;
    }
    function songRow(t) {
      const row = el("div", "pick");
      row.append(el("span", "pick-song", "Your song"));
      if (v.audio.includes(t.stem)) row.append(example(t, "", "your song"));
      return row;
    }
    function pickRow(t, x, grouped) {                   // grouped: say also in which group of the keyboard the sound is
      const row = el("div", "pick"), label = el("label", "opt"), input = el("input"), text = el("span", "pick-text");
      input.type = "radio";
      input.name = "yam-pick";
      input.value = x.id;
      input.checked = soundOf(t).id === x.id;
      const what = v.words[x.kind];                    // what the name means: "clean guitar with chorus"
      const group = (grouped ? [x.group, what && !x.group.toLowerCase().includes(what) ? what : ""] : [what || x.group]).filter(Boolean).join(": ");
      text.append(el("span", "pick-name", x.name), el("span", "pick-group", group.charAt(0).toUpperCase() + group.slice(1)));
      label.append(input, text);
      input.addEventListener("change", () => {
        sounds[t.id] = x.id;
        v.soundNames = Object.assign({}, v.soundNames, { [x.id]: x.name });
        changed();
      });
      label.addEventListener("pointerenter", () => ahead(t, x.id));
      row.append(label);
      if (x.kind) row.append(example(t, x.kind, x.name));
      return row;
    }
    async function showAll(t) {
      if (!all || all.keyboard !== v.keyboard) all = Object.assign({ keyboard: v.keyboard }, await api.yamahaSounds());
      if (picking !== t) return;
      const groups = all[t.drums ? "drums" : "notes"], count = groups.reduce((a, g) => a + g[1].length, 0), choose = $("yam-all-group");
      setText($("yam-all-h"), "All " + count.toLocaleString("en-US") + (t.drums ? " drum kits" : " sounds") + (v.keyboard ? " of the " + v.keyboard : ""));
      choose.replaceChildren(...groups.map((g, i) => new Option(g[0], i)));
      choose.closest("label").hidden = groups.length < 2;
      const now = soundOf(t).id;
      choose.value = Math.max(0, groups.findIndex((g) => g[1].some((x) => x[0] === now)));       // the group of the sound that it has now
      $("yam-all-q").value = "";
      $("yam-all-part").hidden = false;
      listAll();
    }
    function listAll() {
      const t = picking;
      if (!t || !all) return;
      const groups = all[t.drums ? "drums" : "notes"], asked = $("yam-all-q").value.trim().toLowerCase().split(/\s+/).filter(Boolean);
      const hits = [];
      groups.forEach(([group, rows], i) => {
        if (asked.length || i === Number($("yam-all-group").value)) for (const [id, name, kind] of rows) {
          const text = (name + " " + group).toLowerCase();
          if (asked.every((x) => text.includes(x))) hits.push({ id, name, kind, group });
        }
      });
      const near = new Set(t.voices.map((x) => x.id)), shown = asked.length ? hits.slice(0, MOST) : hits;
      $("yam-all").replaceChildren(...shown.map((x) => {
        const row = pickRow(t, x, asked.length > 0);
        if (near.has(x.id)) row.querySelector("input").checked = false;        // it is in the first list already
        return row;
      }));
      const now = pick.querySelector('#yam-near input[value="' + soundOf(t).id + '"]');
      if (now) now.checked = true;
      setText($("yam-all-more"), hits.length > shown.length ? "The first " + MOST + " of " + hits.length + " sounds. Type more of the name." : hits.length ? "" : "No sound has this name.");
    }
    $("yam-all-q").addEventListener("input", listAll);
    $("yam-all-group").addEventListener("change", () => { $("yam-all-q").value = ""; listAll(); });
    $("yam-part").addEventListener("change", (e) => { parts[picking.id] = e.target.value; changed(); });
    app.closesWith(pick, $("yam-pick-close"), closePick);

    async function listen(b, t, kind) {
      const same = tried.button === b;
      hush();
      if (same) return;
      const mine = tried.asked, key = [state.song.id, t.id, kind].join("|");
      tried.button = b;
      paintListen(b, "loading");
      setText($("yam-pick-note"), "");
      try {
        const a = context();
        if (!tried.loaded.has(key)) {
          tried.loaded.set(key, api.yamahaExample(t.id, kind).then((x) => a.decodeAudioData(x)));
          tried.loaded.get(key).catch(() => tried.loaded.delete(key));
          if (tried.loaded.size > 24) tried.loaded.delete(tried.loaded.keys().next().value);
        }
        const buffer = await tried.loaded.get(key);
        if (mine !== tried.asked) return;
        player.out.gain.setTargetAtTime(0, a.currentTime, 0.02);
        const source = tried.source = a.createBufferSource();
        source.buffer = buffer;
        source.connect(a.destination);
        source.addEventListener("ended", () => { if (tried.source === source) hush(); });
        source.start();
        paintListen(b, "playing");
      } catch (e) {
        if (mine === tried.asked) { hush(); setProblem($("yam-pick-note"), words(e, "SongToMIDI cannot play this example.")); }
      }
    }
    function hush() {
      tried.asked++;
      if (tried.source) { const s = tried.source; tried.source = null; try { s.stop(); } catch { /* it has ended */ } player.out.gain.setTargetAtTime(1, player.audio.currentTime, 0.02); }
      if (tried.button) paintListen(tried.button, "");
      tried.button = null;
      if (player.audio && !player.now) restLater();
    }

    /* Where each part plays now, and how loud the sections are */
    let loudBusy = Promise.resolve();
    const askLoud = () => (loudBusy = loudBusy.then(getLoud));     // one after the other
    async function getLoud() {
      const style = v;
      if (!style) return;                            // the window shows another song now
      try { Object.assign(style, await api.yamahaLoud(choice())); }
      catch (e) { setProblem($("yam-note"), words(e)); }
      if (v !== style) return;
      paintSliders();
      paintLevels();
    }

    // ---- Key, first beat, keyboard ----------------------------------------------------------------------------------------------------
    function renderChoices() {
      const key = $("yam-key");
      key.replaceChildren(...v.keys.map((k) => new Option(k.name + (k.shift ? (k.easy ? " (white keys)" : "") : " (song)"), k.shift)));
      key.value = shift;
      const first = $("yam-beat");
      first.replaceChildren(...Array.from({ length: v.meter }, (_, i) => new Option(i ? amount(i, "beat") + " later" : "As found", i)));
      first.value = beat;
    }
    $("yam-key").addEventListener("change", (e) => { shift = Number(e.target.value); changed(); });
    $("yam-beat").addEventListener("change", (e) => {
      stop();
      beat = Number(e.target.value);
      for (const s of sections) { s.bar = Math.min(s.bar, bars() - 1); s.bars = Math.min(s.bars, bars() - s.bar); }
      changed();
    });
    let keyboardAsked = 0;
    async function keyboardChanged() {              // also from Settings: the sounds of the other keyboard
      const mine = ++keyboardAsked, song = state.song;
      try {
        await load();                                                 // the first choice of a keyboard: the page did not need the style yet
        const got = await api.yamaha();
        if (mine !== keyboardAsked || state.song !== song) return;    // another keyboard or another song was chosen after this one
        if (got.keyboard !== v.keyboard) { soundsOf[v.keyboard] = sounds; sounds = soundsOf[got.keyboard] || {}; }
        for (const k of ["keyboard", "tracks", "loud"]) v[k] = got[k];
        Object.assign(v.soundNames, got.soundNames);
        if (state.styleOpen) repaint();
        if (picking) { hush(); fillPick(v.tracks.find((t) => t.id === picking.id)); }              // the list is open: now with the sounds of this keyboard
        if (state.view === "yamaha" && state.plugged && state.plugged.keyboard === v.keyboard) setText($("yam-note"), "The sounds are now the ones of the " + state.plugged.model + ".");
      } catch (e) { setProblem($(state.view === "done" ? "save-note" : "yam-note"), words(e)); }
    }

    /* The window shows another song, or a new conversion starts: this style belongs to the song before it */
    function forget() {
      stop();
      clearTimeout(keepTimer);
      v = null;
      player.loaded.clear();
    }
    const here = () => !!v && !!state.run && v.song === state.song;
    return { stop, draw, open, forget, keyboardChanged, choices: () => (here() && state.styleOpen ? choice() : null), ready: here };
  }

  return { start };
})();
