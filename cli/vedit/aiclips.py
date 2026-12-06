"""AI-generated B-roll through fal.ai's queue API.

Every `ai` visual in script.json becomes one clip in gen/ai/, cached by a hash of the model, prompt
and settings. Changing a scene's timing never regenerates a clip. Only a new prompt or model does.
Generating costs money and sends the prompt to fal.ai, so nothing is generated without --yes.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

from . import media
from .project import Video, VeditError, load_env, read_json, write_json

QUEUE = "https://queue.fal.run"
DEFAULT_MODEL = "fal-ai/veo3.1/fast"
# fal.ai list prices in USD per second of video without audio, checked 2026-12-05.
PRICES = {
    "fal-ai/veo3.1/fast": {"720p": 0.10, "1080p": 0.10, "4k": 0.30},
    "fal-ai/veo3.1": {"720p": 0.20, "1080p": 0.20, "4k": 0.40},
}
DURATIONS = {"fal-ai/veo3.1/fast": (4, 6, 8), "fal-ai/veo3.1": (4, 6, 8)}


def settings(script: dict) -> dict:
    load_env()
    s = dict(script.get("ai") or {})
    s.setdefault("model", os.environ.get("VEDIT_AI_MODEL") or DEFAULT_MODEL)
    s.setdefault("resolution", "1080p")
    return s


def pick_duration(model: str, need: float, asked) -> int:
    choices = DURATIONS.get(model)
    if asked not in (None, "auto"):
        return int(str(asked).rstrip("s"))
    if not choices:
        return max(4, min(10, round(need)))
    return next((d for d in choices if d >= need - 0.25), choices[-1])


def clip_key(model: str, vis: dict, aspect: str, resolution: str) -> str:
    keep = {k: vis.get(k) for k in ("prompt", "negative_prompt", "seed", "params")}
    return hashlib.sha256(json.dumps([model, keep, aspect, resolution], sort_keys=True).encode()).hexdigest()[:12]


def clip_path(video: Video, scene_id: str, index: int, k: str) -> Path:
    return video.dir / "gen" / "ai" / f"{scene_id}_{index}_{k}.mp4"


def requests_for(video: Video, script: dict, aspect: str, needs: dict[tuple[str, int], float]) -> list[dict]:
    """One row per `ai` visual. `needs` maps (scene, visual index) to its on-screen seconds."""
    from .generate import visuals
    s = settings(script)
    rows = []
    for sc in script["scenes"]:
        for i, vis in enumerate(visuals(sc)):
            if vis.get("type") != "ai":
                continue
            model = vis.get("model") or s["model"]
            res = vis.get("resolution") or s["resolution"]
            k = clip_key(model, vis, aspect, res)
            path = clip_path(video, sc["id"], i, k)
            need = needs.get((sc["id"], i), 6.0)
            dur = read_json(path.with_suffix(".json"))["duration"] if path.exists() else pick_duration(model, need, vis.get("duration"))
            price = PRICES.get(model, {}).get(res)
            rows.append({"scene": sc["id"], "index": i, "prompt": vis["prompt"], "model": model, "resolution": res,
                         "aspect": aspect, "duration": dur, "need": round(need, 2), "path": path, "exists": path.exists(),
                         "cost": round(price * dur, 2) if price is not None else None, "vis": vis})
    return rows


def _payload(row: dict) -> dict:
    vis = row["vis"]
    body = {"prompt": row["prompt"], "aspect_ratio": row["aspect"]}
    if row["model"].startswith("fal-ai/veo"):
        body.update(duration=f"{row['duration']}s", resolution=row["resolution"], generate_audio=False, auto_fix=True)
    else:
        body.update(duration=str(row["duration"]), resolution=row["resolution"])
    if vis.get("negative_prompt"):
        body["negative_prompt"] = vis["negative_prompt"]
    if vis.get("seed") is not None:
        body["seed"] = vis["seed"]
    body.update(vis.get("params") or {})
    return body


def _headers() -> dict:
    load_env()
    k = os.environ.get("FAL_KEY")
    if not k:
        raise VeditError("Set FAL_KEY in .env to generate AI clips.")
    return {"Authorization": f"Key {k}", "Content-Type": "application/json"}


def generate(rows: list[dict], timeout: float = 1200, log=print) -> list[str]:
    """Submit every pending clip, poll until each finishes, download. Returns error strings."""
    import requests
    hdr = _headers()
    pending, errors = [], []
    for r in rows:
        resp = requests.post(f"{QUEUE}/{r['model']}", headers=hdr, json=_payload(r), timeout=60)
        if resp.status_code not in (200, 201, 202):
            errors.append(f"{r['scene']}: submit failed {resp.status_code}: {resp.text[:300]}")
            log(f"  {r['scene']}: submit failed ({resp.status_code})")
            continue
        job = resp.json()
        log(f"  {r['scene']}: queued ({job['request_id']})")
        pending.append((r, job))
    t0 = time.time()
    while pending and time.time() - t0 < timeout:
        time.sleep(5)
        still = []
        for r, job in pending:
            st = requests.get(job["status_url"], headers=hdr, timeout=60)
            state = st.json().get("status") if st.status_code in (200, 202) else None
            if state != "COMPLETED":
                still.append((r, job))
                continue
            # A failed request also reports COMPLETED. The result call tells success from failure.
            res = requests.get(job["response_url"], headers=hdr, timeout=60)
            url = (res.json().get("video") or {}).get("url") if res.status_code == 200 else None
            if not url:
                errors.append(f"{r['scene']}: generation failed: {res.text[:300]}")
                log(f"  {r['scene']}: failed")
                continue
            _download(url, r["path"])
            info = media.probe(r["path"])
            write_json(r["path"].with_suffix(".json"), {
                "scene": r["scene"], "model": r["model"], "prompt": r["prompt"], "duration": r["duration"],
                "resolution": r["resolution"], "aspect": r["aspect"], "request_id": job["request_id"],
                "estimated_cost_usd": r["cost"], "seconds": round(info["duration"], 2),
                "made": time.strftime("%Y-%m-%dT%H:%M:%S")})
            log(f"  {r['scene']}: done, {info['duration']:.1f}s {info.get('width')}x{info.get('height')}")
        pending = still
    for r, job in pending:
        errors.append(f"{r['scene']}: still running after {timeout:.0f}s (request {job['request_id']})")
    return errors


def _download(url: str, dst: Path) -> None:
    import requests
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".part")
    with requests.get(url, stream=True, timeout=300) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    os.replace(tmp, dst)
