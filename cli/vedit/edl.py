"""The edit decision list: timeline math, validation, snapping, and the rough cut.

Every time in the EDL is on the master clock: the clock of the reference source.
A source's own time is master + source.offset.
Segments are frame-quantized here, once, so video and audio agree on every length.
"""
from __future__ import annotations

from dataclasses import dataclass

from .project import Video, VeditError
from .transcribe import is_filler, words_between, fmt_word

LAYOUTS = {"pip", "screen", "cam", "stack", "black"}
RECT_LISTS = ("zooms", "highlights", "blurs", "overlays")


@dataclass
class Placed:
    seg: dict
    index: int
    frames: int
    out_frame: int  # first output frame
    fps: float

    @property
    def id(self) -> str:
        return self.seg["id"]

    @property
    def start(self) -> float:
        return self.seg["start"]

    @property
    def dur(self) -> float:
        return self.frames / self.fps

    @property
    def end(self) -> float:
        return self.start + self.dur

    @property
    def out_start(self) -> float:
        return self.out_frame / self.fps

    @property
    def out_end(self) -> float:
        return (self.out_frame + self.frames) / self.fps


def place(edl: dict) -> list[Placed]:
    fps = edl["output"]["fps"]
    placed, frame = [], 0
    for i, seg in enumerate(edl["segments"]):
        n = max(1, round((seg["end"] - seg["start"]) * fps))
        placed.append(Placed(seg, i, n, frame, fps))
        frame += n
    return placed


def output_duration(edl: dict) -> float:
    placed = place(edl)
    return placed[-1].out_end if placed else 0.0


def out_to_master(placed: list[Placed], t: float) -> tuple[Placed, float]:
    if not placed:
        raise VeditError("The EDL has no segments.")
    for p in placed:
        if t < p.out_end:
            return p, p.start + max(0.0, t - p.out_start)
    last = placed[-1]
    return last, last.end


def master_to_out(placed: list[Placed], t: float) -> float | None:
    for p in placed:
        if p.start <= t < p.end:
            return p.out_start + (t - p.start)
    return None


def source_of_role(edl: dict, role: str) -> str | None:
    for sid, src in edl["sources"].items():
        if src["role"] == role and src.get("has_video", True):
            return sid
    return None


def available(edl: dict, sid: str | None, a: float, b: float) -> bool:
    """Does source `sid` cover master range [a, b)? Allows half a second of shortfall at the end (padded)."""
    if not sid:
        return False
    src = edl["sources"][sid]
    s0 = a + src.get("offset", 0.0)
    return s0 >= -0.05 and s0 < src["duration"] and (b + src.get("offset", 0.0)) <= src["duration"] + 0.5


def next_id(items: list[dict], prefix: str) -> str:
    n = 0
    for it in items:
        tail = str(it.get("id", ""))[len(prefix):]
        if str(it.get("id", "")).startswith(prefix) and tail.isdigit():
            n = max(n, int(tail))
    return f"{prefix}{n + 1:04d}" if prefix == "s" else f"{prefix}{n + 1:03d}"


# ---------------------------------------------------------------------------
# Validation

def check(video: Video, edl: dict) -> list[str]:
    problems = []
    fps = edl["output"]["fps"]
    if not edl["sources"]:
        problems.append("no sources: run `vedit ingest`")
    for sid, src in edl["sources"].items():
        if not video.path(src["path"]).exists():
            problems.append(f"source {sid}: missing file {src['path']}")
    aud = edl["audio"].get("source")
    if aud and aud not in edl["sources"]:
        problems.append(f"audio.source '{aud}' is not a source")
    ids = set()
    prev = None
    for seg in edl["segments"]:
        sid = seg.get("id")
        if not sid or sid in ids:
            problems.append(f"segment id {sid!r} missing or duplicated")
        ids.add(sid)
        if seg["end"] - seg["start"] < 2 / fps:
            problems.append(f"{sid}: shorter than two frames")
        if prev and seg["start"] < prev["end"] - 1e-6:
            problems.append(f"{sid}: starts at {seg['start']:.3f} before {prev['id']} ends at {prev['end']:.3f}"
                            " (segments must be in master-clock order and must not overlap)")
        if seg.get("layout") and seg["layout"] not in LAYOUTS:
            problems.append(f"{sid}: layout must be one of {sorted(LAYOUTS)}")
        if aud and not available(edl, aud, seg["start"], seg["end"]):
            problems.append(f"{sid}: audio source '{aud}' does not cover {seg['start']:.2f}-{seg['end']:.2f}")
        prev = seg
    for key in RECT_LISTS:
        for item in edl.get(key, []):
            name = f"{key[:-1]} {item.get('id', '?')}"
            if item["end"] <= item["start"]:
                problems.append(f"{name}: end must be after start")
            rect = item.get("rect")
            if rect is not None:
                if len(rect) != 4 or any(v < -1e-6 or v > 1 + 1e-6 for v in rect):
                    problems.append(f"{name}: rect must be [x, y, w, h] in 0..1")
                elif rect[0] + rect[2] > 1.001 or rect[1] + rect[3] > 1.001:
                    problems.append(f"{name}: rect runs off the frame")
            if key == "overlays" and not video.path(item["file"]).exists():
                problems.append(f"{name}: missing file {item['file']}")
            if item.get("target") and item["target"] not in ("screen", "cam"):
                problems.append(f"{name}: target must be screen or cam")
    for key in ("zooms", "highlights"):
        spans = sorted((z["start"], z["end"], z.get("id"), z.get("target", "screen")) for z in edl.get(key, []))
        for a, b in zip(spans, spans[1:]):
            if a[3] == b[3] and b[0] < a[1] and key == "zooms":
                problems.append(f"zooms {a[2]} and {b[2]} overlap on {a[3]}")
    return problems


