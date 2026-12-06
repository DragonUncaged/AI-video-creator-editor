"""Pictures the agent can read: filmstrips with a waveform and word labels, single frames, cut sheets."""
from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from . import media
from .audio import voice_track
from .captions import font
from .edl import Placed, fmt_time
from .project import Video, VeditError

BG = (18, 18, 20)
FG = (230, 230, 230)
DIM = (120, 120, 128)
ACCENT = (255, 212, 0)
TILE_W = 384


def _frame(src: Path, t: float, width: int) -> Image.Image | None:
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "f.png"
        try:
            media.extract_frame(src, t, out, width)
            return Image.open(out).convert("RGB")
        except VeditError:
            return None


def _waveform(samples: np.ndarray, w: int, h: int, a: float, b: float, words: list[dict], cuts: list[float],
              silences: list[tuple[float, float]]) -> Image.Image:
    img = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(img)
    x_of = lambda t: int((t - a) / (b - a) * w)  # noqa: E731
    for s0, s1 in silences:
        if s1 > a and s0 < b:
            d.rectangle([max(0, x_of(s0)), 0, min(w, x_of(s1)), h], fill=(32, 32, 40))
    mid = h * 0.42
    amp = h * 0.38
    if len(samples):
        cols = np.array_split(samples, w)
        peak = max(1e-4, float(np.abs(samples).max()))
        for x, c in enumerate(cols):
            if len(c):
                lo, hi = float(c.min()) / peak, float(c.max()) / peak
                d.line([x, mid - hi * amp, x, mid - lo * amp], fill=(110, 170, 255))
    f_small = font(None, 15, bold=False)
    ends = [-1e9, -1e9]  # right edge of the last label in each of two rows
    for wd in words:
        if wd["e"] < a or wd["s"] > b:
            continue
        x = x_of(wd["s"])
        r = 0 if x > ends[0] + 4 else 1 if x > ends[1] + 4 else int(ends[1] < ends[0])
        ends[r] = x + d.textlength(wd["w"], font=f_small)
        y = int(h * 0.80) + r * 18 - 8
        d.line([x, h * 0.04, x, h * 0.78], fill=(60, 60, 70))
        d.text((x + 2, y), wd["w"], font=f_small, fill=FG)
    for c in cuts:
        if a <= c <= b:
            d.line([x_of(c), 0, x_of(c), h], fill=ACCENT, width=2)
    return img


def _ticks(w: int, a: float, b: float) -> Image.Image:
    img = Image.new("RGB", (w, 24), BG)
    d = ImageDraw.Draw(img)
    f = font(None, 14, bold=False)
    span = b - a
    step = next(s for s in (0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300) if span / s <= 12)
    t = np.ceil(a / step) * step
    while t <= b:
        x = int((t - a) / span * w)
        d.line([x, 0, x, 6], fill=DIM)
        d.text((x + 2, 5), f"{t:.2f}" if step < 1 else fmt_time(t), font=f, fill=DIM)
        t += step
    return img


