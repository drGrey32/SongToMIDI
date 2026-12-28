# SongToMIDI: the full guide

The short version is in the [README](../README.md). This page tells everything.

## Make a MIDI file

1. **Choose a song.** Type the name of the song, the artist, or both, and click the correct result. From the first letter, you see the 10
   songs that people played most, the most-played one first. Click **Listen** on a result to hear it before
   you choose it (for example, to find the studio recording and not a live version). Click **Stop** to stop it. Type
   only an artist's name to see the best-known songs of that artist. You can also paste a link to the song (it opens at once), click
   **Open an audio file**, or drag an audio file into the window.
2. **Quality.** SongToMIDI selects the best quality that your computer can do in about 5 times the length of the song
   (20 minutes for a 4-minute song). It marks this choice **Recommended**. You can choose another one. Each choice
   shows how long it takes for this song on your computer, and what you get:
   - **Best quality**: the fewest wrong notes, and a clean sound for each instrument.
   - **Medium quality**: a few more wrong notes. The sound of guitar and piano is less clean.
   - **Quick**: as many wrong notes as Medium. Guitar, piano and strings have one sound together, but their notes are on different tracks.
   - **Do not separate**: for one instrument alone. With a band, quiet instruments and drums have the most mistakes.

   Click **Convert song**.
3. **Wait.** The window shows what happens now, the time that is left and the time when the song is ready. You see each
   instrument appear in its own track, and then its notes. The first notes are a draft: SongToMIDI checks them. To stop, click **Stop** (next to the song name).
4. **Save.** Under **Save as**, choose the files that you want (see below), then click **Save file**. SongToMIDI saves nothing by itself.
   Click **Show in folder** to see the file. Open the MIDI file in a music program, for example BandLab,
   GarageBand, MuseScore, Logic, Cubase or FL Studio. The line next to **Tracks** shows the tempo (BPM), the time
   signature and the key of the MIDI file. The music program reads them from the file. If a program does not, type them in.
   The file name is the song and then the artist, for example **Snowman - Sia.mid**. In BandLab, click **Go to start**
   (the button next to Play) before you import the file: BandLab puts an imported file at the playhead.

On Windows, the window opens the next time with the size that you gave it.

### Which file do you need?

