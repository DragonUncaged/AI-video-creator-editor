"""Animated HTML pages to video, frame by frame.

A page is a normal web page (HTML, CSS, JS, three.js, SVG) laid out at a design size, 1080x1920
CSS pixels for a Short by default. vedit serves its folder on 127.0.0.1, opens it in headless
Chrome, and for every frame:

  1. calls window.__vedit_render(t) if the page defines it (t in seconds), and
  2. pauses every CSS animation and Web Animation and sets it to t,

then takes a screenshot. Time never comes from the clock, so a frame is the same on every run.
There are no dropped frames, and the output size is set by the device scale factor. The same page
renders the 720p preview and the 4K final.

Before the page's own scripts run, window.VEDIT holds:
  {duration, fps, width, height, scenes: [{id, start, end, voice: [a, b]}], words: [{w, s, e, scene}],
   theme: {css-variable: value}}
so animations can land on the narration's words. In a generated video the scenes and words come
from the last `vedit build`, and the theme from script.json's "html": {"theme": {...}}.

templates/explainer/ is a ready page in the style of taste/motion.md: `vedit html --init` copies it
into the video's assets/ and points script.json at it.

Pages should use relative paths and local files only. The server binds to 127.0.0.1, and nothing
is fetched from the internet unless the page asks for it.
"""
from __future__ import annotations

import functools
import hashlib
import http.server
import json
import shutil
import subprocess
import threading
from pathlib import Path

from . import media
from .project import Video, VeditError, read_json, repo_root

HTML_VERSION = "1"
DESIGN_WIDTH = 1080  # CSS pixels across, for a page designed for 9:16; 1920 for 16:9


