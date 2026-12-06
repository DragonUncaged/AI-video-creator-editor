"""Music beds and sound effects for generated videos, made with ElevenLabs or taken from your own files.

script.json:
  "music": {"prompt": "...", "model": "music_v2_5"}     or     {"file": "assets/track.mp3"}
           mix settings, all optional: level_db (music vs speech, default -14), duck_db (extra drop
           while the narrator speaks, default 9), fade_in, fade_out, clip_start
  "sfx":   [{"prompt": "...", "duration": 1.0, "scene": "claim", "cue": "unreleased", "offset": -0.2,
             "gain_db": -8},
            {"file": "assets/boom.wav", "at": 0.0},
            {"local": "whoosh", "duration": 0.8, "scene": "catch"}]
           An effect lands at `at` (seconds on the output clock), or at its scene's start, or at the
           cue word in that scene's narration, plus `offset`. Effects with the same prompt and
           duration are generated once and reused.

Local effects ("local": whoosh, riser, impact, tick or chime) are synthesized on this machine,
free and the same every time, so use them first and pay ElevenLabs only for a sound they can't
make. ElevenLabs' music API needs a paid plan. Its sound effects work on every plan, the free one
included. Generated files are kept in gen/music/ and gen/sfx/ under a hash of their settings, so
a rebuild never pays twice for the same sound.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path

import numpy as np

from . import media, tts
from .project import Video, VeditError, load_env

EL_URL = "https://api.elevenlabs.io/v1"
MUSIC_MODEL = "music_v2_5"  # music_v1 is retired on 2027-01-31
SFX_MODEL = "eleven_text_to_sound_v2"
# Estimates for the dry run, from ElevenLabs' pricing pages (Dec 2026). The bill is what the API charges.
SFX_CREDITS_PER_S = 40
SFX_CREDITS_AUTO = 200
MUSIC_CREDITS_PER_MIN = 900


def _key(parts: list) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:12]


def sfx_body(e: dict) -> dict:
    body = {"text": e["prompt"], "model_id": e.get("model", SFX_MODEL),
            "prompt_influence": e.get("influence", 0.3), "loop": bool(e.get("loop", False))}
    if e.get("duration"):
        body["duration_seconds"] = float(e["duration"])
    return body


def music_body(m: dict, length_s: float) -> dict:
    return {"prompt": m["prompt"], "model_id": m.get("model", MUSIC_MODEL),
            "music_length_ms": int(max(3, math.ceil(length_s)) * 1000),
            "force_instrumental": bool(m.get("instrumental", True))}


SR = 48000
LOCAL_KINDS = ("whoosh", "riser", "impact", "tick", "chime")


def _lowpass(x: np.ndarray, cutoff: np.ndarray, poles: int = 3) -> np.ndarray:
    """Low-pass with a cutoff (Hz) per sample, for sweeps: `poles` one-pole stages, 6 dB/octave each."""
    a = 1 - np.exp(-2 * np.pi * np.clip(cutoff, 20, SR / 2.2) / SR)
    y = x.astype(np.float64)
    for _ in range(poles):
        out = np.empty_like(y)
        acc = 0.0
        for i in range(len(y)):
            acc += a[i] * (y[i] - acc)
            out[i] = acc
        y = out
    return y


def local_sfx(kind: str, duration: float | None) -> np.ndarray:
    """A synthesized effect, mono at 48 kHz, peak 0.9. Deterministic: the noise has a fixed seed."""
    rng = np.random.default_rng(7)
    d = float(duration or {"whoosh": 0.8, "riser": 1.5, "impact": 1.2, "tick": 0.12, "chime": 1.4}[kind])
    n = max(1, int(SR * d))
    t = np.arange(n) / SR
    u = t / d
    if kind == "whoosh":
        # Noise whose brightness and level swell to a peak at 60% and fall away fast.
        env = np.where(u < 0.6, (u / 0.6) ** 2, np.exp(-(u - 0.6) * 9))
        bright = 300 + 5000 * np.where(u < 0.6, u / 0.6, np.exp(-(u - 0.6) * 5))
        x = _lowpass(rng.standard_normal(n), bright) * env
    elif kind == "riser":
        # A rising tone plus brightening noise, loudest at the end.
        f = 180 * (6.0 ** u)
        tone = np.sin(2 * np.pi * np.cumsum(f) / SR) * 0.5
        x = (tone + _lowpass(rng.standard_normal(n), 400 + 7000 * u) * 0.8) * u ** 2
    elif kind == "impact":
        # A low thump with a falling pitch, and a short noise crack on top.
        f = 40 + 90 * np.exp(-t * 18)
        x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 4.5)
        x += _lowpass(rng.standard_normal(n), np.full(n, 2500.0)) * np.exp(-t * 30) * 0.8
    elif kind == "tick":
        x = (np.sin(2 * np.pi * 2800 * t) * 0.6 + rng.standard_normal(n) * 0.25) * np.exp(-t * 70)
    elif kind == "chime":
        x = sum(a * np.sin(2 * np.pi * f * t) * np.exp(-t * dk)
                for f, a, dk in ((880, 1.0, 3.0), (1320, 0.5, 4.0), (1760, 0.3, 5.5), (2640, 0.15, 7.0)))
    else:
        raise VeditError(f"local effect must be one of {', '.join(LOCAL_KINDS)}, not {kind!r}")
    fade = min(n, int(SR * 0.005))
    x[:fade] *= np.linspace(0, 1, fade)
    x[n - fade:] *= np.linspace(1, 0, fade)
    return (x / (np.max(np.abs(x)) + 1e-9) * 0.9).astype(np.float32)


def ensure_local(video: Video, e: dict) -> Path:
    path = sfx_path(video, e)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        media.write_wav(path, local_sfx(e["local"], e.get("duration")), SR)
    return path


def sfx_path(video: Video, e: dict) -> Path:
    if e.get("file"):
        return video.path(e["file"])
    if e.get("local"):
        # Free to remake, so it lives in work/ rather than gen/.
        return video.work / "sfx" / f"{e['local']}_{_key(['local', e['local'], e.get('duration')])}.wav"
    return video.dir / "gen" / "sfx" / f"{_key(['sfx', sfx_body(e)])}.mp3"


def music_path(video: Video, m: dict, length_s: float) -> Path:
    if m.get("file"):
        return video.path(m["file"])
    # Like AI clips, the key leaves out the length: a re-timed video never pays for new music. A bed
    # shorter than the video loops, and the last seconds fade out.
    body = music_body(m, length_s)
    return video.dir / "gen" / "music" / f"{_key(['music', body['prompt'], body['model_id'], body['force_instrumental']])}.mp3"


def music_length(video: Video, script: dict) -> float | None:
    """The video's length: the script's fixed duration, else the last build's."""
    if script.get("duration"):
        return float(script["duration"])
    scenes = video.work / "scenes.json"
    if scenes.exists():
        table = json.loads(scenes.read_text())["scenes"]
        return float(table[-1]["end"]) if table else None
    return None


