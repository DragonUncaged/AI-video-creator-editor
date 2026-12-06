"""Covers and thumbnails: one picture and a short title, laid out for each place a video is shown.

`vedit cover` reads cover.json in the video folder, writing a starter one the first time, and makes:

  out/cover.jpg        2160x3840, the 9:16 cover: the Shorts thumbnail, Instagram's cover_url and the
                       Facebook reel thumbnail
  out/thumbnail.jpg    3840x2160, the 16:9 YouTube thumbnail
  out/cover-sheet.png  both, the crops Instagram shows (3:4 grid, 1:1 feed) and phone sizes, for review

Both stay under 2 MB, which every platform accepts (YouTube's Movies category is the tightest).
The title sits in the cover's centre square, the one area every crop keeps.

The picture is a frame of the animated page with its headline, cards and captions hidden, a frame
of the final video (or the preview), or an image the user gives. templates/cover/index.html lays it
out with the video's theme, so the cover matches the video. Free, local and the same on every run.

cover.json:
  title   the words on the cover. A word starting with * gets the accent colour: "Is *RSA* dead?"
  kicker  a small label above the title, or ""
  at      seconds into the video, or a scene id (60% of the way through that scene)
  image   a picture to use instead of a frame, relative to the video folder
  focus   [x, y] from 0 to 1: the point of the picture to keep in view
  zoom    1 fills the frame; more crops in
  accent  a theme colour name (yellow, cyan, red...) or a CSS colour
  labels  keep the animated page's 3D labels in the picture
  theme   CSS variables, on top of script.json's html.theme
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from PIL import Image, ImageDraw

from . import captions, media
from .project import Video, VeditError, read_json, repo_root

# name: CSS layout size, pixel scale. The layout is designed at 1080 or 1280 CSS px across.
SIZES = {"cover": ((1080, 1920), 2), "thumbnail": ((1280, 720), 3)}
MAX_BYTES = 2_000_000
# The explainer template's page furniture. A cover keeps only the stage.
HIDE = [".chrome", ".head", ".cards", ".caption", ".honesty"]


def _scenes(video: Video) -> list[dict]:
    t = video.work / "scenes.json"
    return read_json(t)["scenes"] if t.exists() else []


def _script(video: Video) -> dict:
    sp = video.dir / "script.json"
    return read_json(sp) if sp.exists() else {}


def starter(video: Video) -> dict:
    scenes = _scenes(video)
    page = (_script(video).get("html") or {}).get("page")
    return {
        "title": video.load_edl().get("title") or video.dir.name.split("-", 3)[-1].replace("-", " "),
        "kicker": "",
        "at": scenes[len(scenes) // 2]["id"] if scenes else None,
        "focus": [0.5, 0.41] if page else [0.5, 0.5],  # the explainer stage sits at 41% of the height
        "zoom": 1.0,
        "accent": "yellow",
        "labels": False,
    }


def load(video: Video) -> tuple[dict, bool]:
    """cover.json, and whether it was just created."""
    path = video.dir / "cover.json"
    if path.exists():
        return {**starter(video), **read_json(path)}, False
    cfg = starter(video)
    path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
    return cfg, True


def _time(video: Video, at, duration: float) -> float:
    if isinstance(at, (int, float)):
        if not 0 <= at <= duration:
            raise VeditError(f"cover.json at={at} is outside the video (0 to {duration:.1f}s)")
        return float(at)
    scenes = _scenes(video)
    if at is None:
        return round(duration * 0.3, 2)
    for sc in scenes:
        if sc["id"] == at:
            return round(sc["start"] + 0.6 * (sc["end"] - sc["start"]), 2)
    raise VeditError(f"cover.json at={at!r} is not a scene id. Scenes: {', '.join(s['id'] for s in scenes) or 'none'}")


def picture(video: Video, cfg: dict, work: Path, log=print) -> Path:
    """The picture the cover is built on: the given image, a clean page frame, or a video frame."""
    if cfg.get("image"):
        src = video.path(cfg["image"])
        if not src or not src.is_file():
            raise VeditError(f"cover.json image {cfg['image']} not found")
        return src
    edl = video.load_edl()
    page = (_script(video).get("html") or {}).get("page")
    if page:
        from . import html
        scenes = _scenes(video)
        if not scenes:
            raise VeditError("No timing yet for the page. Run the draft voice and `vedit build` first.")
        duration = max(s["end"] for s in scenes)
        t = _time(video, cfg.get("at"), duration)
        o = edl["output"]
        dw = html.DESIGN_WIDTH if o["height"] > o["width"] else 1920
        hide = cfg.get("hide", HIDE + ([] if cfg.get("labels") else ["#labels"]))
        css = ", ".join(hide) + " { display: none !important; }" if hide else None
        html.render(video.path(page), work / "frame", o["width"], o["height"], o["fps"], duration,
                    html.timeline_data(video), dw, frames=[t], css=css, log=lambda *_: None)
        log(f"picture: {page} at {t:.2f}s, page text hidden")
        return work / f"frame.{t:06.2f}.png"
    src = next((p for p in (video.out / "final.mp4", video.out / "preview.mp4") if p.exists()), None)
    if not src:
        raise VeditError("Nothing to take a picture from: no animated page, no out/final.mp4 or out/preview.mp4, "
                         "and no image in cover.json.")
    if src.name == "preview.mp4":
        log("picture: from the 720p preview. Render the final first for a sharper cover.")
    t = _time(video, cfg.get("at"), media.probe(src)["duration"])
    return media.extract_frame(src, t, work / f"frame.{t:06.2f}.png")


def compose(src: Path, cfg: dict, theme: dict, out_dir: Path, work: Path) -> dict[str, Path]:
    """Lay the picture and title out at each size with templates/cover/. Returns {name: jpg}."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise VeditError("Covers need Playwright: pip install -e 'cli[record]' && playwright install chromium") from e
    from .html import _serve
    from .record import _chrome_channel

    shutil.copy2(repo_root() / "templates" / "cover" / "index.html", work / "index.html")
    if src.parent != work:
        shutil.copy2(src, work / f"picture{src.suffix}")
        src = work / f"picture{src.suffix}"
    srv, port = _serve(work)
    out_dir.mkdir(parents=True, exist_ok=True)
    made = {}
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel=_chrome_channel(), headless=True,
                                         args=["--force-color-profile=srgb", "--hide-scrollbars"])
            for name, ((w, h), scale) in SIZES.items():
                ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=scale)
                pg = ctx.new_page()
                errors = []
                pg.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
                data = {"format": name, "width": w, "height": h, "image": src.name, "title": cfg["title"],
                        "kicker": cfg.get("kicker", ""), "accent": cfg.get("accent", "yellow"),
                        "focus": cfg.get("focus", [0.5, 0.5]), "zoom": cfg.get("zoom", 1.0), "theme": theme}
                pg.add_init_script(f"window.COVER = {json.dumps(data)};")
                pg.goto(f"http://127.0.0.1:{port}/index.html", wait_until="load")
                pg.wait_for_function("() => window.__cover_ready || window.__cover_error", timeout=15000)
                err = pg.evaluate("() => window.__cover_error") or (errors[0] if errors else None)
                if err:
                    raise VeditError(f"the cover template failed: {err}")
                out = out_dir / f"{name}.jpg"
                quality = 92
                pg.screenshot(path=str(out), type="jpeg", quality=quality)
                while out.stat().st_size > MAX_BYTES and quality > 60:
                    quality -= 8
                    pg.screenshot(path=str(out), type="jpeg", quality=quality)
                made[name] = out
                ctx.close()
            browser.close()
    finally:
        srv.shutdown()
    return made


