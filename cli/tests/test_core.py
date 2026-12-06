import numpy as np
import pytest

from vedit import audio, captions, chapters, edl as E, ocr
from vedit.project import VeditError, new_edl


def words(*spec):
    return [{"w": w, "s": s, "e": e, "type": "word"} for w, s, e in spec]


def test_place_quantizes_to_frames_and_maps_both_ways():
    edl = new_edl("t", "long")
    edl["segments"] = [{"id": "s0001", "start": 1.0, "end": 2.01}, {"id": "s0002", "start": 5.0, "end": 5.5}]
    placed = E.place(edl)
    assert [p.frames for p in placed] == [30, 15]
    assert placed[1].out_start == pytest.approx(1.0)
    p, master = E.out_to_master(placed, 1.25)
    assert p.id == "s0002" and master == pytest.approx(5.25)
    assert E.master_to_out(placed, 5.25) == pytest.approx(1.25)
    assert E.master_to_out(placed, 3.0) is None


def test_snap_moves_edges_out_of_words():
    edl = new_edl("t", "long")
    edl["segments"] = [{"id": "s0001", "start": 1.05, "end": 1.9}]
    ws = words(("hello", 1.0, 1.3), ("there", 1.7, 2.0))
    changes = E.snap(edl, ws, 0.06, 0.1)
    assert len(changes) == 2
    assert edl["segments"][0]["start"] == pytest.approx(0.94)
    assert edl["segments"][0]["end"] == pytest.approx(2.1)


def test_rough_cut_drops_long_gaps_and_standalone_fillers():
    ws = words(("so", 0.0, 0.2), ("this", 0.25, 0.5), ("um", 1.5, 1.7), ("works", 2.6, 3.0), ("fine", 3.05, 3.4))
    segs = E.rough_cut(ws, min_gap=0.45, pad_before=0.06, pad_after=0.1, drop_fillers=True)
    assert [(s["start"], s["end"]) for s in segs] == [(0.0, 0.6), (2.54, 3.5)]
    kept = E.rough_cut(ws, 0.45, 0.06, 0.1, drop_fillers=False)
    assert len(kept) == 3


def test_check_flags_overlap_and_bad_rects(tmp_path):
    from vedit.project import Video
    edl = new_edl("t", "long")
    edl["segments"] = [{"id": "s0001", "start": 0, "end": 2}, {"id": "s0002", "start": 1.5, "end": 3}]
    edl["zooms"] = [{"id": "z001", "start": 0, "end": 1, "rect": [0.8, 0, 0.5, 0.5]}]
    problems = E.check(Video(tmp_path), edl)
    assert any("before s0001 ends" in p for p in problems)
    assert any("runs off the frame" in p for p in problems)


def test_find_lag_recovers_known_offset():
    rng = np.random.default_rng(0)
    sr = audio.SYNC_SR
    ref = rng.standard_normal(sr * 20).astype(np.float32)
    # other started recording 0.75 s before the reference: other_time = master + 0.75
    other = np.concatenate([rng.standard_normal(int(sr * 0.75)).astype(np.float32) * 0.1, ref])
    lag, conf = audio.find_lag(ref, other)
    assert lag == pytest.approx(0.75, abs=1 / sr)
    assert conf > 8


def test_find_silences_relative_to_noise_floor():
    sr = 16000
    rng = np.random.default_rng(1)
    t = np.arange(sr * 6) / sr
    x = 0.002 * rng.standard_normal(len(t))
    speech = (t < 2) | (t > 3.5)
    x[speech] += 0.3 * np.sin(2 * np.pi * 220 * t[speech])
    spans, prof = audio.find_silences(x.astype(np.float32), sr, 0.4)
    assert len(spans) == 1
    a, b = spans[0]
    assert a == pytest.approx(2.0, abs=0.05) and b == pytest.approx(3.5, abs=0.05)
    assert prof["threshold_db"] > prof["floor_db"]


def test_assemble_matches_frame_length_and_fades_edges():
    sr = 48000
    samples = np.ones(sr * 10, dtype=np.float32)
    edl = new_edl("t", "long")
    edl["segments"] = [{"id": "s0001", "start": 1.0, "end": 2.0}, {"id": "s0002", "start": 4.0, "end": 4.5}]
    placed = E.place(edl)
    out = audio.assemble(samples, sr, 0.0, placed)
    assert len(out) == round(placed[-1].out_end * sr)
    assert out[0] == pytest.approx(0.0, abs=1e-6)
    assert out[sr // 2] == pytest.approx(1.0)
    assert out[sr - 1] < 0.01  # faded out at the join


def test_chapters_rules():
    good = chapters.parse("00:00 Intro\n01:10 Setup\n3:05 Demo\n")
    assert chapters.check(good, 400) == []
    bad = chapters.parse("0:05 Intro\n0:10 Too short\n")
    problems = chapters.check(bad, 100)
    assert any("at least 3" in p for p in problems)
    assert any("must start at 0:00" in p for p in problems)
    assert any("minimum 10s" in p for p in problems)
    with pytest.raises(VeditError):
        chapters.parse("Intro at the start")


def test_ocr_matches_and_masks():
    found = dict(ocr.matches("Contact jane.doe@example.com key sk-proj-AbCdEfGh1234567890XyZ"))
    assert "email" in found and "api_key" in found
    assert ocr.mask("sk-proj-AbCdEfGh1234567890XyZ").startswith("sk-")
    assert "1234567890" not in ocr.mask("sk-proj-AbCdEfGh1234567890XyZ")
    assert ocr.matches("Released 2026-12-05 at 10:30") == []


def test_caption_events_group_words_and_mark_active():
    edl = new_edl("t", "short")
    edl["segments"] = [{"id": "s0001", "start": 0.0, "end": 3.0}]
    p = E.place(edl)[0]
    ws = words(("this", 0.1, 0.3), ("is", 0.35, 0.5), ("um", 0.55, 0.7), ("a", 0.75, 0.8), ("test.", 0.85, 1.2),
               ("next", 2.0, 2.4))
    evs = captions.events(ws, p, max_words=3)
    assert [e["words"] for e in evs][:3] == [["this", "is", "a"]] * 3
    assert [e["active"] for e in evs][:3] == [0, 1, 2]
    assert all(e["t1"] > e["t0"] for e in evs)
