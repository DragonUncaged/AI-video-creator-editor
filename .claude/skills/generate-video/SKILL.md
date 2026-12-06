---
name: generate-video
description: Make a whole video from a topic, with no recorded footage. The agent researches the topic, writes the script, shows storyboard stills for corrections, builds an animated explainer (or other visuals) with a free draft voice, and only at the end voices it with ElevenLabs, spending as few credits as possible. Use when the user gives a topic, notes or a draft transcript and asks for a video, explainer or Short made from it.
---

# Generate a video from a topic

The result is an ordinary `edl.json`, so preview, review, render, verify, chapters and upload work exactly as they do for recorded footage. `script.json` in the video folder is the source of truth for a generated video, and `vedit build` writes the EDL from it. Edit the script, never the generated EDL entries.

Read `taste/script.md` before writing the script, `taste/motion.md` before building the animated page, and `taste/shorts.md` for 9:16.

## The flow

The flow has seven stops. The user signs off at each stop before the next one starts, and nothing is paid for before stop 5.

| Stop | You make | The user | Costs |
|---|---|---|---|
| 0. Topic | The brief, then research with sources | Gives the topic, theme and must-haves | Nothing |
| 1. Script | `script.json`, shown with `vedit script --text` | Approves or corrects the words | Nothing |
| 2. Storyboard | The animated page, timed by a free draft voice, and `out/storyboard.png` | Looks at the stills | Nothing |
| 3. Corrections | Fixes to the words and the look, with a new storyboard | Signs off on the storyboard | Nothing |
| 4. Video | The full preview with the draft voice, in the review player, and the cover (`out/cover-sheet.png`) | Leaves notes on frames, approves the cover | Nothing |
| 5. Voice | The ElevenLabs narration, generated once | Says yes to the cost shown | ElevenLabs credits |
| 6. Done | 4K render, the cover again on the final timing, verify, notes | Publishes, or asks for a private upload | Nothing |

Tell the user which stop you're at, and what you need from them to move on.

## Money and privacy

Paid steps never run without the user's yes in this session. Every one is a dry run without `--yes`.

| Step | Sends | Costs |
|---|---|---|
| `vedit voice --yes` with ElevenLabs | The narration text to ElevenLabs | 1 credit per character on multilingual v2. Flash v2.5 costs half |
| `vedit sound --yes` | Effect and music prompts to ElevenLabs | Effects about 40 credits a second. Music about 900 a minute, paid plans only |
| `vedit clips --yes` | Each AI prompt to fal.ai | Veo 3.1 Fast: $0.10 a second at 1080p (fal list price, Dec 2026) |

Show the dry run in this block and wait for an explicit yes:

```
SPEND REQUEST
─────────────────────────────────
Service : ElevenLabs TTS
What    : 5 scenes, 383 characters (eleven_multilingual_v2)
Cost    : ~383 credits. Balance 9516 left, 9133 after
Sends   : the narration text
─────────────────────────────────
Reply "yes" to spend this.
```

The approval covers the amount shown. If the script changes afterwards, show the new dry run and ask again. Keep personal data, secrets and unreleased product details out of the narration and prompts unless the user says otherwise.

### Spend as few ElevenLabs credits as possible

The user has few credits, so every rule here exists to make each credit count:

1. **Voice last.** Until stop 5, use the free draft voice: `--provider say` on macOS, `--provider silent` anywhere else. The silent voice is timing only.
2. **Lock the words first.** Every changed character after stop 5 is paid for again. Get the wording approved at stops 1 to 4, while changes are free.
3. **One take per scene, never twice.** Voice is cached per scene by its text and settings. After a fix, only the changed scenes are voiced again, and the dry run lists which.
4. **Check the balance.** The dry run prints the account's credits left. `--yes` refuses to start a run the balance can't finish, so it never stops halfway.
5. **Offer Flash when it's tight.** `"model": "eleven_flash_v2_5"` costs half and sounds slightly flatter. Let the user choose.
6. **Pick the voice without generating.** The user can listen to voices for free on elevenlabs.io. `vedit voices` lists the account's voices for free. Don't make test clips to compare voices.
7. **Free effects first.** Local effects (`whoosh`, `riser`, `impact`, `tick`, `chime`) are synthesized on this machine for free. Ask for ElevenLabs effects only when the user wants a sound those can't make.
8. **Music from a file.** The free plan can't make music. Use the user's track (licensed or royalty-free) in `assets/`.

## Stop 0: topic and research

Get these, asking only for what the user didn't give:

- **Topic and angle.** What the viewer should know at the end.
- **Audience.**
- **Format.** Short (9:16) or long (16:9), and the length, such as "exactly 30 seconds".
- **Theme.** The look: palette or mood ("dark navy with red for danger"), and any reference videos. Default: `taste/motion.md`.
- **Must-haves.** Headlines, lines, facts or names that have to appear, and anything to avoid (logos, fake headlines, claims that something is broken).
- **Voice.** An ElevenLabs voice id, or "pick one".

```bash
vedit init "post quantum warning" --generated --format short
```

