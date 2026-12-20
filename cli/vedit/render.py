"""Chunked rendering. One chunk per kept segment, cached by a hash of everything that shapes it.

A review comment changes one segment's EDL entries, so only that chunk's hash changes and only
that chunk re-renders. Video chunks are MPEG-TS (video only). Audio is assembled for the whole
timeline in one pass (cheap), loudness-normalized, then muxed with the concatenated chunks.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw

from . import audio, captions, media
from .edl import Placed, available, place, source_of_role
from .project import Video, VeditError, write_json

RENDER_VERSION = "4"
AUDIO_VERSION = "2"  # bump when only the audio mix changes, so video chunks stay cached
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}


@dataclass
class Quality:
    name: str  # preview | final
    width: int
    height: int
    fps: float
    encoder: str


def quality(edl: dict, name: str, encoder: str | None) -> Quality:
    o = edl["output"]
    default = "h264_vt" if media.hardware_h264() else "x264"
    if name == "preview":
        return Quality("preview", edl["preview"]["width"], edl["preview"]["height"], o["fps"], encoder or default)
    return Quality("final", o["width"], o["height"], o["fps"], encoder or default)


def encoder_args(q: Quality) -> list[str]:
    g = str(int(round(q.fps * 2)))
    px = q.width * q.height
    if q.name == "preview":
        rate = max(2, round(4 * px / (1280 * 720)))
        if q.encoder == "x264":
            return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-g", g, "-pix_fmt", "yuv420p"]
        return ["-c:v", "h264_videotoolbox", "-b:v", f"{rate}M", "-g", g, "-pix_fmt", "yuv420p"]
    rate = max(8, round(45 * px / (3840 * 2160)))
    if q.encoder == "x264":
        return ["-c:v", "libx264", "-preset", "medium", "-crf", "17", "-g", g, "-pix_fmt", "yuv420p"]
    if q.encoder == "hevc_vt":
        return ["-c:v", "hevc_videotoolbox", "-b:v", f"{round(rate * 0.7)}M", "-g", g, "-pix_fmt", "yuv420p"]
    if q.encoder == "h264_vt":
        return ["-c:v", "h264_videotoolbox", "-b:v", f"{rate}M", "-profile:v", "high", "-g", g, "-pix_fmt", "yuv420p"]
    raise VeditError("--encoder must be h264_vt, hevc_vt or x264")


# ---------------------------------------------------------------------------
# Filter graph for one segment

@dataclass
class Graph:
    inputs: list[list[str]] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)
    deps: list[str] = field(default_factory=list)  # fingerprints of every file read
    n: int = 0

    def add_input(self, args: list[str], path: Path) -> int:
        self.inputs.append([*args, "-i", str(path)])
        self.deps.append(f"{path}:{media.fingerprint(path)}")
        return len(self.inputs) - 1

    def label(self, stem: str) -> str:
        self.n += 1
        return f"{stem}{self.n}"


def _box(x, y, w, h):
    return int(x), int(y), media.even(w), media.even(h)


def _fit(src_w, src_h, box_w, box_h, mode):
    """Size of the source scaled into a box: contain (letterbox) or cover (fill and crop)."""
    s = (min if mode == "contain" else max)(box_w / src_w, box_h / src_h)
    return media.even(src_w * s), media.even(src_h * s)


def _clip(items: list[dict], p: Placed, target: str | None = None) -> list[dict]:
    """Items overlapping segment p, with start/end made segment-relative and clipped."""
    out = []
    for it in items:
        if target and it.get("target", "screen") != target:
            continue
        a, b = max(it["start"], p.start), min(it["end"], p.end)
        if b - a > 1e-3:
            out.append({**it, "_a": a - p.start, "_b": b - p.start, "_from_start": it["start"] >= p.start - 1e-6,
                        "_to_end": it["end"] <= p.end + 1e-6})
    return out


def _zoom_expr(zooms: list[dict], fps: float) -> tuple[str, str, str]:
    """zoompan expressions that ease each zoom in and out. Rect is [x, y, w, h] in 0..1 of the source.

    The visible window w(t) = 1 - sum(p_i(t) * (1 - w_i)), centred on the eased rect centre.
    """
    T = f"(on/{fps})"
    wsum, cx, cy = [], [], []
    for z in zooms:
        x, y, w, h = z["rect"]
        span = min(max(w, h), 1.0)
        ramp = max(0.05, min(z.get("ramp", 0.4), (z["_b"] - z["_a"]) / 2))
        a = z["_a"] - (0 if z["_from_start"] else ramp)  # a zoom continuing from the previous segment starts fully in
        b = z["_b"] + (0 if z["_to_end"] else ramp)
        p = f"clip(min(({T}-{a:.4f})/{ramp:.4f},({b:.4f}-{T})/{ramp:.4f}),0,1)"
        e = f"({p}*{p}*(3-2*{p}))"
        wsum.append(f"{e}*{1 - span:.5f}")
        cx.append(f"{e}*{x + w / 2 - 0.5:.5f}")
        cy.append(f"{e}*{y + h / 2 - 0.5:.5f}")
    W = f"(1-({'+'.join(wsum)}))"
    CX = f"(0.5+{'+'.join(cx)})"
    CY = f"(0.5+{'+'.join(cy)})"
    z = f"1/{W}"
    xe = f"clip(iw*{CX}-iw/zoom/2,0,iw-iw/zoom)"
    ye = f"clip(ih*{CY}-ih/zoom/2,0,ih-ih/zoom)"
    return z, xe, ye


def _pixelate(g: Graph, cur: str, bx: int, by: int, bw: int, bh: int, enable: str | None = None) -> str:
    """Pixelate then blur a box. Blocks are sized from the box height, so a one-line rect gets
    blocks wider than a character whatever the resolution, and no letter shapes survive."""
    block = max(4, bh // 2)
    a, c, d = g.label("bs"), g.label("bb"), g.label("bo")
    g.lines.append(f"[{cur}]split=2[{a}][{c}]")
    g.lines.append(f"[{c}]crop={bw}:{bh}:{bx}:{by},scale={max(1, bw // block)}:{max(1, bh // block)}:flags=area,"
                   f"scale={bw}:{bh}:flags=neighbor,gblur=sigma={max(2, block // 2)}[{c}x]")
    en = f":enable='{enable}'" if enable else ""
    g.lines.append(f"[{a}][{c}x]overlay={bx}:{by}{en}[{d}]")
    return d


def _layer(g: Graph, idx: int, p: Placed, q: Quality, src: dict, box: tuple[int, int, int, int], mode: str,
           target: str, edl: dict, style: dict) -> str:
    """Trim a source to the segment, apply blurs, highlights and zooms in source space, fit it to box."""
    fps, n = q.fps, p.frames
    lab = g.label(target)
    sw, sh = (src["width"], src["height"]) if q.name == "final" else (src["proxy_width"], src["proxy_height"])
    chain = [f"[{idx}:v]setpts=PTS-STARTPTS", f"fps={fps}", "tpad=stop_mode=clone:stop_duration=2",
             f"trim=end_frame={n}", "setpts=PTS-STARTPTS"]
    crop = src.get("crop")
    if crop:
        cx, cy, cw, ch = crop
        chain.append(f"crop={media.even(sw * cw)}:{media.even(sh * ch)}:{int(sw * cx)}:{int(sh * cy)}")
        sw, sh = media.even(sw * cw), media.even(sh * ch)
    g.lines.append(f"{','.join(chain)}[{lab}]")
    cur = lab

    for b in _clip(edl.get("blurs", []), p, target):
        x, y, w, h = b["rect"]
        bx, by, bw, bh = _box(sw * x, sh * y, sw * w, sh * h)
        bw, bh = min(bw, sw - bx), min(bh, sh - by)
        bw, bh = media.even(bw), media.even(bh)
        cur = _pixelate(g, cur, bx, by, bw, bh, f"between(t,{b['_a']:.4f},{b['_b']:.4f})")

    accent = style.get("accent", "#FFD400").lstrip("#")
    for hl in _clip(edl.get("highlights", []), p, target):
        x, y, w, h = hl["rect"]
        hx, hy, hw, hh = _box(sw * x, sh * y, sw * w, sh * h)
        en = f"enable='between(t,{hl['_a']:.4f},{hl['_b']:.4f})'"
        t = max(3, round(sw * 0.003))
        parts = []
        if hl.get("style", "box") == "spotlight":
            # drawbox reads a width or height of 0 as "whole frame", so skip empty bands.
            bands = [(0, 0, sw, hy), (0, hy + hh, sw, sh - hy - hh), (0, hy, hx, hh), (hx + hw, hy, sw - hx - hw, hh)]
            parts += [f"drawbox={bx_}:{by_}:{bw_}:{bh_}:black@0.55:t=fill:{en}"
                      for bx_, by_, bw_, bh_ in bands if bw_ > 0 and bh_ > 0]
        parts.append(f"drawbox={hx - t}:{hy - t}:{hw + 2 * t}:{hh + 2 * t}:0x{accent}@1:t={t}:{en}")
        nxt = g.label("hl")
        g.lines.append(f"[{cur}]{','.join(parts)}[{nxt}]")
        cur = nxt

    bx, by, bw, bh = box
    fw, fh = _fit(sw, sh, bw, bh, mode)
    zooms = _clip(edl.get("zooms", []), p, target)
    nxt = g.label("fit")
    if zooms:
        z, xe, ye = _zoom_expr(zooms, fps)
        g.lines.append(f"[{cur}]zoompan=z='{z}':x='{xe}':y='{ye}':d=1:s={fw}x{fh}:fps={fps},setsar=1[{nxt}]")
    else:
        g.lines.append(f"[{cur}]scale={fw}:{fh}:flags=lanczos,setsar=1[{nxt}]")
    cur = nxt
    if mode == "cover" and (fw > bw or fh > bh):
        nxt = g.label("cv")
        g.lines.append(f"[{cur}]crop={bw}:{bh}:{(fw - bw) // 2}:{(fh - bh) // 2}[{nxt}]")
        cur = nxt
    return cur


def _rounded_mask(video: Video, w: int, h: int, radius: float) -> Path:
    path = video.sub("render", "masks") / f"mask_{w}x{h}_{radius:.3f}.png"
    if not path.exists():
        img = Image.new("L", (w, h), 0)
        ImageDraw.Draw(img).rounded_rectangle([0, 0, w - 1, h - 1], radius=int(min(w, h) * radius), fill=255)
        img.save(path)
    return path


def _pip_box(edl: dict, q: Quality) -> tuple[int, int, int, int]:
    pip = edl["layout"]["pip"]
    aw, ah = (float(v) for v in pip.get("aspect", "16:9").split(":"))
    w = media.even(q.width * pip.get("size", 0.24))
    h = media.even(w * ah / aw)
    m = int(q.width * pip.get("margin", 0.03))
    corner = pip.get("corner", "br")
    x = q.width - w - m if "r" in corner else m
    y = q.height - h - m if "b" in corner else m
    return x, y, w, h


def resolve_layout(edl: dict, p: Placed, screen: str | None, cam: str | None) -> str:
    want = p.seg.get("layout") or edl["layout"]["default"]
    has_s = available(edl, screen, p.start, p.end)
    has_c = available(edl, cam, p.start, p.end)
    if want in ("pip", "stack") and not (has_s and has_c):
        return "screen" if has_s else "cam" if has_c else "black"
    if want == "screen" and not has_s:
        return "cam" if has_c else "black"
    if want == "cam" and not has_c:
        return "screen" if has_s else "black"
    return want


def segment_graph(video: Video, edl: dict, p: Placed, q: Quality, words: list[dict] | None) -> tuple[Graph, str]:
    g = Graph()
    W, H, fps, n = q.width, q.height, q.fps, p.frames
    style = edl.get("style", {})
    screen, cam = source_of_role(edl, "screen"), source_of_role(edl, "camera")
    layout = resolve_layout(edl, p, screen, cam)

    def open_src(sid):
        src = edl["sources"][sid]
        path = video.path(src["path"] if q.name == "final" else src["proxy"])
        ss = p.start + src.get("offset", 0.0)
        return g.add_input(["-ss", f"{max(0.0, ss):.4f}", "-t", f"{p.dur + 1:.4f}"], path), src

    base = g.label("base")
    bg = edl["layout"].get("background", "black").replace("#", "0x")
    g.lines.append(f"color=c={bg}:s={W}x{H}:r={fps}:d={p.dur + 0.5:.4f},format=yuv420p[{base}]")
    cur = base

    def put(layer, x, y):
        nonlocal cur
        nxt = g.label("comp")
        g.lines.append(f"[{cur}][{layer}]overlay={x}:{y}:eof_action=repeat[{nxt}]")
        cur = nxt

    if layout in ("pip", "screen", "stack"):
        idx, src = open_src(screen)
        box = (0, 0, W, H) if layout != "stack" else (0, 0, W, media.even(H * edl["layout"]["stack"].get("split", 0.5)))
        lay = _layer(g, idx, p, q, src, box, "contain", "screen", edl, style)
        fw, fh = _fit(src["width"] if q.name == "final" else src["proxy_width"],
                      src["height"] if q.name == "final" else src["proxy_height"], box[2], box[3], "contain")
        put(lay, box[0] + (box[2] - fw) // 2, box[1] + (box[3] - fh) // 2)
    if layout in ("pip", "cam", "stack"):
        idx, src = open_src(cam)
        if layout == "pip":
            box = _pip_box(edl, q)
        elif layout == "stack":
            top = media.even(H * edl["layout"]["stack"].get("split", 0.5))
            box = (0, top, W, H - top)
        else:
            box = (0, 0, W, H)
        lay = _layer(g, idx, p, q, src, box, "cover", "cam", edl, style)
        radius = edl["layout"]["pip"].get("radius", 0)
        if layout == "pip" and radius:
            mask = _rounded_mask(video, box[2], box[3], radius)
            mi = g.add_input(["-loop", "1", "-framerate", str(fps), "-t", f"{p.dur + 0.5:.4f}"], mask)
            a, m = g.label("pa"), g.label("pm")
            g.lines.append(f"[{mi}:v]format=gray[{m}]")
            g.lines.append(f"[{lay}]format=yuva420p[{lay}a];[{lay}a][{m}]alphamerge[{a}]")
            lay = a
        put(lay, box[0], box[1])

    for ov in _clip(edl.get("overlays", []), p):
        path = video.path(ov["file"])
        dur = ov["_b"] - ov["_a"]
        nframes = max(1, round(dur * fps))
        clip_off = ov.get("clip_start", 0.0) + max(0.0, p.start - ov["start"])
        is_image = path.suffix.lower() in IMAGE_EXT
        on_end = ov.get("on_end", "cut")  # what a clip does when it runs out: cut, hold (last frame) or loop
        if is_image:
            oi = g.add_input([], path)
            # Decode the still once and repeat it in memory; -loop 1 would decode it again every frame.
            chain = [f"[{oi}:v]loop=loop={nframes}:size=1:start=0", f"setpts=N/({fps}*TB)"]
        else:
            loop = ["-stream_loop", "-1"] if on_end == "loop" else []
            oi = g.add_input([*loop, "-ss", f"{clip_off:.4f}", "-t", f"{dur + 0.1:.4f}"], path)
            chain = [f"[{oi}:v]setpts=PTS-STARTPTS", f"fps={fps}"]
            if on_end == "hold":
                chain.append(f"tpad=stop_mode=clone:stop_duration={dur + 0.1:.4f}")
        if ov.get("blurs"):
            # Blur in the asset's own pixels, before it is scaled into place.
            info = media.probe(path)
            iw_, ih_ = info["width"], info["height"]
            pre = g.label("ovb")
            g.lines.append(f"{','.join(chain)}[{pre}]")
            for bx0, by0, bw0, bh0 in ov["blurs"]:
                bx, by, bw, bh = _box(iw_ * bx0, ih_ * by0, iw_ * bw0, ih_ * bh0)
                bw, bh = media.even(min(bw, iw_ - bx)), media.even(min(bh, ih_ - by))
                pre = _pixelate(g, pre, bx, by, bw, bh)
            chain = [f"[{pre}]null"]
        x, y, w, h = ov.get("rect") or [0, 0, 1, 1]
        ow = media.even(W * w)
        oh = media.even(H * h) if h else -2
        fade = ov.get("fade", 0.2)
        fit = ov.get("fit")  # None: stretch to rect (or keep aspect when h is 0); cover; contain
        if fit == "cover" and oh != -2:
            chain += [f"scale={ow}:{oh}:force_original_aspect_ratio=increase", f"crop={ow}:{oh}"]
        elif fit == "contain" and oh != -2:
            chain += [f"scale={ow}:{oh}:force_original_aspect_ratio=decrease", "format=yuva420p",
                      f"pad={ow}:{oh}:(ow-iw)/2:(oh-ih)/2:color=black@0"]
        else:
            chain.append(f"scale={ow}:{oh}")
        if ov.get("motion") == "push" and oh != -2:
            # A slow push-in across the overlay's whole life, continued if it spans several segments.
            amount = ov.get("motion_amount", 0.05)
            life = max(0.1, ov["end"] - ov["start"])
            done = max(0.0, p.start - ov["start"])
            chain.append(f"zoompan=z='1+{amount}*({done:.4f}+on/{fps})/{life:.4f}'"
                         f":x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s={ow}x{oh}:fps={fps}")
        chain.append("format=yuva420p")
        fade_in, fade_out = ov.get("fade_in", fade), ov.get("fade_out", fade)
        if fade_in and ov["_from_start"]:
            chain.append(f"fade=t=in:st=0:d={fade_in}:alpha=1")
        if fade_out and ov["_to_end"]:
            chain.append(f"fade=t=out:st={max(0.0, dur - fade_out):.4f}:d={fade_out}:alpha=1")
        chain.append(f"setpts=PTS-STARTPTS+{ov['_a']:.4f}/TB")
        lab = g.label("ov")
        g.lines.append(f"{','.join(chain)}[{lab}]")
        nxt = g.label("comp")
        g.lines.append(f"[{cur}][{lab}]overlay={int(W * x)}:{int(H * y)}:eof_action=pass:"
                       f"enable='between(t,{ov['_a']:.4f},{ov['_b']:.4f})'[{nxt}]")
        cur = nxt

    cap = edl.get("captions", {})
    if cap.get("enabled") and words:
        evs = captions.events(words, p, cap.get("max_words", 5))
        if evs:
            track = captions.build(evs, cap, style, W, H, p.dur, video.sub("render", q.name, "captions"))
            ci = g.add_input(["-f", "concat", "-safe", "0"], track)
            lab, nxt = g.label("cap"), g.label("comp")
            g.lines.append(f"[{ci}:v]fps={fps},format=yuva420p[{lab}]")
            g.lines.append(f"[{cur}][{lab}]overlay=0:0:eof_action=repeat[{nxt}]")
            cur = nxt

    g.lines.append(f"[{cur}]trim=end_frame={n},setpts=PTS-STARTPTS,format=yuv420p[vout]")
    return g, layout


# ---------------------------------------------------------------------------
# Plan and run

@dataclass
class Job:
    placed: Placed
    key: str
    path: Path
    graph: Graph
    layout: str


def with_html(video: Video, edl: dict, q: Quality, log=print) -> dict:
    """Swap each "html" overlay's page for its video at this quality's size, rendering it if needed."""
    ovs = edl.get("overlays", [])
    if not any(o.get("html") for o in ovs):
        return edl
    from . import html
    out = [{**o, "file": video.rel(html.ensure(video, o, q.width, q.height, q.fps, log=log))} if o.get("html") else o
           for o in ovs]
    return {**edl, "overlays": out}


def plan(video: Video, edl: dict, q: Quality, words: list[dict] | None) -> list[Job]:
    edl = with_html(video, edl, q)
    folder = video.sub("render", q.name)
    jobs = []
    enc = encoder_args(q)
    for p in place(edl):
        g, layout = segment_graph(video, edl, p, q, words)
        key = hashlib.sha256(json.dumps([RENDER_VERSION, g.inputs, g.lines, g.deps, enc, p.frames],
                                        sort_keys=True).encode()).hexdigest()[:20]
        jobs.append(Job(p, key, folder / f"{key}.ts", g, layout))
    return jobs


def run_job(job: Job, q: Quality, prefix: list[str] | None) -> None:
    script = job.path.with_suffix(".filter")
    script.write_text(";\n".join(job.graph.lines) + "\n")
    tmp = job.path.with_name(job.path.stem + ".tmp.ts")
    args = [a for inp in job.graph.inputs for a in inp]
    try:
        media.ffmpeg(*args, media.filter_script_option(), str(script), "-map", "[vout]", "-an", *encoder_args(q),
                     "-f", "mpegts", tmp, prefix=prefix)
        os.replace(tmp, job.path)
    finally:
        tmp.unlink(missing_ok=True)


def render_audio(video: Video, edl: dict, placed: list[Placed], q: Quality) -> Path:
    path, off = audio.voice_track(video, edl)
    sr = 48000
    a = edl["audio"]
    music, sfx = a.get("music"), a.get("sfx") or []
    for m in ([music] if music else []) + sfx:
        if not video.path(m["file"]).exists():
            raise VeditError(f"audio bed {m['file']} is missing. Fix audio.music / audio.sfx in edl.json "
                             "(for a generated video: `vedit sound`, then `vedit build`).")
    beds = [[m.get("file"), media.fingerprint(video.path(m["file"])), {k: v for k, v in m.items() if k != "file"}]
            for m in ([music] if music else []) + sfx]
    key = hashlib.sha256(json.dumps([RENDER_VERSION, AUDIO_VERSION, media.fingerprint(path), off, [(p.start, p.frames) for p in placed],
                                     q.fps, a.get("target_lufs"), a.get("true_peak"), beds],
                                    sort_keys=True).encode()).hexdigest()[:20]
    folder = video.sub("render", "audio")
    out = folder / f"{key}.wav"
    if out.exists():
        return out
    samples = media.read_audio(path, sr)
    raw = folder / f"{key}.raw.wav"
    mixed = audio.assemble(samples, sr, off, placed)
    if music or sfx:
        bed = {**music, "samples": media.read_audio(video.path(music["file"]), sr, music.get("clip_start"))} \
            if music else None
        fx = [{**e, "samples": media.read_audio(video.path(e["file"]), sr)} for e in sfx]
        mixed = audio.mix_beds(mixed, sr, bed, fx)
    media.write_wav(raw, mixed, sr)
    audio.loudnorm(raw, out, a.get("target_lufs", -14.0), a.get("true_peak", -1.5))
    raw.unlink(missing_ok=True)
    return out


def status_path(video: Video, q: Quality) -> Path:
    return video.work / "render" / f"status_{q.name}.json"


def write_status(video: Video, q: Quality, **kw) -> None:
    write_json(status_path(video, q), {"quality": q.name, "updated": time.time(), **kw})


def mux(video: Video, edl: dict, q: Quality, jobs: list[Job], wav: Path) -> Path:
    folder = video.sub("render", q.name)
    lst = folder / "concat.txt"
    lines = ["ffconcat version 1.0"]
    for j in jobs:
        lines += [f"file '{j.path.resolve()}'", f"duration {j.placed.dur:.6f}"]
    lst.write_text("\n".join(lines) + "\n")
    video.out.mkdir(exist_ok=True)
    out = video.out / ("preview.mp4" if q.name == "preview" else "final.mp4")
    tmp = out.with_name(out.stem + ".tmp.mp4")
    tag = ["-tag:v", "hvc1"] if q.encoder == "hevc_vt" and q.name == "final" else []
    media.ffmpeg("-f", "concat", "-safe", "0", "-i", lst, "-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy", *tag,
                 "-c:a", "aac", "-b:a", "256k" if q.name == "final" else "128k", "-ac", "2",
                 "-movflags", "+faststart", tmp)
    os.replace(tmp, out)
    version = hashlib.sha256("".join(j.key for j in jobs).encode() + wav.name.encode()).hexdigest()[:12]
    write_json(video.out / f"{out.stem}.json", {
        "version": version, "file": out.name, "duration": jobs[-1].placed.out_end if jobs else 0,
        "fps": q.fps, "width": q.width, "height": q.height, "rendered": time.time(),
        "segments": [{"id": j.placed.id, "out_start": round(j.placed.out_start, 4), "out_end": round(j.placed.out_end, 4),
                      "start": j.placed.start, "end": round(j.placed.end, 4), "layout": j.layout} for j in jobs],
    })
    return out


def render(video: Video, edl: dict, q: Quality, jobs_n: int, prefix: list[str] | None, log=print) -> Path:
    from .transcribe import master_words
    if not edl["segments"]:
        raise VeditError("The EDL has no segments. Run `vedit rough` or add segments to edl.json.")
    try:
        words = master_words(video, edl)
    except VeditError:
        words = None
    jobs = plan(video, edl, q, words)
    todo = [j for j in jobs if not j.path.exists()]
    total = len(jobs)
    done = total - len(todo)
    log(f"{q.name}: {total} chunks, {done} cached, {len(todo)} to render ({q.width}x{q.height})")
    write_status(video, q, state="rendering", total=total, done=done)
    t0 = time.time()
    failed = []
    with ThreadPoolExecutor(max_workers=max(1, jobs_n)) as pool:
        futs = {pool.submit(run_job, j, q, prefix): j for j in todo}
        for f in as_completed(futs):
            j = futs[f]
            try:
                f.result()
                done += 1
                log(f"[{done:04d}/{total:04d}] {j.placed.id} {j.layout:6} {j.placed.dur:6.2f}s")
            except VeditError as e:
                failed.append((j.placed.id, str(e)))
                log(f"[----/{total:04d}] {j.placed.id} FAILED: {str(e).splitlines()[-1]}")
            write_status(video, q, state="rendering", total=total, done=done, failed=len(failed))
    if failed:
        write_status(video, q, state="failed", total=total, done=done, failed=len(failed),
                     errors=[{"id": i, "error": e[-2000:]} for i, e in failed])
        raise VeditError(f"{len(failed)} chunk(s) failed. First error:\n{failed[0][1]}")
    wav = render_audio(video, edl, [j.placed for j in jobs], q)
    out = mux(video, edl, q, jobs, wav)
    if q.name == "final":
        keep = {j.path.name for j in jobs}
        for f in video.sub("render", "final").glob("*.ts"):
            if f.name not in keep:
                f.unlink()
    write_status(video, q, state="done", total=total, done=total, output=video.rel(out), seconds=round(time.time() - t0, 1))
    log(f"wrote {video.rel(out)} in {time.time() - t0:.1f}s")
    return out


def watch(video: Video, q: Quality, jobs_n: int, prefix: list[str] | None, interval: float = 2.0) -> None:
    """Keep the render in step with edl.json. Runs until interrupted."""
    last = None
    print(f"watching {video.rel(video.edl_path)} for {q.name} renders (Ctrl-C to stop)")
    while True:
        try:
            stamp = video.edl_path.stat().st_mtime_ns
            if stamp != last:
                edl = video.load_edl()
                render(video, edl, q, jobs_n, prefix)
                last = stamp
        except VeditError as e:
            print(f"render paused: {str(e).splitlines()[0]}")
            last = video.edl_path.stat().st_mtime_ns
        time.sleep(interval)
