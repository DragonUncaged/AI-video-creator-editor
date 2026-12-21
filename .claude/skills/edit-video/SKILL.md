---
name: edit-video
description: Edit a recorded video end to end, from raw footage to a reviewed final render. Use when the user hands over new footage ("edit this", "here's today's recording", a folder of clips), asks for a YouTube video or Short to be cut, or wants to pick up an edit that is partway done.
---

# Edit a video

This skill runs the whole pipeline and calls the stage skills in order. Each stage has its own SKILL.md with the detail. Check `vedit status` at any point to see where things stand.

## Before you start

1. Get the brief. What is the video, who is it for, long or Short, target length, anything that must stay or must go. If the user gave footage with no brief, look at the transcript first and then ask two or three questions shaped by what you see. Don't run a fixed questionnaire.
2. Check for a reuse request. If the user says "like the last one" or names an old video, read that folder's `notes.md` and `edl.json` before anything else.
3. Read `taste/style.md`, `taste/brand.md` and, for 9:16, `taste/shorts.md`. For a Short cut from a video that is already edited, start with `vedit short` (see "From a long video" in `taste/shorts.md`) instead of ingesting the footage again.

## The steps

### 1. Set up

```bash
vedit init "how I edit" --format long        # or --format short
vedit ingest ~/Movies/cam.mov ~/Movies/screen.mov ~/Movies/mic.wav \
  --role camera --role screen --role audio
```

Roles go in the same order as the files. Without `--role`, ingest guesses from the file. Check the guess with `vedit status`. Write the brief into `notes.md` now.

### 2. Transcribe, sync, clean audio

See [transcribe](../transcribe/SKILL.md).

```bash
vedit sync                       # audio cross-correlation, sets each source's offset
vedit transcribe                 # local provider unless the user set up scribe/openai
vedit audio --denoise light      # flags from taste/audio.md
```

Read the sync report. A low-confidence offset means look at `vedit timeline` around a clap or a hard consonant before trusting it. A source with no audio (some screen recordings) needs its offset set by hand in `edl.json`.

### 3. Rough cut

See [rough-cut](../rough-cut/SKILL.md). The CLI drafts a speech-only cut, then you choose takes, cut retakes and false starts, and keep the beats that matter.

### 4. Polish

- [screen-polish](../screen-polish/SKILL.md): zooms, highlights, layout switches.
- [redact](../redact/SKILL.md): always run `vedit ocr-scan` on any video with a screen recording.
- [graphics](../graphics/SKILL.md): diagrams, title cards, explainers. One sub-agent per graphic, in parallel.
- [record-demo](../record-demo/SKILL.md): only when the video needs a clean recording that wasn't captured.

### 5. Fact-check

See [fact-check](../fact-check/SKILL.md). Run it on the rough cut's text so the user can decide on re-records before the polish is final.

### 6. Preview and self-check

```bash
vedit edl check --fix
vedit preview
vedit verify --sheets
```

Read every cut sheet PNG. Look for flashes or jumps at cuts, waveform spikes at joins, captions under overlays, overlays showing the wrong frames, and blurs that miss. Fix, preview again, check again. Stop after three passes and list whatever is left for the user.

For anything the user will publish, spawn one critic sub-agent before the review. Give it the preview path, the cut sheets, `vedit text --output` and the brief. Ask it to roast, not praise: a verdict, ranked problems with timecodes, and the five fixes to make first. Apply the ones that hold up.

### 7. Review loop

See [review](../review/SKILL.md) and [render](../render/SKILL.md).

1. Start the 4K render in the background so it runs while the user watches: `vedit render --watch`, as a background command (see AGENTS.md if your agent can't run one).
2. Start the player: `vedit review` (also in the background).
3. Tell the user the URL and that comments reach you as they leave them.
4. Run `vedit comments wait` in the background. When it returns, fix the comments, run `vedit preview`, reply and resolve. Re-arm the wait.
5. The round ends when `vedit comments list --open` is empty and the user says the cut is good.

### 8. Finish

1. Write chapters with the [chapters](../chapters/SKILL.md) skill.
2. Wait for `render --watch` to report the final mux. Then stop it and run `vedit verify --final`.
3. Make the thumbnail with `vedit cover`, following [taste/thumbnails.md](../../../taste/thumbnails.md). It takes a frame of `out/final.mp4` at `at` (output seconds), or the user's photo in `image`. Show the user `out/cover-sheet.png`.
4. Write `out/captions.srt` with `vedit captions srt` if the user uploads captions.
5. Fill in `notes.md`: decisions, every review round, anything to reuse.
6. Upload only when asked, through [upload-draft](../upload-draft/SKILL.md).

## Done means

- `out/final.mp4` exists, `vedit verify --final` passes or its warnings are explained to the user.
- No open comments.
- `out/chapters.txt` passes `vedit chapters check` (long-form only).
- `out/thumbnail.jpg` (long-form) or `out/cover.jpg` (Shorts) exists and the user has seen the sheet.
- `notes.md` is filled in.

## Pitfalls

- Editing `edl.json` while `render --watch` runs is fine. It re-renders only the chunks whose hash changed. Editing raw footage is not fine. Never touch `raw/`.
- Don't re-transcribe after the audio cleanup. Transcripts belong to the source file, not the cleaned track, and the clock is the same.
- Don't present the preview as the final. The preview is 720p from proxies.
