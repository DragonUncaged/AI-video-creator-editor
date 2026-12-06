"""Upload the final render to YouTube as a private video. Never public: a person publishes.

Dry run by default. A real upload needs --no-dry-run, and the agent must get a yes in the session first.

The thumbnail from `vedit cover` goes up with it: out/cover.jpg for a vertical video (a Short),
out/thumbnail.jpg otherwise. YouTube applies a Short's thumbnail only after it finishes processing,
so the upload waits for that first.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from . import media
from .chapters import check, fmt, parse
from .project import Video, VeditError, read_json

CONFIG = Path(os.environ.get("VEDIT_CONFIG_DIR", Path.home() / ".config" / "vedit"))
SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly"]


def build_request(video: Video, file: Path, metadata: Path) -> dict:
    if not file.exists():
        raise VeditError(f"No {file}. Run `vedit render` first.")
    if not metadata.exists():
        raise VeditError(f"No {metadata}. Write it first: {{title, description, tags, category_id, made_for_kids}}")
    meta = read_json(metadata)
    if not meta.get("title"):
        raise VeditError("metadata.json needs a title")
    if len(meta["title"]) > 100:
        raise VeditError("YouTube titles are limited to 100 characters")
    desc = meta.get("description", "")
    chapters_file = video.out / "chapters.txt"
    if chapters_file.exists():
        chapters = parse(chapters_file.read_text())
        problems = check(chapters, None)
        if problems:
            raise VeditError("chapters.txt breaks YouTube's rules:\n  " + "\n  ".join(problems))
        block = "\n".join(f"{fmt(t)} {title}" for t, title in chapters)
        if block not in desc:
            desc = (desc.rstrip() + "\n\n" + block).strip()
    if len(desc.encode()) > 5000:
        raise VeditError("The description is over YouTube's 5000-byte limit")
    return {
        "snippet": {"title": meta["title"], "description": desc, "tags": meta.get("tags", []),
                    "categoryId": str(meta.get("category_id", "28"))},
        "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": bool(meta.get("made_for_kids", False))},
    }


def _credentials():
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError as e:
        raise VeditError("Upload needs the Google client: pip install -e 'cli[youtube]'") from e
    secret = CONFIG / "youtube_client_secret.json"
    token = CONFIG / "youtube_token.json"
    creds = None
    if token.exists():
        creds = Credentials.from_authorized_user_file(str(token), SCOPES)
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    if not creds or not creds.valid:
        if not secret.exists():
            raise VeditError(f"Put your OAuth client file (Desktop app) at {secret}. "
                             "Create it in Google Cloud console with the YouTube Data API v3 enabled.")
        creds = InstalledAppFlow.from_client_secrets_file(str(secret), SCOPES).run_local_server(port=0)
        CONFIG.mkdir(parents=True, exist_ok=True)
        token.write_text(creds.to_json())
        token.chmod(0o600)
    return creds


def thumbnail_for(video: Video, file: Path) -> Path | None:
    """out/cover.jpg for a vertical video, out/thumbnail.jpg otherwise, if `vedit cover` made it."""
    info = media.probe(file)
    p = video.out / ("cover.jpg" if info.get("height", 0) > info.get("width", 0) else "thumbnail.jpg")
    return p if p.exists() else None


def _thumb_line(video: Video, thumb: Path | None) -> str:
    if not thumb:
        return "thumbnail   none (run `vedit cover` to make one)"
    return f"thumbnail   {video.rel(thumb)} ({thumb.stat().st_size // 1000} KB), set once YouTube finishes processing"


def set_thumbnail(yt, vid: str, thumb: Path, log=print, wait: float = 600, every: float = 10, sleep=time.sleep) -> bool:
    """Wait until YouTube has processed the video, then set its thumbnail. Never raises on a refusal:
    the video is already up, private, and the thumbnail can be set later with --thumbnail-only."""
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    waited = 0.0
    while True:
        items = yt.videos().list(part="status", id=vid).execute().get("items") or []
        state = items[0]["status"].get("uploadStatus") if items else "missing"
        if state == "processed":
            break
        if state in ("failed", "rejected", "deleted", "missing"):
            log(f"thumbnail not set: YouTube reports the video as {state}")
            return False
        if waited >= wait:
            log("thumbnail not set yet: YouTube is still processing. Later: vedit upload --thumbnail-only")
            return False
        log(f"  waiting for YouTube to process the video ({state})")
        sleep(every)
        waited += every
    try:
        yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(thumb), mimetype="image/jpeg")).execute()
    except HttpError as e:
        log(f"thumbnail not set: {getattr(e, 'reason', None) or e}. "
            "Custom thumbnails need a channel verified by phone (youtube.com/verify).")
        return False
    log(f"thumbnail set from {thumb.name}")
    return True


def upload(video: Video, file: Path, metadata: Path, dry_run: bool, log=print) -> dict:
    body = build_request(video, file, metadata)
    thumb = thumbnail_for(video, file)
    size_mb = file.stat().st_size / 1e6
    log(f"file        {video.rel(file)} ({size_mb:.0f} MB)")
    log(f"title       {body['snippet']['title']}")
    log("privacy     private (fixed; a person publishes)")
    log(_thumb_line(video, thumb))
    log(f"tags        {', '.join(body['snippet']['tags']) or '-'}")
    log("description:\n" + "\n".join("  " + ln for ln in body["snippet"]["description"].splitlines()))
    if dry_run:
        log("DRY RUN: nothing was uploaded. Re-run with --no-dry-run after the user confirms.")
        return {"dry_run": True, "request": body}
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    yt = build("youtube", "v3", credentials=_credentials())
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(str(file), chunksize=32 * 1024 * 1024, resumable=True))
    resp = None
    while resp is None:
        status, resp = req.next_chunk()
        if status:
            log(f"  uploaded {status.progress() * 100:.0f}%")
    vid = resp["id"]
    check_resp = yt.videos().list(part="status", id=vid).execute()
    privacy = check_resp["items"][0]["status"]["privacyStatus"] if check_resp.get("items") else "unknown"
    result = {"id": vid, "privacy": privacy, "studio": f"https://studio.youtube.com/video/{vid}/edit"}
    (video.out / "upload.json").write_text(json.dumps(result, indent=2) + "\n")
    log(f"uploaded {vid}, read back privacy: {privacy}")
    if privacy != "private":
        raise VeditError(f"Video {vid} reads back as {privacy}, not private. Check it in YouTube Studio now.")
    if thumb:
        result["thumbnail"] = set_thumbnail(yt, vid, thumb, log)
        (video.out / "upload.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def thumbnail_only(video: Video, file: Path, dry_run: bool, log=print) -> bool:
    """Set or replace the thumbnail of the video uploaded earlier (out/upload.json)."""
    rec = video.out / "upload.json"
    if not rec.exists():
        raise VeditError("No out/upload.json: nothing has been uploaded from this folder yet.")
    vid = json.loads(rec.read_text())["id"]
    thumb = thumbnail_for(video, file)
    if not thumb:
        raise VeditError("No thumbnail to set. Run `vedit cover` first.")
    log(f"video       {vid}")
    log(_thumb_line(video, thumb))
    if dry_run:
        log("DRY RUN: nothing was sent. Re-run with --no-dry-run after the user confirms.")
        return False
    from googleapiclient.discovery import build
    return set_thumbnail(build("youtube", "v3", credentials=_credentials()), vid, thumb, log)
