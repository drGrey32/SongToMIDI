/* The chords in the web browser: the bars of each part of the song, with a chord or a stroke on each beat. Or the lyrics with the chords above
   the words (?what=lyrics). */
"use strict";

const facts = (sheet) => { document.getElementById("facts").textContent = [sheet.key, sheet.time + " time", sheet.tempo + " BPM"].join(", "); };
window.SongToMIDIPrintPage(new URLSearchParams(location.search).get("what") === "lyrics" ? {
  from: "/api/lyrics-sheet", button: "Print lyrics", name: "Lyrics with chords",
  draw(sheet) {
    facts(sheet);
    document.getElementById("print").textContent = "Print lyrics";
    document.getElementById("chords").className = "lyrics";
    window.SongToMIDILyrics(document.getElementById("chords"), sheet);
  },
} : {
  from: "/api/chord-sheet", button: "Print chords", name: "Chords",
  draw(sheet) {
    facts(sheet);
    const make = (tag, cls, text) => { const e = document.createElement(tag); e.className = cls; e.textContent = text; return e; };
    // the names on the buttons of the keyboard style page: "A", "Intro", "Ending"
    const face = (section) => section.replace(/^Main /, "").replace(/ 1$/, "");
    for (const phrase of sheet.phrases) {
      const box = make("section", "phrase", ""), grid = make("ol", "bars", "");
      grid.start = phrase.bar;
      phrase.bars.forEach((bar, i) => {
        const cell = make("li", "bar-cell", ""), beats = make("span", "beats", "");
        beats.style.gridTemplateColumns = "repeat(" + bar.length + ", minmax(0, 1fr))";
        beats.append(...bar.map((name) => make("span", name ? "chord" : "beat", name || "/")));
        cell.append(make("span", "bar-n", String(phrase.bar + i)), beats);
        grid.append(cell);
      });
      box.append(make("h2", "", face(phrase.section) || "Bars " + phrase.bar + "–" + (phrase.bar + phrase.bars.length - 1)));
      if (phrase.hold) box.append(make("p", "hold", "Hold " + phrase.hold + "."));
      box.append(grid);
      document.getElementById("chords").append(box);
    }
  },
});
