"""Check out/metadata.json against YouTube's rules before an upload.

Errors are things YouTube rejects (or that this repo never allows), so `vedit upload` refuses them.
Warnings are taste: YouTube takes them, but the video looks worse in search or on a phone.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .chapters import check as check_chapters
from .chapters import fmt, parse
from .project import VeditError, Video, read_json

TITLE_MAX = 100          # characters, YouTube's hard limit
TITLE_SHOWN = 60         # about what search results and phones show before cutting it off
DESCRIPTION_MAX = 5000   # bytes
TAGS_MAX = 500           # characters, counted the way YouTube counts them (see tags_length)
SHORT_MAX = 180          # seconds
# Categories a video can be uploaded to (videoCategories.list, assignable=true, same in every region).
CATEGORIES = {
    "1": "Film & Animation", "2": "Autos & Vehicles", "10": "Music", "15": "Pets & Animals", "17": "Sports",
    "19": "Travel & Events", "20": "Gaming", "22": "People & Blogs", "23": "Comedy", "24": "Entertainment",
    "25": "News & Politics", "26": "Howto & Style", "27": "Education", "28": "Science & Technology",
    "29": "Nonprofits & Activism",
}
KNOWN_KEYS = {"title", "description", "tags", "category_id", "made_for_kids"}


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    description: str = ""  # with chapters appended, as it would be uploaded

    @property
    def ok(self) -> bool:
        return not self.errors


def tags_length(tags: list[str]) -> int:
    """YouTube counts the commas between tags, and the quotes it adds around a tag with a space."""
    return sum(len(t) + (2 if " " in t else 0) for t in tags) + max(0, len(tags) - 1)


def _duration(video: Video) -> float | None:
    for name in ("final.json", "preview.json"):
        p = video.out / name
        if p.exists():
            try:
                return float(json.loads(p.read_text())["duration"])
            except (ValueError, KeyError, TypeError):
                return None
    return None


def check(video: Video, meta: dict, duration: float | None = None) -> Report:
    r = Report()
    unknown = sorted(set(meta) - KNOWN_KEYS)
    if unknown:
        r.warnings.append(f"unknown keys, ignored by upload: {', '.join(unknown)}")

    title = meta.get("title")
    if not isinstance(title, str) or not title.strip():
        r.errors.append("title is missing")
        title = ""
    elif len(title) > TITLE_MAX:
        r.errors.append(f"title is {len(title)} characters, over YouTube's {TITLE_MAX}")
    elif len(title) > TITLE_SHOWN:
        r.warnings.append(f"title is {len(title)} characters: search and phones cut it after about {TITLE_SHOWN}")
    if "<" in title or ">" in title:
        r.errors.append("title has < or >, which YouTube rejects")
    if title and title == title.upper() and any(c.isalpha() for c in title):
        r.warnings.append("title is all capitals")

    desc = meta.get("description", "")
    if not isinstance(desc, str):
        r.errors.append("description must be text")
        desc = ""
    if not desc.strip():
        r.warnings.append("description is empty")
    chapters_file = video.out / "chapters.txt"
    if chapters_file.exists():
        chapters = parse(chapters_file.read_text())
        for p in check_chapters(chapters, duration):
            r.errors.append(f"chapters.txt: {p}")
        block = "\n".join(f"{fmt(t)} {name}" for t, name in chapters)
        if block and block not in desc:
            desc = (desc.rstrip() + "\n\n" + block).strip()
    if "<" in desc or ">" in desc:
        r.errors.append("description has < or >, which YouTube rejects")
    size = len(desc.encode())
    if size > DESCRIPTION_MAX:
        extra = " with chapters appended" if chapters_file.exists() else ""
        r.errors.append(f"description is {size} bytes{extra}, over YouTube's {DESCRIPTION_MAX}")
    r.description = desc

    tags = meta.get("tags", [])
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        r.errors.append("tags must be a list of text")
        tags = []
    bad = [t for t in tags if "<" in t or ">" in t or "," in t]
    if bad:
        r.errors.append(f"tags can't contain <, > or commas: {', '.join(bad)}")
    if any(not t.strip() for t in tags):
        r.errors.append("a tag is empty")
    n = tags_length(tags)
    if n > TAGS_MAX:
        r.errors.append(f"tags add up to {n} characters, over YouTube's {TAGS_MAX}")
    seen, dupes = set(), []
    for t in tags:
        k = t.strip().lower()
        if k in seen:
            dupes.append(t)
        seen.add(k)
    if dupes:
        r.warnings.append(f"repeated tags: {', '.join(dupes)}")

    cat = str(meta.get("category_id", "28"))
    if cat not in CATEGORIES:
        r.errors.append(f"category_id {cat} is not one you can upload to. Pick one of: "
                        + ", ".join(f"{k} {v}" for k, v in CATEGORIES.items()))
    mfk = meta.get("made_for_kids", False)
    if not isinstance(mfk, bool):
        r.errors.append("made_for_kids must be true or false")

    if duration is not None:
        try:
            fmt_ = video.load_edl().get("format")
        except VeditError:
            fmt_ = None
        if fmt_ == "short" and duration > SHORT_MAX:
            r.warnings.append(f"this Short runs {duration:.0f}s. YouTube treats anything over {SHORT_MAX}s as a long video")
    return r


def check_file(video: Video, path: Path) -> Report:
    if not path.exists():
        raise VeditError(f"No {path}. Write it first: {{title, description, tags, category_id, made_for_kids}}")
    try:
        meta = read_json(path)
    except json.JSONDecodeError as e:
        raise VeditError(f"{path.name} is not valid JSON: {e}") from e
    if not isinstance(meta, dict):
        raise VeditError(f"{path.name} must hold one JSON object")
    return check(video, meta, _duration(video))
