"""Where things live: the repo, the current video folder, its EDL and review files."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path


class VeditError(Exception):
    """An error the user can act on. The CLI prints the message without a traceback."""


def repo_root() -> Path:
    env = os.environ.get("VEDIT_HOME")
    if env:
        return Path(env).expanduser().resolve()
    here = Path.cwd().resolve()
    for p in (here, *here.parents):
        if (p / "videos").is_dir() and ((p / "AGENTS.md").is_file() or (p / "CLAUDE.md").is_file()):
            return p
    return Path(__file__).resolve().parents[2]


def videos_dir() -> Path:
    d = repo_root() / "videos"
    d.mkdir(exist_ok=True)
    return d


def write_json(path: Path, data) -> None:
    """Write JSON atomically, so a reader (render --watch, the review server) never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    os.chmod(tmp, 0o644)  # mkstemp creates 0600
    os.replace(tmp, path)


def read_json(path: Path):
    with open(path) as f:
        return json.load(f)


@dataclass(frozen=True)
class Video:
    dir: Path

    @property
    def slug(self) -> str:
        return self.dir.name

    @property
    def raw(self) -> Path:
        return self.dir / "raw"

    @property
    def work(self) -> Path:
        return self.dir / "work"

    @property
    def out(self) -> Path:
        return self.dir / "out"

    @property
    def edl_path(self) -> Path:
        return self.dir / "edl.json"

    @property
    def review_path(self) -> Path:
        return self.dir / "review.jsonl"

    @property
    def notes_path(self) -> Path:
        return self.dir / "notes.md"

    def sub(self, *parts: str) -> Path:
        """A folder under work/, created on first use."""
        p = self.work.joinpath(*parts)
        p.mkdir(parents=True, exist_ok=True)
        return p

    def load_edl(self) -> dict:
        if not self.edl_path.exists():
            raise VeditError(f"No edl.json in {self.dir}. Run `vedit init` first.")
        try:
            return read_json(self.edl_path)
        except json.JSONDecodeError as e:
            raise VeditError(f"edl.json is not valid JSON: {e}") from e

    def save_edl(self, edl: dict) -> None:
        write_json(self.edl_path, edl)

    def path(self, rel: str | None) -> Path | None:
        """Resolve a path stored in the EDL (relative to the video folder)."""
        if not rel:
            return None
        p = Path(rel)
        return p if p.is_absolute() else self.dir / p

    def rel(self, p: Path) -> str:
        try:
            return str(p.resolve().relative_to(self.dir.resolve()))
        except ValueError:
            return str(p)


def new_edl(title: str, fmt: str) -> dict:
    short = fmt == "short"
    return {
        "version": 1,
        "title": title,
        "format": fmt,
        "output": {"width": 1080, "height": 1920, "fps": 30} if short else {"width": 3840, "height": 2160, "fps": 30},
        "preview": {"width": 720, "height": 1280} if short else {"width": 1280, "height": 720},
        "reference": None,
        "audio": {"source": None, "clean": None, "target_lufs": -14.0, "true_peak": -1.5},
        "style": {"accent": "#FFD400", "font": None},
        "layout": {
            "default": "stack" if short else "pip",
            "pip": {"size": 0.24, "margin": 0.03, "corner": "br", "aspect": "16:9", "radius": 0.06},
            "stack": {"split": 0.5},
        },
        "sources": {},
        "segments": [],
        "zooms": [],
        "highlights": [],
        "blurs": [],
        "overlays": [],
        "captions": {
            "enabled": short,
            "max_words": 3 if short else 7,
            "size": 0.05 if short else 0.04,
            "position": 0.70 if short else 0.88,
            "uppercase": short,
            "color": "#FFFFFF",
        },
    }


NOTES_TEMPLATE = """# {title}

Started {date}. Format: {fmt}.

## Brief
<!-- What the video is, who it is for, target length, anything special. -->

## Decisions
<!-- Cut strength, layout choices, graphics, anything that broke a taste rule and why. -->

## Review rounds
<!-- One entry per round: comment id, what was asked, what changed. -->

## Reuse
<!-- Anything worth copying into a future video. -->
"""


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:60] or "video"


def current_pointer() -> Path:
    return videos_dir() / ".current"


def set_current(video: Video) -> None:
    current_pointer().write_text(video.dir.name + "\n")


def init_video(name: str, fmt: str, title: str | None) -> Video:
    if fmt not in ("long", "short"):
        raise VeditError("--format must be long or short")
    folder = videos_dir() / f"{dt.date.today().isoformat()}-{slugify(name)}"
    if folder.exists():
        raise VeditError(f"{folder} already exists. Use `vedit use {folder.name}`.")
    for sub in ("raw", "work", "out"):
        (folder / sub).mkdir(parents=True)
    video = Video(folder)
    title = title or name
    video.save_edl(new_edl(title, fmt))
    video.notes_path.write_text(NOTES_TEMPLATE.format(title=title, date=dt.date.today().isoformat(), fmt=fmt))
    set_current(video)
    return video


def find_video(arg: str | None = None) -> Video:
    vids = videos_dir()
    if arg:
        p = Path(arg).expanduser()
        if p.is_dir() and (p / "edl.json").exists():
            return Video(p.resolve())
        if (vids / arg).is_dir():
            return Video((vids / arg).resolve())
        matches = [d for d in vids.iterdir() if d.is_dir() and arg in d.name]
        if len(matches) == 1:
            return Video(matches[0].resolve())
        if matches:
            raise VeditError(f"'{arg}' matches several videos: {', '.join(sorted(m.name for m in matches))}")
        raise VeditError(f"No video folder matches '{arg}'. Folders live in {vids}.")
    cwd = Path.cwd().resolve()
    for p in (cwd, *cwd.parents):
        if p.parent == vids.resolve() and (p / "edl.json").exists():
            return Video(p)
    ptr = current_pointer()
    if ptr.exists():
        name = ptr.read_text().strip()
        if (vids / name).is_dir():
            return Video((vids / name).resolve())
    raise VeditError("No current video. Run `vedit init <name>` or `vedit use <name>`.")


def load_env() -> None:
    """Read KEY=VALUE lines from the repo's .env into os.environ (existing values win)."""
    env = repo_root() / ".env"
    if not env.is_file():  # missing, or a folder by mistake: `vedit doctor` reports the folder case
        return
    for line in env.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
