---
name: graphics
description: Make and place on-screen graphics, such as title cards, lower thirds, labelled diagrams, animated explainers and 3D concept animations. Use when a section of the video explains an idea that a picture would make clearer, when the brief asks for graphics, or when the user comments that a moment needs a visual.
---

# Graphics

Graphics are taste work, made fresh for each video. The look has to stay consistent across videos, so every graphic follows `taste/brand.md` unless the user overrides it for this one.

## 1. Plan the slots

Read `vedit edl show` and pick the moments that need a visual. For each slot, write one line in `notes.md`: master start and end, what the graphic shows, and full-frame or partial.

Good slots:
- The speaker explains how something works (a pipeline, an architecture, an algorithm).
- A number or comparison the viewer should remember.
- The opening title and section titles, if `taste/style.md` asks for them.

Don't put a graphic over a moment where the face or the screen is the point.

## 2. Build each graphic in parallel

Spawn one sub-agent per graphic, all in the same message, so the total time is the slowest one. Give each sub-agent:

- the slot's duration in seconds and the output size (`output.width` x `output.height` from edl.json)
- the transcript lines it plays under (`vedit text --from <a> --to <b>`)
- `taste/brand.md` (colours, fonts, motion timing, diagram style)
- the folder to work in: `videos/<slug>/work/graphics/<slot-id>/`
- the file to produce: `work/graphics/<slot-id>/out.mov` (ProRes 4444 with alpha) or `out.png` for a still

Pick a tool per graphic:

| Tool | Good for | Render with alpha |
|---|---|---|
| Pillow (Python) | Still title cards, lower thirds, labels | Write an RGBA PNG at output size |
| An HTML page, recorded by `vedit html` | A whole animated explainer: one three.js or SVG stage, step chrome, labels, captions (see `taste/motion.md`) | An overlay with `"html": "<page>"` renders on its own at each quality. Opaque, so use it full-frame |
| HyperFrames (`npx --yes hyperframes`) | HTML/CSS animations, captions, cursor effects | Follow its docs and skills for MP4 or alpha output. Needs Node 22+ |
| Remotion | React motion graphics, data, 3D with three.js | `npx remotion render <entry> <comp> out.mov --codec=prores --prores-profile=4444 --pixel-format=yuva444p10le --image-format=png` |
| Manim | Maths, equations, step-by-step diagrams | `manim -qk -t --format=mov scene.py SceneName` |

Install Node tools inside the slot folder, never at the repo root.

## 3. Place them

Add each to `overlays` in `edl.json`. Times are master-clock seconds. `rect` is a fraction of the output frame. `h: 0` keeps the file's aspect ratio.

```json
"overlays": [
  {"id": "o001", "start": 88.0, "end": 96.5, "file": "work/graphics/o001/out.mov", "rect": [0, 0, 1, 1], "fade": 0.2},
  {"id": "o002", "start": 12.0, "end": 16.0, "file": "work/graphics/o002/out.png", "rect": [0.05, 0.72, 0.4, 0], "fade": 0.15}
]
```

- `clip_start` skips into the clip if the animation should start partway.
- An overlay that spans a cut continues where it left off on the other side.
- Overlays draw above the screen and face cam and below captions.

## 4. Check

```bash
vedit edl check
vedit preview
vedit timeline <out-start> <out-end> --output --frames 10
```

Look at the first, middle and last frames of each graphic. Check that text is readable at 720p, nothing covers the face cam by accident, colours match the brand, and the animation is in sync with what's being said.

## Rules

- Every graphic gets its own folder with its source, render and a `reasoning.md` of why it looks the way it does. That makes the next revision fast.
- Use the brand accent sparingly: one highlighted element per graphic.
- Keep 3D diagrams simple: few objects, slow camera, labels that face the camera.
- If a graphic fails to render after two tries, tell the user and leave the slot empty rather than shipping something broken.
