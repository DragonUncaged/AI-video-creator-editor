"""The topic-to-video flow: free draft timing, storyboard stills, free local effects, and the
ElevenLabs balance guard that keeps a paid run from starting when it can't finish."""
import json
import shutil

import numpy as np
import pytest
from PIL import Image

from test_generate import make_video
from vedit import generate, html, sound, storyboard, tts
from vedit.project import VeditError

try:
    import playwright.sync_api  # noqa: F401
    HAS_PW = True
except ImportError:
    HAS_PW = False
needs_chrome = pytest.mark.skipif(not (HAS_PW and shutil.which("ffmpeg")), reason="needs Playwright, Chrome and ffmpeg")

SCRIPT = {"voice": {"provider": "elevenlabs"}, "scenes": [
    {"id": "send", "say": "Every time you log in, your password travels to a server."},
    {"id": "risk", "say": "Anyone on the path could read it."},
    {"id": "fix", "say": "HTTPS scrambles it, and only the server has the key."}],
    "sfx": [{"local": "whoosh", "scene": "risk"}, {"local": "chime", "scene": "fix", "cue": "key"}]}


def test_silent_voice_times_every_word_in_order():
    cfg = tts.config({"voice": {"provider": "silent"}})
    x, words = tts._silent("One two, three. Four five.", cfg)
    assert not np.any(x)
    assert [w["w"] for w in words] == ["One", "two,", "three.", "Four", "five."]
    assert all(a["e"] <= b["s"] for a, b in zip(words, words[1:]))
    assert words[3]["s"] - words[2]["e"] > words[1]["s"] - words[0]["e"]  # a sentence end pauses longer
    assert len(x) / tts.SR == pytest.approx(5 * 60 / 165 + 0.75, abs=0.4)


def test_local_effects_are_free_deterministic_and_valid():
    for kind in sound.LOCAL_KINDS:
        a, b = sound.local_sfx(kind, 0.6), sound.local_sfx(kind, 0.6)
        assert np.array_equal(a, b) and len(a) == int(sound.SR * 0.6)
        assert 0.85 < np.max(np.abs(a)) <= 0.9 + 1e-6
    with pytest.raises(VeditError):
        sound.local_sfx("kazoo", 1)


def test_local_effects_cost_nothing_and_pass_the_script_check(tmp_path):
    v = make_video(tmp_path)
    (v.dir / "script.json").write_text(json.dumps(SCRIPT))
    script = generate.load_script(v)
    assert sound.plan(v, script) == []  # nothing to buy
    _, problems, _ = generate.check(v, script, tts.config(script, "silent"))
    assert not [p for p in problems if p.startswith("sfx")]
    script["sfx"].append({"local": "kazoo", "at": 1})
    _, problems, _ = generate.check(v, script, tts.config(script, "silent"))
    assert any("sfx03: local effect must be one of" in p for p in problems)
    path = sound.ensure_local(v, script["sfx"][0])
    assert path.exists() and path.is_relative_to(v.work)


class _Resp:
    def __init__(self, code, data):
        self.status_code, self._data = code, data

    def json(self):
        return self._data


def test_balance_guard_refuses_a_run_the_account_cannot_finish(monkeypatch):
    import requests
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    monkeypatch.setattr(requests, "get", lambda *a, **k: _Resp(200, {"character_count": 9900, "character_limit": 10000}))
    assert tts.balance()["left"] == 100
    assert "NOT ENOUGH" in tts.balance_line(tts.balance(), 150)
    tts.check_balance(80, "The voice")
    with pytest.raises(VeditError, match="Nothing was sent"):
        tts.check_balance(150, "The voice")
    monkeypatch.setattr(requests, "get", lambda *a, **k: _Resp(401, {}))
    assert tts.balance() is None
    tts.check_balance(10**6, "The voice")  # unknown balance: the dry run already showed the cost
    assert tts.credits_per_char("eleven_flash_v2_5") == 0.5 and tts.credits_per_char("eleven_multilingual_v2") == 1


def test_html_init_copies_the_template_and_points_the_script_at_it(tmp_path):
    v = make_video(tmp_path)
    (v.dir / "script.json").write_text(json.dumps({**SCRIPT, "topic": "Café ☕"}, ensure_ascii=False))
    page = html.init_page(v)
    assert page == v.dir / "assets/film/index.html"
    assert {"engine.js", "scene.js", "style.css", "vendor"} <= {p.name for p in page.parent.iterdir()}
    script = json.loads((v.dir / "script.json").read_text())
    assert script["html"] == {"page": "assets/film/index.html", "captions": "page"}
    assert "Café ☕" in (v.dir / "script.json").read_text()  # not \\u-escaped
    with pytest.raises(VeditError, match="already exists"):
        html.init_page(v)


def test_storyboard_times_sit_inside_their_scene():
    for n in (1, 2, 3):
        ts = storyboard.times(4.0, 10.0, n)
        assert len(ts) == n and all(4.0 < t < 10.0 for t in ts) and ts == sorted(ts)


@needs_chrome
def test_draft_flow_to_storyboard_spends_nothing(tmp_path, monkeypatch):
    import requests

    def no_network(*a, **k):
        raise AssertionError("the draft flow must not call ElevenLabs")
    monkeypatch.setattr(requests, "post", no_network)
    v = make_video(tmp_path, "short")
    (v.dir / "script.json").write_text(json.dumps(SCRIPT))
    html.init_page(v)
    script = generate.load_script(v)
    cfg = tts.config(script, "silent")
    tts.synthesize(v, script, cfg, None, yes=False, log=lambda *_: None)
    generate.build(v, script, cfg, log=lambda *_: None)
    sheet = storyboard.make(v, 2, log=lambda *_: None)
    assert len(list((v.out / "storyboard").glob("frame.*.png"))) == 6
    w, h = Image.open(sheet).size
    assert h > w / 2  # three rows of portrait frames
    paid = tts.synthesize(v, script, tts.config(script), None, yes=False, log=lambda *_: None)
    assert paid["dry_run"] and paid["chars"] == sum(len(sc["say"]) for sc in script["scenes"])
