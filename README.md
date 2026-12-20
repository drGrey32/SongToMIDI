# SongToMIDI

SongToMIDI makes a MIDI file from a song. The MIDI file has one track for each instrument: vocals, drums, bass,
guitar, piano and the other sounds. If you want, SongToMIDI also shows the notes as a score sheet that you can print.

You give it a song name, a YouTube or Spotify link, or an audio file from your computer. SongToMIDI does the rest.

## What you need

| | |
|---|---|
| **Windows** | Windows 10 or 11, 64-bit |
| **Mac** | A Mac with an Apple chip (M1 or newer) and macOS 14 Sonoma or newer. Macs with an Intel chip cannot run SongToMIDI. |
| **Linux** | A 64-bit Linux with a desktop |
| **Memory** | 8 GB or more (16 GB is better) |
| **Disk space** | 8 GB free |
| **Internet** | Necessary for the installation and to get songs from YouTube or Spotify |

A graphics card is not necessary. With an NVIDIA graphics card or an Apple chip, SongToMIDI is much faster.

## Install SongToMIDI

You do this one time only. The installation takes 10 to 30 minutes, because it downloads up to 3 GB. You can use the
computer in the meantime. You do not have to install Python or other programs yourself: the installer gets everything
that SongToMIDI needs.

### Windows

