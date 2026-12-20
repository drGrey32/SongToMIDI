/* SongToMIDI score sheet: draws the score that score.py wrote (score.to_view) with VexFlow 4.
   One SVG per system (line of music), drawn when it comes near the screen, or all at once before printing.
   The notation decisions (bars, rests, ties, accidentals, triplets, clefs) are made in score.py; this file only
   places them on the page: systems, brackets, part names, measure numbers, beams. */
"use strict";

(function () {
  const KEYS = { "-7": "Cb", "-6": "Gb", "-5": "Db", "-4": "Ab", "-3": "Eb", "-2": "Bb", "-1": "F", 0: "C", 1: "G",
    2: "D", 3: "A", 4: "E", 5: "B", 6: "F#", 7: "C#" };
  const LETTER = { c: 0, d: 1, e: 2, f: 3, g: 4, a: 5, b: 6 };
  const SPACE = 10;                       // VexFlow staff space in px
  const NAME_FONT = "Atkinson Hyperlegible Next, Arial, sans-serif";

  // Staff line of a key: 0 = bottom line, 4 = top line (half steps are spaces).
  function lineOf(key, clef) {
    const [letter, octave] = key.split("/");
    const d = Number(octave) * 7 + LETTER[letter];
    const bottom = clef === "bass" ? 2 * 7 + 4 : 4 * 7 + 2;     // G2 or E4
    return (d - bottom) / 2;
  }

  function staffList(view) {
    const out = [];
    view.parts.forEach((part, pi) => part.staves.forEach((st, si) => out.push({ part, pi, si, count: part.staves.length, ...st })));
    return out;
  }

  // Width a bar needs, from the number of different note starts in it (all staves).
  function barWidth(view, staves, b) {
    const starts = new Set();
    let acc = 0, dots = 0, whole = true;
    for (const st of staves) {
      for (const v of st.voices) {
        const bar = v[b];
        if (!bar) continue;
        let a = 0;
        for (const e of bar) {
          if (!e.bar) whole = false;
          starts.add(e.s);
          if (e.a) a += e.a.filter(Boolean).length;
          if (e.dots) dots++;
        }
        acc = Math.max(acc, a);
      }
    }
    if (whole) return 70;
    return Math.max(72, 20 + starts.size * 21 + acc * 8 + dots * 2);
  }

  function extent(staff, bars) {
    let hi = 4, lo = 0;
    for (const v of staff.voices) {
      for (const b of bars) {
        for (const e of v[b] || []) {
          if (!e.k) continue;
          for (const k of e.k) {
            const l = lineOf(k, staff.clef === "percussion" ? "treble" : staff.clef);
            hi = Math.max(hi, l); lo = Math.min(lo, l);
          }
        }
      }
    }
    // stems and beams reach 3.5 spaces past the note heads
    return { above: Math.max(0, hi - 4) * SPACE + 3.5 * SPACE, below: Math.max(0, -lo) * SPACE + 3.5 * SPACE };
  }

  function layout(view, width) {
    const staves = staffList(view);
    const nameW = Math.min(110, 16 + 7.5 * Math.max(...view.parts.map((p) => p.name.length)));
    const abbrW = Math.min(60, 16 + 7.5 * Math.max(...view.parts.map((p) => p.abbr.length)));
    const keyW = Math.abs(view.key.fifths) * 10;
    const systems = [];
    let b = 0;
    while (b < view.bars) {
      const first = systems.length === 0;
      const indent = first ? nameW : abbrW;
      const head = 40 + keyW + (first ? 30 : 0);
      const avail = width - indent - 2;
      const bars = [], widths = [];
      let used = head;
      while (b < view.bars) {
        const w = barWidth(view, staves, b);
        if (bars.length && used + w > avail) break;
        bars.push(b); widths.push(w); used += w; b++;
      }
      const last = b >= view.bars;
      const fill = last && used < avail * 0.6 ? 1 : (avail - head) / (used - head);
      const scaled = widths.map((w) => w * fill);
      scaled[0] += head;
      systems.push({ bars, widths: scaled, indent, first, last });
    }
    // vertical places of the staves in each system
    for (const sys of systems) {
      let y = 0;
      sys.staffY = [];
      let prevBelow = 0;
      staves.forEach((st, i) => {
        const ex = extent(st, sys.bars);
        const sameGrand = i > 0 && staves[i - 1].part === st.part;
        const gap = sameGrand ? 26 : 30;
        y += i === 0 ? Math.max(ex.above, sys.first ? 50 : 30) : Math.max(gap, prevBelow + ex.above - 10);
        sys.staffY.push(y);
        y += 4 * SPACE;
        prevBelow = ex.below;
      });
      sys.height = Math.ceil(y + Math.max(prevBelow, 20) + 8);
    }
    return { staves, systems };
  }

  function makeNote(VF, e, staff, voiceIndex, voiceCount) {
    const drums = staff.clef === "percussion";
    const clef = drums ? "percussion" : staff.clef;
    let note;
    if (e.r) {
      let key = staff.clef === "bass" ? "d/3" : "b/4";
      if (voiceCount > 1) key = voiceIndex === 0 ? "e/5" : "e/4";
      note = new VF.StaveNote({ keys: [key], duration: e.d + "r", dots: e.dots || 0, clef, align_center: !!e.bar });
    } else {
      const keys = drums ? e.k.map((k, i) => (e.h[i] === "x" ? k + "/x2" : k)) : e.k;
      const opts = { keys, duration: e.d, dots: e.dots || 0, clef };
      if (drums) opts.stem_direction = voiceIndex === 0 ? 1 : -1;
      else opts.auto_stem = true;
      note = new VF.StaveNote(opts);
      if (e.a) e.a.forEach((a, i) => { if (a) note.addModifier(new VF.Accidental(a), i); });
      if (e.open) note.addModifier(new VF.Annotation("o").setVerticalJustification(VF.Annotation.VerticalJustify.TOP), 0);
    }
    if (e.dots) VF.Dot.buildAndAttach([note], { all: true });
    note.__ev = e;
    return note;
  }

  function drawSystem(VF, holder, view, lay, si, ink) {
    const sys = lay.systems[si];
    const width = holder.clientWidth || 800;
    holder.replaceChildren();
    const renderer = new VF.Renderer(holder, VF.Renderer.Backends.SVG);
    renderer.resize(width, sys.height);
    const ctx = renderer.getContext();
    ctx.setFillStyle(ink); ctx.setStrokeStyle(ink);
    const svg = holder.querySelector("svg");
    svg.setAttribute("aria-hidden", "true");
    svg.style.color = "inherit";

    const { staves } = lay;
    const timeSpec = view.time[0] + "/" + view.time[1];
    const keySpec = KEYS[String(view.key.fifths)] || "C";
    const pending = staves.map(() => []);           // notes waiting to be tied to a note in the next bar, per voice
    const firstStaves = [], lastStaves = [];
    let x = sys.indent;
    sys.bars.forEach((b, bi) => {
      const w = sys.widths[bi];
      const bar = staves.map((st, i) => {
        const s = new VF.Stave(x, sys.staffY[i], w, { space_above_staff_ln: 0, space_below_staff_ln: 0, fill_style: ink });
        s.setDefaultLedgerLineStyle({ strokeStyle: ink, lineWidth: 1.3 });
        if (bi === 0) {
          s.addClef(st.clef, "default", st.octave === -1 ? "8vb" : undefined);
          if (st.clef !== "percussion") s.addKeySignature(keySpec);
          if (sys.first) s.addTimeSignature(timeSpec);
          if (sys.first && i === 0) s.setTempo({ duration: view.beat === "q." ? "q" : "q", dots: view.beat === "q." ? 1 : 0, bpm: view.tempo }, -6);
        }
        if (sys.last && bi === sys.bars.length - 1) s.setEndBarType(VF.Barline.type.END);
        return s;
      });
      VF.Stave.formatBegModifiers(bar);
      bar.forEach((s) => s.setContext(ctx).draw());
      if (bi === 0) { firstStaves.push(...bar); }
      if (bi === sys.bars.length - 1) lastStaves.push(...bar);

      // notes, voices, tuplets, beams
      const allVoices = [], drawList = [];
      staves.forEach((st, i) => {
        const present = st.voices.map((v) => v[b]).filter((x) => x);
        const vf = [];
        st.voices.forEach((v, vi) => {
          const events = v[b];
          if (!events) return;
          const notes = events.map((e) => makeNote(VF, e, st, vi, present.length));
          const tuplets = [];
          let group = [];
          const flush = () => { if (group.length) tuplets.push(new VF.Tuplet(group, { num_notes: 3, notes_occupied: 2, ratioed: false, bracketed: group.some((n) => n.__ev.r) || !group.every((n) => n.__ev.d === "8") })); group = []; };
          notes.forEach((n) => {
            const t = n.__ev.tup;
            if (t === undefined) { flush(); return; }
            if (group.length && group[0].__ev.tup !== t) flush();
            group.push(n);
          });
          flush();
          const groups = view.tpb === 18 ? [new VF.Fraction(3, 8)] : [new VF.Fraction(1, 4)];
          const beamOpts = { groups, beam_rests: false };
          if (st.clef === "percussion") { beamOpts.maintain_stem_directions = true; beamOpts.stem_direction = vi === 0 ? 1 : -1; }
          const beams = VF.Beam.generateBeams(notes, beamOpts);
          const voice = new VF.Voice({ num_beats: view.time[0], beat_value: view.time[1] }).setMode(VF.Voice.Mode.SOFT);
          voice.addTickables(notes);
          vf.push(voice);
          drawList.push({ voice, beams, tuplets, stave: bar[i], notes, staffIndex: i, vi });
        });
        if (vf.length) allVoices.push(vf);
      });
      const fmt = new VF.Formatter();
      allVoices.forEach((vs) => fmt.joinVoices(vs));
      const flat = allVoices.flat();
      const startX = Math.max(...bar.map((s) => s.getNoteStartX()));
      bar.forEach((s) => s.setNoteStartX(startX));
      if (flat.length) fmt.format(flat, Math.max(20, bar[0].getNoteEndX() - startX - 12));
      for (const d of drawList) {
        d.voice.draw(ctx, d.stave);
        d.beams.forEach((bm) => bm.setContext(ctx).draw());
        d.tuplets.forEach((t) => t.setContext(ctx).draw());
        // ties
        const waiting = pending[d.staffIndex];
        d.notes.forEach((n) => {
          const e = n.__ev;
          const from = waiting[d.vi];
          if (e.c) {
            const idx = e.k.map((_, j) => j);
            if (from) new VF.StaveTie({ first_note: from, last_note: n, first_indices: idx, last_indices: idx }).setContext(ctx).draw();
            else new VF.StaveTie({ first_note: null, last_note: n, first_indices: idx, last_indices: idx }).setContext(ctx).draw();
          }
          waiting[d.vi] = e.t ? n : null;
        });
      }
      // a voice with no bar here ends any tie that was waiting
      staves.forEach((st, i) => st.voices.forEach((v, vi) => { if (!v[b]) pending[i][vi] = null; }));
      // bar lines through the two staves of a piano part
      staves.forEach((st, i) => {
        if (st.si === 0 && st.count > 1) {
          const c = new VF.StaveConnector(bar[i], bar[i + st.count - 1]).setType(VF.StaveConnector.type.SINGLE_RIGHT);
          if (sys.last && bi === sys.bars.length - 1) c.setType(VF.StaveConnector.type.BOLD_DOUBLE_RIGHT);
          c.setContext(ctx).draw();
        }
      });
      x += w;
    });
    // ties that go on into the next system
    pending.forEach((voices) => voices.forEach((n) => {
      if (n) new VF.StaveTie({ first_note: n, last_note: null, first_indices: n.__ev.k.map((_, j) => j), last_indices: n.__ev.k.map((_, j) => j) }).setContext(ctx).draw();
    }));

    // left side: one line through the system, a bracket around it, a brace for each piano part, the part names
    if (staves.length > 1) {
      new VF.StaveConnector(firstStaves[0], firstStaves[firstStaves.length - 1]).setType(VF.StaveConnector.type.SINGLE_LEFT).setContext(ctx).draw();
      new VF.StaveConnector(firstStaves[0], firstStaves[firstStaves.length - 1]).setType(VF.StaveConnector.type.BRACKET).setContext(ctx).draw();
    }
    ctx.save();
    if (!sys.first) {                                // the number of the first bar of the line, above it
      ctx.setFont(NAME_FONT, 12, "normal");
      ctx.fillText(String(sys.bars[0] + 1), sys.indent + 2, firstStaves[0].getYForLine(0) - 14);
    }
    ctx.setFont(NAME_FONT, 13, "normal");
    staves.forEach((st, i) => {
      if (st.si !== 0) return;
      const top = firstStaves[i], bottom = firstStaves[i + st.count - 1];
      if (st.count > 1) new VF.StaveConnector(top, bottom).setType(VF.StaveConnector.type.BRACE).setContext(ctx).draw();
      const label = sys.first ? st.part.name : st.part.abbr;
      const mid = (top.getYForLine(0) + bottom.getYForLine(4)) / 2 + 4;
      const tw = ctx.measureText(label).width;
      const right = sys.indent - (st.count > 1 ? 30 : staves.length > 1 ? 14 : 6);
      ctx.fillText(label, Math.max(2, right - tw), mid);
    });
    ctx.restore();
  }

  function render(container, view, opts) {
    const VF = window.Vex && window.Vex.Flow;
    opts = opts || {};
    container.replaceChildren();
    if (!VF) { container.textContent = "The score sheet cannot be shown: the notation part of SongToMIDI did not load."; return { drawAll() {} }; }
    const width = opts.width || container.clientWidth || 800;
    const lay = layout(view, width);
    const ink = opts.ink || "currentColor";
    const holders = lay.systems.map((sys, i) => {
      const h = document.createElement("div");
      h.className = "score-system";
      h.style.height = sys.height + "px";
      h.dataset.i = String(i);
      container.appendChild(h);
      return h;
    });
    const drawn = new Set();
    const draw = (i) => {
      if (drawn.has(i)) return;
      drawn.add(i);
      try { drawSystem(VF, holders[i], view, lay, i, ink); }
      catch (err) { holders[i].textContent = "This line of the score could not be drawn."; console.error(err); }
    };
    let io = null;
    if ("IntersectionObserver" in window && !opts.all) {
      io = new IntersectionObserver((entries) => {
        for (const e of entries) if (e.isIntersecting) { draw(Number(e.target.dataset.i)); io.unobserve(e.target); }
      }, { rootMargin: "600px 0px" });
      holders.forEach((h) => io.observe(h));
    } else holders.forEach((_, i) => draw(i));
    // the lines further down are drawn in the background, one at a time, so scrolling never shows an empty line
    let next = 0, timer = 0;
    const background = () => {
      while (next < holders.length && drawn.has(next)) next++;
      if (next >= holders.length) return;
      draw(next);
      timer = setTimeout(background, 30);
    };
    if (io) timer = setTimeout(background, 200);
    return {
      systems: holders.length,
      drawAll() { holders.forEach((_, i) => draw(i)); if (io) io.disconnect(); clearTimeout(timer); },
      destroy() { if (io) io.disconnect(); clearTimeout(timer); },
    };
  }

  function describe(view) {
    const t = view.time[0] + "/" + view.time[1];
    const beat = view.beat === "q." ? "dotted quarter" : "quarter";
    return view.key.name + ", " + t + " time, " + view.tempo + " " + beat + " notes a minute, " + view.bars + " bars";
  }

  window.SongToMIDIScore = { render, describe };
})();
