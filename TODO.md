# To do

## Yamaha keyboard

Done in 0.11.0, new page in 0.13.0: **Make keyboard style** makes a MIDI file for Yamaha's MIDI Song to Style app (DESIGN.md 4.16,
`src/songtomidi/yamaha.py`).

- [x] Find the chord in each bar (`chords.py`).
- [x] Find the intro, the main sections, the fills and the ending (`sections.py`), with a network that knows the parts of a song.
- [x] Play the style with the chosen sounds before it is saved (`yamaha.piece`).
- [x] Put the tracks into the 8 parts of a style. Leave out the vocals.
- [x] Let the user listen to the sections and correct them.
- [x] Print the chords.
- [x] Use every sound of the PSR-SX720 and 15 other keyboards, the 5 nearest ones first, with Listen (`keyboards.py`).
- [x] Set the volume of each part, so that each style is as loud as the last one and a little softer than the right hand.
- [x] Choose the sound that is nearest to the recording for each part (`sounds.py`).
- [ ] Record the volume test song (`tools/keyboard_volumes.py make`) on the PSR-SX720. Measure it (`read`) and put the
      loudness of each sound into `balance.py`.
- [ ] Only if the owner wants it: a recording of all sounds of a keyboard (45 minutes, one time). SongToMIDI can then compare the
      song with the real sounds. In a test with free sound sets as the keyboard, the exact sound out of 48 was in the first 3 for
      89 % of the parts, and for 44 % after the separation. The owner did not want to record (2026-12-24).
- [x] Save the style file with the MIDI file, with no question, when the keyboard is known (0.19.0).
- [x] First test in MIDI Song to Style by the owner (2026-12-25, a file of an older version): the app did not know all instruments. Reason: sounds
      that only the keyboard knows. Corrected: standard sounds only, and a bar for the set-up before the first section.
- [x] Second test by the owner (2026-12-25): the instruments are correct, but the app sounds "completely different". Reason: a Main in a style
      from the app stays on one chord. SongToMIDI now writes the style file itself, with the chords of the song (0.20.0).
- [ ] Open the style file (`.sty`) on the PSR-SX720 from a USB flash drive. Look at:
  - the keyboard opens it, and each button (Intro, A to D, fills, Ending) plays what the window plays, with a held chord;
  - **Chords**, **From your left hand**: the band follows other chords correctly;
  - the sounds and the volumes.
- [ ] Open the new "(Yamaha)" file in MIDI Song to Style: it has the whole song, with each section at its place. Look at: the app takes the sections
      from the markers (also after "End of Section"), and it shows all bars.
- [ ] If the keyboard refuses the file: compare it with a style that the keyboard saved itself (Style Creator).
- [ ] Toms: the note writer hears only one tom in four, and writes the others as a snare or a bass drum. A drum model that knows toms better
      (ADT_STR, 289 MB, CC BY-SA) can correct the fills, if its licence allows it.

- [ ] The instruments of the Other track: only 1 of 3 names is correct. The network in the app (CED) cannot correct them: it does not hear
      which instrument is in this track (tested with 49 real songs). A better separation with more tracks or a larger network can help.
- [ ] Fast heavy metal gives weak notes (EXPERTS, How exact is the result?).

## Later: the song's own sounds on the keyboard

The sounds of the keyboard are never the same as the sounds of the song. Yamaha Expansion Manager (free) can make new voices and
drum kits from WAV files and from SoundFont files (.sf2, version 2.4.0 and newer), and the PSR-SX720 can install them.
SongToMIDI has the separated drums: it can cut out clean hits (kick, snare, hi-hat, cymbals, toms) and save them as one drum
kit. Do this only if the owner wants the extra steps. Drums are possible; a guitar or a piano that plays chords gives no
clean single notes. The sounds are parts of a recording: for private use only.

## The style file

**Rules**

- Write new code. Do not copy code from midi2style, Quandle or Yamaha's app.
- Do not use Yamaha's logo. Say in the app that SongToMIDI is not from Yamaha.
- A style made from a song is a copy of that song's music. Get permission before you share or sell it.
