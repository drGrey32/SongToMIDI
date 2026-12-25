/* What the two print pages (print.html, chords.html) do in the same way: they get their data from the SongToMIDI window's
   server, say when they are ready, and open the print dialog. */
"use strict";

window.SongToMIDIPrintPage = async function ({ from, button, ready, name, draw }) {
  const $ = (id) => document.getElementById(id);
  let res, data;
  try {
    res = await fetch(from, { headers: { "X-SongToMIDI": new URLSearchParams(location.search).get("t") || "" } });
    data = await res.json();
  } catch {
    $("status").textContent = "SongToMIDI is not running. Start it, open the song from History, then print.";
    return;
  }
  if (!res.ok) {
    $("status").textContent = res.status === 403 ? "Open this page with the " + button + " button in the SongToMIDI window." : [data.message, data.hint].filter(Boolean).join(" ");
    return;
  }
  document.title = (data.title ? data.title + " – " : "") + name;
  $("title").textContent = data.title;
  $("artist").textContent = data.artist;
  await document.fonts.ready;
  draw(data);
  $("status").textContent = ready;
  $("print").disabled = false;
  $("print").addEventListener("click", () => window.print());
  setTimeout(() => window.print(), 300);
};