def sheet(video: Video, edl: dict, a: float, b: float, frames: int, output: bool, words: list[dict],
          silences: list, cuts: list[float], out: Path, title: str) -> Path:
    """Rows of frames (one row per video source, or the rendered preview) over a shared waveform."""
    if b <= a:
        raise VeditError("end must be after start")
    times = [a + (b - a) * (i + 0.5) / frames for i in range(frames)]
    rows: list[tuple[str, list[Image.Image | None]]] = []
    if output:
        prev = video.out / "preview.mp4"
        if not prev.exists():
            raise VeditError("No preview. Run `vedit preview` first.")
        rows.append(("output", [_frame(prev, t, TILE_W) for t in times]))
        samples = media.read_audio(prev, 8000, a, b - a)
    else:
        for sid, src in edl["sources"].items():
            if not src.get("has_video"):
                continue
            path = video.path(src["proxy"] or src["path"])
            off = src.get("offset", 0.0)
            rows.append((sid, [(_frame(path, t + off, TILE_W) if 0 <= t + off < src["duration"] else None) for t in times]))
        path, off = voice_track(video, edl)
        samples = media.read_audio(path, 8000, a + off, b - a)

    tile_h = max([im.height for _, r in rows for im in r if im] or [216])
    label_w = 90
    width = label_w + TILE_W * frames
    wave_h = 170
    f_label = font(None, 16)
    height = 36 + len(rows) * (tile_h + 22) + wave_h + 24 + 10
    img = Image.new("RGB", (width, height), BG)
    d = ImageDraw.Draw(img)
    d.text((10, 8), title, font=font(None, 18), fill=FG)
    y = 36
    for name, tiles in rows:
        d.text((8, y + tile_h // 2 - 8), name, font=f_label, fill=FG)
        for i, im in enumerate(tiles):
            x = label_w + i * TILE_W
            if im:
                img.paste(im, (x, y))
            else:
                d.rectangle([x, y, x + TILE_W - 2, y + tile_h], fill=(40, 20, 20))
                d.text((x + 10, y + 10), "no footage", font=f_label, fill=DIM)
            d.text((x + 4, y + tile_h + 2), f"{times[i]:.2f}s", font=font(None, 14, bold=False), fill=DIM)
        y += tile_h + 22
    img.paste(_waveform(samples, TILE_W * frames, wave_h, a, b, words, cuts, silences), (label_w, y))
    d.text((8, y + 10), "audio", font=f_label, fill=FG)
    img.paste(_ticks(TILE_W * frames, a, b), (label_w, y + wave_h))
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out


def cut_sheets(video: Video, placed: list[Placed], per_sheet: int = 6, final: bool = False) -> list[Path]:
    """For each cut: frames just before and after, plus the audio across the join. For the self-check."""
    src = video.out / ("final.mp4" if final else "preview.mp4")
    if not src.exists():
        raise VeditError(f"No {src.name}. Render it first.")
    cuts = [(placed[i].id, placed[i + 1].id, placed[i + 1].out_start) for i in range(len(placed) - 1)]
    fps = placed[0].fps if placed else 30
    offsets = [-0.5, -1 / fps, 0.0, 0.5]
    tw = 320
    paths = []
    f = font(None, 15)
    for s in range(0, len(cuts), per_sheet):
        batch = cuts[s:s + per_sheet]
        rows = []
        for left, right, t in batch:
            tiles = [_frame(src, t + o, tw) for o in offsets]
            samples = media.read_audio(src, 8000, t - 0.4, 0.8)
            rows.append((left, right, t, tiles, samples))
        th = max([im.height for r in rows for im in r[3] if im] or [180])
        wave_w = 360
        row_h = th + 30
        img = Image.new("RGB", (tw * 4 + wave_w + 20, row_h * len(rows) + 10), BG)
        d = ImageDraw.Draw(img)
        for r, (left, right, t, tiles, samples) in enumerate(rows):
            y = r * row_h + 5
            d.text((6, y), f"cut {left} -> {right} at {fmt_time(t)}   frames: -0.5s, -1f, 0, +0.5s", font=f, fill=FG)
            for i, im in enumerate(tiles):
                if im:
                    img.paste(im, (i * tw, y + 22))
            img.paste(_waveform(samples, wave_w, th, t - 0.4, t + 0.4, [], [t], []), (tw * 4 + 10, y + 22))
        out = video.sub("verify") / f"cuts_{'final' if final else 'preview'}_{s // per_sheet + 1:03d}.png"
        img.save(out)
        paths.append(out)
    return paths


def join_spikes(video: Video, placed: list[Placed], final: bool = False) -> list[tuple[str, float, float]]:
    """Cuts where the audio jumps much louder right at the join than around it: likely pops."""
    src = video.out / ("final.mp4" if final else "preview.mp4")
    sr = 16000
    x = media.read_audio(src, sr)
    hits = []
    for i in range(len(placed) - 1):
        t = placed[i + 1].out_start
        c = int(t * sr)
        near = x[max(0, c - 80): c + 80]
        around = np.concatenate([x[max(0, c - 4000): max(0, c - 800)], x[c + 800: c + 4000]])
        if len(near) and len(around):
            ratio = float(np.sqrt(np.mean(near ** 2)) / (np.sqrt(np.mean(around ** 2)) + 1e-6))
            if ratio > 3.0 and float(np.abs(near).max()) > 0.05:
                hits.append((placed[i + 1].id, t, ratio))
    return hits
