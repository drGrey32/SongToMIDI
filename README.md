# SongToMIDI

SongToMIDI makes a MIDI file from a song. The MIDI file has one track for each instrument: vocals, drums, bass,
guitar, piano and the other sounds. If you want, SongToMIDI also shows the notes as a score sheet that you can print.

You give it a song name, an artist, a link to the song (YouTube, Spotify, Apple Music, Deezer, SoundCloud and more),
or an audio file from your computer. SongToMIDI does the rest.

## What you need

| | |
|---|---|
| **Windows** | Windows 10 or 11, 64-bit |
| **Mac** | A Mac with an Apple chip (M1 or newer) and macOS 14 Sonoma or newer. Macs with an Intel chip cannot run SongToMIDI. |
| **Linux** | A 64-bit Linux with a desktop |
| **Memory** | 8 GB or more (16 GB is better) |
| **Disk space** | 8 GB free |
| **Internet** | Necessary for the installation and to find and download songs |

A graphics card is not necessary. With an NVIDIA graphics card or an Apple chip, SongToMIDI is much faster.

## Install SongToMIDI

You do this one time only. The installation takes 10 to 30 minutes, because it downloads up to 3 GB. You can use the
computer in the meantime. You do not have to install Python or other programs yourself: the installer gets everything
that SongToMIDI needs.

### Windows

