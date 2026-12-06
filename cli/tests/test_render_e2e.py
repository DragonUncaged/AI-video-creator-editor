"""End to end through the renderer with tiny synthetic media and a hand-written transcript."""
import json
import shutil
import subprocess

import pytest

from vedit import media, render
from vedit.edl import place
from vedit.project import Video, new_edl, write_json

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def ff(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *map(str, args)], check=True)


@pytest.fixture()
def video(tmp_path):
    d = tmp_path / "videos" / "t"
    for sub in ("raw", "work", "out"):
        (d / sub).mkdir(parents=True)
    ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=6", "-f", "lavfi", "-i", "sine=f=440:d=6",
       "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", d / "raw/cam.mp4")
    ff("-f", "lavfi", "-i", "testsrc=s=1280x720:r=30:d=6", "-c:v", "libx264", "-preset", "ultrafast", d / "raw/screen.mp4")
    v = Video(d)
    edl = new_edl("t", "long")
    edl["output"] = {"width": 640, "height": 360, "fps": 30}
    edl["preview"] = {"width": 320, "height": 180}
    for sid, role in (("cam", "camera"), ("screen", "screen")):
        info = media.probe(d / f"raw/{sid}.mp4")
        edl["sources"][sid] = {"path": f"raw/{sid}.mp4", "proxy": f"raw/{sid}.mp4", "role": role, "offset": 0.0,
                               "proxy_width": info["width"], "proxy_height": info["height"], **info}
    edl["audio"]["source"] = edl["reference"] = "cam"
    edl["segments"] = [{"id": "s0001", "start": 0.5, "end": 1.7, "layout": None},
                       {"id": "s0002", "start": 3.0, "end": 4.1, "layout": "cam"}]
    edl["zooms"] = [{"id": "z001", "start": 0.6, "end": 1.6, "rect": [0.5, 0.5, 0.4, 0.4], "target": "screen"}]
    edl["blurs"] = [{"id": "b001", "start": 0.5, "end": 1.7, "rect": [0.1, 0.1, 0.2, 0.1], "target": "screen"}]
    edl["highlights"] = [{"id": "h001", "start": 0.5, "end": 1.0, "rect": [0, 0, 0.3, 0.3], "style": "spotlight"}]
    edl["captions"]["enabled"] = True
    v.save_edl(edl)
    write_json(d / "work/transcripts/cam.json", {"source": "cam", "fingerprint": "x", "words": [
        {"w": "hello", "s": 0.6, "e": 0.9, "type": "word"}, {"w": "world", "s": 1.0, "e": 1.4, "type": "word"},
        {"w": "again", "s": 3.1, "e": 3.6, "type": "word"}]})
    return v


def test_preview_and_final_render(video):
    edl = video.load_edl()
    q = render.quality(edl, "preview", None)
    out = render.render(video, edl, q, 2, None, log=lambda *_: None)
    info = media.probe(out)
    expected = place(edl)[-1].out_end
    assert info["duration"] == pytest.approx(expected, abs=0.08)
    assert (info["width"], info["height"]) == (320, 180)
    meta = json.loads((video.out / "preview.json").read_text())
    assert [s["layout"] for s in meta["segments"]] == ["pip", "cam"]

    # Changing one segment re-renders only that chunk.
    before = {j.placed.id: j.key for j in render.plan(video, edl, q, None)}
    edl["segments"][1]["end"] = 4.3
    after = {j.placed.id: j.key for j in render.plan(video, edl, q, None)}
    assert before["s0001"] == after["s0001"] and before["s0002"] != after["s0002"]

    qf = render.quality(edl, "final", "x264")
    final = render.render(video, edl, qf, 1, None, log=lambda *_: None)
    assert media.probe(final)["width"] == 640
