"""Generated videos: word timing, cue scheduling, the paid-API clients (mocked) and a full build + render."""
import base64
import json
import shutil
import subprocess

import numpy as np
import pytest

from vedit import aiclips, generate, media, render, tts
from vedit.project import Video, new_edl

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def ff(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *map(str, args)], check=True)


def test_elevenlabs_alignment_to_words():
    text = "Hi there, you."
    al = {"characters": list(text),
          "character_start_times_seconds": [i * 0.1 for i in range(len(text))],
          "character_end_times_seconds": [i * 0.1 + 0.1 for i in range(len(text))]}
    words = tts.words_from_alignment(al)
    assert [w["w"] for w in words] == ["Hi", "there,", "you."]
    assert words[1]["s"] == pytest.approx(0.3) and words[1]["e"] == pytest.approx(0.9)


def test_align_to_script_keeps_script_words_and_fills_misheard_ones():
    heard = [{"w": "the", "s": 0.0, "e": 0.2}, {"w": "vedik", "s": 0.25, "e": 0.6},  # misheard "vedit"
             {"w": "tool", "s": 0.7, "e": 1.0}]
    words = tts.align_to_script(["The", "vedit", "tool."], heard, 1.2)
    assert [w["w"] for w in words] == ["The", "vedit", "tool."]
    assert words[0]["s"] == 0.0 and words[2]["s"] == 0.7
    assert 0.2 <= words[1]["s"] < words[1]["e"] <= 0.7


