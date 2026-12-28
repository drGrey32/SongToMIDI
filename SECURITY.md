# Security and privacy of SongToMIDI

This file tells what SongToMIDI sends, what it receives, what it keeps, and how it checks what it downloads. It is for
users who want to know, and for every person who changes the code. Keep it true: a change to the network traffic, the
files or the checks changes this file in the same commit.

## 1. Rules

1. SongToMIDI sends no usage data, no crash reports and no data about the user to anybody. It has no account.
2. SongToMIDI sends to a service only what that service needs for the task that the user started (for example, the
   words of a search to YouTube Music).
3. SongToMIDI runs or loads only code and model files that it checked: a signature (the update), a SHA-256 (the models,
   uv, pip, the Visual C++ runtime on Windows) or a package server over HTTPS (the Python parts).
4. SongToMIDI accepts connections only from the same computer (127.0.0.1), and only with the window's random key.
5. A link that the user pastes cannot make SongToMIDI open this computer or a device on the local network.

## 2. Outbound traffic (what goes out)

All connections use HTTPS with a certificate check. No code turns the certificate check off.

| When | Host | What SongToMIDI sends |
|---|---|---|
| The user types in the search field | `music.youtube.com` | The words, from the third letter. For one or two letters, the list of songs in the app is enough: they are sent only when it has fewer than 10 songs for them. Text that looks like a file path is never sent. |
| The window opens | `music.youtube.com` | A search for the letter "a", so that the first search is fast. |
| A wider search (few good results) | `www.youtube.com`, `api-v2.soundcloud.com` | The words. |
| The first 3 songs of a search and the song under the pointer (so that **Listen** starts at once), **Listen**, or **Convert song** | `www.youtube.com`, `*.googlevideo.com`, SoundCloud hosts | The address of the chosen recording. `cookies.txt` only when the user put one in the settings folder. |
| The window shows a result | `i.ytimg.com`, `*.googleusercontent.com`, `*.ggpht.com`, `*.sndcdn.com` | A request for the album art. No other image host is allowed (content security policy). |
| **Show lyrics**, or the lyrics are saved or sent to the keyboard | `lrclib.net` | The title and the artist, one time for each song. For a file of the user: the title and the artist that are in the file, or else its name without the folder. |
| The user pastes a Spotify, Apple Music or Deezer link | `open.spotify.com`, `itunes.apple.com`, `api.deezer.com` | The ID of the song from the link. The share code (`?si=`) is not sent. |
| **Get the app** (after a file for Yamaha's app is saved) | `usa.yamaha.com` | Nothing from SongToMIDI: the user's web browser opens Yamaha's page. |
| The user pastes another link | The host of the link | A normal page request. Only public internet hosts (each redirect is checked), at most 4 MB. |
| The first conversion with a quality, and the first time that **The original song** on the style page needs the model of Best quality | `github.com` (audio-separator model files) | A download request. |
| The first conversion | `huggingface.co` and its file servers | A download request for the note writer's 8 files, at one pinned revision. No usage data, and no Hugging Face key of the user. |
| One time each day, in the background | `raw.githubusercontent.com` | A request for `release/latest.json` and `release/latest.sig`. The User-Agent is `SongToMIDI/<version>` only. |
| **Install update** | `github.com` (`codeload.github.com`) | A request for the ZIP file of the signed tag. |
| One time each week (installed copy only) | `pypi.org`, `files.pythonhosted.org` | A request for the yt-dlp release list, then the download of one yt-dlp release that is at least 3 days old. |
| The installer | `pypi.org`, `files.pythonhosted.org`, `download.pytorch.org`, `github.com` (uv, Python), `aka.ms` (Windows) | Download requests. |

YouTube, SoundCloud and the other services see the computer's IP address, as for every web site. They also see the
search words and the recordings that the user chooses. This is necessary for the task.

The window page cannot connect to any other host: its content security policy allows scripts, styles, fonts, sound
and connections from the window's own server only (`'self'`), and pictures from the album-art hosts above.

**The keyboard on a USB cable** (`usb.py`): SongToMIDI asks each MIDI device of the computer one time who it is (a standard MIDI message), and a device with a name of Yamaha again while it does not answer. It connects to a
Yamaha keyboard only: to read the names and sizes of its files while the list of files is open, to write one new file (a style, or the lyrics with chords) when the user clicks
**Send to**, and to copy, rename, move or delete the one file or folder that the user chose. **Delete** asks first. SongToMIDI never replaces a file, and it does not
change the keyboard's own folders and the Expansion Packs. These changes are possible on a PSR-SX720 only: a real one
showed that it does them. A path with "*" or "?" is refused, because it can mean more than one file. The names of the files go to the window only, not into the log and not to the
internet.

## 3. Inbound traffic (what comes in)

- One HTTP server, bound to `127.0.0.1` on a random port. Other computers cannot connect to it.
- It answers only when the `Host` header is `127.0.0.1:<port>` or `localhost:<port>`. So a web page in a browser cannot
  reach it through DNS rebinding.
- Each API request must carry the window's random key (24 bytes from `secrets`), compared in constant time. Other web
  pages do not know the key, so they cannot start, stop or read anything.
- The print page opens in the user's web browser. It gets its own key, which reads the score sheet and the chord sheet only
  and ends after 30 minutes. The window's key does not go into the browser history. One exception: when this computer cannot
  show the window (on Linux without a web view, for example), the window itself opens in the browser, with its key in the address. A new
  start makes a new key.
- A request body is at most 1 MB (an audio file at most 2 GB). A length that is not a number is refused at once.
- Static files come from the `static` folder only (a path that leaves the folder gets 404).
- The window and its conversion process talk through an unnamed pipe of the operating system (`multiprocessing`).

## 4. What SongToMIDI keeps on the computer

| What | Where | Protection |
|---|---|---|
| Settings | The settings folder | Written with permissions 0600 (only this user). |
| `cookies.txt` (only if the user put it there) | The settings folder | SongToMIDI sets it to 0600. yt-dlp gets a private copy (0600) for each run, and the copy is deleted after the run. |
| The window's key (`window.json`) | The cache folder | 0600. Deleted when the window closes. |
| Log files (`songtomidi.log` and 3 older ones) | The cache folder | The home folder is written as `~`. Links lose their query, except the parts that name a song (`v`, `list`, `i`). Song titles stay in the log. |
| `crash.log` | The cache folder | Python tracebacks after a hard crash. They can show the program folder. At most 2 MB. |
| `install.log` (the last installation, update or repair) | The folder `logs` in the cache folder | The home folder is written as `~`. |
| A copy of an audio file that the user drags into the window (`dropped`) | The cache folder | Deleted at the next start. |
| Work files of a conversion | A temporary folder (0700) | Deleted after the conversion, and at the next start after a crash. |
| The last 6 songs (`history`): title, artist, link, notes, your changes, the paths of the saved files, the recording, and the sound of each instrument | The cache folder | It stays on this computer. **Remove** in **History** deletes it; the oldest song is deleted when a fourth one comes. The files are JSON, MIDI and sound only: nothing in them can run. |
| Models | The cache folder and the Hugging Face cache | Checked with SHA-256. |

On macOS and Linux the settings folder, the cache folder and the program folder are 0700 (only this user). The
uninstaller removes the program, and asks before it removes the models and the settings.

## 5. Checks of downloaded code and data

- **Update of SongToMIDI.** Each release has a list of every file with its SHA-256 (`release/latest.json`) and an
  Ed25519 signature of that list (`release/latest.sig`). The public key is in `update.PUBLIC_KEYS`; the private key is
  on the owner's computer and in the secret `SONGTOMIDI_RELEASE_KEY` of the GitHub environment "release", never in
  the repository. **Install update** reads the list, checks the signature, refuses a version that is not
  newer, downloads the tag, and checks every file (no file more, no file less, no file changed) before any file runs. A
  changed file, or a release that the key did not sign, stops the update. See section 7.
- **Note writer (dettato).** `notes.PINS`: one revision of each Hugging Face repo and the SHA-256 of each file. A file
  that does not agree is downloaded again one time, then refused. dettato cannot download a file that is not pinned.
- **Beat model, section model, chord model and pitch meter.** They are parts of SongToMIDI (`src/songtomidi/beatthis/small0.safetensors`,
  `src/songtomidi/allin1/harmonix.safetensors`, `src/songtomidi/chordnet/chords.safetensors`, `src/songtomidi/swiftf0/swift-f0.onnx`), so nothing is
  downloaded, and the signature of the update covers them. A safetensors file holds numbers only and cannot run code; an ONNX file holds
  numbers and the names of the calculations of onnxruntime. The makers of the chord model published it in the old format of PyTorch, which can run
  code: `tools/chord_weights.py` reads only its numbers, with a reader that refuses everything else.
- **Sound model and sound library.** Also parts of SongToMIDI (`src/songtomidi/ced/ced-tiny.safetensors`, the tables `sounds.npz`,
  `near.npz` and `heard.npz`, `library/sounds.ogg`, `keyboards.json.gz`): no download, covered by the signature, and only numbers, names and
  sounds. The comparison runs on your computer; no sound leaves it.
- **Separation models (audio-separator).** audio-separator 0.49.1 and newer check each model file against the SHA-256
  in its `model-checksums.json`. SongToMIDI loads only a model whose file is in that list.
- **yt-dlp.** From PyPI only, as a built package, and only a release that is at least 3 days old (1 day after a failed
  download): a bad release is usually found and withdrawn in that time. Its JavaScript helper (Deno) runs with
  `--no-remote`. yt-dlp never reads `file://` links, gives only the first song of a playlist, refuses live streams and
  stops a download at 1.5 GB.
- **Installer.** uv is one pinned version, checked with SHA-256. pip is one pinned version, checked with SHA-256. Each
  pip command uses one package server only (no dependency confusion). A repair installs only the parts that SongToMIDI
  names. The Visual C++ runtime starts only with a valid Microsoft signature.
- **Update ZIP.** No path that leaves the folder, no links, at most 300 MB packed and 600 MB unpacked.

## 6. Known limits

- The first installation trusts the ZIP file that the user downloads from GitHub.
- The Python parts come from PyPI over HTTPS, at the tested versions, but without a hash for each file. When a tested
  version does not install on a computer, the installer takes the newest version that the parts list allows.
- A pasted link is checked before each request, but the name of a host can point to another address a moment later
  (DNS rebinding). yt-dlp follows the redirects of a pasted link by itself.
- The address check does not apply to the fixed services (YouTube, SoundCloud, Spotify, Apple, Deezer), and it accepts
  198.18.0.0/15, which VPNs in "fake IP" mode use. When only a proxy can find a host, the proxy finds it and there is
  no address to check.
- Song titles and search words stay in the log file on the computer.
- GitHub signs each new version on `main` (section 7). So a person who can push to `main`, or who controls the owner's
  GitHub account, can make a signed update. Protect the account with two-factor sign-in. With a required reviewer on
  the "release" environment, no version is signed before the owner approves it on GitHub.

## 7. Release steps (owner only)

One time:

1. On the owner's computer: `python tools/release.py keygen --out <a file outside the repository>`. Put the public
   key that it shows into `PUBLIC_KEYS` in `src/songtomidi/update.py`. Keep a copy of the private key in a safe place.
   Without it, no installed copy accepts a new update. With it, anybody can make an update that the copies accept.
2. On GitHub: **Settings > Environments > New environment**, name `release`.
   - **Deployment branches and tags**: **Selected branches and tags**, add `main`.
   - **Environment secrets > Add environment secret**: name `SONGTOMIDI_RELEASE_KEY`, value the one line in the
     private key file.
   - Recommended: **Required reviewers**: the owner. Then each release waits until the owner clicks
     **Review deployments > Approve and deploy** (also in the GitHub app on a phone).

For each release: change `__version__` in `src/songtomidi/__init__.py` and push to `main`. The workflow
`.github/workflows/sign-release.yml` finds the new version, tags the commit `v<version>`, signs the tag
(`tools/sign-release.sh`, `tools/release.py sign`), and pushes the tag and `release/` to `main`. Installed copies then
see the update. When the workflow fails (for example, no secret yet), fix the cause and click **Re-run jobs**.

A second workflow, `computers.yml`, installs and tests SongToMIDI on the Macs and Windows computers of GitHub. It has no secret, it can only read the
repository, and it uses no actions from other repositories.

To sign by hand instead (the key stays on the computer only):

```bash
git tag v<version>
python tools/release.py sign --key <the private key file>
git add release && git commit -m "Release v<version>"
git push origin main v<version>
```

When uv or pip get a new version, change `UV_VERSION` and its hashes in `install.sh` and `install.ps1`, and
`PIP_VERSION` and `PIP_SHA256` in `installer.py`. When dettato gets new models, change `notes.PINS`.

## 8. Report a problem

Open an issue on GitHub with the words "security" in the title, and do not put the details of an attack in it. The
owner then asks for the details in private.
