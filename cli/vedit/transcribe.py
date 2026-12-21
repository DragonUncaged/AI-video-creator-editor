"""Word-level transcripts, cached per source file, in each source's own clock.

Providers:
  local   Whisper on this machine (default, free, audio never leaves it): mlx-whisper on Apple
          Silicon, faster-whisper on Linux, Windows and Intel Macs
  scribe  ElevenLabs Scribe (verbatim, keeps fillers and repeats, tags audio events)
  openai  OpenAI whisper-1 with word timestamps
"""
from __future__ import annotations

import functools
import os
import platform
import re
import sys
import tempfile
from pathlib import Path

import numpy as np

from . import media
from .project import Video, VeditError, load_env, read_json, write_json

PROVIDERS = ("local", "scribe", "openai")
FILLERS = {"um", "umm", "uh", "uhh", "uhm", "erm", "er", "ah", "hmm", "hm", "mm", "mhm"}
# A prompt full of fillers nudges Whisper to keep them instead of cleaning them out.
VERBATIM_PROMPT = "Umm, so, uh, I was like, you know, hmm... okay. So, uh, yeah, let me, let me start again."


def default_provider() -> str:
    load_env()
    return os.environ.get("VEDIT_TRANSCRIBE_PROVIDER", "local")


def norm(word: str) -> str:
    return re.sub(r"[^\w']+", "", word.lower())


def is_filler(word: str) -> bool:
    return norm(word) in FILLERS


# ---------------------------------------------------------------------------
# Providers. Each takes a WAV path (16 kHz mono) and returns words in that file's clock.

def _apple_silicon() -> bool:
    return sys.platform == "darwin" and platform.machine() == "arm64"


def local_backend() -> str | None:
    """Which on-device Whisper is installed: "mlx" on Apple Silicon, else "faster", else None."""
    import importlib.util
    if _apple_silicon() and importlib.util.find_spec("mlx_whisper"):
        return "mlx"
    if importlib.util.find_spec("faster_whisper"):
        return "faster"
    return None


def faster_model_name(model: str | None) -> str:
    """faster-whisper's name for a model. .env.example names the mlx build; map it to the same model."""
    model = model or "large-v3-turbo"
    if model.startswith("mlx-community/"):
        model = model.split("/", 1)[1].removeprefix("whisper-")
        for suffix in ("-mlx", "-4bit", "-8bit", "-q4", "-fp16"):
            model = model.removesuffix(suffix)
    return model


@functools.lru_cache(maxsize=2)
def _faster_model(name: str, device: str, compute_type: str):
    from faster_whisper import WhisperModel
    return WhisperModel(name, device=device, compute_type=compute_type)


def _local(wav: Path, model: str | None, verbatim: bool) -> tuple[list[dict], str]:
    backend = local_backend()
    if backend == "mlx":
        return _local_mlx(wav, model, verbatim)
    if backend == "faster":
        return _local_faster(wav, model, verbatim)
    hint = "'cli[local]'" if _apple_silicon() else "'cli[local]' (faster-whisper)"
    raise VeditError(f"Local transcription needs Whisper on this machine: pip install -e {hint}. "
                     "Or pick a cloud provider with --provider scribe or openai.")


def _local_faster(wav: Path, model: str | None, verbatim: bool) -> tuple[list[dict], str]:
    name = faster_model_name(model or os.environ.get("VEDIT_LOCAL_MODEL"))
    device = os.environ.get("VEDIT_LOCAL_DEVICE", "auto")          # auto, cpu or cuda
    compute = os.environ.get("VEDIT_LOCAL_COMPUTE", "default")     # e.g. int8 on a slow CPU
    m = _faster_model(name, device, compute)
    # No VAD filter: it would drop the quiet fillers and retakes the cut needs to see.
    segments, info = m.transcribe(str(wav), word_timestamps=True, initial_prompt=VERBATIM_PROMPT if verbatim else None,
                                  condition_on_previous_text=False, vad_filter=False)
    words = []
    for seg in segments:
        for w in seg.words or []:
            text = w.word.strip()
            if text:
                words.append({"w": text, "s": round(float(w.start), 3), "e": round(float(w.end), 3), "type": "word"})
    return words, getattr(info, "language", "") or ""


