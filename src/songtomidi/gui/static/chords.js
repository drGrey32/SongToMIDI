/* The chord sheet in the web browser: the bars of each part of the song, with a chord or a stroke on each beat. */
"use strict";

window.SongToMIDIPrintPage({
  from: "/api/chord-sheet", button: "Print chords", ready: "The chords are ready.", name: "Chords",
  draw(sheet) {
    const make = (tag, cls, text) => { const e = document.createElement(tag); e.className = cls; e.textContent = text; return e; };
    // the names on the buttons of the keyboard style page: "A", "Intro", "Ending"
    const face = (section) => section.replace(/^Main /, "").replace(/ 1$/, "");
    document.getElementById("facts").textContent = [sheet.key, sheet.time + " time", sheet.tempo + " BPM"].join(", ");
    document.getElementById("hold").textContent = sheet.follow ? "" : "Hold any chord with your left hand. The style plays these chords.";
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
      if (phrase.hold) box.append(make("p", "hold", "Hold " + phrase.hold + ". The style changes the chords."));
      box.append(grid);
      document.getElementById("chords").append(box);
    }
  },
});
