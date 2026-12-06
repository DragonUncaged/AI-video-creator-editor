"""Voiceover for generated videos: one audio file per scene, with a start and end time for every word.

Providers:
  elevenlabs  ElevenLabs text-to-speech with character timestamps. Sends the scene text to
              ElevenLabs and spends credits (about one per character on multilingual v2).
  say         macOS `say`. Free and offline, but robotic, so use it for drafts. Word times come
              from the local transcriber, mapped back onto the script's own words.
  silent      No sound, only timing: each word gets a share of the time a speaker would take
              (rate words a minute). Free, on any system. For storyboards and drafts where `say`
              isn't available.

Each scene's audio is cached in gen/voice/ by a hash of its text and voice settings, so editing
one scene's narration re-synthesizes only that scene.
"""
from __future__ import annotations

import base64
import difflib
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from . import media
from .project import Video, VeditError, load_env, read_json, write_json
from .transcribe import norm

SR = 48000
PROVIDERS = ("elevenlabs", "say", "silent")
EL_URL = "https://api.elevenlabs.io/v1"
EL_DEFAULT_VOICE = "JBFqnCBsd6RMkjVDRZzb"  # "George", the voice in ElevenLabs' own quickstart
EL_DEFAULT_MODEL = "eleven_multilingual_v2"


def config(script: dict, provider: str | None = None) -> dict:
    """Voice settings: script.json's "voice" block, then .env, then defaults."""
    load_env()
    v = dict(script.get("voice") or {})
    v["provider"] = provider or v.get("provider") or os.environ.get("VEDIT_TTS_PROVIDER", "elevenlabs")
    if v["provider"] not in PROVIDERS:
        raise VeditError(f"voice provider must be one of {', '.join(PROVIDERS)}")
    if v["provider"] == "elevenlabs":
        v.setdefault("voice_id", os.environ.get("VEDIT_VOICE_ID") or EL_DEFAULT_VOICE)
        v.setdefault("model", os.environ.get("VEDIT_TTS_MODEL") or EL_DEFAULT_MODEL)
        v.setdefault("stability", 0.5)
        v.setdefault("similarity", 0.75)
        v.setdefault("style", 0.0)
    elif v["provider"] == "say":
        v.setdefault("say_voice", os.environ.get("VEDIT_SAY_VOICE") or None)
        v.setdefault("rate", 185)
    else:
        v.setdefault("rate", 165)
    v.setdefault("speed", 1.0)
    return v


def key(text: str, cfg: dict) -> str:
    return hashlib.sha256(json.dumps([text, cfg, "v1"], sort_keys=True).encode()).hexdigest()[:12]


def cache_paths(video: Video, scene_id: str, k: str) -> tuple[Path, Path]:
    folder = video.dir / "gen" / "voice"
    return folder / f"{scene_id}_{k}.wav", folder / f"{scene_id}_{k}.json"


def cached(video: Video, scene_id: str, text: str, cfg: dict) -> tuple[Path, list[dict]] | None:
    wav, meta = cache_paths(video, scene_id, key(text, cfg))
    if wav.exists() and meta.exists():
        return wav, read_json(meta)["words"]
    return None


# ---------------------------------------------------------------------------
# Word timing helpers

def words_from_alignment(al: dict) -> list[dict]:
    """ElevenLabs character alignment to words. Whitespace separates words; punctuation stays attached."""
    chars = al.get("characters") or []
    starts = al.get("character_start_times_seconds") or []
    ends = al.get("character_end_times_seconds") or []
    words, cur, s, e = [], "", None, None
    for ch, a, b in zip(chars, starts, ends):
        if ch.isspace():
            if cur:
                words.append({"w": cur, "s": round(s, 3), "e": round(e, 3), "type": "word"})
            cur, s = "", None
            continue
        if not cur:
            s = a
        cur += ch
        e = b
    if cur:
        words.append({"w": cur, "s": round(s, 3), "e": round(e, 3), "type": "word"})
    return words