1. Download SongToMIDI: [SongToMIDI-main.zip](https://github.com/drGrey32/SongToMIDI/archive/refs/heads/main.zip).
2. Open your **Downloads** folder. Right-click **SongToMIDI-main.zip** and click **Extract All…**, then **Extract**.
3. Open the extracted folder and double-click **SongToMIDI.bat**.
   - If Windows shows "Windows protected your PC", click **More info**, then **Run anyway**.
4. A black window shows the installation. When it is complete, the SongToMIDI window opens.

The installer puts a **SongToMIDI** icon on your desktop and in the Start menu. Use this icon from now on. You can
delete the downloaded ZIP file and the extracted folder.

### Mac

1. Download SongToMIDI: [SongToMIDI-main.zip](https://github.com/drGrey32/SongToMIDI/archive/refs/heads/main.zip).
   Safari usually opens the ZIP file for you. If it does not, double-click the ZIP file in your **Downloads** folder.
2. Open the **SongToMIDI-main** folder. Right-click (or Control-click) **SongToMIDI.command** and click **Open**. Then click **Open** again.
   - If the Mac says that it cannot open the file: open **System Settings**, click **Privacy & Security**, scroll down
     and click **Open Anyway** next to "SongToMIDI.command". Then do step 2 again.
3. A Terminal window shows the installation.
   - The Mac can ask you to install the "command line developer tools". Click **Install** and wait until that is
     complete. The SongToMIDI installer then continues.
4. When the installation is complete, the SongToMIDI window opens.

The installer puts **SongToMIDI** in the **Applications** folder of your user account. Use it from now on: drag it to
the Dock to keep it there. You can delete the downloaded ZIP file and the folder.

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

1. **Choose a song.** Type the name of the song, the artist, or both, and click the correct result. The first results
   show while you type, and the lengths come about 1 second later. Click **Listen** on a result to hear it before
   you choose it (for example, to find the studio recording and not a live version). Click **Stop** to stop it. Type
   only an artist's name to see the best-known songs of that artist. You can also paste a link to the song, click
   **Open an audio file**, or drag an audio file into the window.
2. **Quality.** SongToMIDI selects the best quality that your computer can do in about 5 times the length of the song
   (20 minutes for a 4-minute song). It marks this choice **Recommended**. You can choose another one. Each choice
   shows how long it takes for this song on your computer. The line next to **Make MIDI file** tells which files are saved and in which folder. Click
   **Make MIDI file**.
3. **Wait.** The window shows each step and the time that is left. To stop, click **Stop** (next to the song name).
4. **Done.** Click **Show in folder** to see the MIDI file. Open it in a music program, for example BandLab,
   GarageBand, MuseScore, Logic, Cubase or FL Studio. **Tempo and key** shows the tempo (BPM), the time signature and
   the key of the MIDI file. The music program reads them from the file. If a program does not, type them in.
   The file name is the song and then the artist, for example **Snowman - Sia.mid**. In BandLab, click **Go to start**
   (the button next to Play) before you import the file: BandLab puts an imported file at the playhead.

The window uses all of its width. In a window of 1200 pixels or wider, the song and its buttons are on the left, and
the tracks and the score sheet use the rest of the width. In a narrower window, everything is in one column.

### Two parts of one instrument

When a song has two parts of one instrument, SongToMIDI makes a track for each part:

| Tracks | When |
|---|---|
| **Vocals · lead** and **Vocals · backing** | The song has backing vocals. SongToMIDI separates the Vocals track again. |
| **Guitar · left** and **Guitar · right** | The song has two guitars that play different notes, one on the left and one on the right. |
| **Guitar · melody** and **Guitar · chords** (or Piano) | One guitar or piano plays chords and single notes. |

- When the two guitars play the same notes, they stay one track.
- When one singer sings the lead twice (a double), or the song has an echo on the voice, the "backing" sound holds the
  same melody again. When half or more of its notes are also in the lead, the two stay one **Vocals** track.
- The backing track holds all the voices that are not the lead. Three backing singers become one track with chords,
  not one track for each singer.
- The vocal split needs a second model, a one-time download: 127 MB for Good quality and Quick, 913 MB for Best
  quality. The vocal split also adds time; the Quality step shows the times with the split.
- To keep each instrument as one track, click **Settings** and turn off **Split instruments into parts**.

### The MIDI file in a music program

- Bar 1 of the MIDI file starts at the start of the file, and the file has the tempo of the song. So the bar lines
  and the beats of the music program agree with the music.
- For this, the notes usually start a little later than in the original song: less than one bar later. The MP3 file
  and the WAV files that SongToMIDI saves start later by the same time, so they line up with the MIDI file. If you
  put the MIDI file next to your own copy of the song, move the MIDI file to the left until the two line up.
- When the song keeps a steady tempo, the file has one tempo. When the song slows down only at the end, the file has
  one tempo and then the slower beats of the ending. When the band plays faster or slower during the song, the file
  has a tempo map that follows the band. Programs that use only one tempo (for example BandLab) use the tempo at the
  start.
- The track names in the MIDI file are short and have only letters, digits and spaces ("Guitar acoustic",
  "Vocals lead"), because some programs change other characters (BandLab shows each space as "_"). The window shows
  the long names ("Guitar · acoustic guitar").
- The note velocities follow the real level of each instrument: a quiet verse is quieter than a loud chorus.
- When the song fades out at the end, the MIDI file fades out too: each instrument track gets an expression curve
  (MIDI controller 11) that turns it down like the song, also the notes that are held. Most music programs play this
  curve. The last chord of a song rings on as long as it rings in the song.

**Settings** (the button at the top right) has all the settings in one place:

- **Save MIDI files in**: the folder for the MIDI files. Click **Change folder** to choose another folder.
- **Files to keep**: only the MIDI file, or also the song as MP3, or also one WAV file for each instrument and part.
  With the last choice, a split track also gets one WAV file for each part, for example `Vocals - lead.wav` and
  `Vocals - backing.wav`, next to `Vocals.wav`. Melody and chords have no separate audio: they come from the same sound.
- **Show score sheet**: shows the notes as printed music (see below).
- **Split instruments into parts**: makes two tracks from one instrument when the song has two parts (see above). It
  is on at the start.
- **Display**: **Large text**, light or dark **Colours**, and less **Motion**.
- **Version**: the version of SongToMIDI, **Check for updates** and **Repair SongToMIDI**.

Each change applies at once, and SongToMIDI remembers it.

## The score sheet

SongToMIDI can also show the notes as printed music. To use it, click **Settings** and turn on **Show score sheet**.
SongToMIDI remembers this choice. You can also turn it on after a song is done: the score sheet of that song shows at
once.

When the MIDI file is ready, the score sheet shows below the tracks. Click **Go to score sheet** to go to it.

Under **Parts in the score**, choose the instruments that the score sheet shows. For example, clear **Drums** to get
a score without the drum part. **Print score** and the MusicXML file have the same parts. SongToMIDI remembers this
choice for the next song.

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
| The installation stopped | Usually the internet connection stopped. The installer waits some minutes for the connection, and it tries a failed step again by itself. If it stops, start **SongToMIDI.bat** (Windows) or **SongToMIDI.command** (Mac) again. The installer continues. It does not download again the parts that it already has. |
| "Windows did not let the SongToMIDI installer start" | The computer blocks PowerShell scripts (on some work or school computers). Ask the person who manages the computer to allow SongToMIDI. |
| "SongToMIDI needs about 8 GB of free disk space" | Delete files that you do not need, then start the installer again. |
| SongToMIDI starts with an error | Open **Settings** and click **Repair SongToMIDI**. SongToMIDI closes, checks every part, repairs the parts that do not work and opens again. Your settings and the downloaded models stay. |
| SongToMIDI does not open | Start **SongToMIDI.bat** (Windows) or **SongToMIDI.command** (Mac) in the downloaded folder two times. The first time it starts SongToMIDI. The second time it checks and repairs SongToMIDI. |
| SongToMIDI does not use the NVIDIA graphics card | In step 2, **Quality**, click **Use graphics card** under the note about the graphics card. SongToMIDI closes, finds a PyTorch version that runs on the card (a download of 2 to 4 GB) and opens again. If SongToMIDI says that the graphics driver is too old or does not answer, install the newest driver from [nvidia.com](https://www.nvidia.com/Download/index.aspx), then click **Use graphics card** again. Cards with less than 3.5 GB of memory and very old cards (GTX 600 and 700) cannot be used. |
| It is very slow | Computers without a graphics card take 20 minutes or more for a song. SongToMIDI then selects **Quick** by itself. After each song it measures the speed of your computer again, so it can select a better quality later. |
| "There is not enough memory" | Close other programs, then try again. Or choose **Quick** in step 2, **Quality**. |
| The file cannot be saved in your folder | SongToMIDI saves it in the **SongToMIDI files** folder in your home folder instead, and tells you so. On Windows, the "Controlled folder access" protection can block a folder. |
| A song is not in the list | Click **Search more places** under the results: SongToMIDI also searches all of YouTube and SoundCloud. If there is still no result, the window shows other spellings to try. You can also paste a link to the song (from YouTube, SoundCloud, Bandcamp, Spotify, Apple Music or Deezer), or open an audio file. |
| "SongToMIDI found no other copy" | YouTube did not let SongToMIDI download the song, and SongToMIDI found no other copy with the same title, artist and length. Wait some minutes and try again, choose another version of the song, or open an audio file. On a VPN, turn the VPN off. |
| The window shows "SongToMIDI has not reported progress for more than a minute" | A long step can be silent for some time. Wait some minutes. If nothing changes, click **Stop**, then try again. |
| SongToMIDI or the computer stopped during a conversion | Start SongToMIDI again. It tells you that the last conversion did not finish. Click **Make it again**. |
| SongToMIDI is already open | When you start it a second time, the open window comes to the front. SongToMIDI does not open two copies. |
| Something else | The window tells you what happened. Click **Open the log file** and send that file when you ask for help. For a problem during the installation, send the file **install.log** in the log folder (see the table in "Where SongToMIDI keeps its files"). |

## Sound quality

SongToMIDI downloads the best audio that the site gives: on YouTube, Opus at about 130 to 160 kbps. It does not use
a dubbed language track or a compressed ("DRC") copy. For the best sound, open your own file: a FLAC or WAV file
from a CD or from a music shop gives the cleanest instrument tracks.

If the chosen recording cannot be downloaded, SongToMIDI downloads the same song from another copy on YouTube Music,
YouTube or SoundCloud. It uses only a copy with the same title, artist and length, and the Done view tells you where
the song came from.

## Update SongToMIDI

SongToMIDI looks for a new version one time each day. When there is one, **Settings** shows **Install update**. Click
it: SongToMIDI downloads the new version, closes, updates itself and opens again. You can also download the new ZIP
file and start **SongToMIDI.bat** (Windows) or **SongToMIDI.command** (Mac) in it. Both ways update the installed copy.

An update keeps your settings, your MIDI files and the downloaded models. It does not download PyTorch and the models
again, unless the new version needs a different part. If an update fails, the version that you had before starts
again.

The in-app update and the download link above need the GitHub page of SongToMIDI to be public.

SongToMIDI installs only an update that the maker of SongToMIDI signed. It checks every file of the update before the
update starts, and it never installs an older version.

## Privacy and safety

- SongToMIDI sends no data about you and no usage data to anybody. It has no account.
- Your search words go to YouTube Music (and to YouTube and SoundCloud for a wider search). A file path that you type
  never goes to the search.
- SongToMIDI downloads only from known places, and it checks the models and the updates before it uses them.
- Only this computer can connect to the SongToMIDI window. A link that you paste cannot open a device on your home
  network.
- The log file has no user name: your home folder shows as `~`.

[SECURITY.md](SECURITY.md) lists every connection, every file that SongToMIDI keeps, and every check.

## Where SongToMIDI keeps its files

| What | Windows | Mac | Linux |
|---|---|---|---|
| The program (about 3–5 GB) | `%LOCALAPPDATA%\Programs\SongToMIDI` | `~/Library/Application Support/SongToMIDI/App` | `~/.local/share/SongToMIDI/app` |
| Settings | `%LOCALAPPDATA%\SongToMIDI` | `~/Library/Application Support/SongToMIDI` | `~/.config/SongToMIDI` |
| Separation models, log files | `%LOCALAPPDATA%\SongToMIDI\Cache` | `~/Library/Caches/SongToMIDI` | `~/.cache/SongToMIDI` |
| Note-writer models | `%USERPROFILE%\.cache\huggingface` | `~/.cache/huggingface` | `~/.cache/huggingface` |
| Your MIDI files | The folder that you choose in **Settings** | | |

Each model downloads one time only. A new version of SongToMIDI uses the same models: it does not copy them and it does
not download them again.

## Remove SongToMIDI

- **Windows:** open **Settings** > **Apps** > **Installed apps**, find **SongToMIDI** and click **Uninstall**.
- **Mac and Linux:** open a terminal and type the command below. On Linux, use `~/.local/share/SongToMIDI/app`.

  ```bash
  bash ~/Library/Application\ Support/SongToMIDI/App/uninstall.sh
  ```

The uninstaller always removes the program and its parts (about 3 to 5 GB). It asks if it must also remove the downloaded models (about 1 to 2 GB) and your settings. Your MIDI files stay.

Only use music that you have the right to use.

---

## For experts

### How it works

| Step | What happens | Made with |
|---|---|---|
| Find | Searches YouTube Music (and YouTube and SoundCloud when nothing matches well), or reads the link or file | [ytmusicapi](https://github.com/sigma67/ytmusicapi), yt-dlp |
| Download | Downloads the best audio stream and saves a 320 kbps MP3 of it | [yt-dlp](https://github.com/yt-dlp/yt-dlp), ffmpeg |
| Separate | Splits the song into vocals, drums, bass, guitar, piano and other | [audio-separator](https://github.com/nomadkaraoke/python-audio-separator) |
| Notes | Writes down the notes of each instrument from its own track | [dettato](https://github.com/kobimusic/dettato) |
| Split | Separates the Vocals track into lead and backing vocals; reads the two channels of the Guitar track | audio-separator |
| Combine | Puts the tracks into one MIDI file, removes sounds that leaked between tracks, and splits melody from chords | pretty_midi |
| Score | Finds the beats, the bars, the time signature and the key; writes the score sheet and MusicXML | `score.py` |
| Save | Writes the files to the folder | |

| Separation setting | Model | Tracks |
|---|---|---|
| Best quality | BS-Roformer SW | vocals, drums, bass, guitar, piano, other |
| Good quality | Demucs htdemucs_6s | the same six tracks, less clean |
| Quick | Demucs htdemucs | vocals, drums, bass, other |
| Do not separate | — | the whole song goes to the note writer |

- The notes keep the timing of the recording, so the MIDI file plays back like the song. Bar 1 starts at 0 s, so the
  notes move later by less than one bar (the saved MP3 and WAV files move with them). A steady song gets one tempo
  (the slope of a straight line through the beats); a song that changes speed gets a tempo map from the beats,
  smoothed over 9 beats. A steady song that slows down only in its last 16 beats (by 3 % or more) gets one tempo,
  then the beats of the ending; faster last beats are a mistake of the beat tracker, so the song keeps one tempo. Past the last beat found, the beats go on at the median step of the last 4 beats. The file also has
  the time signature and the key.
- **Velocities** (`dynamics.py`): the note writer's velocity is its confidence, not the loudness. Each pitched note
  gets the level of its track (RMS in 50 ms pieces, the loudest piece in the first 120 ms of the note) next to the
  95th percentile of the track: velocity = 100 × 10^(dB / 40), from 1 to 127. Drum hits keep the drum writer's
  velocity.
- **Fade-out:** the level of the instrument tracks without the Vocals track (or of the song, when it is not
  separated) is measured in 50 ms pieces (median over 1 s): a singer who stops before the end is not a fade. A fade
  starts where the level was last within 3 dB of the song's own level (the median from 40 s to 8 s before the end of the sound) and falls by 12 dB or
  more over 3 to 30 s, by at least 0.3 dB in each second (one second can be an exception). Each track whose share of
  the mix stays within 12 dB in the fade is turned up again for the note writer (40 dB at most, and never above the
  track's own loud parts), so the notes of the fade are written. The fade goes into the file as controller 11 on each pitched track (value 127 × 10^(−dB / 40),
  a step every 0.1 s), because a velocity cannot turn down a held note; in the fade, the velocities use the level
  before the fade. Drum velocities go down by the same dB.
- **Last notes:** the notes that end within 0.3 s of the last note end of a part ring on while the track holds their
  pitch (measured every 0.1 s, like the leak check): until 30 dB under their start, 10 s at most, never past the end
  of the song.
- **Leak clean-up:** drum hits come only from the Drums track. When a song has no drums, the Vocals and Guitar
  tracks get no drum parts: the note writer hears consonants and strums as drum hits, so SongToMIDI removes them.
  Parts with fewer than 8 notes are removed.
- **Notes from another track:** when two tracks have a note of the same pitch that starts within 60 ms, SongToMIDI
  measures that pitch in the separated audio of both tracks (FFT, first 4 harmonics, 10 ms after the start). When one
  track is at least 4 times louder (12 dB), the note in the quieter track is the other instrument heard there, and
  SongToMIDI removes it. A guitar that really plays the same notes as the voice is about as loud, so it stays.
- **Ghost notes:** a pitched note shorter than 80 ms, with a confidence under 40 % of the median of its part, and with
  no other note of its part within 1 s, is removed. Drum ghost notes stay: they are music.
- The window lists everything that was removed under **Left out of the file**. To keep everything, use
  `--no-clean-up`.
- **Score engine:** beat tracking from the note onsets (autocorrelation tempo, dynamic-programming beats, half-time
  check from kick and snare), metre from the accents on the beats, key by Krumhansl–Kessler profiles, spelling on the
  line of fifths, a 16th-note or triplet grid, and note values split at the strongest metric position (Gould,
  *Behind Bars*). The window draws the score with [VexFlow](https://github.com/0xfe/vexflow) and the Bravura font.
- **Split into parts:** the Vocals track goes through a karaoke model (Mel-Roformer karaoke for Best quality, VR
  6_HP-Karaoke for the others); its "rest" is the backing vocals, used when it is at least 0.18 of the Vocals track
  (RMS). A backing note of the same pitch that starts while a lead note sounds, or up to 0.3 s after it, is the lead
  again (a double or an echo): when 50 % or more of the backing notes are like this, the two become one part;
  otherwise these notes leave the backing part unless they are louder there. The Guitar track is split by channel when the side signal is at least 0.5 of the mid signal (RMS); notes in
  both channels (same pitch, start within 60 ms) stay in the louder channel, and when 50 % or more of the notes of
  the smaller side are in both, the two become one part. Melody and chords: 3 or more notes that start within 50 ms
  are a chord; each side needs 20 % of the notes and at least 30 notes. Use `--no-split` to turn it off.
- **Automatic quality** (`app.auto_quality`): the first of Best, Good and Quick whose expected time for the song is at
  most 5 times its length (the speeds measured on this computer, downloads not counted), else the quickest. Best needs
  5.5 GB on an NVIDIA card. `--yes` uses this choice.
- **Silence skip:** the note writer gets only the parts of a track with sound: 50 ms pieces more than 45 dB under the
  track's 95th percentile are silence; 0.5 s stays before and after each part with sound, silences under 3 s stay,
  and 1 s of silence joins the parts. The note times are moved back. Nothing is skipped when this saves under 15 %.
- Models download one time on first use (up to 1.6 GB for Best quality with the vocal split) to the user cache
  folder. Time estimates improve after each run.
- The conversion runs in its own process. **Stop** asks the process to stop and ends it after 4 s. A crash of the
  process shows its exit code. A step that sends no report for 60 s, or that takes 2.5 times its estimate, shows a
  note. A journal (`run.json`) tells the next start that a conversion did not finish.
- One copy runs at a time (an OS file lock on `instance.lock`). Files are written to a temporary name and then
  renamed, so a crash never leaves half a MIDI file. Settings are merged on save. Work folders and half-downloaded
  models of a crashed run are removed at the next start. `crash.log` keeps the stack of a hard crash.
- **Quick list:** after each key (60 ms), the window asks for the songs that YouTube Music shows under its own search
  field (`music/get_search_suggestions`, one request, about 0.1 s). They have no lengths. After a 300 ms pause in the
  typing, the full search replaces them. A song chosen from the quick list gets its length from the full list.
- **Listen:** yt-dlp finds the audio stream of the result (M4A/AAC first, which every window engine plays; 2 to 5 s,
  started already when the pointer stays 300 ms on **Listen**). The window's own server passes the stream on part by
  part (HTTP Range), so the page loads sound only from its own server. A source with no single stream (SoundCloud HLS)
  is downloaded to `<cache>/preview` first; these files are deleted when the window closes. An expired stream address
  is found again once.
- **Search:** one search asks three YouTube Music lists at the same time (songs, the unfiltered list for the "top
  result", and videos), about 0.4 s in all, with a 5 s connect and 10 s read time-out and one retry. The results are
  ranked by how well they match the words (typing errors and unfinished words count), with official recordings first
  and karaoke, "8D", "slowed" and 1-hour versions last. When the top result is an artist with that name, that
  artist's most-played songs come first. When nothing matches well, the wide search adds YouTube (`ytsearch`) and
  SoundCloud (`scsearch`, without 30-second previews); the window shows the YouTube results first and the SoundCloud
  results when they arrive. When YouTube Music does not answer, the search uses YouTube. Results stay in a cache for
  the session. A Spotify, Apple Music or Deezer link gives the title, the artist and the length, and the search finds
  the same recording.
- **Download:** yt-dlp with Deno (installed with SongToMIDI) for the full YouTube format list and full speed; Node.js
  is used when Deno is not available. The format order is original language, YouTube's quality mark (no DRC), then
  the bit rate, in 10 MB parts. After a failed download, up to 3 other copies are tried (YouTube Music, YouTube,
  SoundCloud) with the same title, artist and a length within 3 %; not after a network or disk problem.
- **YouTube Music Premium (256 kbps):** export the cookies of a browser that is signed in to YouTube Music Premium to
  a `cookies.txt` file (Netscape format), and put it in the settings folder. SongToMIDI then downloads the 256 kbps
  formats. Keep this file private: it gives access to your account. SongToMIDI makes the file readable for you only,
  and gives yt-dlp a private copy for each run (yt-dlp writes the file back when it ends).
- `installer.py` (standard library only) installs, updates and repairs. It moves an install in the old place (the
  `.venv` in the download folder) to the program folder, and skips the package install when the dependencies did
  not change. `python installer.py where` shows the folders. `SONGTOMIDI_HOME` changes the program folder: give a
  full path to a new or empty folder, or to a SongToMIDI program folder.
- The installer picks the PyTorch build for the computer. NVIDIA: it reads the card, its generation and the driver's
  CUDA version (nvidia-smi, else Windows or `/proc`), reads the CUDA builds for this Python from the PyTorch server,
  and tries up to 3 of them (the newest PyTorch that the driver runs, cu126, then one the driver runs without minor
  version compatibility). A build counts only when a test calculation on the card works. If none works, it installs
  the processor build and keeps the reason in `install.json` (`gpu_setup`); it tries again when the driver changes,
  or with `installer.py install --gpu` (the window's **Use graphics card**). The standard build on Apple chips, and
  the processor build in all other cases. If no Python 3.11–3.13 is found, it
  installs a private Python with [uv](https://github.com/astral-sh/uv) in `.tools` (one pinned uv version, checked
  with SHA-256).
- Safety: signed updates (`sign.py`, `tools/release.py`, signed on GitHub by `.github/workflows/sign-release.yml`), pinned model files (`notes.PINS`), links to public hosts only
  (`netguard.py`), a log with no user name (`system.private`). The details are in [SECURITY.md](SECURITY.md).

### Terminal

`SongToMIDI.bat --terminal` (Windows) or `./SongToMIDI.command --terminal` (Mac, Linux) in the program folder asks
the questions in the terminal. `--version` shows the version. You can also give the answers:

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
| `--no-split` | Keep each instrument as one track (no lead and backing vocals, left and right guitar, melody and chords) |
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
