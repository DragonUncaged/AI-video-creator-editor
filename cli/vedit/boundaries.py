"""Ground-truth risky cut edges by re-transcribing a short window around each one.

On retake-heavy footage, a full-file transcript can merge repeated lines and put words in the wrong
place by whole seconds. A 3-second window around one edge has only one take in it, so its word
times are much more reliable.
"""
from __future__ import annotations

from collections import Counter

from . import media
from .audio import voice_track
from .project import Video
from .transcribe import norm, transcribe_samples, words_between

SR = 16000


def _ngrams(ws: list[str], n: int = 3) -> list[tuple[str, ...]]:
    return [tuple(ws[i:i + n]) for i in range(len(ws) - n + 1)]


def risky_edges(edl: dict, words: list[dict], horizon: float = 60.0) -> set[tuple[str, str]]:
    """Edges whose nearby words also appear elsewhere within `horizon` seconds: retake zones."""
    spoken = [w for w in words if w.get("type") != "event"]
    risky = set()
    for seg in edl["segments"]:
        for edge, t in (("start", seg["start"]), ("end", seg["end"])):
            near = [norm(w["w"]) for w in words_between(spoken, t - 2.0, t + 2.0)]
            around = [norm(w["w"]) for w in words_between(spoken, t - horizon, t + horizon)]
            grams = Counter(_ngrams(around))
            if any(grams[g] > 1 for g in _ngrams(near)):
                risky.add((seg["id"], edge))
    return risky


def check(video: Video, edl: dict, words: list[dict], provider: str, window: float, all_edges: bool,
          pad_before: float, pad_after: float, log=print) -> list[dict]:
    path, off = voice_track(video, edl)
    spoken = [w for w in words if w.get("type") != "event"]
    targets = None if all_edges else risky_edges(edl, words)
    log(f"checking {'all' if all_edges else len(targets)} edge(s)")
    results = []
    for seg in edl["segments"]:
        for edge in ("start", "end"):
            if targets is not None and (seg["id"], edge) not in targets:
                continue
            t = seg[edge]
            inside = [w for w in spoken if seg["start"] <= (w["s"] + w["e"]) / 2 < seg["end"]]
            if not inside:
                continue
            ref = inside[0] if edge == "start" else inside[-1]
            a = t - window
            samples = media.read_audio(path, SR, a + off, 2 * window)
            got = transcribe_samples(samples, SR, provider)
            same = [g for g in got if norm(g["w"]) == norm(ref["w"])]
            if not same:
                results.append({"segment": seg["id"], "edge": edge, "word": ref["w"], "status": "not found in window"})
                continue
            best = min(same, key=lambda g: abs(a + g["s"] - ref["s"]))
            real_s, real_e = a + best["s"], a + best["e"]
            delta = (real_s - ref["s"]) if edge == "start" else (real_e - ref["e"])
            new = real_s - pad_before if edge == "start" else real_e + pad_after
            results.append({"segment": seg["id"], "edge": edge, "word": ref["w"], "delta": round(delta, 3),
                            "current": t, "suggested": round(new, 3),
                            "status": "ok" if abs(delta) < 0.08 else "moved"})
    return results


def apply(edl: dict, results: list[dict]) -> int:
    by_id = {s["id"]: s for s in edl["segments"]}
    n = 0
    for r in results:
        if r.get("status") == "moved":
            by_id[r["segment"]][r["edge"]] = r["suggested"]
            n += 1
    return n