def align_to_script(tokens: list[str], heard: list[dict], total: float) -> list[dict]:
    """Give each script token a time, taken from the transcriber's matching word.

    The transcriber mishears some words, so match on normalized text and interpolate the gaps
    by character count between the nearest matched neighbours.
    """
    a = [norm(t) for t in tokens]
    b = [norm(w["w"]) for w in heard]
    times: list[tuple[float, float] | None] = [None] * len(tokens)
    for blk in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        for k in range(blk.size):
            w = heard[blk.b + k]
            times[blk.a + k] = (w["s"], w["e"])
    i = 0
    while i < len(tokens):
        if times[i] is not None:
            i += 1
            continue
        j = i
        while j < len(tokens) and times[j] is None:
            j += 1
        lo = times[i - 1][1] if i > 0 else 0.0
        hi = times[j][0] if j < len(tokens) else total
        lens = [max(1, len(t)) for t in tokens[i:j]]
        span = max(0.0, hi - lo)
        t = lo
        for k, n in enumerate(lens):
            d = span * n / sum(lens)
            times[i + k] = (t, t + d)
            t += d
        i = j
    return [{"w": tok, "s": round(s, 3), "e": round(e, 3), "type": "word"} for tok, (s, e) in zip(tokens, times)]


def trim(samples: np.ndarray, words: list[dict], pad: float = 0.06, floor_db: float = -50.0) -> tuple[np.ndarray, list[dict]]:
    """Cut leading and trailing silence so scene pauses are set by the script, not the engine."""
    if not len(samples):
        return samples, words
    win = int(SR * 0.01)
    n = len(samples) // win
    if n == 0:
        return samples, words
    rms = np.sqrt(np.mean(samples[: n * win].reshape(n, win) ** 2, axis=1) + 1e-12)
    loud = np.nonzero(20 * np.log10(rms) > floor_db)[0]
    if not len(loud):
        return samples, words
    a = max(0, loud[0] * win - int(pad * SR))
    b = min(len(samples), (loud[-1] + 1) * win + int(pad * SR))
    shift = a / SR
    out = [{**w, "s": round(max(0.0, w["s"] - shift), 3), "e": round(max(0.0, w["e"] - shift), 3)} for w in words]
    return samples[a:b], out


# ---------------------------------------------------------------------------
# Providers. Each returns (samples at 48 kHz mono, words in the clip's own clock).

def _elevenlabs(text: str, cfg: dict, prev: str | None, nxt: str | None) -> tuple[np.ndarray, list[dict]]:
    import requests
    api_key = os.environ.get("ELEVENLABS_API_KEY")
    if not api_key:
        raise VeditError("Set ELEVENLABS_API_KEY in .env, or use --provider say for a free draft voice.")
    body = {
        "text": text,
        "model_id": cfg["model"],
        "voice_settings": {"stability": cfg["stability"], "similarity_boost": cfg["similarity"],
                           "style": cfg["style"], "use_speaker_boost": True, "speed": cfg["speed"]},
    }
    # Neighbouring text keeps intonation continuous across separately generated scenes.
    if prev:
        body["previous_text"] = prev
    if nxt:
        body["next_text"] = nxt
    def call(b):
        return requests.post(f"{EL_URL}/text-to-speech/{cfg['voice_id']}/with-timestamps",
                             params={"output_format": "mp3_44100_128"},
                             headers={"xi-api-key": api_key, "Content-Type": "application/json"},
                             json=b, timeout=300)

    r = call(body)
    if r.status_code in (400, 422) and ("previous_text" in body or "next_text" in body):
        # A validation error isn't billed. Retry once without the continuity context.
        r = call({k: v for k, v in body.items() if k not in ("previous_text", "next_text")})
    if r.status_code != 200:
        raise VeditError(f"ElevenLabs returned {r.status_code}: {r.text[:500]}")
    data = r.json()
    with tempfile.TemporaryDirectory() as td:
        mp3 = Path(td) / "voice.mp3"
        mp3.write_bytes(base64.b64decode(data["audio_base64"]))
        samples = media.read_audio(mp3, SR)
    return samples, words_from_alignment(data.get("alignment") or data.get("normalized_alignment") or {})