| File | What it is for |
|---|---|
| **MIDI file** (.mid) | The notes of all instruments, for a music program such as BandLab |
| **Keyboard style** (.sty) | To play the song on a Yamaha keyboard with accompaniment styles (see [Yamaha keyboard](#yamaha-keyboard)) |
| **MIDI file for Yamaha's app** ("(Yamaha).mid") | Only for the app MIDI Song to Style. Use it when your keyboard cannot open the style file |
| **Score sheet** (.musicxml) | To read, print and change the notes in a notation program: MuseScore (free), Sibelius, Finale or Dorico |
| **Recording** (.mp3) | The original song, in time with the MIDI file |
| **Instrument sounds** (.wav) | A folder with one audio file for each instrument, to mix it or to mute it. A split track also gets one file for each part, for example `Vocals - lead.wav`. Melody and chords have no separate audio: they come from the same sound |

- SongToMIDI remembers your choice for the next song.
- **Change folder** chooses where the files go.
- You can save another kind of file later: open the song in **History**.

### Two parts of one instrument

When a song has two parts of one instrument, SongToMIDI makes a track for each part:

| Tracks | When |
|---|---|
| **Vocals, lead** and **Vocals, backing** | The song has backing vocals. SongToMIDI separates the Vocals track again. |
| **Guitar, left** and **Guitar, right** | The song has two guitars that play different notes, one on the left and one on the right. |
| **Guitar, melody** and **Guitar, chords** (or Piano) | One guitar or piano plays chords and single notes. |

- When the two guitars play the same notes, they stay one track.
- When one singer sings the lead twice (a double), or the song has an echo on the voice, the "backing" sound holds the
  same melody again. When half or more of its notes are also in the lead, the two stay one **Vocals** track.
- The backing track holds all the voices that are not the lead. Three backing singers become one track with chords,
  not one track for each singer.
- The vocal split needs a second model, a one-time download: 127 MB for Medium quality and Quick, 913 MB for Best
  quality. The vocal split also adds time; the Quality step shows the times with the split.
- To keep each instrument as one track, click **Settings** and turn off **Split instruments into parts**.

### The MIDI file in a music program

- Bar 1 of the MIDI file starts at the start of the file, and the file has the tempo of the song. So the bar lines
  and the beats of the music program agree with the music.
- Each track asks for the sound that is nearest to the song, for example a distorted guitar or a drum machine. Your music
  program plays it with its own sounds. Some programs choose their own sound: change it there.
- For this, the notes usually start a little later than in the original song: less than one bar later. The MP3 file
  and the WAV files that SongToMIDI saves start later by the same time, so they line up with the MIDI file. If you
  put the MIDI file next to your own copy of the song, move the MIDI file to the left until the two line up.
- When the song keeps a steady tempo, the file has one tempo. When the song slows down only at the end, the file has
  one tempo and then the slower beats of the ending. When the band plays faster or slower during the song, the file
  has a tempo map that follows the band. Programs that use only one tempo (for example BandLab) use the tempo at the
  start.
- The track names in the MIDI file are short and have only letters, digits and spaces ("Guitar acoustic",
  "Vocals lead"), because some programs change other characters (BandLab shows each space as "_"). The window shows
  the long names ("Guitar, acoustic guitar").
- All instruments are equally loud: each track has its own volume (MIDI controller 7). You do not have to set the mixer. The sounds of your
  music program are other recordings, so an instrument can still be a little louder or softer.
- The note velocities follow the real level of each instrument: a quiet verse is quieter than a loud chorus.
- When a guitar player bends a string, slides on it or shakes it, the note in the file bends too (pitch bend), and in the
  keyboard style. The score sheet has plain notes only.
- When the song fades out at the end, the MIDI file fades out too: each instrument track gets an expression curve
  (MIDI controller 11) that turns it down like the song, also the notes that are held. Most music programs play this
  curve. The last chord of a song rings on as long as it rings in the song.

**Settings** (the button at the top right) has all the settings in one place:

- **Split instruments into parts**: makes two tracks from one instrument when the song has two parts (see above). It
  is on at the start.
- **Show score sheet**: shows the notes as printed music (see below).
- **Yamaha keyboard**: SongToMIDI finds it when you connect it. If you never connect it, choose your model here: the style then has its sounds (see below).
- **Display**: **Large text**, light or dark **Colours**, and less **Motion**.
- **Version**: the version of SongToMIDI and **Check for updates**.
- **Repair SongToMIDI**: only if SongToMIDI shows errors. It checks all parts and installs the broken ones again.

Each change applies at once, and SongToMIDI remembers it.

## Yamaha keyboard

SongToMIDI makes a style (`.sty`) of the song. It goes to the keyboard through a USB cable, or on a USB flash drive. You need no other app. SongToMIDI
is not a Yamaha product.

**With a USB cable**

1. Connect **USB TO HOST** on the keyboard to the computer. You can do this at any time. SongToMIDI finds out which keyboard it is, and shows its
   name at the top of the window.
2. When the song is converted, click **Send to PSR-SX720** (with the name of your keyboard). Stop the style on the keyboard before you click.
3. On the keyboard, open the styles, then **USER**, and select the style.
4. Turn on **ACMP**, press **MAIN A** and **START/STOP**, and play chords with your left hand.

Click the name of the keyboard at the top to see all its files, and its free space. On a PSR-SX720, you can copy a file to the
computer, rename, move or delete it: click the file with the right mouse button. **New folder** makes a folder. When you change files on the keyboard
itself, move the mouse over the window: SongToMIDI then shows the change. On another model, use the keyboard itself. While SongToMIDI reads or sends, the keyboard does not play
for a moment. SongToMIDI never replaces a file on the keyboard: a second style of the same song gets the number 2.

**With a USB flash drive**

1. When the song is converted, choose **Keyboard style** under **Save as**. If you never connected your keyboard with a cable, choose your model in
   **Settings** first: each model gets its own sounds.
2. Click **Save file**.
3. Click **Steps for the keyboard** and do what the window shows:
   - Copy the file to a USB flash drive, and connect the drive to the keyboard.
   - Open the list of styles on the keyboard, choose the USB drive, and select the style.
   - Turn on **ACMP**, press **MAIN A** and **START/STOP**, and play chords with your left hand.
   - Set **Style** and **Right 1** to the same volume, for example 100.

You do not have to check or change anything. SongToMIDI chooses the bars, the instruments, the sounds, the volumes and the key.

**You play the chords.** The band follows your left hand, as with each style of the keyboard. Play the chords of the song, and you hear the
song. Play other chords, and the band plays them. It stays on one chord until you play another one. The band knows major and minor chords: for each
other chord, such as C7, Csus4 or Cdim, it plays C major or C minor. The intro and the ending have their own chords: hold one chord there.

**Yamaha's app.** The free app [MIDI Song to Style](https://usa.yamaha.com/support/updates/midi-song-win.html) also makes a style from a MIDI
file. Use it if your keyboard cannot open the style file from a USB flash drive. In its styles, the band also follows your
left hand. To make the file for the app, choose **MIDI file for Yamaha's app** under **Save as**, click **Save file**, then **Steps for Yamaha's app**. In the app, click **Setting** first:
**Utilize Song Meta Events for assigning Sections/Parts** must be on. Now open the file with "(Yamaha)" in its name. It has the whole song, and the app
shows each section at its place in the song. If two sections have the same bar, for example a fill at the end of a verse, a copy comes after the song.

**Which bars of the song are in the style?** Each button of the keyboard has a piece of the song itself.
**A** to **D** have 4 bars (2 in a slow song) in which the same band plays from the first beat to the last. They repeat while you play, so you can play along with any button, in any order. They are the
usual band of the parts of the song, from the smallest band to the fullest: **A** is often the first verse, **B** the verse with more instruments, **C** and **D** the chorus. If the song has a verse without drums and a verse with
drums, they are two buttons. A fill is one bar with the band of its button, and with the drum fill of the song. The ending has the last chord of the song. A song that fades out has no last chord: SongToMIDI then writes one in the key of the song. The strong bars in the
picture of the song are on the buttons. The faint bars are the other verses and choruses: a part has only one button. For them, press the
button of that part again.

**To hear or change the style**, click **Edit**.
A new page opens: step 4, **Keyboard style**.

1. You see the buttons of your keyboard, and they do what the real ones do: choose a button, then click **START/STOP**. To hear a part at once, click it in the
   picture of the song.
   - **Intro** plays one time, then **A** starts. **I** is the intro of the song. **II** is its last bars: a short start. **III** is the whole of a
     long intro, or another start from the song.
   - **A**, **B**, **C** and **D** repeat while you play. The line under the buttons says which part of the song it is, for example "Main A is the verse
     without drums".
   - **Fill** is one bar that leads to its letter. When you go from A to C, you hear the fill of C first.
   - **Break** is one bar in which the song stops. If the song has no such bar, the band stops and the drums go on. Then the button that played before goes on.
   - **Ending** plays one time, then the style stops. **I** is the end of the song with its last chord. **II** is short: one bar and the last chord. **III** is longer. When the song gets slower there, the ending does too.

   You hear **The style**: the notes of the style, with the sounds and volumes that the file gets. Choose **The original song** to
   compare: this is the recording itself without the voice, as a karaoke track. After a conversion with **Best quality**, it is ready at once. For
   other songs, SongToMIDI takes the voice out when you choose it, first for the button that you chose. The line next to it shows how many parts are ready. With no graphics card, one part
   can take some minutes. The first time, SongToMIDI downloads the model of Best quality for this (700 MB, one time). The green line shows where in the song the button comes from. The strong bars of the song are in the style, the faint
   ones are not. The letters over the song show which button to press when you play the whole song.
2. Switch an instrument off when you do not want it in the style. The vocals are off, because you play the melody. An instrument that the
   recording does not confirm is off too, and the line under it says why: switch it on if it is in the song. You
   hear the change at once.
3. Is a button wrong? Click it, then **Change this piece**. You hear each change at once:
   - **Wrong part of the song:** choose the correct one in **Place in the song**, or click it in the picture of the song. The
     fill of the button goes with it.
   - **Wrong bars:** click **Earlier** or **Later**, or drag the green frame.
   - **Too long or too short:** click **Shorter** or **Longer**, or drag one end of the frame. A fill is always one bar.
   - **Not in your song:** click **Remove**. A **+** adds a button.
   - **Restore** puts the button back where SongToMIDI found it.

   Two buttons can use the same bars: each one is complete in the file. When you make **A**, **B**, **C** or **D** shorter and a fill is still inside,
   you hear it each time the button repeats. Then you see a note.
4. Click **Save or send**. You are now back at **Save as**: click **Send to** your keyboard, or save the file. The style has all your changes.

Under the buttons is one row for each instrument:

- **The switch** turns the instrument off or on.
- **The sound**: click it to choose another one. The style goes on while you choose, and each sound plays at once.
- **The line under the name** says where an instrument plays, when it is not in all of Main A to D, or why it is off.
- **The level**: SongToMIDI makes all instruments equally loud: each slider starts at 100. If one sound of your keyboard is too loud or too soft, move its slider. **Reset levels** brings
  the automatic levels back.
- **Key** moves the style and the chords to another key. "White keys" marks the key with no black keys.

**The chords of the song:** under **Save as**, click **Show lyrics** next to **Lyrics with chords** (if the score sheet shows, choose **Lyrics with chords** there). **Print chords** prints the words with the chords. In the
intro and the ending, hold one chord, the first chord of the key: the style changes the chords itself.

**Which sound does each instrument get?** SongToMIDI knows every sound of 16 Yamaha keyboards: about 2,000 for the PSR-SX720. It listens
to the instrument in the song, compares it with 179 kinds of sound, and chooses the nearest sound of your keyboard. It also
sets the instrument to the left or to the right, as in the song. You do not have to choose anything. If you want another sound:

1. Click the sound of the instrument.
2. You see the 5 nearest sounds. While the style plays, click a sound to hear it in the style. Or click **Listen** next to **Your song**, and then next
   to a sound, to compare them. Yamaha gives no recordings of its sounds, so you hear an example of the same kind.
3. Click the sound that you want. Below, you find all other sounds: type a part of the name, or choose the group as on the
   keyboard.

The style plays with the new sound at once, and it is in the style that you save or send. Your choice
is for this song only: the next song starts with the sounds that are nearest to that song.

The sounds that you hear in SongToMIDI are examples. The keyboard plays the notes with its own sounds. A style
repeats one part of the song on each button, so it does not play the song from start to end. A computer found the chords
and the pieces: listen, and correct what is wrong.

## History

Click **History** at the top to see your last 6 songs.

- **Open** shows the song again, with your keyboard style and all your changes.
- **Show files** opens the folder with its files.
- **Remove** takes the song out of the history. Your files stay in the folder.

The history shows how much storage each song uses: about 8 MB for each minute, plus the files in your folder. When you
convert a new song, the song that you did not use for the longest time leaves the history. A song that you did not save yet is here too, and it stays longer than a saved one.

## The score sheet

SongToMIDI can also show the notes as printed music. To use it, click **Settings** and turn on **Show score sheet**.
SongToMIDI remembers this choice. You can also turn it on after a song is done: the score sheet of that song shows at
once.

When the song is ready, the score sheet shows below the tracks.

Above the score sheet, choose the instruments that it shows. For example, clear **Drums** to get
a score without the drum part. **Print score** and the **Score sheet** file have the same parts while the score sheet shows. SongToMIDI remembers this
choice for the next song.

- Each instrument has its own staff, with the correct clef: treble clef, treble clef that sounds an octave lower
  (guitar, low voices), bass clef that sounds an octave lower (bass guitar), a grand staff for piano, and a
  percussion staff for drums.
- SongToMIDI finds the tempo, the time signature (for example 4/4, 3/4, 6/8 or 12/8) and the key of the song.
- Notes have the correct spelling for the key (for example F♯ in G major, B♭ in F major). Notes across a bar line are
  tied. Triplets and the drum parts (hands up, feet down) are written in the usual way.

Click **Print score** to print the score sheet or to save it as a PDF file. To change the score, save **Score sheet** (.musicxml) and open it in a
notation program.

The score is written down by a computer from a recording. Listen to the song and check the score before you play from
it.

## Problems and solutions

| Problem | What to do |
|---|---|
| "SongToMIDI cannot start from inside the ZIP file" | Right-click the ZIP file, click **Extract All…**, and start SongToMIDI from the extracted folder. |
| The installation stopped | Usually the internet connection stopped. The installer waits some minutes for the connection, and it tries a failed step again by itself. If it stops, start **SongToMIDI.bat** (Windows) or **SongToMIDI.command** (Mac) again. The installer continues. It does not download again the parts that it already has. |
| "Windows did not let the SongToMIDI installer start" | The computer blocks PowerShell scripts (on some work or school computers). Ask the person who manages the computer to allow SongToMIDI. |
| "SongToMIDI needs about 9 GB of free disk space" | Delete files that you do not need, then start the installer again. |
| SongToMIDI starts with an error | Open **Settings** and click **Repair SongToMIDI**. SongToMIDI closes, checks every part, repairs the parts that do not work and opens again. Your settings and the downloaded models stay. |
| SongToMIDI does not open | Start **SongToMIDI.bat** (Windows) or **SongToMIDI.command** (Mac) in the downloaded folder two times. The first time it starts SongToMIDI. The second time it checks and repairs SongToMIDI. |
| SongToMIDI does not use the NVIDIA graphics card | In step 2, **Quality**, click **Use graphics card** under the note about the graphics card. SongToMIDI closes, finds a PyTorch version that runs on the card (a download of 2 to 4 GB) and opens again. If SongToMIDI says that the graphics driver is too old or does not answer, install the newest driver from [nvidia.com](https://www.nvidia.com/Download/index.aspx), then click **Use graphics card** again. Cards with less than 3.5 GB of memory and very old cards (GTX 600 and 700) cannot be used. |
| It is very slow | Computers without a graphics card take 20 to 45 minutes for a song. After each song, SongToMIDI measures the speed of your computer, so it can select a better quality later. **Quick** is quicker, and its notes are as exact as the ones of **Medium quality**. |
| "There is not enough memory" | Close other programs, then try again. Or choose **Quick** in step 2, **Quality**. |
| "This recording is … minutes long. It needs about … GB of memory" | A recording of an hour or more needs more memory than a song. Cut it into shorter parts with an audio program, for example Audacity, then open each part. |
| The file cannot be saved in your folder | Click **Change folder** and choose another folder. On Windows, the "Controlled folder access" protection can block a folder. |
| A song is not in the list | Click **Search more places** under the results: SongToMIDI also searches all of YouTube and SoundCloud. If there is still no result, the window shows other spellings to try. You can also paste a link to the song (from YouTube, SoundCloud, Bandcamp, Spotify, Apple Music or Deezer), or open an audio file. |
| "SongToMIDI found no other copy" | YouTube did not let SongToMIDI download the song, and SongToMIDI found no other copy with the same title, artist and length. Wait some minutes and try again, choose another version of the song, or open an audio file. On a VPN, turn the VPN off. |
| The window shows "SongToMIDI has not reported progress for more than a minute" | A long step can be silent for some time. Wait some minutes. If nothing changes, click **Stop**, then try again. |
| SongToMIDI or the computer stopped during a conversion | Start SongToMIDI again. It tells you that the last conversion did not finish. Click **Convert it again**. |
| SongToMIDI is already open | When you start it a second time, the open window comes to the front. SongToMIDI does not open two copies. |
| The style on the keyboard does not sound like the song | The band follows your left hand. Play the chords of the song: **Lyrics with chords** shows them. |
| SongToMIDI does not show the keyboard | Use the port **USB TO HOST** (the square one), and no USB hub. Turn the keyboard on. On Windows, close Yamaha's apps and BandLab, and install Yamaha's [USB-MIDI Driver](https://usa.yamaha.com/support/updates/) if the keyboard still does not show. |
| "The keyboard did not answer" | Stop the style and the song on the keyboard, then try again. |
| The style plays only drums | Turn on **ACMP** on the keyboard, and play a chord with your left hand. |
| Yamaha's app shows wrong instruments or other sections, or it leaves instruments out | In the app, click **Setting**, turn on **Utilize Song Meta Events for assigning Sections/Parts**, and open the file again. The app writes "Piano" for each empty channel: SongToMIDI uses channels 9 to 16. |
| A part of the style is too loud or too soft on the keyboard | On the page **Keyboard style**, move the slider of the instrument. Then save or send the style again. |
| The buttons start on the wrong beat | On the page **Keyboard style**, open **Sounds, volumes and key** and change **Beat 1**. |
| Something else | The window tells you what happened. Click **Open the log file** and send that file when you ask for help. For a problem during the installation, send the file **install.log**: it is in the folder **logs**, where the separation models are (see [Where SongToMIDI keeps its files](#where-songtomidi-keeps-its-files)). |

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

[SECURITY.md](../SECURITY.md) lists every connection, every file that SongToMIDI keeps, and every check.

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

The uninstaller always removes the program and its parts (about 3 to 5 GB). It asks if it must also remove the downloaded models (about 1 to 2 GB), the history of your last songs and your settings. Your MIDI files stay.
