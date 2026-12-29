# SongToMIDI

SongToMIDI makes one multi-track MIDI file from a song: a name, a YouTube or Spotify link, or an audio file.
The window (`src/songtomidi/gui/`) is the default way to start it. `songtomidi --terminal` starts the terminal version.

## Design brief for the window

The window follows HighBar (https://github.com/drGrey32/HighBar). The full spec is `DESIGN.md`. Read it before you
change the window. These values override your own taste.

- Users: 40–60 years old, on a desktop or laptop computer, 1280 × 720 or more. One task: song in, MIDI file out.
- Before a new screen, ask the owner at least 3 questions: who uses it, which data it shows, which task it is for.
- Colours: only the tokens in `static/tokens.css`. Page `oklch(0.985 0.002 85)`, text `oklch(0.225 0.004 85)`,
  accent "MIDI green" `oklch(0.500 0.130 150)`, danger `oklch(0.520 0.180 27)`, one hue per instrument
  (`--vocals`, `--drums`, `--bass`, `--guitar`, `--piano`, `--other`). Light "Score" and dark "Booth"; System is
  the default. No purple accent: use `--accent`. One accent fill per view: the main action only.
- Type: Atkinson Hyperlegible Next, weights 400, 500 and 600. Sizes 14, 16, 18, 22, 28 and 40 px
  (`--type-*` tokens); body and controls 18 px. Display, Text size, Large makes all sizes 112.5 %.
- Space: 4, 8, 12, 16, 24, 32, 64 px. Controls 48 px high, rows 72 px.
- Layout: one column of 880 px with one left edge; from 1100 px the Making view and the result take the full width, to
  1600 px (DESIGN.md 7). The lanes share the free height. Test at 768 × 380 up to 2560 × 1440 with no sideways scroll.
- Window: `gui/place.py` sets the size and the place inside the free part of the screen, at each display scale, before
  the window shows (DESIGN.md 4.7). Never give pywebview a fixed size: it multiplies it by the display scale.
- Text: no text that repeats a heading, a label, an icon or a button. One progress bar per job.
- Functions: each function has one place (owner, 2026-12-26: "There are a lot of duplicated functions in the app"). Before you add a button, look if the app has this function already. "Save as" is the only place that
  saves and sends; the steps in the header are the way between the pages; the file manager has its functions in the menu of a right click only.
- Radius: 4, 10 and 18 px only, and 999 px for the switches.
- Motion: hover in at once, out 120 ms; state 150 ms; view 240 ms in, 160 ms out with
  24 px travel; dialog 220 ms. The page behind a drawer or dialog darkens in 300 ms; a theme change is one 300 ms fade
  of the window (`changeTheme`), never instant and never per element. Always use the `--dur-*` and `--ease-*` tokens. Reduced and Off modes must keep working.
- Signature: when the first separated sound arrives, the song lane opens into one lane per instrument, 400 ms, 40 ms
  between lanes. Play it in full once per session and at most 10 times; then 150 ms or less.
- Tracks: the lanes show the waveform, then the notes as blocks. "Show score sheet" (a switch in Settings, off by
  default) adds an engraved score to the result, with the parts that the user chooses
  (DESIGN.md 4.15). "Split instruments into parts" (Settings, on by default) makes lead and backing vocals,
  left and right guitar, and melody and chords (`merge.plan`, `pipeline._split_parts`). Melody and chords only when there is
  a real tune over the chords (`merge.tune_mask`): a picked chord is no melody. Measure a change with true notes (EXPERTS).
- Waiting: `live.py` sends each partial result once (`RunState.bits`): the sound of each instrument from the separation
  model (`separate._hear`) and the first draft of the notes (`notes.NoteWriter._watch`). `Step.now` says what runs. The
  window draws only results that arrived (DESIGN.md 5); no loop and no decoration to fill the time. The time left and "Ready at about" never go away before the end (`Step.remaining`, `readyText`; owner, 2026-12-28).
- Saving (`saving.py`, `Backend.save`, DESIGN.md 4.18): SongToMIDI saves nothing by itself. The result has "Save as": 7 kinds of file, each with one line that
  says what it is for (owner, 2026-12-25). A result that is not saved stays in the history.
- Keyboard style: the style file (`.sty`) is one of these files, and it is checked before the first save when the keyboard is known. The page
  must play what the keyboard plays: test each change with the simulated keyboard (`tests/keyboard.py`). The user
  must not have to check or correct anything (owner, 2026-12-25). The page (step 4, `static/yamaha.js`, DESIGN.md 4.16) is for changes only:
  the song on top, then the panel STYLE CONTROL of the keyboard, as real as possible (`static/panel.css`, the only file with gradients: shape, places, names and lamps from
  the manual and Yamaha's photos), which does what the real buttons do (a press only chooses a section while the style stands still; owner, 2026-12-26), then
  the mixer: a switch, a sound and a level slider for each instrument (owner, 2026-12-26). A new sound starts at once, and the style goes on. All positions are whole bars. No Yamaha logo; Settings says that SongToMIDI is not a Yamaha product.
- History (`history.py`, DESIGN.md 4.17): the last 6 results in the cache folder (JSON, MIDI, the recording and Ogg Vorbis). It never deletes a file
  that the user saved.
- MIDI file: bar 1 at 0 s and the song's tempo first (BandLab reads only the first tempo); see `score.apply_to_midi`.
- Words: ASD-STE100. Active voice, no "we", no contractions, no "!". Name buttons with a verb and an object
  ("Convert song", "Show in folder"). Show only what the user needs for the next step.

## Architecture

- `installer.py` (standard library only) installs, updates and repairs into a per-user program folder
  (`installer.app_home()`). `install.ps1` and `install.sh` only find or get a Python, then run it. Settings and models
  stay in the platformdirs folders (`settings.py`), so an update never moves or downloads them again. Old Macs (Intel, macOS 12 and 13) get
  their own lists of parts (`old-mac-*.txt`, `installer.old_mac`): when a dependency changes, make these lists again (EXPERTS).
  `.github/workflows/computers.yml` tests an installation on real Macs and Windows computers. The owner turned it off on GitHub (2026-12-26): turn it on
  (`gh api -X PUT repos/drGrey32/SongToMIDI/actions/workflows/computers.yml/enable`) only when the owner asks.
- The conversion runs in a child process (`worker.ProcessRun`). The window process never imports torch. `worker.view_of` makes the
  data for the page; `gui/server.py` (`Backend`) passes it on. The tests use a thread (`tests/stand_ins.py`, `Backend(make_run=...)`).
- `card.py`: the graphics part of an Apple chip can calculate wrong with no error. SongToMIDI compares it with the processor before it uses a model there for
  the first time, and asks for a small sum after each long work. Never trust it because of a version number.
- Write each file of the user and each settings file with `system.write_whole` (a temporary name, then renamed).
- `search.py`: `Searcher.quick()` gives the 10 most-played songs for the letters from a list in the app (`popular.py`, `popular.tsv.gz`, made by
  `tools/popular_songs.py`: run it again one or two times a year) with no request, from the first letter (owner, 2026-12-26); `find()` searches for the completed
  words (`Hint.searches`). Both have one order (`_rank`, `strength`): the number of plays first, times `popular.FIRST` for the language (English and
  Filipino first, then Spanish, no songs from India: owner, 2026-12-26). The wide search adds YouTube and
  SoundCloud through yt-dlp. `preview.py`: **Listen** on a result: yt-dlp writes a file, and the player gets it while it still grows (`/api/preview-audio`, HTTP Range). The question to YouTube comes before the click, the quick way first (owner, 2026-12-28: "way too slow"). Never give the player an address of YouTube: it refuses that. `download.py` picks the stream (`FORMAT`, `FORMAT_SORT`) and
  classifies errors (`problem()`); `pipeline._download_some_copy` tries other copies after a failed download.
- `pipeline._passes`: what the note writer hears in one go, and which track gets each note. A left and a right guitar are one pass (as exact as two, half of the time). With Medium quality,
  guitar, piano and the other instruments are one pass, and the names of the note writer say who plays: that model puts one instrument into two or three tracks. Measure before you change it (EXPERTS, How exact is the result).
- `pipeline.Beside`: what needs only the audio files (the beats, the chords, the parts of the song, the sound files) runs next to the clean-up of the notes: Combine and Save
  need a third less time. The result must stay the same as one after the other.
- `names.py`: the names of the tracks, as on the mixer of a studio ("Strummed acoustic guitar", "Low strings"). Two tracks never have the same name.
- `singer.py`: the lead vocals and the bass have one note at a time, and a very small network (`swiftf0/`, MIT, no download) measures their pitch. It chooses the notes of the singer (`sing`) and the octave of the bass (`in_octave`). Backing vocals keep all
  notes. Measure the voice with the pitch of the singer in Hz (RWC melody annotations), not with MIDI notes: people often wrote them one octave too high.
- The loudness of a note in its own track says who plays it, not its name and not the number of notes: `merge._one_bass` (the Bass track holds one bass, one note at a time) and `merge._drop_soft` (vocals). `notes.drum_hits` decides about the drum hits of a separated track. Choose a limit on some songs and measure it on songs that it has not seen: a snare limit of 0.25 was better on 27 songs and worse on 19 others (EXPERTS). Measure the complete chain: a new rule against doubled shakers did what `merge._one_key` did already.
- `merge.plan` cleans and splits the parts (leaks, ghosts, lead/backing, left/right, melody/chords). `dynamics.py`:
  the fade-out at the end (turned up for the note writer), velocities from the real level of each track, and the last
  notes that ring on (`pipeline._dynamics`, after `plan`).
- `repeats.py`: most songs play a bar more than one time, so the song corrects itself (owner, 2026-12-28: "fix the weak stuff"): a doubtful note of guitar, piano or the others that is missing the other times goes away (`steady`), and the same music has the
  same count (`beats._same_count`). The Mains come from the bars in which the note writer is the surest (`surer`, `variations.SURER`). A solo is new each time: never judge it by the repeats (`_usual`). Measure on complete songs, not on pieces of 20 s: a piece has no repeats.
- `bends.py`: the pitch meter puts bends, slides and vibrato of a guitar into the MIDI file, in addition to the notes: never join or remove a note for a bend, and the recording must confirm each one. The style has them too (`yamaha._bends_in`). `balance.song`: all
  tracks of the MIDI file are equally loud (owner, 2026-12-28). The loudness table of `balance.py` comes from FluidSynth (`tools/sound_levels.py`): another player gave pianos that were 6 dB too loud.
- `instruments.py`: each part is confirmed with the recording (owner, 2026-12-28: "so i'm going to have to tell you to fix pretty much every song it does?"). First the separated track that has its sound (`settle`): it knows better
  than the name of the note writer who plays. Then a table (`heard.npz`, made by `tools/instrument_table.py`): a new name only when strings, brass, a saxophone or a synthesizer are clear, and an instrument that it does not hear gets no part of
  the style: a wrong instrument is worse than none (owner, 2026-12-27). `Stem.heard_in` is the band together (Medium): the check opens the separate tracks itself. Measure before you let it do more: a free choice made the names worse (EXPERTS).
- `sounds.py`: `rank` plays the notes of each part with every kind of sound that it can be (`library.py`, `library/sounds.ogg`, MIT, made
  by `tools/sound_library.py`), and compares it with the recording (`ced/`: the network, Apache 2.0; `near.npz` and `sounds.npz`,
  made by `tools/sound_match.py`). The result is `Part.near`, the kinds in order; the first one gives the General MIDI sound. Guitars
  that never play alone are heard together (`_guitars`). `yamaha._copies`: a soft copy of the guitar in the Other track gets no part, and `_leaks`: a track that is 20 dB softer than the others, also in the bars in which it plays, neither. All other instruments of the song are on, and a button plays each of them (`variations.guests`, `_share`; owner, 2026-12-29: "detected instruments turned off by default?").
  `keyboards.py`: every sound of 16 keyboards (`keyboards.json.gz`, from Yamaha's lists by `tools/keyboard_lists.py`); `kind_of` finds the
  kind of a sound from its name and group, `nearest` gives the 5 sounds for the style page from all sounds of the keyboard; the file for Yamaha's app gets
  standard ones only (`is_standard`), because the app does not know the others. All of it comes with the app: no download.
- On the beat (owner, 2026-12-27: "why is everything not playing on beat"): `beats._one_speed` keeps one speed through a song (Desperado was counted at 60 and at 120), `beats.tighten` puts the notes of the MIDI file
  on the beat and `beats.placed` those of the style, and `library.speaks` lets slow sounds (strings) start on the beat. Measure a change on songs with marked beats and on live songs, not only on songs with a machine beat (EXPERTS).
- `beats.py`: the beats and bar lines from the recording (`beatthis/`: the network and its weights, MIT, no download), moved
  onto the notes; `first_beats` looks again with the chords, the bass, the bass drum and the snare (measure a change on the 202 marked songs of RWC, EXPERTS); `score.build(..., grid)` and `sections.py` use them. `sections.hear` listens to
  the separated instruments with `allin1/` (All-In-One, weights MIT, no download, made by `tools/section_weights.py`): the parts of the
  song. `variations.py` makes the buttons from them (owner, 2026-12-26: "consistent parts of the song in different variations that i can play along with"):
  Main A to D are grooves: 4 bars (2 in a slow song) in which the same band plays from the first beat to the last, the four that together sound like the most of the song, from the smallest band to the fullest. Never a
  Main that starts softer or with fewer instruments than it ends (owner, 2026-12-27: "it starts quiet and gets busy again and again"), and never a rare moment of the song. A fill is a bar of its Main ("plays") with the drum fill of the song in
  its second half (owner: "their fills sound so random"); an ending has the last chord of the song. Each button is a piece of the song itself (owner, 2026-12-26: "I want it to sound like an actual real song"). Never put
  made-up notes where the song has its own; only a hole of the note writer, a song with no drum fill, with no break and a song that fades out get some. Each song fills all buttons (owner, 2026-12-26). It needs only the data of the history: when its rules
  change, add 1 to `yamaha.PLAN`, and the songs of older versions get the new buttons.
  `yamaha._buttons` checks its own result and chooses again until no button is silent (owner, 2026-12-27: "the app is supposed to do that, not you"). The bars of a Main are equally loud (`balance.even`), and no change between two buttons loses
  the beat (`variations.lead_in`, `HOLE`). `steps.py` makes the four Mains one band that grows in small steps, as in real styles (owner, 2026-12-28: no change from a quiet part to a busy, loud one): nobody goes away on the way up, the groove stays, and when two pieces are far
  apart, the fuller one has fewer instruments or lighter drums (`rest`, `kit` of a section). **Each Main is another part of the song** (owner, 2026-12-28: "why are all main variations the exact same part of the song"): never the same bars two times, a verse and a chorus are always in them, and the same music at another
  place does not count as another part (`steps.twins`). Measure both together, the steps and the parts: 0.47 had small steps and lost the parts.
  **The parts must sound as one** (owner, 2026-12-29: "the stitching sounds so bad … even on loops"): the app listens to its own style (`joins.py`): it makes each join as sound, chooses the Mains, fills and endings that join best, and lets the
  Main play the last beats of an intro or the break when that sounds better (`yamaha._led`). `yamaha._cut` puts the strike for the next bar on beat 1, and `drummer.py` plays softly where the song has no drums. "I don't want to keep telling you to fix a song … the app figures it out itself" (owner, 2026-12-29):
  a new rule must be a check that the app does for each song. **Never pay for a smooth join with the exactness of the song:** 0.52 gave each Main one drum bar again and again, and the drums became less exact (0.80 to 0.77). Measure drums with what the note writer really hears in complete songs
  (EXPERTS, The joins), never with true notes and made-up errors: these gave the opposite answer.
  The player waits for the parts (owner, 2026-12-28: "i don't have to wait 11years for a part to loop?"): a Main takes 12.5 s at most, Intro I 10 s, or 4 bars. An intro that is none in the song starts with one instrument alone (`yamaha._comes_in`; with the music of a Main, the whole band comes in the last quarter only), and no intro starts with a hit (`balance.gentle`).
  A round and each change prefer a step between two chords that the song itself makes (`Band.leads`, `Band.follows`; a real song does it in 9 of 10 changes). The strings of a guitar ring as long as in the recording (`dynamics.strings_ring`; a song from before 0.49 gets it when it
  opens, `dynamics.ring_again`). Before you say that notes are wrong, look how: in the Mains 1 % have a wrong name, the others are one more strike or another octave, and most of these are in the recording (EXPERTS). Intros, the break and the endings fit to the Mains beside them. Never look at the average of all songs only: look at each change in each song. The style has the tempo of its Mains, and an ending gets slower where the song does (`yamaha._paced`; owner, 2026-12-28: "Make sure style parts follow the beat, time signature and everything else"): measure each change with the changes of the song itself (EXPERTS, The changes between the buttons).
  Measure a change on hundreds of songs of many styles and languages (English, Filipino, Ilocano, Spanish), not on one song or on 22, before you keep it (EXPERTS, 1,339 songs). `chords.py` adds what the notes say and what five small networks hear in the recording (`chordnet/`, MIT, no download, made by `tools/chord_weights.py`): both together are better than each of them. `chords.py`, `sections.py`, `variations.py` and `yamaha.py` make
  `RunState.yamaha`; the window process writes the file, so it needs no PyTorch: `stylefile.style` makes the style file (the band follows the
  chords of the player; no automatic chords: owner, 2026-12-25), and `yamaha.midi` the file for Yamaha's app. The texts and channels in
  `yamaha.py` come from Yamaha's manual, page 32: do not change them. `balance.py` sets the volumes and velocities of the
  style (one controller 7 for each part, at the start, and the expression in each section): each instrument is as loud as the others in each section, whatever the user switches on
  or off (owner, 2026-12-26). The original song on the page is the recording without the voice (`minus.py`). A conversion with Best quality writes it; for all other songs, the model of Best
  quality makes it from the recording, in a process of its own, for the parts on the buttons first. Never change the sound of the instruments in it (no gates, no levels, no less echo), and never take the voice from a
  compressed file: the owner refused each of these versions (EXPERTS, The original song). A chosen sound and a level are
  for their own song only: never start another song with them. `yamaha.piece` is what the style page plays: the notes, volumes and
  places of the file with an example of each chosen sound, and 2 s in which it rings out. A fill ends with the crash that lands on the Main (`_landing`).
- `usb.py`: the Yamaha keyboard on a USB cable (DESIGN.md 4.19, EXPERTS). `Watcher` looks for it all the time and sets the model; `Keyboard` reads its
  folders, sends a file, and copies, renames, moves and deletes files (`static/keyboard.js`: a file manager with tiles and a right click
  menu). It reads a folder again when the user comes back to the mouse, never by a clock, and never while the keyboard plays (`use(step, calm=True)`): each connection stops the screen and the music of the keyboard. Yamaha does not publish these messages: use only the ones that a recording of a real keyboard or of Yamaha's program has (EXPERTS). **Never send an unknown number: it can format the memory.** The changes of files are on only for
  the models in `PROVEN` (a real keyboard did them). Never test unproven messages on the user's keyboard by yourself. The keyboard has two outputs and only the first one answers: `usb.CHECK`. Read each list to its end, else the keyboard stops answering. `tests/usb_keyboard.py` is the simulated keyboard.
- `lyrics.py`: the lyrics with the chords over the words, from LRCLIB (title and artist only, and only when the user wants the lyrics). Window, print page
  (`static/lyrics.js`, `lyrics.css`), text file, and the TEXT folder of the keyboard. Never put real lyrics into the repository, a test or the test page: invent words.
- Safety and privacy (`SECURITY.md`, keep it true): signed updates (`sign.py`: Ed25519 and the file list;
  `update.PUBLIC_KEYS`; `.github/workflows/sign-release.yml` signs each new version on `main` with the environment
  secret `SONGTOMIDI_RELEASE_KEY` and pushes the tag and `release/` to `main`, so merge `origin/main` before a push
  to `main`; the private key never goes into the repository), pinned note-writer files (`notes.PINS`), links to
  public hosts only (`netguard.py`), downloads with a size limit and a private copy of `cookies.txt` (`download.safe_options`, `private_cookies`), a log with no user name
  (`system.private`), no library telemetry (`cli._quiet_libraries`). The installer pins uv and pip with SHA-256 and
  uses one package server for each pip command. Never send data about the user to a service that does not need it.
  Never push a new version to `main` while `update.PUBLIC_KEYS` is empty: the copies that update to it could not
  update again.
- `system.py`: the single-instance lock, crash logs, leftovers clean-up, keep-awake. `update.py`: the update check and
  the in-app update. The version is in `src/songtomidi/__init__.py` only.

- The style file moves the notes of a Main with the chord of the player. `stylefile._high_key` gives each instrument in each section its own "High Key", so that nothing jumps an octave over one chord. A Main keeps the phrase of the song with its
  chords: a Main with one chord only loses a third of the notes (measured, EXPERTS).

## Checks

**Test only when the owner tells you to test. "Push" means push at once: no test, no check and no wait before it (owner, 2026-12-26).** When work was not
tested, say so in one line. The commands, for when the owner asks:

- `python -m pytest`
- `ruff check .` and `npx eslint .`: both must find nothing (rules in `pyproject.toml` and `eslint.config.mjs`). Correct the code; a
  "noqa" needs a reason. No unused function, parameter, style or token, and no copy of code that another place has.
- `python tests/test_gui_tokens.py` (contrast of every token pair in both themes)
- `node <HighBar>/checks/highbar-check.mjs --root .`
- `python tools/build_test_page.py` builds `dist/SongToMIDI-window-test.html`, the window with example data only
  (`tools/example-backend.js` answers as `gui/server.py`: change both). Then `node tools/page_test.cjs` tests this page (it needs Playwright).

## Commits

Make every commit with this author and committer: `drGrey32 <74193751+drGrey32@users.noreply.github.com>`.