def _local_mlx(wav: Path, model: str | None, verbatim: bool) -> tuple[list[dict], str]:
    # The Xet transfer client stalled at 0 bytes on this machine while plain HTTPS worked.
    # Set HF_HUB_DISABLE_XET=0 in .env to try Xet again.
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    try:
        import mlx_whisper
    except ImportError as e:
        raise VeditError("Local transcription needs mlx-whisper: pip install -e 'cli[local]'") from e
    model = model or os.environ.get("VEDIT_LOCAL_MODEL", "mlx-community/whisper-large-v3-turbo")
    r = mlx_whisper.transcribe(str(wav), path_or_hf_repo=model, word_timestamps=True,
                               initial_prompt=VERBATIM_PROMPT if verbatim else None,
                               condition_on_previous_text=False, verbose=None)
    words = []
    for seg in r.get("segments", []):
        for w in seg.get("words", []) or []:
            text = w["word"].strip()
            if text:
                words.append({"w": text, "s": round(float(w["start"]), 3), "e": round(float(w["end"]), 3), "type": "word"})
    return words, r.get("language") or ""


def _scribe(wav: Path, model: str | None, verbatim: bool) -> tuple[list[dict], str]:
    import requests
    key = os.environ.get("ELEVENLABS_API_KEY")
    if not key:
        raise VeditError("ELEVENLABS_API_KEY is not set (env or .env at the repo root).")
    model = model or os.environ.get("VEDIT_SCRIBE_MODEL", "scribe_v2")
    with tempfile.TemporaryDirectory() as td:
        flac = Path(td) / "audio.flac"
        media.ffmpeg("-i", wav, "-ac", "1", "-ar", "16000", "-c:a", "flac", flac)
        with open(flac, "rb") as f:
            r = requests.post(
                "https://api.elevenlabs.io/v1/speech-to-text",
                headers={"xi-api-key": key},
                data={"model_id": model, "timestamps_granularity": "word", "tag_audio_events": "true", "diarize": "true"},
                files={"file": ("audio.flac", f, "audio/flac")},
                timeout=1800,
            )
    if r.status_code != 200:
        raise VeditError(f"Scribe returned {r.status_code}: {r.text[:400]}")
    body = r.json()
    words = []
    for w in body.get("words", []):
        kind = w.get("type", "word")
        if kind == "spacing" or not w.get("text", "").strip():
            continue
        words.append({"w": w["text"].strip(), "s": round(float(w["start"]), 3), "e": round(float(w["end"]), 3),
                      "type": "event" if kind == "audio_event" else "word",
                      **({"speaker": w["speaker_id"]} if w.get("speaker_id") else {})})
    return words, body.get("language_code") or ""


def _openai(wav: Path, model: str | None, verbatim: bool) -> tuple[list[dict], str]:
    import requests
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise VeditError("OPENAI_API_KEY is not set (env or .env at the repo root).")
    model = model or "whisper-1"  # the model that returns word timestamps
    piece = 20 * 60  # 20 min of 48 kbps mono mp3 is ~7 MB, well under the 25 MB upload limit
    total = media.probe(wav)["duration"]
    words, language = [], ""
    with tempfile.TemporaryDirectory() as td:
        start = 0.0
        while start < total:
            mp3 = Path(td) / f"part_{int(start)}.mp3"
            media.ffmpeg("-ss", f"{start}", "-t", f"{piece}", "-i", wav, "-ac", "1", "-ar", "16000", "-b:a", "48k", mp3)
            with open(mp3, "rb") as f:
                r = requests.post(
                    "https://api.openai.com/v1/audio/transcriptions",
                    headers={"Authorization": f"Bearer {key}"},
                    data={"model": model, "response_format": "verbose_json", "timestamp_granularities[]": "word",
                          **({"prompt": VERBATIM_PROMPT} if verbatim else {})},
                    files={"file": (mp3.name, f, "audio/mpeg")},
                    timeout=1800,
                )
            if r.status_code != 200:
                raise VeditError(f"OpenAI returned {r.status_code}: {r.text[:400]}")
            body = r.json()
            language = language or body.get("language", "")
            for w in body.get("words", []):
                words.append({"w": w["word"].strip(), "s": round(start + float(w["start"]), 3),
                              "e": round(start + float(w["end"]), 3), "type": "word"})
            start += piece
    return words, language


_IMPL = {"local": _local, "scribe": _scribe, "openai": _openai}


