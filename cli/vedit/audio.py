"""Audio jobs: syncing sources, finding silences, cleaning the voice track, assembling the timeline."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import numpy as np

from . import media
from .edl import Placed
from .project import Video, VeditError, write_json

SYNC_SR = 4000


# ---------------------------------------------------------------------------
# Sync

def _prep(x: np.ndarray) -> np.ndarray:
    x = x - x.mean()
    # Remove slow rumble so the correlation locks onto speech transients, not room tone.
    k = SYNC_SR // 50
    if len(x) > k:
        x = x - np.convolve(x, np.ones(k) / k, mode="same")
    s = x.std()
    return x / s if s > 0 else x


def find_lag(ref: np.ndarray, other: np.ndarray) -> tuple[float, float]:
    """Seconds to add to master time to get `other`'s time, plus a confidence score.

    corr[k] = sum_t ref[t + k] * other[t]; a peak at k means other's t lines up with ref's t + k,
    so other_time = master_time - k / sr.
    """
    a, b = _prep(ref), _prep(other)
    n = 1 << int(np.ceil(np.log2(len(a) + len(b))))
    corr = np.fft.irfft(np.fft.rfft(a, n) * np.conj(np.fft.rfft(b, n)), n)
    k = int(np.argmax(corr))
    peak = corr[k]
    if k > n // 2:
        k -= n
    confidence = float(peak / (np.std(corr) * np.sqrt(np.log(n)) + 1e-9))
    return -k / SYNC_SR, confidence


def sync(video: Video, edl: dict, reference: str | None, window: float) -> list[str]:
    srcs = {sid: s for sid, s in edl["sources"].items() if s.get("has_audio")}
    if not srcs:
        raise VeditError("No sources with audio to sync.")
    ref = reference or edl.get("reference") or edl["audio"].get("source") or next(
        (sid for sid, s in srcs.items() if s["role"] == "audio"), next(iter(srcs)))
    if ref not in srcs:
        raise VeditError(f"Reference '{ref}' has no audio.")
    ref_audio = media.read_audio(video.path(srcs[ref]["path"]), SYNC_SR, 0, window)
    edl["reference"] = ref
    edl["sources"][ref]["offset"] = 0.0
    report = [f"{ref}: reference (offset 0.000)"]
    for sid, src in edl["sources"].items():
        if sid == ref:
            continue
        if not src.get("has_audio"):
            report.append(f"{sid}: no audio track, offset left at {src.get('offset', 0.0):+.3f}. "
                          "Set it by hand (match a visible event) or re-record with the mic on.")
            continue
        other = media.read_audio(video.path(src["path"]), SYNC_SR, 0, window)
        lag, conf = find_lag(ref_audio, other)
        src["offset"] = round(lag, 4)
        src["sync_confidence"] = round(conf, 1)
        flag = "" if conf >= 8 else "  LOW CONFIDENCE: check with `vedit timeline` before trusting it"
        report.append(f"{sid}: offset {lag:+.3f}s (confidence {conf:.1f}){flag}")
    return report


# ---------------------------------------------------------------------------
# Silences

def levels(x: np.ndarray, sr: int, hop: float = 0.01) -> np.ndarray:
    n = int(sr * hop)
    frames = len(x) // n
    if frames == 0:
        return np.zeros(0)
    rms = np.sqrt(np.mean(x[: frames * n].reshape(frames, n) ** 2, axis=1) + 1e-12)
    return 20 * np.log10(rms)


def noise_profile(x: np.ndarray, sr: int) -> dict:
    db = levels(x, sr, 0.5)
    if len(db) == 0:
        raise VeditError("Audio is empty.")
    floor, speech = float(np.percentile(db, 10)), float(np.percentile(db, 90))
    return {"floor_db": round(floor, 1), "speech_db": round(speech, 1),
            "threshold_db": round(floor + max(4.0, 0.3 * (speech - floor)), 1)}


def find_silences(x: np.ndarray, sr: int, min_dur: float, threshold_db: float | None = None) -> tuple[list[tuple[float, float]], dict]:
    """Runs quieter than a threshold set relative to the room's noise floor, not a fixed dB value."""
    prof = noise_profile(x, sr)
    thr = prof["threshold_db"] if threshold_db is None else threshold_db
    prof["threshold_db"] = thr
    hop = 0.01
    quiet = levels(x, sr, hop) < thr
    # Ignore blips under 50 ms in either direction (clicks, breaths at the threshold).
    k = 5
    smooth = np.convolve(quiet.astype(float), np.ones(k) / k, mode="same") > 0.5
    out, start = [], None
    for i, q in enumerate(np.append(smooth, False)):
        if q and start is None:
            start = i
        elif not q and start is not None:
            if (i - start) * hop >= min_dur:
                out.append((round(start * hop, 3), round(i * hop, 3)))
            start = None
    return out, prof


