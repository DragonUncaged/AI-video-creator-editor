"""`vedit short`: a 9:16 Short cut from a long video's edit, sharing its footage and transcripts."""
import json
import shutil
import subprocess

import pytest

from vedit import media, render
from vedit.edl import output_duration, place
from vedit.project import VeditError, Video, new_edl, write_json
from vedit.shorts import make_short, parse_range, parse_time, pick_segments

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def ff(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *map(str, args)], check=True)


WORDS = [{"w": w, "s": s, "e": e, "type": "word"} for w, s, e in (
    ("so", 0.6, 0.8), ("today", 0.9, 1.4), ("we", 3.1, 3.3), ("cut", 3.4, 3.9), ("shorts", 4.0, 4.6),
    ("from", 6.1, 6.4), ("long", 6.5, 6.9), ("videos", 7.0, 7.6))]


@pytest.fixture()
def long_video(tmp_path, monkeypatch):
    monkeypatch.setenv("VEDIT_HOME", str(tmp_path))
    (tmp_path / "AGENTS.md").write_text("")
    d = tmp_path / "videos" / "2026-12-01-long"
    for sub in ("raw", "work", "out"):
        (d / sub).mkdir(parents=True)
    footage = tmp_path / "footage"
    footage.mkdir()
    edl = new_edl("long", "long")
    edl["output"] = {"width": 640, "height": 360, "fps": 30}
    edl["preview"] = {"width": 320, "height": 180}
    if shutil.which("ffmpeg"):
        ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=9", "-f", "lavfi", "-i", "sine=f=440:d=9",
           "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", footage / "cam.mp4")
        ff("-f", "lavfi", "-i", "testsrc=s=1280x720:r=30:d=9", "-c:v", "libx264", "-preset", "ultrafast",
           footage / "screen.mp4")
    else:
        for n in ("cam.mp4", "screen.mp4"):
            (footage / n).write_bytes(b"x")
    for sid, role in (("cam", "camera"), ("screen", "screen")):
        (d / f"raw/{sid}.mp4").symlink_to(footage / f"{sid}.mp4")
        info = media.probe(footage / f"{sid}.mp4") if shutil.which("ffprobe") else \
            {"width": 640, "height": 360, "duration": 9.0, "has_video": True, "has_audio": sid == "cam"}
        edl["sources"][sid] = {"path": f"raw/{sid}.mp4", "proxy": f"raw/{sid}.mp4", "role": role, "offset": 0.0,
                               "proxy_width": info["width"], "proxy_height": info["height"], **info}
    edl["audio"]["source"] = edl["reference"] = "cam"
    # Output: s0001 0.00-1.10, s0002 1.10-2.80, s0003 2.80-4.50
    edl["segments"] = [{"id": "s0001", "start": 0.5, "end": 1.6, "layout": None},
                       {"id": "s0002", "start": 3.0, "end": 4.7, "layout": "pip"},
                       {"id": "s0003", "start": 6.0, "end": 7.7, "layout": "cam"}]
    edl["blurs"] = [{"id": "b001", "start": 3.0, "end": 4.0, "rect": [0.1, 0.1, 0.2, 0.1], "target": "screen"}]
    edl["zooms"] = [{"id": "z001", "start": 0.5, "end": 1.5, "rect": [0.5, 0.5, 0.4, 0.4], "target": "screen"}]
    edl["overlays"] = [{"id": "o001", "start": 3.2, "end": 4.0, "file": "work/lower-third.png", "rect": [0, 0.8, 0.4, 0.1]}]
    (d / "work/lower-third.png").write_bytes(b"png")
    v = Video(d)
    v.save_edl(edl)
    write_json(d / "work/transcripts/cam.json", {"source": "cam", "fingerprint": "x", "words": WORDS})
    return v


def test_times_and_ranges():
    assert parse_time("75") == 75 and parse_time("1:15") == 75 and parse_time("1:15.5") == 75.5
    assert parse_time("0:01:15") == 75
    assert parse_range("1:00-1:30") == (60, 90)
    for bad in ("1:15:", "abc", "-3"):
        with pytest.raises(VeditError):
            parse_time(bad)
    with pytest.raises(VeditError):
        parse_range("1:30-1:00")


