"""`vedit metadata check` and the same check inside `vedit upload`."""
import json

import pytest

from vedit import metadata, upload
from vedit.cli import main
from vedit.project import VeditError, Video, new_edl

GOOD = {"title": "How I edit videos with Claude Code", "description": "What the video covers.",
        "tags": ["claude code", "video editing", "ffmpeg"], "category_id": "28", "made_for_kids": False}


def make(tmp_path, meta=GOOD, fmt="long", chapters=None, duration=None):
    d = tmp_path / "v"
    (d / "out").mkdir(parents=True)
    v = Video(d)
    v.save_edl(new_edl("t", fmt))
    (d / "out/metadata.json").write_text(json.dumps(meta))
    if chapters:
        (d / "out/chapters.txt").write_text(chapters)
    if duration:
        (d / "out/final.json").write_text(json.dumps({"duration": duration}))
    (d / "out/final.mp4").write_bytes(b"x")
    return v


def test_good_metadata_passes(tmp_path):
    r = metadata.check_file(make(tmp_path), tmp_path / "v/out/metadata.json")
    assert r.ok and r.warnings == []


def test_tags_are_counted_the_way_youtube_counts_them():
    assert metadata.tags_length(["a b", "cd"]) == 5 + 1 + 2  # quotes around "a b", one comma
    assert metadata.tags_length([]) == 0


@pytest.mark.parametrize("change, problem", [
    ({"title": ""}, "title is missing"),
    ({"title": "x" * 101}, "over YouTube's 100"),
    ({"title": "Use <video> tags"}, "title has < or >"),
    ({"description": "a > b"}, "description has < or >"),
    ({"description": "é" * 2501}, "5002 bytes"),
    ({"tags": ["word"] * 120}, "over YouTube's 500"),
    ({"tags": ["a,b"]}, "commas"),
    ({"tags": "one, two"}, "list of text"),
    ({"category_id": 99}, "not one you can upload to"),
    ({"made_for_kids": "no"}, "true or false"),
])
def test_what_youtube_rejects_is_an_error(tmp_path, change, problem):
    r = metadata.check(make(tmp_path), {**GOOD, **change})
    assert not r.ok and any(problem in e for e in r.errors), r.errors


def test_taste_problems_are_warnings(tmp_path):
    r = metadata.check(make(tmp_path), {**GOOD, "title": "THIS IS A VERY LONG TITLE THAT GOES ON AND ON PAST SIXTY CHARS",
                                       "tags": ["ffmpeg", "FFmpeg"], "description": "", "privacy": "public"})
    assert r.ok
    text = " ".join(r.warnings)
    for w in ("search and phones", "all capitals", "repeated tags: FFmpeg", "description is empty", "privacy"):
        assert w in text


def test_chapters_are_appended_and_checked_against_the_length(tmp_path):
    v = make(tmp_path, chapters="0:00 Intro\n0:20 Middle\n0:40 End\n", duration=60)
    r = metadata.check_file(v, v.out / "metadata.json")
    assert r.ok and r.description.endswith("00:00 Intro\n00:20 Middle\n00:40 End")
    v = make(tmp_path / "b", chapters="0:00 Intro\n0:20 Middle\n0:55 End\n", duration=60)
    assert any("chapters.txt" in e for e in metadata.check_file(v, v.out / "metadata.json").errors)


def test_a_long_short_is_flagged(tmp_path):
    v = make(tmp_path, fmt="short", duration=200)
    assert any("treats anything over 180s" in w for w in metadata.check_file(v, v.out / "metadata.json").warnings)


def test_upload_refuses_what_the_check_rejects(tmp_path):
    v = make(tmp_path, {**GOOD, "tags": ["a<b"]})
    with pytest.raises(VeditError, match="metadata check"):
        upload.build_request(v, v.out / "final.mp4", v.out / "metadata.json")
    v = make(tmp_path / "ok")
    body = upload.build_request(v, v.out / "final.mp4", v.out / "metadata.json")
    assert body["status"]["privacyStatus"] == "private" and body["snippet"]["title"] == GOOD["title"]


def test_cli_exit_code(tmp_path, capsys):
    v = make(tmp_path, {**GOOD, "title": ""})
    assert main(["--video", str(v.dir), "metadata", "check"]) == 1
    assert "problem  title is missing" in capsys.readouterr().out
    v = make(tmp_path / "ok")
    assert main(["--video", str(v.dir), "metadata", "check"]) == 0
