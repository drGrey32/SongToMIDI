"""Make src/songtomidi/keyboards.json.gz: every sound of each keyboard, with its numbers.

    python tools/keyboard_lists.py <folder>

The folder has Yamaha's own lists: the text files "Voice List for MIDI Song to Style" (Yamaha PSR-SX720.txt and others), and the PDF
data lists of the smaller keyboards as text (`pdftotext -raw`), named "<keyboard> + <keyboard>.raw". Yamaha's download page of each
keyboard has them. The result has only facts: names and MIDI numbers.
"""
from __future__ import annotations

import gzip
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# A style cannot use Organ Flutes (reference manual of the PSR-SX720, Style Creator). MegaVoices are for special velocities only: a
# normal note can be a noise. S.Art2 needs a player.
NOT_FOR_STYLES = re.compile(r"mega|organ ?flutes|s\.art2|s\.art!2", re.I)
KITS = re.compile(r"drums|sfx", re.I)


def quality(label: str) -> int:
    """1: Super Articulation, which can add a slide or a noise by itself. 2: a rich sound with no such surprise. 0: the rest."""
    return 1 if re.search(r"s\.art", label, re.I) else 2 if re.match(r"(live|cool|sweet|revo)", label, re.I) else 0


def of_text(path: Path) -> list[tuple[str, list]]:
    """[(group, [[name, MSB, LSB, program 1 to 128, quality]])] of a list for MIDI Song to Style."""
    out: dict[str, list] = {}
    group = ""
    for line in path.read_text(encoding="latin-1").splitlines():
        if m := re.match(r"\[g(\d)\](.*)", line):
            level, name = int(m[1]), " ".join(m[2].replace("&", " & ").split())
            group = name if level == 1 else group.split(": ")[0] + ": " + name
        elif m := re.match(r"\[p\d,(\d+),(\d+),(\d+)\](\S+) (.*)", line):
            program, msb, lsb = (int(m[k]) for k in (1, 2, 3))
            if not NOT_FOR_STYLES.search(m[4]) and not group.startswith("MegaVoice"):
                kit = KITS.search(m[4]) or msb in (120, 126, 127)
                out.setdefault("Drum kits" if kit else group, []).append(
                    [m[5].strip(), msb, lsb, program + 1, quality(m[4])])
    return list(out.items())


def of_data_list(path: Path) -> dict[str, list[tuple[str, list]]]:
    """{keyboard: the same} from the voice list of a PDF: "001 0 115 1 Live! Concert Grand Piano". One file can have a list for each of
    its keyboards, under the name of the keyboard, or one list for all of them."""
    names = path.stem.split(" + ")
    lists: dict[str, dict[str, list]] = {"": {}}
    here, group, last, heading = "", "", 0, False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() in names:
            here = line.strip()
            continue
        if m := re.match(r"(?:\*+ ?)?(\d{1,3}) (\d{1,3}) (\d{1,3}) (\d{1,3}) (\D.*)", line):
            number, msb, lsb, program = (int(m[k]) for k in (1, 2, 3, 4))
            if number == 1 and heading:
                last, lists[here] = 0, {}                        # the start of a list
            if last < number <= last + 60 and 1 <= program <= 128 and msb in (0, 8, 64, 104, 126, 127):
                last = number
                name = re.sub(r"\s*\*+$", "", m[5].strip())
                if not NOT_FOR_STYLES.search(name) and here in lists:
                    lists[here].setdefault("Drum kits" if msb in (126, 127) else group, []).append([name, msb, lsb, program, quality(name)])
        elif m := re.match(r"(?:\*+ ?)?(\d{1,3}) (\D.*)", line):
            last = int(m[1]) if last < int(m[1]) <= last + 60 else last           # two sounds together: no number of its own
        elif (m := re.match(r"([A-Z][A-Z &.]{3,}(?:XGlite)?) ?(?:/.*)?$", line)) and not re.match(r"NOTE|NOTICE|CAUTION|WARN", line):
            group = m[1].strip().title().replace("Xglite", "XGlite").replace("Xg ", "XG ").replace("Arpeggio & ", "").replace("Arp. & ", "")
            heading = True
    lists = {k: list(v.items()) for k, v in lists.items() if sum(map(len, v.values())) > 100}
    return {name: lists.get(name) or lists[""] for name in names}


def main(folder: Path):
    lists: dict[str, list] = {}
    for f in sorted(folder.glob("Yamaha *.txt")):
        lists[f.stem.removeprefix("Yamaha ")] = of_text(f)
    for f in sorted(folder.glob("*.raw")):
        lists |= of_data_list(f)
    for name, groups in sorted(lists.items()):
        seen: set[tuple] = set()                                 # one sound can be in two groups: the first one counts
        for _, rows in groups:
            rows[:] = [v for v in rows if not (tuple(v[1:4]) in seen or seen.add(tuple(v[1:4])))]
        groups[:] = [(g, rows) for g, rows in groups if rows]
        sounds = seen
        print(f"{name}: {len(sounds)} sounds,", ", ".join(f"{g} {len(rows)}" for g, rows in groups))
    data = json.dumps(lists, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    target = ROOT / "src" / "songtomidi" / "keyboards.json.gz"
    target.write_bytes(gzip.compress(data, 9, mtime=0))
    print(f"{target.name}: {len(data) / 1e6:.1f} MB, {target.stat().st_size / 1e3:.0f} kB packed")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(Path(sys.argv[1]))
