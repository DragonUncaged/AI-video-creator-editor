"""Thin wrappers over ffmpeg and ffprobe."""
from __future__ import annotations

import functools
import hashlib
import json
import os
import shutil
import struct
import subprocess
from fractions import Fraction
from pathlib import Path

import numpy as np

from .project import VeditError

FFMPEG = os.environ.get("VEDIT_FFMPEG", "ffmpeg")
FFPROBE = os.environ.get("VEDIT_FFPROBE", "ffprobe")


@functools.cache
def ffmpeg_major() -> int | None:
    """ffmpeg's major version, or None for builds that don't say (git snapshots print `N-12345-g...`)."""
    import re
    try:
        first = subprocess.run([FFMPEG, "-version"], capture_output=True, text=True).stdout.split("\n")[0]
    except OSError:
        return None
    m = re.search(r"version n?(\d+)\.", first)
    return int(m.group(1)) if m else None


def filter_script_option() -> str:
    """The option that reads a filter graph from a file.

    ffmpeg 7 added `-/filter_complex <file>` and deprecated `-filter_complex_script`, which later
    releases drop. Older ffmpeg (Ubuntu 24.04 ships 6.1) only knows the script form.
    """
    major = ffmpeg_major()
    return "-filter_complex_script" if major is not None and major < 7 else "-/filter_complex"


def low_priority_prefix(efficiency_cores: bool = False) -> list[str]:
    """nice keeps ffmpeg from starving the foreground. taskpolicy -b also pins it to efficiency cores (slower)."""
    prefix = ["nice", "-n", "19"]
    if efficiency_cores and shutil.which("taskpolicy"):
        prefix = ["taskpolicy", "-b", *prefix]
    return prefix


def run(cmd: list[str], *, prefix: list[str] | None = None, input: bytes | None = None) -> subprocess.CompletedProcess:
    full = [*(prefix or []), *map(str, cmd)]
    p = subprocess.run(full, capture_output=True, input=input)
    if p.returncode != 0:
        err = p.stderr.decode(errors="replace").strip().splitlines()
        raise VeditError(f"{Path(full[len(prefix or [])]).name} exited with {p.returncode}:\n" + "\n".join(err[-25:]))
    return p


def ffmpeg(*args, prefix: list[str] | None = None) -> subprocess.CompletedProcess:
    return run([FFMPEG, "-hide_banner", "-nostdin", "-y", "-loglevel", "error", *args], prefix=prefix)


def _fps(stream: dict) -> float | None:
    for key in ("avg_frame_rate", "r_frame_rate"):
        v = stream.get(key)
        if v and v != "0/0":
            f = Fraction(v)
            if f > 0:
                return round(float(f), 3)
    return None


def _rotation(stream: dict) -> int:
    for sd in stream.get("side_data_list", []) or []:
        if "rotation" in sd:
            return int(round(float(sd["rotation"])))
    tag = (stream.get("tags") or {}).get("rotate")
    return int(tag) if tag else 0


def probe(path: Path) -> dict:
    p = run([FFPROBE, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)])
    info = json.loads(p.stdout)
    fmt = info.get("format", {})
    v = next((s for s in info["streams"] if s["codec_type"] == "video" and not (s.get("disposition") or {}).get("attached_pic")), None)
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    out = {
        "duration": round(float(fmt.get("duration") or (v or a or {}).get("duration") or 0), 3),
        "has_video": v is not None,
        "has_audio": a is not None,
    }
    if v:
        w, h, rot = int(v["width"]), int(v["height"]), _rotation(v)
        if abs(rot) in (90, 270):
            w, h = h, w
        out.update(width=w, height=h, fps=_fps(v), vcodec=v.get("codec_name"), rotation=rot)
    if a:
        out.update(audio_rate=int(a.get("sample_rate") or 0), audio_channels=int(a.get("channels") or 0))
    return out