def test_output_ranges_follow_the_long_edit_across_its_cuts(long_video):
    edl = long_video.load_edl()
    # 1.5-3.2 out spans the end of s0002 (master 3.4-4.7) and the start of s0003 (6.0-6.4).
    segs = pick_segments(edl, [(1.5, 3.2)])
    assert [(s["start"], s["end"]) for s in segs] == [(3.4, 4.7), (6.0, 6.4)]
    assert [s["layout"] for s in segs] == [None, "cam"]  # pip is for 16:9, cam carries over
    assert [(s["start"], s["end"]) for s in pick_segments(edl, [(3.5, 3.7)], master=True)] == [(3.5, 3.7)]
    # Overlapping ranges merge, and ranges given out of order play in the long video's order.
    assert [(s["start"], s["end"]) for s in pick_segments(edl, [(0.4, 0.9), (0.2, 0.6)])] == [(0.7, 1.4)]
    assert [s["start"] for s in pick_segments(edl, [(3.0, 3.5), (0.0, 0.5)])] == [0.5, 6.2]


def test_make_short_links_footage_and_keeps_the_long_video_as_it_was(long_video):
    before = long_video.edl_path.read_text()
    short, notes = make_short("hook", long_video, [(1.25, 3.2)], title="Cutting Shorts")
    edl = short.load_edl()
    assert edl["format"] == "short" and (edl["output"]["width"], edl["output"]["height"]) == (1080, 1920)
    assert edl["layout"]["default"] == "stack" and edl["captions"]["enabled"]
    # The range edge at master 3.1 falls inside "we" (3.1-3.3): it snaps out to keep the word.
    assert edl["segments"][0]["start"] == pytest.approx(3.02)
    assert edl["segments"][0]["text"].startswith("we cut shorts")
    assert [b["id"] for b in edl["blurs"]] == ["b001"] and edl["zooms"] == []  # z001 is outside the range
    assert edl["overlays"] == [] and any("overlay" in n for n in notes)
    for sid in ("cam", "screen"):
        link = short.raw / f"{sid}.mp4"
        assert link.is_symlink() and link.resolve() == (long_video.raw / f"{sid}.mp4").resolve()
    assert json.loads((short.work / "transcripts/cam.json").read_text())["words"] == WORDS
    assert "2026-12-01-long" in short.notes_path.read_text()
    assert long_video.edl_path.read_text() == before
    assert (short.dir.parent / ".current").read_text().strip() == short.slug


def test_keep_overlays_links_their_files(long_video):
    short, _ = make_short("with-overlays", long_video, [(1.2, 3.2)], keep_overlays=True)
    assert [o["id"] for o in short.load_edl()["overlays"]] == ["o001"]
    assert (short.work / "lower-third.png").resolve() == (long_video.work / "lower-third.png").resolve()


def test_a_range_past_the_end_makes_no_folder(long_video):
    with pytest.raises(VeditError, match="None of the ranges"):
        make_short("nothing", long_video, [(30, 40)])
    assert not any(p.name.endswith("-nothing") for p in long_video.dir.parent.iterdir())


@needs_ffmpeg
def test_the_short_renders_vertical(long_video):
    short, _ = make_short("render-me", long_video, [(0.0, 2.0)])
    edl = short.load_edl()
    edl["preview"] = {"width": 180, "height": 320}
    q = render.quality(edl, "preview", None)
    out = render.render(short, edl, q, 2, None, log=lambda *_: None)
    info = media.probe(out)
    assert (info["width"], info["height"]) == (180, 320)
    assert info["duration"] == pytest.approx(place(edl)[-1].out_end, abs=0.08)
    assert output_duration(edl) > 1.5


def test_cli(long_video, capsys):
    from vedit.cli import main
    assert main(["short", "from-cli", "--from", str(long_video.dir), "--range", "0:01.25-0:03.2"]) == 0
    out = capsys.readouterr().out
    assert "from 2026-12-01-long" in out and "note: left out 1 overlay" in out
    assert main(["--video", "from-cli", "short", "again", "--range", "0-1"]) == 1  # a Short is not a source
    assert "already a Short" in capsys.readouterr().err
