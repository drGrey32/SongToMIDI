/* The lyrics with the chords above the words (songtomidi/lyrics.py, `sheet`): for the window and for the print page. */
"use strict";

window.SongToMIDILyrics = function (box, sheet) {
  const make = (tag, cls, text) => { const e = document.createElement(tag); e.className = cls; if (text) e.textContent = text; return e; };
  box.replaceChildren(...sheet.parts.map((part) => {
    const section = make("section", "lyric-part");
    section.append(make("h3", "lyric-name", part.name), ...part.lines.map((line) => {
      const row = make("p", line.bars ? "lyric-bars" : "lyric-line");
      if (line.bars) row.append(...line.bars.map((bar) => make("span", "lyric-chord", bar.join(" ") || "N.C.")));
      else row.append(...line.cells.map(([chord, words]) => {
        const cell = make("span", "lyric-cell");
        cell.append(make("span", "lyric-chord", chord), make("span", "", words || "\u00a0"));         // a chord after the last word
        return cell;
      }));
      return row;
    }));
    return section;
  }));
};
