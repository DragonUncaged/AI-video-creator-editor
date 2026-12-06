"""The review loop: a local web server for the player, and the comment store the agent reads.

API (all JSON, bound to 127.0.0.1):
  GET   /api/state                    title, preview version, segments, chapters, render status, comments
  POST  /api/comments                 {t, box, text} -> comment     (t = output seconds, box = [x,y,w,h] 0..1 or null)
  PATCH /api/comments/<id>            {status?, text?} -> comment   (status: open | fixed | wontfix)
  POST  /api/comments/<id>/reply      {text} -> comment
  GET   /media/preview.mp4            the preview, with Range support for seeking
  GET   /frames/<id>.png              the frame a comment was left on, box drawn in
"""
from __future__ import annotations

import json
import mimetypes
import os
import re
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image, ImageDraw

from . import media
from .edl import out_to_master, place
from .project import Video, VeditError, read_json, write_json

PLAYER_DIR = Path(os.environ.get("VEDIT_PLAYER_DIR", Path(__file__).resolve().parents[2] / "player"))
STATUSES = ("open", "fixed", "wontfix")
_lock = threading.Lock()


# ---------------------------------------------------------------------------
# Comment store: review.jsonl holds the current state of each comment, one per line.

def load_comments(video: Video) -> list[dict]:
    if not video.review_path.exists():
        return []
    out = []
    for line in video.review_path.read_text().splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out


def save_comments(video: Video, comments: list[dict]) -> None:
    tmp = video.review_path.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(c) + "\n" for c in comments))
    os.replace(tmp, video.review_path)


def get_comment(comments: list[dict], cid: str) -> dict:
    for c in comments:
        if c["id"] == cid:
            return c
    raise VeditError(f"No comment {cid}")


def frame_dir(video: Video) -> Path:
    return video.sub("review")


def add_comment(video: Video, t: float, box: list[float] | None, text: str) -> dict:
    edl = video.load_edl()
    placed = place(edl)
    meta_path = video.out / "preview.json"
    meta = read_json(meta_path) if meta_path.exists() else {}
    p, master = out_to_master(placed, t)
    source_times = {sid: round(master + s.get("offset", 0.0), 3) for sid, s in edl["sources"].items()}
    with _lock:
        comments = load_comments(video)
        n = max([int(c["id"][1:]) for c in comments if re.fullmatch(r"c\d+", c["id"])] or [0]) + 1
        cid = f"c{n:03d}"
        frame = frame_dir(video) / f"{cid}.png"
        preview = video.out / "preview.mp4"
        if preview.exists():
            media.extract_frame(preview, t, frame)
            if box:
                img = Image.open(frame).convert("RGB")
                w, h = img.size
                x, y, bw, bh = box
                d = ImageDraw.Draw(img)
                for k in range(3):
                    d.rectangle([x * w - k, y * h - k, (x + bw) * w + k, (y + bh) * h + k], outline=(255, 64, 64))
                img.save(frame)
        c = {"id": cid, "created": time.time(), "t": round(t, 3), "master": round(master, 3), "segment": p.id,
             "source_times": source_times, "box": [round(v, 4) for v in box] if box else None, "text": text.strip(),
             "status": "open", "replies": [], "frame": f"/frames/{cid}.png" if frame.exists() else None,
             "frame_path": video.rel(frame) if frame.exists() else None, "preview_version": meta.get("version")}
        comments.append(c)
        save_comments(video, comments)
    return c


def update_comment(video: Video, cid: str, status: str | None = None, text: str | None = None,
                   reply: str | None = None, by: str = "agent") -> dict:
    if status and status not in STATUSES:
        raise VeditError(f"status must be one of {', '.join(STATUSES)}")
    with _lock:
        comments = load_comments(video)
        c = get_comment(comments, cid)
        if status:
            c["status"] = status
        if text is not None:
            c["text"] = text
        if reply:
            c["replies"].append({"by": by, "text": reply, "at": time.time()})
        c["updated"] = time.time()
        save_comments(video, comments)
    return c


def wait_for_comments(video: Video, timeout: float, poll: float = 1.0) -> list[dict]:
    """Block until there are open comments the agent hasn't been shown yet. Marks them as seen."""
    seen_path = video.sub("review") / "seen.json"
    seen = set(read_json(seen_path)) if seen_path.exists() else set()
    deadline = time.time() + timeout
    while True:
        new = [c for c in load_comments(video) if c["status"] == "open" and c["id"] not in seen]
        if new:
            # Give the reviewer a moment to finish a burst of notes before waking the agent.
            time.sleep(min(3.0, max(0.0, deadline - time.time())))
            new = [c for c in load_comments(video) if c["status"] == "open" and c["id"] not in seen]
            write_json(seen_path, sorted(seen | {c["id"] for c in new}))
            return new
        if time.time() >= deadline:
            return []
        time.sleep(poll)