def plan(video: Video, script: dict) -> list[dict]:
    """Every sound the script asks ElevenLabs for, once each, with its estimated cost."""
    rows, seen = [], set()
    m = script.get("music")
    if m and m.get("prompt") and not m.get("file"):
        length = music_length(video, script)
        if length is None:
            raise VeditError("The music length comes from the video's length. Run `vedit build` first, "
                             "or set 'duration' in script.json.")
        path = music_path(video, m, length)
        rows.append({"kind": "music", "prompt": m["prompt"], "seconds": math.ceil(length), "path": path,
                     "exists": path.exists(), "credits": round(MUSIC_CREDITS_PER_MIN * math.ceil(length) / 60),
                     "url": f"{EL_URL}/music", "body": music_body(m, length)})
    for e in script.get("sfx") or []:
        if e.get("file") or e.get("local") or not e.get("prompt"):
            continue
        path = sfx_path(video, e)
        if path in seen:
            continue
        seen.add(path)
        dur = e.get("duration")
        rows.append({"kind": "sfx", "prompt": e["prompt"], "seconds": dur, "path": path, "exists": path.exists(),
                     "credits": round(SFX_CREDITS_PER_S * float(dur)) if dur else SFX_CREDITS_AUTO,
                     "url": f"{EL_URL}/sound-generation", "body": sfx_body(e)})
    return rows