def folder_key(folder: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(p for p in folder.rglob("*") if p.is_file()):
        h.update(str(f.relative_to(folder)).encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def timeline_data(video: Video) -> dict:
    scenes = read_json(video.work / "scenes.json")["scenes"] if (video.work / "scenes.json").exists() else []
    tr = video.work / "transcripts" / "voice.json"
    words = read_json(tr)["words"] if tr.exists() else []
    script = video.dir / "script.json"
    theme = ((read_json(script).get("html") or {}).get("theme") or {}) if script.exists() else {}
    return {"scenes": [{"id": s["id"], "start": s["start"], "end": s["end"], "voice": s.get("voice")} for s in scenes],
            "words": [{"w": w["w"], "s": w["s"], "e": w["e"], "scene": w.get("scene")} for w in words],
            "theme": theme}


def init_page(video: Video, name: str = "film", template: str = "explainer") -> Path:
    """Copy a page template into assets/<name>/ and point script.json at it. Returns the page."""
    src = repo_root() / "templates" / template
    if not (src / "index.html").exists():
        raise VeditError(f"no template at {src}")
    dst = video.dir / "assets" / name
    if dst.exists():
        raise VeditError(f"{video.rel(dst)} already exists. Pick another --name, or edit it in place.")
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("README.md", ".DS_Store"))
    page = dst / "index.html"
    sp = video.dir / "script.json"
    if sp.exists():
        script = read_json(sp)
        script["html"] = {**(script.get("html") or {}), "page": video.rel(page), "captions": "page"}
        sp.write_text(json.dumps(script, indent=2, ensure_ascii=False) + "\n")  # keep the user's text readable
    return page


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def _serve(folder: Path) -> tuple[http.server.ThreadingHTTPServer, int]:
    handler = functools.partial(_Quiet, directory=str(folder))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


SEEK_JS = """t => {
  if (typeof window.__vedit_render === 'function') window.__vedit_render(t);
  for (const a of document.getAnimations()) { a.pause(); a.currentTime = t * 1000; }
  return new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => r(true))));
}"""


def render(page: Path, out: Path, width: int, height: int, fps: float, duration: float, data: dict | None = None,
           design_width: int = DESIGN_WIDTH, frames: list[float] | None = None, css: str | None = None,
           log=print) -> Path:
    """Capture `page` to `out` (an .mp4), or with `frames`, to one PNG per time named out.<t>.png.

    `css` is added to the page after it loads, e.g. to hide its captions for a cover picture."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise VeditError("HTML rendering needs Playwright: pip install -e 'cli[record]' && playwright install chromium") from e
    from .record import _chrome_channel

    if not page.is_file():
        raise VeditError(f"no page at {page}")
    scale = width / design_width
    vw, vh = design_width, round(height / scale)
    payload = {"duration": duration, "fps": fps, "width": vw, "height": vh, **(data or {"scenes": [], "words": []})}
    srv, port = _serve(page.parent)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".tmp" + out.suffix)
    enc = None
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel=_chrome_channel(), headless=True,
                                         args=["--enable-gpu", "--ignore-gpu-blocklist", "--force-color-profile=srgb",
                                               "--hide-scrollbars", "--disable-lcd-text", "--font-render-hinting=none"])
            ctx = browser.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=scale)
            pg = ctx.new_page()
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.add_init_script(f"window.VEDIT = {json.dumps(payload)};")
            pg.goto(f"http://127.0.0.1:{port}/{page.name}", wait_until="load")
            pg.evaluate("() => document.fonts ? document.fonts.ready.then(() => true) : true")
            if css:
                pg.add_style_tag(content=css)
            pg.wait_for_timeout(300)
            if errors:
                raise VeditError(f"{page.name} threw: {errors[0]}")
            if frames is not None:
                for t in frames:
                    pg.evaluate(SEEK_JS, t)
                    p = out.with_name(f"{out.stem}.{t:06.2f}.png")
                    pg.screenshot(path=str(p), type="png")
                    log(f"frame {t:.2f}s -> {p.name}")
                browser.close()
                return out.parent
            n = max(1, round(duration * fps))
            enc = subprocess.Popen(
                [media.FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "image2pipe", "-c:v", "mjpeg",
                 "-framerate", str(fps), "-i", "-", "-vf", f"scale={width}:{height}:flags=lanczos,format=yuv420p",
                 "-c:v", "libx264", "-preset", "medium", "-crf", "14", "-g", str(int(fps)), "-movflags", "+faststart",
                 str(tmp)], stdin=subprocess.PIPE)
            step = max(1, n // 10)
            for i in range(n):
                pg.evaluate(SEEK_JS, i / fps)
                enc.stdin.write(pg.screenshot(type="jpeg", quality=95))
                if (i + 1) % step == 0 or i + 1 == n:
                    log(f"  html {page.parent.name}/{page.name}: {i + 1}/{n} frames")
            if errors:
                raise VeditError(f"{page.name} threw while rendering: {errors[0]}")
            browser.close()
        enc.stdin.close()
        if enc.wait() != 0:
            raise VeditError("ffmpeg failed while encoding the HTML frames")
        tmp.replace(out)
        return out
    finally:
        srv.shutdown()
        if enc and enc.poll() is None:
            enc.kill()
        tmp.unlink(missing_ok=True)


def ensure(video: Video, ov: dict, width: int, height: int, fps: float, log=print) -> Path:
    """The rendered video for an overlay with "html": page, at this size. Cached by everything that shapes it."""
    page = video.path(ov["html"])
    if not page.is_file():
        raise VeditError(f"overlay {ov.get('id')}: no page at {ov['html']}")
    duration = round(ov["end"] - ov["start"], 4)
    data = timeline_data(video)
    dw = ov.get("design_width") or (DESIGN_WIDTH if height > width else 1920)
    key = hashlib.sha256(json.dumps([HTML_VERSION, folder_key(page.parent), page.name, data, width, height, fps,
                                     duration, dw]).encode()).hexdigest()[:16]
    out = video.sub("html") / f"{page.parent.name}_{width}x{height}_{key}.mp4"
    if not out.exists():
        log(f"rendering {ov['html']} at {width}x{height}, {duration:.1f}s")
        render(page, out, width, height, fps, duration, data, dw, log=log)
    return out
