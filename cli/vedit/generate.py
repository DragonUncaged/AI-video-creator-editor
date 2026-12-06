"""Generated videos: a topic and a script in, an EDL out.

script.json holds every scene's narration and visuals. `vedit voice` makes the narration,
`vedit clips` makes AI B-roll, and `vedit build` turns them into edl.json: one segment per scene,
the narration as the only audio source, and every visual as full-frame overlays timed to the
words. From there preview, review, render and verify work exactly as they do for recorded footage.

Segments are contiguous from 0, so for a generated video the master clock is the output clock.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
from pathlib import Path

import numpy as np

from . import aiclips, graphics, media, sound, tts
from .project import Video, VeditError, read_json, write_json
from .transcribe import norm, transcript_path

GRAPHIC_TYPES = set(graphics.TYPES) - {"placeholder"}
VISUAL_TYPES = GRAPHIC_TYPES | {"media", "ai"}
REQUIRED = {"title": "title", "bullets": "items", "flow": "steps", "code": "code", "quote": "text",
            "stat": "value", "media": "file", "ai": "prompt"}
WPS = 2.5        # narration words per second, for estimates before the voice exists
LEAD = 0.15      # a graphic appears this long before the word that cues it
XFADE = 0.25     # crossfade between states of a scene
DIP = 0.25       # fade to and from the background between scenes
MIN_SHOT = 0.6   # shortest time a visual stays up
STOP = set("a an and are as at be but by for from has have how i if in into is it its just like more most not "
           "of on or our so than that the their them then there these they this to up was we what when which "
           "while who why will with you your".split())


def script_path(video: Video):
    return video.dir / "script.json"


def load_script(video: Video) -> dict:
    p = script_path(video)
    if not p.exists():
        raise VeditError("No script.json in this video folder. Write one first (see the generate-video skill).")
    try:
        script = json.loads(p.read_text())
    except json.JSONDecodeError as e:
        raise VeditError(f"script.json is not valid JSON: {e}") from e
    if not script.get("scenes"):
        raise VeditError("script.json has no scenes")
    for i, sc in enumerate(script["scenes"]):
        sc.setdefault("id", f"sc{i + 1:02d}")
        sc["say"] = str(sc.get("say") or "").strip()
    return script


def visuals(sc: dict) -> list[dict]:
    v = sc.get("visual")
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def media_files(script: dict) -> list[str]:
    files = []
    for sc in script["scenes"]:
        for vis in visuals(sc):
            if vis.get("type") == "media" and vis.get("file") and vis["file"] not in files:
                files.append(vis["file"])
    return files


def tokens(text: str) -> list[str]:
    return [t for t in (norm(w) for w in str(text).split()) if t]


def find_phrase(seq: list[str], phrase: str, start: int = 0, stop: int | None = None) -> int | None:
    target = tokens(phrase)
    if not target:
        return None
    stop = len(seq) if stop is None else stop
    for i in range(start, stop - len(target) + 1):
        if seq[i:i + len(target)] == target:
            return i
    return None


def _stem(t: str) -> str:
    return t[:5] if len(t) >= 5 else t


def auto_cue(seq: list[str], text: str, start: int, stop: int) -> int | None:
    """First narration word in [start, stop) that shares a content word with `text`."""
    want = {_stem(t) for t in tokens(text) if t not in STOP and len(t) >= 3}
    for i in range(start, stop):
        if _stem(seq[i]) in want:
            return i
    return None


def state_triggers(vis: dict) -> list[tuple[str | None, str | None]]:
    """(explicit cue, text for an automatic cue) for every state of a graphic after its first."""
    kind = vis["type"]

    def items(key):
        out = []
        for it in vis.get(key, []):
            out.append((it.get("cue"), it.get("text", "")) if isinstance(it, dict) else (None, str(it)))
        return out

    if kind == "bullets":
        its = items("items")
        return its if vis.get("heading") else its[1:]
    if kind == "flow":
        return items("steps")[1:]
    if kind == "code" and vis.get("reveal", "lines") != "all":
        lines = str(vis.get("code", "")).rstrip("\n").split("\n")
        steps = max(1, min(int(vis.get("reveal_steps", min(len(lines), 6))), len(lines)))
        cues = vis.get("cues") or []
        return [(cues[i] if i < len(cues) else None, None) for i in range(steps - 1)]
    return []


def _summary(vis: dict) -> str:
    kind = vis.get("type", "?")
    if kind == "bullets":
        return f"bullets x{len(vis.get('items', []))}"
    if kind == "flow":
        return f"flow x{len(vis.get('steps', []))}"
    if kind == "media":
        return f"media {vis.get('file')}"
    if kind == "ai":
        p = vis.get("prompt", "")
        return f"ai \"{p[:40]}{'...' if len(p) > 40 else ''}\""
    if kind == "title":
        return f"title \"{str(vis.get('title', ''))[:40]}\""
    return kind


def _voice_meta(video: Video, sc: dict, cfg: dict) -> dict | None:
    _, meta = tts.cache_paths(video, sc["id"], tts.key(sc["say"], cfg))
    return read_json(meta) if meta.exists() else None


# ---------------------------------------------------------------------------
# Check

def check(video: Video, script: dict, cfg: dict) -> tuple[list[dict], list[str], list[str]]:
    problems, warnings, rows = [], [], []
    seen = set()
    ai_model = aiclips.settings(script)["model"]
    max_ai = max(aiclips.DURATIONS.get(ai_model, (10,)))
    for sc in script["scenes"]:
        sid, text = sc["id"], sc["say"]
        if sid in seen:
            problems.append(f"scene id {sid!r} is used twice")
        seen.add(sid)
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", sid):
            problems.append(f"{sid}: ids are lowercase letters, digits, - and _")
        if not text:
            problems.append(f"{sid}: no narration ('say')")
        vs = visuals(sc)
        if not vs and not script.get("html"):
            problems.append(f"{sid}: no visual (or set a page for the whole video in \"html\")")
        seq = tokens(text)
        meta = _voice_meta(video, sc, cfg) if text else None
        secs = meta["duration"] if meta else len(seq) / WPS / cfg.get("speed", 1.0)
        for j, vis in enumerate(vs):
            kind = vis.get("type")
            name = f"{sid} visual {j + 1}"
            if kind not in VISUAL_TYPES:
                problems.append(f"{name}: type must be one of {', '.join(sorted(VISUAL_TYPES))}")
                continue
            if not vis.get(REQUIRED[kind]):
                problems.append(f"{name}: {kind} needs '{REQUIRED[kind]}'")
            if kind == "flow" and len(vis.get("steps", [])) < 2:
                problems.append(f"{name}: a flow needs at least two steps")
            if kind == "media" and vis.get("file") and not video.path(vis["file"]).exists():
                warnings.append(f"{name}: missing file {vis['file']} (a placeholder shows until it exists)")
            if kind == "ai" and secs / len(vs) > max_ai + 0.5:
                warnings.append(f"{name}: about {secs / len(vs):.0f}s on screen but {ai_model} makes at most "
                                f"{max_ai}s, so it holds its last frame. Split the scene or add a visual.")
            cues = [vis.get("cue")] if j else []
            cues += [it.get("cue") for it in vis.get("items", []) + vis.get("steps", []) if isinstance(it, dict)]
            cues += vis.get("cues", []) if kind == "code" else []
            for c in filter(None, cues):
                if find_phrase(seq, c) is None:
                    warnings.append(f"{name}: cue {c!r} is not in the narration")
        rows.append({"id": sid, "words": len(seq), "seconds": round(secs, 1), "voiced": meta is not None,
                     "chars": len(text), "visuals": ", ".join(_summary(v) for v in vs)})
    m = script.get("music")
    if m is not None and not (m.get("prompt") or m.get("file")):
        problems.append("music: needs a 'prompt' (ElevenLabs) or a 'file'")
    if m and m.get("file") and not video.path(m["file"]).exists():
        warnings.append(f"music: missing file {m['file']}")
    texts = {sc["id"]: tokens(sc["say"]) for sc in script["scenes"]}
    for i, e in enumerate(script.get("sfx") or []):
        name = e.get("id") or f"sfx{i + 1:02d}"
        if not (e.get("prompt") or e.get("file") or e.get("local")):
            problems.append(f"{name}: needs 'local' (free: {', '.join(sound.LOCAL_KINDS)}), a 'prompt' (ElevenLabs) or a 'file'")
        if e.get("local") and e["local"] not in sound.LOCAL_KINDS:
            problems.append(f"{name}: local effect must be one of {', '.join(sound.LOCAL_KINDS)}")
        if "at" not in e and e.get("scene") not in texts:
            problems.append(f"{name}: needs 'at' (seconds) or a 'scene' id from this script")
        elif e.get("cue") and e.get("scene") in texts and find_phrase(texts[e["scene"]], e["cue"]) is None:
            warnings.append(f"{name}: cue {e['cue']!r} is not in scene {e['scene']}'s narration")
        if e.get("prompt") and e.get("duration") and not 0.5 <= float(e["duration"]) <= 30:
            problems.append(f"{name}: ElevenLabs makes effects from 0.5 to 30 seconds long")
    ats = [(sc["id"], sc["at"]) for sc in script["scenes"] if "at" in sc]
    for (a, x), (b, y) in zip(ats, ats[1:]):
        if not float(y) > float(x):
            problems.append(f"{b}: 'at' {y} must come after {a}'s {x}")
    if script.get("duration") and ats and float(ats[-1][1]) >= float(script["duration"]):
        problems.append(f"{ats[-1][0]}: 'at' {ats[-1][1]} is not before the video's 'duration'")
    from .ocr import unscanned
    for f in unscanned(video, media_files(script)):
        warnings.append(f"{f} has not been scanned for secrets since it last changed: run `vedit ocr-scan --assets`")
    return rows, problems, warnings


# ---------------------------------------------------------------------------
# Timing

def _fill(times: list[float | None], lo: float, hi: float) -> list[float]:
    """Replace None entries by spacing them evenly between their known neighbours."""
    out = list(times)
    i = 0
    while i < len(out):
        if out[i] is not None:
            i += 1
            continue
        j = i
        while j < len(out) and out[j] is None:
            j += 1
        a = out[i - 1] if i > 0 else lo
        b = out[j] if j < len(out) else hi
        for k in range(i, j):
            out[k] = a + (b - a) * (k - i + 1) / (j - i + 1)
        i = j
    return out


def _monotonic(times: list[float], gap: float, hi: float) -> list[float]:
    out = []
    for t in times:
        t = max(t, out[-1] + gap) if out else t
        out.append(min(t, hi))
    return out


def schedule(vs: list[dict], words: list[dict], start: float, end: float) -> list[dict]:
    """When each visual, and each state inside a graphic, comes on screen.

    Returns shots in order: {"vis": j, "state": k, "t": seconds, "how": cue|auto|spread|start}.
    """
    seq = [norm(w["w"]) for w in words]
    speech_end = words[-1]["e"] if words else end
    hi = max(start, min(end - MIN_SHOT / 2, speech_end))

    def at(idx):
        return max(start, words[idx]["s"] - LEAD)

    vstart, vidx, hows = [start], [0], ["start"]
    cursor = 0
    for j, vis in enumerate(vs[1:], 1):
        idx = find_phrase(seq, vis["cue"], cursor) if vis.get("cue") else None
        if idx is None and words:
            idx = max(cursor, round(j * len(words) / len(vs)))
            idx = min(idx, len(words) - 1)
            hows.append("spread")
        else:
            hows.append("cue" if idx is not None else "spread")
        vidx.append(idx if idx is not None else len(words))
        vstart.append(at(idx) if idx is not None else start + (end - start) * j / len(vs))
        cursor = (idx or 0) + 1
    vstart = _monotonic(vstart, MIN_SHOT, hi)

    shots = []
    for j, vis in enumerate(vs):
        a = vstart[j]
        b = vstart[j + 1] if j + 1 < len(vs) else end
        i0 = vidx[j]
        i1 = vidx[j + 1] if j + 1 < len(vs) else len(words)
        shots.append({"vis": j, "state": 0, "t": a, "how": hows[j]})
        trig = state_triggers(vis) if vis.get("type") in GRAPHIC_TYPES else []
        times, how, cur = [], [], i0
        for cue, text in trig:
            idx = None
            if cue:
                idx = find_phrase(seq, cue, cur, i1)
            elif text:
                idx = auto_cue(seq, text, cur, i1)
            if idx is not None:
                times.append(max(a, at(idx)))
                how.append("cue" if cue else "auto")
                cur = idx + 1
            else:
                times.append(None)
                how.append("spread")
        last_word = words[i1 - 1]["e"] if 0 < i1 <= len(words) else b
        times = _monotonic(_fill(times, a, min(b, last_word)), 0.35, max(a, b - 0.2)) if times else []
        for k, (t, h) in enumerate(zip(times, how), 1):
            shots.append({"vis": j, "state": k, "t": t, "how": h})
    return shots


# ---------------------------------------------------------------------------
# Build

def _q(t: float, fps: float) -> float:
    return round(round(t * fps) / fps, 6)


def narration(video: Video, script: dict, cfg: dict, fps: float) -> tuple[Path, list[dict], list[dict], float]:
    """Join the scene clips into gen/voice/narration.wav. Returns (path, placements, words, total).

    Each scene starts on a frame boundary, so when one scene's narration grows, every later scene
    shifts by whole frames, its timing inside its own segment stays identical, and its chunk stays cached.
    """
    pause = float(script.get("pause", 0.45))
    t = float(script.get("lead_in", 0.4))
    missing, place, words, clips = [], [], [], []
    for sc in script["scenes"]:
        c = tts.cached(video, sc["id"], sc["say"], cfg)
        if not c:
            missing.append(sc["id"])
            continue
        wav, w = c
        if "at" in sc and place:
            # A fixed cut: the scene's segment starts at `at` and its voice a beat later.
            prev_end = place[-1]["a"] + place[-1]["dur"]
            if prev_end + 0.15 > float(sc["at"]):
                raise VeditError(f"{place[-1]['id']}: its narration ends at {prev_end:.2f}s, past the next "
                                 f"scene's cut at {sc['at']}s. Shorten it, speed the voice up, or move 'at'.")
            t = float(sc["at"]) + float(sc.get("lead", 0.3))
            place[-1]["pause"] = round(t - prev_end, 4)
        t = math.ceil(t * fps - 1e-6) / fps
        dur = read_json(tts.cache_paths(video, sc["id"], tts.key(sc["say"], cfg))[1])["duration"]
        place.append({"id": sc["id"], "a": round(t, 4), "dur": dur, "pause": float(sc.get("pause", pause)),
                      "at": sc.get("at")})
        words += [{**x, "s": round(x["s"] + t, 3), "e": round(x["e"] + t, 3), "scene": sc["id"]} for x in w]
        clips.append((wav, t))
        t += dur + place[-1]["pause"]
    if missing:
        raise VeditError(f"No {cfg['provider']} voice yet for: {', '.join(missing)}. Run `vedit voice`"
                         + (" (add --yes to spend credits)." if cfg["provider"] == "elevenlabs" else "."))
    end = place[-1]["a"] + place[-1]["dur"]
    if script.get("duration"):
        total = _q(float(script["duration"]), fps)
        if end + 0.2 > total:
            raise VeditError(f"The narration runs to {end:.2f}s, past the {total}s set by 'duration'. "
                             "Cut words, raise the voice speed, or tighten the scene 'at' times.")
    else:
        total = round(end + float(script.get("tail", 1.2)), 4)
    out = video.dir / "gen" / "voice" / "narration.wav"
    stamp = out.with_suffix(".json")
    k = hashlib.sha256(json.dumps([[str(c[0].name), round(c[1], 4)] for c in clips] + [total]).encode()).hexdigest()[:12]
    if not (out.exists() and stamp.exists() and read_json(stamp).get("key") == k):
        buf = np.zeros(int(round(total * tts.SR)) + 1, dtype=np.float32)
        for wav, at in clips:
            x = media.read_audio(wav, tts.SR)
            i = int(round(at * tts.SR))
            buf[i:i + len(x)] += x[: len(buf) - i]
        media.write_wav(out, buf, tts.SR)
        write_json(stamp, {"key": k, "total": total, "scenes": place})
    return out, place, words, total


def build(video: Video, script: dict, cfg: dict, log=print) -> dict:
    rows, problems, _ = check(video, script, cfg)
    if problems:
        raise VeditError("script.json has problems:\n  " + "\n  ".join(problems))
    edl = video.load_edl()
    fps = edl["output"]["fps"]
    style = edl.setdefault("style", {})
    style.setdefault("background", "#0E0F12")
    narr, place, words, total = narration(video, script, cfg, fps)

    # Segment boundaries sit inside the pauses, a little before each scene's voice starts.
    bounds = [0.0]
    for prev, cur in zip(place, place[1:]):
        cut = cur["at"] if cur.get("at") is not None else cur["a"] - min(0.3, prev["pause"] * 0.5)
        bounds.append(_q(cut, fps))
    bounds.append(_q(total, fps) if script.get("duration") else _q(total - 0.5 / fps, fps))

    page = (script.get("html") or {}).get("page")
    if page and not video.path(page).is_file():
        raise VeditError(f"html page {page} does not exist")
    lk = graphics.look_from(edl)
    gdir = video.sub("graphics")
    aspect = "9:16" if edl["output"]["height"] > edl["output"]["width"] else "16:9"
    scenes = {sc["id"]: sc for sc in script["scenes"]}
    segments, overlays, table, needs = [], [], [], {}
    for n, pl in enumerate(place):
        sc = scenes[pl["id"]]
        S, E = bounds[n], bounds[n + 1]
        sw = [w for w in words if w["scene"] == sc["id"]]
        vs = [] if page else visuals(sc)
        shots = schedule(vs, sw, S, E) if vs else []
        files = {}
        for j, vis in enumerate(vs):
            kind = vis["type"]
            if kind in GRAPHIC_TYPES:
                files[j] = [video.rel(p) for p in graphics.render_states(kind, vis, lk, gdir, f"{sc['id']}_{j}")]
            elif kind == "media":
                path = video.path(vis["file"])
                files[j] = [vis["file"]] if path.exists() else [video.rel(p) for p in graphics.render_states(
                    "placeholder", {"label": "Missing file", "text": vis["file"]}, lk, gdir, f"{sc['id']}_{j}_m")]
        ai_rows = {} if page else {r["index"]: r for r in aiclips.requests_for(video, {**script, "scenes": [sc]}, aspect, {})}
        for i, sh in enumerate(shots):
            j = sh["vis"]
            vis = vs[j]
            t0 = _q(sh["t"], fps)
            t1 = _q(min(E, shots[i + 1]["t"] + XFADE), fps) if i + 1 < len(shots) else E
            if t1 - t0 < 2 / fps:
                continue
            first, last = i == 0, i + 1 == len(shots)
            ov = {"id": f"g_{sc['id']}_{i:02d}", "gen": True, "start": t0, "end": t1, "rect": [0, 0, 1, 1],
                  "fade_in": (0.5 if n == 0 else DIP) if first else XFADE,
                  "fade_out": (0.6 if n + 1 == len(place) else DIP) if last else 0}
            if vis["type"] == "ai":
                row = ai_rows[j]
                needs[(sc["id"], j)] = (shots[i + 1]["t"] if i + 1 < len(shots) else E) - sh["t"]
                if row["exists"]:
                    ov.update(file=video.rel(row["path"]), fit="cover", on_end="hold", clip_start=vis.get("clip_start", 0.0))
                else:
                    ph = graphics.render_states("placeholder", {"label": "AI clip not generated yet",
                                                                "text": row["prompt"]}, lk, gdir, f"{sc['id']}_{j}_ai")
                    ov.update(file=video.rel(ph[0]))
            elif vis["type"] == "media":
                f = files[j][0]
                is_img = video.path(f).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")
                fit = vis.get("fit")
                if not fit:
                    # Cover crops to fill the frame. A landscape screenshot in a 9:16 Short would lose
                    # most of itself that way, so mismatched orientations are letterboxed instead.
                    info = media.probe(video.path(f))
                    out_land = edl["output"]["width"] >= edl["output"]["height"]
                    fit = "cover" if (info.get("width", 1) >= info.get("height", 1)) == out_land else "contain"
                ov.update(file=f, fit=fit, on_end=vis.get("on_end", "hold"),
                          clip_start=vis.get("clip_start", 0.0))
                rects = [b["rect"] for b in (script.get("blurs") or {}).get(vis["file"], [])]
                if rects and f == vis["file"]:
                    ov["blurs"] = rects
                motion = vis.get("motion", "push" if is_img else None)
                if motion:
                    ov["motion"] = motion
            else:
                states = files[j]
                ov.update(file=states[min(sh["state"], len(states) - 1)])
            overlays.append(ov)
        segments.append({"id": sc["id"], "start": S, "end": E, "layout": "black", "gen": True, "text": sc["say"]})
        table.append({"id": sc["id"], "start": S, "end": E, "voice": [pl["a"], round(pl["a"] + pl["dur"], 3)],
                      "shots": [{"vis": s["vis"], "state": s["state"], "t": round(s["t"], 2), "how": s["how"]} for s in shots]})

    info = media.probe(narr)
    edl["sources"]["voice"] = {"path": video.rel(narr), "proxy": None, "role": "audio", "offset": 0.0,
                               "original": None, "fingerprint": media.fingerprint(narr), **info}
    edl["audio"].update(source="voice", clean=None)
    edl["reference"] = "voice"
    edl["layout"]["default"] = "black"
    edl["layout"]["background"] = style["background"]
    if page:
        # One animated page for the whole video. Its clock is the output clock, so it can read
        # the scene and word times from window.VEDIT.
        overlays = [{"id": "g_html", "gen": True, "html": page, "file": page, "start": 0.0, "end": bounds[-1],
                     "rect": [0, 0, 1, 1], "fade_in": 0, "fade_out": 0, "on_end": "hold"}]
        if script["html"].get("captions") == "page":
            edl.setdefault("captions", {})["enabled"] = False
    edl["segments"] = segments
    edl["overlays"] = [o for o in edl.get("overlays", []) if not o.get("gen")] + overlays
    if "music" in script or "sfx" in script:
        music, sfx, notes = sound.for_edl(video, script, table, words, bounds[-1], find_phrase, tokens)
        for line in notes:
            log(line)
        if "music" in script:
            edl["audio"]["music"] = music
        if "sfx" in script:
            edl["audio"]["sfx"] = sfx
    edl["generated"] = {"script": "script.json", "voice": cfg["provider"], "built": time.strftime("%Y-%m-%dT%H:%M:%S")}
    video.save_edl(edl)
    write_json(transcript_path(video, "voice"), {
        "source": "voice", "fingerprint": edl["sources"]["voice"]["fingerprint"], "provider": f"tts:{cfg['provider']}",
        "model": cfg.get("model"), "language": None, "duration": total, "words": words})
    write_json(video.work / "scenes.json", {"built": edl["generated"]["built"], "scenes": table,
                                            "ai_needs": [[k[0], k[1], round(v, 2)] for k, v in needs.items()]})
    return {"scenes": len(segments), "overlays": len(overlays), "duration": bounds[-1], "table": table}


def ai_needs(video: Video) -> dict[tuple[str, int], float]:
    """On-screen seconds per AI visual from the last build, so clips are made long enough."""
    p = video.work / "scenes.json"
    if not p.exists():
        return {}
    return {(s, int(i)): float(v) for s, i, v in read_json(p).get("ai_needs", [])}
