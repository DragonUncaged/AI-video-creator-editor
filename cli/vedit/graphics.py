"""Motion-graphics frames for generated videos, drawn with Pillow at output resolution.

Each scene type returns a list of "states": full-frame images that build up over the scene
(a bullet appears, a flow step lights up, the next code lines type in). The scene builder
places each state as an overlay starting at its cue, so the renderer crossfades between them.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .captions import font

MONO = "Menlo"


@dataclass
class Look:
    w: int
    h: int
    accent: str
    bg: str
    fg: str
    muted: str
    panel: str
    heading_font: str | None
    body_font: str | None
    area_bottom: float  # fraction of height content may use (leaves room for captions)

    @property
    def u(self) -> int:
        return min(self.w, self.h)

    @property
    def portrait(self) -> bool:
        return self.h > self.w

    @property
    def margin(self) -> int:
        return int(self.w * (0.08 if not self.portrait else 0.07))


def look_from(edl: dict) -> Look:
    st = edl.get("style", {})
    o = edl["output"]
    caps = edl.get("captions", {})
    bottom = min(0.95, caps.get("position", 0.88) - 0.08) if caps.get("enabled") else 0.92
    # Defaults match taste/brand.md. edl.json "style" overrides each one.
    return Look(o["width"], o["height"], st.get("accent", "#FFD400"), st.get("background", "#0E0F12"),
                st.get("foreground", "#F4F4F5"), st.get("muted", "#9BA1AC"), st.get("panel", "#1A1C22"),
                st.get("font"), st.get("body_font"), bottom)


def _rgb(hexs: str) -> tuple[int, int, int]:
    h = hexs.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def background(lk: Look) -> Image.Image:
    """Background colour with a soft light falloff from the top-left, so flat frames don't look dead."""
    base = np.array(_rgb(lk.bg), dtype=np.float32)
    yy, xx = np.mgrid[0:lk.h, 0:lk.w].astype(np.float32)
    d = np.sqrt((xx / lk.w) ** 2 + (yy / lk.h) ** 2) / np.sqrt(2)
    lift = (1 - d) * 10.0
    arr = np.clip(base[None, None, :] + lift[..., None], 0, 255).astype(np.uint8)
    return Image.fromarray(arr, "RGB")


def _f(lk: Look, kind: str, scale: float) -> ImageFont.FreeTypeFont:
    size = max(10, int(lk.u * scale))
    if kind == "mono":
        return font(MONO, size, bold=False)
    if kind == "heading":
        return font(lk.heading_font, size, bold=True)
    return font(lk.body_font, size, bold=False)


def wrap(draw: ImageDraw.ImageDraw, text: str, fnt, max_w: float) -> list[str]:
    lines, cur = [], ""
    for word in str(text).split():
        trial = f"{cur} {word}".strip()
        if cur and draw.textlength(trial, font=fnt) > max_w:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines or [""]


def _text_block(draw, xy, text, fnt, fill, max_w, spacing=1.18) -> int:
    """Draw wrapped text; returns the y below it."""
    x, y = xy
    line_h = int(fnt.size * spacing)
    for line in wrap(draw, text, fnt, max_w):
        draw.text((x, y), line, font=fnt, fill=fill)
        y += line_h
    return y


def _kicker(draw, lk: Look, x, y, text) -> int:
    fnt = _f(lk, "heading", 0.026)
    draw.text((x, y), str(text).upper(), font=fnt, fill=lk.accent)
    return y + int(fnt.size * 1.9)


