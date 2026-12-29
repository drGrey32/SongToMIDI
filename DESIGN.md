# SongToMIDI · design specification

Design system: **Multitrack**. Colour themes: **Score** (light) and **Booth** (dark).

This file says what the SongToMIDI window looks like and how it behaves. It follows HighBar 20.0.1
(https://github.com/drGrey32/HighBar). It is binding for every person and agent that changes the window
(`src/songtomidi/gui/`). The terminal interface (`songtomidi --terminal`) is not in its scope.

## 1. The idea

A home musician has a song in their head and wants it in their music program as notes, one track per instrument. The
image from the domain is the **multitrack view** of a recording program: one lane per instrument, the audio drawn as a
waveform, the MIDI drawn as note blocks. SongToMIDI does in one run what a person sees in that view: one song lane
opens into instrument lanes, and each lane changes from sound (waveform) to notes (piano roll).

**Audience:** adults of 40–60 years, mostly in Europe and North America, English first. They play an instrument or
arrange at home, use a laptop or a desktop computer (Windows 11, macOS), and do not know the words "stem", "model" or
"inference". Many wear reading glasses (presbyopia from about 45 years); the viewing distance is 60–70 cm. Stress
cases: a slow processor-only computer with a 20-minute run; no internet in the middle of a download; a first run that
downloads 700 MB of model files; 200 % text size; a long song title in a language with long words.

**Citation:** SongToMIDI lets a home musician turn a song they name into a MIDI file with one track for each
instrument, in three steps and one window. It shows honestly how long each part takes on this computer and draws the
real sound and the real notes of the song while it works, so a slow run of twenty minutes stays easy to follow.

**Personality:** patient, exact, plain.

| Choose | Avoid |
|---|---|
| Large type and 48 px targets for readers with reading glasses | Small grey labels, icon-only buttons |
| The real song drawn as data: waveform, instrument lanes, notes | Decoration: gradients, glow, spinning rings |
| One question per group, with a default already chosen | Every option at once, technical words |
| Times in minutes for this song on this computer | "Fast" and "slow" with no number |

**Feeling.** In control and informed during a long wait. Never: rushed, lost, or unsure whether the computer is still
working.

**Posture:** transient for the setup (one quick task), then a status view that stays open for 1–20 minutes. No
persistent navigation is needed; a three-step indicator shows the place in the task (SPACE-09).

## 2. Principles

1. Show the result of each step in its place: what is done, what runs now, what comes next (STATE-15).
2. Every number has a unit and a source. Times are estimates and say so (DATA-35, PSY-44).
3. One primary action per view, in the first screen (COMP-01, LAYOUT-24).
4. Plain words: ASD-STE100, no technical word where a plain one exists (COPY-01).
5. Motion shows a change of state; the only rich motion is the signature moment (MOT-01, TELL-66).
6. Access is a gate: WCAG 2.2 AA, a keyboard path for every task, a text-size setting (A11Y-01).

## 3. Essential journeys

| # | Journey | Steps |
|---|---|---|
| 1 | Convert a song found by name | Type the name, choose a result, keep the defaults, Convert song, Save file, Show in folder |
| 2 | Convert an audio file | Drag the file into the window (or Open an audio file), Convert song, Save file |
| 3 | Convert from a pasted link | Paste a link (YouTube, Spotify, Apple Music, Deezer, SoundCloud, ...), press Enter, Convert song, Save file |
| 3a | Find a niche song | Type the words; when nothing matches well, the wide search starts by itself; or click Search more places |
| 4 | Choose another song after a wrong pick | Step 1, Song, in the header, pick again |
| 5 | Recover from a failure | The failed step shows the reason; Try again, or Choose another song |
| 6 | Stop a long run | Stop (next to the title), confirm "Stop and discard", back on the Quality view with the same choices |
| 7 | Make the text larger | Settings (top right), Large text |
| 7a | Make a style for a Yamaha keyboard | In "Save as", check Keyboard style, Save files, Steps for the keyboard |
| 7b | Change a style | Edit (or History, Open), Change this piece, Save or send, then Send to the keyboard or Save file |
| 8 | Save another kind of file, or in another folder | Check it in "Save as", Change folder, Save file; a song that was closed: History, Open |

## 4. Foundations

### 4.1 The five decisions

| Decision | Value | Reason |
|---|---|---|
| Density | Low: 18 px body, 48 px controls, 72 px result rows | Audience of 40–60 with reading glasses; at most 7 choices in one view |
| Colourfulness | Neutral chrome, one green accent, six instrument colours in the lanes only | Colour is reserved for the song's own tracks (TELL-93) |
| Alignment | One 880 px column in the middle of the window, all text on its left edge. The Making view and the result use the full width, to 1600 px, from a 1100 px window (section 7) | One left edge (LAYOUT-16); a wide window shows more of the music (LAYOUT-19) |
| Shape | Radius 10 for controls and rows, 18 for floating layers, 4 for marks | Close to Windows 11 Fluent 2 (4/8) and macOS 27 controls without copying either |
| Motion | Instant for frequent actions; 150–240 ms for view and popup changes; one 400 ms signature | MOT-03 frequency bands (table in 4.6) |

### 4.2 Colour

Neutral lean: hue 85°, peak chroma 0.008. Light page L 0.985: white like the paper of a printed score (COL-47); dark
page L 0.185 (COL-08). The accent is **MIDI green** (hue 150°): recording programs draw MIDI regions in green and audio
regions in blue, so the colour of the primary action is the colour of the result. It is 123° from the danger hue (27°).

#### Colour table

The ratios are WCAG 2.2 contrast and APCA Lc on the named surface, computed by `tests/test_gui_tokens.py`.

| Token | Role | Score (light) | Booth (dark) | Contrast | Reason |
|---|---|---|---|---|---|
| `--page` | Window background | oklch(0.985 0.002 85) | oklch(0.185 0.003 85) | – | Score paper; dark page of COL-08 |
| `--surface-1` | Lanes, action bar | oklch(0.962 0.004 85) | oklch(0.225 0.004 85) | – | One tone step over the page |
| `--surface-2` | Hover fill | oklch(0.938 0.006 85) | oklch(0.262 0.006 85) | – | Next ramp step (COL-05) |
| `--surface-3` | Pressed fill | oklch(0.910 0.007 85) | oklch(0.300 0.007 85) | – | Step after hover |
| `--float` | Drawer, dialog | oklch(0.995 0.001 85) | oklch(0.250 0.005 85) | – | In front by tone and ring |
| `--line` | Dividers | oklch(0.885 0.008 85) | oklch(0.330 0.008 85) | ≥ 1.2:1 | COL-35 |
| `--line-strong` | Control borders | oklch(0.600 0.008 85) | oklch(0.560 0.008 85) | ≥ 3:1 | WCAG 1.4.11 |
| `--text` | Main text | oklch(0.225 0.004 85) | oklch(0.930 0.004 85) | 16.38:1 Lc 101 / 15.17:1 Lc 92 | Body at 18 px |
| `--text-2` | Secondary text | oklch(0.470 0.008 85) | oklch(0.790 0.008 85) | 6.54:1 Lc 81 / 9.64:1 Lc 65 | Descriptions at 16 px |
| `--accent` | Primary button fill, selection, focus | oklch(0.500 0.130 150) | oklch(0.760 0.130 150) | on-accent 5.49:1 Lc 81 / 9.20:1 Lc 64 | MIDI green |
| `--accent-text` | Links, selected labels | oklch(0.455 0.122 150) | oklch(0.790 0.120 150) | 6.59:1 Lc 80 / 10.09:1 Lc 67 | COL-44 |
| `--accent-wash` | Selected row background | oklch(0.945 0.028 150) | oklch(0.300 0.040 150) | text 14.70:1 / 10.92:1 | Selection style (COMP-20) |
| `--danger` | Failed step, "Stop and discard" | oklch(0.520 0.180 27) | oklch(0.780 0.120 27) | 5.79:1 Lc 76 / 8.88:1 Lc 61 | ISO 2575 red, real failure only |
| `--panel-top`, `--panel`, `--panel-well`, `--panel-rim`, `--panel-rule`, `--panel-text` | The panel of the keyboard (4.16): housing, cut-out, lines, names | oklch(0.310 0.003 260), 0.270, 0.130, 0.400, 0.720, 0.950 | the same | text 13:1 | Dark in both themes, as the instrument |
| `--cap-*`, `--cap-light-*`, `--cap-ink` | Its moulded buttons, slate and light grey, and the engraved signs | oklch(0.590 0.009 260), (0.770 0.006 110), 0.150 | the same | signs 4:1 or more (24 px, 600) | The plastic of the instrument in room light |
| `--lamp-now`, `--lamp-ready`, `--lamp-off` | Its lamps: chosen, has content, empty | oklch(0.770 0.160 62), (0.650 0.180 254), (0.240 0.006 260) | the same | 4.5:1 or more, on next to off | The orange and blue of the instrument, on the panel only |
| `--caution` | A hardware note that needs action | oklch(0.520 0.110 70) | oklch(0.800 0.120 75) | 5.41:1 Lc 75 / 9.83:1 Lc 66 | Amber, always with its icon |
| `--vocals` … `--other` | One instrument track each | see tokens.css | see tokens.css | ≥ 3:1 on the lane | Always next to the track's name |

Distance of the accent from the series: piano (210°) is 60° away and differs by L; "other" is neutral (C 0.03), because
"everything else" is no one instrument.

### 4.3 Type

**Face:** Atkinson Hyperlegible Next (Braille Institute, SIL OFL 1.1, no Reserved Font Name), one variable face,
wght 200–800, in two files from Fontsource: Latin (5.3.1, 34 KB) and the other European letters (6.0.0, 18 KB, only for a song name that has them).
The face has no ♭ and no ♯: these two signs come from the system face. Reason: it was drawn for readers with low vision; `I l 1`,
`0 O` and `rn m` are distinct, which matters for song titles and file names read through reading glasses.
Measured (TYPE-25): x-height 0.496 em, cap height 0.668 em, line box 1.30 em, `tnum` and `pnum` present (proportional
by default), no `zero`, no `case`, no `opsz`. Because the x-height is under 0.50 em, no text is under 14 px
(TYPE-03 + 1 px). Configured settings (TELL-05): weights 400/600 and 500 for the display, `tnum` on every time and
count, the tracking curve below, and `font-synthesis: none`.

| Role | Token | Size / line | Weight | Tracking |
|---|---|---|---|---|
| Caption (lengths, units) | `--type-caption` | 14 / 20 px | 400 | +0.01 em |
| Label (descriptions) | `--type-label` | 16 / 24 px | 400 | 0 |
| Body and controls | `--type-body` | 18 / 28 px | 400; strong 600 | 0 |
| Title 3 (groups, running step) | `--type-title-3` | 22 / 28 px | 600 | −0.005 em |
| Title 2 (view titles) | `--type-title-2` | 28 / 36 px | 600 | −0.01 em |
| Display ("Choose a song" and the time left) | `--type-display` | 40 / 48 px | 500 | −0.02 em |

Tracking source: [Opinion], a curve that tightens 0.005 em per step above the body; Atkinson has wide sidebearings
and no published tracking table. Title weight 600, not 700: the face's 700 fills the counters at 28 px (TELL-81).
Body 18 px: the audience includes older adults (TYPE-12).

### 4.4 Space, size, shape

Space scale (4 px base): 4, 8, 12, 16, 24, 32, 64. Inside a group 8–12, between groups 24–32 (SPACE-03).
Controls 48 px high, the search field 56 px, result rows 72 px. The lanes share the height that the window has left: 40 to 72 px each, with 4 px
between them (28 px at least in a window lower than 640 px); a lane that is alone is up to 280 px high. Radius: 4 marks (lanes, swatches, the
progress bar), 10 controls and rows, 18 floating layers (18 − 8 px padding = 10 for the rows inside, SURF-21), and a
full round only for switches (SURF-20).

### 4.5 Icons

One set drawn for the app on a 20 px grid with a 1.75 px stroke (matched to 18 px text at 400), round caps, in
`index.html` as an SVG sprite. No emoji. Instrument tracks show a filled 12 px swatch and the word, never the colour alone.

### 4.6 Motion

| Action | Per day | Motion |
|---|---|---|
| Typing, moving through results with ↑ ↓ | 100+ | None |
| Hover, press | 100+ | Hover colour in at once, out in 120 ms; press 0.97 in the same frame, out in 120 ms |
| Choose a radio option | 10–99 | Colour 150 ms |
| Open Settings (drawer) | 1–9 | 220 ms fade with 24 px travel from the right edge; out 160 ms; the page behind dims |
| Move to the next or previous view | 1–9 | 240 ms fade with 24 px travel in the direction of travel; old view out in 160 ms |
| The page behind the drawer or a dialog gets darker | 1–9 | 300 ms, out 220 ms, `--ease-in-out`: an even change, no jump in brightness |
| Light to dark, or back | rare | One 300 ms fade of the whole window (view transition). No element fades by itself |
| Stop dialog | rare | 220 ms fade and 0.96 scale from the centre; out 160 ms |
| A lane changes from waveform to notes | rare (once per track per run) | 200 ms cross-fade |
| Progress fill | – | Linear 250 ms between reports (it shows time) |
| Signature (section 5) | rare | 400 ms spring, damping ratio 0.85, 40 ms between lanes |

Curves: `--ease-out` for entrances, `--ease-in-out` for moves, `--ease-exit` for exits of 150 ms or less (MOT-04).
Settings, Display, Motion: System (follows the system), Reduced (fades of 150 ms or less, no travel), Off (MOT-09).

### 4.7 Platform floor and tokens

Targets: Windows 11 26H2 (WebView2, Chromium) and macOS 27 (WKWebView), at 1280 × 720 or more. Linux and a browser tab
are fallbacks. The window (`gui/place.py`):

- **Size**: 1160 × 820 px at the first start, in the middle of the free part of the screen (the part without the
  taskbar), with at least 16 px around it. It never opens over an edge of the free part, at any display scale. When
  the free part is lower than 640 px (for example a Full HD screen at 200 %), the window opens maximized.
- **Smallest size**: 720 × 480 px, and never more than the free part.
- **Next start** (Windows): the size of the last window, also maximized, made to fit the screen of that moment.
- **Title bar**: `--page` with `--text` on Windows 11; light or dark as the page on Windows 10. The icon is the app mark.
- **Start page**: "Starting SongToMIDI…" in the colours of the page, so that the window does not flash.

 Every value is in
`src/songtomidi/gui/static/tokens.css`. No asset comes from another host; the album art in search results is the
user's content and comes from YouTube Music.

### 4.8 Decorative effects

None. The only picture is data: the song's loudness, each track's loudness and the notes found.

### 4.9 Comfort

The user sets the pace: nothing advances on a timer. Before a run, the button area says how long it will take. A stop
asks once, because the lost work cannot be undone (STATE-07); the choices stay as they were.

### 4.10 Structure, options and words

A fourth step, **Keyboard style** (4.16), shows only after the user asks for it on the result.

Three views in a fixed order: **Song**, **Quality**, **Convert**. When the conversion is done, the last view shows the result (4.18). The step indicator in the header shows them; a finished step can be opened again by a click, except while
a run is busy. The Quality view has one question: 4 radios (separation), fixed from best to quickest (COMP-67). The radio marked
"Recommended" is selected before the view opens: the best quality that finishes the song in 5 times its length on this
computer (`app.auto_quality`), so most users only click Convert song. The
settings that a user sets one time are in **Settings** (section 4.14), not in the steps.

Each view fits in a 1120 × 760 window with no scrolling (measured with the test page: Song, Quality, Making with 7
lanes, the result without the score sheet). In a lower window the action bar stays in view over the qualities.

**Words.** A text is in the window only when the user needs it for the next step. A label is not repeated by a
placeholder, a heading by a sentence, or a mark by a word.

### 4.12 Light, depth and background

One light from above (SURF-29). Layer plan: page (0), lanes and action bar (1, tone step), Settings drawer and dialog (2,
`--float` with a 1 px ring and the float shadow in Score; ring and tone step in Booth). No blur. The page background is
plain and does not move.

### 4.14 Settings, first use, sound and output

No welcome view: the window opens on the search field (NAV-12). **Settings** is a secondary button with a gear icon
at the top right of the header, in every view. It opens a drawer on the right side, 480 px wide (`--drawer-w`), over
the page with a scrim, full window height, with its own scroll (COMP-13). It closes with Close, Escape or a click on
the dimmed page; Tab stays inside it; the focus goes back to the Settings button. Each setting applies at once and is
kept in the user's settings file (COMP-28). It is the one home of each setting (NAV-07), most used first:

1. **Split instruments into parts** (switch, on by default): "Lead and backing vocals, left and right guitar,
   melody and chords". The Quality view shows the
   times and the one-time downloads with the switch as it is now (the voices model: 127 MB, 913 MB for Best). A
   conversion in progress uses the new value in the steps that did not start yet.
2. **Show score sheet** (switch, section 4.15).
3. **Yamaha keyboard** (list): "Automatic: connect your keyboard" (until the user chooses), the 16 models whose sounds SongToMIDI knows, "Another model", or "I do not
   have one", which hides the two files for a Yamaha keyboard (4.18).
4. **Display**: Large text (switch, off), Colours (System, Light, Dark), Motion (System, Reduced, Off). Applied before
   the first paint.
5. **Version**: "SongToMIDI 0.26.0", "By Michael Lucena" and "Not a Yamaha product" under it (the one place that says so), **Check for updates** or **Install update**, and the
   update line.
6. **Repair SongToMIDI** (installed copy only), the last group: one text says when to use it and what it does, because it
   closes the app. A problem that a repair can fix also shows this button at the problem.

No sound.

The tracks always show as in Multitrack: waveform, then notes as blocks (a piano roll). There is no other notes view in
the lanes.

### 4.15 Score sheet

**Lyrics with chords** (owner, 2026-12-26: "like ultimate guitar tabs and chords"). The words of the song in lines, each chord over the word where it starts, in the
accent colour and strong; the parts of the song as small headings ("Verse 1", "Chorus 1"); bars without words as bars of chords, 4 on a line. The key, the time
and the tempo are over it, in the key of the style page. From 26 rem for a column it has two columns; a chord stays with its word when a line wraps.
**Show lyrics** (secondary, in the row "Lyrics with chords" of "Save as") opens it under the tracks when the score sheet is off. With the score sheet, this button is not there: two
radio buttons on the sheet choose **Notes** or **Lyrics with chords**. The words come from LRCLIB only after this click (SECURITY.md): "Getting the lyrics…", or, when LRCLIB
has none, one line that says so, and the notes stay. **Print chords** opens the print page with two columns. The text file and the way to the keyboard: 4.18 and 4.19.

**The notes**: an option for the user, off by default. Settings: one switch, "Show score sheet". The choice is kept with the display settings.
When it is on, the result shows a
"Score sheet" section below the tracks, with "Print score" (secondary). The tempo, the time signature and the key are on
the line of "Tracks". The MusicXML file does not depend on this switch: it is one of the files in "Save as" (4.18).

**Parts in the score**: one checkbox for each part of the song, with the swatch of its lane (shown
when the song has 2 parts or more). The sheet, "Print score" and the MusicXML file have the parts that are checked;
the choice applies at once and is kept for the next song (the stems that are left out). The last checked part cannot
be cleared: "Keep at least one part in the score." When none of the parts of a song is chosen, all are shown.

The switch applies at once (COMP-28), also to a result that shows already: "on" scrolls the sheet into view behind the drawer. The sheet
is below the tracks.

The sheet looks like an engraved score: the page colour (`--page`, paper white in Score, dark in Booth) with a 1 px
`--line` border and `--radius-control`, title and artist centred above the first system, ink in `--text`. The
notation follows engraving practice (Gould, *Behind Bars*):

- One staff per part, sorted vocals, guitar, piano, bass, drums. Treble clef; treble 8vb for guitar and low vocals;
  bass 8vb for bass; grand staff with a brace for piano; percussion clef for drums, hands stems up, feet stems down.
- A bracket for the whole system, full part names on the first system, short names after. Bar numbers above the first
  staff of each later system. Key signature on each system; time signature and tempo on the first.
- Note values split at the strongest metric boundary in the bar and tied; whole-bar rests; triplets with a bracket;
  beams by the beat (by the dotted quarter in compound time). Accidentals last to the end of the bar, same octave.
- Systems are justified to the width; the last system is not stretched when it is less than 60 % full.
- The music font is Bravura (SMuFL), drawn by VexFlow 4.2.5. Part names and bar numbers use Atkinson Hyperlegible
  Next at 13 and 12 px: the only sizes below 14 px, inside the sheet only, as on a printed score.

The window draws each system when it comes near the screen, then the rest in the background. The systems take the
width of the sheet: a wider window gets more bars on each line, and a new window size draws them again (200 ms after
the size stops changing). "Print score" prints only the sheet, drawn at the width of the paper (670 px; in the
pywebview window it opens `print.html` in the browser).

### 4.16 Keyboard style page

**The short way (0.21).** The user finds a song, converts it and saves the style file (`.sty`), which the keyboard opens from a USB flash drive;
nothing in between needs an answer. The style is one of the files in "Save as" (4.18). When the keyboard is known, it is checked before the first save.

**Edit** (secondary, in the row of the style in "Save as") opens step 4, **Keyboard style**: only for changes, and to hear the buttons. The step shows in the header only after this click, or when the user opened the style of a song from the history. The
owner's answers (2026-12-24): the users are all owners of a Yamaha keyboard, also people who know nothing about
MIDI; they want to play the same song; the page has its own step; it is simple first, with the details behind a click.

**The idea.** The song is on top. Under it is the row STYLE CONTROL of the keyboard, which behaves and looks like the real one (owner, 2026-12-26:
"waveform up top, buttons below", "as realistic as possible"). Then comes a mixer with one row for each instrument, as in a music program. From the top:

0. **Play here** (two radio buttons): **The style** (the notes of the file with an example of each chosen sound, at one tempo,
   with the volumes and places of the file and a little room) or **The original song** (the recording without the voice, `minus.py`: the switches and levels are for the style). After a conversion with Best quality, it is
   ready. For other songs, the model of Best quality takes the voice out: at once when the page opens on a computer with a graphics card that has this model, else when the user chooses **The original song**. The part that the user waits for comes first, and the
   style goes on until it is there. One line next to the two buttons says how far it is ("Taking the voice out: 3 of 14 parts ready"), and it goes away at the end. Two pieces of the song go over into each other in the last 50 ms before the bar line,
   and a loop goes over into the moment before its own start, so no piece starts or ends with a cut. A change goes on at once
   at the same place in the bar, and both are equally loud in each section. The page plays the style with the chords of the song. On the keyboard, the band follows
   the left hand of the player: there is no choice for this (owner, 2026-12-25).
1. **The song** (96 px high): its sound, with the letter and the name over each part, "A · Verse" (a click plays that button). A part where the band
   changes, for example where the drums start, is two parts. The piece of the
   chosen button is in the accent colour, and a line goes from it down to its button. The bars of the other buttons are strong (`--text-2`), and
   the rest of the song is faint (`--line`): the other verses and choruses, which have the same button.
2. **Change this piece** (at the right end over the song) opens the editor under the song: **Main A** or **Fill A** (for a letter), **Place in the song** (a list of all parts with
   their names and times; the parts in the picture of the song do the same), **Earlier / Later**, **Shorter / Longer**, **Beat 1**, the frame with two handles over
   the notes, **Restore A** (only after a change) and **Remove A**. Another part gives a letter the best 4 (or 2) bars of that part, and its fill goes
   with it if the user did not move the fill; a fill gets the bar that leads into the part. The piece then plays as a loop, and each change plays at once. Only now, a button with no content has a plus: a click adds its piece. Without a
   Main, its fill goes away too. A caution line shows when a fill or the break is inside a letter that the user changed (it repeats), or
   when two letters have the same bars. There is no mark "probably wrong": the doubt of the network does not predict the errors
   (13 marks on 108 Mains, 7 of them on correct ones, and 11 of 17 errors without a mark).
3. **The panel** (`panel.css`): the buttons, their shape, order, distances and names come from the drawing in the Owner's Manual of the PSR-SX720 (page 16) and from
   Yamaha's photos: ACMP, OTS LINK over AUTO FILL IN, INTRO I to III, MAIN VARIATION A to D, BREAK, ENDING/rit. I to III, SYNC STOP, SYNC START, START/STOP.
   One unit of the drawing (`--u`) gives all sizes: a button is 27 × 44 units, ACMP 20, START/STOP 38. The panel is dark in both themes, as the instrument.
   - **A button** is a moulded cap in a black cut-out: slate grey for the sections, light grey for the others (as in Yamaha's photos); a front edge that catches the light;
     an engraved sign. While it is pressed, the cap goes 2 px down at once: a short way, as on the keyboard (owner, 2026-12-26). It stays there
     as long as the user holds it (90 ms at least), and comes back in 120 ms. The cap, its sign and its lamp are one piece: they move with one transform.
   - **The lamp** is a flat bar, flush with the top of the cap: no notch, no shadow and no glow. The colours are those of the manual (page 61): **orange** is chosen or plays,
     **orange and flashing** (on and off, 0.5 s, no fade: it is a lamp) comes next, or its fill plays; **blue** has content; **off** has none. A section that waits
     flashes, and the one that plays stays orange until it ends.
   - A button with no content goes down too, and the line under the panel says "This style has no Intro II." OTS LINK, SYNC STOP and SYNC START switch
     their lamps, and the line says what they do with the keys of the instrument. A fill has no button, as on the keyboard: its Main plays it.
   - Under 58 rem the buttons are smaller; under 50 rem they are in two or three rows, in the same order.
4. **What a button does** is what the real one does (Owner's Manual, pages 59 to 61; Reference Manual, page 14). It acts when it goes down. While the style stands still, a
   section is only chosen, and **START/STOP** starts it; after an intro, the lamp of the Main that follows flashes. At the start Main A is chosen, as in Yamaha's photo.
   While it plays: an intro plays one time and goes to the Main; a Main repeats; the change is at once within the first beat of a bar, else on the next bar line; with
   AUTO FILL IN the fill of the new Main plays first; the Main that plays, pressed again, plays its fill; an ending stops the style, and pressed again it gets slower to
   its end (rit.); then the Main before it is chosen. ACMP off: only the drums play. SYNC START stops the style and waits; START/STOP starts it. All changes are exact to
   the sample (Web Audio, each piece is started ahead of time, and each time is on a whole sample: else the browser mixes two samples, and a Main loses its high tones in each round). A clock of 250 ms, and not the
   pictures of the window, starts what comes next: a minimized window has no pictures. 3 s after the last sound, the sound card rests. At a change, held notes stop and cymbals ring out over the next piece (`yamaha.piece`, `ring`): nothing
   is cut. A click on a part of the song above plays it at once: the short way to hear it.
   The four Mains are four different parts of the song, and one band that grows in small steps from A to D (`steps.py`; owner, 2026-12-28). When the song itself jumps from a quiet part to a loud one, the Mains between have fewer instruments or lighter drums; the line under an instrument
   says where it plays. A place that the user chooses has all instruments.
5. **One sentence** under the panel says what the chosen button does: "Main A is the verse without drums. It repeats until you press another button.", "Intro II plays 4 bars. Then Main A
   starts.", "Ending II plays 2 bars, with the last chord of the song. Then the style stops.", "Break is one bar of the song. Then Main A goes on." Each song fills all buttons with its own bars (EXPERTS, The buttons). So the words of the song (verse, chorus) and the words of the keyboard (Main, fill, break) are together.
   The intros and the endings have their own chords, so their sentence also says which chord to hold ("Hold G with your left hand.").
6. **Instruments**, the mixer: one row (64 px) for each instrument, with nothing behind a click. From the left:
   - **The switch**, the icon in the colour of the instrument, and the name. Off, on, and a new sound work at once, in the middle of a bar: only this instrument
     starts again, at the same place (`exchange`; owner, 2026-12-26). A row that is off has no sound and no level. The instruments of the style come first; the voice,
     which is off, comes last. Two rows never have the same name: the name says what the instrument is and what it does, "Picked acoustic guitar" (`names.py`).
   - Each target of the row changes under the pointer: the switch with its name, the sound, the handle and the groove of the level.
   - **The sound**: a field that opens a drawer, "Sound for Guitar": "Your song" and the 5 nearest sounds (the first one is chosen), each with **Listen**; the part of the
     style (**Part on the keyboard**); then all sounds of the keyboard, with a name field and the groups of the
     keyboard. The style goes on while the drawer is open, so the user hears each sound in it; the 5 nearest ones are ready before the click. **Listen** plays an
     example alone: the style is silent for that time. Under each name is what it is, in simple words ("Clean guitar with chorus"); a search by name also shows the group. An example
     plays the same 8 s of the song each time; one line says that the sounds of the keyboard itself are a little different, because Yamaha gives no recordings.
   - **The level**: a slider from 1 to 127; 100 is the automatic level of each instrument, so equally loud instruments have equal sliders. The groove is filled up to the handle, and the strong part of it shows how
     loud the instrument is now, in each motion mode: it is information, as the place in the song is. With the original song, which is one recording, it shows what the instrument plays at this place
     (`showLevels`; owner, 2026-12-29). A small mark is the automatic level: all instruments are equally loud there (EXPERTS). The handle finds the mark by itself
     when it is near; the arrow keys go step by step. The slider works at once, and the level stays with this song. **Reset levels** (quiet) shows only after a change.
   - **Where it plays**: an instrument that is on but not in each Main has a line under its name: "Only in Main B, Main D". One that is off says why: "You sing or play this part", "Has the notes of another instrument",
     "Not in the song: the sound of the other instruments", "The recording does not confirm this instrument", "The style has no free part for it".
   - **Each instrument of the song is on** (owner, 2026-12-29): when no other button plays it, Intro III or Intro II is the place of the song that has it (`variations.guests`). With more
     instruments than parts, those of one family share a part (`yamaha._share`). Off are only the voices, and what the recording does not have.
   - **Key** is at the right end of the heading.

   The user does not have to change anything here. A chosen sound and a level are for this song only: the next song
   starts with its own nearest sounds and equal levels (owner, 2026-12-25 and 26).

**Save or send** is the one button in the action bar, with the accent fill. It goes to "Save as" (4.18), the one place that saves and sends. The page keeps each change by itself. The chords of the song to print are with the lyrics (4.15). When fewer than
85 % of the bar lines were heard clearly, a caution line says where to correct beat 1. No Yamaha logo; Settings says that SongToMIDI is
not a Yamaha product.

A select is a native list with the height of the controls (48 px) and an own arrow. A small caption (14 px) is on the panel only.

### 4.17 History

**History** (quiet, in the header next to Settings, in every view) opens a drawer with the last 6 songs, the last used one
first: picture, title, artist and the date of the conversion, "Not saved" when no file of the song was saved, its storage, **Open**, **Show files** and
**Remove**. Under them, always: "SongToMIDI keeps the last 6 songs." (3 before 0.30.) The owner chose (2026-12-24): the button in the header, and to
keep the notes, the edits and the sound (about 6 MB a minute), not the full WAV files.

- **Open** shows the result, with all changes of the style.
- A result that the user did not save is here too: nothing is lost when the window closes. **Show files** shows only when a file is in its folder.
- **Remove** has **Undo**, no question. The files of the user are never deleted.
- During a conversion, **Open** is off, and one line says when it works again.
- A seventh song replaces a song that is saved, with no changes since then, first, then the song that was not used for the longest time. The same recording is in the list one
  time; an older copy stays when the user changed its style.
- When the disk is full and the history cannot keep a song, the result says so: "SongToMIDI cannot keep this song. Save the files now."
- The next start says one time when the last song was not saved, with **Open it**.

### 4.18 The result: Save as

SongToMIDI saves nothing by itself (owner, 2026-12-25). After a conversion, the notes and the sounds stay in SongToMIDI (the history, 4.17), and the
user chooses the files. One list, "Save as": a checkbox, the name of the file with its ending, and one line that says what it is for. It is on the
right side of the window, next to the tracks (from 1100 px); in a narrower window it is above them, because it has the main action. The Tab key
follows the same order.

| File | Ending | What it is for |
|---|---|---|
| MIDI file | .mid | For a music program, such as BandLab |
| Keyboard style | .sty | The accompaniment for the PSR-SX720 (the connected keyboard, or the one in Settings) |
| Lyrics with chords | .txt | To sing and play with the PSR-SX720 |
| MIDI file for Yamaha's app | .mid | Only for the app "MIDI Song to Style" |
| Score sheet | .musicxml | To read and print the notes in MuseScore |
| Recording | .mp3 | The original song, in time with the MIDI file |
| Instrument sounds | .wav | One audio file for each instrument, to mix or mute |

- **What is checked**: the last choice of the user. The first time: the MIDI file, and the style when the keyboard is known. A file that this song
  cannot have is not in the list (no instrument sounds after "Do not separate", no file for a keyboard with "I do not have one").
- **The keyboard** is not a choice here: the row says which one the style is for (4.19).
- **Save file** is the one main action, with the folder and **Change folder** next to it. This row is always in view, also in a low window. In a browser window with no folder picker, the user types
  the path.
- **After a save**, the row says "Saved", with a check mark. When all checked files are saved, **Show in folder** takes the place of Save. A saved style or
  sheet that the user changed after the save is not "Saved" any more, and a file that is gone from the folder is not either (the window looks again when
  it gets the focus). In another folder, the row says "Saved in Music".
- **Steps for the keyboard** and **Steps for Yamaha's app** show when that file is saved: a drawer with the steps.
- A problem shows under the buttons, with its sign and the next step. What was saved before it stays.
- Step 3 has the name **Save** while a result shows. It is off when the user has chosen another song: the result is then in the history.

### 4.19 The keyboard on the USB cable

The owner (2026-12-25): connect the keyboard at any time; the app knows which one it is, shows its files and its storage, and sends the style to it. A style goes
to the keyboard only with a click. The app shows all files, not only styles.

- **Found by itself.** SongToMIDI looks every 2 seconds. When a keyboard is there, its name shows as a button in the header ("PSR-SX720", with the icon of a
  keyboard), and it becomes the keyboard of the styles; Settings says "PSR-SX720 is connected." in place of the list. With no cable, the last connected keyboard stays, or the one that the user
  chose in Settings; when there was never one, the style gets sounds that all Yamaha keyboards have, and the style page says so. The sounds and the 5 nearest ones change at once, also in a list that is open, and one line
  says it. When the cable is out, the button goes away. There is no message and
  no setting.
- **Send to PSR-SX720** (secondary) is in the row of the keyboard style in "Save as". It
  needs no file on the computer. It says "Sending…" while it works (1 to 3 s). Then the row says "Sent", with a check mark, and one line says where the
  style is on the keyboard. After a change of the style, the button is there again. A style that was sent counts as saved in the history.
- While a keyboard is connected, **Steps for the keyboard** (the way with a USB flash drive) does not show.
- **The button in the header** opens the file manager of the keyboard (below).
- **The lyrics with chords** go to the keyboard in the same way (owner, 2026-12-26): **Send to PSR-SX720** in their row. They are a text
  file in the folder TEXT, with at most 42 characters on a line and only simple letters. One line says where they are: "touch MENU and Text Viewer".
- **The file manager (0.27, `keyboard.js`;** owner, 2026-12-26: "reminiscent to an actual file manager while maintaining the app's theme", "formatted as tiles and using
  right click to bring up edit options"**).** A dialog of 960 × 680 px. From the top: the name of the keyboard and Close; **Back**, the path (text) and
  **New folder**; at the side the folders of the keyboard, each USB flash drive, and their free space; the tiles; at the bottom one line that says what is here, what is selected
  or what happened, and at its right end "Right-click a file to copy, rename, move or delete it."
  - **One place for each function** (0.32; owner, 2026-12-26: "There are a lot of duplicated functions in the app, especially in the file manager"). The side has the folders of the
    keyboard, the tiles have the contents of one of them, and nothing shows in both. The window opens at STYLE. Withdrawn: the buttons at the bottom with the same functions as the
    menu, the menu on free space (New folder is a button, Ctrl+A selects all), the parts of the path as buttons, and the folders of the keyboard as tiles.
  - **A tile** (136 px or more) has a picture 56 px high, the name on 2 lines at most, and the size of a file. A folder is filled with `--accent-wash`; a file is a sheet
    with the sign of its kind (style, song). The selection is `--accent-wash` with a 1 px `--accent` line.
  - **A right click** selects the tile and opens the menu: Open, Copy to computer, Rename, Move, and after a line Delete…, with their keys. The menu key and Shift+F10 open the menu too.
  - **The selection** is the one of each file manager (COMP-58): click, Ctrl or ⌘, Shift, the arrow keys, Ctrl+A, Escape, and the first letter of a name. A double click or
    Enter opens a folder; **Back** and Backspace go to the folder above, never to the place that the user saw before; F2 renames; Delete deletes. The functions work for many files; the line says "2 of 5".
  - **Rename and New folder** put a field in the tile, as wide as each other tile, with the name selected and without the ending. Enter or a click next to it keeps the name; Escape does not.
  - **Move**: drag the tiles onto a folder or a place at the side (it gets a 2 px line); or choose Move, open the new folder and click **Move here**, as
    on the keyboard itself.
  - **Copy to computer** puts files in the folder for the files, and the line has **Show in folder**; it never replaces a file. **Delete** asks first, because the keyboard
    cannot bring a file back. The keyboard's own folders and the Expansion Packs have only Open. The dates do not show: the
    keyboard has no clock, so they are not true.
  - **Changes on the keyboard itself** (0.32; owner, 2026-12-26: "doing something in the keyboard's file manager does not instantly reflect on SongToMIDI's file manager"). A folder is
    read each time that it opens, and again when the user comes back to the computer: at the first move of the mouse, or the first key, after a pause of 1 s, and when the window
    gets the focus. The selection stays. The keyboard does not say that something changed, and its screen and keys stop for each look (EXPERTS). So SongToMIDI does not look
    while the user is at the keyboard, and not while the keyboard plays. A style that the user deleted there can be sent again.
- **Only what a real keyboard did.** Copy, rename, move, delete and new folder show for the models in `usb.PROVEN`: the PSR-SX720 (the check of the owner's keyboard,
  2026-12-26). Another model shows its files only. Withdrawn in 0.28.3: the automatic test of these functions.
- **Send to** never replaces a file: a second style with the same name gets a number. A style that the user renames, moves or deletes on the keyboard can be sent again.
- A problem shows where the user clicked, with the next step ("The keyboard did not answer. Switch it off and on, then try again.").

## 5. Signature moment

**The song opens into its instruments.** Until then the song is one waveform over the full width, 160 to 280 px high,
with the names of the tracks that come under it. When the first separated sound arrives, the waveform closes to a lane
and opens into one lane per instrument: each lane moves from the place of the song lane to its own place, 40 ms after the one above, on a
400 ms spring with damping ratio 0.85, and then fills with that instrument's real sound. It plays in full once per session; after 10 full plays (counted on this computer) it is a 150 ms
fade. Under reduced motion it is a 150 ms fade.

### Identity carriers

1. The app mark: three waveform bars that become two note blocks (audio to MIDI).
2. The multitrack view with the signature moment.
3. MIDI green on the one primary action.

### The wait shows the work

The conversion takes 1 to 20 minutes, and the user looks at it with nothing to do: too little demand (PSY-52). The fix is
the work itself: each result shows at the moment that it exists. There is no animation that fills the time (TELL-42).

| Wait | What the user sees | Where it comes from |
|---|---|---|
| Song download | A line that gets longer; then the sound of the song grows from the left | Bytes; the loudness of the song |
| Model download (one time) | MB, the time left from the real speed, and the tracks that come | Bytes; the choice of quality |
| Separate | The song opens into its tracks (the signature), and each track fills with its own sound behind the line | Each piece that the model returns (`live.LiveSound`) |
| Lead and backing vocals | The line goes through the Vocals track; then the track opens into "Vocals, lead" and "Vocals, backing", each with its own sound (the left and the right guitar: the same) | The model's own steps; the loudness of each part (`Stem.parts`) |
| Notes | Behind the line, the sound gives way to its notes; the note count goes up | The first draft of the note writer (`live.LiveNotes`); 84 % and 93 % of it were also in the final notes (2 measured songs) |
| Notes of more than one track | When the note writer hears some tracks in one go (left and right guitar; with Medium quality guitar, piano and the others), the line goes through all of them at the same time, and each note shows in the track that has most of its sound (`pipeline._passes`) | The same |
| Check and sort | The words say which check runs; then the final notes replace the draft | The stage of the note writer |
| Drums | "Finding the drum hits"; the line goes through the track, and behind it the sound gives way to the hits | Only the drum model runs on the Drums track, and it runs on no other track: `merge.plan` drops all other results. It hears the whole track with four networks, one after the other, so the place of the line is the part of this work that is done; the hits come from the first network (`notes._watch_drums`) |
| Work that is quicker than one look of the window (250 ms) | The line goes through the track one time, up to 800 ms, and then the notes show | The work is done: no lane goes from "waiting" to "done" with no line (`updateLane`) |

- **The same tracks to the end**: a lane opens into its parts when the split exists, 240 ms from the place of its track.
  When the tracks of the file are known ("Combine"), the lanes become these tracks ("Guitar, melody", "Other, strings"),
  so the result has the same list and no new names. This list comes before the beats and the sections are found (about 10 s for a song on a processor, 1 s on a graphics
  card): when a name is new, it stays for 700 ms at least before the result opens (not with Motion off). From 8 lanes on, a lane can be 28 px high to stay in view.
- **What happens**: the text under the time left says what runs and how far it is. The bar shows which steps are done and which
  come. No text says what a step is for or repeats what the bar shows (owner, 2026-12-25).
- **Only true words**: each `Step.now` key is one piece of work that runs at that moment. When the work changes (a model
  loads, the tracks go to the disk, the beats are looked for), the key changes. Do not name work whose result is dropped.
- **How far**: the time left, the time of day when the file is ready, and the count of the
  step (MB, or the place in the song). Both times stay until the end, also in the last minutes (owner, 2026-12-28). A step that takes longer than its estimate still has a time: half of the time that it is late (owner, 2026-12-26: the time must not go away). The times come from the measured speed of this run when there is one.
- **Motion**: the line moves to the place that the work reached, in about the time that the last piece took, and never past
  it (STATE-06). A new bar or note grows in 420 ms and is darker for 1.1 s, like wet ink. When no result comes, nothing
  moves, and no picture is drawn. The one sign that turns is the icon of the running step (2.4 s for one turn, STATE-41).
  Reduced: no travel and no growth. Off: the icon does not turn.
- A picture that cannot be made is left out. It never stops the conversion and never changes the MIDI file.

## 6. Components

Components (no gallery page yet; see section 14): button (primary, secondary, quiet, danger) in rest, hover, pressed,
focus and busy; text field; radio row with a time and a description; result row; song header; step indicator; lane
(waiting, waveform, writing, notes as blocks); switch ("Show score sheet", "Large text"); score sheet; progress bar in
5 parts; Settings drawer; dialog; inline message (error, caution).

Added for crash safety and updates:

- **Start notice** (Song view, under the title): surface-1, 1 px line border, `--radius-control`. One row: one sentence and at
  most one action. "SongToMIDI closed before <song> was finished." with **Convert it again**; the result of an update. It
  shows one time and has **Close**.
- **Version and update** (Settings, last group): "SongToMIDI 0.26.0", one status line, and one secondary button
  (**Check for updates** or **Install update**). It is not an accent fill: the main action of the view keeps it.
- **Close dialog**: "Close SongToMIDI" while a conversion runs. **Keep converting** has the focus; **Stop and close**
  is the danger button.
- **Now note** (Making view, under the progress bar): a caution line when a step sends no report for 60 s or takes 2.5 times
  its estimate. It tells the user to wait, and when to click **Stop**.
- **Closed screen**: the page after the app closed in a browser tab, or after another window took over. One sentence, for example
  "SongToMIDI is closed. You can close this window." The sound stops, and nothing behind it can be reached.
- **An update or a repair that does not start**: the text shows where the user is. In the Song view it is a start notice; from another
  view, Settings opens at the version, which has the text and the button.

Added for the search:

- **Search states** (Song view, the message line above the results): nothing while results come in under 600 ms;
  "Searching…" after 600 ms; "The search takes longer than usual. SongToMIDI waits for the answer." after 7.6 s.
  From the first letter, the 10 most-played songs show at once, the most-played one first (`popular.py`: a list in the app, no request; owner, 2026-12-26). The full
  search starts after a 180 ms pause. It has the same order, so it only puts in songs that the list does not have. A new search cancels the request of the one before.
- **A pasted link** opens at once, with no Enter: also with no "https://", or with words around it.
- **Listen** (result row, last column; also next to each sound in 4.16): a quiet button, 120 × 48 px, play icon and "Listen"; "Loading" with the busy
  icon until the first bytes of the sound are there (the first 3 songs, and the song under the pointer, are asked before the click); "Stop" with the stop icon in `--accent-text` while it plays, and the length
  column shows "0:12 / 6:31". One song plays at a time. The sound stops at the end, on **Stop**, on a choice, when
  the song leaves the list and when the Song view closes. A file on this computer has no Listen button.
- **Source tag** (result row, before the artist): "Video" or "SoundCloud", 1 px `--line-strong` border,
  `--radius-mark`, label size. An official recording has no tag.
- **Search more places** (under the results, quiet button): the wide search of
  YouTube and SoundCloud. When the quick search matches nothing well, the wide search starts by itself.
- **No match** (message line): "SongToMIDI found no song for “<words>”." with what to do next, and up to 3 quiet
  buttons "Search for “<other spelling>”". Close matches only: "These are the closest results. If your song is not
  here, paste a link to the song, or open an audio file." A result that matches no word is not shown.

## 7. Layout

Header 64 px: the app mark and name (link to the Song view), the step indicator, the connected keyboard (4.19), **History**, **Settings** (icons only under
800 px).

The layout grid (LAYOUT-23). Page margin 24 px, 8 px unit, one column.

| View | Width | Content, from the top |
|---|---|---|
| Song | 880 px | Title at the display size, label, one row with the search field and **Open an audio file**, results |
| Quality | 880 px | Picture and title; 4 qualities; **Convert song** |
| Making | 880 px; from a 1100 px window the full width to 1600 px | Picture, title and **Stop**; the time left at the display size and the time of day, what runs, the progress bar; lanes |
| Keyboard style | as Making | Title and **Keyboard**; the panel; the song; what the button does and **Change this piece**; the editor (when it is open); instruments; sounds, volumes and key; **Save or send**, always in view |
| Result | as Making | Picture, title and **Convert another song**; Tracks with tempo, time and key, and the notes left out; on the right side "Save as" (4.18), in a window under 1100 px above the tracks; score |

**Progress bar.** One bar in 5 parts (2 : 4 : 4 : 2 : 2, near the real share of the time), each with the word of its
step under it. It is the only progress bar (STATE-05). "Do not separate" has 4 parts. A failed part has the danger colour
and its icon, and the time left goes away.

**Lanes.** Name, plot, result. The result column shows results ("804 notes", "Silent"). The lane that is in work has the line. The columns are in rem, so that they grow with Large text.

**A low window** (lower than 640 px, for example 960 × 490 on a Full HD screen at 200 %): header 56 px, display text
at 28 px, picture 48 px, smaller gaps, lanes from 28 px. The controls keep 48 px.

Tested at 768 × 380, 960 × 490, 1093 × 555, 1120 × 760, 1160 × 780 (large text), 1536 × 816 and
2560 × 1380 with no sideways scroll.

## 10. Voice

### Voice chart

| | Write | Do not write |
|---|---|---|
| Tone | Plain, exact, calm | Excited, cute, apologetic |
| Times | "About 4 min on this computer (estimated)" | "Fast", "a moment" |
| Errors | What happened, then what to do | "Oops", "Something went wrong" alone |
| Dashes | Closed en dash for ranges only ("1–2 min"); no dash in sentences | Em dashes |
| Case | Sentence case everywhere | Title Case |

### Action-label list (COPY-46)

| Verb | Meaning | Not confused with |
|---|---|---|
| Convert song, Convert another song, Convert it again | Start a conversion, or go to the start of the next one | Save: a conversion writes no file of the user |
| Save file, Save files | Write the chosen files in the folder of the result | Convert |
| Save or send | Go from the style page to "Save as" | Save file |
| Show in folder, Show files | Open the folder with the file selected | Open |
| Open, Open it, Open an audio file, Open the log file | Show it in SongToMIDI, or in the program for it | Show in folder |
| Change folder, Use this folder | Choose where the files go | Save file |
| Choose another song | Go back to the search after a problem | Convert another song (from the result) |
| Send to <keyboard> | Put the style on the connected keyboard | Save file: a file on the computer |
| Steps for the keyboard, Steps for Yamaha's app, Get the app | Show the steps with a saved file; open Yamaha's page | Save file |
| Stop, Stop and discard, Stop and close, Keep converting | End the conversion, or not | Close |
| Try again, Search again, Check again | Do the same step again after a problem | Convert it again |
| Search more places, Search for “<words>” | Search YouTube and SoundCloud, or with other words | Search again |
| Listen, Play, Stop | Start and end a sound | Stop (the conversion): it is next to the title, and it asks |
| Edit, Change this piece, Done, Earlier, Later, Shorter, Longer, Restore <button>, Remove <button> | Edit one button of the style | Remove (a song in the history) |
| Remove, Undo | Take a song out of the history, and bring it back | Remove <button> |
| Print score, Print chords | Open the page to print | Save |
| Check for updates, Install update, Repair SongToMIDI | Change the program itself | Try again |
| Close | Close a drawer or a notice | Stop |

## 11. Design record

### 11.1 The design plan

The plan is sections 4.1–4.6 and 5. Era of each field: palette 2026 (current recording programs), face 2025
(Atkinson Hyperlegible Next), alignment and radius from Windows 11 26H2 and macOS 27, space scale 2026, signature 2026.

### 11.2 Three directions

Direction A is built. B and C are drawn on one key screen (a conversion in progress) in `design/directions.html`, with
their signature animations, for the owner's choice:

| Field | A: Multitrack (built) | B: Score sheet | C: Mixing desk |
|---|---|---|---|
| Palette | Neutral, MIDI green, six instrument colours | Paper oklch(0.972 0.010 90), ink oklch(0.200 0.010 260), red marks oklch(0.530 0.190 28) | Dark grey oklch(0.205 0.006 250), amber oklch(0.800 0.140 75), instrument caps |
| Face | Atkinson Hyperlegible Next | Newsreader titles and names, Atkinson Hyperlegible Next text | Barlow Condensed names and numbers, Barlow text |
| Alignment | One 800 px column | Full-width staves, wide margins | Seven vertical channel strips |
| Radius | 4, 10, 18 px | 0, 2 px | 4, 6, 8 px |
| Space | Low density | Low density | Medium density |
| Signature | Song lane opens into tracks (400 ms) | Notes are engraved on each staff (400 ms) | Faders and tracks rise per strip (400 ms) |
| Seen as | Near | Furthest | Further |

Avoid–seek: A avoids a step wizard of cards and seeks the lane list of a recording program. B avoids an old-paper
texture and seeks a modern engraved score. C avoids imitation metal and glowing lights and seeks the flat strips of a
current digital desk. All three come from the music domain: none is a far source (PROC-60).

**Chosen: A, Multitrack** (the owner, 2026-12-20, in the same session as the drawing, not after a break with 3 judges as
PROC-59 asks). The staff of B stays as a user option inside A's design language (4.14).

### 11.3 Twin test

Not done yet: it needs current AI tools of 2 makers. Known structural match: a stepper and a centred column are also
what a generator makes for "a 3-step converter"; the reason to keep them is the standard pattern for a linear task
(TELL-76).

## 12. Design brief for the agent instructions

See `CLAUDE.md`.

## 14. Deviations from HighBar

- PROC-59: the owner chose in the same session, without a panel of 3 judges.
- Component gallery: not built yet. Until it is, the test page (`tools/build_test_page.py`) shows each component in
  its states along the four views.
- MOT-06: the signature spring overshoots 3 % (damping 0.85); MOT-06 allows it on the signature moment only.
- MOT-38: a theme change is not instant. The elements still change with no transition of their own; the window fades as one
  picture, so the change is even. The owner found the instant change jarring. Off keeps it instant.
- PROC-39, PLAT-41: the tokens are in one CSS file, with no DTCG source and no cascade layers. One page of one app uses them.
- TELL-01, TELL-03: the panel of the keyboard has soft gradients and light around its lamps (`panel.css` only). It is the picture of a real instrument, as real as
  possible: the owner's words. All other controls stay flat.
- COMP-05: the buttons of the panel act when they go down, as on the instrument (owner: "it should both look and feel like the real thing"). WCAG 2.5.2 allows it for
  the picture of a keyboard: the down event is essential. Nothing is lost by a wrong press. In the
  file manager, a click selects a folder and a double click opens it, as in each file manager. Its functions are in the menu of a right click only (owner: "using right
  click to bring up edit options", and no function in two places); a line at the bottom says so, and the keys do the same.
- SPACE-11: the unit `--u` of the panel changes with its width, because the panel keeps the proportions of the instrument.
- CALM-22: the lamp of a button that waits for the next bar flashes, as on the keyboard. Reduced: a steady light.
- DATA-22: the notes in the editor have the colours of the instruments and no names: the picture shows where a piece starts and ends.
- COMP-66: the list of keyboards has 18 entries and no search field: they are model numbers in families.
- PLAT-08: the header moves by the width of a scroll bar when a long view opens. A fixed gutter leaves a light strip next to a drawer.
- COMP-28: Settings has no search and no Reset per setting. It has 6 groups in one drawer, each with its value in
  view; a search would add a field that no user needs.

## 15. Decision log

| Date | Decision | Reason |
|---|---|---|
| 2026-12-28 | The bar lines also listen to the snare, and a count that moves half a bar and later moves back needs clear bar lines. The style has the tempo of its Mains, its endings get slower where the song does, and its guitars bend. No new control | Owner: "Make sure style parts follow the beat, time signature and everything else about the original song very accurately". In 160 marked songs, the bar lines were wrong in 25 (now 21), and 11 of 58 styles of Yamaha slow down in an ending, 44 have bends |
| 2026-12-28 | All tracks of the MIDI file are equally loud too, and the loudness table of the style is measured again: pianos were 6 dB too loud. No new control | Owner: "I thought I told you to auto-level the instruments so they have the same relative volumes" |
| 2026-12-28 | A bent, slid or shaken guitar string is a pitch bend in the MIDI file, in addition to its notes. No note is joined or removed. No new control | Owner: "how does the app handle guitar pitch bends/hammers/slides … without compromising anything" |
| 2026-12-28 | The singer sings one note at a time: a pitch meter chooses the notes of the voice (`singer.py`). The recording itself says the chords too, not only the notes (`chordnet`). Medium: "A few more wrong notes. The sound of guitar and piano is less clean." | Owner: "Solve the rest. Find more issues that hinder accuracy". Only 42 % of the written time of the voice was the note of the singer, and each wrong chord moves all notes of a bar of the style |
| 2026-12-28 | Each part of the style is confirmed with the recording before the user sees it: the separated track that has its sound, a table of 20 instruments, and the whole band. A part that is not confirmed stays in the MIDI file and is off in the style, with the reason next to its name | Owner: the user must not have to tell the app to correct each song. Measured on 96 songs: 84 % of the names are right (0.41: 74 %) |
| 2026-12-28 | The bars of a Main are equally loud, no intro, break or ending has a silent bar, the drummer leads into the Main after a break or an intro that stops, and Intro I takes 20 s at most, Intro III and Ending III 27 s | Owner: "can one part be quiet in the beginning then gets more busy at the end and gets quieter again when it loops back". 24 % of the Mains of real recordings had more than 2 dB between two bars |
| 2026-12-27 | A double click is one click: the second press, at the same place and less than 0.5 s after the first, does nothing when the first one changed the screen (`app.js`, `press`) | On the next page, the second press silently chose another quality, or it closed the drawer that the first one opened. Users of 40 to 60 years double-click |
| 2026-12-27 | A song without lyrics in LRCLIB has no row for them any more, and "Save file" becomes "Show in folder" when the other files are saved (4.18). A song of the history whose own file is gone is converted again from the copy in the history (4.17) | Independent review: two dead ends |
| 2026-12-27 | The bass of a song is what is loud in the Bass track, one note at a time (`merge._one_bass`), and more drum hits count in the Drums track (`notes.drum_hits`) | Owner: "This app should be of astonishingly high standards and very high accuracy". In 5 of 24 test songs, a soft leak of the voice or the strings was the bass |
| 2026-12-27 | SongToMIDI checks the buttons of each song by itself and chooses again until none is silent. The rules are tested on 1,339 songs | Owner: "you only tested 22 songs" and "the app is supposed to do that, not you" |
| 2026-12-27 | All notes of the MIDI file and of the style are on the beat, a song has one speed, and strings sound on the beat on the style page | Owner: "why is everything not playing on beat". In live songs the count changed between two speeds, and the note writer hears strings and horns late |
| 2026-12-27 | A Main is 4 bars (2 in a slow song) in which the same band plays all the time, and the four Mains are the usual bands of the song, from the smallest to the fullest. A fill is the last bar of its Main with the drum fill of the song (4.16, EXPERTS). Withdrawn: phrases of 8 bars, the parts that differ the most, the whole bar before a Main as its fill | Owner: "when it loops, it starts quiet and gets busy again and again", "their fills sound so random and do not transition well into the main", about Desperado |
| 2026-12-27 | An instrument that the recording does not confirm, or that only leaked from the others, is off at the start, and its line says so ("The recording does not confirm this instrument"). The user can switch it on (4.16, `instruments.py`) | Owner: "why is it assigning a completely different instrument compared to the original song?" |
| 2026-12-27 | The line goes through the Drums track too, and through each track whose notes come between two looks of the window (5). Withdrawn: all the drum hits at once with no line | Owner: "the drum track never gets a cursor playhead go through it" |
| 2026-12-27 | The note writer hears a left and a right guitar in one go, and with Medium quality guitar, piano and the others in one go: the line goes through all these tracks together (5). The voices model hears four short pieces first; in a song with one singer, the long split does not run | Owner: "find out if there are any inefficacies, bottlenecks and system resource hogs. make the guitar, piano and strings more accurate". Measured: EXPERTS |
| 2026-12-27 | The original song is the recording without the voice, taken out with the model of Best quality from the sound with full quality, for each song also when another quality made its notes (`minus.py`, 4.16). Two pieces go over into each other, and a loop into its own start. Withdrawn: the new mix of the instruments (`remix.py`, 0.31 to 0.34) | Owner: "still sounds absolutely horrendous. Make it sound like a clean professional karaoke minus one". Gates and levels make the faults of a separation easy to hear |
| 2026-12-27 | A Main keeps the phrase of the song with its chords, and the keyboard moves each instrument evenly (`stylefile._high_key`); the phrase that gives the most of the song back is chosen | Owner: "When the app chooses a main variation that has more than one chord being played from the real song, is that accurate?" Measured: EXPERTS |
| 2026-12-26 | The buttons of the style are the song itself: whole phrases for the Mains, the bar before each one as its fill, the intro and its end, the last bars with the last chord of the song, a real break (4.16, EXPERTS). Withdrawn: one bar of drums as Intro II, the last chord alone as Ending II, a fill with the groove of the Main and a made roll | Owner: "I want it to sound like an actual real song, not a soundboard stitching random clips together". 44 % of the notes in the fills were not in the song |
| 2026-12-26 | While SongToMIDI splits the instruments into parts, the line goes over each track that it splits: first the guitar, then the vocals (5). The words of Combine say that melody and chords are split | Owner: "The cursor is going through vocals to split them into parts, when done other stems have also been split" |
| 2026-12-26 | Each quality says which tracks it makes and how clean they are, with measured numbers behind it (EXPERTS, How exact) | Owner: "The quality descriptions are not even close to being accurate" |
| 2026-12-26 | Each song fills all buttons: Intro II (one bar of drums), Intro III (another start), Break (the band stops, the drums go on), Ending II (the last chord) and Ending III (a longer way to it). The mixer names only the Mains where an instrument plays (4.16) | Owner: "I have never seen the app fill in intro II, III, break, ending II, III with any song". 57 of 62 real styles have all of them |
| 2026-12-26 | Each function has one place. Withdrawn: the buttons at the bottom of the file manager, the menu on its free space, the path as buttons and the folders of the keyboard as tiles (4.19); Save style, Send to, Send lyrics and Steps for the keyboard on the style page (4.16); Choose another song in the Quality view; Go to score sheet; Show lyrics when the score sheet shows | Owner: "There are a lot of duplicated functions in the app, especially in the file manager" |
| 2026-12-26 | The file manager looks at the keyboard again when the user comes back to the mouse, never by a clock (4.19) | Owner: "doing something in the keyboard's file manager does not instantly reflect". A look every few seconds would stop the screen and the music of the keyboard each time |
| 2026-12-26 | The original song is a new mix of its instruments: open only while they play, less echo and noise, equally loud (`remix.py`, 4.16). Withdrawn: the recording minus the voice (0.30) | Owner: "still sounds like dogshit, the style sounds more professional" |
| 2026-12-26 | Each instrument of the song is in the style when there is a free part: also one with few notes, and a Main moves to the bars where it plays. An instrument that is off says why (4.16) | Owner: "Save page separated a lot more tracks than the edit page detects" |
| 2026-12-26 | The original song is the recording without the voice, as a minus one (`audio.without_voice`, 4.16). Withdrawn: the recording with its voice (0.29) | Owner: "should not include the voice", "a clean, polished minus one" |
| 2026-12-26 | No choice of the keyboard on the style page and in "Save as": it is found by itself (4.19). Withdrawn: the lists there | Owner: "the page should just automatically detect the keyboard" |
| 2026-12-26 | The page, the drawers and the file manager keep the place of their scroll bar (`scrollbar-gutter`) | Owner: "every elements on the app moves when the scroll bar appears" |
| 2026-12-26 | The BPM is one number when the song keeps its tempo within 8 %, else "92 to 118 BPM". Withdrawn: "at the start (the tempo changes in the song)" | Owner: "Why does a lot of the songs say the tempo changes" |
| 2026-12-26 | Each instrument is as loud as the others in each section, and the switch of one changes no other one; all sliders start at 100. Withdrawn: one volume for the whole style, which depended on all instruments; the volume of the keyboard's mixer on the slider (4.16) | Owner: "the instruments should have the same relative volumes", "why when enabling an instrument changes every other instrument's volume?" |
| 2026-12-26 | The original song is the recording itself (4.16). Withdrawn: the separated instruments that are on | Owner: "it sounds reverb-y, echoey, does not sound clean and professional" |
| 2026-12-26 | An instrument that never plays is off at the start, and a line says where the other ones play (4.16) | Owner: "Why is there an enabled instrument but never plays?" |
| 2026-12-26 | Back in the file manager goes to the folder above (4.19) | Owner: "should not be an undo button" |
| 2026-12-26 | Main A to D are 4 or 8 bars in which the band stays the same: a verse without drums and a verse with drums are two buttons. A fill leads back to the groove of its Main, and an ending goes to the chord of the key, which rings and dies away (EXPERTS, Sections). Withdrawn: whole parts of up to 32 bars (0.20) | Owner: "find consistent parts of the song in different variations that i can play along with", "main variation A includes 2 verses, verse 1 without drums and verse 2 with drums", "Ending parts always end abruptly". In 39 styles of Yamaha keyboards a Main has 2 to 8 bars |
| 2026-12-26 | The lamps are flat and flush, a button moves 2 px, and both are one piece (4.16). Withdrawn: the notch, the glow, 4 units | Owner: "should look flush against the top surface of the button. The button presses way down too much" |
| 2026-12-26 | A new sound starts at once while the style plays (4.16). Withdrawn: the style stops when the list of sounds opens, and a change on the next bar line | Owner: "Changing instruments should not stop playback" |
| 2026-12-26 | Names of tracks as on the mixer of a studio: "Strummed acoustic guitar", "Backing vocals" (`names.py`). Withdrawn: "Guitar · acoustic guitar 2" | Owner: "Have more fitting names" |
| 2026-12-26 | Songs in English and in the languages of the Philippines first, then Spanish; no songs from India in the suggestions. Withdrawn: the language of the computer decides | Owner: "Let's prioritize english, tagalog, filipino, maybe ilocano and spanish too" |
| 2026-12-26 | "Edit" for the way to the style page, "Print chords" for the lyrics with chords. Withdrawn: "Listen and change", and the page with the bars and chords of the style | Owner |
| 2026-12-26 | The 10 most-played songs from the first letter, from a list in the app, the most-played one first. Withdrawn: YouTube Music's own list under its search field as the first answer, and "never replaces the quick rows" (6) | Owner: "The suggested songs show weird songs. the suggestions should update instantly, even after the first letter. Top 10 songs based on popularity". Measured: for "y", YouTube Music gave songs of artists with "y" in the name |
| 2026-12-26 | The panel acts as the real one: a section is only chosen while the style stands still, a button acts when it goes down and stays down, rit., SYNC START; light caps for ACMP, OTS LINK and AUTO FILL IN (4.16). Withdrawn: a click on a section starts the style | Owner: "The keyboard's style control buttons are not accurate when pressing, it should both look and feel like the real thing" |
| 2026-12-26 | The files of the keyboard are tiles in a file manager with a right click menu (4.19). Withdrawn: the drawer with the list | Owner: "a panel reminiscent to an actual file manager while maintaining the app's theme … formatted as tiles and using right click to bring up edit options" |
| 2026-12-26 | Quality: one blunt line for each choice | Owner: "have a blunt, concise, direct, short description of each quality" |
| 2026-12-26 | The files of the keyboard: copy to the computer, rename, move, delete and new folder, after a test that SongToMIDI does by itself (4.19). Withdrawn: "No file is deleted" | Owner: "how to get the same level of control as the keyboard's file manager", "wat about delete and copy? can you make it automatic so it does everything by itself" |
| 2026-12-26 | The style page: the song on top, the panel under it with real-looking buttons, then a mixer with a switch, a sound and a level slider for each instrument. Withdrawn: "Sounds, volumes and key" behind a click, the typed volume that stayed for a sound in each song, the names of the parts under A to D (4.16) | Owner: "waveform up top, buttons below", "as realistic as possible", "layout like daw without being complicated", "Level sliders, instrument selections and toggles" |
| 2026-12-26 | All instruments of a style are equally loud while they play. Withdrawn: the balance of the recording | Owner: "Auto adjust levels to be relatively the same (no loud or quiet instruments)" |
| 2026-12-26 | Lyrics with chords: in the result, on paper, as a text file, and on the display of the keyboard. The words come from LRCLIB, only when the user wants them (4.15) | Owner: "option to show chords with lyrics like ultimate guitar", "Import to keyboard the lyrics with chords" |
| 2026-12-28 | "Ready at about …" stays until the end. Withdrawn: only when 2 minutes or more are left. On a quick computer that hid it at the end of the separation | Owner: 'it looses the "Ready at about... " message again after the separation process' |
| 2026-12-28 | The song corrects its own notes and bar lines: a note that the note writer is not sure of, and that is missing each other time that its instrument plays this bar, goes away; the same music has the same count. Withdrawn: the check of second strikes in the sound (2026-12-24), which removed right notes too | Owner: "fix the weak stuff". Measured on 10 complete songs: 19 % fewer wrong notes, F1 better in all 10. Bar lines: 51 of 102 songs of other genres are right, not 47; pop 95 of 100 as before |
| 2026-12-28 | The Mains come from the bars in which the note writer is the surest | Owner: "fix the weak stuff". In one song, 87 % of the notes of some bars are right and 25 % in others. In the Mains of 11 songs, 62 % are right now, not 55 % |
| 2026-12-28 | **Listen** uses the download of a conversion. Withdrawn: the stream of YouTube passed on to the player | Owner report: listening to a suggestion never works. YouTube refuses a request for the whole sound at once, and each player asks so |
| 2026-12-28 | **Listen** starts with the first bytes of the song. SongToMIDI asks YouTube about the first 3 songs, and about the song under the pointer, before the click. Withdrawn: the wait for the complete file | Owner: "the loading time when listening on the suggestions are way too slow". Measured with a stand-in for YouTube: 0.2 s after the click, before 4.4 to 6.4 s |
| 2026-12-28 | Main A to D are one band that grows in small steps, as in the styles of Yamaha keyboards. Between two parts of the song that are far apart, the fuller one plays with fewer instruments or lighter drums. The intros, the break and the endings fit to the Mains beside them, and each instrument stays near its pitch over one chord (4.16, EXPERTS). Withdrawn: four Mains that differ the most, each the best piece of its own part | Owner: the changes to, from and between the parts are distracting and jarring, from an easy quiet part to a busy loud part. Measured: 13 to 15 % of the steps went the wrong way, and in 28 to 34 % an instrument or the groove was exchanged; now 0 and 3 % |
| 2026-12-28 | Each Main is another part of the song: never the same bars two times, always a verse and a chorus, and the same music at another place is not another part (4.16, EXPERTS). Withdrawn: two or three Mains of the same bars, with fewer instruments or lighter drums | Owner: "why … do all main variations [have] the exact same part of the … song". Measured on 91 songs: 23 to 45 % had two Mains of the same bars, now 0 %. The steps between the Mains stay small |
| 2026-12-28 | The parts are shorter: a Main 12.5 s at most (before 17), Intro I about 8 s (before 13), Ending I about 8 s (before 11). An intro that is none in the song starts with one instrument alone, and no intro starts with a hit. The strings of a guitar ring as long as in the recording. Each part of the song has the letter of the Main that comes from it. No new control | Owner: "no surprise loud instruments at the beginning of intros? intros sound like intros rather than main? i don't have to wait 11years for a part to loop? … why … do guitars cut off randomly" |
| 2026-12-29 | The parts follow each other with chord steps that the song itself makes: the Mains, the fills, the break and the endings are chosen for it, and Main A for Intro I. An intro that is none in the song has other music than the Mains. A song of an older version gets the longer guitar notes when it opens. No new control | Owner: "why the … do you keep leaving unresolved problems". 1 of 5 changes between two Mains, and 1 of 4 changes to a fill, had a step that the song never makes; now about 1 of 10 and 1 of 8 (EXPERTS) |
| 2026-12-29 | An Intro III with the music of a Main is an intro because the band comes in slowly: one instrument, a second one, and the whole band in the last quarter. No new control | Owner: "JUST … SOLVE THEM", about the intros that still sounded like a Main |
| 2026-12-29 | SongToMIDI listens to its own style before the user does: it makes each join between two buttons as sound, and chooses the Mains, fills and endings that join best. The last beats of an intro or the break can be played by the Main that comes next. A part starts on its beat 1 with its own chord, and the drums play on softly where the song has none. No new control. Withdrawn: one drum bar again and again (0.52, never released) | Owner: "make the transitions … sound as one", and "I don't want to keep telling you to fix a … song, either you figure it out for all songs or the app figures it out itself". Measured on 1,359 songs (EXPERTS, The joins) |
| 2026-12-29 | Each instrument of the song is on at the start, and a button plays it. The live levels move in each motion mode, and also with the original song (4.16) | Owner, about Leader of the Band: "detected instruments turned off by default?? Level slider does not show live levels??" Windows with its animations off is reduced motion, and the levels stood still there |
| 2026-12-26 | The time left never goes away. Withdrawn: the name of the step in its place when a step is late | Owner: "Eta goes away after separation process" |
| 2026-12-26 | The style page has the panel STYLE CONTROL of the keyboard, with its names, places and lamps. Withdrawn: the own row of buttons with a picture of the sound, "Repeats while you play", and a button for each fill (4.16) | Owner: "Make the keyboard style page reminiscent to the actual keyboard with correct buttons, placements, namings", and the questions "Breaks vs fills? prechorus vs chorus vs mains?" |
| 2026-12-26 | A fill ends with the crash that lands on the Main, the band goes on in a fill, and nothing is cut at a change (4.16) | Owner: "Fill transition to mains are not very smooth, it's jarring". 45 of 66 fills in 22 real style files do this |
| 2026-12-26 | From the style to the original song at once, at the same place, equally loud (4.16) | Owner: "make the switch instantaneous instead of starting over from the beginning" |
| 2026-12-26 | The nearest sounds come from all sounds of the keyboard. Withdrawn for the style file: standard sounds only | Owner: "check the installed sounds for a more accurate nearest sound estimation and selection" |
| 2026-12-26 | "Melody" and "chords" only when there is a tune over the chords; else the guitar is one part | Owner: "The melodies and chords overlap" (The Boxer). Of the notes in the old melody part, 25 % were a melody |
| 2026-12-25 | Nothing is saved after a conversion. The result shows "Save as": 6 kinds of file, each with one line that says what it is for (4.18). Withdrawn: the style file that saves itself, "Files to keep" and the folder in Settings, the block "Play it on a Yamaha keyboard" | Owner: "Do not automatically save the file(s) after track conversion. Have options as to what file it should save as" |
| 2026-12-25 | The keyboard on the USB cable: found at any time, sets the model, shows all its files, and takes the style with one click (4.19) | Owner: "I want to be able to plug in the keyboard to my pc, the app recognizes it and just transfer the style to the keyboard directly from the app" |
| 2026-12-25 | The band follows the left hand of the player, always. Withdrawn: the choice "Chords on the keyboard" and the style with automatic chords (4.16) | Owner: "I dont want automatic. I play however i want" |
| 2026-12-25 | "Play here: The style, The original song" (4.16). Withdrawn: "Listen to: Your style, The recording" | Owner question: "what are these for" |
| 2026-12-25 | "Save as" is on the right side of the result, the tracks on the left (4.18) | Owner: "put the save as options panel on the right side of the screen" |
| 2026-12-25 | Texts that repeat are gone: what each step is for, the next step, the result under each finished step, the help under the sounds. A track has a comma in the window ("Vocals, lead") | Owner: "Do not add extra/unnecessary/redundant/obvious info/texts"; HighBar audit (`highbar-audits/`) |
| 2026-12-25 | A to D have the whole verse, chorus and so on (up to 32 bars), and the intro and the ending are complete. The file for Yamaha's app has the whole song. Withdrawn: sections of 4 or 8 bars | Owner: "Make yamaha's app use all the bars, just like in SongToMIDI". A button now plays the chords of the song, so a half verse has the wrong chords for the second half |
| 2026-12-25 | SongToMIDI writes the style file (`.sty`) itself, with the chords of the song in each button; the player can also choose **From your left hand**. Yamaha's app is the second way (4.16) | Owner report, with the page and Yamaha's app next to each other: "completely different". In a style from the app, a Main stays on one chord: 70 % of its notes had another pitch in 6 test songs (EXPERTS, The style file) |
| 2026-12-25 | Withdrawn in 0.21 (nothing saves itself): the style file is saved with the MIDI file when the keyboard is known; the style page is for changes only | The owner: "I shouldn't have to verify, confirm, adjust, or edit anything" |
| 2026-12-25 | Withdrawn in 0.20: an intro and an ending have 8 bars at most (and up to 2 bars where the last chord rings) | The owner: Yamaha's app takes only a few bars for each section. Its own examples have 2 to 6 bars, a style course says 1 to 8 |
| 2026-12-25 | A fill has the instruments of its Main; a Main has no crash on its first beat; all sections are in the key of the song | A Main repeats, and its fill also plays inside it; Yamaha's app has one key for the intro and the ending |
| 2026-12-25 | The Quality view fills itself for the song that the window shows, also for a song from the history. A start that waits for the downloader ends when the user goes to another view. A volume that the user types is not written over. The last of two quick choices counts (the keyboard, a song, a file) | Audit of all functions: before, step 2 was empty or had the wrong song after **History**, and a late answer could replace a newer choice. Each case has a test (`tools/page_test.cjs`) |
| 2026-12-25 | Withdrawn: the tokens for a popover, for 48 px of space and for label tracking, and the second copy of the reduced-motion values | No rule used them. `data-motion-effective` alone says which motion applies (index.html sets it before the first paint) |
| 2026-12-24 | The page behind Settings and the dialogs gets darker in 300 ms, and a theme change is one 300 ms fade | Owner report: both changes were instant and jarring. The scrim had no transition; the theme had none by rule (MOT-38) |
| 2026-12-24 | "By Michael Lucena" under the version; **Repair SongToMIDI** is a group of its own, with one text | Owner request, and the owner's question what the button is for: its name alone did not say it, and one click closes the app |
| 2026-12-25 | **Part of the song**, **Restore** and a caution line for overlaps in the editor (4.16); Mains without a fill inside | Owner: "What if the intros, mains and fills are wrong? What if a section overlaps with another?" Before, another part of the song needed many clicks on Later, and 25 % of the Mains had a drum fill inside |
| 2026-12-25 | The style page plays the style with the chosen sounds; the recording is the second choice. The buttons A to D say which part of the song they are; the wedge "louder" is gone, because the order is now verse, pre-chorus, chorus, bridge | Owner: "Listening to the result plays the instrumental, not with the changes made with the sound". The sections were not accurate enough: a network now hears the parts of the song (EXPERTS, Sections) |
| 2026-12-25 | All sounds of 16 keyboards from Yamaha's own lists; the 5 nearest sounds with **Listen**, then the complete list (4.16). SongToMIDI finds the kind of each sound from its name, and compares the song with a library of 179 kinds | Owner answer: use all sounds of the selected keyboard, choose the nearest one by itself, show the 5 nearest with Listen. The owner did not want to record the keyboard. Before, the app had about 125 sounds, for two models only |
| 2026-12-24 | Each track gets the sound that is nearest to the recording (`sounds.py`), with no new control: the choice is the first sound in the list of the style page. No text says "chosen by listening" | Owner request: the style must sound as near to the song as possible. Before, all electric guitars had the jazz guitar in the MIDI file and the clean guitar on the keyboard, and all songs had the same drum kit. Measured in docs/EXPERTS.md; an answer that is not sure keeps the usual sound |
| 2026-12-24 | The keyboard style is a page of its own (step 4) that looks and behaves like the buttons of the keyboard; simple first, the details behind a click (4.16). Withdrawn: the flat list of 10 sections, the bar numbers, **Listen** for one section, the table of parts as the first thing | Owner report: the page "looks like a bunch of song info" and was confusing inside the MIDI file page. The user must see what each button is for and how to change it, with few words |
| 2026-12-24 | **History**: the last 3 songs with their edits, sound, files and storage (4.17) | Owner request: go back up to 3 songs, edit them, get their files, and see the storage |
| 2026-12-24 | The style has calculated volumes: the same loudness for each song and section, the balance of the song, 1 dB under the right hand; the Volume field keeps a correction for each sound (4.16) | Owner request: no work on the mixer of the keyboard. Before, each part had volume 100: a soft pad was as loud as the main guitar. Measured on three sound sets: the style was 9 dB louder than a right-hand melody |
| 2026-12-24 | Three corrections of the notes: leaks in the Bass track do not go into the bass part, a second strike that is not in the audio goes into the note before it, and the separation gives the same tracks each time | Owner question: how does the app find wrong notes, and is it repeatable? Measured on 2 songs with known notes: correct notes 69 % before, 76 % after; the same song gave 95 % of the same guitar and piano notes before, 100 % after |
| 2026-12-24 | The Yamaha screen (4.16), and the beats and bar lines come from the recording, not from the notes | Owner request: sections, no vocals, listen before export, accurate and reliable timing. Measured: all bar lines correct in 64 % of 14 marked clips, 29 % before |
| 2026-12-25 | The style file has only standard sounds (bank 0 and the General MIDI group of the instrument). Withdrawn in 0.20: the mark "Keyboard only" on the other sounds, because the style file plays them | Owner report, first test with Yamaha's app: it did not know all instruments. The newest sounds of the keyboard have numbers that only the keyboard knows |
| 2026-12-24 | Withdrawn in 0.20: SongToMIDI prepares a MIDI file for MIDI Song to Style; it does not write the style file | The app already does this and sends the style to the keyboard. It reads the sections and the parts from texts in the file |
| 2026-12-22 | The wait shows the work: live sound for each track, a live first draft of the notes, results under each step, what is next, and the time of day when the file is ready (5) | Owner request: more engaging and informative than a countdown and a cursor. HighBar bans decoration in a wait and asks for useful partial results (PSY-52, STATE-05), so the pictures are real results only |
| 2026-12-22 | The window opens inside the free part of the screen at each display scale, and keeps its size (4.7) | Owner report: the lower third of the window was under the taskbar. The window toolkit multiplies the size by the display scale and does not compare it with the screen |
| 2026-12-22 | Withdrawn: the two panes. One column with one left edge; the tracks still take the full width | Owner request: a major polish. The side pane left large empty areas and put the buttons far from the work |
| 2026-12-22 | The song is one tall waveform until it opens into lanes; one progress bar in 5 parts replaces the list of steps, the bar and the lane bars | One job had 3 progress marks (STATE-05); the longest wait showed one 40 px lane in an empty window |
| 2026-12-22 | Removed: the placeholder, the drag hint, "Songs by", "Is your song not in the list?", the score facts, the help lines, the hardware line when nothing is wrong | Owner request: no unnecessary, redundant or obvious text |
| 2026-12-23 | The lanes of the wait open into the parts of a track when the split is made, and become the tracks of the file in "Combine"; the text names only work that counts (5) | Owner report: the text always said "drum hits", and the last screen had more parts for a track than the wait showed |
| 2026-12-24 | The search looks for the completed words, ranks by the number of plays, and never replaces the quick rows. The installer and the first window say which icons were made | Owner report: slow and weird songs. Measured: the quick list had the correct song first for 36 of 40 unfinished searches, the full list that replaced it for 30 |
| 2026-12-21 | Two panes from 1200 px: the song and its state on the left, the work on the right; tracks and score take the full width | Owner request: the window must use a full screen and a narrow window, not stay in the middle (LAYOUT-01, LAYOUT-19) |
| 2026-12-21 | "Parts in the score": checkboxes under the score facts; the sheet, the print and the MusicXML file follow them | Owner request: choose which instruments are in the score sheet |
| 2026-12-21 | The MIDI file starts with bar 1 at 0 s and the song's tempo; one tempo for a steady song, a smoothed tempo map for a song that changes speed; the saved MP3 and WAV files move with the notes | Owner report: BandLab read a tempo far too high (it reads only the first tempo of the file, which was the squeezed lead-in) |
| 2026-12-20 | The window replaces the terminal as the default way to start SongToMIDI; `--terminal` keeps the old one | Owner request: a GUI for users of 40–60 |
| 2026-12-20 | Song and settings are two views, not one long form | One decision per view; the song is confirmed by its art before any setting |
| 2026-12-20 | The "Find" step is not on the progress rail | The user already did it in the Song view |
| 2026-12-20 | No setting for "keep leaked parts" in the window | Rare; `--no-clean-up` in the terminal keeps it |
| 2026-12-20 | Direction A, Multitrack, is the design of the window | The owner's choice from the three directions in `design/directions.html` |
| 2026-12-20 | The staff of direction B is an option: "Show notes as Blocks or Staff" | The owner likes the score sheet as a choice for the user, in the Multitrack design language |
| 2026-12-20 | Withdrawn: "Show notes as Blocks or Staff". The lanes show blocks only, as in Multitrack | Owner request |
| 2026-12-20 | The score sheet is a full engraved score in the Done view, turned on by a switch in Settings | Owner request: accurate notation that looks like a professional score sheet |
| 2026-12-20 | Part names and bar numbers at 13 and 12 px in the score sheet | Printed-score convention; they are labels on the music, not text to read |
| 2026-12-20 | The version and the update button are in the Display popover | One place that the user already knows; the header keeps only the step indicator |
| 2026-12-21 | Withdrawn: the Display popover. A **Settings** button opens a drawer (COMP-13) with the folder, the files to keep, the score sheet, the display and the version; step 2 is now **Quality** | Owner audit: the user could not find the settings; the popover was cut off in a short window; step 2 needed 2 to 3 screens of scrolling |
| 2026-12-21 | "Show score sheet" applies at once, also after the conversion; "Go to score sheet" in the Done view | Owner report: the switch did nothing. It changed only the next conversion, and the sheet was out of view below the tracks |
| 2026-12-21 | "Split instruments into parts", on by default: lead and backing vocals, left and right guitar, melody and chords. Track names "Vocals · lead"; the score parts are chosen by name | Owner request: one song gave "Vocals · Drums" and "Guitar · Drums" tracks, and two guitars or two vocals were one track |
| 2026-12-21 | Two more clean-ups: a note that another track has at least 12 dB louder at the same pitch and time (measured in the audio), and ghost notes (under 80 ms, unsure, alone for 1 s). The Done view heading is "Left out of the file (N notes)" | Owner request: stray notes and notes of another instrument in a track. Strict limits, because a removed correct note is worse than a kept wrong one; each removal is listed |
| 2026-12-21 | Lane name column 176 px when the track list is 720 px or wider | "Vocals · backing" on one line |
| 2026-12-21 | Each view fits in 1280 × 720 with no scrolling; lanes 40 px; the Saved view shows only the file and the folder | Owner audit: minimize scrolling, remove repeated information |
| 2026-12-20 | A closed or crashed conversion shows one notice at the next start, with "Make it again" | The user must not lose the song choice; the notice shows one time only |
| 2026-12-20 | Close during a conversion asks first; the default is "Keep converting" | A conversion takes minutes; one wrong click must not lose it |
| 2026-12-20 | The search asks three YouTube Music lists at the same time and ranks them by the words | The owner: the search was slow, did not know artists and missed niche songs. Measured: 0.4–0.9 s; band names that are also song titles ("Chicago") now list the band |
| 2026-12-20 | A search never ends with an empty view: the wide search, other spellings, a link or a file | The owner: a search with no result does not give confidence |
| 2026-12-20 | A failed download tries up to 3 other copies with the same title, artist and length, and the Done view says so | The user must know where the song came from; a wrong song is worse than a clear failure |
| 2026-12-21 | The Quality view stays, with the automatic choice selected: the best quality that finishes in 5 × the song's length (20 min for 4 min) | The owner: the users do not change settings and need the best quality in the shortest time; the owner chose 20 minutes and to keep the step |
| 2026-12-21 | The note writer skips the silent parts of each track | The same notes in less time; the note writer takes the same time for silence as for music |
| 2026-12-21 | The quick list from YouTube Music's search field shows while the user types; the full search follows after 300 ms | The owner: results came about 2 s after typing (600 ms wait, then the full search). Measured now: first rows 0.1–0.3 s after a key, lengths after about 1 s |
| 2026-12-21 | **Listen** on each result plays the song before the choice | The owner: pick the right recording before the download; a wrong song costs the whole conversion |
| 2026-12-21 | "Keep all" also saves the audio of each part (lead and backing vocals, left and right guitar) as WAV | The owner asked for it; WAV keeps the exact audio and timing in every music program |
| 2026-12-21 | Lead and backing vocals become one Vocals track when half or more of the backing notes are lead notes again (a double, an echo) | Owner report: songs with one singer gave two vocal tracks with the same melody |
| 2026-12-21 | The end of the song: a fade-out is turned up for the note writer and goes into the file as an expression curve (controller 11; drums by velocity); velocities follow the real level of each track; the last notes ring on; a slower ending keeps one tempo before it | Owner report: the MIDI file stopped suddenly where the song fades out ("Snowman", Sia) |
| 2026-12-21 | Updates are signed: the window installs only a release whose file list has the owner's Ed25519 signature, and only a newer version | Owner request: the app must be safe and private for everybody; a push to GitHub by somebody else must not reach the users (SECURITY.md) |
| 2026-12-21 | The page shows album art only from the YouTube and SoundCloud image hosts; a file path is never sent to the search | Owner request: no private data to other places (SECURITY.md) |
| 2026-12-21 | The file name is "Song - Artist"; the MIDI track names are short, with only letters, digits and spaces ("Guitar acoustic"); the window keeps the long names | Owner report: BandLab showed "Guitar__acoustic_guitar"; owner request for "(song) - (artist)" |
| 2026-12-21 | GitHub signs each new version on `main` (workflow `sign-release.yml`, environment secret, optional approval by the owner) | Owner request: "make the signing automatic"; signing by hand on the computer stays possible |
