# SongToMIDI for experts

How SongToMIDI works, the terminal version, and how to develop it. For normal use, read the [README](../README.md).

## How it works

| Step | What happens | Made with |
|---|---|---|
| Find | Searches YouTube Music (and YouTube and SoundCloud when nothing matches well), or reads the link or file | [ytmusicapi](https://github.com/sigma67/ytmusicapi), yt-dlp |
| Download | Downloads the best audio stream | [yt-dlp](https://github.com/yt-dlp/yt-dlp), ffmpeg |
| Separate | Splits the song into vocals, drums, bass, guitar, piano and other | [audio-separator](https://github.com/nomadkaraoke/python-audio-separator) |
| Notes | Writes down the notes of each instrument from its own track | [dettato](https://github.com/kobimusic/dettato) |
| Split | Separates the Vocals track into lead and backing vocals; reads the two channels of the Guitar track | audio-separator |
| Combine | Puts the tracks into one MIDI file, removes sounds that leaked between tracks, and splits melody from chords | pretty_midi |
| Sounds | Hears what each instrument sounds like and gives its track the nearest sound | [CED-tiny](https://huggingface.co/mispeech/ced-tiny) (comes with SongToMIDI), `sounds.py`, `library.py`, `keyboards.py` |
| Beats | Listens to the whole recording and finds the beats and the bar lines | [Beat This!](https://github.com/CPJKU/beat_this) (the small model comes with SongToMIDI), `beats.py` |
| Score | Finds the time signature and the key; writes the score sheet and MusicXML | `score.py` |
| Voice and bass | Measures the pitch of the singer and of the bass, and chooses their notes with it | [SwiftF0](https://github.com/lars76/swift-f0) (comes with SongToMIDI), `singer.py` |
| Chords | Listens to the whole recording and finds the chord of each beat, together with the notes | The network of [Jiang and others 2019](https://pypi.org/project/lv-chordia/) (comes with SongToMIDI), `chords.py` |
| Sections | Finds the parts of the song and the sections for a Yamaha keyboard | [All-In-One](https://github.com/mir-aidj/all-in-one) (comes with SongToMIDI), `sections.py`, `variations.py`, `yamaha.py` |
| Finish | Keeps the MIDI file, the recording and the sound of each instrument (Ogg Vorbis) in the cache folder. The window saves only the files that the user chooses, from there; the terminal version writes its files now | `pipeline._keep`, `saving.py` |

| Separation setting | Model | Tracks |
|---|---|---|
| Best quality | BS-Roformer SW | vocals, drums, bass, guitar, piano, other |
| Medium quality (up to 0.33: Good) | Demucs htdemucs_6s | the same six tracks, less clean |
| Quick | Demucs htdemucs | vocals, drums, bass, other |
| Do not separate | — | the whole song goes to the note writer |

- **Notes on the beat** (`beats.tighten`, 0.38; owner, 2026-12-27: "why is everything not playing on beat"). The note writer hears some notes too early or too late, above all of strings and horns, which get loud slowly. Up to 0.37 the MIDI file
  kept these errors. Now each note goes to its place in the beat of the recording: sixteenths, triplets or the swing of the song (`rhythm`, `snap`). First, a delay of a whole track up to 40 ms goes away. Notes that are more than 55 ms from
  each place stay where they are, and so do fast runs (two notes would sound together) and a tremolo. The tempo map still follows the band. Measured on 3 complete RWC songs with true notes: notes more than 35 ms from their true place
  8.6 to 3.9 % (rock), 17.2 to 14.6 % (fast swing), 0.7 to 0.5 % (pop). On 44 songs with exact notes and made-up errors of 12 ms, 0.4 % of the notes land more than 45 ms from the correct place.
  In the 22 recordings of the buttons test, 23 % of all notes were less than 5 ms from a place of the beat, and now 83 %. The hits of the Mains next to those of the recording (spectral flux in 5 bands, 1 = the same): 0.36 to 0.39 for all, 0.24
  to 0.30 for the 10 live songs ("Wonderful Tonight" 0.16 to 0.39, "Desperado" 0.13 to 0.20); 2 songs got a little worse.
  0.40: the second start of one stroke (25 to 50 ms after the first) came to the same place, and then cut the note to 20 ms: in "Desperado", strings of 9 s were lost, and 18 of 22 real songs had such notes. Now they are one
  note. Six even notes in a beat stay even.
- **The sounds of the app** (`library.speaks`): the strings of the library were heard 76 ms after the start of the note, pads 84 ms. For the user they now start in their middle: 8 ms.
- The MIDI file plays back like the song. Bar 1 starts at 0 s, so the
  notes move later by less than one bar (the saved MP3 and WAV files move with them). A steady song gets one tempo
  (the slope of a straight line through the beats); a song that changes speed gets a tempo map from the beats,
  smoothed over 9 beats. A steady song that slows down only in its last 16 beats (by 3 % or more) gets one tempo,
  then the beats of the ending; faster last beats are a mistake of the beat tracker, so the song keeps one tempo. Past the last beat found, the beats go on at the median step of the last 8 beats. The file also has
  the time signature and the key.
- **Velocities** (`dynamics.py`): the note writer's velocity is its confidence, not the loudness. Each pitched note
  gets the level of its track (RMS in 50 ms pieces, the loudest piece in the first 120 ms of the note) next to the
  95th percentile of the track: velocity = 100 × 10^(dB / 40), from 1 to 127. Drum hits keep the drum writer's
  velocity.
- **Volumes of the MIDI file** (`balance.song`, 0.44; owner, 2026-12-28: "I thought I told you to auto-level the instruments so they have the same relative volumes").
  Up to 0.43 only the style had automatic volumes. Now each track of the MIDI file has one too (controller 7 at the start): with it, the track is as loud as each other
  track while it plays (`EACH`, as in the style). The velocities stay, so a quiet verse is still quieter than the chorus. All drums of a MIDI file share channel 10, so the
  second drum track gets the volume of the first one, and its velocities do the rest. A MIDI file of the history gets its volumes when it is saved again
  (`balance.with_volumes`). Measured with FluidSynth and the sound set FluidR3, each track of 20 real songs alone: from the softest to the loudest track 14.1 dB before and
  5.6 dB now (the middle of the songs), and 48 % and 15 % of the tracks are more than 3 dB from the middle one. A music program that ignores controller 7 plays as before.
- **Bends** (`bends.py`, 0.44; owner: "how does the app handle guitar pitch bends/hammers/slides"). The note writer knows only keys. Up to 0.43 a bent string was one or two
  plain notes. Now the pitch meter (`swiftf0/`) hears the Guitar track, and the path of the string goes into the MIDI file as pitch bends (2 semitones up or down at most, the
  usual range). A hammer-on, a pull-off and a slide to another fret stay two notes, and the bend leads into the second one. Rules: the note sounds alone in its track (a pitch
  bend moves all notes of a track), the meter hears the string near the key in 60 % of the note, the first 48 ms do not count (the meter still hears the note before),
  and the first 8 overtones are 6 dB stronger at the bent pitch than at the key. Measured, the time in which the pitch of the file is within 0.3 semitones of the string:

  | | Steady notes, 0.43 | Steady notes, 0.44 | While the string moves, 0.43 | While the string moves, 0.44 |
  |---|---|---|---|---|
  | 17 solos on real guitars (GuitarSet) | 92.5 % | 93.8 % | 45 % | 61 % |
  | 16 solos of known songs, played by FluidSynth over a soft band | 88.7 % | 88.9 % | 41 % | 53 % |

  In 16 solos of real records (RWC Popular), 61 notes get a bend. The true notes of that set do not have each slide into a note, so they cannot say how many are right. There, the
  solo and the chords are often in one part, and then most bends cannot be written. The notes themselves in GuitarSet: 94 % of the plain notes have the right key and start, 89 % of the hammer-ons, pull-offs and
  slides (1 to 3 semitones, same string), 83 % of the bent or shaken ones. **Tested and not used:** to join two notes that are one bent string (the pitch moves smoothly, and no new stroke):
  it also took 13 to 19 % of the real strokes and hammer-ons of GuitarSet away. The score sheet has no bends.
  **In the style** (0.45): 44 of 58 styles of Yamaha keyboards have pitch bends too, in Mains, fills, intros and endings. The bends of each note that a button has go with it (`yamaha._bends_in`) into the
  style file (both versions of the part, 2 semitones, and each section starts with a string that is not bent), into the file for Yamaha's app, and into the sound of the page (`library.render`). Only a note that sounds alone in its part of the style gets one.
  **Tested and not used** (0.45): bends of notes that play together with chords. In 16 solos of real records, 127 notes have a confirmed bend and 61 of them sound alone. With the others, the time in which the pitch is right goes down (50.1 to 47.8 % for steady notes, 13.4 to
  13.2 % for moving ones). And "a piano that bends is a guitar": 0 of 47 real pianos have a bend in the Piano track of Medium, but only 1 of 95 real guitars has 3 of them there, so the rule would nearly never help.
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
- **One bass in the Bass track** (`merge._one_bass`, 0.40). The note writer hears each track at the same loudness, so in the Bass track it also writes the voice, the
  guitars and the strings that leaked in, and it often gives the bass itself another name ("synth lead"). Up to 0.39 the part with the most notes became the bass when no part
  had the name of a bass: in 5 of the first 24 test songs, this was a leak. Now the loudness of each note in the track decides. In the 28 test songs, the notes that the bass plays are 0
  to 18 dB under the loud notes of the track, and the leaks 25 to 50 dB: a note that is 24 dB softer is not the bass. Then: one note at a time (of two notes that start together, the
  lower one, except when it is much less sure), and no high note over a low one.
  Measured on 48 pieces of 20 s from 48 songs (RWC Popular, Medium; starts within 60 ms), the rule was made on the first 28:

  | Bass, F1 (part of the written notes that is correct) | 0.39 | 0.40 |
  |---|---|---|
  | All 48 songs | 0.61 (53 %) | 0.81 (83 %) |
  | The same, in any octave | 0.78 (72 %) | 0.92 (94 %) |
  | The 20 songs that the rule has not seen | 0.65 (60 %) | 0.77 (79 %) |
  | The same, in any octave | 0.83 (79 %) | 0.93 (94 %) |
  **The octave of the bass** (`singer.in_octave`, 0.41): the pitch meter of the singer (below) also hears the bass, two times as fast, because it does not know tones under 47 Hz. When it measures a tone one octave higher or lower
  than the written note, the note goes there. In 2 of the 48 songs, the true notes that people wrote are one octave away from the recording; without them, the exact notes have F1 0.88 (0.40: 0.87, with a rule about the strength of
  the tone one octave lower, which is withdrawn). On the three songs of the table of the four qualities, the old rule was wrong for one of them: 0.56, 0.73 and 0.70 (Best, Medium, Quick) become 0.91, 0.93 and 0.93. On 15 more songs that no rule had seen, nothing changes (0.86 and 0.86): nearly none of them has this error. In one more song,
  the recording has the tone one octave under the notes of people (-11 dB; in other songs -24 to -43 dB). **Tested and not used:** the notes 1 to 6 s around a note decide with it (0.87, not 0.88, and 0.87, not 0.86, on the unseen songs).
  A "double bass" in the Other track next to a real bass is the left hand of the piano, or the low strings of a guitar (67 of its 75 notes in a test song): these notes go to that instrument (`merge._second_bass`).
- **Soft notes in the Vocals track** (`merge._drop_soft`, 0.40): a note that is 24 dB softer than the singer is an instrument that leaked in, above all where nobody sings. On 26 test songs,
  59 % of the written notes are correct now, not 52 %, and 66 % of the sung notes are found, not 67 % (starts within 0.1 s, in any octave).
- **One singer sings one note at a time** (`singer.py`, 0.41). The note writer hears the Vocals track as an instrument with many voices: it also writes the instruments that leaked in, the overtones and the echo. A very small network for the
  pitch of one voice, SwiftF0 (14,386 numbers, 135 KB, MIT licence), measures the singer 62 times a second: on the Vocals tracks of Medium it is right in 90 % of the sung time, and it needs 0.4 s for 20 s of sound. Then each moment belongs to
  the note of the note writer that has this pitch, a note is as long as the voice holds its pitch, and a pitch that the singer holds for 0.18 s and that has no note gets one. The note writer still says when most notes start: from the pitch alone, each
  glide from note to note would be some short notes. Only for the lead vocals, or for a song in which the voices model looked for backing vocals and found none (`Stem.one_singer`): else a second voice would be lost. Measured with the pitch of the singer that people corrected (RWC Popular, each 10 ms, Medium, pieces of 20 s):

  | Voice, exact octave | 0.40 | 0.41 |
  |---|---|---|
  | 27 songs: the part of the written time that is the note of the singer | 42 % | 82 % |
  | The part of the sung time that has its note | 77 % | 75 % |
  | 20 more songs, which no rule had seen: the part of the written time that is the note of the singer | 50 % | 84 % |
  | ... F1 of all 20, and of the worst of them | 0.61, 0.37 | 0.80, 0.73 |
  | Starts of notes that are correct (0.1 s, in any octave) | 46 % | 70 % |
  | Starts that are found | 67 % | 62 % |

  The true MIDI notes of the voices in RWC are often one or two octaves too high: in 11 of 14 songs, the octave of SongToMIDI agrees with the measured pitch. The places of the words of the lyrics are as exact as before (4 songs, 850 words: 0.21 s in the
  middle, 0.40: 0.22 s). **Tested and not used:** the voice of another separation model (Quick), or the mean of both, for the notes of Medium: with the pitch meter there is no difference; the notes from the pitch alone (starts: F1 0.53, not 0.66).
- **The song corrects its own notes** (`repeats.py`, 0.46; owner, 2026-12-28: "fix the weak stuff"). The sound has no more information about a doubtful note (see The limit of the note writer), but the song has: most bars come again. SongToMIDI
  compares each bar with the 12 nearest other bars (what the bass, the drums and the band start on each quarter of a beat) and looks, for each note of guitar, piano and the other instruments, in which part of them it is there too (`_again`). A note goes away
  when the note writer is not sure of it and it is missing the other times (`steady`). When it was only a second start of a note that sounds, that note goes on. Three limits keep right notes:
  - A solo is new music each time. So a note is compared with how often the other notes of its own instrument come again around it (`_usual`). Without this, a distorted solo lost 45 % of its right notes, and a lead guitar 31 %.
  - Soft picked strings give notes of which the note writer is not sure, and they are right. The song says this too: its doubtful notes then come again nearly as often as the sure ones (`_trust`).
  - Bars that are not like others, songs with no steady beat, the voice, the bass and the drums stay as they are.

  Measured on 10 complete songs of RWC Popular with true notes, 4 separated with Best and 6 with Medium, after all other clean-up. The limits come from 7 songs; the last 4 of the 10 had no part in them:

  | Guitar, piano, strings and others together | 0.45 | 0.46 |
  |---|---|---|
  | Written notes that are right | 58.1 % | 62.0 % |
  | True notes that are found | 60.8 % | 59.7 % |
  | F1 | 0.585 | 0.600, better in 10 of 10 songs |
  | Wrong notes in a song | 1,617 | 1,317 (19 % fewer) |
  | Right notes of single lines and solos, and of chords, that stay | | 98.4 and 99.2 % |

  A stronger limit gives fewer wrong notes and the same F1 (31 % fewer), but the solo of a distorted guitar then loses 31 to 40 % of its right notes. Of the notes that are still wrong, a third are a second start of a note that sounds, and a quarter have the right name in another octave.
- **The Mains come from the bars whose notes are sure** (`repeats.surer`, `variations.SURER`, 0.46). In one song, the notes of some bars are 87 % right and those of others 25 %. The app cannot see this, but the note writer is surer in the better bars: in 10 of 11 songs (rank correlation 0.41 in
  the middle, up to 0.9). So each bar gets a number, and of two places that are as good for a Main, the surer one wins. In the Mains of 11 songs, with both changes of 0.46, 62 % of these notes are right (0.45: 55 %) and 60 % of the true ones are found (60 %), F1 0.559 to 0.593. Weights from 1.5 to 10 all
  give a better result, and the Mains are as even as before (0.9 dB between their loudest and softest bar). A song in the history that an older version made has no such numbers and keeps its buttons.
  **Withdrawn: second strikes** (0.4 to 0.45). A note went away when its pitch did not get 3 dB louder at its start while an earlier one still sounded. On 2 artificial songs, 85 % of these notes were wrong. On real songs, 38 % of them were right (28 pieces of 20 s, 580 notes), in 7 songs more than half,
  and the notes were a little better without this rule (F1 0.572, not 0.566). The repeats do this work now.
  **Tested and not used** (0.46): to put in the notes that a bar does not have and most of its repeats have (17 to 40 % of them are right, so it adds more wrong notes than right ones); the mean of the numbers of the note writer over all repeats, before it decides (F1 as good as this rule, but it needs the inner
  numbers of the network); to let the repeats choose the track of a note (3 to 4 % of the notes move, 1 % more are on the track of their instrument).
- **The same result each time:** the Demucs models move the song by a random time before they listen to it. SongToMIDI gives
  them the same start value, so a song gives the same notes in each conversion on one computer.
- **More drum hits** (`notes.drum_hits`, 0.40). The drum model says for each key how sure it is, and dettato takes 0.5 as the limit for all of them. The model also has three networks for the drums of an
  orchestra, which run for each song: the mean of both finds more. In a separated Drums track, snares (0.35), toms and cymbals (0.4) are correct at lower values; the bass drum, the hi-hat and the shakers are not. Doubtful
  hits of a kind of drum count only in a song that has sure ones. Of a snare, a side stick and claps at one moment, only the surest one counts, except when the others are over 0.5 too. The time of a hit is between
  two frames of 20 ms: 3.3 ms from the true time in the middle, not 5.5. Measured on 46 pieces of 20 s with true notes (RWC Popular, Medium; found / correct):

  | | Bass drum | Snare | Loud snare hits found | Hi-hat | Cymbals | Toms | All (F1) |
  |---|---|---|---|---|---|---|---|
  | 0.39 | 94 / 90 % | 64 / 91 % | 85 % | 84 / 85 % | 52 / 80 % | 26 / 81 % | 0.825 |
  | 0.40 | 95 / 89 % | 71 / 85 % | 91 % | 89 / 81 % | 65 / 69 % | 36 / 71 % | 0.834 |

  The limits are chosen on these pieces. With limits from other songs (6 groups), the snare has F1 0.774 (0.39: 0.749), the cymbals 0.658 (0.633) and the toms 0.461 (0.395). A first try with 0.25 for the snare was better
  on 27 songs and worse on the 19 others. A song that is not separated keeps the limits of dettato: there, the lower ones give more wrong hits than correct ones.
- **Congas and bongos** (`notes._hands`, 0.41). Up to 0.40 nearly none were found. The drum model hears them, but it is only 0.13 sure in the middle, and no fixed limit works. Now a value of 0.12 is enough when 4 clear hits (0.35) are less than
  10 s away. In 48 pop pieces, 9 have hand drums: 46 % of their hits are found (0.40: 9 %), 94 % of the written ones are correct, and none of the 39 others gets one. In 28 pieces of other genres (RWC Genre), which no rule had seen: 37 % (0.40: 19 %),
  75 % correct, one wrong song. In 17 more pop songs, the model hears no conga at all in the 2 songs that have them, and one song without congas gets some, as in 0.40. All kinds of drums together, F1 with the exact kind: 0.705 to 0.722, and 0.526 to 0.556 in the other genres.
  **Tested and not used:** the same rule for cowbells, triangles, wood blocks and toms; a rule against a shaker or a tambourine that is only the hi-hat (`merge._one_key` does it already); a ride cymbal only where it is surer than the hi-hat (0.696 to
  0.708 on 17 songs, 0.573 to 0.567 on 28 others).
- **One key for each drum hit** (`merge._one_key`): the drum model writes one snare hit as two kinds of snare (38 and 40), and a hi-hat
  hit also as a cabasa or a tambourine, with a probability just over its limit. SongToMIDI keeps one kind of snare, one kind of hi-hat
  at a time, and removes a shaker or tambourine whose hits are at least 90 % at a hi-hat hit, if it is not clearly louder than the hi-hat.
  Measured on real songs with known notes: the number of drum hits for each true hit fell from 1.6 to 1.05, and no bass drum, snare or
  hi-hat was lost.
- **Ghost notes:** a pitched note shorter than 80 ms, with a confidence under 40 % of the median of its part, and with
  no other note of its part within 1 s, is removed. Drum ghost notes stay: they are music.
- The window lists everything that was removed under **Left out**. To keep everything, use
  `--no-clean-up`.
- **Beats and bar lines** (`beats.py`): the Beat This! network (Foscarin et al. 2024) says for each 20 ms how sure it is
  of a beat and of a bar line. A Viterbi path through a bar pointer finds the one count that fits best: 3, 4 or 6 beats in
  a bar, 48 to 214 BPM, with a cost for each change of the tempo and for a bar that ends early. When 3, 4 and 6 fit about
  equally well, the accents of the notes decide. Then each beat moves to the weighted median of the bass drum, snare and
  bass notes around it (8 beats on each side). Measured: 14 clips of 30 s (GTZAN, marked by hand) have all bar lines
  correct in 64 % (29 % with the notes alone, as before 0.11); on 7 made-up songs with known bars, the bar lines are 0.5 to
  2 ms from the truth on average. When the network cannot run, the notes give the beats.
  **One speed** (`_one_speed`, 0.38): in a live song, the count could go from one beat to one that is two times as fast. In "Desperado" the verses had 60 beats a minute and the choruses 120, the style played both at 71, and nothing was on the beat.
  Now such a song is counted again with beats of one length, and this count wins when it fits nearly as well: 95 % of the free count, or 70 % when the speeds differ by a factor of two. Desperado, "We Belong Together" and "This Magic Moment"
  now have one speed. A bar of one beat is not possible any more. On 169 songs and clips with marked beats (61 Harmonix, 27 RWC, 81 GTZAN), the result is the same as before (beats 0.951, 0.985, 0.891): songs that really change their speed keep it.
  **A second look at the bar lines** (`first_beats`, 0.39): the network alone sometimes heard the bar lines two beats late for a part of a song, and the count then had two short bars that the song does not have. Now the chords, the bass and
  the bass drum decide with it, and a short bar costs more. Measured on 202 complete songs with marked beats (RWC Popular and RWC Genre, only for this test) and their true notes with made-up errors: in 161 songs with a band, bars F1 0.933 to 0.938
  on the half that made the rule and 0.949 to 0.955 on the other half; 7 songs got better and none got worse. Of the 100 pop songs, 97 have the correct beat, 1 has exactly half of it, and 93 have correct bar lines. Without a band (classical, solo songs, Indian and Japanese traditional
  music), 10 of 42 have the correct beat: the style is not made for these.
  **The snare, and there and back** (0.45; owner, 2026-12-28: "Make sure style parts follow the beat, time signature and everything else about the original song very accurately"). Two rules in this second look. A snare counts against beat 1 where it
  plays on some of the 8 beats before and after and not on others: a count that is one beat late has the back beat on 1 and 3 (`_news`). And a count that moves by half a bar and later moves back, with no other short bar in the song, needs clear bar lines between (`_there_and_back`): in two
  sets of songs (163 with a band of RWC, 61 of Harmonix), the bar lines between two real short bars are 6.8 to 12 surer for each bar (11 pairs, one has 3.7), and between two wrong ones 4.5 to 6.4 (3 songs). Of the 100 pop songs, 95 have correct bar lines now (0.44: 93), of the 60 other songs with a band 44 (42), and no song that was right got wrong.
  The time signature: 60 of 61 complete songs of Harmonix are right, with all in 3/4 and 6/8.
  **The same music has the same count** (`_same_count`, 0.46): a wrong short bar divides the song, and the second verse then has its beat 1 where the first one has its beat 3. Now each count of each piece is tried: how likely its bar lines are, how many short bars the song needs,
  and how much of the music that comes again (pieces of 8 beats: bass, drums and band) gets the same number again. Of the 102 songs of RWC Genre, 51 have correct bar lines, not 47 (of the 60 with a band 46, not 44): a reggae, a samba and two others. Of the 100 pop songs, 95 as before, and no song that was right got wrong.
  The weight of the repeats can be 6 to 12 with the same result.
  **Tested and not used** (0.45): the bar lines that All-In-One hears in the separated tracks (its networks have them too). In 20 songs, most of them with wrong bar lines or beats, it corrects 2 to 3 pop and house songs and makes 2 to 3 of samba, reggae and fusion wrong. A decoder for
  songs that slow down before their last chord (24 of 163 songs; it lets each beat be longer than the one before, up to 3 times): in the last 12 beats, 11 of these songs are right, not 8, but 2 to 6 of the steady ones get wrong; when the last chord must be on beat 1: 8 and 8.
  **5/4 and 7/4** (0.40): the count also tries 5 and 7 beats in a bar, but only when the usual count has bars that end early or bar lines that nobody hears, and it takes them only when 80 % of their bar
  lines are heard and the path is 5 % better. The 202 songs give the same result as before; made-up songs in 5/4 and 7/4 at 120 to 190 beats a minute now have all their bar lines.
  **Short bars** (0.40): the MIDI file gets a new time signature where the bars change (2/4 between bars of 4/4). Up to 0.39 it had one, and after a short bar only half of the bar lines of a
  music program were at their places. In 15 songs with a short bar, the bar lines of the file went from F1 0.62 to 0.76.
  **A fast swing** (0.40): triplets in beats shorter than 0.5 s are a swing in 4/4. Before, a song with 167 beats a minute was "12/8" with 252.
  **A sudden change of the tempo, or a pause** (0.40): the mean over 9 beats bent the beats around it by up to 0.15 s, and the notes with them. A beat that the mean moves by more than 28 ms stays where it was heard.
  **Steady**: a band that moves 28 ms or more away from one straight line gets its own beats (0.37: 40 ms). In "Ang Huling El Bimbo" the grid was up to 97 ms beside the band, more than half of a sixteenth note.
- **Score engine:** beats and bars from `beats.py` (or from the note onsets: autocorrelation tempo, dynamic-programming
  beats, half-time check from kick and snare, metre from the accents on the beats), key by Krumhansl–Kessler profiles, spelling on the
  line of fifths, a 16th-note or triplet grid, and note values split at the strongest metric position (Gould,
  *Behind Bars*). The window draws the score with [VexFlow](https://github.com/0xfe/vexflow) and the Bravura font.
- **Split into parts:** the Vocals track goes through a karaoke model (Mel-Roformer karaoke for Best quality, VR
  6_HP-Karaoke for the others); its "rest" is the backing vocals, used when it is at least 0.18 of the Vocals track
  (RMS). A backing note of the same pitch that starts while a lead note sounds, or up to 0.3 s after it, is the lead
  again (a double or an echo): when 50 % or more of the backing notes are like this, the two become one part;
  otherwise these notes leave the backing part unless they are louder there. In a song longer than 80 s, the model hears the 4 loudest pieces of 10 s first, each one alone: when
  fewer than two of them have backing vocals of at least 0.18, the song has one singer, and the long split does not run (0.36). One piece is not enough: in a short piece, the model can take the lead voice itself for backing vocals. Several pieces in one file sound like several singers to the model.
  Measured on 120 s of 3 songs with the model of Medium: 2, 0 and 4 of the 4 pieces have backing vocals, and 0.28, 0.02 and 0.38 of the whole. With Best, the look takes 1.7 minutes on 4 cores at 2.3 GHz, and the whole split of a song of 113 s takes 12: the conversion of this song with one singer needs 15 minutes, not 25. The Guitar track is split by channel when the side signal is at least
  0.5 of the mid signal (RMS). The note writer hears the whole track one time, and each note goes to the channel where it sounds, or to both when they are less than 6 dB apart
  (0.36, `pipeline._passes`). Notes in both channels stay in the louder one, and when 50 % or more of the notes of
  the smaller side are in both, the two become one part. Melody and chords
  (`merge.tune_mask`, 0.24): a tune is 2 semitones or more above the chords around it (or 8 above the rest of its own chord), and in each 10 notes it goes on
  mostly in small steps, does not ring into the next note, and does not come back all the time. A picked chord has none of this, so a guitar that only
  accompanies stays one part. Each side needs 30 notes, and the melody 3 % of all notes. Use `--no-split` to turn it off.
  **How reliable** (true notes of RWC Popular, only for this test): 42 pairs of a lead guitar with its accompaniment in one part: 90 % of the notes in the
  melody part are the lead guitar (0.23: 25 %), and 14 % of all lead notes are found (0.23: 22 %): when it is not sure, the guitar stays one part. 237
  accompaniments alone: 5 % are split without a reason (0.23: 18 %). Left and right guitar: in a song with two different guitars, 92 to 93 % of the
  notes that only one of them plays are on its side. The Boxer (Simon & Garfunkel): 0.23 cut its picked guitar into 1,114 "melody" notes (76 % leaps of 5
  semitones or more, 85 % still ringing in the next note) and 3,919 "chords" in the same range; it is one guitar now.
  Lead and backing vocals (40 to 50 s of 2 songs, VR model): of the 198 notes in the lead part, 3 belong to the second voice only; of the 372 notes in the
  backing part, 6 belong to the lead only. So the two are apart, but the backing notes themselves are weak: only 66 of them are in the true notes, which
  have one second voice (the recordings can have more).
- **Chords** (`chords.py`): the notes without the vocals, as 12 pitch classes for each beat, in the harmony and in the bass. Each of 14 chord
  types gets points for its notes and loses points for all others; the bass speaks for the root. Bars that come again in a phrase of 4 bars
  share what was heard (as in Mauch 2009), so a wrong note in one verse does not change its chord. A Viterbi path pays less for a new
  chord on a bar line than inside a bar. A chord with no third (a guitar that plays root and fifth) gets the third of the key.
  **The recording says it too** (`chords.hear`, `chordnet`, 0.41): five small networks (500,000 numbers each, MIT licence, trained by their makers on 1,217 songs) listen to the whole recording in pieces of 23 s. What they say for each chord is added to
  what the notes say, with the same weight. The two make different errors: together they are better than each of them. The networks also know the bass note of a chord (C/E) and its third, so with them the rule for chords with no third
  is not necessary. Where the network is 50 % sure that a beat has no chord (drums alone, a break), the chord before it goes on. Each of the 5 networks has learned from 4 of 5 parts of these songs, and the 100 test songs are probably in it. So the numbers below use for each song only the one network that knows it least: probably the one that did not learn from it;
  SongToMIDI uses all five, which is a little better. Chords marked by people (RWC Popular, only for this test):

  | The part of the time that is correct | The notes alone (0.40) | With the network | The network alone |
  |---|---|---|---|
  | Root and third, 22 pieces with the notes of SongToMIDI | 84 % | 89 % | 84 % |
  | Root, third and seventh, the same pieces | 65 % | 71 % | 67 % |
  | Root and third, 100 songs, 20 % of the true notes missing | 81 % | 86 % | 85 % |
  | Root, third and seventh, 100 songs | 57 % | 66 % | 65 % |
  | The bass note of the correct chords | 94 % | 96 % | |

  It takes about 20 s of one processor core for a song of 4 minutes, next to the other work of Combine. **Tested and not used:** the whole song at once (86 %, in pieces 87 %, on 13 songs), pieces that overlap (the same, two times the work), more or less
  weight for the network, and its chord changes for the bar lines (93 of 100 songs correct with and without).
- **Key:** the chords say which of the 12 scales the song uses, the notes decide between major and minor and between scales that fit equally
  well. On the same 100 songs, the key signature is correct for 88 (from the notes alone: 81). A last chorus that is 1 or 2 semitones higher
  is found with the same method (98 % of the bars): the style uses it in the key of the song.
- **Sections** (`sections.py`): the All-In-One network (Kim and Nam 2023; 4 networks of 300,000 numbers, trained by their makers on 912
  songs) hears the separated bass, drums, vocals and other instruments. It says for each hundredth of a second how sure it is that
  a new part of the song starts, and which part it is: intro, verse, chorus, bridge, solo, break or outro. A dynamic program over all
  bars then cuts the song on bar lines, with parts of 8 or 4 bars where the song agrees. The vocals correct the result: the
  bars before the singer are the intro, the bars after the last word are the ending, and a "chorus" with no voice is an
  interlude. SongToMIDI has its own code for the network (`allin1/`), so it needs no other library. A song that was not separated has no such parts:
  then phrases that sound alike give them.
  **Are the buttons the right parts of the song?** (0.42) 27 songs of RWC in which people wrote down the sections, with notes that have errors: 99 % of the Mains are inside one part of the song, 99 % are no intro and no ending, and in 24 of 27
  songs the Mains have the verse and the chorus. The name of the Main is right for 88 %. Intro I ends where a part starts in 75 %.
- **The buttons** (`variations.py`, 0.37). A Main is a groove: the usual band of a part of the song, the same from its first beat to its last. The owner, 2026-12-27: "when it loops, it starts quiet and gets
  busy again and again, which is not how a real song works", and "their fills sound so random and do not transition well into the main". The rules of 0.34 took the parts that differ the most, in phrases of up to 8 bars, so a
  Main could be a stop, one instrument alone, or a phrase in which the band comes in bar by bar. The 39 different style files of Yamaha keyboards that JJazzLab has give the lengths:

  | In Yamaha's styles | |
  |---|---|
  | Main A to D | 2 bars (52 %), 4 bars (40 %) or 8 bars (7 %), never more. From A to D: 3.5 to 5.1 instruments, 5.8 to 12.3 drum hits for each beat |
  | Fill In | 1 bar, always; the band goes on in it |
  | Ending | 1 to 3 bars (I), 2 to 8 (II): the last chord on beat 1 of the last bar in most of them, and it rings for the whole bar |

  `variations.py` looks at what the band does in each bar: which instruments play (from the level of each separated track), how loud, how many notes, and the pattern of the drums.

  | Button | What it is |
  |---|---|
  | Main A to D | 4 bars, or 2 when 4 take more than 17 s or no 4 bars are even (8 only in a song with very short bars). `even` says what it costs that an instrument is not in all of them, that a bar is softer or has fewer notes, or that the drums change. `pick` takes the four grooves that together sound like as much of the song as possible, a verse and a chorus first: a rare moment is like few bars, so it is no Main. A is the smallest band and D the fullest. An instrument that plays in less than half of the bars, or with less than a quarter of what it usually plays, is not in it (`yamaha._steady`). When an instrument nearly stops for one bar, it plays its own bar from the same Main there, moved to the chord of this bar (`yamaha._even`) |
  | Fill In | The bar of its Main that fits best after the other Mains, most often the last one, and the drum fill of the song in the second half of the bar (`fill`, `yamaha._arrange`). When the song has no clear fill, or the note writer has a hole there: a short fill on the last beat (`fill_in`) |
  | Intro I, II, III | They end where a verse or a chorus starts (`intros`). I: the intro of the song, 8 bars at most, or 4 when 8 take more than 20 s. II: its last 4 or 2 bars. III: all of an intro that is longer than that (16 bars and 27 s at most), else the next place where the band plays alone before the singer |
  | Break | The bar of the song where the drums or the band stop and start again (`pause`), with no silence of more than 1.5 beats at its start. Before the next Main, the drummer leads in (`lead_in`). When there is none: the band plays beat 1 of a bar and stops, and the drums go on with a short fill (`stop`) |
  | Ending I, II, III | The last bars of the song with its own last chord (`final`): about 4 bars before it (2 in a slow song), 1 bar, about 8 bars, I and III from the start of a phrase. III takes 27 s at most. A song that fades out or stops with no last chord: the bars that lead best to the chord of the key, and this chord for each instrument (`ending`, `last_chord`), which rings for 1 bar, or 2 in a fast song, and dies away |

  Measured on 62 songs of 61 artists (rock, metal, country, soul, disco, ballads, reggae, Latin; English, Spanish and Italian): MIDI files of real songs from the Lakh MIDI dataset (clean subset, CC BY 4.0, only for
  this test), played with a sound set, so that the notes and the instruments are known. The rules were made with 26 of them:

  The second pair of columns is 22 real recordings that went through the whole program with Medium quality (10 English, 6 Filipino, 5 Spanish, 1 Ilocano; country, soul, funk, disco, rock, synth-pop, reggaeton, salsa, bachata,
  bolero, tejano, ballads, folk; 5 of them from 111 to 253 s long, 17 as pieces of 80 s):

  | | MIDI, 0.36 | MIDI, 0.37 | Recordings, 0.36 | Recordings, 0.37 |
  |---|---|---|---|---|
  | Mains in which an instrument starts after the first quarter | 14 % | 0 % | 22 % | 0 % |
  | Instruments of a Main that are silent in one of its bars | 9 % | 1 % | 15 % | 3 % |
  | Mains with more than 3 dB between the softest and the loudest bar | 7 % | 1 % | 26 % | 6 % |
  | Mains in which the busiest bar has more than 2 times the notes of the emptiest | 7 % | 1 % | 9 % | 0 % |
  | Length of a Main in the middle, and the longest | 11 s, 24 s | 8 s, 17 s | 11 s, 27 s | 8 s, 16 s |
  | Bars of the song (without the intro and the ending) that sound like one of the Mains | 80 % | 83 % | | |
  | Mains that are like fewer than 6 bars of the song | 17 % | 12 % | | |
  | Fills with an instrument that the Main does not have | 28 % | 0 % | 8 % | 0 % |
  | Fills in which an instrument of the Main is silent | 34 % | 3 % | 24 % | 6 % |
  | Fills with more snare and toms at the end | 43 % | 93 % | 27 % | 84 % |
  | Songs with a break as busy as a Main | 50 % | 18 % | | |

  **1,339 songs** (0.39; owner, 2026-12-27: "you only tested 22 songs"). The rules for the buttons ran over the 163 songs with a band of RWC and over one song of each of 1,176 artists of the Lakh MIDI dataset. This found what 22 songs did not show:

  | Fault of 0.37 | Cause | Now |
  |---|---|---|
  | A Main, an intro or an ending is silent | A style has 8 parts, but the choice of the bars also counted the instruments that got none | The buttons are chosen again with the instruments that got a part, then each bar is checked and a silent one is forbidden (`yamaha._buttons`, `_silent`) |
  | A long chord comes in late in each round | The bar that was copied had no start of a note, so nothing was copied | A chord that still sounds counts too (`yamaha._even`) |
  | Only one or two Mains | The song was cut into pieces of 1 to 3 bars, or it is one groove all the time | Short pieces go together (`variations.joined`), and the last choices can be nearly the same |
  | A roll of the snare jumps out next to a quiet Main | The drums of a quiet Main are turned up, and the fill with them | At most 3 dB louder than usual (`balance.FILL_OVER`) |

  In the same 487 songs, 0.37 has 6 with a silent button, 4 with an empty one and 8 with an instrument that comes late in a Main. 0.39: 0 silent and 0 late in all 1,339, and 2 with an empty button (one in 7/4).
  **Nine more faults** (0.40, found by an independent review of the 22 real songs and 294 of the songs above):

  | Fault of 0.39 | Now |
  |---|---|
  | The page does not play a shaker (key 82) and 15 other drum sounds: silent on the page, but not on the keyboard. In 9 of 22 songs | Each of the 61 drum sounds of the note writer has a sound (`library.LIKE`) |
  | A few hits of a hi-hat in an intro, a break or an ending are 9 to 17 dB louder than in each Main (3 of 22 songs) | The drums there are at most 3 dB over the Mains (0 of 22) |
  | The groove gets softer when a fill starts: more than 3 dB in 7 % of the fills | The groove goes on as in the Main, and only the hits of the fill itself get softer (0 %) |
  | Hand claps count as a drum kit: a second roll of claps on top of the drum roll (37 of 172 songs with both) | Claps are percussion (0) |
  | The drummer is a moment early on beat 1: the button starts without its bass drum, and plays it at its end | A note up to 0.1 s before a bar line is on it (`beats.on_the_line`) |
  | A drum fill or a crash inside a Main comes back in each round | The bar gets the drums of the bar next to it, and the fill goes to the Fill In button (`yamaha._rolls`, `_no_crash`) |
  | A tambourine stops in the middle of a fill | It goes on |
  | The level slider of a part goes up, and the file stays the same: the volume is at its end (25 % of the piano parts) | The velocities do the rest |
  | A note that starts at the last moment of a button never stops (1 of 882 songs) | It starts two ticks earlier |

  **The changes between the buttons** (0.43; owner, 2026-12-28: "what about the transitions between, to and from intros, mains, break and outros?? what about the parts' length?? can one part be quiet in the beginning then gets more busy at
  the end and gets quieter again when it loops back"). Every possible change in 20 real recordings, the 163 songs of RWC and 588 songs of the Lakh MIDI dataset (3,081 Mains):

  | | 0.42: recordings, RWC, Lakh | 0.43 |
  |---|---|---|
  | Main to itself, to its fill and back: more than 4 dB louder or softer | 0 %, 0 %, 0 % | 0 %, 0 %, 0 % |
  | Mains with more than 2 dB between the softest and the loudest bar | 24 %, 5 %, 5 % | 0 %, 0 %, 0 % |
  | Mains with a softer start and more notes at the end | 2.5 %, 0.2 %, 0.2 % | 0 %, 0 %, 0 % |
  | Songs with a silent bar in an intro, or in an ending before its last chord | 1, 0, 5 | 0, 0, 0 |
  | Songs with a break that is silent for more than 1.5 beats before the Main | 0, 3, 21 | 0, 0, 0 |
  | Songs with an intro that stops more than 1 beat before the Main | 0, 3, 7 | 0, 0, 3 |
  | Longest Intro I, Intro III, Ending III | 34 s, 52 s, 37 s | 20 s, 27 s, 28 s |

  `balance.even` changes the velocities of all instruments of a bar together, so they stay in balance. From an intro into Main A, 9 to 12 % of the changes are more than 4 dB (RWC and Lakh), as in the songs themselves at the same place (10 to 12 %). But 24 to 31 % of
  the instruments of the intro stop there (in the songs: 8 to 16 %), because Main A is the smallest band. In 51 styles of Yamaha keyboards, 3 % (Intro A, often drums only), 16 % (B) and 22 % (C) of the instruments stop at Main A. In half of the songs, the part after the intro
  sounds like Main B, C or D: there the player can choose that one. **Tested and not used** (0.45): Main A is always the band after the intro (31 to 26 %, but then A has more instruments than B in 10 of 41 songs, not in 3). A break is 2 dB softer than its Main in the middle: that is what a break is.

  **The steps between the parts** (0.47, `steps.py`; owner, 2026-12-28, about changes from an easy quiet part to a busy loud part). The table above was the wrong question: it never compared one Main with another Main, and its averages hid the faults. In 51 styles
  of Yamaha keyboards, a band **grows** from Main A to Main D: one step is 1 dB, 1.6 drum hits and 0.8 other notes in each beat, half an instrument comes in and nobody goes away. Up to 0.46, each Main was the best piece of its own part of the song, so the band
  was **another** one at each button: in Desperado, Main A, B and C were a soft piano and Main D the full band; in Tadhana, Main D was the softest. Now `ladder` chooses the four Mains together, and between two pieces that are far apart it puts the fuller one with
  fewer instruments (`rest`) or lighter drums (`lighter`): true notes of the song, nothing made up. `fit` does the same for the intros, the break and the endings next to their Mains, `balance.beside` brings the break and the end of an intro near to the Main in volume, and
  `yamaha._goes_on` fills the last bar of an intro that nearly stops. Main D has all of its piece in 9 of 10 songs. Measured on 81 songs of RWC and 59 of Lakh that were not used for the limits:

  | | Yamaha | RWC: 0.46, 0.47 | Lakh: 0.46, 0.47 |
  |---|---|---|---|
  | One Main up: softer or less busy (the wrong way) | 7 % | 13 %, 0 % | 15 %, 0 % |
  | One Main up: an instrument goes away for another one, or another groove | 11 % | 28 %, 3 % | 34 %, 2 % |
  | One Main up: a jump from quiet to busy and loud | 1 % | 3 %, 0 % | 1 %, 0 % |
  | Main A to Main D at once: the same | 24 % | 15 %, 9 % | 7 %, 0 % |
  | Break to a Main: the same | 11 % | 11 %, 0 % | 4 %, 0 % |
  | A Main to the break: a jump down | 12 % | 11 %, 0 % | 2 %, 0 % |

  "A jump": two of these three: more than 2.5 dB louder; 3.5 more drum hits in a beat, or the full drums start; 2.5 more other notes in a beat. Or 4.5 dB alone. As sound (20 real recordings, `yamaha.piece`): no change between the Mains, the fills, the break and Intro I is
  more than 4 dB louder (0.46: up to 6 %).

  **Four different parts of the song** (0.48, `steps.twins`, `steps._way`; owner, 2026-12-28, about Mains that are all the same part of the song). 0.47 had the small steps, and lost the parts: the easiest way to a small step is the same bars again with fewer
  instruments, and that cost nearly nothing. Now the choice knows which pieces it has already. Two Mains never have the same bars (only a song with fewer than four places has that), a verse and a chorus are always in them, and two places with the same music (the notes
  of the bass and of the other instruments, more than 0.6 the same) cost more than a step that is a little larger. The best two places of each part of the song can be a Main, 12 at most. 20 real recordings, and 41 songs of RWC and 30 of Lakh that were not used for the limits:

  | | Yamaha | Recordings: 0.46, 0.47, 0.48 | RWC | Lakh |
  |---|---|---|---|---|
  | Songs with two Mains of the same bars | | 0 %, 45 %, 0 % | 0 %, 34 %, 0 % | 0 %, 23 %, 0 % |
  | Songs with two Mains of the same music (more than 0.8 the same) | | 45 %, 65 %, 10 % | 42 %, 66 %, 10 % | 47 %, 77 %, 13 % |
  | Songs with a chorus that is in no Main | | 0 %, 10 %, 0 % | | |
  | One Main up: a jump from quiet to busy and loud | 1 % | 2 %, 0 %, 0 % | 0 %, 0 %, 0 % | 1 %, 0 %, 0 % |
  | One Main up: softer or less busy (the wrong way) | 7 % | 18 %, 0 %, 0 % | 14 %, 0 %, 0 % | 13 %, 0 %, 0 % |
  | One Main up: an instrument goes away for another one, or another groove | 11 % | 25 %, 3 %, 10 % | 28 %, 7 %, 11 % | 30 %, 0 %, 4 % |
  | Main A to Main D at once: a jump | 24 % | 5 %, 0 %, 5 % | 0 %, 2 %, 7 % | 13 %, 0 %, 7 % |

  So the steps are a little larger than in 0.47, and as small as in the styles of Yamaha keyboards or smaller. A song that has the same chords and the same riff all the time (La Bamba) has four places that sound nearly the same: that is the song.

  **Intros, lengths, chords and guitars** (0.49; owner, 2026-12-28: "Do the transitions sound like they make sense? no surprise loud instruments at the beginning of intros? intros sound like intros rather than main? i don't have to wait 11years for a part to loop?
  what about chord changes … why do guitars cut off randomly", shortened). 20 recordings, and 41 songs of RWC that were not used for the limits (0.48 and 0.47, then 0.49):

  | | Yamaha | Recordings | RWC |
  |---|---|---|---|
  | Main, in the middle and the longest | 5 to 7 s, 27 s | 9 s, 16 s; now 7 s, 12 s | 8 s, 14 s; now 8 s, 12 s |
  | Intro I and Ending I, in the middle | 2 s, 3 s | 11 s, 12 s; now 9 s, 8 s | 13 s, 11 s; now 8 s, 8 s |
  | Intros that start more than 4 dB louder than their usual beat | 17 to 29 % | 25 %; now 0 % | 11 %; now 0 % |
  | Intro I with at least half of its bars from a Main | | 40 %; now 15 % | 2 %; now 0 % |
  | A Main goes from its last chord to its first one with a step of the song | | 74 %; now 85 % | 77 %; now 90 % |
  | Intro to Main A: the same | | 78 %; now 87 % | 79 %; now 82 % |

  The loud starts had one cause: a note that still rang when the section started was struck again at full strength, with all others at the same moment (`yamaha._cut`, `HELD`). **Guitars**: the separated guitars of 9 recordings next to the written notes. In 8 of 12 guitars, 71 to 92 % of
  the notes before a rest still rang in the recording more than 0.2 s after their written end; in the others 34 to 59 %: a player who damps the strings makes a real rest (Despacito: 13 dB softer after 0.12 s). `dynamics.strings_ring` lets them go on while the recording holds their pitch, 1.5 s at most: 224 silences of more than 0.12 s became 81.
  The true ends in the MIDI files of RWC are where the finger leaves the string, 0.2 s earlier than the sound, so do not judge this with them. On the page a guitar note dies away in 0.3 s (before 0.1 s), and in a
  break that the song does not have, the last chord of the guitars and pianos rings through the bar.

  **The joins: do the parts sound as one?** (0.53, `joins.py`, `yamaha._led`, `yamaha._cut`, `drummer.py`; owner, 2026-12-29: "make the transitions between intros, mains, breaks and endings sound as one … why are there still jarring transitions even on loops", and then "I don't want to keep telling you to fix a … song,
  either you figure it out for all songs or the app figures it out itself"). Before, the changes were measured with chords and loudness only. Now the app itself makes each join as sound, with the sounds of the style page, and measures what a listener notices: what stops suddenly ("gone"), a hole, a step in loudness, other notes.
  The limits are what 97.5 % of the bar lines of 20 complete recordings stay under, with the same sounds and without a cut. With this measure the app chooses the four Mains (`steps.JARS`), the bar that each fill plays, where an ending starts, and how many of the last beats of an intro or the break the Main plays (0, 1, half
  a bar or a bar; also the place where the Main takes over is measured). All notes are still notes of the song. It takes 0.1 s for a version of the style and 1 to 2 s for a song.

  The part of the joins that are over one of the limits, measured outside the app with its own sounds and volumes (20 recordings, 163 songs of RWC, 1,176 songs of Lakh, one of each artist; only the recordings were used to choose the limits and the weights):

  | | Recordings: 0.52, 0.53 | RWC: 0.52, 0.53 | Lakh, 294 songs: 0.52, 0.53 | All 1,359 songs: 0.53 |
  |---|---|---|---|---|
  | The bar lines of the songs themselves | 9 % | 14 % | 18 % (74 songs) | |
  | A Main starts again | 11, 4 % | 10, 5 % | 16, 10 % | 9 % |
  | A Main to another one | 14, 8 % | 14, 8 % | 20, 13 % | 13 % |
  | A Main to its own fill, and to the fill of another one | 14, 8 %; 14, 9 % | 12, 6 %; 14, 8 % | 18, 10 %; 21, 13 % | 9 %; 12 % |
  | A fill to its Main | 10, 1 % | 9, 3 % | 13, 6 % | 5 % |
  | A Main to the break, and back | 6, 4 %; 9, 3 % | 6, 4 %; 13, 4 % | 13, 10 %; 17, 8 % | 9 %; 8 % |
  | An intro to Main A | 18, 8 % | 20, 5 % | 29, 12 % | 9 % |
  | A Main to an ending | 11, 5 % | 14, 9 % | 21, 15 % | 13 % |
  | All joins | 12, 6 % | 13, 7 % | 19, 12 % | 11 % |

  So each kind of join is now as good as the bar lines of the songs themselves, or better, in all three sets. (51 styles of Yamaha keyboards: a loop 9 %, one Main to another 12 %, a break to a Main 62 %, an intro to Main A 54 %.) The app chooses with the same measure, so this says that it does what it must, not how much a listener likes it. About one third
  of the intros and two thirds of the breaks end with beats of the Main; then 88 % of the bass notes and 94 % of the others in the intros are in the song at that place (0.51: 99 and 97 %). In the Mains: 95 to 98 % of all notes. The chord steps are as good as in 0.52 or better, except a Main to the break (85 to 82 %).
  The complete run found one song that stopped the program (a groove with no hit that can be soft). It is corrected and has a test.

  Three faults that 0.52 found: a band strikes the next chord up to half a beat before 8 % of the bar lines, so a loop ended with the strike for another bar, cut off, and its own beat 1 was missing or soft (`_early`); the band came out of a break, and out of 3 intros, from silence, 13 to 36 dB louder; and in 55 to 62 % of the loops the
  song itself went on with other music than the first bar, now in 36 to 41 % (`variations.LOOPS`). The style page itself adds nothing: recorded in a real browser, each piece starts at the exact time of its bar line, and the piece before it rings out.

  **Does this cost exactness? The drums of 0.52 did.** 0.52 gave each Main its most typical bar of drums again and again: at a loop, 95 to 99 % of the hits were the same (recordings before: 74, 73, 80 %; 51 styles of Yamaha: 84, 81, 94 %). But 12 complete songs of RWC (100 s of each), separated and written by the real models, next to
  their true drums say what it cost (F1, 60 ms):

  | | Bass drum | Snare | Cymbals | Mean of the songs |
  |---|---|---|---|---|
  | As the note writer hears them (0.51, 0.53) | 0.943 | 0.686 | 0.775 | 0.803 |
  | One bar again and again (0.52, never released) | 0.889 | 0.632 | 0.763 | 0.772 |

  Now the drums of a Main are the ones of the song again. Only where the song has none, the drummer plays its usual bar softly (`drummer.light`): in all 51 styles, the drums play in each Main.
  **Tested and not used:** a hit that most bars with the same groove have is added, and one that nearly none of them has goes away. With true notes and made-up errors (25 % taken out by chance), it looked very good: F1 0.84 to 0.92 in 146 songs. With what the note writer really hears it is worse in 6 of the 12 songs and better in 1 (mean 0.801 to
  0.795): it already finds 96 % of the bass drum, and the added hits were not played. Never choose a rule for notes on made-up errors.

  **Chord steps between the parts, the third intro, and how wrong the wrong notes are** (0.50; owner, 2026-12-29: "why the … do you keep leaving unresolved problems"). A chord step is strange when the song itself never goes from the one chord to the other. The measure of a real song: at the
  changes between its own parts, 86 to 94 % of the steps are also at another place of it (242 songs). Each number is the part of the changes with a step of the song, 0.49 and then 0.50. The limits come from the 20 recordings and 11 other songs of RWC:

  | | Recordings | 40 more songs of RWC | 34 songs of Lakh |
  |---|---|---|---|
  | One Main to another one | 81, 88 % | 81, 91 % | 88, 93 % |
  | A Main to a fill, and a fill to its Main | 77, 85 %; 85, 99 % | 72, 86 %; 90, 100 % | 79, 89 %; 93, 96 % |
  | A Main to the break, and back | 82, 82 %; 81, 85 % | 82, 88 %; 79, 84 % | 83, 87 %; 85, 90 % |
  | A Main to an ending | 70, 77 % | 74, 83 % | 78, 88 % |
  | An intro to Main A | 87, 90 % | 82, 90 % | 83, 91 % |
  | One Main up: a jump | 0, 0 % | 0, 0 % | 0, 0 % |
  | One Main up: another instrument or groove (Yamaha: 11 %) | 10, 8 % | 11, 8 % | 4, 9 % |
  | Intro III has the music of a Main (more than 0.7 the same) | 50, 25 % | 46, 37 % | 35, 26 % |

  `Band.follows` counts the last bar of a Main as much as all its bars together: the player can press a button in each bar. The choice of the Mains pays for strange steps (`steps.STRANGE`), Main A comes after Intro I (`BEGINS`), a fill has the bar of its Main that fits best after the other Mains ("plays"; before: always the last
  one), and the break and the endings start where the Mains lead (`variations.LEADS`). An intro that is none in the song stays away from bars with the music of a Main (`as_main`). An Intro III with the music of a Main (`yamaha._same_music`) comes in slowly (0.51): one instrument for
  half of it, then a second one, and the whole band in the last quarter only. Before, 10 % of the Intro III of the recordings, 15 % in RWC and 6 % in Lakh had this music with its whole band for more than half of their bars; now 0 of 20, 1 of 41 and 0 of 34. Intro I stays the intro of the song itself, also when a song starts with its riff. Two Mains with the same music: of
  47 songs, only La Bamba and two others, and there one of the two has lighter drums or another instrument.
  **How wrong are the wrong notes?** In the Mains of 11 songs with true notes, 64 % of the notes of guitar, piano and others are exact (pitch and start). 19 % are one more strike of a note that sounds there, 14 % are the right note in another octave, and 1.2 % have a name that the song (with its voice and its bass) does not have there. So a Main nearly never has a note that
  clashes. **And most of these notes are in the recording** (0.51, 28 pieces of 20 s, the sound of guitar, piano and others from Medium). A note "in the wrong octave": the odd harmonics of the written note are over the lower quarter of the correct notes for 61 % (correct notes: 75 %; an octave that nobody wrote: 22 %).
  An extra strike: the pitch gets more than 3 dB louder for 39 % (correct second strikes: 45 %; the middle of a long note: 20 %). So about 3 of 4 of both kinds are really there, and the notes that people wrote do not have them. Then about 9 of 10 notes of a Main are in the recording. This is an estimate, not a count.
  **Tested and not used:** a second, independent note writer that confirms each note ([Basic Pitch](https://github.com/spotify/basic-pitch), Apache 2.0; 28 pieces, tested on songs that it did not know: F1 0.572 to 0.578); a note that is not in the chord and not in the key goes away (44 to 56 % of these notes are right, and it finds a third of the wrong names); a judge with 21 signs of each note, tested on songs that it did not know (F1 0.602 to 0.610, better in 5 songs and worse in 5).
  **Songs of an older version** get the longer guitar notes when the user opens them (`dynamics.ring_again`, `History._ring`): the history keeps the sound of the guitar. It takes 0.1 s for 80 s of music.

  **The same instrument an octave away.** On the keyboard over one chord, the bass was 7 semitones or more away in 19 to 23 % of the changes from a Main to another one (an octave in 12 to 14 %), the other instruments in 33 %: each Main had its own "High Key", and nothing compared them.
  Now 4 to 6 % and 8 to 16 % (Yamaha: 6 and 11 %), and the steps from bar to bar inside a Main are as before (`stylefile.BESIDE`).

  **Are the buttons at the right place, and are their notes the notes of the song?** (0.45) Each button of 163 songs of RWC next to the beats and bar lines that people marked:

  | | 0.44 | 0.45 |
  |---|---|---|
  | Buttons that start on a bar line of the song, 100 pop songs | 97.4 % | 98.3 % |
  | The same, all 163 songs with a band | 95.1 % | 95.8 % |
  | Fills on a bar line | 96.3 % | 97.2 % |
  | Bars as long as in the song | 98.3 % | 98.4 % |
  | Tempo of the style next to the song at the place of the button, in the middle | 0.05 % | 0.05 % |

  A fill never comes from a bar beside a short bar any more: which of the two is the short one is not always sure. The tempo of the style is the one of its Mains (0.44: of the whole song): a band can play the intro slower.
  With the true notes of 40 of these songs in place of the written ones, the rules alone change nearly nothing: the Mains have 94 % of the drum hits, 96 % of the bass and 91 % of the other notes that the song has in the same bars. 5, 4 and 9 % belong to instruments with no part (a style has 8), and
  about 1 % are lost (an instrument that plays in one bar only, a crash, a drum fill). 0.7 % of the notes of the Mains are not in the song there. The notes are 1 ms from the players in the middle, and 18 ms or less for 90 %. So what is still wrong in a style comes from the note writer, not from the buttons.

  **An ending that gets slower** (0.45). 11 of 58 styles of Yamaha keyboards have a new tempo for each beat of an ending. When the song itself slows down before its last chord (the last beat is 8 % longer or more than the beats before), Ending I to III do the same, on the keyboard and on the page
  (`yamaha._paced`), and the tempo comes back with this chord. 7 of the 163 songs of RWC get this. The marks of people say that 24 slow down: the count does not follow the others yet (see The snare, and there and back), and then the ending keeps the tempo.

  **The beat at a change.** All buttons are whole bars and have one tempo. A chain of 18 buttons (Intro I, all Mains and fills, two breaks, Ending I) as sound, and the network for the beats listened to it (`beatthis`): in 20 songs it hears beat 1 at 100 % of
  the 340 changes, at most 32 ms from its exact place in 95 % of the beats, the same as in the middle of a button (29 ms). In 41 songs of RWC (0.42): 93 to 100 % at the changes, 96 % in the middle.
  **Tested and not used:** a comparison of the written notes with the recording for each bar (it does not find the bars with wrong notes: rank correlation -0.3 to 0.3 with the true exactness in 4 songs), and for each note (33 values of the spectrum, 33,926 notes of 63 pieces,
  tested on songs that it did not know: 0.69 where 0.5 is chance; to leave out the doubtful 18 % loses 12 % of the correct ones).
  Of the fills in songs that have a clear drum fill, 87 % use one of the song; 56 of 243 fills are in songs without any, and get the short one. The style as a whole sounds only a little more like the recording than before: the
  likeness that CED-tiny hears between each 10 s of the band and the nearest Main went from 0.45 to 0.47, better in 13 of the 22 songs.
  The note writer finds the fills: in 4 real songs, 81 to 90 % of the drum hits are found in the bars before a new part, and 82 to 94 % in the others (a fast metal song: 43 and 50 %). A **hole** is the exception:
  no hit for two beats, while the recording has drums as loud as in other bars (`hole`).
  **Tested and not used:** a vote of the repeats of a verse or chorus about each note (a note that only one of them has goes away, a note that most have is added). In 4 real songs, the notes got no better
  (drums 0.4 to 4 % worse, the others within 1 %): the note writer makes the same errors each time, and a band does not play each verse the same.

- **The style file** (`stylefile.py`): a MIDI file of one track and the block CASM, which says how the keyboard changes the notes for the chord that
  the player holds. The format is SFF: Yamaha's specification of the PSR-SX720 names SFF and SFF GE. The first user of SongToMIDI put Yamaha's app next to the window: "completely
  different". The reason is a rule of the styles, not an error in the file. A Main plays one chord, the chord that the player holds (Reference Manual,
  page 25). In 6 real songs, 70 % of the notes of the Mains and fills get another pitch when only one chord is held.
  - **The player gives the chords** (owner, 2026-12-25: "I dont want automatic. I play however i want"): each bar is written over the chord C (`_over_c`),
    and "Root Trans" with "Bypass" moves it. Each part has a version for major chords and one for minor chords, with the same chord lists as the intros in
    Yamaha's files: a 7th, sus4 or augmented chord gets the major version, a diminished chord the minor one. The intro and the ending keep their own chords.
  - **Withdrawn in 0.21**: a file with the chords of the song in each button ("Root Fixed" with "Bypass", which does "not do any note conversion", page 30),
    for each chord that the player holds.
  - **A Main with more than one chord.** 104 of 107 Mains in 28 songs have more than one chord in the song, 4.5 in the middle. The question of the owner (2026-12-26): is that accurate? Measured: a
    simulated player plays each song with its own style, and the notes of the keyboard are compared with the notes of the song in all bars that did not go into the Main. "Same note": the same pitch at the same time.

    | | Same note, bass | Same note, other instruments | Step from bar to bar over one chord |
    |---|---|---|---|
    | The phrase of the song with its chords, 0.34 | 48 % | 49 % | 4.5 semitones (in the song: 3) |
    | Only one bar with one chord, again and again | 35 % | 35 % | 0 |
    | The phrase, with its own "High Key" for each instrument and section, 0.35 | 53 % | 50 % | 2.8 |

    So the phrase stays: a bar with one chord loses a third of the song. The fault was another one: "High Key" was F sharp for all, so over one chord a bar in F was an octave under the bar in G before it, and each third bar line had a jump of
    half an octave or more (now each eighth). `_high_key` finds the value with the smallest steps from bar to bar, for each instrument in each section, and for a fill also into its Main. Real files do this too: up to 15 blocks of rules in one file, and up to
    9 values for one instrument (64 files). 98 % of the notes fit the chord that the player holds; with the chords of the song, 100 % of its notes come back. Where the song itself plays the same chords again, 69 % of the notes are the same: more is not possible, because
    a band does not play each verse the same. **Tested and not used:** a note that comes before the next chord (an anticipation) written as a note of that chord: no better.
  - **Which phrase**: `variations.alike` compares each bar with each other bar over the same chord. The phrase that gives the most of its parts back is chosen: 46 to 49 % same notes in the middle of all Mains, and the other values of the table above stay the same.
  - **Tested** with a simulated keyboard (`tests/keyboard.py`), written from the manual. It also reads the 51 real style files of this format. For 6 real
    songs in 2 keys, the chords of the song give all notes of `yamaha.piece` back. The form follows the real files: the set-up bar of 4 quarter notes, Main A first, the texts, the
    order of the messages. A public style course names the usual faults (www.jososoft.dk, Style Creation Course, part 12): for example, a bar
    with no event can stop a keyboard, so each bar has one. A test style with four Mains, their
    fills, an intro and an ending is on the owner's PSR-SX720 (2026-12-25: "it works").
- **Yamaha file** (`yamaha.midi`), the second way: the whole song at one tempo, each bar from a bar line, and the sections at their places in the song.
  A section goes from its marker to the next one, and "End of Section" stands before the bars that are in none. Two sections with the same bars: the second one
  is a copy after the song. The app limits a style to 128 KB at first (manual, page 13); the styles here are smaller. The file has the texts of the
  MIDI Song to Style manual, page 32 (markers "Intro 1", "Main A", "Fill A", ..., "End of Section"; track names "Rhy1",
  "Rhy2", "Bass", "Chd1", "Chd2", "Pad", "Phr1", "Phr2"), the channels of a style (9 to 16), bank and program
  numbers, and the chords as XF events. One bar comes before the first marker: GM System On, XG System On, then the sounds, with more than
  50 ms after each (a Yamaha tone generator needs this time). The notes go to the places of the song's own rhythm (straight, triplets, or a swing
  with its measured ratio). A note that is held into a section starts again with it. `saving.py` writes both files when the user chooses them.
- **What a style needs that a song does not have** (`yamaha._arrange`, `yamaha.assign`): the instruments that play in the chosen bars get the
  parts, not the ones with the most notes in the song; two instruments of one family that never play together share a part; a second
  bass fills the gaps of the first one. A crash that opens a part of the song is not on the
  first beat of a Main, because it would come back in each round. It is the last moment of the fill (0.01 beat before its end), so it sounds on beat 1 of
  the Main one time: 45 of the 66 real fills do this, with velocity 71 in the middle. The note writer misses this crash in 2 of 4 songs; in their true
  notes 21 of 24 fills have it, so a fill of a drum kit gets a soft one (`yamaha._landing`). All
  sections are in the key of the song. In the intro and the ending, the player holds one chord (PSR-SX720 Reference Manual, page 25).
- **Withdrawn in 0.28**: whole parts of the song on a button, up to 32 bars (0.20). A verse without drums and one with drums were on one button, and a chorus of 32 bars was too long
  to play with (owner, 2026-12-26). A short bar (2/4 in 4/4) plays its beats again, so that there is no silence. A song of an older
  version gets the new buttons when it opens (`yamaha.renew`), but not where the user changed a section (`yamaha.newer`).
- **Yamaha's own analysis** takes fewer bars than SongToMIDI: in the screenshots of its manual, 2 or 4 bars for each Main, 1 for each
  fill, 2 to 6 for an intro and 4 or 5 for an ending. It never fills Intro I, Break and Ending I (page 29), and the setting for the texts
  of the file is off at first (page 13). It converts the notes of the Mains and fills with its own chord analysis. The manual does not
  say that it uses the XF chords, so the notes must make the chord clear.
- **Is this instrument really in the song?** (`instruments.py`; owner, 2026-12-27: "why is it assigning a completely different instrument compared to the original song", and 2026-12-28: "so i'm going to have to tell you to fix
  pretty much every song it does"). The names of the note writer are often wrong, so the app confirms each part with the recording, in three steps:

  1. **Where is its sound?** (`settle`, 0.42) The level of each note (`audio.PitchLevels`) in the separated tracks of the guitar, the piano, the other instruments and the bass. The separation knows better than a name who plays: with less than 40 % of
     its sound in the Other track, 4 of 36 names were right; with half of its sound in the Piano track, 24 of 24 pianos were pianos. A low part with half of its sound in the Bass track is the bass again (1 of 20 names right) and goes away. A guitar, a
     piano or a voice with its sound in the Guitar track is the guitar, and its notes go there (53 % of them are notes of the guitar; its own: 56 %). All other parts with their sound in another track stay in the MIDI file and get no part of the style:
     of the notes that sound in the Piano track, 16 % were from the piano (its own: 65 %). A string section stays: it is spread over the tracks, and 14 of 16 were right.
  2. **Is it another instrument?** (`right`, 0.37) A table hears the Other track: 20 logistic regressions on the numbers of CED-tiny, trained with 10,000 pieces of real music from OpenMIC-2018 (`tools/instrument_table.py`). On pieces of artists that
     it did not know, it is right for guitar 96 %, piano 97 %, violin 90 %, trumpet 87 %, trombone 85 %, saxophone 87 %, flute 86 %, ukulele 77 % (the lowest). It hears the 3 pieces of 10 s in which a part plays the most, and the whole track. A part gets
     a new name when strings, brass or a saxophone are clearly there (60 %, and 3 times as sure as the name) and the name is not; parts that are then the same instrument become one. A synthesizer needs 90 %, because each separated sound is a little
     like one: in "Blinding Lights" (The Weeknd), its synthesizers were a voice, a guitar and an organ. Brass and a saxophone never become a synthesizer (0.42: in 3 of 3 songs, it was real brass).
  3. **Is it in the song at all?** (`confirmed`) A rare instrument that the table does not hear in its track (35 %), or any instrument that it does not hear in the band (2 %; the guitar, the piano and the other instruments together), gets no part of the
     style. The table misses 2 of 29 real pianos, so it says no only to a piano whose sound is not in the Piano track. The note writer gives a string section the number 44 (tremolo strings): until 0.41 it was a rare instrument, and real strings were
     left out.

  Measured with 96 pieces of 20 s of real songs with true notes for each instrument (RWC: 68 pop songs, 28 of other genres; Medium quality). The limits were chosen on 48 of the pop songs (first number), and the last details with all of them. "Clear" parts have at least 30 % of their notes from one true
  instrument:

  | Parts of the style without the drums and the bass | 0.41 | 0.42 |
  |---|---|---|
  | Clear parts with the right name (or a near one: strings and synthesizer strings) | 67 of 90 and 48 of 65 (74 %) | 72 of 82 and 47 of 60 (84 %) |
  | Songs with an instrument that nobody plays | 8 of 48 and 6 of 48 | 3 of 48 and 3 of 48 |
  | Important instruments of the song that are in the style | 75 of 106 and 64 of 99 | 73 of 106 and 60 of 99 |

  In 18 real recordings (English, Filipino, Ilocano, Spanish), 5 wrong instruments became 2.
- **The bass in the Guitar track** (`merge._bass_apart`, 0.42): in old recordings, the separation can put the bass into the Guitar track. The Bass track is empty then, and the note writer finds a "double bass" next to the guitar. Until 0.41 its notes went
  to the guitar, and the style had no bass (2 of these 18 songs: "This Magic Moment" by Ben E. King and a country song). Now it is one part with the notes of both sides of the guitar, and it stays a bass (`_bass_apart`).
  **Tested and not used:** a new name whenever the table hears another instrument better (26 % right: it hears an accordion in synthesizers), the 527 sounds of the network itself (11 % in the Other track), only the sound of the notes of one
  part (the harmonics of its notes cut out of the track). In 0.42: each part played with 40 sounds of all instruments and compared with the recording (`Ear.differences`): the nearest one is right for 45 % of the parts, the name of the note writer for
  74 %; a judge from both, the place and the table: 72 % (place alone: 69 %, name alone: 67 %, all parts), for 6 s more for each part.
- **Leaks** (`yamaha._leaks`): the style makes each instrument as loud as the others. So a track that has only what leaked from the others would be a loud, wrong instrument: in "We Belong Together" (Los Lobos) the bass is 33 dB softer than the
  guitar. A track that is 20 dB softer than the loudest one, in their loud bars and also in the bars in which it plays, gets no part. Until 0.53 only the loud bars counted, and in Leader of the Band (Dan Fogelberg: a guitar alone, brass in the interludes, a march at the end)
  the brass, the horn, the trumpet and the drums were off.
- **Each instrument of the song is on** (0.54; owner, 2026-12-29). An instrument that only plays in an ending is on too; one that no button has gets Intro III or Intro II (`variations.guests`: 4 bars in which it plays at least half of the time); with no free part, two instruments of one family share one
  (`yamaha._share`). Off are only the voices and what the recording does not have. Instruments without the voices that are on, before and after: 20 complete recordings 101 → 103 of 109 (the 6 others: 2 leaks, 4 that the recording does not confirm),
  21 songs of RWC 139 → 203 of 208, 30 songs of Lakh 207 → 284 of 290 (the 11 others: more families of instruments than the 5 parts of a style, or a few notes). The joins stayed the same: 7.4 → 7.3 % over a limit in 90 songs.
- **The sound of each track** (`sounds.py`, `library.py`): the note writer names the instrument (73 kinds), but not its sound. So
  SongToMIDI has a library with 179 kinds of sound, 6 MB, from two free sound sets (FluidR3 GM and MuseScore General, some with
  effects). It takes two windows of 10 s where the instrument plays alone, plays the notes of each window with every kind that
  the instrument can be (17 electric guitars, 8 pianos, 7 synthesizer basses ...), and compares each result with the
  recording. A small network (CED-tiny, 5.5 million numbers, trained by its makers on 2 million clips) and the level of 24
  bands describe a sound with 222 numbers. The separation changes a sound: 450 known sounds before and after the separation
  tell which differences say little (`near.npz`). For the guitar (acoustic, clean, distorted) and the drums (drummer,
  machine, brushes), a table of known sounds helps too (`sounds.npz`). `tools/sound_match.py` makes both files, and
  `tools/sound_library.py` makes the library. The MIDI file also gets the place of each instrument between left and right. A small difference says nothing: the usual sound of an instrument
  (a grand piano, a clean guitar) wins, unless another one is clearly nearer (0.37: `USUAL`, `RARE`). Before, a slow ballad got a slap funk guitar, and Desperado an upright piano.
- **Two guitars in one track** nearly never play alone. When a guitar plays alone for less than 10 s, SongToMIDI hears it together with the
  other guitars of its track, and the name from the note writer ("acoustic" or "electric") and the table of known sounds count. The note
  writer also calls many clean electric guitars "acoustic". When such a guitar sounds less than 15 % acoustic in the table, it is electric
  (`NOT_ACOUSTIC`). Measured with 20 s of real songs, true instruments written down by people: acoustic or electric is correct for 59 of
  66 guitars in 45 songs (0.18.0: 46 %, because each guitar that did not play alone became an acoustic guitar), and for 22 of 25 in 18
  songs that were not used to make the rule. Clean or distorted is correct for 43 of 47.
- **Copies in the Other track** (`yamaha._copies`): the separation leaves a soft copy of a loud guitar or piano in the Other track, and the note
  writer gives it a new name. In 20 s of 20 real songs, only 37 % of the 38 parts there with a clear true instrument had a name of the correct group. A part
  gets no place in the style when 45 % of its notes are also in the Guitar or Piano track, and that track is at least 3 dB louder. The
  MIDI file keeps it, and the user can switch it on.
- **The sounds of the keyboard** (`keyboards.py`): every sound of 16 keyboards from Yamaha's own lists, 24,000 in total (2,069 for
  the PSR-SX720), without the ones that a style cannot use (Organ Flutes, MegaVoices, S.Art2). Yamaha gives no recordings of
  them. The name and the group of a sound tell its kind: "SeventiesChorus" in "E.Guitar" is a clean guitar with chorus. The
  5 nearest sounds of the keyboard come from the 3 nearest kinds.
- **Which sounds are chosen** (0.24): for the style file, the nearest ones of all sounds of the keyboard (PSR-SX720: 2,069), its own new sounds first. The
  model on the USB cable says which list is correct. SongToMIDI cannot see the sounds of an Expansion Pack: the keyboard gives the names of files only, not
  the numbers of the sounds. For the file for Yamaha's app, only standard sounds (988 of them; `keyboards.is_standard`): bank 0 (drum kits: 127), and a number in the General MIDI group of the
  instrument. The newest sounds are in the banks 8, 12 and 104, and their numbers mean something only on the keyboard: 50sVintageAmp, a
  clean guitar, is 8/41/4, and number 4 is a piano in General MIDI. The channel list of MIDI Song to Style shows "S.Art" for bank 8
  (Yamaha's video), and "Guitar", "Bass" or "Ensemble" for a standard sound (its manual, pages 11 and 15). An XG tone generator plays
  nothing for an unknown bank from 1 to 126, and the basic sound for an unknown variation of bank 0 (MU80 manual, page 117). Up to
  0.18.0, 17 of 23 parts in 6 test songs had such a sound; the first user who opened a file in Yamaha's app found instruments that
  the app did not know. On each keyboard, 1 to 7 kinds have no standard sound, for example the
  upright piano and the blues lead guitar: the next kind takes their place (`test_a_kind_without_a_standard_sound`).
- **The sound of the buttons:** "The style" is what the file has: `yamaha.piece` plays each part of a piece with the final notes, velocities,
  volume, place and tempo, and with an example of the chosen sound from the library. The window gets the bars of a piece as WAV, one file for
  each instrument, and plays them together with Web Audio at 44.1 kHz. The next piece is started ahead of time, so the change is exactly on the bar line.
- **The keyboard on the USB cable** (`usb.py`). The PSR-SX720 has no storage mode: files go as MIDI messages (System Exclusive) through USB TO HOST. Yamaha does
  not publish them. Sources: a recording of the owner's PSR-SX720 with Yamaha's app MIDI Song to Style 1.2 (2026-12-25, "Save to Instrument"), the check of all these messages on it with a test page (2026-12-26, macOS, Chrome), and a public
  recording of a Genos (https://sandsoftwaresound.net/hidden-arranger-smarts-file-system-sysex/). All messages start with `F0 43 50` and end with `F7`:

  | Message | Answer | Meaning |
  |---|---|---|
  | `F0 7E 7F 06 01 F7` (a standard message, without `43 50`) | `F0 7E 7F 06 02 43 00 44 42 1F ...` | Who are you? `44 42 1F`: PSR-SX720. `44 42 1C`: Genos |
  | `00 00 00 01` | `00 00 00 02 01`, ... | Needs no connection. `usb.CHECK`: this output of the computer goes to the files |
  | `00 00 01 00 01`, `00 00 01 00 00` | `00 00 01 02 01`, `... 00` | Connect, and let go. While it is connected, the keyboard cannot play |
  | `00 00 07 01` | `00 00 07 02`, length, name | The name of the model |
  | `00 05 0B 00`, drive | `00 05 0B 01 42 00`, name | The name of a drive: "USER", "USB1" |
  | `00 05 06 00`, drive | `00 05 06 01`, number | The free space in bytes |
  | `00 05 04 00 3F`, path with `*.*` | `00 05 04 01`, entry | The first entry of a folder |
  | `00 05 05 00` | `00 05 05 01`, entry | The next entry. `00 05 7F 01 01 01 42`: the end of the list. `35` in this place: no such folder |
  | `00 06 01 00`, number (size), number (0), path, `00` | `00 03 00` | A new file. A style goes to `0:\STYLE\`, a text to `0:\TEXT\` (0.25): both folders are in the list of the owner's keyboard |
  | `01`, length, `02 02`, count, data, checksum | `00 03 00` | 210 bytes of the file. The checksum makes the sum from `02 02` on a multiple of 128 |
  | `00 03 02` | `00 03 03` | The file is complete |
  | `00 06 00 01`, path | `00 06 01 00`, number (size), number, path | Read a file (0.26). The keyboard then sends the same messages as SongToMIDI for a new file, and SongToMIDI answers: `00 03 00` for each one, `00 03 03` at the end. The last answer: `00 05 7F 01 00 01 00 00 00` |
  | `00 05 00 00 01`, path | `00 05 7F 01 00 01 00 00 00`: done. `00 05 7F 01 01 01`, code: refused | A new folder. Codes: `35` it is not there, `36` the name is there already |
  | `00 05 01 00 01`, path | the same | Delete a file |
  | `00 05 02 00 01`, path, new path | the same | Rename a file or a folder, also when only the capital letters change. A new path in another folder is refused (`20` or `35`) |
  | `00 05 03 00 01`, path | the same | Delete an empty folder. What it does with a full one is not known: SongToMIDI empties it first |

  **The changes** (the last four) come from Yamaha's Musicsoft Downloader 5.7.6 (Windows), which ran with the simulated keyboard of the tests (2026-12-26, with the
  permission of the owner; only the MIDI messages were recorded). The owner's PSR-SX720 did them all on 2026-12-26 (`usb.PROVEN`): 11 files of 1 to 60,000 bytes sent, 5 read
  back without a difference, 15 changes, and its own 239 files as before. It never stopped. It answers a list in 20 ms, a change in 5 to 20 ms, and the end of a new
  file in 90 to 150 ms. **Move** is a copy and then a delete (`Keyboard.move`), because the keyboard does not move with a rename.

  **The order of the messages does not matter** (4 orders with 3 folders). Without a USB flash drive, the question for the name of drive 1 gets no answer, and that disturbs nothing.
  A connection and a new file also work while a style plays; the style stops. The keyboard sends each press of a style button as Section Control (`F0 43 7E 00 08 7F`:
  MAIN A), and the chord as `F0 43 7E 02`; it did not follow Section Control messages from the computer.

  **Changes that the user makes on the keyboard itself.** In all recordings, the keyboard sends no message when a file changes, and no answer has a number that counts the changes. So SongToMIDI must read the
  folder again. That needs a connection (15 to 45 ms for a folder): the screen of the keyboard shows it, the keys stop, and a style stops. `look` in `keyboard.js` therefore reads only when the user comes back to the computer, and
  `Port.plays` listens for 0.4 s before that: the keyboard sends each note that it plays, also of the style, to the computer. When a note comes, SongToMIDI does not connect (`usb.Playing`). If a list works without a connection is
  not known: no recording has it, so SongToMIDI does not try it.

  **"The keyboard did not answer" for each file** (0.28.0 to 0.28.3, 2026-12-26). The keyboard has one input and two outputs, and only the first output answers. A keyboard that
  was just switched on keeps the questions "who are you" for some seconds, and then answers all of them. When such an answer came while SongToMIDI asked the second output, SongToMIDI
  used the second output from then on (`test_a_keyboard_that_starts_does_not_get_the_wrong_output`). This was found with the simulated keyboard; that it was the cause on the owner's
  computer is probable, not proven. Since 0.28.4 the output must also answer `usb.CHECK`; a step that wrote nothing starts one more time after a new search for the ports; and
  `Port` puts messages together that a driver gives in pieces. After a problem, the log has the last 12 messages without the names of the files.

  A number: how many bytes, then 7 bits in each byte. A text: its length in 2 bytes, then the text with a zero at its end, with one byte of high bits before each
  7 bytes. An entry: attributes (`10` folder, `01` read-only), 14 characters of date and time, the size (number), the name (text). The dates are not used:
  the keyboard has no clock, and most files are of 1 January 2024. When a list is left before its end, the keyboard gives no more answers until it is
  connected again. After packet 127, the count starts at 0 again. **Tested on the owner's PSR-SX720** (2026-12-25): a style of 74,346 bytes in 355 packets
  arrived complete in 0.9 s. SongToMIDI looks at the size of the new file in the folder afterwards. A new file with the name of an old one replaces it: SongToMIDI never does that.
- **History** (`history.py`): the last 6 results in the cache folder, `history/<id>`: `info.json` (the song, the saved files,
  the choices on the style page), `result.json.gz` (the window's data, the score, the style), `song.mid`, and `sound/` (the recording as it was
  downloaded, and the sound of each instrument and part as Ogg Vorbis). The WAV files of **Instrument sounds** are made from these Ogg files;
  the MP3 file is made from the recording. Both move by the same time as the notes. A file that the user opened is not copied.
- **Levels of the style** (`balance.py`): each instrument has the same loudness (`EACH`) while it plays, in each section. The loudness of a part is the
  energy of its notes, weighted as in ITU-R BS.1770, from a table for each kind of sound (the median of three free General MIDI sound sets, `tools/sound_levels.py`). `playing` spreads it over the
  beats and leaves out the pauses (more than 10 dB under the mean, as the gate of BS.1770), so an instrument with few notes is not louder. Controller 7 has the volume that
  the part needs in its softest section, one time at the start; controller 11 turns it down in the other sections; the velocities stay near 90 and go up only when controller 7
  is at 127. A fill has the volume of its Main. The kind of sound is the one that the user chose. Before 0.29, one volume was for all sections and depended on all
  instruments: in one Main of a test song, two instruments were 10 dB under the bass, and a switch changed all volumes. Six parts together are 1 dB softer than a
  right-hand melody at volume 100, as in records since 1975 (Gerdes and Siedenburg 2023). A sound of the keyboard can be 2 to 5 dB from the table: the level sliders of the
  style page are for that. A level is in dB next to the automatic one, so it stays correct with another sound.
  `tools/keyboard_volumes.py` makes a test song for a keyboard and measures a recording of it.
  **The table was wrong up to 0.43**: it was measured with TinySoundFont, which reads the attenuation in a sound set in another way than FluidSynth and the sound cards for
  which the sets were made. So the pianos looked 6 dB softer than they are, and the style played them 6 dB too loud (electric piano 5 dB, distorted guitar 3 dB; bass 2 dB too soft). The new
  table comes from FluidSynth. Two checks: a table from two of the sets fits the third one, which it has not seen (2.5 dB from the middle, before: 3.4 dB); and in 57 style files of Yamaha, where people
  set the volumes by ear, the pianos are 0.9 dB under the other parts (with the old table: 5.3 dB). Measured on the Mains of 98 songs with the three sets: from the softest to the loudest
  instrument 9.0 dB before and 4.5 dB now, and 37 % and 13 % of the instruments are more than 3 dB from the middle one.
- **The original song on the style page** (`minus.py`) is the recording without the voice, as loud as the style in this section (`yamaha.loud`; a fill and a break have the gain of their Main). The owner refused four versions: the instruments that are
  on (0.28, each with the little room of the style: "reverb-y, echoey"), the recording with its voice (0.29), the recording minus the voice (0.30) and a new mix with gates, less echo and equal levels (0.31 to 0.34). The cause for 0.30 was the source: for a song of the
  history, the voice came from an Ogg file. An independent model (UVR-MDX-NET Voc FT) looked for the voice in three places of The Boxer, next to the voice in the song:

  | | Verse | "Lie-la-lie" | End |
  |---|---|---|---|
  | Recording minus the voice from an Ogg file (0.30) | -32 dB | -22 dB | -17 dB |
  | Recording minus the voice with full quality | -45 dB | -53 dB | -25 dB |
  | All instruments together, with full quality | -45 dB | -53 dB | -29 dB |
  | The mean of the last two (0.35) | -45 dB | -53 dB | -27 dB |

  **Which model:** measured with 5 excerpts of MUSDB18 (6.5 s each, loud voices, true instrumentals; only for this measurement). "Ghost": what is left of the voice where the band is quiet, next to the voice, for each excerpt.

  | Model | Error (SDR) | Ghost |
  |---|---|---|
  | BS-Roformer-SW (Best quality), mean of both results | 12.9 dB | -22, -20, -24, -21, -10 dB |
  | BS-Roformer Resurrection Instrumental (made for karaoke) | 11.8 dB | -22, -20, -24, -11, -1 dB |
  | Mel-Roformer Inst V1e+ (made for karaoke) | 11.8 dB | -21, -20, -24, -10, 0 dB |
  | UVR-MDX-NET Inst HQ 4 | 11.3 dB | -11 dB (all) |
  | Demucs 6s (Medium quality) | 10.8 dB | -13 dB (all) |

  The two models for karaoke do not recognise rap (excerpt 4) and a voice with effects (excerpt 5) as a voice. No mix of the small models gets better than -17 dB, and that voice is easy to hear: so Medium and Quick also use the model of Best quality for this, one
  time for each part of the song. The recording minus the voice has the smaller error, and all instruments together the smaller ghost: the mean has nearly the best of both. Gates, masks and "the softer of the two" were not better.
  The model looks two times at each moment of a piece (`STEP`, `EDGE`), as in a conversion: with one look, the ghost is 5 dB louder. A processor with no graphics card needs about 2 minutes for 14 s of the song (4 cores at 2.3 GHz), so the process starts by itself
  only with a graphics card, and else when the user wants to hear the song.
  The separation library turns loud tracks down (up to 0.34, by up to 1.4 dB for the voice and 3.4 dB for the drums): now only a track with a peak over 1, and `Mix` gives it its level back.
  The end of a loop moves by up to 10 ms, so that beat 1 comes on time after the seam (`_even`): possible in 65 % of 106 loops of 27 songs. **Never write more than 65,536 samples at one time into an
  Ogg file:** libvorbis keeps the first piece on the stack, and 262,144 samples crash a thread with 1 MB.
- **The tempo in the window** (`score.tempo_range`): the file has each small change of the tempo, because no band is exact. The page says two numbers only when 80 % of the song is
  over a range of more than 8 %.
- **Instruments that never play** (`yamaha._plays`): a track gets a part of the style only when it plays in 30 % of the bars of a Main, or in an intro. The number of its notes does not count: before 0.31, a track
  with less than 2 % of the notes of the busiest one was left out. `variations.cover` moves a Main, inside the parts of the song that are like it, to the bars of an instrument that no other Main has.
- **Lyrics with chords** (`lyrics.py`, 0.25). The words come from LRCLIB (https://lrclib.net/docs), which is free, open and needs no account. `find` asks two times
  (title and artist, then all words) and takes the entry with the length of the recording. LRCLIB has the time of each line, and for many songs of each word
  ("Lyricsfile"): 9 of 12 well-known songs had them. When only another version of the song has them, its lines give the words their places. Without word times, `_on_notes` puts
  the words on the notes of the singer (syllables, dynamic programming). Measured with the notes of the separated voice on 3 songs with known word times, 744 words: the
  middle error is 0.21 s, 66 % of the words are within 0.35 s and 86 % within 0.6 s, so a chord is at most about one word away. Along the syllables only, without
  the notes, 57 % are within 0.35 s. `_shift` moves the lines when the recording starts later than the record. A chord is over the word that starts
  nearest to it; a chord after the last word gets its own place. The text file has 42 characters on a line: in the picture of the text display in Yamaha's Reference Manual (page 66),
  a letter of the fixed font is 8 of 800 dots wide, and the larger fixed fonts are at most 2 times as wide. The keyboard does not wrap a line by itself.
- **Automatic quality** (`app.auto_quality`): the first of Best, Medium and Quick whose expected time for the song is at
  most 5 times its length (the speeds measured on this computer, downloads not counted). When none is quick enough: Medium, up to 15 times
  the length: its notes are as exact as the ones of Quick, but the separate sound of the guitar and the piano says better who plays in each bar, so the style has more different Mains. Best needs 5.5 GB on an NVIDIA card. `--yes` uses this choice.
- **Speed without a graphics card** (`notes._quicker`): the note writer listens to pieces of 8 s. A new piece starts every 4 s, not every 2 s
  as in dettato; its maker measured the same score with both, and on 3 tracks of a real song the notes had the same F1 (0.54, 0.73 and
  0.93 or 0.91). On 4 cores of a server at 2.3 GHz, 1 s of a track takes 1.5 s (0.18: 2.7 s). A graphics card still uses 2 s.
- **Silence skip:** the note writer gets only the parts of a track with sound: 50 ms pieces more than 45 dB under the
  track's 95th percentile are silence; 0.5 s stays before and after each part with sound, silences under 3 s stay,
  and 1 s of silence joins the parts. The note times are moved back. Nothing is skipped when this saves under 15 %.
- **Long recordings:** the note writer needs about 10 MB of memory for each second of sound. A track with more than 8
  minutes of sound goes to it in pieces of 8 minutes at most, each cut at a quiet moment. SongToMIDI accepts 2 hours, and it
  refuses a recording that needs more memory than the computer has (3 GB, and 0.26 GB for each minute).
- Models download one time on first use (up to 1.6 GB for Best quality with the vocal split) to the user cache
  folder. Time estimates improve after each run.
- The conversion runs in its own process. **Stop** asks the process to stop and ends it after 4 s. A crash of the
  process shows its exit code. A step that sends no report for 60 s, or that takes 2.5 times its estimate, shows a
  note. A journal (`run.json`) tells the next start that a conversion did not finish.
- In Combine, the networks for the beats and for the parts of the song, and the writer of the sound files, work next to the clean-up of the notes
  (`pipeline.Beside`): 34 s in place of 50 s for a song of 5 minutes on 4 processor cores, with the same result. A recording of more than 30 minutes
  does one after the other, because of the memory.
- One copy runs at a time (an OS file lock on `instance.lock`). Files are written to a temporary name and then
  renamed, so a crash never leaves half a MIDI file. Settings are merged on save. Work folders and half-downloaded
  models of a crashed run are removed at the next start. `crash.log` keeps the stack of a hard crash.
- **The first letters:** `popular.tsv.gz` has the most-played songs of YouTube Music with their number of plays (made by `tools/popular_songs.py` from 5,000 artists: the
  charts of 49 countries, 147 kinds of playlists, and related artists; only songs with 20 million plays or more, 1 million in Tagalog and 50,000 in Ilocano; about 0.8 MB). `popular.find` gives the 10 best ones in 1 to 15 ms
  with no request. The order is the number of plays, times a factor (`search.strength`): 3 for the complete title, 1 for a title or an artist that starts with the words, 0.1 for
  a word inside. One or two letters mean a title. A song of an artist that only one country knows counts by its language (`popular.FIRST`; owner, 2026-12-26): English 1, Tagalog and the other languages of the
  Philippines 5, Ilocano 50 (they have far fewer plays; up to 800 million, so that the world hits stay on top), Spanish 0.3, all others 0.02. Songs from India are not in the list. The file has the names of about 2,000 Indian
  artists, so their songs also come last when YouTube Music gives them. When the list has fewer than 5 songs, the songs that YouTube Music shows under its own search field come too
  (`music/get_search_suggestions`, about 0.1 s).
- **The full search** follows after a 180 ms pause in the typing. It looks in the catalogue for the completed words ("yell" → "yellow coldplay") and adds the songs that the list
  does not have, in the same order. A song that hardly anybody played does not show beside a well-known one, unless it matches better.
- **Listen** (`preview.py`): yt-dlp downloads the sound to `<cache>/preview` (M4A/AAC first, which every window engine plays; about 4 MB), and the window's own server gives the file to the player while it
  still grows (HTTP Range), so the page loads sound only from its own server. These files are deleted when the window closes. The song starts with its first bytes:
  - **The question before the click** (`Previewer.look`): the first 3 songs 0.7 s after the last change of the list, and each song on which the pointer rests for 150 ms. This asks for no sound.
  - **The quick way** (`preview._quick`): the YouTube services that yt-dlp itself uses on a computer without a JavaScript program: the page of the song and one answer. The complete way of a conversion asks a second service, and Deno calculates
    with YouTube's program. yt-dlp also waits before a download when YouTube shows an advertisement first; most of this time is over at the click. When the quick way does not work, the complete way follows, then the other copies of the
    song (`search.other_copies`). With a `cookies.txt` only the complete way is used.
  - **No repair:** an M4A file of YouTube is a chain of pieces with its index at the start, and a player can start with the first piece. A web view that cannot play it (`NotSupportedError`) gets the complete file in one piece
    (`audio.in_one_piece`).
  - Measured in Chromium with the real window and a stand-in for YouTube (1 MB each second, 0.9 s for an answer), from the click to the sound: 0.15 to 0.19 s for a song that was asked before, 1.6 s for a click at once, 0.05 s for a song that played before. With the wait for the
    complete file: 4.4 to 6.4 s. A real song from SoundCloud: 2.2 s (many pieces with no known size, so it starts at the end of the download). Not tested with YouTube itself: it refuses the computers in the cloud.
  - Up to 0.46.0, the server passed the stream of YouTube on to the player, and **Listen** never worked: a player asks for the whole sound at once (`Range: bytes=0-`), and YouTube answers 403 to that. yt-dlp asks for 10 MB at a time. Never give the player an address of YouTube.
- **Search:** one search asks three YouTube Music lists at the same time (songs, the unfiltered list for the "top
  result", and videos), about 0.4 s in all, with a 5 s connect and 10 s read time-out and one retry. The results are
  ranked by how well they match the words (typing errors and unfinished words count), with official recordings first
  and karaoke, "8D", "slowed" and 1-hour versions last. When the top result is an artist with that name, that
  artist's most-played songs come first. When nothing matches well, the wide search adds YouTube (`ytsearch`) and
  SoundCloud (`scsearch`, without 30-second previews); the window shows the YouTube results first and the SoundCloud
  results when they arrive. When YouTube Music does not answer, the search uses YouTube. Results stay in a cache for
  the session. A Spotify, Apple Music or Deezer link gives the title, the artist and the length, and the search finds
  the same recording. Spotify's page of a song has no data for programs since 2026: SongToMIDI reads the page of Spotify's small player for other web sites
  (`open.spotify.com/embed/...`), and Spotify's public oEmbed answer when that page has another form.
- **Download:** yt-dlp with Deno (installed with SongToMIDI) for the full YouTube format list and full speed; Node.js
  is used when Deno is not available. The format order is original language, YouTube's quality mark (no DRC), 256 kbps with Premium, Opus, then
  the bit rate, in 10 MB parts. A short break of the connection: the download waits up to 8 s and goes on. The length of the sound must be the length that the website says (3 % or 3 s less at
  most), and no part can be missing: else the same address one more time, then up to 3 other copies (YouTube Music, YouTube,
  SoundCloud) with the same title, artist, kind of recording (no live, karaoke or remix copy of a studio recording) and a length within 3 %; not after a network or disk problem.
- **YouTube Music Premium (256 kbps):** export the cookies of a browser that is signed in to YouTube Music Premium to
  a `cookies.txt` file (Netscape format), and put it in the settings folder. SongToMIDI then downloads the 256 kbps
  formats. Keep this file private: it gives access to your account. SongToMIDI makes the file readable for you only,
  and gives yt-dlp a private copy for each run (yt-dlp writes the file back when it ends).
- `installer.py` (standard library only) installs, updates and repairs. It skips the package install when the dependencies
  did not change, and it puts the old program files back when a copy fails. `python installer.py where` shows the folders.
  `SONGTOMIDI_HOME` changes the program folder: give a full path to a new or empty folder, or to a SongToMIDI program
  folder. An update from the window goes to the folder where that copy runs, also without the variable.
- The installer picks the PyTorch build for the computer. NVIDIA: it reads the card, its generation and the driver's
  CUDA version (nvidia-smi, else Windows or `/proc`), reads the CUDA builds for this Python from the PyTorch server,
  and tries up to 3 of them (the newest PyTorch that the driver runs, cu126, then one the driver runs without minor
  version compatibility). A build counts only when a test calculation on the card works. If none works, it installs
  the processor build and keeps the reason in `install.json` (`gpu_setup`); it tries again when the driver changes,
  or with `installer.py install --gpu` (the window's **Use graphics card**). The standard build on Apple chips, and
  the processor build in all other cases. If no Python 3.11–3.13 is found, it
  installs a private Python with [uv](https://github.com/astral-sh/uv) in `.tools` (one pinned uv version, checked
  with SHA-256).
- **Old Macs.** The newest PyTorch runs on Apple chips with macOS 14 or newer only. Two other lists have all parts in older versions that fit together:
  `old-mac-intel.txt` (PyTorch 2.2.2, the last one for Intel processors, with NumPy 1.26) and `old-mac-apple.txt` (PyTorch 2.11, for macOS 12 and 13). Both are
  for macOS 12 and newer (`installer.old_mac`). The installer installs such a list with `--no-deps`, because audio-separator asks for a newer PyTorch; it works
  with the older one: all tests and real conversions. The lists were made with `uv pip compile` (macOS 12, Python 3.12). On these Macs, the processor does
  the work: PyTorch uses the graphics part of an Apple chip from macOS 14 only. After an update to macOS 14, the installer makes the Python folder again.
- **Apple chips** (`card.py`). Their graphics part (PyTorch: `mps`) is 3 to 4 times faster than the processor, but with some versions of macOS and PyTorch it
  gives wrong results and no error. So, before SongToMIDI uses a model on it for the first time, the graphics part and then the processor work on the loudest
  6 s of the song. If the results differ by more than -40 dB, or more than 10 % of the notes differ, the processor does all the work from then on, and the
  window says it. The answer is in the settings (`graphics_part`) and counts until macOS, PyTorch or the chip changes. Measured on GitHub's computers (Apple
  M1, virtual), graphics part against processor, each track with sound: macOS 15 with PyTorch 2.16: -78 dB or better, and the same notes. macOS 26.7 with
  PyTorch 2.13: 0 to -30 dB and 92 drum hits, not 18. The cause there: each `linear` layer with a bias is wrong (PyTorch 2.11, 2.13 and 2.16), and right
  without the bias. SongToMIDI adds the bias in a second step (`bias_in_a_second_step`): -73 dB or better. With this, macOS 26.7 and 27.0 with PyTorch 2.16
  give the notes of the processor, but 2 to 4 of 55 drum hits differ. macOS 15 with PyTorch 2.11: the same tracks, but no bass notes and no chords. When the
  graphics part stops, PyTorch prints it and goes on with wrong numbers. So each long work ends with a small sum (`still_works`); if it is wrong, or if
  PyTorch reports an error, the processor does the work again (`gave_up`).
- **Real computers.** `.github/workflows/computers.yml` installs SongToMIDI as a user does it on Macs (Intel, Apple chip) and Windows (10, 11, ARM), runs all tests,
  converts a short song, compares the notes with the notes of the song (`tools/computer_test.py`) and opens the window. On the Macs, `tests/virtual_keyboard.py` puts the simulated keyboard behind real MIDI ports.
- Safety: signed updates (`sign.py`, `tools/release.py`, signed on GitHub by `.github/workflows/sign-release.yml`), pinned model files (`notes.PINS`), links to public hosts only
  (`netguard.py`), a log with no user name (`system.private`). The details are in [SECURITY.md](../SECURITY.md).

## How exact is the result?

Measured with test songs whose notes are known (made with a General MIDI sound set, so they are easier than a real
recording), from the sound to the MIDI file, on a processor. Versions 0.12.0 to 0.15.0, December 2026.

| What | Result |
|---|---|
| Bar lines (3 runs, 73 bars) | All within 10 ms, 4 to 6 ms on average |
| Bar lines in 14 real clips of 30 s with marks by people | All bars correct in 64 % of the clips |
| Chords (3 runs) | 69 of 73 bars correct |
| Bass notes (3 runs) | 539 of 539 found, no wrong note |
| Drum hits (3 runs) | 89 to 97 % found, 89 to 93 % of the written hits correct. An open hi-hat becomes a closed one |
| Guitar, piano and strings with the bass (3 runs) | 98 % of the notes found. 77 % of the written notes are played at that moment; more than half of the others are a second strike of a note that sounds. 2 to 5 % are not in the harmony |
| The same song again on the same computer | The same notes |
| The kind of sound of an instrument (184 parts, 10 s of a full band after the separation, only sounds that the training did not have) | The first kind is correct for 40 %, one of the first 3 for 68 %, one of the first 5 for 85 % |
| Drummer or drum machine in 72 real songs, from 7 s of the separated drums | 5 % of the drummers become a machine; 44 % of the machines become a drum kit |
| A bad recording (MP3 with 64 kbit/s, 14 dB softer) | The same exactness |

Real recordings are more difficult. Four complete songs of the RWC Popular set went through all steps of 0.19.0 with quality **Medium**, and
people wrote down their true notes. The table shows the bars of the Mains, as they are in the style file (F1: 1.00 is perfect, a wrong
note and a missing note both cost):

| Part | Pop with a band | Dance pop | Live rock | Fast heavy metal |
|---|---|---|---|---|
| Bass drum | 1.00 | 0.99 | 0.96 | 0.48 |
| Snare | 1.00 | 0.87 | 1.00 | 0.65 |
| Hi-hat | 0.81 | 0.68 | 0.97 | 0.45 |
| Bass | 0.98 | 0.99 | 0.92 | 0.79 |
| Guitars, piano, strings and others together | 0.73 | 0.55 | 0.54 | 0.42 |
| The same, in any octave | 0.84 | 0.63 | 0.76 | 0.51 |
| Notes in the style that are in the harmony of the song at that moment | 95 % | 95 % | 97 % | 85 % |
| Parts of the style with the correct instrument, without the drums (0.18.0) | 4 of 4 (1 of 6) | 5 of 6 (2 of 5) | 1 of 4 (2 of 6) | 2 of 2 (2 of 2) |

**The four qualities** (0.40, the complete program; owner, 2026-12-26: "The quality descriptions are not even close to being accurate"). Three pieces of 25 s of real songs with voice, drums, bass, guitar, piano and strings (RWC Popular 44, 47 and 52,
which no test had used before) went through the whole program with each quality. People wrote down the true notes. Each cell has the F1, and in brackets the part of the written notes that is correct:

| | Best | Medium | Quick | Do not separate |
|---|---|---|---|---|
| Drums | 0.98 (97 %) | 0.98 (97 %) | 0.98 (97 %) | 0.88 (81 %) |
| Bass, in any octave | 0.91 (94 %); 0.36: 0.87 (86 %) | 0.93 (97 %); 0.36: 0.82 (74 %) | 0.93 (97 %); 0.36: 0.75 (63 %) | 0.78 (66 %) |
| Bass, in the exact octave (0.41) | 0.91 (94 %); 0.40: 0.56 | 0.93 (96 %); 0.40: 0.73 | 0.93 (96 %); 0.40: 0.70 | |
| Voice, in any octave (0.41) | 0.88 (92 %); 0.40: 0.91 (93 %) | 0.87 (90 %); 0.40: 0.78 (69 %) | 0.89 (94 %); 0.40: 0.87 (83 %) | 0.79 (72 %) |
| Pitch of the lead singer over the time, exact octave (0.41) | 0.72; 0.40: 0.68 | 0.74; 0.40: 0.56 | 0.75; 0.40: 0.62 | |
| Guitars, piano, strings and others together | 0.75 (74 %) | 0.72 (70 %) | 0.74 (72 %); 0.36: 0.70 (71 %) | 0.65 (75 %, but only 57 % of the notes are there) |
| Correct piano notes that are on the piano track | 74 % | 76 % | 89 % | 88 % |
| Correct guitar notes that are on the guitar track | 60 % | 61 % | 38 % | 49 % |
| Correct notes of the other instruments that are on their track | 64 % | 56 % | 65 % | 65 % |
| All correct notes that are on the track of their instrument | 66 % | 68 % | 63 % | 70 % |

In 0.41 the voice and the bass got their notes with the pitch meter (`singer.py`) from the same tracks; the rest is the run of 0.40. The complete program of 0.41 with Medium gives the same numbers: drums 0.98, bass 0.93, voice 0.87, the others 0.72. With Best, the voice loses some notes of the second voice, which the true notes have too: 1 of 114 notes of the lead singer is lost.
(0.36 had 0.77 for the guitars, piano and strings of Best: measured with these three tracks alone, without the clean-up against the voice and the bass.) Two complete songs (RWC Popular 8 and 90) with Medium and Quick gave the same picture in 0.34: bass 0.87 and 0.89 with Medium, 0.97 and 0.95 with Quick; guitars, piano and others 0.75 and 0.59, 0.75 and 0.58. With Quick,
the note writer itself gives the notes of the guitar, the piano and the strings to different tracks; only their sound is one file. The published
numbers of the separation (SDR in dB, more is cleaner; the sets of songs are not the same): Medium has 8.5 for drums, 10.1 for bass and 9.6 for the voice, Quick 9.4, 11.6 and 9.9 (the list in audio-separator), and the newest version of
the model of Best 14.3, 14.9 and 12.5 ([MVSEP](https://mvsep.com/en/algorithms)). The fills are weaker than the Mains: toms are often missing (8 to 33 % found). In 46 other pieces (0.45), 36 % of 184 toms are found, but in 2 of
the 29 songs with toms they only double the bass drum and the snare; without these two songs it is half, and where a tom is missing, a drum hit with another name is there in most cases. **Tested and not used:** a judge that sees the toms, the snare and the bass drum around a doubtful tom (F1 0.48 to 0.51); the sound of the hit (0.46: how far it is from the snares and the bass drums of the same song, its pitch, how
long it rings: 0.49, the drum model alone 0.50);
a model that separates the drum kit into its drums (MDX23C DrumSep, 438 MB; 22 pieces with 175 toms, 0.51: F1 0.48, the app 0.49; it finds 45 % and not 39 %, and 52 % of its toms are right, not 64 %). In 2 pieces with 68 of these toms, they only double the bass drum and the snare: no model hears them;
a drum model that is said to be good with toms ([ADT_STR](https://github.com/pier-maker92/ADT_STR), 289 MB, CC BY-SA 4.0; all 46 pieces, 0.51: it finds 38 % of the 184 toms, but only 8 % of the toms that it writes are right, and it writes 352 in the 17 pieces that have none; its bass drum is as good as in the app,
F1 0.91 and 0.92, its snare 0.71 and 0.77, its hi-hat 0.51 and 0.85). The app writes no tom in these 17 pieces. Without the two pieces with doubled toms, it finds half of them, and 68 % of its toms are right.

**Guitar, piano and strings** (0.36; owner, 2026-12-27: "make the guitar, piano and strings more accurate"). Where the wrong notes with Best came from, in the same three pieces: 1,227 written, 885 correct. 35 % of the
wrong ones have the right name in another octave. Most of these are guitar, and the recording has the low note: its odd harmonics are as strong as in the correct notes (4.7 and 4.0 dB). So a part of these "wrong" notes
is in the recording, and the true notes that people wrote have another octave there. What changed:

- **A left and a right guitar are one pass of the note writer.** Two passes hear each guitar in half of the sound, and joining their results lost correct notes. On 6 other pieces of 14 s the guitar is as exact with one pass (F1 0.275 and 0.278),
  and SongToMIDI decides the same about one or two guitars in all of them.
- **Medium: guitar, piano and the other instruments are one pass.** The 6-track Demucs model puts the piano into the Guitar and the Other track too, so each track gave the same notes again. Now the note writer hears the three together, and its
  names say who plays. By the loudness of each note in the three tracks instead of the names: 0.38 in place of 0.58 (F1 with the correct track). Six harder pieces of 14 s (RWC Popular 10, 17, 29, 30, 42 and 54), after the clean-up:
  57 % of the written notes are correct (0.35: 47 %), F1 with the correct track 0.33 (0.31): piano 0.27 (0.19), the others 0.44 (0.40), guitar 0.30 (0.29). Test each song alone: several songs in one file confuse the names.

**What the wrong notes are** (0.40; 28 pieces of 20 s from 28 songs of RWC Popular, Medium, after the clean-up, guitar, piano, strings and others together): of 7,815 written notes, 59 % are the true note. 17 % have the right name in another
octave (most of them one octave under a true note, and the recording has them: see above), 13 % are a second start of a note that sounds, 4 % belong to the bass or the voice, and 6 % are in no true part.

**The limit of the note writer** (0.41). A trained judge that sees 104 signs of each written note (all numbers of the note writer around it, its loudness in each track, the beat, the bar before and after it, the notes of the bass and the voice) and learns
from some of the 28 songs what a wrong note is, brings F1 0.576 to 0.590 on the others; with the chords of the recording 0.591. So the information is not in the sound that SongToMIDI has. The wrong notes are musical: 69 % of them are in the chord of the
song at that moment (the correct ones: 74 %). To hear each piece also one semitone higher and lower: 0.583 to 0.582. Long notes of strings and pianos are often written as two or more (a held note of 1 s or more has 34 % of its length in the middle): half of these
second starts are real ones of another instrument, and no sign tells them apart (0.71 where 0.5 is chance).

**Tested and not used** (0.40): networks for one instrument (guitar, piano, bass and saxophone, [MIT licence](https://huggingface.co/xavriley/midi-transcription-models)): on separated tracks of songs, the one for the guitar has F1 0.37 where the note writer has 0.57, and the one for the bass 0.70 where SongToMIDI has 0.80 on the same songs; to
let the note writer hear guitar, piano and strings a second time in the song without the drums (0.556 to 0.561, for a third more time); 12 signs in the sound that a note starts again (0.70 where 0.5 is chance: half of the notes that it removes are
correct); a loudness limit in the Guitar, Piano and Other tracks of Best (0.773 to 0.775).

**Tested and not used:** to leave out the notes that the note writer is not sure of (0.77 to 0.78 on three pieces, 0.22 to 0.19 on six others); to hear the guitar, the piano and the others of Best together one more time and compare (0.77 to 0.78, for one more pass);
to add notes that only the pass over the whole song has (5 to 10 % of them are correct); to give a note that two tracks have only to the surer one (0.74 to 0.71 with the correct track); the voices model with two looks at each moment, not four (with two
singers, the backing vocals differ by -9 dB, and nothing says which result is better).

For other songs, the maker of the note writer measured on the RWC Popular set (whole songs, no separation)
57 % for the note starts, 72 % for the pitches over time and 51 % for the drum hits (F1,
[dettato](https://huggingface.co/kobimusic/dettato)). Many instruments at the same time, much reverb, a distorted guitar and
voices are the most difficult. The 6-track model of **Medium** has a weak piano, as its makers say
([Demucs](https://github.com/facebookresearch/demucs)).

## Terminal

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

## Develop

```bash
python -m venv .venv && .venv/bin/python -m pip install -e ".[test]"
.venv/bin/python -m pytest
```

The window is in `src/songtomidi/gui/`: a small local web server (`server.py`) and the page (`static/`). The design
rules are in `DESIGN.md` (the [HighBar](https://github.com/drGrey32/HighBar) standard).
`python tools/build_test_page.py` builds `dist/SongToMIDI-window-test.html`, the window with example data, to test it in
a browser. `node tools/page_test.cjs` does this with 32 tests (it needs Playwright).

The lint rules are in `pyproject.toml` and `eslint.config.mjs`. Both commands must find nothing:

```bash
ruff check .
npx eslint .
```