def transcribe_wav(wav: Path, provider: str, model: str | None = None, verbatim: bool = True) -> tuple[list[dict], str]:
    if provider not in _IMPL:
        raise VeditError(f"Unknown provider '{provider}'. Pick one of: {', '.join(PROVIDERS)}")
    load_env()
    return _IMPL[provider](wav, model, verbatim)


def transcribe_samples(samples: np.ndarray, sr: int, provider: str, model: str | None = None) -> list[dict]:
    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "window.wav"
        media.write_wav(wav, samples, sr)
        words, _ = transcribe_wav(wav, provider, model)
    return words


# ---------------------------------------------------------------------------
# Cache and lookups

def transcript_path(video: Video, source_id: str) -> Path:
    return video.sub("transcripts") / f"{source_id}.json"


def transcribe_source(video: Video, edl: dict, source_id: str, provider: str, model: str | None,
                      force: bool = False, verbatim: bool = True) -> tuple[dict, bool]:
    """Returns (transcript, cached)."""
    src = edl["sources"].get(source_id)
    if not src:
        raise VeditError(f"No source '{source_id}'. Sources: {', '.join(edl['sources']) or 'none'}")
    if not src.get("has_audio"):
        raise VeditError(f"Source '{source_id}' has no audio track.")
    path = video.path(src["path"])
    fp = media.fingerprint(path)
    out = transcript_path(video, source_id)
    if out.exists() and not force:
        cached = read_json(out)
        if cached.get("fingerprint") == fp:
            return cached, True
    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "audio.wav"
        media.ffmpeg("-i", path, "-vn", "-ac", "1", "-ar", "16000", wav)
        words, language = transcribe_wav(wav, provider, model, verbatim)
    data = {"source": source_id, "fingerprint": fp, "provider": provider, "model": model, "language": language,
            "duration": src.get("duration"), "words": words}
    write_json(out, data)
    return data, False


def speech_source(edl: dict) -> str | None:
    """The source whose transcript drives editing: the audio source, else the best guess."""
    if edl["audio"].get("source"):
        return edl["audio"]["source"]
    if edl.get("reference"):
        return edl["reference"]
    by_role = {"audio": 0, "camera": 1, "screen": 2}
    cands = sorted((by_role.get(s["role"], 3), sid) for sid, s in edl["sources"].items() if s.get("has_audio"))
    return cands[0][1] if cands else None


def master_words(video: Video, edl: dict, source_id: str | None = None) -> list[dict]:
    """Words from the speech source, shifted to the master clock (master = source time - offset)."""
    sid = source_id or speech_source(edl)
    if not sid:
        raise VeditError("No source with audio. Ingest footage first.")
    path = transcript_path(video, sid)
    if not path.exists():
        raise VeditError(f"No transcript for '{sid}'. Run `vedit transcribe`.")
    off = edl["sources"][sid].get("offset", 0.0)
    return [{**w, "s": round(w["s"] - off, 3), "e": round(w["e"] - off, 3)} for w in read_json(path)["words"]]


def words_between(words: list[dict], a: float, b: float) -> list[dict]:
    return [w for w in words if w["e"] > a and w["s"] < b]


def fmt_word(w: dict) -> str:
    if w.get("type") == "event":
        return f"({w['w'].strip('()')})"
    return "{" + w["w"] + "}" if is_filler(w["w"]) else w["w"]


def pack(words: list[dict], gap: float = 0.5) -> list[tuple[float, float, str]]:
    """Phrase-level lines that break on silences of `gap` seconds or a speaker change."""
    lines, cur = [], []
    for w in words:
        if cur and (w["s"] - cur[-1]["e"] >= gap or w.get("speaker") != cur[-1].get("speaker")):
            lines.append(cur)
            cur = []
        cur.append(w)
    if cur:
        lines.append(cur)
    return [(ln[0]["s"], ln[-1]["e"], " ".join(fmt_word(w) for w in ln)) for ln in lines]


def write_packed(video: Video, edl: dict) -> Path:
    words = master_words(video, edl)
    out = video.work / "transcript.md"
    rows = [f"# Transcript ({speech_source(edl)}, master clock)", "",
            "Times are [start-end] seconds on the master clock. {um} marks a filler, (laughs) an audio event.", ""]
    rows += [f"[{s:08.2f}-{e:08.2f}] {text}" for s, e, text in pack(words)]
    out.write_text("\n".join(rows) + "\n")
    return out
