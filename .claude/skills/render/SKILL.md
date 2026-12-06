---
name: render
description: Render the preview and the final 4K video from edl.json, in cached chunks, at low priority. Use when a preview or final file is needed, when starting the background 4K render during review, when a render fails, or when the user asks why the machine is slow or a render is taking long.
---

# Render

Rendering is mechanical. Both renders read `edl.json` and nothing else.

## How it works

- **One chunk per segment.** Each kept segment renders to its own video file, named by a hash of everything that shapes it: source files, times, layout, zooms, blurs, highlights, overlays and captions that touch it, and encoder settings. Change one segment's entries and only that chunk's hash changes.
- **Audio is one pass.** The voice track is cut to the timeline with 30 ms fades at every join, then normalized to the loudness target. This takes seconds, so it runs in full every time.
- **Mux.** Chunks are joined without re-encoding, the audio is added, and the result goes to `out/`.

## Preview

```bash
vedit preview                 # 720p (or 720x1280 for Shorts) from proxies, hardware encoder, 4 jobs
vedit preview --jobs 6
```

Writes `out/preview.mp4` and `out/preview.json` (version, duration, segment map). The review player reloads when the version changes. Run this after every batch of EDL edits.

## Final

```bash
vedit render                          # 4K from raw sources, once
vedit render --watch                  # keep rendering as edl.json changes (run in the background)
vedit render --encoder x264           # slower, better quality per bit
vedit render --encoder hevc_vt        # smaller files
vedit render --efficiency-cores       # pin to efficiency cores: slowest, quietest
vedit render --foreground             # normal priority, only when the user is waiting
```

Default is the H.264 hardware encoder at about 45 Mbit/s for 4K, one job, under `nice`. Writes `out/final.mp4` and prunes chunks no longer referenced.

## The speculative render

Start `vedit render --watch` in the background as soon as the first preview passes self-check, before the user starts reviewing. While they watch, the 4K chunks fill in. When a comment changes a segment, only that chunk renders again. By the time the review ends, most of the final is done. Wasted work is a chunk or two.

Watch its output, or `work/render/status_final.json`, for progress. The player shows the same status.

## When a chunk fails

The error names the segment and prints the end of ffmpeg's stderr. The cause is nearly always in the EDL entries for that segment:

- a rect outside 0..1 or running off the frame
- an overlay file that doesn't exist or has no video stream
- a segment the source doesn't cover (check offsets with `vedit status`)

Fix the entry and run the render again. Finished chunks are cached.

## Checks after a render

```bash
vedit verify               # preview: duration vs EDL, loudness
vedit verify --sheets      # plus frame and waveform sheets at every cut. Read them
vedit verify --final       # the same against out/final.mp4
vedit verify --transcribe  # re-transcribes the output and diffs it against the expected text
```

Loudness should land within 1 LU of `audio.target_lufs` with true peak under `audio.true_peak`. You can't listen, so report the numbers rather than saying it sounds fine.

## Pitfalls

- Don't run two `render --watch` processes on the same video. Check for a running one before starting another.
- Disk fills up. 4K chunks for a 20 minute video can take 5 to 8 GB in `work/render/final/`. Check free space before a final render.
- A preview is not a final. Never hand `preview.mp4` over as the deliverable.
