# Motion: how explainers look and move

Learned from two tech explainer Shorts the user picked as references: "How SSH Works in 80 Seconds" (ByteBaithak) and "What Is SSH?" (Tech Made Simple). Both are web pages recorded as video. These are defaults for any explainer, Short or long. Overrides go in the video's notes.md.

## One stage, not slides

- **Build the video as one animated HTML page.** Start from `templates/explainer/` (`vedit html --init`). It already does everything in this file, so a new video only writes its own `scene.js`. `vedit html` records the page frame by frame. Use still images with crossfades only when there's no time for a page.
- **Keep one stage for the whole video.** The diagram stays on screen, and each step changes what's lit, what moves and what's labelled. The whole frame should never swap at once.
- **Transitions are moves, not cuts.**
  - The camera eases to the next framing.
  - Objects slide or scale into place.
  - The old headline rises and fades while the new one comes in word by word.
  - Nothing dips to black between steps.

## Layout for 9:16 (1080x1920 CSS px)

Fixed for the whole video, top to bottom:

| Zone | Height | Holds |
|---|---|---|
| Chrome | 0 to 9% | topic chip and title, one tab per step with a progress bar. No "STEP 02 / 05" counter: the user found it noise (review, 2026-12-05) |
| Headline | 9 to 23% | step label, headline with one key word in an accent colour, a one-line subtitle |
| Stage | 23 to 60% | the 3D scene or diagram, with label cards attached to objects |
| Card | 60 to 72% | one plain sentence plus two or three mono key/value rows with real values |
| Captions | 74 to 80% | word-by-word pill |
| Bottom 18% | | covered by YouTube's own buttons, so nothing important goes here |

## The stage

- **Isometric 3D:** an orthographic camera tilted about 30 degrees, low-poly objects, soft light and shadows. Objects are concrete things: a laptop, server, lock, chip or globe.
- **Label cards** float next to objects: a name, plus a mono sub-label such as "port 22" or "ML-KEM".
- **Data moves along lines:** glowing packets, beams. State shows as a badge on the object: red "KEY MISMATCH ×", green "Known host ✓".
- **The camera always drifts a few degrees,** and eases to a new framing for each step over about one second.

## Motion rules

- **Easing.** Entrances ease out (cubic or expo) and moves ease in and out. Only travelling packets move linearly.
- **Stagger.** Related items come in 60 to 120 ms apart. Labels pop in with a slight overshoot, scaling from 0.92 to 1.
- **Something changes every one to two seconds.** Time each change to the word that names it, using `window.VEDIT.words`.
- **Data types out.** Terminal output, hashes and numbers type or count up.

## Look

The look is the video's theme. The user names it in the brief (a palette, a mood, reference videos). Set it in script.json's `html.theme` (the variables are listed in `templates/explainer/README.md`) and record it in notes.md. Without one, use these defaults:

- **Background:** dark, with a faint grid.
- **Accent colours** keep one meaning each: red for danger, green for safe or verified, cyan or yellow for whatever is active. The brand accent marks the current step.
- **Type:**
  - headlines in a bold geometric sans or an editorial serif, sentence case, one key word coloured
  - mono for data, labels and step counters
- **Cards:** dark fill, 1 px light border, 12 to 16 px corner radius, soft shadow.
- **Honesty labels** in small type: "illustration", "real output", "made-up name", "theoretical".

## Captions

- **A pill of two to four words,** with the word being spoken highlighted.
- **The page draws the captions** so they match its fonts, and vedit's own captions are switched off: `"html": {"page": ..., "captions": "page"}` in script.json.

## Ending

- **A recap checklist** of the main points, ticking off one by one.
