"""Burned-in captions, drawn with Pillow (this ffmpeg build has no libass or drawtext).

Each segment gets a list of caption events. Every event is one transparent PNG at output size,
and an ffconcat file plays them back as a single overlay stream.
"""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .edl import Placed
from .project import VeditError
from .transcribe import is_filler

FONT_DIRS = [Path.home() / "Library/Fonts", Path("/Library/Fonts"), Path("/System/Library/Fonts"),
             Path("/System/Library/Fonts/Supplemental")]
DEFAULT_FAMILY = "/System/Library/Fonts/HelveticaNeue.ttc"
# First file that exists wins. macOS, then common Linux and Windows locations.
FALLBACK_BOLD = ["/System/Library/Fonts/Supplemental/Arial Bold.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
                 "C:/Windows/Fonts/arialbd.ttf"]
FALLBACK_REGULAR = ["/System/Library/Fonts/Supplemental/Arial.ttf",
                    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/TTF/DejaVuSans.ttf",
                    "C:/Windows/Fonts/arial.ttf"]
MONO_FALLBACK = ["/System/Library/Fonts/Menlo.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
                 "/usr/share/fonts/TTF/DejaVuSansMono.ttf", "C:/Windows/Fonts/consola.ttf"]
FONT_DIRS += [Path("/usr/share/fonts"), Path.home() / ".local/share/fonts", Path("C:/Windows/Fonts")]


def _first(paths: list[str]) -> str | None:
    return next((p for p in paths if Path(p).exists()), None)


def _find_file(name: str) -> str | None:
    p = Path(name).expanduser()
    if p.is_file():
        return str(p)
    frag = name.lower().replace(" ", "")
    fonts = [f for d in FONT_DIRS if d.is_dir()
             for f in sorted(d.rglob("*") if str(d).startswith("/usr") else d.iterdir())
             if f.suffix.lower() in (".ttf", ".otf", ".ttc")]
    # An exact name beats a partial one: "Avenir Next" is Avenir Next.ttc, not Avenir Next Condensed.ttc.
    for f in fonts:
        if f.stem.lower().replace(" ", "") == frag:
            return str(f)
    for f in fonts:
        if frag in f.name.lower().replace(" ", ""):
            return str(f)
    if frag == "menlo":
        return _first(MONO_FALLBACK)
    return None


@lru_cache(maxsize=None)
def resolve_font(spec: str | None, bold: bool = True) -> tuple[str, int]:
    """(path, face index) for a spec like 'CentraNo2-Bold', 'Avenir Next:Demi Bold' or a file path.

    The part after ':' picks a face inside a .ttc collection. Without it, Bold or Regular is used.
    """
    name, _, style = (spec or "").partition(":")
    path = _find_file(name) if name else None
    if not path:
        path = DEFAULT_FAMILY if Path(DEFAULT_FAMILY).exists() else _first(FALLBACK_BOLD if bold else FALLBACK_REGULAR)
    if not path:
        raise VeditError("No usable font found. Install DejaVu (apt install fonts-dejavu-core) or set style.font "
                         "in edl.json to a .ttf file.")
    if not path.lower().endswith(".ttc"):
        return path, 0
    want = (style or ("Bold" if bold else "Regular")).lower()
    for i in range(48):
        try:
            face = ImageFont.truetype(path, 12, index=i)
        except OSError:
            break
        if face.getname()[1].lower() == want:
            return path, i
    return path, 0


def find_font(name: str | None, bold: bool = True) -> str:
    return resolve_font(name, bold)[0]


