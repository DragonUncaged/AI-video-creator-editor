# Explainer page template

This is an animated 9:16 explainer in the style of `taste/motion.md`. It has:
- one isometric 3D stage that stays for the whole video
- step tabs
- a headline per step that comes in word by word
- a fact card per step, whose values type out
- a recap checklist
- word-by-word captions

`vedit` records it frame by frame in headless Chrome, so motion is smooth and lands on the narrator's words.

```bash
vedit html --init        # copies this folder to the video's assets/film/ and points script.json at it
vedit storyboard         # stills of every scene, after a draft voice and a build
vedit preview            # the whole video
```

Open `index.html` through any local web server to watch the page play in real time, for example with `python3 -m http.server`. There's no narration there, so it uses the fallback `starts`.

## Files

| File | Change it? | What it does |
|---|---|---|
| `scene.js` | Yes, for every video | The words, cue phrases, camera framings and 3D objects |
| `engine.js` | No | Timing, the page chrome, captions, the 3D stage, labels and the camera |
| `style.css` | Rarely | Layout and the default theme. Set colours per video in script.json instead |
| `index.html` | No | The page's elements |
| `vendor/` | No | three.js 0.187 (MIT, see `THREE_LICENSE`) |

## scene.js

```js
import { explainer, clamp, prog, outCubic, outBack, inOut, lerp, span } from './engine.js';

explainer({
  chip: 'HTTPS',                          // the topic chip, top left
  topic: 'How your password stays private',
  note: 'Illustration · simplified',      // the honesty line under the stage
  duration: 15, starts: [0, 5, 10],       // used only when the page is opened without vedit

  steps: [                                // one per scene in script.json: same ids, same order
    { id: 'send', tab: 'SEND', label: 'STEP 1 · YOU LOG IN', accent: 'var(--cyan)',
      head: ['Your', 'password', '*travels'],      // *word takes the accent colour
      sub: 'From your laptop to the server',
      card: { p: 'One plain sentence.', rows: [['Key', 'value'], ['Encrypted', 'no', 'bad']] } },
  ],

  cues: (cue) => ({ t_send: cue(0, 'password', 1.0) }),   // when step 0's narration says "password"

  recap: { items: ['Point one', 'Point two'],
           at: (C, T, DUR) => DUR - 2.4,                  // the last card makes way for it
           ticks: (C, T, DUR) => [DUR - 2.0, DUR - 1.4] },

  frames: [{ target: [0, 1, 0], zoom: 1.2 }],             // one camera framing per step

  build({ THREE, scene, C, T, DUR, mat, glowMat, glow, beam, v3, props, label }) {
    // make the objects once, then return a function that sets them for time t
    const lock = props.lock(0xe9e3d2, 0x3ee08f);
    scene.add(lock.g);
    label({ title: 'Server', sub: 'example.com', color: 'var(--green)',
            at: (t) => v3(0, 3.3, 0), show: (t) => span(t, C.t_send, DUR + 1) });
    return (t) => { lock.g.rotation.y = 0.3 * Math.sin(t); };
  },
});
```

- **Time.** Everything is a function of `t`, in seconds on the video's clock. Never read the wall clock, `Date.now()` or `Math.random()`. A frame must look the same every time it's rendered.
- **`cue(step, phrase, fallback)`** returns the time the narration says the phrase in that step. When the voice doesn't say it, it returns `fallback` seconds into the step. Moving things on these cues keeps them in sync with any voice, the free draft one or ElevenLabs.
- **`T[i]`** is when step `i` starts, `DUR` is the length, and `C` holds your cues.
- **Helpers:**
  - `span(t, a, b)` fades from 0 to 1 at `a` and back to 0 at `b`. Use it for anything that comes and goes.
  - `prog(t, a, d)` goes from 0 to 1 over `d` seconds starting at `a`.
  - `outCubic`, `outBack` and `inOut` are easings.
- **Labels** are cards pinned to a 3D point. `badge: true` makes a one-line status pill, such as "ENCRYPTED ✓". Have a label leave before the camera moves to the next step (end its `span` about 0.35 s before `T[next]`), so it never slides off the frame edge.
- **Props** are ready-made low-poly objects: `props.lock`, `props.chip`, `props.laptop`, `props.server` and `props.block`. A block is a plain box with a glowing cap. Use blocks for organisations, never logos.
- **The stage** is round, with radius 5 by default (`floor: { radius }`). Keep objects within about 4.3 of the centre, and labels inside the frame at every step's framing.

## Theme

Every colour and font is a CSS variable. Override any of them per video in script.json, so the page itself never changes:

```json
"html": {"page": "assets/film/index.html", "captions": "page",
         "theme": {"bg-top": "#06140f", "blue": "#3ee0a0", "floor": "#0d2a20"}}
```

| Variable | Default | Used for |
|---|---|---|
| `bg-top`, `bg-mid`, `bg-bottom` | `#040919`, `#07112c`, `#0a1434` | The background gradient |
| `glow-stage`, `glow-floor` | soft blue, soft violet | Light behind the stage and at the bottom |
| `text`, `muted` | `#eef3ff`, `#8d9ac2` | Body text, secondary text |
| `blue` | `#3d8bff` | The topic chip, default labels |
| `cyan` | `#62d6ff` | The active step, step labels |
| `violet` | `#9b6bff` | An accent |
| `red` | `#ff4d5e` | Danger, broken, "bad" rows |
| `green` | `#3ee08f` | Safe, verified, "ok" rows, ticks |
| `yellow` | `#ffd23f` | The spoken caption word, "warn" rows |
| `sans`, `mono` | Avenir Next, SF Mono | Headlines and body, data and labels |
| `floor`, `floor-edge` | `#0e1a40`, `#3d8bff` | The 3D platform and its rim |
| `grid`, `grid-minor` | `#2a4a9a`, `#1a2f66` | Lines on the platform |
| `light-sky`, `light-ground`, `light-rim` | `#9cc0ff`, `#0a1230`, `#8b6bff` | The 3D lighting |

Fonts must be installed on the machine that renders. Each accent keeps one meaning for the whole video.
