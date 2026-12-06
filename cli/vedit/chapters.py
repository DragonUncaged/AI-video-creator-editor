"""YouTube chapter lists: parse and check against YouTube's rules."""
from __future__ import annotations

import re

from .project import VeditError

LINE = re.compile(r"^\s*(?:(\d+):)?(\d{1,2}):(\d{2})\s+[-–:]?\s*(.+?)\s*$")


def parse(text: str) -> list[tuple[float, str]]:
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        m = LINE.match(line)
        if not m:
            raise VeditError(f"line {n}: expected 'MM:SS Title' or 'H:MM:SS Title', got {line!r}")
        h, mm, ss, title = m.groups()
        out.append((int(h or 0) * 3600 + int(mm) * 60 + int(ss), title))
    return out


def check(chapters: list[tuple[float, str]], duration: float | None) -> list[str]:
    """YouTube shows chapters only when the first starts at 0:00, there are three or more,
    and each lasts at least 10 seconds."""
    problems = []
    if len(chapters) < 3:
        problems.append(f"need at least 3 chapters, found {len(chapters)}")
    if chapters and chapters[0][0] != 0:
        problems.append("the first chapter must start at 0:00")
    ends = [t for t, _ in chapters[1:]] + ([duration] if duration else [])
    for (t, title), end in zip(chapters, ends):
        if end is not None and end - t < 10:
            problems.append(f"'{title}' at {int(t // 60)}:{int(t % 60):02d} lasts {end - t:.0f}s (minimum 10s)")
    for (a, ta), (b, tb) in zip(chapters, chapters[1:]):
        if b <= a:
            problems.append(f"'{tb}' does not come after '{ta}'")
    if duration and chapters and chapters[-1][0] >= duration:
        problems.append(f"'{chapters[-1][1]}' starts after the video ends")
    return problems


def fmt(t: float) -> str:
    t = int(t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
