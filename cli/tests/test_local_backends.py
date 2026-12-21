"""On-device transcription and OCR off the Mac: faster-whisper and Tesseract."""
import shutil
import sys
import types
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from vedit import ocr, transcribe
from vedit.project import VeditError

# ---------------------------------------------------------------------------
# faster-whisper

def test_mlx_model_names_map_to_faster_whisper_names():
    assert transcribe.faster_model_name(None) == "large-v3-turbo"
    assert transcribe.faster_model_name("mlx-community/whisper-large-v3-turbo") == "large-v3-turbo"
    assert transcribe.faster_model_name("mlx-community/whisper-small-mlx") == "small"
    assert transcribe.faster_model_name("medium.en") == "medium.en"
    assert transcribe.faster_model_name("/models/my-ct2-model") == "/models/my-ct2-model"


@pytest.fixture()
def fake_faster(monkeypatch):
    calls = {}

    class Word:
        def __init__(self, word, start, end):
            self.word, self.start, self.end = word, start, end

    class Model:
        def __init__(self, name, device, compute_type):
            calls["init"] = (name, device, compute_type)

        def transcribe(self, path, **kw):
            calls["kw"] = kw
            segs = [types.SimpleNamespace(words=[Word(" Um,", 0.1, 0.3), Word(" hello", 0.4, 0.8)]),
                    types.SimpleNamespace(words=[Word(" ", 0.9, 0.9), Word(" again", 1.0, 1.4)])]
            return iter(segs), types.SimpleNamespace(language="en")

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Model))
    monkeypatch.setattr(transcribe, "_apple_silicon", lambda: False)
    transcribe._faster_model.cache_clear()
    yield calls
    transcribe._faster_model.cache_clear()


def test_local_uses_faster_whisper_off_apple_silicon(fake_faster, monkeypatch, tmp_path):
    monkeypatch.setattr(transcribe, "local_backend", lambda: "faster")
    monkeypatch.setenv("VEDIT_LOCAL_MODEL", "mlx-community/whisper-large-v3-turbo")  # as in .env.example
    words, lang = transcribe.transcribe_wav(tmp_path / "a.wav", "local")
    assert lang == "en"
    assert words == [{"w": "Um,", "s": 0.1, "e": 0.3, "type": "word"}, {"w": "hello", "s": 0.4, "e": 0.8, "type": "word"},
                     {"w": "again", "s": 1.0, "e": 1.4, "type": "word"}]
    assert fake_faster["init"] == ("large-v3-turbo", "auto", "default")
    kw = fake_faster["kw"]
    assert kw["word_timestamps"] and not kw["vad_filter"] and kw["initial_prompt"] == transcribe.VERBATIM_PROMPT


def test_backend_choice(monkeypatch):
    import importlib.util
    have = set()
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object() if name in have else None)
    monkeypatch.setattr(transcribe, "_apple_silicon", lambda: True)
    assert transcribe.local_backend() is None
    have.add("faster_whisper")
    assert transcribe.local_backend() == "faster"
    have.add("mlx_whisper")
    assert transcribe.local_backend() == "mlx"
    monkeypatch.setattr(transcribe, "_apple_silicon", lambda: False)
    assert transcribe.local_backend() == "faster"  # mlx-whisper only runs on Apple Silicon


def test_no_local_whisper_says_how_to_get_one(monkeypatch, tmp_path):
    monkeypatch.setattr(transcribe, "local_backend", lambda: None)
    monkeypatch.setattr(transcribe, "_apple_silicon", lambda: False)
    with pytest.raises(VeditError, match="faster-whisper"):
        transcribe.transcribe_wav(tmp_path / "a.wav", "local")


# ---------------------------------------------------------------------------
# Tesseract

HEADER = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"
TSV = HEADER + "\n" + "\n".join("\t".join(map(str, r)) for r in [
    (1, 1, 0, 0, 0, 0, 0, 0, 1000, 500, -1, ""),
    (4, 1, 1, 1, 1, 0, 100, 50, 300, 20, -1, ""),
    (5, 1, 1, 1, 1, 1, 100, 50, 80, 20, 96, "contact:"),
    (5, 1, 1, 1, 1, 2, 200, 52, 200, 18, 91, "jane@example.com"),
    (5, 1, 2, 1, 1, 1, 500, 400, 100, 25, 90, "Settings"),
    (5, 1, 2, 1, 1, 2, 610, 400, 10, 25, 10, " "),
]) + "\n"


def test_tesseract_words_join_into_lines_with_page_fractions():
    lines = ocr.tesseract_lines(TSV)
    assert lines[0][0] == "contact: jane@example.com"
    assert lines[0][1] == pytest.approx((0.1, 0.1, 0.3, 0.04))
    assert lines[1][0] == "Settings"
    assert [k for k, _ in ocr.matches(lines[0][0])] == ["email"]
    assert ocr.tesseract_lines("") == []


def test_ocr_backend(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(ocr, "tesseract_bin", lambda: None)
    assert ocr.ocr_backend() is None
    with pytest.raises(VeditError, match="Tesseract"):
        ocr._ocr_image(Path("x.jpg"))
    monkeypatch.setattr(ocr, "tesseract_bin", lambda: "/usr/bin/tesseract")
    assert ocr.ocr_backend() == "tesseract"


@pytest.mark.skipif(not shutil.which("tesseract"), reason="needs tesseract")
def test_tesseract_finds_an_email_on_a_screen(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    img = Image.new("RGB", (1920, 1080), (30, 30, 30))
    d = ImageDraw.Draw(img)
    d.text((900, 400), "contact: jane.doe@example.com", fill="white", font=ImageFont.load_default(size=32))
    img.save(tmp_path / "f.jpg")
    lines = ocr._ocr_image(tmp_path / "f.jpg")
    hit = next(box for text, box in lines if any(k == "email" for k, _ in ocr.matches(text)))
    x, y, w, _ = hit
    assert 0.4 < x < 0.5 and 0.33 < y < 0.4 and w > 0.1
