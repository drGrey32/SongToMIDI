# SongToMIDI

Turn any song into a MIDI file, with one track per instrument.

You type a song's name and pick it from the suggestions. SongToMIDI downloads it, separates the instruments, writes
down every note each instrument plays, and saves one MIDI file in the folder you choose. While it works, the window
shows each step, the time left, and one track for each instrument: first its sound, then its notes.

## Install

You need Python 3.10 to 3.13 and about 6 GB of free disk space. A graphics card is optional, but it makes everything
much faster.

**Windows:** double-click `SongToMIDI.bat`. The first time, it runs the installer for you. You can also run the
installer yourself:

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1
```

**macOS / Linux:**

```bash
bash install.sh
./songtomidi.command
```

The installer checks what the computer has and installs the matching version of PyTorch:

| Computer | What gets installed | Speed for a 3-minute song (best quality) |
|---|---|---|
| NVIDIA graphics card | The CUDA build that matches the driver | about 1–2 minutes |
| Mac with an Apple chip | The standard build, which uses the chip's graphics | a few minutes |
| Anything else | The processor-only build | 20 minutes or more; pick a quicker setting |

## Use

Start SongToMIDI (`SongToMIDI.bat` on Windows, `./songtomidi.command` on macOS and Linux, or `songtomidi`). It opens
in its own window:

1. **Song.** Type a song name, or paste a YouTube or Spotify link, and choose a result. You can also click
   **Open an audio file**, or drag an audio file into the window.
2. **Settings.** Choose the instrument separation (each choice shows the time for this song on this computer), the
   files to keep and the folder. Then click **Make MIDI file**.
3. **Make MIDI file.** The window shows each step and the time left. Click **Stop** to stop.
4. When the file is saved, click **Show in folder**.

**Display** (top right) sets the text size, the motion and the light or dark theme. Next to the tracks,
**Show notes as** shows the notes as blocks or on a music staff.

The window uses pywebview when it is installed (the installer tries to install it). If it is not installed, the window
opens in Microsoft Edge or Google Chrome as an app window, or else in the default browser.

### In the terminal

`songtomidi --terminal` starts the terminal version. It asks the same four questions. Each one has a sensible default,
so you can just press Enter:

1. **Which song?** Start typing and suggestions from YouTube Music appear below. Pick one with ↑ ↓ and Enter. You can
   also paste a YouTube, YouTube Music or Spotify link, or drag an audio file from your computer into the window.
2. **How carefully should the instruments be separated?** Each choice shows how long it will take for *this* song on
   *this* computer, and the one that suits your computer is marked.
3. **Which files do you want to keep?** Just the MIDI file, the MIDI and the MP3, or also each instrument's audio.
4. **Where should it be saved?** The default is the folder you used last time (the first time, `Music/SongToMIDI`).

You can also give the answers ahead of time. This also starts the terminal version:

```bash
songtomidi "hotel california eagles" --quality best --out ~/Music/MIDI --keep mp3
songtomidi "C:\Music\my song.mp3" -y          # -y: take the first match and the defaults, ask nothing
```

| Option | Meaning |
|---|---|
| `-q, --quality best\|balanced\|fast\|none` | How carefully to separate the instruments (see below) |
| `-o, --out FOLDER` | Where to save the MIDI file |
| `--keep midi\|mp3\|all` | Extra files to keep next to the MIDI file |
| `--device cuda\|mps\|cpu` | Force the graphics card or the processor |
| `--no-clean-up` | Keep the leaked parts that the Combine step normally removes |
| `-y, --yes` | Don't ask anything |

## What each step does

| Step | What happens | Made with |
|---|---|---|
| Find | Searches YouTube Music, or reads your link or file | [ytmusicapi](https://github.com/sigma67/ytmusicapi) |
| Download | Downloads the best audio stream available and saves a 320 kbps MP3 of it | [yt-dlp](https://github.com/yt-dlp/yt-dlp), ffmpeg |
| Separate | Splits the song into vocals, drums, bass, guitar, piano and other | [audio-separator](https://github.com/nomadkaraoke/python-audio-separator) |
| Notes | Writes down every note in each instrument's track | [dettato](https://github.com/kobimusic/dettato) |
| Combine | Puts all the tracks into one MIDI file and removes sounds that leaked between tracks | pretty_midi |
| Save | Writes the file to your folder | |

**Quality settings** for the Separate step:

| Setting | Model | Tracks |
|---|---|---|
| Best quality | BS-Roformer SW | vocals, drums, bass, guitar, piano, other |
| Good quality | Demucs htdemucs_6s | the same six tracks, but less clean |
| Quick | Demucs htdemucs | vocals, drums, bass, other |
| Do not separate | — | the whole song goes to the note writer at once |

Each instrument is transcribed from its own track, so notes rarely end up on the wrong instrument. When everything is
transcribed together, instruments are much more likely to get mixed up.

**yt-dlp or spotDL?** SongToMIDI uses yt-dlp. Search results come from YouTube Music, so the exact recording is
already known and yt-dlp downloads it directly. spotDL is a tool for matching Spotify tracks to YouTube Music and then
downloading them with yt-dlp. For a pasted Spotify link, SongToMIDI does that matching itself, so spotDL isn't needed.

**About "highest quality":** YouTube streams audio at up to about 160 kbps (Opus) or 256 kbps (AAC). SongToMIDI
downloads the best stream on offer, saves a 320 kbps MP3 of it, and separates the instruments from the original
download rather than the MP3, so no quality is lost between steps.

**Leak clean-up:** separation is never perfect, so a little of every instrument leaks into the other tracks. In the
Combine step, drum hits are taken only from the Drums track, since drum hits found elsewhere are leaks or the
scratching of a strummed guitar. Parts with fewer than 8 notes are also dropped. The screen lists everything removed
and why. To keep it all, use `--no-clean-up`.

## Good to know

- The notes follow the recording's own timing (120 BPM, not snapped to a beat), so the MIDI plays back exactly like
  the song. If you want sheet music, quantize it in your music program.
- Time estimates get more accurate after each run, because SongToMIDI remembers how fast your computer actually was.
- The models download once on first use (about 1 GB at most) and are kept in your user cache folder.
- If something goes wrong, the screen says what happened and where the log file is.
- Only download music you have the right to use.

## Develop

```bash
.venv/Scripts/python -m pip install -e ".[test]"     # Windows; .venv/bin/python on macOS / Linux
.venv/Scripts/python -m pytest
```

The window is in `src/songtomidi/gui/`: a small local web server (`server.py`) and the page (`static/`). Its design
rules are in `DESIGN.md` (the HighBar standard). `python tools/build_test_page.py` builds
`dist/SongToMIDI-window-test.html`: the same window with example data, to test the navigation in any browser.
