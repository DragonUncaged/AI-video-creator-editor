"""Find secrets and personal data on screen recordings, for blurring.

Every match is masked before it is written or printed: the point is to hide these values,
so this tool never echoes them in full.
"""
from __future__ import annotations

import csv
import io
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import media
from .edl import next_id, source_of_role
from .project import VeditError, Video, read_json, write_json

PATTERNS = {
    "email": r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    "api_key": r"\bsk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{16,}",
    "aws_key": r"\bAKIA[0-9A-Z]{16}\b",
    "github_token": r"\bgh[pousr]_[A-Za-z0-9]{20,}",
    "slack_token": r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
    "google_key": r"\bAIza[0-9A-Za-z_-]{30,}",
    "jwt": r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}",
    "private_key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "assignment": r"(?i)\b(?:api[_-]?key|secret|token|passw(?:or)?d|pwd|bearer)\b\s*[:=]?\s*['\"]?[A-Za-z0-9_\-./+]{8,}",
    "long_token": r"\b(?=[A-Za-z0-9_\-]*\d)(?=[A-Za-z0-9_\-]*[A-Za-z])[A-Za-z0-9_\-]{32,}\b",
    "phone": r"(?<![\w.])\+?\d[\d ()-]{8,16}\d(?![\w.])",
}


def mask(s: str) -> str:
    if len(s) <= 6:
        return "*" * len(s)
    return f"{s[:3]}…{s[-2:]} ({len(s)} chars)"


def matches(text: str) -> list[tuple[str, str]]:
    found, taken = [], []
    for kind, pat in PATTERNS.items():
        for m in re.finditer(pat, text):
            span = m.span()
            if any(span[0] < b and a < span[1] for a, b in taken):
                continue
            val = m.group(0)
            if kind == "phone" and not 10 <= len(re.sub(r"\D", "", val)) <= 15:
                continue
            taken.append(span)
            found.append((kind, val))
    return found


def ocr_backend() -> str | None:
    """"vision" (macOS, through ocrmac), "tesseract" (any system with the tesseract binary), or None."""
    if sys.platform == "darwin":
        import importlib.util
        if importlib.util.find_spec("ocrmac"):
            return "vision"
    if tesseract_bin():
        return "tesseract"
    return None


def tesseract_bin() -> str | None:
    return os.environ.get("VEDIT_TESSERACT") or shutil.which("tesseract")


def _ocr_image(path: Path) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Lines of text with [x, y, w, h] boxes, top-left origin, 0..1."""
    backend = ocr_backend()
    if backend == "vision":
        return _ocr_vision(path)
    if backend == "tesseract":
        return _ocr_tesseract(path)
    hint = "pip install -e 'cli[ocr]'" if sys.platform == "darwin" else "install tesseract (apt install tesseract-ocr, or choco install tesseract on Windows)"
    raise VeditError(f"OCR needs macOS Vision or Tesseract: {hint}")


def _ocr_vision(path: Path) -> list[tuple[str, tuple[float, float, float, float]]]:
    try:
        from ocrmac import ocrmac
    except ImportError as e:
        raise VeditError("OCR needs ocrmac (macOS Vision): pip install -e 'cli[ocr]'") from e
    out = []
    for text, _conf, (x, y, w, h) in ocrmac.OCR(str(path), recognition_level="accurate").recognize():
        out.append((text, (x, 1 - y - h, w, h)))  # Vision boxes start at the bottom-left
    return out


def _ocr_tesseract(path: Path) -> list[tuple[str, tuple[float, float, float, float]]]:
    # psm 11 (sparse text) finds the scattered labels, fields and terminal lines of a screen recording
    # better than the default page layout, which expects paragraphs.
    psm = os.environ.get("VEDIT_TESSERACT_PSM", "11")
    r = subprocess.run([tesseract_bin(), str(path), "stdout", "--psm", psm, "-l", os.environ.get("VEDIT_TESSERACT_LANG", "eng"), "tsv"],
                       capture_output=True, text=True, check=False)
    if r.returncode != 0:
        raise VeditError(f"tesseract failed on {path.name}: {r.stderr.strip()[-300:]}")
    return tesseract_lines(r.stdout)


def tesseract_lines(tsv: str) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Join tesseract's TSV words into lines, with boxes as fractions of the page (level 1 row)."""
    page_w = page_h = None
    lines: dict[tuple, list[dict]] = {}
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        try:
            level = int(row["level"])
            left, top, w, h = (int(row[k]) for k in ("left", "top", "width", "height"))
        except (KeyError, TypeError, ValueError):
            continue
        if level == 1:
            page_w, page_h = w, h
        text = (row.get("text") or "").strip()
        if level != 5 or not text:
            continue
        key = (row["page_num"], row["block_num"], row["par_num"], row["line_num"])
        lines.setdefault(key, []).append({"t": text, "x": left, "y": top, "w": w, "h": h})
    if not page_w or not page_h:
        return []
    out = []
    for words in lines.values():
        words.sort(key=lambda d: d["x"])
        x0, y0 = min(d["x"] for d in words), min(d["y"] for d in words)
        x1, y1 = max(d["x"] + d["w"] for d in words), max(d["y"] + d["h"] for d in words)
        out.append((" ".join(d["t"] for d in words),
                    (x0 / page_w, y0 / page_h, (x1 - x0) / page_w, (y1 - y0) / page_h)))
    return out


