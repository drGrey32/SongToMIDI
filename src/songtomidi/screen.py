"""Drawing the run: the step rail, a picture of the step running now, what just happened and what comes next.

Everything is drawn from a RunState snapshot several times a second. Text is large-contrast and in plain words; every
picture is made from real data (the song's loudness, each instrument's loudness, the notes found), never decoration.
"""
from __future__ import annotations

import time

import numpy as np
from rich.console import Group
from rich.panel import Panel
from rich.progress_bar import ProgressBar
from rich.table import Table
from rich.text import Text

from .merge import stem_title
from .notes import STAGE_ICONS, STAGES
from .search import clock
from .state import RunState, Status, Step

STEM_STYLE = {"vocals": "magenta", "drums": "red1", "bass": "dodger_blue1", "guitar": "gold1", "piano": "cyan",
              "other": "spring_green2", "song": "bright_white"}
STEM_ICON = {"vocals": "🎤", "drums": "🥁", "bass": "🔉", "guitar": "🎸", "piano": "🎹", "other": "✨", "song": "🎵"}
BLOCKS = " ▁▂▃▄▅▆▇█"
SPIN = "◐◓◑◒"
ACCENT = "bold bright_cyan"
DIM = "grey50"
TEXT = "grey85"


def style_of(stem: str) -> str:
    return STEM_STYLE.get(stem, "bright_white")


def icon_of(stem: str) -> str:
    return STEM_ICON.get(stem, "🎵")


def spinner() -> str:
    return SPIN[int(time.monotonic() * 6) % len(SPIN)]


def about(seconds: float | None) -> str:
    if seconds is None:
        return ""
    s = max(1, int(round(seconds)))
    if s < 60:
        return f"about {s} s"
    if s < 3600:
        m = round(s / 60)
        return f"about {m} min"
    return f"about {s // 3600} h {round(s % 3600 / 60)} min"


def took(seconds: float) -> str:
    s = int(round(seconds))
    if s < 60:
        return f"{s} s"
    return f"{s // 60} min {s % 60:02d} s"


# ---- little pictures -----------------------------------------------------------------------------------------------

def fit(values: np.ndarray | None, width: int) -> np.ndarray:
    """Resample a 0..1 series to `width` columns (keeping peaks, so short loud moments still show)."""
    if values is None or len(values) == 0 or width <= 0:
        return np.zeros(max(width, 0), np.float32)
    v = np.asarray(values, np.float32)
    edges = np.linspace(0, len(v), width + 1)
    out = np.empty(width, np.float32)
    for i in range(width):
        a, b = int(edges[i]), max(int(edges[i + 1]), int(edges[i]) + 1)
        out[i] = v[a:b].max()
    return np.clip(out, 0, 1)


def bars(values: np.ndarray | None, width: int, rows: int = 1, style: str = "white", upto: float | None = None,
         rest_style: str = "grey30", floor: bool = True) -> Text:
    """A bar chart made of block characters, `rows` lines tall. Columns past `upto` (0..1) are drawn in rest_style."""
    v = fit(values, width)
    lines = []
    cut = width if upto is None else int(round(upto * width))
    for r in range(rows):
        t = Text()
        for i, x in enumerate(v):
            level = x * rows * 8 - (rows - 1 - r) * 8
            idx = int(max(0, min(8, round(level))))
            if idx == 0 and floor and r == rows - 1:
                ch = "▁" if x > 0.01 else "·"
            else:
                ch = BLOCKS[idx]
            t.append(ch, style=style if i < cut else rest_style)
        lines.append(t)
    return Text("\n").join(lines)


def stretch(values: np.ndarray | None) -> np.ndarray | None:
    """More contrast for a loud, evenly mastered song: its quietest tenth maps near the bottom, its peaks to the top.
    Silence stays empty."""
    if values is None or len(values) == 0:
        return values
    v = np.asarray(values, np.float32)
    sound = v[v > 0.01]
    if len(sound) < 4:
        return v
    lo, hi = float(np.percentile(sound, 10)), float(np.percentile(sound, 99))
    if hi - lo < 1e-6:
        return v
    out = 0.15 + 0.85 * np.clip((v - lo) / (hi - lo), 0, 1)
    return np.where(v > 0.01, out, 0.0)


def meter(fraction: float, cells: int = 5) -> Text:
    n = int(round(max(0.0, min(1.0, fraction)) * cells))
    return Text("■" * n, style="bright_white") + Text("□" * (cells - n), style=DIM)


def presence_word(p: float | None) -> str:
    if p is None:
        return ""
    if p >= 0.35:
        return "lots"
    if p >= 0.15:
        return "some"
    if p >= 0.03:
        return "a little"
    return "almost none"