def _heading(draw, lk: Look, text: str, kicker: str | None = None) -> int:
    x, y = lk.margin, int(lk.h * (0.10 if not lk.portrait else 0.08))
    if kicker:
        y = _kicker(draw, lk, x, y, kicker)
    bar_h = int(lk.u * 0.06)
    draw.rectangle([x, y + int(bar_h * 0.18), x + max(4, lk.u // 180), y + bar_h], fill=lk.accent)
    return _text_block(draw, (x + int(lk.u * 0.025), y), text, _f(lk, "heading", 0.062), lk.fg,
                       lk.w - 2 * lk.margin) + int(lk.u * 0.04)


# ---------------------------------------------------------------------------
# Scene types. Each returns a list of images (states).

def title(lk: Look, v: dict) -> list[Image.Image]:
    img = background(lk)
    d = ImageDraw.Draw(img)
    x = lk.margin
    tf = _f(lk, "heading", 0.085 if not lk.portrait else 0.1)
    sf = _f(lk, "body", 0.036 if not lk.portrait else 0.045)
    max_w = lk.w - 2 * lk.margin
    t_lines = wrap(d, v.get("title", ""), tf, max_w)
    s_lines = wrap(d, v.get("subtitle", ""), sf, max_w) if v.get("subtitle") else []
    kf = _f(lk, "heading", 0.026)
    block = (int(kf.size * 1.9) if v.get("kicker") else 0) + len(t_lines) * int(tf.size * 1.08) \
        + (int(lk.u * 0.05) + len(s_lines) * int(sf.size * 1.3) if s_lines else 0)
    y = int((lk.h * lk.area_bottom - block) / 2)
    if v.get("kicker"):
        y = _kicker(d, lk, x, y, v["kicker"])
    for line in t_lines:
        d.text((x, y), line, font=tf, fill=lk.fg)
        y += int(tf.size * 1.08)
    y += int(lk.u * 0.025)
    d.rectangle([x, y, x + int(lk.u * 0.12), y + max(4, lk.u // 140)], fill=lk.accent)
    y += int(lk.u * 0.025)
    for line in s_lines:
        d.text((x, y), line, font=sf, fill=lk.muted)
        y += int(sf.size * 1.3)
    return [img]


def bullets(lk: Look, v: dict) -> list[Image.Image]:
    """Items build up one at a time. The newest is bright with an accent dot; earlier ones dim.

    Every state uses the final layout, centred in the free space, so nothing shifts as items appear.
    """
    items = [it["text"] if isinstance(it, dict) else str(it) for it in v.get("items", [])]
    bf = _f(lk, "body", 0.05 if not lk.portrait else 0.058)
    x0 = lk.margin + int(lk.u * 0.025)
    tx = x0 + int(bf.size * 0.9)
    max_w = lk.w - lk.margin - tx
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    gap, line_h = int(bf.size * 0.75), int(bf.size * 1.25)
    heights = [len(wrap(probe, t, bf, max_w)) * line_h for t in items]
    top = _heading(probe, lk, v["heading"], v.get("kicker")) if v.get("heading") else int(lk.h * 0.1)
    block = sum(heights) + gap * max(0, len(items) - 1)
    y0 = top + max(0, int((lk.h * lk.area_bottom - top - block) / 2.4))
    states = []
    first = 0 if v.get("heading") else 1
    for k in range(first, len(items) + 1):
        img = background(lk)
        d = ImageDraw.Draw(img)
        if v.get("heading"):
            _heading(d, lk, v["heading"], v.get("kicker"))
        y = y0
        for i, text in enumerate(items[:k]):
            newest = i == k - 1
            dot_r = int(bf.size * 0.17)
            cy = y + int(bf.size * 0.62)
            d.ellipse([x0, cy - dot_r, x0 + 2 * dot_r, cy + dot_r], fill=lk.accent if newest else lk.muted)
            _text_block(d, (tx, y), text, bf, lk.fg if newest else lk.muted, max_w, 1.25)
            y += heights[i] + gap
        states.append(img)
    return states


def quote(lk: Look, v: dict) -> list[Image.Image]:
    img = background(lk)
    d = ImageDraw.Draw(img)
    qf = _f(lk, "heading", 0.058 if not lk.portrait else 0.065)
    mark = _f(lk, "heading", 0.2)
    x = lk.margin
    lines = wrap(d, v.get("text", ""), qf, lk.w - 2 * lk.margin)
    block = len(lines) * int(qf.size * 1.2) + int(lk.u * 0.12)
    y = max(int(lk.h * 0.08), int((lk.h * lk.area_bottom - block) / 2))
    d.text((x - int(mark.size * 0.05), y - int(mark.size * 0.45)), "“", font=mark, fill=lk.accent)
    y += int(mark.size * 0.35)
    for line in lines:
        d.text((x, y), line, font=qf, fill=lk.fg)
        y += int(qf.size * 1.2)
    if v.get("by"):
        d.text((x, y + int(lk.u * 0.03)), f"— {v['by']}", font=_f(lk, "body", 0.032), fill=lk.muted)
    return [img]


def stat(lk: Look, v: dict) -> list[Image.Image]:
    img = background(lk)
    d = ImageDraw.Draw(img)
    vf = _f(lk, "heading", 0.24 if not lk.portrait else 0.3)
    lf = _f(lk, "heading", 0.05)
    cf = _f(lk, "body", 0.032)
    x = lk.margin
    y = int(lk.h * lk.area_bottom * 0.5 - vf.size * 0.75)
    d.text((x, y), str(v.get("value", "")), font=vf, fill=lk.accent)
    y += int(vf.size * 1.1)
    y = _text_block(d, (x, y), v.get("label", ""), lf, lk.fg, lk.w - 2 * lk.margin)
    if v.get("context"):
        _text_block(d, (x, y + int(lk.u * 0.015)), v["context"], cf, lk.muted, lk.w - 2 * lk.margin)
    return [img]


def _arrow(d, a, b, color, width):
    d.line([a, b], fill=color, width=width)
    import math
    ang = math.atan2(b[1] - a[1], b[0] - a[0])
    s = width * 3.2
    p1 = (b[0] - s * math.cos(ang - 0.45), b[1] - s * math.sin(ang - 0.45))
    p2 = (b[0] - s * math.cos(ang + 0.45), b[1] - s * math.sin(ang + 0.45))
    d.polygon([b, p1, p2], fill=color)


def flow(lk: Look, v: dict) -> list[Image.Image]:
    """Boxes joined by arrows. Steps light up one at a time; the newest is accent-filled."""
    steps = [s["text"] if isinstance(s, dict) else str(s) for s in v.get("steps", [])]
    n = len(steps)
    states = []
    sf = _f(lk, "heading", 0.034 if n <= 4 else 0.028)
    for k in range(1, n + 1):
        img = background(lk)
        d = ImageDraw.Draw(img)
        top = _heading(d, lk, v["heading"], v.get("kicker")) if v.get("heading") else int(lk.h * 0.12)
        avail_w, avail_h = lk.w - 2 * lk.margin, lk.h * lk.area_bottom - top
        vertical = lk.portrait or n > 6
        gap = int(lk.u * (0.06 if not vertical else 0.035))
        if vertical:
            bw = int(min(avail_w, lk.u * 0.8))
            bh = int(min(lk.u * 0.13, (avail_h - gap * (n - 1)) / n))
            x0 = int((lk.w - bw) / 2)
            boxes = [(x0, int(top + i * (bh + gap)), bw, bh) for i in range(n)]
        else:
            bw = int((avail_w - gap * (n - 1)) / n)
            bh = int(min(lk.u * 0.2, bw * 0.7))
            y0 = int(top + (avail_h - bh) / 2)
            boxes = [(lk.margin + i * (bw + gap), y0, bw, bh) for i in range(n)]
        lw = max(3, lk.u // 360)
        for i, ((x, y, bw_, bh_), text) in enumerate(zip(boxes, steps)):
            if i + 1 < n:
                nx, ny, _, _ = boxes[i + 1]
                if vertical:
                    a, b = (x + bw_ // 2, y + bh_ + lw * 2), (x + bw_ // 2, ny - lw * 2)
                else:
                    a, b = (x + bw_ + lw * 2, y + bh_ // 2), (nx - lw * 2, y + bh_ // 2)
                _arrow(d, a, b, lk.accent if i + 1 < k else lk.panel, lw)
            r = int(min(bw_, bh_) * 0.14)
            if i < k - 1:
                d.rounded_rectangle([x, y, x + bw_, y + bh_], r, fill=lk.panel, outline=lk.muted, width=lw)
                color = lk.fg
            elif i == k - 1:
                d.rounded_rectangle([x, y, x + bw_, y + bh_], r, fill=lk.accent)
                color = lk.bg
            else:
                d.rounded_rectangle([x, y, x + bw_, y + bh_], r, outline=lk.panel, width=lw)
                color = lk.muted
            lines = wrap(d, text, sf, bw_ * 0.84)
            lh = int(sf.size * 1.15)
            ty = y + (bh_ - lh * len(lines)) / 2
            for line in lines:
                tw = d.textlength(line, font=sf)
                d.text((x + (bw_ - tw) / 2, ty), line, font=sf, fill=color)
                ty += lh
        states.append(img)
    return states


def code(lk: Look, v: dict) -> list[Image.Image]:
    """An editor panel. Lines type in group by group; `highlight` lines get an accent wash."""
    from pygments import lex
    from pygments.lexers import TextLexer, get_lexer_by_name
    from pygments.styles import get_style_by_name

    src = str(v.get("code", "")).rstrip("\n").expandtabs(4)
    lines = src.split("\n")
    try:
        lexer = get_lexer_by_name(v.get("language", "text"))
    except Exception:
        lexer = TextLexer()
    style = get_style_by_name("github-dark")
    colors = {}
    for tok, st in style:
        if st["color"]:
            colors[tok] = "#" + st["color"]
    tokens: list[list[tuple[str, str]]] = [[]]
    for tok, val in lex(src, lexer):
        t = tok
        while t not in colors and t.parent:
            t = t.parent
        color = colors.get(t, lk.fg)
        parts = val.split("\n")
        for j, part in enumerate(parts):
            if j:
                tokens.append([])
            if part:
                tokens[-1].append((part, color))
    steps = max(1, min(int(v.get("reveal_steps", min(len(lines), 6))), len(lines)))
    reveal = v.get("reveal", "lines") != "all"
    counts = [round(len(lines) * (s + 1) / steps) for s in range(steps)] if reveal else [len(lines)]
    highlight = set(v.get("highlight", []))
    states = []
    for shown in counts:
        img = background(lk)
        d = ImageDraw.Draw(img)
        top = _heading(d, lk, v["heading"], v.get("kicker")) if v.get("heading") else int(lk.h * 0.1)
        px, pw = lk.margin, lk.w - 2 * lk.margin
        avail = int(lk.h * lk.area_bottom - top)
        max_chars = max(len(ln) for ln in lines) + 6
        size = min(lk.u * 0.042, (pw * 0.9) / (max_chars * 0.6), (avail * 0.8) / (len(lines) * 1.45 + 2))
        mf = font(MONO, max(10, int(size)), bold=False)
        line_h = int(mf.size * 1.45)
        ph = min(avail, int(lk.u * 0.075) + line_h * len(lines) + int(lk.u * 0.04))
        py = top + (avail - ph) // 3
        r = int(lk.u * 0.014)
        d.rounded_rectangle([px, py, px + pw, py + ph], r, fill=lk.panel, outline="#2A2D35", width=max(2, lk.u // 600))
        dot = int(lk.u * 0.008)
        for i, c in enumerate(("#FF5F57", "#FEBC2E", "#28C840")):
            cx = px + int(lk.u * 0.03) + i * dot * 3
            d.ellipse([cx, py + int(lk.u * 0.025), cx + 2 * dot, py + int(lk.u * 0.025) + 2 * dot], fill=c)
        if v.get("filename"):
            ff = _f(lk, "body", 0.02)
            tw = d.textlength(v["filename"], font=ff)
            d.text((px + (pw - tw) / 2, py + int(lk.u * 0.02)), v["filename"], font=ff, fill=lk.muted)
        y = py + int(lk.u * 0.075)
        num_w = d.textlength(f"{len(lines):>3} ", font=mf)
        for i, toks in enumerate(tokens[:shown]):
            if i + 1 in highlight:
                d.rectangle([px + 2, y - int(line_h * 0.12), px + pw - 2, y + int(line_h * 0.88)], fill="#2A2716")
            x = px + int(lk.u * 0.03)
            d.text((x, y), f"{i + 1:>3} ", font=mf, fill="#4B4F5A")
            x += num_w
            for text, color in toks:
                d.text((x, y), text, font=mf, fill=color)
                x += d.textlength(text, font=mf)
            y += line_h
        states.append(img)
    return states


def placeholder(lk: Look, v: dict) -> list[Image.Image]:
    img = background(lk)
    d = ImageDraw.Draw(img)
    m = lk.margin
    box = [m, int(lk.h * 0.12), lk.w - m, int(lk.h * lk.area_bottom)]
    step = int(lk.u * 0.02)
    lw = max(3, lk.u // 400)
    for x in range(box[0], box[2], step * 2):
        d.line([x, box[1], min(x + step, box[2]), box[1]], fill=lk.muted, width=lw)
        d.line([x, box[3], min(x + step, box[2]), box[3]], fill=lk.muted, width=lw)
    for y in range(box[1], box[3], step * 2):
        d.line([box[0], y, box[0], min(y + step, box[3])], fill=lk.muted, width=lw)
        d.line([box[2], y, box[2], min(y + step, box[3])], fill=lk.muted, width=lw)
    x, y = box[0] + int(lk.u * 0.04), box[1] + int(lk.u * 0.04)
    y = _kicker(d, lk, x, y, v.get("label", "AI clip pending"))
    _text_block(d, (x, y), v.get("text", ""), _f(lk, "body", 0.036), lk.muted, box[2] - x - int(lk.u * 0.04), 1.3)
    return [img]


TYPES = {"title": title, "bullets": bullets, "quote": quote, "stat": stat, "flow": flow, "code": code,
         "placeholder": placeholder}


def render_states(kind: str, spec: dict, lk: Look, folder: Path, scene_id: str) -> list[Path]:
    """Render (or reuse) the state images for one scene. Returns their paths in order."""
    key = hashlib.sha256(json.dumps([kind, spec, lk.__dict__, "g1"], sort_keys=True, default=str).encode()).hexdigest()[:14]
    folder.mkdir(parents=True, exist_ok=True)
    existing = sorted(folder.glob(f"{scene_id}_{key}_*.png"))
    if existing:
        return existing
    paths = []
    for i, img in enumerate(TYPES[kind](lk, spec)):
        p = folder / f"{scene_id}_{key}_{i:02d}.png"
        img.save(p, compress_level=3)
        paths.append(p)
    return paths