def voice_track(video: Video, edl: dict) -> tuple[Path, float]:
    """The cleaned voice file if there is one, else the audio source. Returns (path, offset)."""
    sid = edl["audio"].get("source")
    if not sid:
        raise VeditError("No audio source set. Run `vedit sync` or set audio.source in edl.json.")
    off = edl["sources"][sid].get("offset", 0.0)
    clean = video.path(edl["audio"].get("clean"))
    if clean and clean.exists():
        return clean, off
    return video.path(edl["sources"][sid]["path"]), off


def silences(video: Video, edl: dict, min_dur: float, threshold_db: float | None) -> dict:
    path, off = voice_track(video, edl)
    sr = 16000
    x = media.read_audio(path, sr)
    spans, prof = find_silences(x, sr, min_dur, threshold_db)
    data = {**prof, "min_dur": min_dur, "clock": "master",
            "silences": [[round(a - off, 3), round(b - off, 3)] for a, b in spans]}
    write_json(video.work / "silences.json", data)
    return data


# ---------------------------------------------------------------------------
# Cleanup

DENOISE = {"off": None, "light": "afftdn=nr=10:nf=-40:tn=1", "strong": "afftdn=nr=20:nf=-35:tn=1"}


def clean(video: Video, edl: dict, highpass: int, denoise: str, compress: bool) -> Path:
    """High-pass, noise reduction and gentle compression on the whole voice track.

    Loudness normalization happens later, on the assembled timeline, so the target holds for the cut.
    """
    sid = edl["audio"].get("source")
    if not sid:
        raise VeditError("No audio source. Run `vedit sync` first, or set audio.source in edl.json.")
    if denoise not in DENOISE:
        raise VeditError(f"--denoise must be one of {', '.join(DENOISE)}")
    chain = [f"highpass=f={highpass}"] if highpass else []
    if DENOISE[denoise]:
        chain.append(DENOISE[denoise])
    if compress:
        chain.append("acompressor=threshold=-20dB:ratio=3:attack=10:release=120:makeup=2")
    out = video.sub("audio") / "clean.wav"
    src = video.path(edl["sources"][sid]["path"])
    media.ffmpeg("-i", src, "-vn", "-ac", "1", "-ar", "48000", *(["-af", ",".join(chain)] if chain else []),
                 "-c:a", "pcm_f32le", out)
    edl["audio"]["clean"] = video.rel(out)
    edl["audio"]["clean_chain"] = ",".join(chain)
    return out


# ---------------------------------------------------------------------------
# Timeline assembly

def assemble(samples: np.ndarray, sr: int, offset: float, placed: list[Placed], fade: float = 0.03) -> np.ndarray:
    """Cut the voice track to the timeline with a short fade at every join, so cuts never click.

    Output positions come from frame numbers, so audio length matches video length exactly.
    """
    total = round(placed[-1].out_end * sr) if placed else 0
    out = np.zeros(total, dtype=np.float32)
    nf = max(1, int(fade * sr))
    ramp = (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, nf))).astype(np.float32)
    for p in placed:
        o0, o1 = round(p.out_start * sr), round(p.out_end * sr)
        n = o1 - o0
        a = round((p.start + offset) * sr)
        piece = np.zeros(n, dtype=np.float32)
        lo, hi = max(a, 0), min(a + n, len(samples))
        if hi > lo:
            piece[lo - a: hi - a] = samples[lo:hi]
        k = min(nf, n // 2)
        if k:
            r = ramp if k == nf else (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, k))).astype(np.float32)
            piece[:k] *= r
            piece[n - k:] *= r[::-1]
        out[o0:o1] = piece
    return out


def speech_activity(x: np.ndarray, sr: int, attack: float = 0.06, release: float = 0.4) -> np.ndarray:
    """Per-sample 0..1 envelope: 1 while someone speaks. Gaps under 0.3 s count as speech, so music
    under a sentence stays down instead of pumping between words."""
    win = max(1, int(sr * 0.02))
    n = len(x) // win
    if n == 0:
        return np.zeros(len(x), dtype=np.float32)
    db = 20 * np.log10(np.sqrt(np.mean(x[: n * win].reshape(n, win) ** 2, axis=1)) + 1e-9)
    loud = db[db > -60]
    if not len(loud):
        return np.zeros(len(x), dtype=np.float32)
    active = (db > max(-50.0, np.percentile(loud, 90) - 26)).astype(np.float32)
    active = (np.convolve(active, np.ones(15), mode="same") > 0).astype(np.float32)
    up, down = 1 - np.exp(-0.02 / attack), 1 - np.exp(-0.02 / release)
    env = np.empty(n, dtype=np.float32)
    e = 0.0
    for i, a in enumerate(active):
        e += (up if a > e else down) * (a - e)
        env[i] = e
    return np.interp(np.arange(len(x)), (np.arange(n) + 0.5) * win, env).astype(np.float32)


