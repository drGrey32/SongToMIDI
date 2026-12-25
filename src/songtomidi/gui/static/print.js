/* The score sheet in the web browser: draws all of it for paper. */
"use strict";

window.SongToMIDIPrintPage({
  from: "/api/score", button: "Print score", ready: "The score sheet is ready.", name: "Score sheet",
  draw(view) {
    const systems = document.getElementById("systems");
    systems.setAttribute("aria-label", "Score sheet: " + window.SongToMIDIScore.describe(view));
    window.SongToMIDIScore.render(systems, view, true);
  },
});
