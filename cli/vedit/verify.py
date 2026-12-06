"""Checks on a rendered file: length, loudness, pops at cuts, and whether the words that should be there are."""
from __future__ import annotations

import difflib
import tempfile
from pathlib import Path

from . import media, visuals
from .edl import fmt_time, place
from .project import Video, VeditError
from .transcribe import is_filler, master_words, norm, transcribe_wav


def run(video: Video, edl: dict, final: bool, sheets: bool, retranscribe: bool, provider: str) -> tuple[list[str], list[str]]:
    """Returns (report lines, problems)."""
    src = video.out / ("final.mp4" if final else "preview.mp4")
    if not src.exists():
        raise VeditError(f"No {src.name}. Run `vedit {'render' if final else 'preview'}` first.")
    placed = place(edl)
    expected = placed[-1].out_end if placed else 0
    info = media.probe(src)
    lines, problems = [f"file      {video.rel(src)}  {info.get('width')}x{info.get('height')} @ {info.get('fps')} fps"], []
    lines.append(f"duration  {fmt_time(info['duration'])} (EDL says {fmt_time(expected)})")
    if abs(info["duration"] - expected) > 0.1:
        problems.append(f"duration is {info['duration'] - expected:+.2f}s off the EDL: the render is stale or broken")
    want = edl["output"] if final else edl["preview"]
    if (info.get("width"), info.get("height")) != (want["width"], want["height"]):
        problems.append(f"size is {info.get('width')}x{info.get('height')}, expected {want['width']}x{want['height']}")

    loud = media.ebur128(src)
    target, tp = edl["audio"].get("target_lufs", -14.0), edl["audio"].get("true_peak", -1.5)
    lines.append(f"loudness  {loud.get('integrated')} LUFS integrated, true peak {loud.get('true_peak')} dBFS, LRA {loud.get('lra')} LU")
    if loud.get("integrated") is not None and abs(loud["integrated"] - target) > 1.0:
        problems.append(f"integrated loudness {loud['integrated']} LUFS is more than 1 LU from the {target} target")
    if loud.get("true_peak") is not None and loud["true_peak"] > tp + 0.5:
        problems.append(f"true peak {loud['true_peak']} dBFS is above the {tp} ceiling")

    spikes = visuals.join_spikes(video, placed, final)
    lines.append(f"cuts      {max(0, len(placed) - 1)} joins, {len(spikes)} with a level spike")
    for sid, t, ratio in spikes:
        problems.append(f"possible pop at {fmt_time(t)} (start of {sid}), {ratio:.1f}x louder than around it")

    if sheets:
        paths = visuals.cut_sheets(video, placed, final=final)
        lines.append(f"sheets    {len(paths)} cut sheet(s): " + ", ".join(video.rel(p) for p in paths))

    if retranscribe:
        words = master_words(video, edl)
        exp = [norm(w["w"]) for p in placed for w in words
               if w.get("type") != "event" and p.start <= (w["s"] + w["e"]) / 2 < p.end and not is_filler(w["w"])]
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "out.wav"
            media.ffmpeg("-i", src, "-vn", "-ac", "1", "-ar", "16000", wav)
            got_words, _ = transcribe_wav(wav, provider)
        heard = [w for w in got_words if norm(w["w"]) and not is_filler(w["w"])]
        got = [norm(w["w"]) for w in heard]
        exp = [w for w in exp if w]
        sm = difflib.SequenceMatcher(a=exp, b=got, autojunk=False)
        lines.append(f"words     {sm.ratio() * 100:.1f}% match between the EDL text and a fresh transcript of the render")
        for op, a0, a1, b0, b1 in sm.get_opcodes():
            if op == "equal":
                continue
            t = heard[min(b0, len(heard) - 1)]["s"] if heard else 0
            if op in ("delete", "replace") and a1 - a0 >= 2:
                problems.append(f"near {fmt_time(t)}: expected '{' '.join(exp[a0:a1])}' but heard '{' '.join(got[b0:b1])}'")
            elif op == "insert" and b1 - b0 >= 2:
                problems.append(f"near {fmt_time(t)}: extra words '{' '.join(got[b0:b1])}' (a cut that missed?)")
    return lines, problems
