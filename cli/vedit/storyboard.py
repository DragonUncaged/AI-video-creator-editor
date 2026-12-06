"""Storyboard: still frames of every scene on one sheet, with the narration beside them.

It's the cheap checkpoint before a video is made. The user corrects the look, the words and the
order on stills, with only the free draft voice spent. Frames come from the animated page when
the script has one (`vedit html` renders just those times), otherwise from the preview.
"""
from __future__ import annotations

import textwrap
from pathlib import Path

from PIL import Image, ImageDraw

from . import captions, media
from .project import Video, VeditError, read_json


def times(start: float, end: float, n: int) -> list[float]:
    """n moments in a scene. The last sits just before the exit moves start, when most of it is on screen."""
    length = end - start
    if n == 1:
        return [round(start + 0.6 * length, 2)]
    a, b = start + 0.3 * length, end - min(0.5, 0.12 * length)
    return [round(a + (b - a) * k / (n - 1), 2) for k in range(n)]


def make(video: Video, per_scene: int = 2, log=print) -> Path:
    table = video.work / "scenes.json"
    if not table.exists():
        raise VeditError("No timing yet. Run the free draft voice and a build first: "
                         "vedit voice --provider say (or silent), then vedit build --provider say.")
    scenes = read_json(table)["scenes"]
    sp = video.dir / "script.json"
    script = read_json(sp) if sp.exists() else {}
    say = {sc.get("id"): sc.get("say", "") for sc in script.get("scenes", [])}
    page = (script.get("html") or {}).get("page")
    edl = video.load_edl()
    pw, ph = edl["preview"]["width"], edl["preview"]["height"]
    out_dir = video.out / "storyboard"
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.png"):
        old.unlink()

    shots = [(sc, t) for sc in scenes for t in times(sc["start"], sc["end"], per_scene)]
    files: dict[float, Path] = {}
    if page:
        from . import html
        o = edl["output"]
        total = max(s["end"] for s in scenes)
        dw = html.DESIGN_WIDTH if o["height"] > o["width"] else 1920
        html.render(video.path(page), out_dir / "frame", pw, ph, o["fps"], total, html.timeline_data(video), dw,
                    frames=[t for _, t in shots], log=lambda *_: None)
        files = {t: out_dir / f"frame.{t:06.2f}.png" for _, t in shots}
    else:
        preview = video.out / "preview.mp4"
        if not preview.exists():
            raise VeditError("No animated page and no preview to take frames from. Run `vedit preview` first.")
        for _, t in shots:
            files[t] = media.extract_frame(preview, t, out_dir / f"frame.{t:06.2f}.png", width=pw)

    # One row per scene: number, id, time and narration on the left, its frames to the right.
    portrait = ph > pw
    tw = 300 if portrait else 480
    th = round(tw * ph / pw)
    text_w, pad = 560, 24
    row_h = th + pad
    sheet = Image.new("RGB", (pad + text_w + per_scene * (tw + pad), pad + len(scenes) * row_h), (18, 20, 26))
    d = ImageDraw.Draw(sheet)
    f_head, f_body = captions.font(None, 30, bold=True), captions.font(None, 24, bold=False)
    for i, sc in enumerate(scenes):
        y = pad + i * row_h
        d.text((pad, y), f"{i + 1}. {sc['id']}", font=f_head, fill=(255, 210, 63))
        d.text((pad, y + 44), f"{sc['start']:.1f}s to {sc['end']:.1f}s", font=f_body, fill=(141, 154, 194))
        lines = textwrap.wrap(say.get(sc["id"], ""), 38)
        for k, line in enumerate(lines[: max(1, (th - 100) // 32)]):
            d.text((pad, y + 90 + k * 32), line, font=f_body, fill=(238, 243, 255))
        for k, t in enumerate(times(sc["start"], sc["end"], per_scene)):
            x = pad + text_w + k * (tw + pad)
            sheet.paste(Image.open(files[t]).convert("RGB").resize((tw, th), Image.LANCZOS), (x, y))
            d.text((x + 8, y + th - 34), f"{t:.1f}s", font=f_body, fill=(255, 210, 63))
    path = video.out / "storyboard.png"
    sheet.save(path)
    log(f"storyboard: {len(scenes)} scenes, {len(shots)} frames -> {video.rel(path)} (frames in {video.rel(out_dir)}/)")
    return path