1. Download SongToMIDI: [SongToMIDI-main.zip](https://github.com/drGrey32/SongToMIDI/archive/refs/heads/main.zip).
2. Open your **Downloads** folder. Right-click **SongToMIDI-main.zip** and click **Extract All…**, then **Extract**.
   Optional: move the extracted folder to a place where it can stay, for example your **Documents** folder.
3. Open the extracted folder and double-click **SongToMIDI.bat**.
   - If Windows shows "Windows protected your PC", click **More info**, then **Run anyway**.
4. A black window shows the installation. When it is complete, the SongToMIDI window opens.

The installer puts a **SongToMIDI** icon on your desktop and in the Start menu. Use this icon from now on.

### Mac

1. Download SongToMIDI: [SongToMIDI-main.zip](https://github.com/drGrey32/SongToMIDI/archive/refs/heads/main.zip).
   Safari usually opens the ZIP file for you. If it does not, double-click the ZIP file in your **Downloads** folder.
2. Optional: move the **SongToMIDI-main** folder to a place where it can stay, for example your **Documents** folder.
3. Open the folder. Right-click (or Control-click) **SongToMIDI.command** and click **Open**. Then click **Open** again.
   - If the Mac says that it cannot open the file: open **System Settings**, click **Privacy & Security**, scroll down
     and click **Open Anyway** next to "SongToMIDI.command". Then do step 3 again.
4. A Terminal window shows the installation.
   - The Mac can ask you to install the "command line developer tools". Click **Install** and wait until that is
     complete. The SongToMIDI installer then continues.
5. When the installation is complete, the SongToMIDI window opens.

The installer puts **SongToMIDI** in the **Applications** folder of your user account. Use it from now on: drag it to
the Dock to keep it there.

### Linux

1. Download and extract [SongToMIDI-main.zip](https://github.com/drGrey32/SongToMIDI/archive/refs/heads/main.zip).
2. Open a terminal in the extracted folder and type:

   ```bash
   bash install.sh
   ```

   If the installer asks for a C compiler, it shows the command for your Linux. For example, on Ubuntu or Mint:

   ```bash
   sudo apt install build-essential python3-dev
   ```

3. When the installation is complete, **SongToMIDI** is in your applications menu.

## Make a MIDI file

1. **Choose a song.** Type the name of the song and the artist, and click the correct result. You can also paste a
   YouTube or Spotify link, click **Open an audio file**, or drag an audio file into the window.
2. **Settings.** Choose how carefully to separate the instruments. Each choice shows how long it takes for this song
   on your computer. Choose the files to keep and the folder. Then click **Make MIDI file**.
3. **Wait.** The window shows each step and the time that is left. To stop, click **Stop**.
4. **Done.** Click **Show in folder** to see the MIDI file. Open it in a music program, for example GarageBand,
   MuseScore, Logic, Cubase or FL Studio.

**Display** (at the top right) changes the text size, the motion and the light or dark colours.

## The score sheet

SongToMIDI can also show the notes as printed music. To use it, go to **Settings** and turn on **Show score sheet**.
SongToMIDI remembers this choice.

When the MIDI file is ready, the score sheet shows below the tracks:

- Each instrument has its own staff, with the correct clef: treble clef, treble clef that sounds an octave lower
  (guitar, low voices), bass clef that sounds an octave lower (bass guitar), a grand staff for piano, and a
  percussion staff for drums.
- SongToMIDI finds the tempo, the time signature (for example 4/4, 3/4, 6/8 or 12/8) and the key of the song.
- Notes have the correct spelling for the key (for example F♯ in G major, B♭ in F major). Notes across a bar line are
  tied. Triplets and the drum parts (hands up, feet down) are written in the usual way.

Click **Print score** to print the score sheet or to save it as a PDF file. SongToMIDI also saves the score as a
MusicXML file next to the MIDI file. MuseScore (free), Sibelius, Finale and Dorico can open this file, so you can
change the score.

The score is written down by a computer from a recording. Listen to the song and check the score before you play from
it.

## Problems and solutions

| Problem | What to do |
|---|---|
| "SongToMIDI cannot start from inside the ZIP file" | Right-click the ZIP file, click **Extract All…**, and start SongToMIDI from the extracted folder. |
| The installation stopped | Usually the internet connection stopped. Start **SongToMIDI.bat** (Windows) or **SongToMIDI.command** (Mac) again. The installer continues. |
| "SongToMIDI needs about 8 GB of free disk space" | Delete files that you do not need, or move the SongToMIDI folder to a disk with more space. |
| It is very slow | Computers without a graphics card take 20 minutes or more for a song. In **Settings**, choose **Quick**. |
| "There is not enough memory" | Close other programs, then try again. Or choose **Quick** in **Settings**. |
| The file cannot be saved in your folder | SongToMIDI saves it in the **SongToMIDI files** folder in your home folder instead, and tells you so. On Windows, the "Controlled folder access" protection can block a folder. |
| A song is not found | Type the artist and the song name, for example "hotel california eagles", or paste a YouTube link. |
| Something else | The window tells you what happened. Click **Open the log file** and send that file when you ask for help. |

**Update SongToMIDI:** download the new ZIP file and install it again, as above. Your settings stay.

**Remove SongToMIDI:** delete the SongToMIDI folder and the SongToMIDI icon (Windows: on the desktop and in the Start
menu; Mac: in Applications in your home folder).

Only use music that you have the right to use.

---

## For experts

### How it works

| Step | What happens | Made with |
|---|---|---|
| Find | Searches YouTube Music, or reads the link or file | [ytmusicapi](https://github.com/sigma67/ytmusicapi) |
| Download | Downloads the best audio stream and saves a 320 kbps MP3 of it | [yt-dlp](https://github.com/yt-dlp/yt-dlp), ffmpeg |
| Separate | Splits the song into vocals, drums, bass, guitar, piano and other | [audio-separator](https://github.com/nomadkaraoke/python-audio-separator) |
| Notes | Writes down the notes of each instrument from its own track | [dettato](https://github.com/kobimusic/dettato) |
| Combine | Puts the tracks into one MIDI file and removes sounds that leaked between tracks | pretty_midi |
| Score | Finds the beats, the bars, the time signature and the key; writes the score sheet and MusicXML | `score.py` |
| Save | Writes the files to the folder | |

| Separation setting | Model | Tracks |
|---|---|---|
| Best quality | BS-Roformer SW | vocals, drums, bass, guitar, piano, other |
| Good quality | Demucs htdemucs_6s | the same six tracks, less clean |
| Quick | Demucs htdemucs | vocals, drums, bass, other |
| Do not separate | — | the whole song goes to the note writer |

- The notes keep the exact timing of the recording, so the MIDI file plays back like the song. The MIDI file also
  has a tempo map that follows the beats, the time signature and the key, so the bar lines in your music program
  agree with the music.
- **Leak clean-up:** drum hits come only from the Drums track. Parts with fewer than 8 notes are removed. The window
  lists everything that was removed. To keep everything, use `--no-clean-up`.
- **Score engine:** beat tracking from the note onsets (autocorrelation tempo, dynamic-programming beats, half-time
  check from kick and snare), metre from the accents on the beats, key by Krumhansl–Kessler profiles, spelling on the
  line of fifths, a 16th-note or triplet grid, and note values split at the strongest metric position (Gould,
  *Behind Bars*). The window draws the score with [VexFlow](https://github.com/0xfe/vexflow) and the Bravura font.
- Models download one time on first use (up to 1 GB) to the user cache folder. Time estimates improve after each run.
- The installer picks the PyTorch build for the computer: CUDA for NVIDIA cards (cu126 for GTX 900 and 1000 series),
  the standard build on Apple chips, and the processor build in all other cases. If no Python 3.11–3.13 is found, it
  installs a private Python with [uv](https://github.com/astral-sh/uv) in `.tools`.

### Terminal

`SongToMIDI.bat --terminal` (Windows) or `./SongToMIDI.command --terminal` (Mac, Linux) asks the questions in the
terminal. You can also give the answers:

```bash
./SongToMIDI.command "hotel california eagles" --quality best --out ~/Music/MIDI --keep mp3
```

| Option | Meaning |
|---|---|
| `-q, --quality best\|balanced\|fast\|none` | How carefully to separate the instruments |
| `-o, --out FOLDER` | The folder for the MIDI file |
| `--keep midi\|mp3\|all` | Other files to keep next to the MIDI file |
| `--device cuda\|mps\|cpu` | Use the graphics card or the processor |
| `--no-clean-up` | Keep the leaked parts that the Combine step removes |
| `-y, --yes` | Use the first result and the defaults, ask nothing |

### Develop

```bash
python -m venv .venv && .venv/bin/python -m pip install -e ".[test]"
.venv/bin/python -m pytest
```

The window is in `src/songtomidi/gui/`: a small local web server (`server.py`) and the page (`static/`). The design
rules are in `DESIGN.md` (the [HighBar](https://github.com/drGrey32/HighBar) standard).
`python tools/build_test_page.py` builds `dist/SongToMIDI-window-test.html`, the window with example data, to test it in
a browser.
