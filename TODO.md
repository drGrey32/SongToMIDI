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
- [x] Save only the files that the user chooses, the style file too (0.21.0).
- [x] First test in MIDI Song to Style by the owner (2026-12-25, a file of an older version): the app did not know all instruments. Reason: sounds
      that only the keyboard knows. Corrected: standard sounds only, and a bar for the set-up before the first section.
- [x] Second test by the owner (2026-12-25): the instruments are correct, but the app sounds "completely different". Reason: a Main in a style
      from the app stays on one chord. SongToMIDI now writes the style file itself (0.20.0); in 0.21, the owner chose that the player gives the chords.
- [ ] Open the style file (`.sty`) on the PSR-SX720 from a USB flash drive. Look at:
  - the keyboard opens it, and each button (Intro, A to D, fills, Ending) plays what the window plays, with the chords of the song;
  - the band follows other chords correctly;
  - the sounds and the volumes.
- [ ] Open the new "(Yamaha)" file in MIDI Song to Style: it has the whole song, with each section at its place. Look at: the app takes the sections
      from the markers (also after "End of Section"), and it shows all bars.
- [ ] If the keyboard refuses the file: compare it with a style that the keyboard saved itself (Style Creator).
- [ ] Toms: the note writer hears only one tom in four, and writes the others as a snare or a bass drum. A drum model that knows toms better
      (ADT_STR, 289 MB, CC BY-SA) can correct the fills, if its licence allows it.

- [ ] The instruments of the Other track: only 1 of 3 names is correct. The network in the app (CED) cannot correct them: it does not hear
      which instrument is in this track (tested with 49 real songs). A better separation with more tracks or a larger network can help.
- [ ] Fast heavy metal gives weak notes (EXPERTS, How exact is the result?).

## Next: the keyboard connected by USB

The owner (2026-12-25): connect the keyboard at any time, the app knows which one it is, shows its contents and storage, and sends the style to it.

- **Answers of the owner:** a style goes to the keyboard only with a click. The app shows all files of the keyboard. The user can delete styles
  and copy files to the PC.
- **What is known.** The PSR-SX720 sends and takes files as MIDI messages through USB TO HOST (Owner's Manual, page 112); it has no storage mode. Yamaha's
  MIDI Song to Style sends a style in this way ("Save to Instrument"). The messages are not in Yamaha's lists. A person recorded the read messages of a Genos
  (https://sandsoftwaresound.net/hidden-arranger-smarts-file-system-sysex/): who it is, connect, the names of the drives, the contents of a folder.
- [x] First test with the PSR-SX720 of the owner (2026-12-25, on a Mac): it answers as the Genos does. Identity: `43 00 44 42 1F 02 00 00 01` (Genos:
      `42 1C`). MIDI ports: "Digital Keyboard Port 1" (in and out) and "Port 2" (out). Drive 0 is "USER", with the folders SONG, STYLE, VOICE, REGIST,
      MULTI PAD, SYSTEM, TEXT, PLAYLIST, CHORDLOOPER, MIDI and Expansion (read-only).
- **An entry of a folder**, after the attributes (`10` folder, `01` read-only): 14 characters of date and time; the size as a count of bytes and then 7 bits
  in each byte; the length of the name in 2 bytes; the name with one byte of high bits before each 7 bytes, and a zero at its end. The size is read
  from folders only (4096 bytes), not yet from a file. Error `35`: there is no such folder. `42`: the end of the list.
- [ ] Second test page (it reads the files, and records Yamaha's app through the IAC ports of the Mac).
- The app must work on Windows and on the Mac. The window on the Mac has no Web MIDI, so the program itself must do the MIDI part.
- [ ] Record one transfer, one replaced file and one deleted file from Yamaha's own app on the owner's PC. No public source has these messages, and none for the
      free space. **Never send an unknown number to a real keyboard: it can be "delete" or "format".**
- [ ] Then: the connection (Windows first), the simulated keyboard for the tests, the contents, **Send to keyboard**, delete, copy to the PC.
- Do not use StylePlayer.io as a source: its terms forbid access by programs.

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