def sheet(cover: Path, thumb: Path, out: Path) -> Path:
    """Both images as they'll be seen: full size, the crops Instagram shows, and small on a phone."""
    bg, gold, muted = (18, 20, 26), (255, 210, 63), (141, 154, 194)
    f_head, f_body = captions.font(None, 26, bold=True), captions.font(None, 20, bold=False)
    c, t = Image.open(cover).convert("RGB"), Image.open(thumb).convert("RGB")
    cw, ch = c.size
    pad = 32
    sheet = Image.new("RGB", (pad + 360 + pad + 360 + pad + 640 + pad, 840), bg)
    d = ImageDraw.Draw(sheet)

    def put(img, x, y, w, title, sub):
        im = img.resize((w, round(w * img.height / img.width)), Image.LANCZOS)
        sheet.paste(im, (x, y + 64))
        d.text((x, y), title, font=f_head, fill=gold)
        d.text((x, y + 34), sub, font=f_body, fill=muted)
        return y + 64 + im.height

    x1 = pad
    y = put(c, x1, pad, 360, "Reels and Shorts cover", f"{cw}x{ch}, as full screen")
    # Dashed lines: the centre square, which every crop keeps. The title belongs inside it.
    for yy in (pad + 64 + 140, pad + 64 + 640 - 140):
        for x in range(x1, x1 + 360, 14):
            d.line([(x, yy), (x + 7, yy)], fill=gold, width=2)
    d.text((x1, y + 14), "dashed: the square every crop keeps", font=f_body, fill=muted)

    x2 = x1 + 360 + pad
    grid = c.crop((0, round(ch / 8), cw, round(ch * 7 / 8)))  # 3:4
    y = put(grid, x2, pad, 360, "Instagram profile grid", "3:4 crop of the cover")
    square = c.crop((0, (ch - cw) // 2, cw, (ch + cw) // 2))
    d.text((x2, y + 18), "on a phone: grid tile, 1:1 feed cover", font=f_body, fill=muted)
    sheet.paste(grid.resize((124, 165), Image.LANCZOS), (x2, y + 48))
    sheet.paste(square.resize((124, 124), Image.LANCZOS), (x2 + 124 + 16, y + 48))

    x3 = x2 + 360 + pad
    y = put(t, x3, pad, 640, "YouTube thumbnail", f"{t.width}x{t.height}")
    d.text((x3, y + 18), "small, as in search and the sidebar", font=f_body, fill=muted)
    for k, w in enumerate((320, 168)):
        sheet.paste(t.resize((w, round(w * 9 / 16)), Image.LANCZOS), (x3 + k * (320 + pad), y + 48))
    sheet.save(out)
    return out


def make(video: Video, log=print) -> dict:
    cfg, created = load(video)
    if created:
        log(f"wrote a starter {video.rel(video.dir / 'cover.json')}: set the title and pick `at` (see the storyboard)")
    if not str(cfg.get("title", "")).strip():
        raise VeditError("cover.json needs a title")
    work = video.sub("cover")
    for old in work.glob("*"):
        if old.is_file():
            old.unlink()
    theme = {**((_script(video).get("html") or {}).get("theme") or {}), **(cfg.get("theme") or {})}
    src = picture(video, cfg, work, log)
    made = compose(src, cfg, theme, video.out, work)
    made["sheet"] = sheet(made["cover"], made["thumbnail"], video.out / "cover-sheet.png")
    for name, p in made.items():
        with Image.open(p) as im:
            log(f"{name:<10} {video.rel(p)}  {im.width}x{im.height}, {p.stat().st_size // 1000} KB")
    return {"created": created, **made}