# ---------------------------------------------------------------------------
# Server

def read_chapters(video: Video) -> list[dict]:
    from .chapters import parse
    path = video.out / "chapters.txt"
    if not path.exists():
        return []
    try:
        return [{"t": t, "title": title} for t, title in parse(path.read_text())]
    except VeditError:
        return []


def state(video: Video) -> dict:
    edl = video.load_edl()
    meta_path = video.out / "preview.json"
    meta = read_json(meta_path) if meta_path.exists() and (video.out / "preview.mp4").exists() else {}
    render = {}
    for q in ("preview", "final"):
        sp = video.work / "render" / f"status_{q}.json"
        render[q] = read_json(sp) if sp.exists() else None
    return {"title": edl.get("title"), "slug": video.slug, "format": edl.get("format"),
            "version": meta.get("version"), "duration": meta.get("duration"), "fps": meta.get("fps"),
            "width": meta.get("width"), "height": meta.get("height"), "segments": meta.get("segments", []),
            "chapters": read_chapters(video), "render": render, "comments": load_comments(video)}


class Handler(BaseHTTPRequestHandler):
    video: Video  # set on the subclass

    def log_message(self, fmt, *args):  # keep the terminal quiet
        pass

    def _json(self, data, code=200):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def _file(self, path: Path, ctype: str | None = None):
        if not path.is_file():
            return self._json({"error": "not found"}, 404)
        size = path.stat().st_size
        ctype = ctype or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        if rng and (m := re.match(r"bytes=(\d*)-(\d*)", rng)):
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            end = min(end, size - 1)
            if start > end:
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(1 << 20, left))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return
                left -= len(chunk)

    def do_GET(self):
        path = urlparse(self.path).path
        try:
            if path in ("/", "/index.html"):
                return self._file(PLAYER_DIR / "index.html", "text/html; charset=utf-8")
            if path == "/api/state":
                return self._json(state(self.video))
            if path == "/media/preview.mp4":
                return self._file(self.video.out / "preview.mp4", "video/mp4")
            if m := re.fullmatch(r"/frames/(c\d+)\.png", path):
                return self._file(frame_dir(self.video) / f"{m.group(1)}.png", "image/png")
            if re.fullmatch(r"/[\w.-]+\.(js|css|svg|png|ico)", path):
                return self._file(PLAYER_DIR / path.lstrip("/"))
            return self._json({"error": "not found"}, 404)
        except VeditError as e:
            return self._json({"error": str(e)}, 400)

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            body = self._body()
            if path == "/api/comments":
                if not str(body.get("text", "")).strip():
                    return self._json({"error": "text is required"}, 400)
                box = body.get("box")
                if box is not None and (len(box) != 4 or any(not 0 <= float(v) <= 1 for v in box)):
                    return self._json({"error": "box must be [x, y, w, h] in 0..1"}, 400)
                return self._json(add_comment(self.video, float(body["t"]), box, body["text"]), 201)
            if m := re.fullmatch(r"/api/comments/(c\d+)/reply", path):
                return self._json(update_comment(self.video, m.group(1), reply=body.get("text", ""), by="you"))
            return self._json({"error": "not found"}, 404)
        except (VeditError, KeyError, ValueError, TypeError) as e:
            return self._json({"error": str(e)}, 400)

    def do_PATCH(self):
        path = urlparse(self.path).path
        try:
            if m := re.fullmatch(r"/api/comments/(c\d+)", path):
                body = self._body()
                return self._json(update_comment(self.video, m.group(1), status=body.get("status"), text=body.get("text")))
            return self._json({"error": "not found"}, 404)
        except (VeditError, ValueError) as e:
            return self._json({"error": str(e)}, 400)


def serve(video: Video, port: int, open_browser: bool) -> None:
    if not (PLAYER_DIR / "index.html").exists():
        raise VeditError(f"Player not found at {PLAYER_DIR}")
    handler = type("BoundHandler", (Handler,), {"video": video})
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"review player for {video.slug}: {url}  (Ctrl-C to stop)")
    if not (video.out / "preview.mp4").exists():
        print("no preview yet: run `vedit preview` and the player will pick it up")
    if open_browser:
        import webbrowser
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