def _iou(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    return inter / (aw * ah + bw * bh - inter + 1e-9)


def scan(video: Video, edl: dict, every: float, source: str | None, kept_only: bool, log=print) -> list[dict]:
    sid = source or source_of_role(edl, "screen")
    if not sid:
        raise VeditError("No screen source. Pass --source.")
    src = edl["sources"][sid]
    off = src.get("offset", 0.0)
    path = video.path(src["path"])
    frames_dir = video.sub("ocr", sid)
    for old in frames_dir.glob("f_*.jpg"):
        old.unlink()
    log(f"sampling {sid} every {every}s at 1920 px wide")
    media.ffmpeg("-i", path, "-vf", f"fps=1/{every}:round=down,scale=1920:-2", "-q:v", "3", frames_dir / "f_%05d.jpg")
    frames = sorted(frames_dir.glob("f_*.jpg"))
    spans = [(s["start"], s["end"]) for s in edl["segments"]] if kept_only else None
    open_cands: list[dict] = []
    done: list[dict] = []
    for i, f in enumerate(frames):
        t_src = i * every
        master = t_src - off
        if spans is not None and not any(a - every <= master <= b + every for a, b in spans):
            continue
        hits = []
        for text, box in _ocr_image(f):
            for kind, val in matches(text):
                hits.append((kind, val, box))
        still = []
        for c in open_cands:
            match = next((h for h in hits if h[0] == c["kind"] and h[1] == c["_val"] and _iou(h[2], c["rect"]) > 0.3), None)
            if match:
                c["src_end"] = t_src + every
                hits.remove(match)
                still.append(c)
            else:
                done.append(c)
        for kind, val, box in hits:
            still.append({"kind": kind, "_val": val, "text": mask(val), "rect": [round(v, 4) for v in box],
                          "src_start": max(0.0, t_src - every / 2), "src_end": t_src + every, "frame": video.rel(f)})
        open_cands = still
        if (i + 1) % 50 == 0:
            log(f"  {i + 1}/{len(frames)} frames")
    done += open_cands
    done.sort(key=lambda c: c["src_start"])
    cands = []
    for n, c in enumerate(done, 1):
        c.pop("_val")
        c["id"] = f"r{n:03d}"
        c["master_start"] = round(c["src_start"] - off, 3)
        c["master_end"] = round(min(c["src_end"], src["duration"]) - off, 3)
        c["source"] = sid
        cands.append(c)
    write_json(video.work / "redact_candidates.json", {"source": sid, "every": every, "candidates": cands})
    return cands


def load_candidates(video: Video) -> list[dict]:
    p = video.work / "redact_candidates.json"
    if not p.exists():
        raise VeditError("No candidates. Run `vedit ocr-scan` first.")
    return read_json(p)["candidates"]


def add_blurs(video: Video, edl: dict, ids: list[str], all_: bool, pad: float) -> list[dict]:
    cands = load_candidates(video)
    chosen = cands if all_ else [c for c in cands if c["id"] in set(ids)]
    missing = set(ids) - {c["id"] for c in cands}
    if missing:
        raise VeditError(f"Unknown candidate ids: {', '.join(sorted(missing))}")
    have = {b.get("from") for b in edl["blurs"]}
    added = []
    role = edl["sources"][chosen[0]["source"]]["role"] if chosen else "screen"
    target = "cam" if role == "camera" else "screen"
    for c in chosen:
        if c["id"] in have:
            continue
        x, y, w, h = c["rect"]
        px, py = w * pad + 0.004, h * pad + 0.004
        rect = [max(0.0, x - px), max(0.0, y - py)]
        rect += [min(1 - rect[0], w + 2 * px), min(1 - rect[1], h + 2 * py)]
        b = {"id": next_id(edl["blurs"], "b"), "start": c["master_start"], "end": c["master_end"],
             "rect": [round(v, 4) for v in rect], "target": target, "reason": f"{c['kind']} {c['text']}", "from": c["id"]}
        edl["blurs"].append(b)
        added.append(b)
    return added


# ---------------------------------------------------------------------------
# Assets of generated videos: images and clips placed by script.json, blurred per file

def assets_path(video: Video) -> Path:
    return video.work / "redact_assets.json"


def scan_assets(video: Video, files: list[str], every: float, log=print) -> list[dict]:
    """OCR every image and clip that script.json places. Rects are 0..1 of the asset's own frame."""
    cands, scanned = [], {}
    for rel in files:
        path = video.path(rel)
        if not path.exists():
            log(f"skip {rel}: missing")
            continue
        info = media.probe(path)
        if path.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
            frames = [(0.0, path)]
        else:
            folder = video.sub("ocr", "assets", path.stem)
            for old in folder.glob("f_*.jpg"):
                old.unlink()
            media.ffmpeg("-i", path, "-vf", f"fps=1/{every}:round=down,scale=1920:-2", "-q:v", "3", folder / "f_%05d.jpg")
            frames = [(i * every, f) for i, f in enumerate(sorted(folder.glob("f_*.jpg")))]
        log(f"scanning {rel}: {len(frames)} frame(s)")
        found: list[dict] = []
        for t, f in frames:
            for text, box in _ocr_image(f):
                for kind, val in matches(text):
                    same = next((c for c in found if c["kind"] == kind and c["_val"] == val and _iou(box, c["rect"]) > 0.3), None)
                    if same:
                        same["end"] = round(t + every, 2)
                        continue
                    found.append({"file": rel, "kind": kind, "_val": val, "text": mask(val),
                                  "rect": [round(v, 4) for v in box], "start": round(max(0.0, t - every / 2), 2),
                                  "end": round(min(t + every, info["duration"] or every), 2), "frame": video.rel(f)})
        for c in found:
            c.pop("_val")
        cands += found
        scanned[rel] = media.fingerprint(path)
    for n, c in enumerate(cands, 1):
        c["id"] = f"a{n:03d}"
    old = read_json(assets_path(video)) if assets_path(video).exists() else {}
    write_json(assets_path(video), {"every": every, "scanned": {**old.get("scanned", {}), **scanned},
                                    "candidates": cands})
    return cands


def unscanned(video: Video, files: list[str]) -> list[str]:
    """Asset files never scanned, or changed since their scan."""
    seen = read_json(assets_path(video)).get("scanned", {}) if assets_path(video).exists() else {}
    out = []
    for rel in files:
        path = video.path(rel)
        if path.exists() and seen.get(rel) != media.fingerprint(path):
            out.append(rel)
    return out


def add_asset_blurs(video: Video, script: dict, ids: list[str], all_: bool, pad: float) -> list[dict]:
    """Copy chosen candidates into script.json's "blurs", keyed by file, so every use of the asset is blurred."""
    if not assets_path(video).exists():
        raise VeditError("No asset candidates. Run `vedit ocr-scan --assets` first.")
    cands = read_json(assets_path(video))["candidates"]
    chosen = cands if all_ else [c for c in cands if c["id"] in set(ids)]
    missing = set(ids) - {c["id"] for c in cands}
    if missing:
        raise VeditError(f"Unknown candidate ids: {', '.join(sorted(missing))}")
    blurs = script.setdefault("blurs", {})
    added = []
    for c in chosen:
        have = blurs.setdefault(c["file"], [])
        if any(b.get("reason") == f"{c['kind']} {c['text']}" and b.get("rect_raw") == c["rect"] for b in have):
            continue
        x, y, w, h = c["rect"]
        px, py = w * pad + 0.004, h * pad + 0.004
        rect = [max(0.0, x - px), max(0.0, y - py)]
        rect += [min(1 - rect[0], w + 2 * px), min(1 - rect[1], h + 2 * py)]
        b = {"rect": [round(v, 4) for v in rect], "rect_raw": c["rect"], "reason": f"{c['kind']} {c['text']}"}
        have.append(b)
        added.append({**b, "file": c["file"], "from": c["id"]})
    return added