# ---------------------------------------------------------------------------
# Snapping and text

def snap(edl: dict, words: list[dict], pad_before: float, pad_after: float) -> list[str]:
    """Move any segment edge that falls inside a word to just outside it, keeping the word."""
    changes = []
    spoken = [w for w in words if w.get("type") != "event"]
    for seg in edl["segments"]:
        for w in words_between(spoken, seg["start"], seg["start"] + 1e-3):
            if w["s"] < seg["start"] < w["e"]:
                new = round(w["s"] - pad_before, 3)
                changes.append(f"{seg['id']}: start {seg['start']:.3f} -> {new:.3f} (was inside '{w['w']}')")
                seg["start"] = new
        for w in words_between(spoken, seg["end"] - 1e-3, seg["end"]):
            if w["s"] < seg["end"] < w["e"]:
                new = round(w["e"] + pad_after, 3)
                changes.append(f"{seg['id']}: end {seg['end']:.3f} -> {new:.3f} (was inside '{w['w']}')")
                seg["end"] = new
    segs = edl["segments"]
    for a, b in zip(segs, segs[1:]):
        if b["start"] < a["end"]:
            mid = round((a["end"] + b["start"]) / 2, 3)
            changes.append(f"{a['id']}/{b['id']}: padding overlapped, split at {mid:.3f}")
            a["end"], b["start"] = mid, mid
    return changes


def segment_text(words: list[dict], seg: dict) -> str:
    inside = [w for w in words if seg["start"] <= (w["s"] + w["e"]) / 2 < seg["end"]]
    return " ".join(fmt_word(w) for w in inside)


def fill_text(edl: dict, words: list[dict]) -> None:
    for seg in edl["segments"]:
        seg["text"] = segment_text(words, seg)


# ---------------------------------------------------------------------------
# Rough cut

def rough_cut(words: list[dict], min_gap: float, pad_before: float, pad_after: float,
              drop_fillers: bool, min_len: float = 0.25) -> list[dict]:
    """Keep speech, drop silences of `min_gap` or more, and optionally drop standalone fillers.

    A filler only gets cut when the padding on both sides fits in the gaps around it.
    Otherwise it stays, and `vedit edl show` marks it as {um} for a human or the agent to judge.
    """
    spoken = [w for w in words if w.get("type") != "event"]
    groups: list[list[dict]] = []
    cur: list[dict] = []
    for i, w in enumerate(spoken):
        if drop_fillers and is_filler(w["w"]):
            prev_e = spoken[i - 1]["e"] if i else -1e9
            next_s = spoken[i + 1]["s"] if i + 1 < len(spoken) else 1e9
            if w["s"] - prev_e >= pad_after + 0.02 and next_s - w["e"] >= pad_before + 0.02:
                if cur:
                    groups.append(cur)
                cur = []
                continue
        if cur and w["s"] - cur[-1]["e"] >= min_gap:
            groups.append(cur)
            cur = []
        cur.append(w)
    if cur:
        groups.append(cur)

    segs: list[dict] = []
    for g in groups:
        start, end = g[0]["s"] - pad_before, g[-1]["e"] + pad_after
        if segs and start <= segs[-1]["end"]:
            segs[-1]["end"] = max(segs[-1]["end"], end)
            continue
        if end - start >= min_len:
            segs.append({"start": round(max(0.0, start), 3), "end": round(end, 3)})
    for i, s in enumerate(segs, 1):
        s["id"] = f"s{i:04d}"
    return [{"id": s["id"], "start": s["start"], "end": s["end"], "layout": None} for s in segs]


def show(edl: dict, words: list[dict] | None) -> list[str]:
    rows = []
    for p in place(edl):
        text = segment_text(words, p.seg) if words else p.seg.get("text", "")
        lay = p.seg.get("layout") or "-"
        rows.append(f"{p.id}  out {fmt_time(p.out_start)}-{fmt_time(p.out_end)}  "
                    f"master {p.start:8.2f}-{p.end:8.2f}  {lay:6}  {text}")
    total = output_duration(edl)
    rows.append(f"{len(edl['segments'])} segments, output {fmt_time(total)}")
    return rows


def fmt_time(t: float) -> str:
    m, s = divmod(max(0.0, t), 60)
    h, m = divmod(int(m), 60)
    return f"{h}:{m:02d}:{s:05.2f}" if h else f"{m:02d}:{s:05.2f}"