Research the topic with web search, using the [fact-check](../fact-check/SKILL.md) skill's source rules: primary sources, dated, and current as of today. Write the brief, the sources and their dates into `notes.md`. When the facts are still developing, say so in the script ("says", "in theory") and in notes.md.

## Stop 1: script

Write `script.json` (format below). Follow `taste/script.md`: spoken sentences, one idea per scene, the hook first. For an animated explainer, scenes need only `id` and `say`. The page draws the pictures.

```bash
vedit script --text --provider say    # the narration scene by scene, the length, any problems
```

Show the user the narration and the length. Wait for approval or corrections. Changing words now is free.

## Stop 2: storyboard

Build the animated page and time it with the free voice:

```bash
vedit html --init                  # copies templates/explainer/ to assets/film/ and points script.json at it
# rewrite assets/film/scene.js: one step per scene (same ids, same order), the cue words, the
# camera framings and the 3D objects. templates/explainer/README.md explains every field.
vedit voice --provider say         # free; --provider silent off macOS
vedit build --provider say
vedit storyboard                   # out/storyboard.png: 2 stills per scene beside its narration
```

Read `out/storyboard.png` yourself first. Check that:
- text fits
- nothing is cut off at the frame edge
- labels sit next to their objects
- the theme's colours mean what they should

Fix what's wrong and re-run `vedit storyboard`, three passes at most. Then give the user the sheet's path. On macOS, `open out/storyboard.png` shows it.

Not every video suits the page. For one built from the user's clips and screenshots, or with AI B-roll, use the per-scene `visual` types below instead. The storyboard then takes its stills from `vedit preview`.

## Stop 3: corrections

| The user says | Change |
|---|---|
| A word, a line, the order of scenes | `say` and scene order in script.json, then `vedit voice --provider say` and `vedit build --provider say` (free) |
| A headline, a card, a label | `steps` and `label(...)` in scene.js |
| Something appears too early or late | That moment's `cue` phrase in scene.js |
| A colour, the mood, the fonts | `html.theme` in script.json (see Theme) |
| An object, a camera angle | The 3D objects or `frames` in scene.js |

Re-run `vedit storyboard` after each round. Log each round in notes.md. Go to stop 4 only when the user is happy with the stills.

## Stop 4: video

```bash
vedit preview
vedit verify --sheets              # look at every sheet, fix, at most three passes
vedit review                       # in the background
vedit comments wait                # in the background: wakes you when notes arrive
```

The preview still has the draft voice. Fix each note, `vedit preview`, then reply with `vedit comments resolve <id> --status fixed --reply "..."`. Go to stop 5 only when the user approves the video.

### The cover

At stop 4, make the cover and thumbnail too, while the look is fresh and nothing is spent. Follow [taste/thumbnails.md](../../../taste/thumbnails.md).

```bash
vedit cover        # writes a starter cover.json the first time
```

Set `title` in `cover.json` (3 to 6 words, one `*accent` word, a promise the video keeps) and `at` (a scene id, so it survives the re-timing at stop 5). Look at `out/cover-sheet.png` before showing it: the title must be readable in the smallest sizes and inside the dashed grid band. Show the user the sheet with the draft video.

## Stop 5: ElevenLabs voice, last

Set `"voice": {"provider": "elevenlabs", "voice_id": "..."}` in script.json, then:

```bash
vedit voice                        # dry run: characters, credits, balance before and after
# show the SPEND REQUEST block and wait for the yes
vedit voice --yes
vedit build                        # real word times. The page re-times itself to the real voice
vedit preview && vedit verify --sheets
vedit storyboard                   # a last look: the real voice moves every cue a little
```

If the user asked for paid effects or music, run `vedit sound` (dry run, ask, then `--yes`) here, never earlier.

## Stop 6: done

```bash
vedit render                       # 4K, low priority, in the background
vedit cover                        # again: the ElevenLabs voice re-timed the page
vedit verify --final
```

For long-form videos, write [chapters](../chapters/SKILL.md) next. Then update notes.md:
- what was asked
- the stops and corrections
- credits spent, from the dry runs and the balance

Tell the user where `out/final.mp4` is. Upload only when asked, through [upload-draft](../upload-draft/SKILL.md).

## Theme

The page's colours and fonts are CSS variables. Set them per video in script.json, without touching the page:

```json
"html": {"page": "assets/film/index.html", "captions": "page",
         "theme": {"bg-top": "#06140f", "bg-mid": "#0a2018", "blue": "#3ee0a0", "floor": "#0d2a20", "sans": "Inter, sans-serif"}}
```

`templates/explainer/README.md` lists every variable. Accent colours keep one meaning across the whole video: red for danger, green for safe or verified, cyan or yellow for whatever is active. A theme the user asks for is recorded in notes.md, so the next video can reuse it.

## Sound

```json
"music": {"file": "assets/track.mp3", "level_db": -14, "duck_db": 9, "fade_out": 1.5},
"sfx": [
  {"local": "whoosh", "scene": "claim", "offset": -0.4, "gain_db": -12},
  {"local": "chime", "scene": "plan", "cue": "starts now", "gain_db": -10},
  {"id": "crack", "prompt": "glass cracking with digital distortion", "duration": 1.2, "scene": "intro", "cue": "crack", "gain_db": -10}
]
```

