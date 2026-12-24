# To do

## Yamaha keyboard

Done in 0.11.0, new page in 0.13.0: **Make keyboard style** makes a MIDI file for Yamaha's MIDI Song to Style app (DESIGN.md 4.16,
`src/songtomidi/yamaha.py`).

- [x] Find the chord in each bar (`chords.py`).
- [x] Find the intro, the main sections, the fills and the ending (`sections.py`).
- [x] Put the tracks into the 8 parts of a style. Leave out the vocals.
- [x] Let the user listen to the sections and correct them.
- [x] Print the chords.
- [x] Use the sounds of the PSR-SX720.
- [x] Set the volume of each part, so that each style is as loud as the last one and a little softer than the right hand.
- [ ] Record the volume test song (`tools/keyboard_volumes.py make`) on the PSR-SX720. Measure it (`read`) and put the
      loudness of each sound into `balance.py`.
- [ ] Open a file in MIDI Song to Style with "Utilize Song Meta Events for assigning Sections/Parts" on. Check that each
      section and each part is at the correct place.
- [ ] Load the style on the PSR-SX720. Play each section with different chords. Check the sounds.

## Later: save the style file itself

SongToMIDI could write the style file (`.sty`) and not need Yamaha's app. Do this only if the results of the app are not
good enough. A style file is a MIDI file plus one more block of data (CASM), which tells the keyboard how to change the
notes when the player plays a different chord. The format is SFF GE for the PSR-SX720. Source: Style File Description
(Wierzba and Bedesem).

**Rules**

- Write new code. Do not copy code from midi2style, Quandle or Yamaha's app.
- Do not use Yamaha's logo. Say in the app that SongToMIDI is not from Yamaha.
- A style made from a song is a copy of that song's music. Get permission before you share or sell it.
