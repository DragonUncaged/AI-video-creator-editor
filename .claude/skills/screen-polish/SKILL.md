---
name: screen-polish
description: Add zooms, highlights and layout changes so screen recordings are readable and the viewer looks at the right thing. Use after the rough cut on any video with a screen recording, or when the user says text is too small, a zoom is off, or the face cam should be bigger or smaller.
---

# Screen polish

Screen recordings are 4K, and most viewers watch at 1080p or on a phone. Without zooms, nobody can read the code. This stage tells the viewer where to look.

Read `taste/style.md` first. It sets how often to zoom, how far, and when the face cam goes full screen.

## Find what to zoom

1. Read `vedit edl show`. Mark every line where the speaker points at something on screen: "look at this", "this function", "click here", a file name, a number.
2. For each, look at the frame: `vedit frame <master-time> --source screen`. For small text, add `--full` to read the original resolution.
3. Work out the rect `[x, y, w, h]` in 0..1 of the screen source frame. The zoom keeps the frame's aspect ratio, so the larger of w and h sets the zoom and the rect's centre sets the position.

## EDL entries

All times are master-clock seconds. All rects are fractions of the source frame, before layout.

```json
"zooms": [
  {"id": "z001", "start": 42.1, "end": 49.8, "rect": [0.52, 0.18, 0.40, 0.40], "ramp": 0.4, "target": "screen"}
],
"highlights": [
  {"id": "h001", "start": 44.0, "end": 47.5, "rect": [0.61, 0.30, 0.18, 0.05], "style": "box", "target": "screen"}
]
```

- **Zooms** ease in and out over `ramp` seconds (0.4 default). Zooms on the same target must not overlap. A zoom can span cuts. It stays zoomed across the join.
- **Highlights** draw a box in the brand accent colour. `"style": "spotlight"` also dims everything outside the rect. Highlights live in source space, so they follow a zoom.
- **Punch-in on the face cam**: a zoom with `"target": "cam"` and a rect around the face, for emphasis.

## Layouts

Set `layout` per segment, or leave it null to use `layout.default`.

| Layout | Shows |
|---|---|
| `pip` | Screen full frame, face cam in a corner (size, corner, radius in `layout.pip`) |
| `screen` | Screen only |
| `cam` | Face cam full frame. Use for intros, outros, opinions, anything with no screen content |
| `stack` | 9:16 only: screen on top, face below (`layout.stack.split`) |

Switch to `cam` when the screen shows nothing useful for more than a few seconds. Switch back to `pip` when the speaker refers to the screen again.

## Check

```bash
vedit edl check
vedit preview
vedit timeline <out-start> <out-end> --output     # the rendered result
```

Read the timeline PNG for every zoom. The zoomed region should be centred on what the speaker is talking about and the text should be readable at 720p.

## Rules of thumb

- Zoom in a beat before the speaker names the thing, not after.
- Hold a zoom while it's being discussed. Popping in and out every two seconds is tiring.
- Don't zoom so far the text looks blurry. At 4K, 0.35 of the frame width is about the limit.
- Never cover the face cam with a highlight. The pip sits on top of the screen layer, so keep highlights out of its corner.

## Done means

Every on-screen reference is readable at 720p, and the preview shows no zoom that lands on the wrong place.