- **Music.** `"file"` is the user's track, in `assets/`. `"prompt"` asks ElevenLabs to make it, on paid plans only. `level_db` sets the music against the narration, and `duck_db` drops it further while the narrator talks.
- **Effects.** Each lands at `at` (seconds), or at its `scene`'s cut, or on its `cue` word, then moves by `offset`.
  - `local` effects are free and made at build time.
  - `prompt` effects are made by `vedit sound --yes` and kept in `gen/sfx/`. Effects with the same prompt and duration are made once.
- **Licensing.** Output from a free ElevenLabs plan is for non-commercial use. Tell the user before they publish a monetized video with it.

## script.json

```json
{
  "topic": "What MCP is, in two minutes",
  "voice": {"provider": "elevenlabs", "voice_id": "JBFqnCBsd6RMkjVDRZzb", "model": "eleven_multilingual_v2",
            "stability": 0.5, "similarity": 0.75, "style": 0.0, "speed": 1.0},
  "html": {"page": "assets/film/index.html", "captions": "page", "theme": {}},
  "duration": 30,
  "pause": 0.3,
  "lead_in": 0.2,
  "scenes": [
    {"id": "hook", "say": "Your AI assistant can't see your files. Here's the fix."},
    {"id": "parts", "say": "There are three parts. A host, a client, and a server that exposes tools."}
  ]
}
```

- **Script fields:**
  - `voice`
  - `html`: the animated page, which replaces per-scene visuals. `captions: "page"` turns vedit's own captions off.
  - `duration`: the exact length in seconds.
  - `pause` and `lead_in`: seconds of silence.
  - `music`, `sfx`
  - `ai`: the AI-clip model.
- **Scene fields:**
  - `id`: lowercase letters, digits, `-` and `_`. It becomes the segment id and the page's step id.
  - `say`: the narration.
  - `visual`: without a page.
  - `pause`: silence after the scene, in seconds.
  - `at`: a fixed cut, in seconds.

For a brief with exact timings ("exactly 30 seconds", "scene 2 from 0:05 to 0:11"), set the script's `duration` and each scene's `at`. The voice starts `lead` seconds after the cut (default 0.3). `vedit build` stops with an error when a scene's narration runs past the next cut or past `duration`. Fix it by cutting words, raising `speed`, or moving `at`. Time the draft with a voice about as fast as the final one: `say` at rate 165 is close to ElevenLabs at speed 1.0.

### Visuals without a page

Every visual can take `cue`, a phrase from the narration where it comes on screen. The first visual starts with the scene.

| type | Fields | Notes |
|---|---|---|
| `title` | `title`, `subtitle`, `kicker` | Opening and section cards |
| `bullets` | `heading`, `kicker`, `items` | Items build one by one. An item is a string or `{"text", "cue"}`. Three to five items |
| `flow` | `heading`, `steps` | Boxes and arrows, steps light up in turn. Two to six steps (vertical on Shorts) |
| `code` | `heading`, `code`, `language`, `filename`, `highlight` (line numbers), `reveal` (`lines` or `all`), `reveal_steps`, `cues` | Lines type in. Keep it under 15 lines |
| `quote` | `text`, `by` | |
| `stat` | `value`, `label`, `context` | One number, large |
| `media` | `file`, `fit` (`cover` or `contain`), `clip_start`, `on_end` (`hold`, `loop`, `cut`), `motion` (`push` or none) | The user's clips, screenshots, photos, demos. Stills get a slow push-in by default. A landscape file in a Short is letterboxed by default |
| `ai` | `prompt`, `negative_prompt`, `seed`, `duration` (`auto` or seconds), `model`, `params` | Shows a placeholder until `vedit clips --yes` makes it. Costs money: dry run and a yes first |

- **Demos.** Record them with the [record-demo](../record-demo/SKILL.md) skill. Copy the keeper into `assets/` and use it as `media`.
- **Secrets.** Run `vedit ocr-scan --assets` whenever `assets/` gains or changes a file, check each hit, then `vedit redact add --assets <ids>`. Blurs follow the file into every scene that uses it.
- **Timing.** `vedit build` prints how each shot was timed: `cue`, `auto` (matched a content word) or `spread` (no match). Check every `spread`.

## Pitfalls

- Don't hand-edit generated entries in `edl.json` (`"gen": true`). `vedit build` replaces them.
- **scene.js steps and script.json scenes must match** one to one, with the same ids in the same order. The page refuses to render when the counts differ.
- **Numbers and abbreviations.** Write them the way they should be spoken in `say` ("twenty thirty-five", "M C P"), and the way they should look on screen in scene.js ("2035", "MCP").
- **A cue phrase that the voice doesn't say** falls back to a fixed time into the step. Check cue moments on the storyboard.
- **`say` and `silent` are draft voices.** Never hand over a final render made with them unless the user asked for that.