def progress_row(frac: float, width: int, right: str = "", style: str = "bright_cyan") -> Table:
    g = Table.grid(padding=(0, 1))
    g.add_column(width=width)
    g.add_column(justify="right", style="bold")
    g.add_column(style=TEXT)
    g.add_row(ProgressBar(total=1.0, completed=frac, width=width, complete_style=style, finished_style="green"),
              f"{int(frac * 100):>3}%", right)
    return g


def flow(labels: list[str], current: int, done_all: bool = False) -> Text:
    """'☁ YouTube ─▶ ⬇ best audio ─▶ 💿 MP3' with finished parts green, the current one highlighted, later ones dim."""
    t = Text()
    for i, lab in enumerate(labels):
        if i:
            t.append(" ─▶ ", style="green" if i <= current else DIM)
        if done_all or i < current:
            t.append("✓ " + lab, style="green")
        elif i == current:
            t.append(f"{spinner()} {lab}", style="bold black on bright_cyan")
        else:
            t.append(lab, style=DIM)
    return t


# ---- the parts of the screen ---------------------------------------------------------------------------------------

def header(state: RunState) -> Text:
    t = Text()
    t.append(" ♪ SongToMIDI ", style="bold black on bright_cyan")
    t.append("  " + state.song_label, style="bold bright_white")
    t.append(f"   ⏱ {took(time.monotonic() - state.started)}", style=DIM)
    return t


def rail(state: RunState) -> Text:
    t = Text(" ")
    for i, s in enumerate(state.steps):
        if i:
            prev_done = state.steps[i - 1].status in (Status.DONE, Status.SKIPPED)
            t.append(" ━━ ", style="green" if prev_done else "grey35")
        if s.status == Status.DONE:
            t.append(f"✔ {s.title}", style="bold green")
        elif s.status == Status.SKIPPED:
            t.append(f"– {s.title}", style="grey58 strike")
        elif s.status == Status.ACTIVE:
            t.append(f"{spinner()} {s.title}", style="bold black on bright_cyan")
        elif s.status == Status.FAILED:
            t.append(f"✖ {s.title}", style="bold white on red3")
        else:
            t.append(f"○ {s.title}", style="grey50")
    return t


def overall(state: RunState, width: int) -> Table:
    total = sum((s.estimate or 1) for s in state.steps if s.status != Status.SKIPPED)
    done = sum((s.estimate or 1) * s.fraction() for s in state.steps if s.status != Status.SKIPPED)
    frac = done / total if total else 0
    left = 0.0
    for s in state.steps:
        if s.status == Status.ACTIVE:
            left += s.remaining() or 0
        elif s.status == Status.WAITING:
            left += s.estimate or 0
    return progress_row(frac, width, f"all steps · {about(left)} left" if left else "all steps", style="green")


def _now_download(state: RunState, s: Step, width: int) -> list:
    out = []
    labels = ["☁  YouTube Music", "⬇  best audio", "💿 MP3 320 kbps", "🔊 ready to separate"]
    out.append(flow(labels, s.sub + 1 if s.sub else (1 if s.progress is not None else 0)))
    out.append(Text(""))
    out.append(progress_row(s.fraction(), min(50, width - 30), s.detail))
    if state.song_envelope is not None:
        out += [Text(""), Text("Your song:", style=TEXT), bars(stretch(state.song_envelope), width, 2, "bright_white")]
    return out


def _lane_label(key: str) -> Text:
    return Text(f"{icon_of(key)} {stem_title(key):<7}", style=f"bold {style_of(key)}")


def _now_split(state: RunState, s: Step, width: int) -> list:
    out = []
    frac = s.fraction() if s.progress is not None else 0.0
    lane_w = max(20, width - 26)
    if state.song_envelope is not None:
        marker = Text(" " * 11 + " " * int(round(frac * (lane_w - 1))) + "▼", style="bold bright_cyan")
        song = Table.grid(padding=(0, 1))
        song.add_column(width=10)
        song.add_column()
        song.add_row(Text("🎵 Song", style="bold bright_white"), bars(stretch(state.song_envelope), lane_w, 2, "bright_white", upto=frac,
                                                                   rest_style="grey35"))
        out += [marker, song, Text(" " * 11 + "│ the AI separates this into ↓", style=DIM)]
    lanes = Table.grid(padding=(0, 1))
    lanes.add_column(width=10)
    lanes.add_column(width=lane_w)
    lanes.add_column()
    for k in state.stem_order:
        st = state.stems[k]
        if st.envelope is not None:
            right = Text.assemble(meter(st.presence or 0), " ", (presence_word(st.presence), TEXT))
            lanes.add_row(_lane_label(k), bars(st.envelope, lane_w, 1, style_of(k)), right)
        else:
            filled = int(round(frac * lane_w))
            lane = Text("━" * filled, style=style_of(k)) + Text("╌" * (lane_w - filled), style="grey30")
            lanes.add_row(_lane_label(k), lane, Text("separating…" if frac else "waiting", style=DIM))
    out += [lanes, Text("")]
    out.append(Text(f"{spinner()} {s.phase}", style="bold bright_white"))
    remaining = s.remaining()
    out.append(progress_row(s.fraction(), min(50, width - 30),
                            " · ".join(p for p in (s.detail, f"{about(remaining)} left" if remaining else "") if p)))
    return out


