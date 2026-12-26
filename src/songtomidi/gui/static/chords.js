/* The lyrics with the chords above the words, in the web browser. */
"use strict";

window.SongToMIDIPrintPage({
  from: "/api/lyrics-sheet", button: "Print chords", name: "Lyrics with chords",
  draw(sheet) {
    document.getElementById("facts").textContent = [sheet.key, sheet.time + " time", sheet.tempo + " BPM"].join(", ");
    window.SongToMIDILyrics(document.getElementById("chords"), sheet);
  },
});
