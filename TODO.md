# To do

## Save as Yamaha style

Goal: SongToMIDI saves a Yamaha style file (`.sty`) next to the MIDI file. The user copies it to a USB flash drive and
loads it on the keyboard. The computer does not need a connection to the keyboard.

A style file is a MIDI file plus one more block of data (CASM). That block tells the keyboard how to change the notes
when the player plays a different chord.

**Before the code**

- [ ] Try Yamaha's free MIDI Song to Style app without the keyboard. If the results are good enough, stop here.
      Settings: MIDI Input Device "None", MIDI Output Device "MIDI Song to Style Synth", then "Save to Computer".
- [ ] Write down the keyboard model. It decides the format: SFF for PSR-E383, E483, E583 and similar; SFF GE for
      PSR-SX600, SX720, SX920, Genos2 and similar.
- [ ] Get a copy of the
      [Style File Description](https://wierzba.hier-im-netz.de/StyleFileDescription_v21.pdf) (Wierzba and Bedesem).
- [ ] Answer the design questions for the window: who uses it, which data it shows, which task it is for (`CLAUDE.md`).

**Already made**

- [x] Separate the drums, bass, guitar, piano and vocals.
- [x] Find the tempo, the bars and the key (`score.py`).

**The code**

- [ ] Find the chord in each bar.
- [ ] Find the intro, verse, chorus, fills and ending. Choose short groups of bars that repeat well.
- [ ] Put the tracks into the 8 parts of a style (2 rhythm, bass, 2 chord, pad, 2 phrase). Leave out the vocals.
- [ ] Write the `.sty` file with the chord data.
- [ ] Let the user listen to the sections and correct them.
- [ ] Add "Save as Yamaha style" to the window. Add the function to `DESIGN.md` and `docs/GUIDE.md`.

**Tests**

- [ ] Write automatic tests for the structure of the file.
- [ ] Load the file on the keyboard from a USB flash drive. Play each section with different chords.

**Rules**

- Write new code. Do not copy code from midi2style, Quandle or Yamaha's app.
- Do not use Yamaha's logo. Say in the app that SongToMIDI is not from Yamaha.
- A style made from a song is a copy of that song's music. Get permission before you share or sell it.