def _say(text: str, cfg: dict) -> tuple[np.ndarray, list[dict]]:
    if not shutil.which("say"):
        raise VeditError("`say` is macOS only. Use --provider silent for a free draft with timing only.")
    rate = int(cfg["rate"] * cfg["speed"])
    with tempfile.TemporaryDirectory() as td:
        txt, aiff = Path(td) / "text.txt", Path(td) / "voice.aiff"
        txt.write_text(text)
        cmd = ["say", "-r", str(rate), "-o", str(aiff), "-f", str(txt)]
        if cfg.get("say_voice"):
            cmd[1:1] = ["-v", cfg["say_voice"]]
        subprocess.run(cmd, check=True, capture_output=True)
        samples = media.read_audio(aiff, SR)
    tokens = text.split()
    total = len(samples) / SR
    try:
        from .transcribe import transcribe_samples
        heard = transcribe_samples(samples, SR, "local")
    except VeditError:
        heard = []
    return samples, align_to_script(tokens, heard, total)


def _silent(text: str, cfg: dict) -> tuple[np.ndarray, list[dict]]:
    """Silence as long as a speaker would take, with a time for each word.

    Each word's share is its length plus two characters, and a pause follows sentence and clause
    ends, so cues land near where a real voice would say them.
    """
    tokens = text.split()
    per_word = 60.0 / (cfg["rate"] * cfg["speed"])
    weights = [len(t) + 2 for t in tokens]
    unit = per_word * len(tokens) / max(1, sum(weights))
    words, t = [], 0.1
    for tok, wt in zip(tokens, weights):
        d = unit * wt
        words.append({"w": tok, "s": round(t, 3), "e": round(t + d * 0.9, 3), "type": "word"})
        t += d + (0.3 if tok[-1] in ".!?" else 0.15 if tok[-1] in ",;:" else 0.0)
    return np.zeros(int(SR * (t + 0.1)), dtype=np.float32), words


def credits_per_char(model: str) -> float:
    """ElevenLabs' price per character: Flash and Turbo models cost half."""
    return 0.5 if ("flash" in model or "turbo" in model) else 1.0


def balance() -> dict | None:
    """The account's credits this period, or None when the key can't read them.

    A read-only request. Keys limited to text-to-speech can't see the subscription, so callers
    treat None as "unknown" and carry on.
    """
    import requests
    load_env()
    api_key = os.environ.get("ELEVENLABS_API_KEY")
    if not api_key:
        return None
    try:
        r = requests.get(f"{EL_URL}/user/subscription", headers={"xi-api-key": api_key}, timeout=30)
    except requests.RequestException:
        return None
    if r.status_code != 200:
        return None
    d = r.json()
    used, limit = int(d.get("character_count", 0)), int(d.get("character_limit", 0))
    return {"used": used, "limit": limit, "left": max(0, limit - used),
            "resets": d.get("next_character_count_reset_unix")}


def balance_line(bal: dict | None, need: float) -> str:
    if bal is None:
        return "balance: unknown (no ELEVENLABS_API_KEY in .env, or the key isn't allowed to read the subscription)"
    after = bal["left"] - need
    return (f"balance: {bal['left']} of {bal['limit']} credits left this period. "
            f"After this: {after:.0f}" + (" (NOT ENOUGH)" if after < 0 else ""))