def _now_notes(state: RunState, s: Step, width: int) -> list:
    out = []
    g = Table.grid(padding=(0, 1))
    g.add_column(width=10)
    g.add_column(width=12)
    g.add_column()
    roll_w = max(16, width - 62)
    for k in state.stem_order:
        st = state.stems[k]
        if st.skipped_reason:
            g.add_row(_lane_label(k), Text("– skipped", style=DIM), Text(st.skipped_reason, style=DIM))
            continue
        if st.status == Status.DONE:
            dens = np.max([d for _, _, d in st.tracks], axis=0) if st.tracks else None
            row = Text.assemble(bars(dens, roll_w, 1, style_of(k)), "  ",
                                (" + ".join(f"{name}" for name, _, _ in st.tracks)[:40], DIM))
            g.add_row(_lane_label(k), Text(f"✓ {st.notes:,} notes", style="bold green"), row)
        elif st.status == Status.ACTIVE:
            cells = 8
            filled = int(round(st.fraction() * cells))
            pips = Text("▰" * filled, style=style_of(k)) + Text("▱" * (cells - filled) + "  ", style="grey35")
            if width >= 90:          # the four stage icons, lit up to the current one (only when there is room)
                for i, icon in enumerate(STAGE_ICONS):
                    pips.append(icon + " ", style="" if i <= st.stage else "grey30")
                pips.append(" ")
            idx = max(0, min(len(STAGES) - 1, st.stage))
            pips.append(f"{spinner()} {STAGES[idx]}", style="bold black on bright_cyan")
            g.add_row(_lane_label(k), Text(f"{took(time.monotonic() - (st.started or time.monotonic()))}", style="bold"),
                      pips)
        else:
            g.add_row(_lane_label(k), Text("○ waiting", style=DIM), Text(""))
    out += [g, Text("")]
    legend = Text("Each track goes through: ", style=DIM)
    for i, (icon, name) in enumerate(zip(STAGE_ICONS, STAGES)):
        legend.append(f"{icon} {name.lower()}" + ("  →  " if i < len(STAGES) - 1 else ""), style=DIM)
    out.append(legend)
    remaining = s.remaining()
    out.append(progress_row(s.fraction(), min(50, width - 30),
                            " · ".join(p for p in (s.phase, f"{about(remaining)} left" if remaining else "") if p)))
    return out


def _now_combine(state: RunState, s: Step, width: int) -> list:
    out = []
    for line in state.merge_lines:
        if line.kept:
            out.append(Text.assemble(("  ✓ ", "bold green"), (f"{line.name:<34}", f"bold {style_of(line.stem)}"),
                                     (f"{line.notes:>6,} notes", TEXT)))
        elif line.into:
            out.append(Text.assemble(("  ↪ ", "bold yellow"), (f"{line.name:<34}", "yellow"),
                                     (f"{line.notes:>6,} notes", DIM), (f"  {line.reason}", "grey58")))
        elif line.notes:
            out.append(Text.assemble(("  ✗ ", "bold red3"), (f"{line.name:<34}", "grey58 strike"),
                                     (f"{line.notes:>6,} notes", DIM), (f"  {line.reason}", "grey58")))
    if state.merge_lines:
        out.append(Text("     ↓\n  🎼 one MIDI file", style="bold bright_white"))
    else:
        out.append(Text(f"{spinner()} {s.phase}", style="bold bright_white"))
    return out


def now_panel(state: RunState, width: int) -> Panel:
    s = state.active()
    if s is None:
        body: list = [Text("Starting…", style=TEXT)]
        title = "Now"
    else:
        n = state.steps.index(s) + 1
        title = f"[bold]Now · step {n} of {len(state.steps)}: {s.doing}[/]"
        body = [Text(s.explain, style="italic grey70"), Text("")]
        inner = width - 4
        if s.key == "download":
            body += _now_download(state, s, inner)
        elif s.key == "split":
            body += _now_split(state, s, inner)
        elif s.key == "notes":
            body += _now_notes(state, s, inner)
        elif s.key == "combine":
            body += _now_combine(state, s, inner)
        else:
            body += [Text(f"{spinner()} {s.phase}", style="bold bright_white")]
    return Panel(Group(*body), title=title, title_align="left", border_style="bright_cyan", padding=(0, 1))


