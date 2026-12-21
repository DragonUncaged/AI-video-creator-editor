"""vedit: the mechanical half of the AI video editor. Run `vedit <command> -h` for details."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from .project import VeditError, Video, find_video, init_video, set_current


def _video(args) -> Video:
    return find_video(args.video)


def _float_pair(a, b):
    a, b = float(a), float(b)
    if b <= a:
        raise VeditError("end must be after start")
    return a, b


# ---------------------------------------------------------------------------
# Setup

def cmd_doctor(args):
    from . import media
    from .project import load_env, repo_root
    load_env()
    ok = True
    env = repo_root() / ".env"
    if env.exists() and not env.is_file():
        print("MISS  .env is a folder, so no keys can be read. It must be a text file: copy .env.example to .env")
        ok = False

    def line(good, label, detail=""):
        nonlocal ok
        ok &= bool(good) or label.startswith("optional")
        print(f"{'ok  ' if good else 'MISS'}  {label}{'  ' + detail if detail else ''}")

    ff = shutil.which(media.FFMPEG)
    line(ff, "ffmpeg", ff or "brew install ffmpeg (macOS) or apt install ffmpeg (Linux)")
    if ff:
        # ffmpeg 7+ reads filter graphs with `-/filter_complex <file>`, older ones with
        # `-filter_complex_script`. vedit picks the right one, so 6.x works too.
        major = media.ffmpeg_major()
        line(major is None or major >= 6, "ffmpeg 6 or newer", f"version {major}" if major else "version unknown")
    line(shutil.which(media.FFPROBE), "ffprobe")
    if ff:
        import subprocess
        filters = subprocess.run([media.FFMPEG, "-hide_banner", "-filters"], capture_output=True, text=True).stdout
        encoders = subprocess.run([media.FFMPEG, "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
        for f in ("zoompan", "loudnorm", "afftdn", "alphamerge", "drawbox", "gblur"):
            line(f" {f} " in filters, f"ffmpeg filter {f}")
        line("h264_videotoolbox" in encoders, "optional: VideoToolbox H.264 encoder (macOS)",
             "" if "h264_videotoolbox" in encoders else "renders use libx264 instead, slower")
        line("libx264" in encoders or "h264_videotoolbox" in encoders, "an H.264 encoder (libx264 or VideoToolbox)")
    from .ocr import ocr_backend
    from .transcribe import local_backend
    lb = local_backend()
    line(lb, "optional: local transcription",
         {"mlx": "mlx-whisper", "faster": "faster-whisper"}.get(lb, "pip install -e 'cli[local]'"))
    ob = ocr_backend()
    line(ob, "optional: OCR for redaction",
         {"vision": "macOS Vision", "tesseract": "Tesseract"}.get(
             ob, "pip install -e 'cli[ocr]'" if sys.platform == "darwin" else "apt install tesseract-ocr"))
    for mod, label, hint in (("playwright", "optional: browser recording", "pip install -e 'cli[record]'"),
                             ("googleapiclient", "optional: YouTube upload", "pip install -e 'cli[youtube]'")):
        try:
            __import__(mod)
            line(True, label)
        except ImportError:
            line(False, label, hint)
    line(Path("/Applications/Google Chrome.app").exists(), "optional: Google Chrome (browser recording)")
    line(shutil.which("vhs"), "optional: vhs (terminal recording)", "" if shutil.which("vhs") else "brew install vhs")
    line(shutil.which("npx"), "optional: npx (HyperFrames / Remotion graphics)")
    line(shutil.which("say"), "optional: macOS say (free draft voice)")
    for key in ("ELEVENLABS_API_KEY", "OPENAI_API_KEY", "FAL_KEY"):
        line(bool(os.environ.get(key)), f"optional: {key}", "set" if os.environ.get(key) else "not set")
    print(f"transcription provider: {os.environ.get('VEDIT_TRANSCRIBE_PROVIDER', 'local')}")
    return 0 if ok else 1


def cmd_init(args):
    v = init_video(args.name, args.format, args.title)
    if args.generated:
        edl = v.load_edl()
        edl["layout"]["default"] = "black"
        edl["style"].setdefault("background", "#0E0F12")
        edl["layout"]["background"] = edl["style"]["background"]
        v.save_edl(edl)
        for sub in ("gen", "assets"):
            (v.dir / sub).mkdir(exist_ok=True)
    print(f"created {v.dir}\ncurrent video: {v.slug}")
    if args.generated:
        print("next: write script.json (see .claude/skills/generate-video/SKILL.md), then `vedit script`")


def cmd_use(args):
    v = find_video(args.name)
    set_current(v)
    print(f"current video: {v.slug}")


def cmd_status(args):
    from .edl import output_duration
    from .review import load_comments
    v = _video(args)
    edl = v.load_edl()
    print(f"{v.slug}  ({edl['format']}, {edl['output']['width']}x{edl['output']['height']} @ {edl['output']['fps']})")
    print(f"folder    {v.dir}")
    if not edl["sources"]:
        print("sources   none yet. Next: vedit ingest <files> --role ...")
        return
    for sid, s in edl["sources"].items():
        tr = "transcribed" if (v.work / "transcripts" / f"{sid}.json").exists() else ""
        dims = f"{s.get('width')}x{s.get('height')}" if s.get("has_video") else "audio"
        print(f"source    {sid:8} {s['role']:7} {dims:10} {s['duration']:8.1f}s  offset {s.get('offset', 0):+.3f}  {tr}")
    print(f"reference {edl.get('reference')}   audio {edl['audio'].get('source')}   clean {'yes' if edl['audio'].get('clean') else 'no'}")
    print(f"edit      {len(edl['segments'])} segments, {output_duration(edl):.1f}s out; "
          f"{len(edl['zooms'])} zooms, {len(edl['highlights'])} highlights, {len(edl['blurs'])} blurs, {len(edl['overlays'])} overlays")
    for q in ("preview", "final"):
        sp = v.work / "render" / f"status_{q}.json"
        if sp.exists():
            st = json.loads(sp.read_text())
            print(f"{q:9} {st.get('state')} {st.get('done')}/{st.get('total')} chunks")
    comments = load_comments(v)
    if comments:
        print(f"comments  {sum(c['status'] == 'open' for c in comments)} open of {len(comments)}")


def _guess_role(path: Path, info: dict) -> str:
    if not info["has_video"]:
        return "audio"
    name = path.name.lower()
    if any(k in name for k in ("screen", "capture", "display", "recording")):
        return "screen"
    return "camera"


def cmd_ingest(args):
    from . import media
    v = _video(args)
    edl = v.load_edl()
    files = [Path(f).expanduser().resolve() for f in args.files]
    roles = args.role or []
    if roles and len(roles) != len(files):
        raise VeditError("Give one --role per file, in the same order, or none to guess.")
    if args.id and len(files) != 1:
        raise VeditError("--id works with a single file.")
    for i, f in enumerate(files):
        if not f.exists():
            raise VeditError(f"No such file: {f}")
        info = media.probe(f)
        role = roles[i] if roles else _guess_role(f, info)
        base = args.id or {"camera": "cam", "screen": "screen", "audio": "mic"}[role]
        sid, n = base, 2
        while sid in edl["sources"]:
            sid, n = f"{base}{n}", n + 1
        dst = v.raw / f"{sid}{f.suffix.lower()}"
        v.raw.mkdir(exist_ok=True)
        if dst.exists() or dst.is_symlink():
            dst.unlink()
        if args.copy:
            shutil.copy2(f, dst)
        else:
            dst.symlink_to(f)
        src = {"path": v.rel(dst), "proxy": None, "role": role, "offset": 0.0, "original": str(f),
               "fingerprint": media.fingerprint(f), **info}
        if info["has_video"]:
            w, h = info["width"], info["height"]
            pw = 1280 if w >= h else media.even(1280 * w / h)
            proxy = v.sub("proxy") / f"{sid}.mp4"
            print(f"{sid}: {role}, {w}x{h} {info.get('fps')} fps, {info['duration']:.1f}s. Making proxy...")
            media.make_proxy(f, proxy, pw, True)
            pinfo = media.probe(proxy)
            src.update(proxy=v.rel(proxy), proxy_width=pinfo["width"], proxy_height=pinfo["height"])
        else:
            print(f"{sid}: {role}, {info['duration']:.1f}s audio")
        edl["sources"][sid] = src
    if not edl["audio"].get("source"):
        from .transcribe import speech_source
        edl["audio"]["source"] = speech_source(edl)
    if not edl.get("reference"):
        edl["reference"] = edl["audio"]["source"]
    v.save_edl(edl)
    print(f"audio source: {edl['audio']['source']}, reference clock: {edl['reference']}")
    if len([s for s in edl["sources"].values() if s.get("has_audio")]) > 1:
        print("next: vedit sync")


# ---------------------------------------------------------------------------
# Transcripts

def cmd_transcribe(args):
    from . import transcribe as tr
    v = _video(args)
    edl = v.load_edl()
    provider = args.provider or tr.default_provider()
    sid = args.source or tr.speech_source(edl)
    if not sid:
        raise VeditError("No source with audio.")
    if provider != "local":
        print(f"note: '{provider}' uploads this audio to a third-party API.")
    data, cached = tr.transcribe_source(v, edl, sid, provider, args.model, args.force, not args.no_verbatim)
    print(f"{sid}: {len(data['words'])} words ({'cached' if cached else data['provider']})")
    if sid == tr.speech_source(edl):
        print(f"wrote {v.rel(tr.write_packed(v, edl))}")


def cmd_text(args):
    from .edl import fmt_time, place
    from .transcribe import fmt_word, master_words, pack, write_packed
    v = _video(args)
    edl = v.load_edl()
    words = master_words(v, edl)
    if args.output:
        for p in place(edl):
            inside = [w for w in words if p.start <= (w["s"] + w["e"]) / 2 < p.end]
            if args.from_ is not None and p.out_end < args.from_ or args.to is not None and p.out_start > args.to:
                continue
            print(f"[{fmt_time(p.out_start)}] {p.id}  {' '.join(fmt_word(w) for w in inside)}")
        return
    write_packed(v, edl)
    for s, e, text in pack(words):
        if (args.from_ is None or e >= args.from_) and (args.to is None or s <= args.to):
            print(f"[{s:08.2f}-{e:08.2f}] {text}")


def cmd_words(args):
    from .transcribe import is_filler, master_words, words_between
    v = _video(args)
    edl = v.load_edl()
    a, b = _float_pair(args.start, args.end)
    for w in words_between(master_words(v, edl, args.source), a, b):
        tag = " filler" if is_filler(w["w"]) else " event" if w.get("type") == "event" else ""
        print(f"{w['s']:9.3f} {w['e']:9.3f}  {w['w']}{tag}")


# ---------------------------------------------------------------------------
# Audio

def cmd_sync(args):
    from . import audio
    v = _video(args)
    edl = v.load_edl()
    for line in audio.sync(v, edl, args.reference, args.window):
        print(line)
    v.save_edl(edl)


def cmd_audio(args):
    from . import audio
    v = _video(args)
    edl = v.load_edl()
    out = audio.clean(v, edl, args.highpass, args.denoise, not args.no_compress)
    v.save_edl(edl)
    print(f"wrote {v.rel(out)} ({edl['audio']['clean_chain'] or 'no filters'})")


def cmd_silences(args):
    from . import audio
    v = _video(args)
    edl = v.load_edl()
    data = audio.silences(v, edl, args.min, args.threshold)
    print(f"floor {data['floor_db']} dB, speech {data['speech_db']} dB, threshold {data['threshold_db']} dB")
    total = sum(b - a for a, b in data["silences"])
    print(f"{len(data['silences'])} silences of {args.min}s or more, {total:.1f}s total -> {v.rel(v.work / 'silences.json')}")
    for a, b in data["silences"][:40]:
        print(f"  {a:9.2f} - {b:9.2f}  ({b - a:.2f}s)")
    if len(data["silences"]) > 40:
        print(f"  ... {len(data['silences']) - 40} more in silences.json")


# ---------------------------------------------------------------------------
# Edit decision list

def cmd_rough(args):
    from .edl import fill_text, output_duration, rough_cut
    from .transcribe import master_words
    v = _video(args)
    edl = v.load_edl()
    if edl["segments"] and not args.force:
        raise VeditError(f"edl.json already has {len(edl['segments'])} segments. Use --force to replace them.")
    words = master_words(v, edl)
    edl["segments"] = rough_cut(words, args.min_gap, args.pad_before, args.pad_after, not args.keep_fillers)
    fill_text(edl, words)
    v.save_edl(edl)
    src_len = max((w["e"] for w in words), default=0) - min((w["s"] for w in words), default=0)
    out = output_duration(edl)
    print(f"{len(edl['segments'])} segments, {out:.1f}s kept of {src_len:.1f}s of speech span "
          f"({100 * (1 - out / src_len) if src_len else 0:.0f}% cut). Next: vedit edl show")


def cmd_edl(args):
    from .edl import check, fill_text, show, snap
    from .transcribe import master_words
    v = _video(args)
    edl = v.load_edl()
    try:
        words = master_words(v, edl)
    except VeditError:
        words = None
    if args.edl_cmd == "show":
        print("\n".join(show(edl, words)))
        return
    if args.fix and words:
        for c in snap(edl, words, args.pad_before, args.pad_after):
            print(f"fixed  {c}")
        fill_text(edl, words)
        v.save_edl(edl)
    problems = check(v, edl)
    for p in problems:
        print(f"problem  {p}")
    if not problems:
        print(f"edl ok: {len(edl['segments'])} segments")
    return 1 if problems else 0


def cmd_boundaries(args):
    from . import boundaries
    from .transcribe import default_provider, master_words
    v = _video(args)
    edl = v.load_edl()
    words = master_words(v, edl)
    res = boundaries.check(v, edl, words, args.provider or default_provider(), args.window, args.all,
                           args.pad_before, args.pad_after)
    for r in res:
        if r["status"] == "not found in window":
            print(f"{r['segment']} {r['edge']:5} '{r['word']}': not heard in the window, look at it with vedit timeline")
        else:
            print(f"{r['segment']} {r['edge']:5} '{r['word']}': {r['status']:5} delta {r['delta']:+.3f}s"
                  + (f" -> suggest {r['suggested']:.3f} (now {r['current']:.3f})" if r["status"] == "moved" else ""))
    if args.apply:
        n = boundaries.apply(edl, res)
        v.save_edl(edl)
        print(f"applied {n} change(s)")


# ---------------------------------------------------------------------------
# Looking at footage

def cmd_timeline(args):
    from . import visuals
    from .edl import place
    v = _video(args)
    edl = v.load_edl()
    a, b = _float_pair(args.start, args.end)
    words, sil, cuts = [], [], []
    if args.output:
        placed = place(edl)
        cuts = [p.out_start for p in placed[1:]]
        title = f"{v.slug}  output {a:.2f}-{b:.2f}s (yellow = cuts)"
    else:
        from .transcribe import master_words
        try:
            words = master_words(v, edl)
        except VeditError:
            pass
        sp = v.work / "silences.json"
        if sp.exists():
            sil = json.loads(sp.read_text())["silences"]
        cuts = [t for s in edl["segments"] for t in (s["start"], s["end"])]
        title = f"{v.slug}  master {a:.2f}-{b:.2f}s (yellow = segment edges, dark bands = silences)"
    out = v.sub("frames") / f"timeline_{'out' if args.output else 'm'}_{a:.2f}_{b:.2f}.png"
    print(visuals.sheet(v, edl, a, b, args.frames, args.output, words, sil, cuts, out, title))


def cmd_frame(args):
    from . import media
    v = _video(args)
    edl = v.load_edl()
    t = float(args.t)
    from .edl import source_of_role
    has_video = args.source or source_of_role(edl, "screen") or source_of_role(edl, "camera")
    if args.output or not has_video:  # generated videos have no video source: show the output
        src, name = v.out / "preview.mp4", "out"
        if args.full and (v.out / "final.mp4").exists():
            src = v.out / "final.mp4"
    else:
        sid = has_video
        s = edl["sources"][sid]
        src = v.path(s["path"] if args.full else s["proxy"])
        name, t = sid, t + s.get("offset", 0.0)
    out = v.sub("frames") / f"frame_{name}_{float(args.t):.2f}{'_full' if args.full else ''}.png"
    print(media.extract_frame(src, t, out))


# ---------------------------------------------------------------------------
# Redaction

def cmd_ocr_scan(args):
    from . import ocr
    v = _video(args)
    if args.assets:
        from .generate import load_script, media_files
        cands = ocr.scan_assets(v, media_files(load_script(v)), args.every)
        _print_asset_candidates(cands)
        print(f"{len(cands)} candidate(s). Look at each frame, then: vedit redact add --assets <ids> (or --all)")
        return
    edl = v.load_edl()
    cands = ocr.scan(v, edl, args.every, args.source, args.kept_only)
    _print_candidates(cands)
    print(f"{len(cands)} candidate(s). Look at each frame, then: vedit redact add <ids> (or --all)")


def _print_asset_candidates(cands):
    for c in cands:
        print(f"{c['id']}  {c['kind']:12} {c['text']:28} {c['file']} {c['start']:.1f}-{c['end']:.1f}s  "
              f"rect {c['rect']}  frame {c['frame']}")


def _print_candidates(cands):
    for c in cands:
        print(f"{c['id']}  {c['kind']:12} {c['text']:28} master {c['master_start']:8.2f}-{c['master_end']:8.2f}  "
              f"rect {c['rect']}  frame {c['frame']}")


def cmd_redact(args):
    from . import ocr
    v = _video(args)
    if args.assets:
        from .generate import load_script, script_path
        from .project import read_json, write_json
        if args.redact_cmd == "list":
            p = ocr.assets_path(v)
            _print_asset_candidates(read_json(p)["candidates"] if p.exists() else [])
            return
        raw = read_json(script_path(v))
        load_script(v)  # validates before writing
        added = ocr.add_asset_blurs(v, raw, args.ids, args.all, args.pad)
        write_json(script_path(v), raw)
        for b in added:
            print(f"blur {b['file']} rect {b['rect']} ({b['reason']}, from {b['from']})")
        print(f"{len(added)} blur(s) added to script.json. next: vedit build")
        return
    if args.redact_cmd == "list":
        _print_candidates(ocr.load_candidates(v))
        return
    edl = v.load_edl()
    added = ocr.add_blurs(v, edl, args.ids, args.all, args.pad)
    v.save_edl(edl)
    for b in added:
        print(f"added {b['id']} from {b['from']}: {b['start']:.2f}-{b['end']:.2f} rect {b['rect']}")
    print(f"{len(added)} blur(s) added")


# ---------------------------------------------------------------------------
# Rendering

def cmd_preview(args):
    from . import render
    v = _video(args)
    edl = v.load_edl()
    out = render.render(v, edl, render.quality(edl, "preview", None), args.jobs, None)
    print(f"preview ready: {out}")


def cmd_render(args):
    from . import media, render
    v = _video(args)
    edl = v.load_edl()
    q = render.quality(edl, "final", args.encoder)
    prefix = None if args.foreground else media.low_priority_prefix(args.efficiency_cores)
    if not args.foreground:
        # ffmpeg gets the prefix. Headless Chrome, for "html" overlays, inherits this instead.
        os.nice(10)
    if args.watch:
        render.watch(v, q, args.jobs, prefix)
    else:
        render.render(v, edl, q, args.jobs, prefix)


def cmd_verify(args):
    from . import verify
    from .transcribe import default_provider
    v = _video(args)
    edl = v.load_edl()
    lines, problems = verify.run(v, edl, args.final, args.sheets, args.transcribe, default_provider())
    print("\n".join(lines))
    for p in problems:
        print(f"problem  {p}")
    print("verify: ok" if not problems else f"verify: {len(problems)} problem(s)")
    return 1 if problems else 0


# ---------------------------------------------------------------------------
# Review

def cmd_review(args):
    from .review import serve
    serve(_video(args), args.port, not args.no_open)


def _print_comment(c, full=True):
    from .edl import fmt_time
    box = f" box {c['box']}" if c.get("box") else ""
    print(f"{c['id']} [{c['status']}] out {fmt_time(c['t'])} master {c['master']:.2f} {c['segment']}{box}")
    print(f"    {c['text']}")
    if full:
        print(f"    sources {c['source_times']}  frame {c.get('frame_path') or '-'}")
        for r in c.get("replies", []):
            print(f"    {r['by']}: {r['text']}")


def cmd_comments(args):
    from . import review
    v = _video(args)
    if args.comments_cmd == "list":
        cs = [c for c in review.load_comments(v) if not args.open or c["status"] == "open"]
        if args.json:
            print(json.dumps(cs, indent=2))
        else:
            for c in cs:
                _print_comment(c)
            print(f"{len(cs)} comment(s)")
    elif args.comments_cmd == "wait":
        new = review.wait_for_comments(v, args.timeout)
        if not new:
            print(f"no new comments in {args.timeout:.0f}s")
            return 2
        for c in new:
            _print_comment(c)
    elif args.comments_cmd == "resolve":
        for cid in args.ids:
            c = review.update_comment(v, cid, status=args.status, reply=args.reply)
            print(f"{c['id']} -> {c['status']}")


def cmd_chapters(args):
    from .chapters import check, parse
    v = _video(args)
    path = Path(args.file) if args.file else v.out / "chapters.txt"
    if not path.exists():
        raise VeditError(f"No {path}")
    meta = v.out / "final.json" if (v.out / "final.json").exists() else v.out / "preview.json"
    dur = json.loads(meta.read_text())["duration"] if meta.exists() else None
    chapters = parse(path.read_text())
    problems = check(chapters, dur)
    for p in problems:
        print(f"problem  {p}")
    print(f"{len(chapters)} chapters: {'ok' if not problems else 'fix the problems above'}")
    return 1 if problems else 0


def cmd_captions(args):
    from .captions import srt
    from .edl import place
    from .transcribe import master_words
    v = _video(args)
    edl = v.load_edl()
    out = v.out / "captions.srt"
    v.out.mkdir(exist_ok=True)
    out.write_text(srt(master_words(v, edl), place(edl)))
    print(f"wrote {out}")


def cmd_metadata(args):
    from .metadata import CATEGORIES, check_file
    v = _video(args)
    path = Path(args.file) if args.file else v.out / "metadata.json"
    r = check_file(v, path)
    for e in r.errors:
        print(f"problem  {e}")
    for w in r.warnings:
        print(f"warning  {w}")
    meta = json.loads(path.read_text())
    cat = str(meta.get("category_id", "28"))
    print(f"title {len(meta.get('title') or '')}/100 chars, description {len(r.description.encode())}/5000 bytes, "
          f"{len(meta.get('tags', []) or [])} tags, category {cat} {CATEGORIES.get(cat, '?')}: "
          f"{'ok' if r.ok else 'fix the problems above'}")
    return 0 if r.ok else 1


def cmd_short(args):
    from .shorts import find_long, make_short, parse_range
    long_video = find_long(args.source or args.video)
    ranges = [parse_range(r) for r in args.range]
    v, notes = make_short(args.name, long_video, ranges, args.title, args.master, args.keep_overlays)
    edl = v.load_edl()
    from .edl import output_duration
    print(f"created {v.dir} from {long_video.slug}: {len(edl['segments'])} segments, "
          f"{output_duration(edl):.1f}s, 1080x1920\ncurrent video: {v.slug}")
    for n in notes:
        print(f"note: {n}")
    print("next: vedit edl show, tighten the cut for a Short (taste/shorts.md), then vedit preview")


def cmd_record(args):
    from . import record
    v = _video(args)
    if args.record_cmd == "terminal":
        out = record.terminal(v, Path(args.tape), args.name)
    else:
        out = record.browser(v, Path(args.steps), args.name)
    print(f"recorded {out}")


def cmd_upload(args):
    from .upload import thumbnail_only, upload
    v = _video(args)
    file = Path(args.file) if args.file else v.out / "final.mp4"
    if args.thumbnail_only:
        thumbnail_only(v, file, not args.no_dry_run)
        return 0
    upload(v, file, Path(args.metadata) if args.metadata else v.out / "metadata.json", not args.no_dry_run)


# ---------------------------------------------------------------------------
# Generated videos: script.json -> voice -> AI clips -> edl.json

def _mmss(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"


def cmd_script(args):
    from . import aiclips, generate, tts
    v = _video(args)
    script = generate.load_script(v)
    cfg = tts.config(script, args.provider)
    rows, problems, warnings = generate.check(v, script, cfg)
    if args.text:
        for sc in script["scenes"]:
            print(f"## {sc['id']}  [{', '.join(generate._summary(x) for x in generate.visuals(sc))}]\n{sc['say']}\n")
    print(f"{'scene':<18}{'words':>6}{'secs':>7}  voiced  visuals")
    for r in rows:
        print(f"{r['id']:<18}{r['words']:>6}{r['seconds']:>7.1f}  {'yes' if r['voiced'] else 'no':<6}  {r['visuals']}")
    n = len(rows)
    pauses = sum(float(sc.get("pause", script.get("pause", 0.45))) for sc in script["scenes"][:-1])
    total = sum(r["seconds"] for r in rows) + pauses + float(script.get("lead_in", 0.4)) + float(script.get("tail", 1.2))
    est = "" if all(r["voiced"] for r in rows) else "about "
    if script.get("duration"):
        est, total = "fixed at ", float(script["duration"])
    print(f"\n{n} scenes, {sum(r['words'] for r in rows)} words, {est}{_mmss(total)} long")
    todo_chars = sum(r["chars"] for r in rows if not r["voiced"])
    if cfg["provider"] == "elevenlabs" and todo_chars:
        print(f"voice: {todo_chars} characters still to synthesize with ElevenLabs (about {todo_chars} credits)")
    edl = v.load_edl()
    aspect = "9:16" if edl["output"]["height"] > edl["output"]["width"] else "16:9"
    clips = [c for c in aiclips.requests_for(v, script, aspect, generate.ai_needs(v)) if not c["exists"]]
    if clips:
        known = [c["cost"] for c in clips if c["cost"] is not None]
        cost = f"about ${sum(known):.2f}" + (" plus models with unknown prices" if len(known) < len(clips) else "")
        print(f"AI clips: {len(clips)} to generate, {sum(c['duration'] for c in clips)}s, {cost}")
    for w in warnings:
        print(f"warning: {w}")
    for p in problems:
        print(f"PROBLEM: {p}")
    return 1 if problems else 0


def cmd_voice(args):
    from . import generate, tts
    v = _video(args)
    script = generate.load_script(v)
    cfg = tts.config(script, args.provider)
    res = tts.synthesize(v, script, cfg, set(args.scene) if args.scene else None, args.yes)
    if res["made"]:
        print(f"made {res['made']} scene(s). next: vedit build" + (f" --provider {args.provider}" if args.provider else ""))


def cmd_voices(args):
    from . import tts
    for x in tts.list_voices():
        labels = ", ".join(f"{k}: {val}" for k, val in x["labels"].items())
        print(f"{x['id']}  {x['name']:<24} {x['category'] or '':<12} {labels}")


def cmd_html(args):
    from . import html
    v = _video(args)
    if args.init:
        page = html.init_page(v, args.name)
        print(f"copied the explainer template to {v.rel(page.parent)}/. Rewrite scene.js for this video "
              f"(templates/explainer/README.md), then: vedit storyboard")
        return 0
    edl = v.load_edl()
    page = args.page
    if not page:
        from . import generate
        page = (generate.load_script(v).get("html") or {}).get("page")
        if not page:
            raise VeditError("Give a page, or set \"html\": {\"page\": ...} in script.json.")
    path = v.path(page) if not Path(page).is_absolute() else Path(page)
    o = edl["output"]
    w, h = (int(x) for x in args.size.split("x")) if args.size else (edl["preview"]["width"], edl["preview"]["height"])
    duration = args.duration or (max((s["end"] for s in edl["segments"]), default=10.0))
    data = html.timeline_data(v)
    dw = html.DESIGN_WIDTH if o["height"] > o["width"] else 1920
    if args.frames:
        frames = [float(x) for x in args.frames.split(",")]
        out = v.sub("html", "frames") / path.parent.name
        html.render(path, out, w, h, o["fps"], duration, data, dw, frames=frames)
        return 0
    out = Path(args.output) if args.output else v.sub("html") / f"{path.parent.name}_{w}x{h}_manual.mp4"
    html.render(path, out, w, h, o["fps"], duration, data, dw)
    print(f"wrote {out}")
    return 0


def cmd_storyboard(args):
    from . import storyboard
    storyboard.make(_video(args), args.per_scene)
    return 0


def cmd_cover(args):
    from . import cover
    cover.make(_video(args))
    print("look at out/cover-sheet.png. To change it, edit cover.json and run vedit cover again.")
    return 0


def cmd_sound(args):
    from . import generate, sound
    v = _video(args)
    script = generate.load_script(v)
    rows = sound.plan(v, script)
    if args.only:
        rows = [r for r in rows if r["kind"] == args.only]
    if not rows:
        print("no ElevenLabs music or sound effects in script.json")
        return 0
    res = sound.generate(rows, args.yes)
    if res["made"]:
        print("next: vedit build && vedit preview")
    return 0


def cmd_clips(args):
    from . import aiclips, generate
    v = _video(args)
    script = generate.load_script(v)
    edl = v.load_edl()
    aspect = "9:16" if edl["output"]["height"] > edl["output"]["width"] else "16:9"
    rows = aiclips.requests_for(v, script, aspect, generate.ai_needs(v))
    if args.scene:
        rows = [r for r in rows if r["scene"] in args.scene]
    if not rows:
        print("no ai visuals in script.json")
        return 0
    for r in rows:
        cost = f"${r['cost']:.2f}" if r["cost"] is not None else "price unknown"
        state = "exists" if r["exists"] else f"to make, {cost}"
        print(f"{r['scene']:<16} #{r['index']}  {r['duration']}s (on screen {r['need']}s)  {r['model']}  {state}\n"
              f"    {r['prompt'][:110]}")
    todo = [r for r in rows if not r["exists"]]
    if not todo:
        print("all AI clips exist")
        return 0
    known = [r["cost"] for r in todo if r["cost"] is not None]
    total = f"about ${sum(known):.2f}" + (" plus unknown-price models" if len(known) < len(todo) else "")
    if not args.yes:
        print(f"DRY RUN: {len(todo)} clip(s), {sum(r['duration'] for r in todo)}s of video, {total} at fal.ai "
              "list prices. The prompts go to fal.ai. Re-run with --yes to generate.")
        return 0
    print(f"generating {len(todo)} clip(s), {total}")
    errors = aiclips.generate(todo)
    for e in errors:
        print(f"ERROR: {e}")
    print(f"made {len(todo) - len(errors)} of {len(todo)}. next: vedit build")
    return 1 if errors else 0


def cmd_build(args):
    from . import generate, tts
    v = _video(args)
    script = generate.load_script(v)
    cfg = tts.config(script, args.provider)
    _, _, warnings = generate.check(v, script, cfg)
    res = generate.build(v, script, cfg)
    for s in res["table"]:
        shots = ", ".join(f"v{x['vis'] + 1}.{x['state']}@{x['t']:.2f} {x['how']}" for x in s["shots"])
        print(f"{s['id']:<16} {s['start']:7.2f}-{s['end']:7.2f}  {shots}")
    for w in warnings:
        print(f"warning: {w}")
    print(f"built {res['scenes']} scenes, {res['overlays']} overlays, {_mmss(res['duration'])} "
          f"({res['duration']:.1f}s). next: vedit preview")


# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="vedit", description=__doc__)
    ap.add_argument("--video", help="video folder name or path (default: current video)")
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="command")

    def add(name, fn, help_):
        p = sub.add_parser(name, help=help_, description=help_)
        p.set_defaults(fn=fn)
        return p

    add("doctor", cmd_doctor, "check tools, Python packages and API keys")
    p = add("init", cmd_init, "create a video folder and make it current")
    p.add_argument("name")
    p.add_argument("--format", choices=["long", "short"], default="long")
    p.add_argument("--title")
    p.add_argument("--generated", action="store_true", help="a video made from a script, with no footage")
    p = add("use", cmd_use, "switch the current video")
    p.add_argument("name")
    add("status", cmd_status, "summary of the current video")

    p = add("ingest", cmd_ingest, "add footage: link (or copy) into raw/, probe, make proxies")
    p.add_argument("files", nargs="+")
    p.add_argument("--role", action="append", choices=["camera", "screen", "audio"], help="one per file, in order")
    p.add_argument("--id", help="source id (single file only)")
    p.add_argument("--copy", action="store_true", help="copy instead of symlinking")

    p = add("transcribe", cmd_transcribe, "word-level transcript of the speech source (cached)")
    p.add_argument("--provider", choices=["local", "scribe", "openai"])
    p.add_argument("--model")
    p.add_argument("--source")
    p.add_argument("--force", action="store_true")
    p.add_argument("--no-verbatim", action="store_true", help="skip the prompt that keeps fillers")
    p = add("text", cmd_text, "packed transcript (master clock) or, with --output, the cut's text")
    p.add_argument("--output", action="store_true")
    p.add_argument("--from", dest="from_", type=float)
    p.add_argument("--to", type=float)
    p = add("words", cmd_words, "word timings between two master times")
    p.add_argument("start")
    p.add_argument("end")
    p.add_argument("--source")

    p = add("sync", cmd_sync, "align every source to the reference by audio cross-correlation")
    p.add_argument("--reference")
    p.add_argument("--window", type=float, default=600, help="seconds of audio to compare")
    p = add("audio", cmd_audio, "clean the voice track: high-pass, denoise, compress")
    p.add_argument("--highpass", type=int, default=80)
    p.add_argument("--denoise", choices=["off", "light", "strong"], default="light")
    p.add_argument("--no-compress", action="store_true")
    p = add("silences", cmd_silences, "silences measured against the room's noise floor")
    p.add_argument("--min", type=float, default=0.4)
    p.add_argument("--threshold", type=float, help="dB; default is relative to the noise floor")

    p = add("rough", cmd_rough, "first cut: keep speech, drop silences and standalone fillers")
    p.add_argument("--min-gap", type=float, default=0.45)
    p.add_argument("--pad-before", type=float, default=0.06)
    p.add_argument("--pad-after", type=float, default=0.10)
    p.add_argument("--keep-fillers", action="store_true")
    p.add_argument("--force", action="store_true")
    p = add("edl", cmd_edl, "check or show edl.json")
    p.add_argument("edl_cmd", choices=["check", "show"])
    p.add_argument("--fix", action="store_true", help="snap edges out of words and refresh segment text")
    p.add_argument("--pad-before", type=float, default=0.06)
    p.add_argument("--pad-after", type=float, default=0.10)
    p = add("boundaries", cmd_boundaries, "re-transcribe short windows around risky cut edges")
    p.add_argument("--all", action="store_true", help="every edge, not just retake zones")
    p.add_argument("--apply", action="store_true")
    p.add_argument("--provider", choices=["local", "scribe", "openai"])
    p.add_argument("--window", type=float, default=1.5)
    p.add_argument("--pad-before", type=float, default=0.06)
    p.add_argument("--pad-after", type=float, default=0.10)

    p = add("timeline", cmd_timeline, "PNG filmstrip + waveform with words for a time range")
    p.add_argument("start")
    p.add_argument("end")
    p.add_argument("--output", action="store_true", help="times are output times; sample the preview")
    p.add_argument("--frames", type=int, default=8)
    p = add("frame", cmd_frame, "one frame as PNG")
    p.add_argument("t")
    p.add_argument("--output", action="store_true")
    p.add_argument("--source")
    p.add_argument("--full", action="store_true", help="full resolution instead of the proxy")

    p = add("ocr-scan", cmd_ocr_scan, "find emails, keys and tokens on screen for blurring")
    p.add_argument("--every", type=float, default=2.0)
    p.add_argument("--source")
    p.add_argument("--kept-only", action="store_true")
    p.add_argument("--assets", action="store_true", help="scan the images and clips script.json places")
    p = add("redact", cmd_redact, "list OCR candidates or add them as blurs")
    p.add_argument("redact_cmd", choices=["list", "add"])
    p.add_argument("ids", nargs="*")
    p.add_argument("--all", action="store_true")
    p.add_argument("--pad", type=float, default=0.1)
    p.add_argument("--assets", action="store_true", help="asset candidates, blurred in script.json")

    p = add("preview", cmd_preview, "render the 720p preview (cached per segment)")
    p.add_argument("--jobs", type=int, default=4)
    p = add("render", cmd_render, "render the final video in chunks at low priority")
    p.add_argument("--watch", action="store_true", help="keep re-rendering as edl.json changes")
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--encoder", choices=["h264_vt", "hevc_vt", "x264"])
    p.add_argument("--efficiency-cores", action="store_true", help="also run under taskpolicy -b (slower)")
    p.add_argument("--foreground", action="store_true", help="normal priority")
    p = add("verify", cmd_verify, "check length, loudness and cut joins of a render")
    p.add_argument("--final", action="store_true")
    p.add_argument("--sheets", action="store_true", help="write cut contact sheets")
    p.add_argument("--transcribe", action="store_true", help="re-transcribe the render and diff the words")

    p = add("review", cmd_review, "serve the review player")
    p.add_argument("--port", type=int, default=4600)
    p.add_argument("--no-open", action="store_true")
    p = add("comments", cmd_comments, "review comments")
    csub = p.add_subparsers(dest="comments_cmd", required=True)
    c = csub.add_parser("list")
    c.add_argument("--open", action="store_true")
    c.add_argument("--json", action="store_true")
    c = csub.add_parser("wait", help="block until new open comments arrive")
    c.add_argument("--timeout", type=float, default=3600)
    c = csub.add_parser("resolve")
    c.add_argument("ids", nargs="+")
    c.add_argument("--status", choices=["fixed", "wontfix", "open"], required=True)
    c.add_argument("--reply")

    p = add("chapters", cmd_chapters, "check a YouTube chapter list")
    p.add_argument("chapters_cmd", choices=["check"])
    p.add_argument("file", nargs="?")
    p = add("captions", cmd_captions, "write out/captions.srt on the output timeline")
    p.add_argument("captions_cmd", choices=["srt"])
    p = add("metadata", cmd_metadata, "check out/metadata.json against YouTube's limits before an upload")
    p.add_argument("metadata_cmd", choices=["check"])
    p.add_argument("file", nargs="?")
    p = add("short", cmd_short, "cut a 9:16 Short from a long video, reusing its footage and transcripts")
    p.add_argument("name", help="name of the new Short's folder")
    p.add_argument("--from", dest="source", help="the long video (default: --video or the current video)")
    p.add_argument("--range", action="append", required=True,
                   help="start-end on the long video's output timeline, e.g. 1:15-1:52 (repeatable)")
    p.add_argument("--master", action="store_true", help="read the ranges on the master clock instead")
    p.add_argument("--title")
    p.add_argument("--keep-overlays", action="store_true", help="keep the long video's overlays (made for 16:9)")
    p = add("record", cmd_record, "scripted terminal or browser recording")
    rsub = p.add_subparsers(dest="record_cmd", required=True)
    r = rsub.add_parser("terminal")
    r.add_argument("tape")
    r.add_argument("--name")
    r = rsub.add_parser("browser")
    r.add_argument("steps")
    r.add_argument("--name")
    p = add("script", cmd_script, "check script.json: timing, cues, voice and AI-clip costs")
    p.add_argument("--text", action="store_true", help="also print the narration, scene by scene")
    p.add_argument("--provider", choices=["elevenlabs", "say", "silent"])
    p = add("voice", cmd_voice, "synthesize narration per scene (ElevenLabs: dry run unless --yes)")
    p.add_argument("--provider", choices=["elevenlabs", "say", "silent"], help="default: script.json voice.provider")
    p.add_argument("--scene", action="append", help="only these scene ids (repeatable)")
    p.add_argument("--yes", action="store_true", help="spend ElevenLabs credits")
    add("voices", cmd_voices, "list the ElevenLabs voices on your account")
    p = add("html", cmd_html, "render an animated HTML page to video, or to still frames with --frames")
    p.add_argument("page", nargs="?", help="default: script.json html.page")
    p.add_argument("--init", action="store_true", help="copy templates/explainer into assets/ and use it")
    p.add_argument("--name", default="film", help="folder name under assets/ for --init")
    p.add_argument("--frames", help="comma-separated times in seconds: write PNGs instead of a video")
    p.add_argument("--size", help="WxH, default the preview size")
    p.add_argument("--duration", type=float)
    p.add_argument("--output")
    p = add("storyboard", cmd_storyboard, "still frames of every scene on one sheet, for corrections before the video")
    p.add_argument("--per-scene", type=int, default=2)
    add("cover", cmd_cover, "the 9:16 cover and the 16:9 YouTube thumbnail, from cover.json, with a review sheet")
    p = add("sound", cmd_sound, "music bed and sound effects through ElevenLabs (dry run unless --yes)")
    p.add_argument("--only", choices=["music", "sfx"])
    p.add_argument("--yes", action="store_true", help="spend the credits the dry run showed")
    p = add("clips", cmd_clips, "AI B-roll through fal.ai (dry run unless --yes)")
    p.add_argument("--scene", action="append", help="only these scene ids (repeatable)")
    p.add_argument("--yes", action="store_true", help="spend money on fal.ai")
    p = add("build", cmd_build, "turn script.json, voice and clips into edl.json")
    p.add_argument("--provider", choices=["elevenlabs", "say", "silent"], help="default: script.json voice.provider")
    p = add("upload", cmd_upload, "upload to YouTube as private (dry run unless --no-dry-run)")
    p.add_argument("--file")
    p.add_argument("--metadata")
    p.add_argument("--thumbnail-only", action="store_true", help="set or replace the thumbnail of the video uploaded earlier")
    p.add_argument("--no-dry-run", action="store_true")
    return ap


def main(argv: list[str] | None = None) -> int:
    # Background runs (render --watch, comments wait) write to log files; flush every line.
    sys.stdout.reconfigure(line_buffering=True)
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args) or 0
    except VeditError as e:
        print(f"vedit: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130