def check_balance(need: float, what: str) -> None:
    """Refuse to start a paid run the account can't finish, so it never stops halfway."""
    bal = balance()
    if bal is not None and need > bal["left"]:
        raise VeditError(f"{what} needs about {need:.0f} ElevenLabs credits and the account has {bal['left']} left. "
                         "Nothing was sent. Shorten the text, use a Flash model (half price), or wait for the reset.")


# ---------------------------------------------------------------------------
# Synthesis

def plan(video: Video, script: dict, cfg: dict, only: set[str] | None = None) -> list[dict]:
    rows = []
    for sc in script["scenes"]:
        text = sc["say"].strip()
        k = key(text, cfg)
        wav, _ = cache_paths(video, sc["id"], k)
        rows.append({"scene": sc["id"], "chars": len(text), "key": k, "cached": wav.exists(),
                     "todo": (not wav.exists()) and (only is None or sc["id"] in only)})
    return rows


def synthesize(video: Video, script: dict, cfg: dict, only: set[str] | None, yes: bool, log=print) -> dict:
    rows = plan(video, script, cfg, only)
    todo = [r for r in rows if r["todo"]]
    chars = sum(r["chars"] for r in todo)
    paid = cfg["provider"] == "elevenlabs"
    log(f"voice: {cfg['provider']}" + (f", voice {cfg['voice_id']}, model {cfg['model']}" if paid else ""))
    for r in rows:
        state = "cached" if r["cached"] else "to make" if r["todo"] else "skipped"
        log(f"  {r['scene']:<16} {r['chars']:>5} chars  {state}")
    if not todo:
        log("nothing to synthesize")
        return {"made": 0, "chars": 0, "dry_run": False}
    need = chars * credits_per_char(cfg.get("model", "")) if paid else 0
    if paid and not yes:
        log(f"DRY RUN: {len(todo)} scene(s), {chars} characters, about {need:.0f} ElevenLabs credits on {cfg['model']}. "
            "The text goes to ElevenLabs. Re-run with --yes to spend.")
        log(balance_line(balance(), need))
        return {"made": 0, "chars": chars, "credits": need, "dry_run": True}
    if paid:
        check_balance(need, "The voice")
    by_id = {sc["id"]: i for i, sc in enumerate(script["scenes"])}
    made = 0
    for n, r in enumerate(todo, 1):
        i = by_id[r["scene"]]
        sc = script["scenes"][i]
        text = sc["say"].strip()
        prev = script["scenes"][i - 1]["say"].strip() if i > 0 else None
        nxt = script["scenes"][i + 1]["say"].strip() if i + 1 < len(script["scenes"]) else None
        if paid:
            samples, words = _elevenlabs(text, cfg, prev, nxt)
        elif cfg["provider"] == "say":
            samples, words = _say(text, cfg)
        else:
            samples, words = _silent(text, cfg)
        if cfg["provider"] != "silent":
            samples, words = trim(samples, words)
        wav, meta = cache_paths(video, sc["id"], r["key"])
        media.write_wav(wav, samples, SR)
        write_json(meta, {"scene": sc["id"], "text": text, "provider": cfg["provider"], "config": cfg,
                          "duration": round(len(samples) / SR, 3), "words": words})
        made += 1
        log(f"[{n:03d}/{len(todo):03d}] {sc['id']}: {len(samples) / SR:.2f}s, {len(words)} words")
    return {"made": made, "chars": chars, "dry_run": False}


def list_voices() -> list[dict]:
    import requests
    load_env()
    api_key = os.environ.get("ELEVENLABS_API_KEY")
    if not api_key:
        raise VeditError("Set ELEVENLABS_API_KEY in .env first.")
    r = requests.get(f"{EL_URL}/voices", headers={"xi-api-key": api_key}, timeout=60)
    if r.status_code != 200:
        raise VeditError(f"ElevenLabs returned {r.status_code}: {r.text[:300]}")
    return [{"id": v["voice_id"], "name": v.get("name"), "category": v.get("category"),
             "labels": v.get("labels") or {}} for v in r.json().get("voices", [])]