def fingerprint(path: Path) -> str:
    """Size, mtime and three 4 MB samples. Hashing a whole 4K file would take minutes."""
    st = path.stat()
    h = hashlib.sha256(f"{st.st_size}:{int(st.st_mtime)}".encode())
    piece = 4 << 20
    with open(path, "rb") as f:
        for off in (0, max(0, st.st_size // 2 - piece // 2), max(0, st.st_size - piece)):
            f.seek(off)
            h.update(f.read(piece))
    return h.hexdigest()[:16]


def read_audio(path: Path, sr: int = 16000, start: float | None = None, dur: float | None = None) -> np.ndarray:
    """Decode mono float32 samples. Times are in the file's own clock."""
    args = [FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error"]
    pad = 0
    if start is not None:
        if start < 0:
            pad = int(round(-start * sr))
            dur = None if dur is None else dur + start
            start = 0.0
        args += ["-ss", f"{start:.4f}"]
    if dur is not None:
        if dur <= 0:
            return np.zeros(pad, dtype=np.float32)
        args += ["-t", f"{dur:.4f}"]
    args += ["-i", str(path), "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
    p = run(args)
    samples = np.frombuffer(p.stdout, dtype=np.float32)
    return np.concatenate([np.zeros(pad, dtype=np.float32), samples]) if pad else samples.copy()


def write_wav(path: Path, samples: np.ndarray, sr: int) -> None:
    """32-bit float mono WAV."""
    data = np.asarray(samples, dtype="<f4").tobytes()
    header = b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE"
    header += b"fmt " + struct.pack("<IHHIIHH", 16, 3, 1, sr, sr * 4, 4, 32)
    header += b"data" + struct.pack("<I", len(data))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.wav")
    tmp.write_bytes(header + data)
    os.replace(tmp, path)


def extract_frame(src: Path, t: float, out: Path, width: int | None = None) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    vf = ["-vf", f"scale={width}:-2"] if width else []
    ffmpeg("-ss", f"{max(0.0, t):.3f}", "-i", src, "-frames:v", "1", *vf, out)
    if not out.exists():
        raise VeditError(f"No frame at {t:.2f}s in {src.name} (past the end?)")
    return out


@functools.lru_cache(maxsize=None)
def hardware_h264() -> bool:
    """Use VideoToolbox unless VEDIT_ENCODER=x264 or this ffmpeg lacks it (Linux, Windows, some CI runners)."""
    if os.environ.get("VEDIT_ENCODER", "").lower() in ("x264", "software"):
        return False
    out = subprocess.run([FFMPEG, "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    return "h264_videotoolbox" in out


def h264_args(bitrate: str, crf: int = 23) -> list[str]:
    """Fast H.264 for proxies and previews: hardware when there is some, x264 otherwise."""
    if hardware_h264():
        return ["-c:v", "h264_videotoolbox", "-b:v", bitrate]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf)]


def make_proxy(src: Path, dst: Path, width: int, has_video: bool) -> None:
    """720p-class proxy with a short GOP so preview renders seek fast. Timestamps match the source."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.stem + ".tmp" + dst.suffix)
    if has_video:
        ffmpeg("-i", src, "-vf", f"scale={width}:-2", *h264_args("6M", 20), "-g", "15",
               "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", tmp)
    else:
        ffmpeg("-i", src, "-vn", "-c:a", "aac", "-b:a", "128k", tmp)
    os.replace(tmp, dst)


def ebur128(path: Path) -> dict:
    """Integrated loudness, loudness range and true peak of a file's audio."""
    p = subprocess.run([FFMPEG, "-hide_banner", "-nostdin", "-i", str(path), "-vn",
                        "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True)
    text = p.stderr.decode(errors="replace")
    summary = text[text.rfind("Summary:"):]
    out = {}
    for key, label in (("integrated", "I:"), ("lra", "LRA:"), ("true_peak", "Peak:")):
        for line in summary.splitlines():
            line = line.strip()
            if line.startswith(label):
                try:
                    out[key] = float(line.split()[1])
                except (IndexError, ValueError):
                    pass
                break
    return out


def even(x: float) -> int:
    return max(2, int(round(x / 2)) * 2)