def font(name: str | None, size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    path, index = resolve_font(name, bold)
    return ImageFont.truetype(path, size, index=index)


def events(words: list[dict], p: Placed, max_words: int, max_gap: float = 0.35) -> list[dict]:
    """Caption events for one segment, in segment-relative seconds. One event per spoken word,
    each showing its whole group with that word marked active."""
    inside = [w for w in words if w.get("type") != "event" and not is_filler(w["w"])
              and p.start <= (w["s"] + w["e"]) / 2 < p.end]
    groups, cur = [], []
    for w in inside:
        if cur and (len(cur) >= max_words or w["s"] - cur[-1]["e"] > max_gap or cur[-1]["w"][-1:] in ".?!"):
            groups.append(cur)
            cur = []
        cur.append(w)
    if cur:
        groups.append(cur)
    out = []
    for gi, g in enumerate(groups):
        texts = [w["w"] for w in g]
        nxt = groups[gi + 1][0]["s"] if gi + 1 < len(groups) else p.end
        group_end = min(nxt if nxt - g[-1]["e"] < 0.5 else g[-1]["e"] + 0.2, p.end)
        for j, w in enumerate(g):
            t0 = max(0.0, (g[0]["s"] if j == 0 else w["s"]) - p.start)
            t1 = min(p.dur, ((g[j + 1]["s"] if j + 1 < len(g) else group_end) - p.start))
            if t1 - t0 > 0.02:
                out.append({"t0": round(t0, 3), "t1": round(t1, 3), "words": texts, "active": j})
    return out


def _wrap(draw, words, fnt, max_w, space):
    lines, cur = [], []
    for i, w in enumerate(words):
        trial = cur + [(i, w)]
        width = sum(draw.textlength(x, font=fnt) for _, x in trial) + space * (len(trial) - 1)
        if cur and width > max_w:
            lines.append(cur)
            cur = [(i, w)]
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


def render_png(ev: dict | None, cfg: dict, style: dict, w: int, h: int, path: Path) -> None:
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if ev:
        draw = ImageDraw.Draw(img)
        size = max(12, int(cfg.get("size", 0.045) * h))
        fnt = font(cfg.get("font") or style.get("font"), size)
        words = [x.upper() if cfg.get("uppercase") else x for x in ev["words"]]
        space = draw.textlength(" ", font=fnt)
        lines = _wrap(draw, words, fnt, w * 0.86, space)
        stroke = max(2, size // 9)
        line_h = int(size * 1.18)
        y = int(cfg.get("position", 0.86) * h) - line_h * len(lines) // 2
        base, accent = cfg.get("color", "#FFFFFF"), style.get("accent", "#FFD400")
        for line in lines:
            width = sum(draw.textlength(x, font=fnt) for _, x in line) + space * (len(line) - 1)
            x = (w - width) / 2
            for i, word in line:
                fill = accent if i == ev["active"] else base
                draw.text((x, y), word, font=fnt, fill=fill, stroke_width=stroke, stroke_fill=(0, 0, 0, 255))
                x += draw.textlength(word, font=fnt) + space
            y += line_h
    img.save(path, optimize=False, compress_level=3)


def build(evs: list[dict], cfg: dict, style: dict, w: int, h: int, dur: float, folder: Path) -> Path:
    """Write the PNGs and an ffconcat timeline covering [0, dur]. Returns the ffconcat path."""
    folder.mkdir(parents=True, exist_ok=True)
    blank = folder / f"blank_{w}x{h}.png"
    if not blank.exists():
        render_png(None, cfg, style, w, h, blank)
    entries, t = [], 0.0
    for ev in evs:
        if ev["t0"] > t + 1e-3:
            entries.append((blank, ev["t0"] - t))
        key = hashlib.sha1(json.dumps([ev["words"], ev["active"], cfg, style, w, h], sort_keys=True).encode()).hexdigest()[:16]
        png = folder / f"cap_{key}.png"
        if not png.exists():
            render_png(ev, cfg, style, w, h, png)
        entries.append((png, ev["t1"] - max(ev["t0"], t)))
        t = ev["t1"]
    if dur > t + 1e-3:
        entries.append((blank, dur - t))
    lines = ["ffconcat version 1.0"]
    for png, d in entries:
        lines += [f"file '{png.resolve()}'", f"duration {max(d, 0.001):.4f}"]
    lines.append(f"file '{entries[-1][0].resolve()}'")
    key = hashlib.sha1("\n".join(lines).encode()).hexdigest()[:16]
    out = folder / f"track_{key}.ffconcat"
    out.write_text("\n".join(lines) + "\n")
    return out


def srt(words: list[dict], placed: list[Placed], max_words: int = 7) -> str:
    """Output-timeline SRT for uploading as YouTube captions."""
    def ts(t):
        ms = int(round(t * 1000))
        hh, rem = divmod(ms, 3600_000)
        mm, rem = divmod(rem, 60_000)
        ss, ms = divmod(rem, 1000)
        return f"{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}"

    blocks, n = [], 1
    for p in placed:
        evs = events(words, p, max_words)
        seen = set()
        for ev in evs:
            key = tuple(ev["words"])
            if key in seen:
                continue
            seen.add(key)
            span = [e for e in evs if tuple(e["words"]) == key]
            t0, t1 = p.out_start + span[0]["t0"], p.out_start + span[-1]["t1"]
            blocks.append(f"{n}\n{ts(t0)} --> {ts(t1)}\n{' '.join(ev['words'])}\n")
            n += 1
    return "\n".join(blocks)