def _post(url: str, body: dict, api_key: str, kind: str) -> bytes:
    import requests
    r = requests.post(url, params={"output_format": "mp3_44100_128"},
                      headers={"xi-api-key": api_key, "Content-Type": "application/json"}, json=body, timeout=600)
    if r.status_code == 200:
        return r.content
    if kind == "music" and r.status_code in (401, 402, 403):
        raise VeditError(f"ElevenLabs refused the music request ({r.status_code}). The music API needs a paid "
                         f"plan. Use your own track instead: \"music\": {{\"file\": \"assets/track.mp3\"}}. "
                         f"Details: {r.text[:300]}")
    raise VeditError(f"ElevenLabs returned {r.status_code} for {kind}: {r.text[:500]}")


def generate(rows: list[dict], yes: bool, log=print) -> dict:
    todo = [r for r in rows if not r["exists"]]
    for r in rows:
        secs = f"{r['seconds']}s" if r["seconds"] else "auto"
        state = "exists" if r["exists"] else f"~{r['credits']} credits"
        log(f"  {r['kind']:<5} {secs:>6}  {state:<14} {r['prompt'][:70]}")
    credits = sum(r["credits"] for r in todo)
    if not todo:
        log("nothing to generate")
        return {"made": 0, "credits": 0, "dry_run": False}
    if not yes:
        log(f"DRY RUN: {len(todo)} sound(s), about {credits} ElevenLabs credits. The prompts above go to "
            "ElevenLabs. Re-run with --yes to spend.")
        log(tts.balance_line(tts.balance(), credits))
        return {"made": 0, "credits": credits, "dry_run": True}
    tts.check_balance(credits, "These sounds")
    load_env()
    api_key = os.environ.get("ELEVENLABS_API_KEY")
    if not api_key:
        raise VeditError("Set ELEVENLABS_API_KEY in .env first.")
    for n, r in enumerate(todo, 1):
        data = _post(r["url"], r["body"], api_key, r["kind"])
        r["path"].parent.mkdir(parents=True, exist_ok=True)
        tmp = r["path"].with_suffix(".tmp.mp3")
        tmp.write_bytes(data)
        os.replace(tmp, r["path"])
        r["path"].with_suffix(".json").write_text(json.dumps({"kind": r["kind"], "body": r["body"]}, indent=2))
        log(f"[{n:03d}/{len(todo):03d}] {r['kind']}: {r['path'].name} ({len(data) // 1024} KB)")
    return {"made": len(todo), "credits": credits, "dry_run": False}


def for_edl(video: Video, script: dict, table: list[dict], words: list[dict], total: float,
            find_phrase, tokens) -> tuple[dict | None, list[dict], list[str]]:
    """audio.music and audio.sfx entries for the EDL from the script, for sounds whose files exist."""
    notes: list[str] = []
    music = None
    m = script.get("music")
    if m:
        path = music_path(video, m, total)
        if path.exists():
            keep = ("level_db", "duck_db", "fade_in", "fade_out", "clip_start", "loop", "start")
            music = {"file": video.rel(path), **{k: m[k] for k in keep if k in m}}
        else:
            notes.append("music: not generated yet (`vedit sound`), so the video has no music")
    starts = {row["id"]: row["start"] for row in table}
    sfx = []
    for i, e in enumerate(script.get("sfx") or []):
        path = ensure_local(video, e) if e.get("local") else sfx_path(video, e)
        name = e.get("id") or f"sfx{i + 1:02d}"
        if not path.exists():
            notes.append(f"{name}: not generated yet (`vedit sound`), left out")
            continue
        if "at" in e:
            at = float(e["at"])
        elif e.get("scene") in starts:
            at = starts[e["scene"]]
            if e.get("cue"):
                sw = [w for w in words if w.get("scene") == e["scene"]]
                k = find_phrase([(tokens(w["w"]) or [""])[0] for w in sw], e["cue"])
                if k is None:
                    notes.append(f"{name}: cue {e['cue']!r} is not in scene {e['scene']}, placed at its start")
                else:
                    at = sw[k]["s"]
        else:
            notes.append(f"{name}: needs 'at' or a 'scene' that exists, left out")
            continue
        sfx.append({"id": name, "file": video.rel(path), "at": round(max(0.0, at + float(e.get("offset", 0))), 3),
                    "gain_db": float(e.get("gain_db", -8.0))})
    return music, sfx, notes