def _active_rms(x: np.ndarray, sr: int) -> float:
    """RMS of the loud part of a signal: the frames within 20 dB of its loudest."""
    win = max(1, int(sr * 0.05))
    n = len(x) // win
    if n == 0:
        return float(np.sqrt(np.mean(x ** 2)) + 1e-9) if len(x) else 1e-9
    rms = np.sqrt(np.mean(x[: n * win].reshape(n, win) ** 2, axis=1))
    keep = rms[rms > rms.max() * 0.1]
    return float(np.sqrt(np.mean(keep ** 2)) + 1e-9)


def mix_beds(voice: np.ndarray, sr: int, music: dict | None = None, sfx: list[dict] = ()) -> np.ndarray:
    """Mix a music bed and sound effects under the assembled voice, all on the output clock.

    Levels are relative to the speech, so they hold whatever the voice's own level is:
      music: {"samples", "level_db" (vs speech, default -14), "duck_db" (extra drop while speaking,
              default 9), "start", "fade_in", "fade_out", "loop"}
      sfx:   [{"samples", "at", "gain_db" (vs speech, default -8)}]
    """
    out = voice.astype(np.float32).copy()
    n = len(out)
    ref = _active_rms(voice, sr) if np.any(voice) else 0.1
    if music is not None and len(music["samples"]):
        m = music["samples"].astype(np.float32)
        a = max(0, round(music.get("start", 0.0) * sr))
        need = n - a
        if len(m) < need and music.get("loop", True):
            m = np.tile(m, need // len(m) + 1)
        m = m[:need]
        bed = np.zeros(n, dtype=np.float32)
        bed[a:a + len(m)] = m * (ref * 10 ** (music.get("level_db", -14.0) / 20) / _active_rms(m, sr))
        fi, fo = int(music.get("fade_in", 0.5) * sr), int(music.get("fade_out", 1.5) * sr)
        end = a + len(m)
        if fi:
            bed[a:a + fi] *= np.linspace(0, 1, min(fi, len(m)), dtype=np.float32)
        if fo:
            k = min(fo, len(m))
            bed[end - k:end] *= np.linspace(1, 0, k, dtype=np.float32)
        bed *= 10 ** (-music.get("duck_db", 9.0) * speech_activity(voice, sr) / 20)
        out += bed
    for e in sfx:
        x = e["samples"].astype(np.float32)
        i = round(e["at"] * sr)
        if i >= n or not len(x):
            continue
        if i < 0:
            x, i = x[-i:], 0
        x = x[: n - i] * (ref * 10 ** (e.get("gain_db", -8.0) / 20) / _active_rms(x, sr))
        out[i:i + len(x)] += x
    return out


def _measure(src: Path, target: float, true_peak: float) -> dict:
    first = subprocess.run([media.FFMPEG, "-hide_banner", "-nostdin", "-i", str(src), "-af",
                            f"loudnorm=I={target}:TP={true_peak}:LRA=11:print_format=json", "-f", "null", "-"],
                           capture_output=True)
    text = first.stderr.decode(errors="replace")
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", text, re.S)
    if not m:
        raise VeditError("loudnorm measurement failed:\n" + text[-800:])
    return json.loads(m.group(0))


def loudnorm(src: Path, dst: Path, target: float, true_peak: float) -> dict:
    """Two-pass EBU R128 normalization in linear mode (a single gain, no pumping).

    A single gain only reaches the target if the peaks have room. Speech with sharp peaks (some
    TTS voices, plosives close to the mic) is gained and limited first; otherwise loudnorm would
    quietly fall back to dynamic mode and land short of the target.
    """
    meas = _measure(src, target, true_peak)
    if meas["input_i"] in ("-inf", float("-inf")) or float(meas["input_i"]) == float("-inf"):
        media.ffmpeg("-i", src, "-c:a", "pcm_f32le", dst)
        return meas
    cur, temps = src, []
    limit = 10 ** ((true_peak - 1.0) / 20)
    for k in range(3):
        gain = target - float(meas["input_i"])
        if float(meas["input_tp"]) + gain <= true_peak - 0.2:
            break
        # Bring it up to the target, then limit the peaks that now poke through. Limiting costs
        # a little loudness, so a second pass closes the gap. latency=true removes the limiter's
        # lookahead delay, which would otherwise put the sound about 6 ms behind the picture.
        nxt = dst.with_name(f"{dst.stem}.lim{k}.wav")
        temps.append(nxt)
        media.ffmpeg("-i", cur, "-af", f"volume={gain:.3f}dB,alimiter=limit={limit:.4f}:attack=3:release=60:level=false:latency=true",
                     "-c:a", "pcm_f32le", nxt)
        cur = nxt
        meas = _measure(cur, target, true_peak)
        meas["limited"] = k + 1
    af = (f"loudnorm=I={target}:TP={true_peak}:LRA=11:measured_I={meas['input_i']}:measured_TP={meas['input_tp']}:"
          f"measured_LRA={meas['input_lra']}:measured_thresh={meas['input_thresh']}:offset={meas['target_offset']}:"
          "linear=true,aresample=48000")
    try:
        media.ffmpeg("-i", cur, "-af", af, "-c:a", "pcm_f32le", dst)
    finally:
        for t in temps:
            t.unlink(missing_ok=True)
    return meas
