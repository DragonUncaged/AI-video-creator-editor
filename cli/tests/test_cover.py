"""Covers and thumbnails: cover.json defaults, picking the moment, and the layout in headless Chrome."""
import json

import numpy as np
import pytest
from PIL import Image

from test_generate import make_video
from test_html import build_with_page, needs_chrome
from vedit import cover
from vedit.project import VeditError

SCENES = {"scenes": [{"id": "a", "start": 0.0, "end": 2.0}, {"id": "b", "start": 2.0, "end": 5.0},
                     {"id": "c", "start": 5.0, "end": 9.0}]}


def with_scenes(tmp_path, page=True):
    v = make_video(tmp_path)
    (v.work / "scenes.json").write_text(json.dumps(SCENES))
    if page:
        (v.dir / "script.json").write_text(json.dumps({"html": {"page": "assets/film/index.html"}, "scenes": []}))
    return v


def test_first_run_writes_a_starter_and_later_runs_keep_edits(tmp_path):
    v = with_scenes(tmp_path)
    cfg, created = cover.load(v)
    assert created and (v.dir / "cover.json").exists()
    assert cfg["at"] == "b"  # the middle scene
    assert cfg["focus"] == [0.5, 0.41]  # where the explainer's stage sits
    (v.dir / "cover.json").write_text(json.dumps({"title": "Is *RSA* dead?"}))
    cfg, created = cover.load(v)
    assert not created
    assert cfg["title"] == "Is *RSA* dead?" and cfg["zoom"] == 1.0  # edits win, defaults fill the rest


def test_at_is_seconds_or_a_scene(tmp_path):
    v = with_scenes(tmp_path)
    assert cover._time(v, "c", 9.0) == 7.4  # 60% of the way through scene c
    assert cover._time(v, 3, 9.0) == 3.0
    assert cover._time(v, None, 9.0) == 2.7
    with pytest.raises(VeditError, match="not a scene id"):
        cover._time(v, "zzz", 9.0)
    with pytest.raises(VeditError, match="outside the video"):
        cover._time(v, 12, 9.0)


def yellowish(im: Image.Image) -> int:
    a = np.asarray(im.convert("RGB")).astype(int)
    return int(((a[..., 0] > 220) & (a[..., 1] > 180) & (a[..., 2] < 110)).sum())


@needs_chrome
def test_cover_and_thumbnail_from_an_image(tmp_path):
    v = with_scenes(tmp_path, page=False)
    Image.new("RGB", (1600, 900), (30, 60, 140)).save(v.dir / "assets" / "pic.png")
    (v.dir / "cover.json").write_text(json.dumps({"title": "Is *RSA* dead?", "kicker": "Crypto", "image": "assets/pic.png"}))
    made = cover.make(v, log=lambda *_: None)
    with Image.open(made["cover"]) as c, Image.open(made["thumbnail"]) as t:
        assert c.size == (2160, 3840) and t.size == (3840, 2160)
        assert yellowish(c) > 8000 and yellowish(t) > 8000  # the *RSA* accent word
        assert yellowish(c.crop((0, 840, 2160, 3000))) == yellowish(c)  # the title sits in the centre square
    assert made["thumbnail"].stat().st_size < cover.MAX_BYTES and made["cover"].stat().st_size < cover.MAX_BYTES
    assert made["sheet"].exists()


@needs_chrome
def test_a_page_cover_hides_the_page_text(tmp_path, monkeypatch):
    v = build_with_page(tmp_path, monkeypatch)
    # The page's caption layer covers everything in magenta. The cover must show the stage under it.
    (v.dir / "assets/film/index.html").write_text("""<!doctype html><html><head><style>
html, body { margin: 0; width: 1920px; height: 1080px; }
#box { position: absolute; inset: 0; background: rgb(0, 200, 0); }
.caption { position: absolute; inset: 0; background: rgb(255, 0, 255); }
</style></head><body><div id="box"></div><div class="caption"></div></body></html>""")
    (v.dir / "cover.json").write_text(json.dumps({"title": "Green", "at": 1.0}))
    made = cover.make(v, log=lambda *_: None)
    frame = next((v.work / "cover").glob("frame.*.png"))
    assert Image.open(frame).convert("RGB").getpixel((10, 10)) == (0, 200, 0)
    r, g, b = Image.open(made["thumbnail"]).convert("RGB").getpixel((3600, 1080))
    assert g > 120 and r < 80 and b < 80  # the picture side of the thumbnail


def test_upload_picks_the_cover_for_a_short_and_the_thumbnail_otherwise(tmp_path, monkeypatch):
    from vedit import upload
    v = make_video(tmp_path)
    for name in ("cover.jpg", "thumbnail.jpg"):
        (v.out / name).write_bytes(b"jpg")
    monkeypatch.setattr(upload.media, "probe", lambda f: {"width": 1080, "height": 1920})
    assert upload.thumbnail_for(v, v.out / "final.mp4").name == "cover.jpg"
    monkeypatch.setattr(upload.media, "probe", lambda f: {"width": 1920, "height": 1080})
    assert upload.thumbnail_for(v, v.out / "final.mp4").name == "thumbnail.jpg"
    (v.out / "thumbnail.jpg").unlink()
    assert upload.thumbnail_for(v, v.out / "final.mp4") is None


class FakeYouTube:
    """videos().list(...).execute() walks through `states`; thumbnails().set(...) is recorded."""

    def __init__(self, states, refuse=False):
        self.states, self.refuse, self.sets = list(states), refuse, []

    def videos(self):
        return self

    def thumbnails(self):
        return self

    def list(self, part, id):
        state = self.states.pop(0) if len(self.states) > 1 else self.states[0]
        return type("R", (), {"execute": lambda _: {"items": [{"status": {"uploadStatus": state}}]}})()

    def set(self, videoId, media_body):
        if self.refuse:
            from googleapiclient.errors import HttpError
            raise HttpError(type("Resp", (), {"status": 403, "reason": "Forbidden"})(), b"{}")
        self.sets.append(videoId)
        return type("R", (), {"execute": lambda _: {}})()


def test_the_thumbnail_waits_for_processing_and_a_refusal_never_raises(tmp_path):
    pytest.importorskip("googleapiclient")
    from vedit import upload
    thumb = tmp_path / "t.jpg"
    Image.new("RGB", (64, 36)).save(thumb)
    logs = []
    yt = FakeYouTube(["uploaded", "uploaded", "processed"])
    assert upload.set_thumbnail(yt, "abc", thumb, logs.append, sleep=lambda s: None)
    assert yt.sets == ["abc"] and sum("waiting" in m for m in logs) == 2

    yt = FakeYouTube(["uploaded"])  # never finishes: give up without sending
    assert not upload.set_thumbnail(yt, "abc", thumb, logs.append, wait=30, sleep=lambda s: None)
    assert yt.sets == [] and "--thumbnail-only" in logs[-1]

    yt = FakeYouTube(["processed"], refuse=True)  # e.g. an unverified channel
    assert not upload.set_thumbnail(yt, "abc", thumb, logs.append, sleep=lambda s: None)
    assert "verified" in logs[-1]
