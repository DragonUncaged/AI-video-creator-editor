"""Animated HTML pages: the build wiring, and frame-exact capture in headless Chrome when it's installed."""
import json
import shutil

import numpy as np
import pytest
from PIL import Image

from test_generate import make_video, needs_ffmpeg
from vedit import generate, html, media, render, tts

try:
    import playwright.sync_api  # noqa: F401
    HAS_PW = True
except ImportError:
    HAS_PW = False
needs_chrome = pytest.mark.skipif(not (HAS_PW and shutil.which("ffmpeg")), reason="needs Playwright, Chrome and ffmpeg")

# Red until t = 1 s, then green; the time and the narration's words come from window.VEDIT and t.
PAGE = """<!doctype html><html><head><style>
html, body { margin: 0; width: 1920px; height: 1080px; background: #000; }
#box { width: 100%; height: 100%; }
</style></head><body><div id="box"></div><script>
window.__vedit_render = t => {
  document.getElementById('box').style.background = t < 1 ? 'rgb(255,0,0)' : 'rgb(0,255,0)';
  document.title = String(window.VEDIT.words.length);
};
</script></body></html>"""


def fake_say(text, cfg):
    n = len(text.split())
    x = np.full(int(tts.SR * 0.3 * n), 0.1, dtype=np.float32)
    return x, [{"w": t, "s": round(0.3 * i, 3), "e": round(0.3 * i + 0.25, 3), "type": "word"}
               for i, t in enumerate(text.split())]


def build_with_page(tmp_path, monkeypatch):
    v = make_video(tmp_path)
    (v.dir / "assets/film").mkdir()
    (v.dir / "assets/film/index.html").write_text(PAGE)
    monkeypatch.setattr(tts, "_say", fake_say)
    script = {"voice": {"provider": "say"}, "duration": 2,
              "html": {"page": "assets/film/index.html", "captions": "page"},
              "scenes": [{"id": "a", "say": "one two"}, {"id": "b", "say": "three"}]}
    (v.dir / "script.json").write_text(json.dumps(script))
    script = generate.load_script(v)
    cfg = tts.config(script)
    _, problems, _ = generate.check(v, script, cfg)
    assert problems == []
    tts.synthesize(v, script, cfg, None, yes=False, log=lambda *_: None)
    generate.build(v, script, cfg, log=lambda *_: None)
    return v


@needs_ffmpeg
def test_a_page_becomes_one_full_length_overlay(tmp_path, monkeypatch):
    v = build_with_page(tmp_path, monkeypatch)
    edl = v.load_edl()
    ovs = [o for o in edl["overlays"] if o.get("gen")]
    assert len(ovs) == 1
    assert ovs[0]["html"] == "assets/film/index.html"
    assert (ovs[0]["start"], ovs[0]["end"]) == (0.0, 2.0)
    assert edl["captions"]["enabled"] is False  # the page draws its own
    assert [w["w"] for w in html.timeline_data(v)["words"]] == ["one", "two", "three"]


@needs_chrome
def test_page_frames_follow_t_not_the_clock(tmp_path, monkeypatch):
    v = build_with_page(tmp_path, monkeypatch)
    page = v.dir / "assets/film/index.html"
    out = v.work / "frames/f"
    html.render(page, out, 320, 180, 30, 2, html.timeline_data(v), 1920, frames=[0.5, 1.5], log=lambda *_: None)
    early = Image.open(out.with_name("f.000.50.png")).convert("RGB").getpixel((160, 90))
    late = Image.open(out.with_name("f.001.50.png")).convert("RGB").getpixel((160, 90))
    assert early[0] > 200 and early[1] < 50
    assert late[1] > 200 and late[0] < 50


@needs_chrome
def test_render_captures_the_page_and_caches_it(tmp_path, monkeypatch):
    v = build_with_page(tmp_path, monkeypatch)
    edl = v.load_edl()
    q = render.quality(edl, "preview", None)
    out = render.render(v, edl, q, 2, None, log=lambda *_: None)
    assert media.probe(out)["duration"] == pytest.approx(2.0, abs=0.08)
    clips = list((v.work / "html").glob("film_*.mp4"))
    assert len(clips) == 1
    before = clips[0].stat().st_mtime
    render.with_html(v, edl, q, log=lambda *_: None)  # same page, same size: no new capture
    assert clips[0].stat().st_mtime == before
    (v.dir / "assets/film/index.html").write_text(PAGE.replace("255,0,0", "0,0,255"))
    render.with_html(v, edl, q, log=lambda *_: None)
    assert len(list((v.work / "html").glob("film_*.mp4"))) == 2
