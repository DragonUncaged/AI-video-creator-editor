# Brand

Every graphic, caption and highlight follows this file, so videos look like they come from the same channel. The values below are placeholders. Replace them with your own.

A video can override any of this. The agent notes the override in that video's notes.md.

## Colours

Change these to your brand.

| Role | Value | Used for |
|---|---|---|
| Accent | `#FFD400` | Highlights, the active caption word, one key element per graphic |
| Background | `#0E0F12` | Full-frame graphics, title cards |
| Surface | `#1A1C22` | Boxes and panels inside graphics |
| Text | `#F4F4F5` | Body text in graphics |
| Muted text | `#9BA1AC` | Labels, secondary text |
| Positive | `#3DDC97` | "Works", "after", success states |
| Negative | `#FF5C5C` | "Breaks", "before", error states |

The accent also goes in `edl.json` as `style.accent` (the agent sets it at `vedit init` time from this file).
Generated videos draw their graphics from the same block: `style.background`, `style.foreground`,
`style.muted`, `style.panel`, `style.font` (headings) and `style.body_font`. A `.ttc` font takes a face
after a colon, like `Avenir Next:Demi Bold`. Unset keys fall back to the values in this table.

## Fonts

Change these to fonts installed on your Mac.

- Headings and captions: CentraNo2 Bold (`style.font` in edl.json takes a file path or a name fragment like `CentraNo2-Bold`)
- Body text in graphics: CentraNo2 Book
- Code: Menlo or JetBrains Mono

## Motion

- Ease in and out, never linear. Cubic ease, about 0.4 s for zooms and 0.25 to 0.4 s for elements entering.
- Elements enter from slightly below (20 to 40 px) with a fade. They leave with a fade only.
- One thing moves at a time. Stagger groups by 80 to 120 ms.
- Overlays fade over 0.15 to 0.2 s.

## Diagrams and 3D

- Flat shapes with rounded corners (about 12 px at 1080p), thin strokes, no gradients or drop shadows.
- Boxes on the surface colour, arrows in muted text, the one thing being explained in the accent.
- Label everything. A diagram with no labels doesn't explain anything.
- 3D: few objects, an isometric or slow orbiting camera, soft single-light shading, labels that face the camera.
- Leave the bottom-right corner clear on `pip` sections, where the face cam sits.

## Title cards and lower thirds

- Title card: background colour, heading font, the title left-aligned at about 10% from the left, accent underline.
- Lower third: surface panel, heading in text colour, one line of muted text, bottom left, on screen for 3 to 4 s.