def history_panel(state: RunState) -> Panel:
    lines = []
    for title, what, secs in state.history[-3:]:
        t = Text()
        t.append("✓ ", style="bold green")
        t.append(f"{title}: ", style="bold")
        t.append(what, style=TEXT)
        if secs >= 1:
            t.append(f"  ({took(secs)})", style=DIM)
        lines.append(t)
    return Panel(Group(*lines) if lines else Text("Nothing yet", style=DIM), title="[bold]Just happened[/]",
                 title_align="left", border_style="green", padding=(0, 1))


def next_panel(state: RunState) -> Panel:
    s = state.upcoming()
    if s is None:
        body = Text("Nothing: this is the last step.", style=TEXT)
    else:
        body = Text()
        body.append(f"{s.doing}\n", style="bold bright_white")
        body.append(s.explain, style=TEXT)
        if s.estimate:
            body.append(f"\n{about(s.estimate)}", style=DIM)
    return Panel(body, title="[bold]Coming up next[/]", title_align="left", border_style="grey50", padding=(0, 1))


def render(state: RunState, width: int):
    width = max(70, min(width, 130))
    bottom = Table.grid(expand=True, padding=(0, 1))
    bottom.add_column(ratio=1)
    bottom.add_column(ratio=1)
    bottom.add_row(history_panel(state), next_panel(state))
    return Group(header(state), Text(""), rail(state), overall(state, min(50, width - 30)), now_panel(state, width),
                 bottom, Text(" Press Ctrl+C to cancel.", style=DIM))


# ---- after the run --------------------------------------------------------------------------------------------------

def ruler(seconds: float, width: int) -> Text:
    """'0:00      0:44      1:29      2:13     2:57', exactly `width` characters wide."""
    cells = [" "] * width
    count = max(2, min(5, width // 10 + 1))          # labels that fit with room between them
    for i in range(count):
        label = clock(seconds * i / (count - 1))
        at = round(i / (count - 1) * (width - len(label)))
        cells[at:at + len(label)] = list(label)
    return Text("".join(cells[:width]), style=DIM)


def arrangement(state: RunState, width: int) -> Table:
    """One row per track across the whole song, like a recording program's arrangement view."""
    roll_w = max(20, width - 44)
    g = Table.grid(padding=(0, 1))
    g.add_column(width=30, no_wrap=True)
    g.add_column(width=roll_w)
    g.add_column(justify="right")
    g.add_row(Text(""), ruler(state.song_seconds or 0, roll_w), Text(""))
    for name, notes, dens, stem in state.final_tracks:
        g.add_row(Text(f"{icon_of(stem)} {name}", style=f"bold {style_of(stem)}"), bars(dens, roll_w, 1, style_of(stem)),
                  Text(f"{notes:,} notes", style=TEXT))
    return g


def final_panel(state: RunState, width: int) -> Panel:
    body = []
    t = Text()
    t.append("Your MIDI file is ready:\n", style="bold bright_white")
    t.append(f"  {state.output_path}\n", style="bold bright_cyan")
    for extra in state.extras:
        t.append(f"  {extra}\n", style="bright_cyan")
    body.append(t)
    body.append(Text(f"{len(state.final_tracks)} tracks · {sum(n for _, n, _, _ in state.final_tracks):,} notes · "
                     f"{clock(state.song_seconds)} long · finished in {took(time.monotonic() - state.started)}",
                     style=TEXT))
    body.append(Text(""))
    body.append(arrangement(state, width - 4))
    body.append(Text(""))
    recap = Text("What happened:\n", style="bold")
    for i, s in enumerate(state.steps, 1):
        mark, style = ("✓", "green") if s.status == Status.DONE else ("–", DIM)
        recap.append(f"  {mark} {i}. {s.title}: ", style=f"bold {style}")
        recap.append(s.summary + (f"  ({took(s.elapsed)})" if s.elapsed >= 1 else "") + "\n", style=TEXT)
    body.append(recap)
    body.append(Text("Tip: the notes follow the recording's own timing (not snapped to a beat), so the file plays back "
                     "exactly like the song. To make sheet music, quantize it in your music program.", style="italic grey62"))
    return Panel(Group(*body), title="[bold] ✔ Done [/]", title_align="left", border_style="green", padding=(0, 1))


def error_panel(state: RunState, log_path: str) -> Panel:
    t = Text()
    t.append(f"{state.error}\n\n", style="bold bright_white")
    if state.error_hint:
        t.append(state.error_hint + "\n\n", style=TEXT)
    done = [s for s in state.steps if s.status == Status.DONE]
    if done:
        t.append("Finished before it stopped: " + ", ".join(s.title for s in done) + "\n", style=DIM)
    t.append(f"Details for troubleshooting: {log_path}", style=DIM)
    return Panel(t, title="[bold] ✖ Not finished [/]", title_align="left", border_style="red3", padding=(0, 1))