def test_trim_cuts_edge_silence_and_shifts_words():
    x = np.zeros(tts.SR * 2, dtype=np.float32)
    x[tts.SR // 2: tts.SR] = 0.3
    y, words = tts.trim(x, [{"w": "a", "s": 0.5, "e": 1.0}])
    assert len(y) / tts.SR == pytest.approx(0.62, abs=0.02)
    assert words[0]["s"] == pytest.approx(0.06, abs=0.01)


def test_schedule_uses_cues_then_content_words_then_spreads():
    text = "There are three layers. First the CLI. Then taste in markdown. Finally a history folder."
    words = [{"w": w, "s": i * 0.5, "e": i * 0.5 + 0.4} for i, w in enumerate(text.split())]
    vis = {"type": "bullets", "heading": "Layers", "items": [
        "Mechanical CLI", {"text": "Taste files", "cue": "then taste"}, "Unrelated words here"]}
    shots = generate.schedule([vis], words, 0.0, len(words) * 0.5 + 0.5)
    assert [s["state"] for s in shots] == [0, 1, 2, 3]
    assert [s["how"] for s in shots] == ["start", "auto", "cue", "spread"]
    times = [s["t"] for s in shots]
    assert times == sorted(times)
    assert times[1] == pytest.approx(words[6]["s"] - generate.LEAD)  # "CLI."
    assert times[2] == pytest.approx(words[7]["s"] - generate.LEAD)  # "Then"


def test_ai_durations_and_payload():
    assert aiclips.pick_duration("fal-ai/veo3.1/fast", 4.6, None) == 6
    assert aiclips.pick_duration("fal-ai/veo3.1/fast", 12, "auto") == 8
    row = {"prompt": "a desk", "aspect": "9:16", "model": "fal-ai/veo3.1/fast", "duration": 6, "resolution": "1080p",
           "vis": {"seed": 3, "params": {"safety_tolerance": "2"}}}
    body = aiclips._payload(row)
    assert body == {"prompt": "a desk", "aspect_ratio": "9:16", "duration": "6s", "resolution": "1080p",
                    "generate_audio": False, "auto_fix": True, "seed": 3, "safety_tolerance": "2"}


class FakeResp:
    def __init__(self, status=200, data=None, content=b""):
        self.status_code, self._data, self.content, self.text = status, data, content, json.dumps(data or {})

    def json(self):
        return self._data

    def raise_for_status(self):
        pass

    def iter_content(self, n):
        yield self.content

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


def make_video(tmp_path, fmt="long") -> Video:
    d = tmp_path / "videos" / "g"
    for sub in ("raw", "work", "out", "assets"):
        (d / sub).mkdir(parents=True)
    v = Video(d)
    edl = new_edl("g", fmt)
    edl["output"] = {"width": 640, "height": 360, "fps": 30}
    edl["preview"] = {"width": 320, "height": 180}
    v.save_edl(edl)
    return v


@needs_ffmpeg
def test_fal_client_submits_polls_and_downloads(tmp_path, monkeypatch):
    import requests
    clip = tmp_path / "clip.mp4"
    ff("-f", "lavfi", "-i", "testsrc=s=320x180:r=24:d=2", "-c:v", "libx264", "-preset", "ultrafast", clip)
    monkeypatch.setenv("FAL_KEY", "test-key")
    calls = []

    def post(url, headers, json, timeout):
        calls.append(("post", url, json))
        assert headers["Authorization"] == "Key test-key"
        return FakeResp(200, {"request_id": "r1", "status_url": "S", "response_url": "R"})

    def get(url, headers=None, timeout=None, stream=False):
        calls.append(("get", url))
        if url == "S":
            return FakeResp(200, {"status": "COMPLETED"})
        if url == "R":
            return FakeResp(200, {"video": {"url": "https://example.invalid/v.mp4"}})
        return FakeResp(200, content=clip.read_bytes())

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(aiclips.time, "sleep", lambda s: None)
    v = make_video(tmp_path)
    script = {"scenes": [{"id": "a", "say": "x", "visual": {"type": "ai", "prompt": "a desk"}}]}
    rows = aiclips.requests_for(v, script, "16:9", {("a", 0): 5.0})
    assert rows[0]["duration"] == 6 and rows[0]["cost"] == pytest.approx(0.6) and not rows[0]["exists"]
    assert aiclips.generate(rows, log=lambda *_: None) == []
    assert rows[0]["path"].exists()
    assert calls[0][1] == "https://queue.fal.run/fal-ai/veo3.1/fast"
    again = aiclips.requests_for(v, script, "16:9", {("a", 0): 9.0})
    assert again[0]["exists"] and again[0]["duration"] == 6  # a re-timed scene never regenerates


@needs_ffmpeg
def test_elevenlabs_is_a_dry_run_without_yes_and_parses_a_response(tmp_path, monkeypatch):
    import requests
    v = make_video(tmp_path)
    script = {"voice": {"provider": "elevenlabs"}, "scenes": [{"id": "a", "say": "Hello there."}]}
    cfg = tts.config(script)

    def no_call(*a, **k):
        raise AssertionError("must not call the API without --yes")

    monkeypatch.setattr(requests, "post", no_call)
    res = tts.synthesize(v, script, cfg, None, yes=False, log=lambda *_: None)
    assert res["dry_run"] and res["chars"] == 12

    mp3 = tmp_path / "s.mp3"
    ff("-f", "lavfi", "-i", "sine=f=300:d=1.2", "-c:a", "libmp3lame", mp3)
    text = "Hello there."
    al = {"characters": list(text), "character_start_times_seconds": [i * 0.09 for i in range(len(text))],
          "character_end_times_seconds": [i * 0.09 + 0.09 for i in range(len(text))]}
    seen = {}

    def post(url, params, headers, json, timeout):
        seen.update(url=url, body=json, headers=headers)
        return FakeResp(200, {"audio_base64": base64.b64encode(mp3.read_bytes()).decode(), "alignment": al})

    monkeypatch.setattr(requests, "post", post)
    # --yes checks the balance first. Answer it here so the test never reaches the real API.
    monkeypatch.setattr(requests, "get", lambda url, headers, timeout: FakeResp(
        200, {"character_count": 0, "character_limit": 10_000}))
    monkeypatch.setenv("ELEVENLABS_API_KEY", "k")
    res = tts.synthesize(v, script, cfg, None, yes=True, log=lambda *_: None)
    assert res["made"] == 1
    assert seen["url"].endswith(f"/text-to-speech/{tts.EL_DEFAULT_VOICE}/with-timestamps")
    assert seen["body"]["model_id"] == tts.EL_DEFAULT_MODEL
    wav, words = tts.cached(v, "a", "Hello there.", cfg)
    assert [w["w"] for w in words] == ["Hello", "there."]


@needs_ffmpeg
def test_build_and_render_a_generated_video(tmp_path, monkeypatch):
    v = make_video(tmp_path)
    ff("-f", "lavfi", "-i", "testsrc=s=320x240:r=30:d=1", "-frames:v", "1", v.dir / "assets/shot.png")

    def fake_say(text, cfg):  # a tone per word, evenly spaced
        toks = text.split()
        x = np.zeros(int(tts.SR * (0.2 + 0.4 * len(toks))), dtype=np.float32)
        words = []
        for i, t in enumerate(toks):
            a = 0.1 + 0.4 * i
            n = np.arange(int(0.3 * tts.SR))
            x[int(a * tts.SR): int(a * tts.SR) + len(n)] = 0.2 * np.sin(2 * np.pi * 220 * n / tts.SR)
            words.append({"w": t, "s": round(a, 3), "e": round(a + 0.3, 3), "type": "word"})
        return x, words

    monkeypatch.setattr(tts, "_say", fake_say)
    script = {"voice": {"provider": "say"}, "scenes": [
        {"id": "intro", "say": "Hello and welcome to the show.", "visual": {"type": "title", "title": "Hello"}},
        {"id": "list", "say": "First we cut. Then we polish the cut.",
         "visual": {"type": "bullets", "heading": "Steps", "items": ["Cut", {"text": "Polish", "cue": "then we"}]}},
        {"id": "pic", "say": "Here is a picture and an AI shot.",
         "visual": [{"type": "media", "file": "assets/shot.png"}, {"type": "ai", "prompt": "x", "cue": "an ai"}]},
    ]}
    (v.dir / "script.json").write_text(json.dumps(script))
    script = generate.load_script(v)
    cfg = tts.config(script)
    tts.synthesize(v, script, cfg, None, yes=False, log=lambda *_: None)  # say is free: no --yes needed
    res = generate.build(v, script, cfg, log=lambda *_: None)
    assert res["scenes"] == 3
    edl = v.load_edl()
    assert [s["id"] for s in edl["segments"]] == ["intro", "list", "pic"]
    assert edl["segments"][0]["start"] == 0 and all(
        a["end"] == b["start"] for a, b in zip(edl["segments"], edl["segments"][1:]))
    states = [o for o in edl["overlays"] if o["id"].startswith("g_list")]
    assert len(states) == 3  # heading, +Cut, +Polish
    ai = [o for o in edl["overlays"] if o["id"].startswith("g_pic")][1]
    assert ai["file"].startswith("work/graphics/pic_1_ai_")  # a placeholder until the clip is generated
    out = render.render(v, edl, render.quality(edl, "preview", None), 2, None, log=lambda *_: None)
    info = media.probe(out)
    assert info["duration"] == pytest.approx(res["duration"], abs=0.08)
    words = json.loads((v.work / "transcripts/voice.json").read_text())["words"]
    assert words[0]["w"] == "Hello" and words[0]["scene"] == "intro"


@needs_ffmpeg
def test_fixed_cuts_and_exact_duration(tmp_path, monkeypatch):
    v = make_video(tmp_path)

    def fake_say(text, cfg):
        n = len(text.split())
        x = np.full(int(tts.SR * 0.3 * n), 0.1, dtype=np.float32)
        return x, [{"w": t, "s": round(0.3 * i, 3), "e": round(0.3 * i + 0.25, 3), "type": "word"}
                   for i, t in enumerate(text.split())]

    monkeypatch.setattr(tts, "_say", fake_say)
    script = {"voice": {"provider": "say"}, "duration": 9, "scenes": [
        {"id": "a", "at": 0, "say": "one two three", "visual": {"type": "title", "title": "A"}},
        {"id": "b", "at": 4, "say": "four five", "visual": {"type": "title", "title": "B"}},
    ]}
    (v.dir / "script.json").write_text(json.dumps(script))
    script = generate.load_script(v)
    cfg = tts.config(script)
    tts.synthesize(v, script, cfg, None, yes=False, log=lambda *_: None)
    res = generate.build(v, script, cfg, log=lambda *_: None)
    segs = v.load_edl()["segments"]
    assert [(s["start"], s["end"]) for s in segs] == [(0.0, 4.0), (4.0, 9.0)]
    assert res["duration"] == 9.0

    script["scenes"][1]["at"] = 0.5  # the first scene's voice runs past this cut
    with pytest.raises(generate.VeditError, match="past the next scene's cut"):
        generate.build(v, script, cfg, log=lambda *_: None)


def test_music_ducks_under_speech_and_sfx_lands_on_time():
    from vedit import audio
    sr = 8000
    t = np.arange(sr * 4) / sr
    voice = np.zeros(sr * 4, dtype=np.float32)
    voice[:sr * 2] = 0.3 * np.sin(2 * np.pi * 200 * t[:sr * 2])  # speech for 2 s, then silence
    music = 0.5 * np.sin(2 * np.pi * 440 * t[:sr])  # 1 s, loops
    hit = np.ones(80, dtype=np.float32)
    out = audio.mix_beds(voice, sr, {"samples": music, "level_db": -12, "duck_db": 9, "fade_in": 0, "fade_out": 0},
                         [{"samples": hit, "at": 3.5, "gain_db": -6}])
    bed = out - voice
    under, clear = bed[int(0.8 * sr):int(1.6 * sr)], bed[int(2.9 * sr):int(3.4 * sr)]
    drop = 20 * np.log10(np.sqrt(np.mean(clear ** 2)) / np.sqrt(np.mean(under ** 2)))
    assert drop == pytest.approx(9, abs=1.0)
    speech = np.sqrt(np.mean(voice[:sr * 2] ** 2))
    assert 20 * np.log10(np.sqrt(np.mean(clear ** 2)) / speech) == pytest.approx(-12, abs=1.0)
    assert np.abs(bed[int(3.5 * sr):int(3.5 * sr) + 80]).max() > np.abs(clear).max()


def test_sound_is_a_dry_run_without_yes_and_explains_paid_music(tmp_path, monkeypatch):
    import requests
    from vedit import sound
    v = make_video(tmp_path)
    script = {"duration": 30, "scenes": [{"id": "a", "say": "x"}],
              "music": {"prompt": "calm synth bed"},
              "sfx": [{"prompt": "whoosh", "duration": 1.0, "scene": "a"},
                      {"prompt": "whoosh", "duration": 1.0, "at": 4.0}]}
    rows = sound.plan(v, script)
    assert [r["kind"] for r in rows] == ["music", "sfx"]  # the repeated whoosh is made once
    assert rows[0]["body"] == {"prompt": "calm synth bed", "model_id": "music_v2_5", "music_length_ms": 30000,
                               "force_instrumental": True}
    assert rows[1]["credits"] == 40

    def no_call(*a, **k):
        raise AssertionError("must not call the API without --yes")

    monkeypatch.setattr(requests, "post", no_call)
    assert sound.generate(rows, yes=False, log=lambda *_: None)["dry_run"]

    calls = []

    def post(url, params, headers, json, timeout):
        calls.append(url)
        if url.endswith("/music"):
            return FakeResp(402, {"detail": "paid plan required"})
        return FakeResp(200, content=b"ID3fake")

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", lambda url, headers, timeout: FakeResp(
        200, {"character_count": 0, "character_limit": 10_000}))
    monkeypatch.setenv("ELEVENLABS_API_KEY", "k")
    assert sound.generate([rows[1]], yes=True, log=lambda *_: None)["made"] == 1
    assert calls[-1].endswith("/v1/sound-generation") and rows[1]["path"].exists()
    with pytest.raises(sound.VeditError, match="paid"):
        sound.generate([rows[0]], yes=True, log=lambda *_: None)
