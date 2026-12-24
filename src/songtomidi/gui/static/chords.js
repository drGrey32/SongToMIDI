/* The chord sheet: loads the chords from the SongToMIDI window's server, draws the bars, and opens the print dialog. */
"use strict";

(async function () {
  const token = new URLSearchParams(location.search).get("t") || "";
  const $ = (id) => document.getElementById(id), status = $("status"), button = $("print");
  const make = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; };
  // the names on the buttons of the keyboard style page: "A", "Intro", "Ending"
  const face = (section) => section.replace(/^Main /, "").replace(/ 1$/, "");
  const pretty = (name) => name.replace(/([A-G])#/g, "$1♯").replace(/([A-G])b/g, "$1♭");
  let sheet;
  try {
    const res = await fetch("/api/chord-sheet", { headers: { "X-SongToMIDI": token } });
    sheet = await res.json();
    if (res.status === 403) throw new Error("Open this page with the Print chords button in the SongToMIDI window.");
    if (!res.ok) throw new Error(sheet.message || "The chords are not available.");
  } catch (e) {
    status.textContent = (e && e.message) || "SongToMIDI is not running. Start it, make the MIDI file again, then print.";
    return;
  }
  document.title = (sheet.title ? sheet.title + " – " : "") + "Chords";
  $("title").textContent = sheet.title || "";
  $("artist").textContent = sheet.artist || "";
  $("facts").textContent = [sheet.key, sheet.time + " time", sheet.tempo + " BPM"].join(", ");
  for (const phrase of sheet.phrases) {
    const box = make("section", "phrase"), head = make("h2", null, face(phrase.section || "") || "Bars " + phrase.bar + "–" + (phrase.bar + phrase.bars.length - 1));
    const grid = make("ol", "bars");
    grid.start = phrase.bar;
    phrase.bars.forEach((bar, i) => {
      const cell = make("li", "bar-cell"), beats = make("span", "beats");
      cell.append(make("span", "bar-n", String(phrase.bar + i)), beats);
      beats.style.gridTemplateColumns = "repeat(" + bar.length + ", minmax(0, 1fr))";
      bar.forEach((name) => beats.append(make("span", name ? "chord" : "beat", name ? pretty(name) : "/")));
      grid.append(cell);
    });
    box.append(head, grid);
    $("chords").append(box);
  }
  if (document.fonts && document.fonts.ready) await document.fonts.ready;
  status.textContent = "The chords are ready.";
  button.disabled = false;
  button.addEventListener("click", () => window.print());
  setTimeout(() => window.print(), 300);
})();
