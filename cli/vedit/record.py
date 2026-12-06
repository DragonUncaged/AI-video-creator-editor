"""Scripted demo recordings: terminal sessions with VHS, browser sessions with Chrome's screencast."""
from __future__ import annotations

import base64
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from . import media
from .project import Video, VeditError, read_json


def terminal(video: Video, tape: Path, name: str | None) -> Path:
    """Run a VHS tape. The tape's Output line is replaced so the file lands in work/recordings."""
    if not shutil.which("vhs"):
        raise VeditError("VHS is not installed: brew install vhs")
    out = video.sub("recordings") / f"{name or tape.stem}.mp4"
    lines = [ln for ln in tape.read_text().splitlines() if not ln.strip().lower().startswith("output ")]
    with tempfile.TemporaryDirectory() as td:
        t = Path(td) / "run.tape"
        t.write_text(f'Output "{out}"\n' + "\n".join(lines) + "\n")
        p = subprocess.run(["vhs", str(t)], capture_output=True, text=True)
    if p.returncode != 0 or not out.exists():
        raise VeditError("vhs failed:\n" + (p.stderr or p.stdout)[-1500:])
    return out


def _chrome_channel() -> str | None:
    return "chrome" if Path("/Applications/Google Chrome.app").exists() else None


def browser(video: Video, steps_file: Path, name: str | None, log=print) -> Path:
    """Drive a fresh headless Chrome profile (never the user's logged-in one) and record it frame by frame.

    Chrome's screencast sends a JPEG each time the page repaints, with a timestamp. Holding each
    frame until the next one gives a real-time video without the soft VP8 encode Playwright uses.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise VeditError("Browser recording needs Playwright: pip install -e 'cli[record]'") from e
    spec = read_json(steps_file)
    vw, vh = spec.get("viewport", [1920, 1080])
    scale = spec.get("scale", 2)
    out = video.sub("recordings") / f"{name or steps_file.stem}.mp4"
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        frames: list[tuple[float, Path]] = []
        with sync_playwright() as pw:
            browser_ = pw.chromium.launch(channel=_chrome_channel(), headless=True)
            # Headless screencast frames come at CSS-pixel size and ignore device_scale_factor.
            # So render a viewport `scale` times larger and CSS-zoom the page: the layout matches
            # the requested viewport, and every frame has the full pixel count.
            ctx = browser_.new_context(viewport={"width": vw * scale, "height": vh * scale})
            if scale != 1:
                ctx.add_init_script(f"document.addEventListener('DOMContentLoaded', () => "
                                    f"{{ document.documentElement.style.zoom = '{scale}'; }});")
            page = ctx.new_page()
            cdp = ctx.new_cdp_session(page)

            def on_frame(params):
                f = tdp / f"{len(frames):06d}.jpg"
                f.write_bytes(base64.b64decode(params["data"]))
                frames.append((params["metadata"]["timestamp"], f))
                cdp.send("Page.screencastFrameAck", {"sessionId": params["sessionId"]})

            cdp.on("Page.screencastFrame", on_frame)
            if spec.get("url"):
                page.goto(spec["url"], wait_until="networkidle")
            cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92,
                                               "maxWidth": vw * scale, "maxHeight": vh * scale})
            page.wait_for_timeout(300)
            for step in spec.get("steps", []):
                _step(page, step)
                log(f"  {json.dumps(step)[:80]}")
            page.wait_for_timeout(int(spec.get("tail", 1.0) * 1000))
            cdp.send("Page.stopScreencast")
            end_ts = time.time()
            browser_.close()
        if not frames:
            raise VeditError("The browser sent no frames.")
        lines = ["ffconcat version 1.0"]
        for i, (ts, f) in enumerate(frames):
            nxt = frames[i + 1][0] if i + 1 < len(frames) else min(end_ts, ts + 1.0)
            lines += [f"file '{f}'", f"duration {max(0.001, nxt - ts):.4f}"]
        lines.append(f"file '{frames[-1][1]}'")
        lst = tdp / "frames.ffconcat"
        lst.write_text("\n".join(lines) + "\n")
        media.ffmpeg("-f", "concat", "-safe", "0", "-i", lst, "-vf",
                     "fps=30,scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p",
                     "-c:v", "libx264", "-preset", "fast", "-crf", "16", "-movflags", "+faststart", out)
    return out


def _step(page, step: dict) -> None:
    if "wait" in step:
        page.wait_for_timeout(int(float(step["wait"]) * 1000))
    elif "goto" in step:
        page.goto(step["goto"], wait_until="networkidle")
    elif "click" in step:
        page.click(step["click"])
    elif "hover" in step:
        page.hover(step["hover"])
    elif "type" in step:
        t = step["type"]
        page.click(t["selector"])
        page.keyboard.type(t["text"], delay=t.get("delay", 60))
    elif "press" in step:
        page.keyboard.press(step["press"])
    elif "scroll" in step:
        # Scroll in small steps so the motion reads on video.
        total, done = int(step["scroll"]), 0
        stride = 40 if total > 0 else -40
        while abs(done) < abs(total):
            page.mouse.wheel(0, stride)
            done += stride
            page.wait_for_timeout(16)
    elif "wait_for" in step:
        page.wait_for_selector(step["wait_for"])
    else:
        raise VeditError(f"Unknown step: {step}")
