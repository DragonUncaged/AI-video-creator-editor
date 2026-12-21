"""Cut a 9:16 Short out of a finished long video.

The Short gets its own video folder. It links the long video's raw files and proxies (never copies
or changes them), copies the transcript cache so nothing is transcribed twice, and keeps only the
parts of the long edit inside the ranges you give. Ranges are on the long video's output timeline:
the times you see in its preview, its player and its final render.
"""
from __future__ import annotations

import datetime as dt
import re
import shutil
from pathlib import Path

from .edl import RECT_LISTS, fill_text, output_duration, place, snap
from .project import NOTES_TEMPLATE, VeditError, Video, init_video, read_json

SHORT_MAX = 180.0  # YouTube's limit for a Short, in seconds
TIME_RE = re.compile(r"^\d+(\.\d+)?$|^\d+:\d{1,2}(\.\d+)?$|^\d+:\d{1,2}:\d{1,2}(\.\d+)?$")


def parse_time(text: str) -> float:
    """Seconds from "75", "75.5", "1:15", "1:15.5" or "0:01:15"."""
    t = text.strip()
    if not TIME_RE.match(t):
        raise VeditError(f"Can't read the time '{text}'. Use seconds (75), m:ss (1:15) or h:mm:ss (0:01:15).")
    secs = 0.0
    for part in t.split(":"):
        secs = secs * 60 + float(part)
    return secs


def parse_range(text: str) -> tuple[float, float]:
    """A range like "1:15-1:52" or "75-112"."""
    if text.count("-") != 1:
        raise VeditError(f"Can't read the range '{text}'. Write it as start-end, e.g. 1:15-1:52.")
    a, b = (parse_time(x) for x in text.split("-"))
    if b <= a:
        raise VeditError(f"Range {text}: the end must be after the start.")
    return a, b


def pick_segments(edl: dict, ranges: list[tuple[float, float]], master: bool = False) -> list[dict]:
    """The parts of the long edit's segments inside `ranges`, in master-clock order.

    The Short plays them in the long video's order, whatever order the ranges come in.

    With master=False the ranges are on the long video's output timeline, so a range that spans a
    cut keeps both sides of it and leaves out what the long edit already cut.
    """
    fps = edl["output"]["fps"]
    spans: list[tuple[float, float, dict]] = []
    for a, b in ranges:
        for p in place(edl):
            if master:
                lo, hi = max(a, p.start), min(b, p.end)
            else:
                lo_out, hi_out = max(a, p.out_start), min(b, p.out_end)
                lo, hi = p.start + (lo_out - p.out_start), p.start + (hi_out - p.out_start)
            if hi - lo >= 2 / fps:
                spans.append((round(lo, 3), round(hi, 3), p.seg))
    spans.sort(key=lambda s: s[0])
    merged: list[list] = []
    for lo, hi, seg in spans:
        if merged and merged[-1][2] is seg and lo <= merged[-1][1] + 1e-6:
            merged[-1][1] = max(merged[-1][1], hi)  # overlapping or touching ranges inside one segment
        else:
            merged.append([lo, hi, seg])
    out = []
    for i, (lo, hi, seg) in enumerate(merged, 1):
        layout = seg.get("layout")
        # pip is laid out for 16:9. The Short's own default (stack) fits 9:16 better.
        out.append({"id": f"s{i:04d}", "start": lo, "end": hi, "layout": None if layout == "pip" else layout})
    return out


def _overlaps(item: dict, segs: list[dict]) -> bool:
    return any(item["start"] < s["end"] and item["end"] > s["start"] for s in segs)


def _link(src_video: Video, dst_video: Video, rel: str | None) -> None:
    """Make `rel` in the new folder point at the same file as `rel` in the long video's folder."""
    if not rel or Path(rel).is_absolute():
        return
    src = src_video.path(rel)
    if not src.exists():
        return
    dst = dst_video.path(rel)
    if dst.exists() or dst.is_symlink():
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.symlink_to(src.resolve())


def make_short(name: str, long_video: Video, ranges: list[tuple[float, float]], title: str | None = None,
               master: bool = False, keep_overlays: bool = False) -> tuple[Video, list[str]]:
    """Create the Short's folder and edl.json. Returns the video and a list of notes for the user."""
    long_edl = long_video.load_edl()
    if not long_edl["segments"]:
        raise VeditError(f"{long_video.slug} has no segments yet. Cut the long video first.")
    if not ranges:
        raise VeditError("Give at least one --range.")
    segs = pick_segments(long_edl, ranges, master)
    if not segs:
        raise VeditError("None of the ranges covers any part of the long edit. "
                         f"Its output runs 0:00 to {output_duration(long_edl):.1f}s.")

    notes: list[str] = []
    video = init_video(name, "short", title)
    edl = video.load_edl()
    edl["output"]["fps"] = long_edl["output"]["fps"]
    edl["style"] = dict(long_edl.get("style", edl["style"]))
    edl["reference"] = long_edl.get("reference")
    edl["audio"] = dict(long_edl["audio"])
    edl["sources"] = {sid: dict(src) for sid, src in long_edl["sources"].items()}
    edl["segments"] = segs

    for key in RECT_LISTS:
        items = [dict(it) for it in long_edl.get(key, []) if _overlaps(it, segs)]
        if key == "overlays" and items and not keep_overlays:
            notes.append(f"left out {len(items)} overlay(s): they were placed for 16:9. "
                         "Add 9:16 versions, or rerun with --keep-overlays.")
            items = []
        edl[key] = items
    if edl["blurs"]:
        notes.append(f"kept {len(edl['blurs'])} blur(s) from the long video. Check them in the 9:16 framing.")

    # Link footage, proxies and cleaned audio; copy transcripts so they stay cached.
    for src in edl["sources"].values():
        _link(long_video, video, src.get("path"))
        _link(long_video, video, src.get("proxy"))
    _link(long_video, video, edl["audio"].get("clean"))
    for ov in edl["overlays"]:
        _link(long_video, video, ov.get("file"))
    tr_src = long_video.work / "transcripts"
    if tr_src.is_dir():
        tr_dst = video.sub("transcripts")
        for f in tr_src.glob("*.json"):
            shutil.copy2(f, tr_dst / f.name)

    try:
        from .transcribe import master_words
        words = master_words(video, edl)
    except VeditError:
        words = None
        notes.append("no transcript found, so the range edges are not snapped to words. "
                     "Run `vedit transcribe` and `vedit edl check --fix`.")
    if words:
        for change in snap(edl, words, 0.08, 0.12):
            notes.append(f"snapped {change}")
        fill_text(edl, words)
    video.save_edl(edl)

    dur = output_duration(edl)
    if dur > SHORT_MAX:
        notes.append(f"the Short runs {dur:.1f}s, over YouTube's {SHORT_MAX:.0f}s limit for Shorts.")
    spans = ", ".join(f"{a:.2f}-{b:.2f}s" for a, b in ranges)
    clock = "master clock" if master else "output time"
    video.notes_path.write_text(
        NOTES_TEMPLATE.format(title=title or name, date=dt.date.today().isoformat(), fmt="short")
        + f"\n## Source\nCut from `{long_video.slug}` ({clock} {spans}) with `vedit short`.\n")
    return video, notes


def find_long(arg: str | None) -> Video:
    from .project import find_video
    v = find_video(arg)
    edl = read_json(v.edl_path)
    if edl.get("format") == "short":
        raise VeditError(f"{v.slug} is already a Short. Pass the long video with --from.")
    return v

