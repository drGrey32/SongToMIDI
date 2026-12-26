"""The lyrics of a song with its chords above the words, for a singer who plays.

* The words come from LRCLIB (https://lrclib.net), a free and open database that needs no account. SongToMIDI asks it only when the user opens,
  saves, prints or sends the lyrics, and sends only the title and the artist.
* LRCLIB knows the time of each line, and for many songs the time of each word. When one entry of the song has the times of the words, all
  entries with the same line can use them (`find`). Else the notes of the singer say where the words are (`_on_notes`): two of
  three words are then less than 0.35 s from their place, and most others are one word away (EXPERTS, "Lyrics with chords").
* A video can start later than the record: the notes of the singer also give this shift (`_shift`).
* `sheet` puts the chords of the song over the words, with the parts of the song as headings, and the bars without words as bars of chords.
  `text` writes it as a text file, for a computer and for the display of a Yamaha keyboard.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from itertools import pairwise
from urllib.parse import urlencode

import numpy as np

from .netguard import get_page
from .search import fold, plain_title, same_name

log = logging.getLogger("songtomidi")

API = "https://lrclib.net/api/search?"
HEADERS = {"User-Agent": "lyrics-client/1.0"}      # no name of a person or a project
OTHER = 0.25                    # an entry whose length differs by more than this part of the song is another recording
SAME = 2.0                      # s: two entries of this difference in length are the same recording
FAR = 20.0                      # s: the most silence that a video has before the song
WIDTH = 42                      # characters on a line: the text display of the PSR-SX720 in its largest letters (EXPERTS)
BARS = 4                        # bars of chords on a line
NAMES = {"intro": "Intro", "ending": "Ending", "verse": "Verse", "lift": "Pre-chorus", "chorus": "Chorus", "bridge": "Bridge", "solo": "Interlude",
         "break": "Quiet part"}

_STAMP = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")
_WORD_STAMP = re.compile(r"<\d+:\d+(?:\.\d+)?>")
_VOWELS = re.compile(r"[aeiouy]+")
_LETTERS = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "…": "...", "♭": "b", "♯": "#", "ß": "ss", "æ": "ae", "Æ": "AE",
                          "ø": "o", "Ø": "O", "œ": "oe", "Œ": "OE", "ł": "l", "Ł": "L"})


class LyricsError(Exception):
    """A problem in words for the user."""


NONE = "LRCLIB has no lyrics with times for this song."
NO_ANSWER = "LRCLIB does not answer. Check the internet connection, then try again."


# ---- where the words come from -----------------------------------------------------------------------------------------

def find(title: str, artist: str, seconds: float, ask=None) -> dict:
    """The words of the song: {"lines": [[start s, text]], "words": {line: [s after the start of the line, for each word]}, "length": s}.
    A line with no text is the end of the line before it. ask(words of the search) -> the entries of LRCLIB, for the tests."""
    ask = ask or _ask
    short, first = plain_title(title, artist).strip(), re.split(r",| & | feat\.? ", artist or "")[0].strip()
    if not short:
        raise LyricsError(NONE)
    known: dict = {}
    for query in ({"track_name": short, **({"artist_name": first} if first else {})}, {"q": f"{short} {first}".strip()}):
        try:
            got = ask(query)
        except LyricsError:
            if known:                                            # the first answer has the song: enough
                break
            raise
        for entry in got:
            if isinstance(entry, dict) and entry.get("id") not in known and _fits(entry, short, artist):
                known[entry.get("id")] = entry
        if any(e.get("hasWordSync") for e in known.values()):
            break
    away = lambda e: abs(float(e.get("duration") or 0) - seconds) if seconds else 0.0
    same = lambda e: fold(plain_title(str(e.get("trackName") or ""), str(e.get("artistName") or ""))) == fold(short)
    entries = sorted(known.values(), key=lambda e: (not same(e), away(e)))
    lines, words = {}, {}
    for e in entries:
        rows = _words(e.get("lyricsfile") or "") if e.get("hasWordSync") else []
        for _, text, times in rows:
            words.setdefault(fold(text), times)
        lines[e["id"]] = [(t, text) for t, text, _ in rows] or _lines(e.get("syncedLyrics") or "")
    timed = [e for e in entries if any(text for _, text in lines[e["id"]]) and (not seconds or away(e) <= OTHER * seconds)]
    if not timed:
        raise LyricsError(NONE)
    # of the entries of this recording, the one with the most lines whose words have a time: all of them, or a part
    near = [e for e in timed if away(e) <= max(SAME, away(timed[0]))]
    best = max(near, key=lambda e: float(np.mean([fold(text) in words for _, text in lines[e["id"]] if text])))
    used = {fold(text) for _, text in lines[best["id"]]}
    return {"lines": [[round(t, 3), text] for t, text in lines[best["id"]]], "words": {k: v for k, v in words.items() if k in used},
            "length": float(best.get("duration") or 0)}


def _ask(words: dict) -> list:
    import requests

    try:
        got = get_page(API + urlencode(words), HEADERS, (5, 15)).json()
    except (requests.RequestException, ConnectionError, ValueError) as e:
        log.info("LRCLIB did not answer: %s", type(e).__name__)
        raise LyricsError(NO_ANSWER) from e
    return got if isinstance(got, list) else []


def _fits(entry: dict, title: str, artist: str) -> bool:
    name, by = str(entry.get("trackName") or ""), str(entry.get("artistName") or "")
    numbers = lambda text: re.findall(r"\d+", text)              # "Pt. 1" and "Pt. 2" are two songs
    name = plain_title(name, by)
    if not same_name(name, title) or numbers(name) != numbers(title):
        return False
    return not artist or same_name(by, artist) or bool(set(_names(by)) & set(_names(artist)))


def _names(artist: str) -> list[str]:
    return [fold(x) for x in re.split(r",|;| & | feat\.? | with ", artist) if fold(x)]


def _lines(synced: str) -> list[tuple[float, str]]:
    """The lines of an LRC text. One line can have more than one time."""
    out = []
    for row in synced.splitlines():
        stamps = list(_STAMP.finditer(row))
        if stamps:
            text = " ".join(_WORD_STAMP.sub(" ", row[stamps[-1].end():]).split())
            out += [(int(m[1]) * 60 + float(m[2]), text if any(c.isalnum() for c in text) else "") for m in stamps]
    return sorted(out, key=lambda x: x[0])


def _words(lyricsfile: str) -> list[tuple[float, str, list[float]]]:
    """[(start, line, the time of each word after the start)] of a Lyricsfile (YAML), with an empty line where the singer stops. []: not usable."""
    import yaml

    out = []
    try:
        for line in yaml.safe_load(lyricsfile).get("lines") or []:
            letters = [w["start_ms"] / 1000 for w in line.get("words") or [] for _ in "".join(w["text"].split())]
            words = line["text"].split()
            # a piece of the file can be a part of a word: the time of its first letter counts
            times = [letters[k] for k in np.cumsum([0, *map(len, words)])[:-1]] if words and len(letters) == sum(map(len, words)) else []
            if times and all(b >= a for a, b in pairwise(times)):
                out += [(times[0], " ".join(words), [round(t - times[0], 3) for t in times]), (max(times[-1], line.get("end_ms", 0) / 1000), "", [])]
    except (yaml.YAMLError, AttributeError, KeyError, TypeError) as e:
        log.info("a Lyricsfile that is not usable: %s", type(e).__name__)
        return []
    return out


# ---- when each word is sung ----------------------------------------------------------------------------------------------

def timed(found: dict, notes, seconds: float) -> list[dict]:
    """[{"words": [text], "times": [s], "end": s}] for each line, in the time of the recording. notes: the ones of the singer (start, end, ...)."""
    x = np.asarray(notes, np.float64).reshape(-1, 4)
    x = x[np.argsort(x[:, 0], kind="stable")] if len(x) else x
    lines = [(float(t), str(text)) for t, text in found["lines"]]
    starts = np.array([t for t, text in lines if text])
    shift = _shift(starts, x[:, 0], SAME if abs(found.get("length", 0) - seconds) <= SAME else FAR)
    out = []
    for i, (start, text) in enumerate(lines):
        if not text:
            continue
        words, start = text.split(), start + shift
        following = lines[i + 1][0] + shift if i + 1 < len(lines) else start + 5
        sung = x[(x[:, 0] >= start - 0.15) & (x[:, 0] < following - 0.12)]
        known = found["words"].get(fold(text))
        weight = [syllables(w) for w in words]
        end = min(following, float(sung[:, 1].max())) if len(sung) else min(following, start + 0.35 * (sum(weight) + 1))
        if known and len(known) == len(words):
            times = start + np.asarray(known)
        elif len(sung) > 1:
            times = _on_notes(weight, _onsets(sung[:, 0]), end)
        else:
            times = start + np.concatenate([[0], np.cumsum(weight)[:-1]]) / sum(weight) * max(0.2, end - start)
        out.append({"words": words, "times": [float(t) for t in times], "end": max(end, float(times[-1]) + 0.2)})
    return out


def syllables(word: str) -> int:
    plain = fold(word)
    n = len(_VOWELS.findall(plain))
    return max(1, n - bool(n > 1 and re.search(r"[^aeiouyl]es?$|[^aeiouytd]ed$", plain)))


def _shift(starts: np.ndarray, onsets: np.ndarray, most: float) -> float:
    """How much later the recording is than the lyrics: where the most lines start with a note. 0 when that is not clearly better than the times
    of the lyrics."""
    if len(starts) < 4 or len(onsets) < 20:
        return 0.0
    moves = np.arange(-most, most + 0.01, 0.05)
    at = np.searchsorted(onsets, starts[None] + moves[:, None])
    near = np.minimum(np.abs(onsets[np.clip(at, 0, len(onsets) - 1)] - starts - moves[:, None]),
                      np.abs(onsets[np.clip(at - 1, 0, len(onsets) - 1)] - starts - moves[:, None]))
    quiet = onsets[np.clip(at, 0, len(onsets) - 1)] - onsets[np.clip(at - 1, 0, len(onsets) - 1)]      # a line starts after a breath
    score = (np.exp(-(near / 0.12) ** 2) * np.clip(quiet, 0.1, 1.5)).mean(1)
    best = int(np.argmax(score))
    return float(moves[best]) if score[best] > 1.4 * max(np.median(score), score[np.abs(moves) < 0.12].max()) else 0.0


def _onsets(times: np.ndarray, gap: float = 0.09) -> np.ndarray:
    out = [times[0]]
    out += [b for a, b in pairwise(times) if b - a > gap]
    return np.asarray(out)


def _on_notes(weight: list[int], onsets: np.ndarray, end: float) -> np.ndarray:
    """The start of each word on the notes of the line: a word takes as many notes and as much time as it has syllables, as far as the notes let
    it (dynamic programming)."""
    n, m = len(weight), len(onsets)
    if m < n:                                       # fewer notes than words: along the line
        done = np.concatenate([[0], np.cumsum(weight)[:-1]]) / sum(weight)
        return np.interp(done * m, np.arange(m + 1), np.append(onsets, max(end, onsets[-1] + 0.1)))
    t = np.append(onsets, max(end, onsets[-1] + 0.1))
    beat = (t[-1] - t[0]) / (sum(weight) + 1)
    cost, back = np.full((n + 1, m + 1), np.inf), np.zeros((n + 1, m + 1), int)
    cost[0, 0] = 0.0
    for i, w in enumerate(weight):
        last = i == n - 1
        for j in np.flatnonzero(np.isfinite(cost[i, :m])):
            to = np.array([m]) if last else np.arange(j + 1, m)
            if not len(to):
                continue
            new = np.log((t[to] - t[j] + 0.15) / (w * beat + 0.15)) ** 2 + np.log((to - j) / w) ** 2
            new = cost[i, j] + new * (0.3 if last else 1.0)       # the last word can be long
            better = new < cost[i + 1, to]
            cost[i + 1, to[better]], back[i + 1, to[better]] = new[better], j
    out, j = [], m
    for i in range(n, 0, -1):
        j = back[i, j]
        out.append(t[j])
    return np.asarray(out[::-1])


# ---- the chords above the words ------------------------------------------------------------------------------------------

def sheet(raw: dict, choice: dict, found: dict) -> dict:
    """{"title", "artist", "key", "time", "tempo", "parts": [{"name": "Verse 1", "lines": [{"cells": [[chord, text]]} or {"bars": [[chord]]}]}]}.
    raw, choice: the song and the choices of the keyboard style page (yamaha.py): its key and first beat count here too."""
    from . import yamaha

    c = yamaha.check(raw, choice)
    at, chords = yamaha.lines_of(raw, c["beat"]), yamaha.beat_chords(raw, c["shift"])
    beats = np.asarray(raw["beats"], np.float64)
    singer = [n for t in raw["tracks"] if t["stem"] == "vocals" for n in t["notes"]]
    rows = timed(found, singer, raw["seconds"])
    edges = [(float(beats[at[min(a, len(at) - 1)]]), float(beats[at[min(b, len(at) - 1)]])) for a, b, *_ in raw["phrases"]]
    parts = [{"name": name, "lines": []} for name in _part_names(raw)]

    # each line of the song goes into the part where it has its middle
    home = [min(range(len(edges)), key=lambda k, m=(r["times"][0] + r["end"]) / 2: max(edges[k][0] - m, m - edges[k][1], 0.0)) for r in rows]
    free = np.ones(len(at) - 1, bool)               # the bars with no words
    for r in rows:
        for b, (x, y) in enumerate(pairwise(at)):
            inside = min(r["end"], beats[y]) - max(r["times"][0], beats[x])
            free[b] &= inside < 0.3 * (beats[y] - beats[x])
    for k, (a, b, *_) in enumerate(raw["phrases"]):
        blocks = [(r["times"][0], _cells(r, _until(rows, i, beats, at, free), beats, chords)) for i, r in enumerate(rows) if home[i] == k]
        empty = [n for n in range(a, min(b, len(at) - 1)) if free[n]]
        for run in np.split(np.array(empty, int), np.flatnonzero(np.diff(empty) != 1) + 1) if empty else ():
            blocks += [(float(beats[at[row[0]]]), {"bars": [_changes(chords[at[n]:at[n + 1]]) for n in row]})
                       for row in (run[i:i + BARS] for i in range(0, len(run), BARS))]
        parts[k]["lines"] = [line for _, line in sorted(blocks, key=lambda x: x[0])]
    key = next(k["name"] for k in yamaha.keys(raw) if k["shift"] == c["shift"])
    return {"title": raw["title"], "artist": raw["artist"], "key": key, "time": yamaha.time_of(raw), "tempo": round(raw["tempo"]),
            "parts": [p for p in parts if p["lines"]]}


def _part_names(raw: dict) -> list[str]:
    """ "Verse 1", "Chorus 1", "Verse 2": the name of each part of the song. A song that was not separated has letters only."""
    roles = raw.get("roles") or {}
    names = []
    for _, _, letter, role, *_ in raw["phrases"]:
        what = letter if letter in ("intro", "ending") else "lift" if role == "verse" and roles.get("Main " + letter) == "lift" else role
        names.append(NAMES[what] if what in ("intro", "ending") or (roles and what in NAMES) else "Part " + letter)
    return [f"{name} {names[:i + 1].count(name)}" if names.count(name) > 1 else name for i, name in enumerate(names)]


def _changes(names: list[str]) -> list[str]:
    return [x for i, x in enumerate(names) if x and (i == 0 or x != names[i - 1])]


def _until(rows: list[dict], i: int, beats: np.ndarray, at: list[int], free: np.ndarray) -> float:
    """The chords of a line go on until the next line, or the next bar with no words."""
    bars = [float(beats[at[b]]) for b in np.flatnonzero(free) if beats[at[b]] > rows[i]["times"][-1]]
    return min([*bars[:1], *([rows[i + 1]["times"][0]] if i + 1 < len(rows) else [rows[i]["end"]])])


def _cells(row: dict, until: float, beats: np.ndarray, chords: list[str]) -> dict:
    """One line as pieces: [[chord, the text under it]]. A chord is over the word that starts nearest to it."""
    times, words = np.asarray(row["times"]), row["words"]
    first = max(0, int(np.searchsorted(beats, times[0] + 1e-6)) - 1)
    beat = float(np.median(np.diff(beats)))
    now = chords[first] if first < len(chords) else ""
    marks = [(float(times[0]), now)] if now else []
    for b in range(first + 1, min(len(beats), len(chords))):
        if beats[b] >= until - 0.3 * beat:
            break
        if chords[b] and chords[b] != (marks[-1][1] if marks else ""):
            marks.append((float(beats[b]), chords[b]))
    if len(marks) > 1 and marks[1][0] - marks[0][0] < 1.25 * beat:      # the words start just before the bar line: its chord is the first one
        marks = marks[1:]
    over: dict[int, list[str]] = {}
    for t, name in marks:
        k = int(np.argmin(np.abs(times - t)))
        if k == len(times) - 1 and t - times[k] > max(0.75 * beat, 0.6 * (row["end"] - times[k])):
            k = len(words)                          # after the last word
        over.setdefault(max([k, *over]), []).append(name)
    cells = [["", ""]] if 0 not in over else []
    for k, word in enumerate([*words, ""]):
        if k in over:
            cells.append([" ".join(over[k]), ""])
        if word:
            cells[-1][1] += word + " "
    return {"cells": [[name, text.rstrip() if i == len(cells) - 1 else text] for i, (name, text) in enumerate(cells)]}


# ---- as a text file ------------------------------------------------------------------------------------------------------

def text(page: dict, width: int = WIDTH, plain: bool = False) -> str:
    """The sheet as text with letters of one width: a line of chords over each line of words, at most `width` characters. plain: only the letters
    that each keyboard can show."""
    out = [" - ".join(x for x in (page["title"], page["artist"]) if x), f"{page['key']}, {page['time']}, tempo {page['tempo']}"]
    for part in page["parts"]:
        out += ["", f"[{part['name']}]"]
        for line in part["lines"]:
            if "bars" in line:
                out.append("| " + " | ".join(" ".join(bar) or "N.C." for bar in line["bars"]) + " |")
            else:
                out += _two_lines(line["cells"], width)
    body = "\r\n".join(row.rstrip() for row in out) + "\r\n"
    return _plain(body) if plain else body


def _two_lines(cells: list, width: int) -> list[str]:
    """The chords, and the words under them. A line that is too long goes on under itself."""
    out, over, under = [], "", ""

    def end():
        nonlocal over, under
        out.extend(x for x in (over, under) if x.strip())
        over = under = ""

    for name, words in cells:
        pieces = words.split() or [""]
        for i, word in enumerate(pieces):
            chord = name if i == 0 else ""
            start = max(len(under), len(over) + 1 if chord and over else 0)
            if under.strip() and start + max(len(word), len(chord)) > width:
                end()
                start = 0
            if chord:
                over = over.ljust(start) + chord
            under = under.ljust(start) + word + " "
    end()
    return out


def _plain(body: str) -> str:
    """Without accents and typographic signs: the display of a keyboard shows them wrong when its language is another one."""
    return unicodedata.normalize("NFKD", body.translate(_LETTERS)).encode("ascii", "ignore").decode()
