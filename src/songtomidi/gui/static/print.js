/* Loads the score sheet from the SongToMIDI window's server, draws all of it, and opens the print dialog. */
"use strict";

(async function () {
  const token = new URLSearchParams(location.search).get("t") || "";
  const status = document.getElementById("status"), button = document.getElementById("print");
  let view;
  try {
    const res = await fetch("/api/score", { headers: { "X-SongToMIDI": token } });
    view = await res.json();
    if (res.status === 403) throw new Error("Open this page with the Print score button in the SongToMIDI window.");
    if (!res.ok) throw new Error(view.message || "The score sheet is not available.");
  } catch (e) {
    status.textContent = (e && e.message) || "SongToMIDI is not running. Start it, make the MIDI file again, then print.";
    return;
  }
  document.title = (view.title ? view.title + " – " : "") + "Score sheet";
  document.getElementById("title").textContent = view.title || "";
  document.getElementById("artist").textContent = view.artist || "";
  const systems = document.getElementById("systems");
  systems.setAttribute("aria-label", "Score sheet: " + window.SongToMIDIScore.describe(view));
  if (document.fonts && document.fonts.ready) await document.fonts.ready;
  window.SongToMIDIScore.render(systems, view, { all: true, width: 670, ink: "currentColor" });
  status.textContent = "The score sheet is ready.";
  button.disabled = false;
  button.addEventListener("click", () => window.print());
  setTimeout(() => window.print(), 300);
})();
