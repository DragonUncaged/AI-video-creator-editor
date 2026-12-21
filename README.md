# AI video editor

A coding agent makes your YouTube videos and Shorts, and you stay in charge of every step. It works two ways:

- **From a topic.** You give the agent a topic and the theme you want. It researches the topic, writes the script, and shows you storyboard stills to correct. Then it builds a 3D animated explainer with a free draft voice, and adds the ElevenLabs voice last, so you spend as few credits as possible. See [Make a video from a topic](#make-a-video-from-a-topic).
- **From your footage.** You record. The agent cuts it, adds zooms, blurs and graphics, and renders it. See [Edit a recorded video](#edit-a-recorded-video).

Either way you review the draft in a browser player. Click the frame that's wrong, draw a box around the problem and type or dictate a note. The agent gets the frame, the exact time and the box, fixes it, and replies. It works like code review, except the diff is a video. The agent never publishes. A person does that.

It runs on Claude Code, OpenAI Codex, Gemini CLI or any agent that can run shell commands. See [Works with any coding agent](#works-with-any-coding-agent).

This project rebuilds the workflow described in [this video on editing YouTube videos with Claude Code](https://youtu.be/hMP5RsBDrHQ), then goes further. [How it maps to the video](#how-it-maps-to-the-video) lists where each idea from the video lives in this repo.

## Quick start

```sh
git clone https://github.com/DragonUncaged/AI-video-creator-editor.git && cd AI-video-creator-editor
python3 -m venv .venv                      # Python 3.11 or newer
.venv/bin/pip install -e "cli[all]"        # Mac-only extras are skipped on other systems
.venv/bin/playwright install chromium      # only if Google Chrome isn't installed: animated pages render in it
cp .env.example .env                       # add keys only for the services you use, e.g. ELEVENLABS_API_KEY
.venv/bin/vedit doctor                     # shows what is installed and what is missing
```

Then open your coding agent in this folder and tell it what you want. The next section has prompts to copy. The agent reads `AGENTS.md` (Claude Code reads it through `CLAUDE.md`) and follows the skill for the job.

## What to say to the agent

You don't need to know any commands. The agent runs them. A good first message covers the topic, the format, the theme and what must be in the video. Copy this and fill it in:

```text
Make a video from a topic.


Topic: <what the video explains, and the angle>
Audience: <who it is for, what they already know>
Format: <Short 9:16 or long 16:9>, <length, e.g. "exactly 30 seconds">
Theme: <the look: colours, mood, reference videos. Or "default">
Must include: <headlines, lines, facts or names that have to appear>
Avoid: <anything off limits, e.g. logos, fake headlines, saying it's broken>
Voice: <an ElevenLabs voice name or id, or "pick one">
Sources: <links you trust, or "research it">

Research it, write the script and show me storyboard images before making the video.
Use the free draft voice until I approve the video. ElevenLabs goes last, and I have few credits.
```

An example:

```text
Make a video from a topic.

Topic: an AI model found a theoretical attack on post-quantum encryption. Explain what that means
without scaring people.
Audience: tech-curious viewers, no maths.
Format: Short 9:16, exactly 30 seconds, 4K.
Theme: dark navy, blue and violet, red only for danger. Isometric 3D like the "How SSH works" Shorts.
Must include these headlines: THE ENCRYPTION WARNING / AI + QUANTUM COMPUTING /
THE MATHEMATICS IS EVOLVING / POST-QUANTUM SECURITY / THE FUTURE OF ENCRYPTION IS HERE
Avoid: logos, fake news headlines, saying encryption is broken.
Voice: Daniel.
Sources: research it.
```

Then answer the agent at each stop:

| When the agent shows you              | You can say                                                                                           |
| ------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| The script                            | "Approved", or "Scene 2 is too long, cut the second sentence"                                         |
| The storyboard                        | "Make the lock bigger in scene 1", "Use green for the shield", "The headline in scene 3 should say X" |
| The draft video, in the review player | Notes on frames in the player, or "Approved, make the voice"                                          |
| The ElevenLabs cost (a spend request) | "Yes, proceed", or "Use the Flash model to halve it"                                                  |
| The final video                       | "Upload it as a private draft" (only if you want that)                                                |

To edit footage instead:

```text
Edit the video in ~/Movies/raw/episode-12 into a long-form YouTube video. Cut it tight, zoom into
the code when I talk about it, blur anything secret, and open the review player when it's ready.
```

To turn part of a finished video into a Short:

```text
Make a Short from 1:15 to 1:52 of the episode-12 video. Tighten it for a Short and open the review player.
```

The agent runs `vedit short`, which reuses the long video's footage and transcript, so nothing is ingested or transcribed again. See [taste/shorts.md](taste/shorts.md#from-a-long-video).

## Make a video from a topic

The [generate-video](.claude/skills/generate-video/SKILL.md) skill runs it. The agent stops for you at each step, and nothing costs money until step 5.

| Step               | The agent makes                                                                                                       | You                                  | Costs              |
| ------------------ | --------------------------------------------------------------------------------------------------------------------- | ------------------------------------ | ------------------ |
| **0. Topic**       | Researches the topic and writes the brief and sources into `notes.md`                                                 | Give the topic and theme             | Free               |
| **1. Script**      | `script.json`: the narration, scene by scene                                                                          | Approve or correct the words         | Free               |
| **2. Storyboard**  | The animated page, timed by a free draft voice, and `out/storyboard.png` (stills of every scene beside its narration) | Look at the stills                   | Free               |
| **3. Corrections** | Your changes to the words or the look, with a new storyboard each round                                               | Say when it's right                  | Free               |
| **4. Video**       | The full video with the draft voice in the review player, plus the cover and thumbnail                                | Leave notes on frames, then approve  | Free               |
| **5. Voice**       | The ElevenLabs narration, generated once, after showing you the exact cost and your balance                           | Say yes to the cost                  | ElevenLabs credits |
| **6. Done**        | The 4K render, checked for length and loudness, the cover on the final timing, and the notes                          | Publish, or ask for a private upload | Free               |

![A storyboard: each scene's narration beside two stills from the animated page](docs/storyboard.png)

_The storyboard for the template's example video, "How HTTPS keeps your password private"._

### Spend fewer ElevenLabs credits

ElevenLabs bills about one credit per character of narration on multilingual v2, and the free plan has 10,000 a month. The flow is built to spend each credit once:

- **The voice comes last.** Steps 1 to 4 use a free draft voice: macOS `say`, or `silent` (timing only) on any system. Wording changes are free until step 5.
- **Each scene is voiced once.** Voice is cached per scene by its text and settings. A later fix re-voices only the scenes whose words changed, and the dry run lists which.
- **You see the cost first.** `vedit voice` without `--yes` prints the characters, the credits and your balance before and after. `--yes` refuses to start a run your balance can't finish, so nothing stops halfway.
- **Flash costs half.** Set `"model": "eleven_flash_v2_5"` in the script's `voice` when credits are tight. It sounds slightly flatter.
- **Pick the voice by ear for free.** Listen to voices on elevenlabs.io instead of generating samples. `vedit voices` lists your account's voices without spending.
- **Sound effects are local.** `whoosh`, `riser`, `impact`, `tick` and `chime` are synthesized on your machine. ElevenLabs effects (about 40 credits a second) are only used when you ask for a sound these can't make.
- **Music comes from a file.** The free plan can't make music, so put a licensed or royalty-free track in `assets/`.

A 30-second Short is about 300 to 400 characters, so about 300 to 400 credits on multilingual v2, or half that on Flash. Output from a free plan is for non-commercial use. Check ElevenLabs' terms before you monetize.

### The look (theme)

Every explainer starts from [`templates/explainer/`](templates/explainer/README.md), an animated page in the style of two tech Shorts the project was tuned on, "How SSH Works in 80 Seconds" and "What Is SSH?". [`taste/motion.md`](taste/motion.md) describes the style:

- **One 3D stage for the whole video.** It's an isometric, low-poly scene. Each step changes what's lit, what moves and what's labelled. There are no slides and no dips to black.
- **Smooth moves.** The camera eases to a new angle at each step and drifts slowly in between. Objects rise in and fade out before the camera moves. Every change lands on the word that names it.
- **The page around the stage:**
  - a topic chip, and tabs that fill as each step plays
  - a headline per step that comes in word by word, with one key word in colour
  - a fact card with real values that type out
  - a recap checklist that ticks off at the end
- **Captions,** two or three words at a time, with the spoken word in yellow.
- **Honest by default:**
  - an "Illustration · sources" line
  - plain blocks instead of company logos
  - no fake headlines

The theme is yours to set. Say it in the brief (colours, mood, reference videos) and the agent puts it in `script.json`. The page never changes:

```json
"html": {"page": "assets/film/index.html", "captions": "page",
         "theme": {"bg-top": "#06140f", "blue": "#3ee0a0", "red": "#ff5a4d", "floor": "#0d2a20", "sans": "Inter, sans-serif"}}
```

[The template's README](templates/explainer/README.md#theme) lists every colour and font you can set. Each accent keeps one meaning for the whole video: red for danger, green for safe, cyan or yellow for whatever is active.

### How the animation becomes video

The page is plain HTML, CSS and three.js. It draws every frame from the time `t` alone. `vedit` opens it in headless Chrome and steps through it one frame at a time, so the result is smooth and the same on every run. The page also gets the narration's word times, so motion lands on the words whichever voice is used. When the ElevenLabs voice replaces the draft, the whole page re-times itself. The same page renders the 720p preview and the 4K final, and only re-renders when the page, the theme or the timing changes.

For a video built from your own clips, screenshots, demos or AI B-roll (fal.ai, paid) instead of a page, the script picks a visual per scene. The [generate-video skill](.claude/skills/generate-video/SKILL.md#visuals-without-a-page) lists them.

## Edit a recorded video

The [edit-video](.claude/skills/edit-video/SKILL.md) skill runs it:

1. **Record.** Face cam in 1080p, or in 4K when the agent might blow it up to full screen. Screen recording in 4K, with the mic turned on so it can be synced. A separate mic.
2. **Ingest.** `vedit ingest` probes every file, links it into `raw/` (or copies it with `--copy`) and makes 720p proxies. Every later step works on the proxies until the final render.
3. **Transcribe.** Word-level timestamps, cached by file fingerprint so a source never gets transcribed twice. See [Transcription](#transcription).
4. **Sync.** `vedit sync` cross-correlates the audio of every source against the reference and writes the offsets into the EDL, with a confidence score.
5. **Rough cut.** `vedit rough` keeps speech and drops silences and standalone fillers. The agent then reads the cut as text (`vedit edl show`), removes retakes and false starts, and looks at frames where it is unsure.
6. **Audio.** `vedit audio` applies a high-pass filter, noise reduction and light compression to the voice. Loudness is normalized later, on the assembled cut.
7. **Polish.** Zooms into the part of the screen being discussed, highlights, graphics, and layout changes between picture-in-picture, screen only and full-screen face cam, following `taste/style.md` and `taste/brand.md`.
8. **Redact.** `vedit ocr-scan` runs OCR on screen-recording frames and flags anything that looks like an email, key, token or phone number. `vedit redact add` turns each hit into a blur. When unsure, the agent blurs and tells you.
9. **Fact-check.** A sub-agent lists claims that look wrong or misleading, with timestamps and sources.
10. **Self-check.** `vedit verify --sheets` checks length, loudness, true peak and level spikes at every join, and writes frame-and-waveform sheets around each cut for the agent to look at, at most three rounds.
11. **Review.** `vedit review` opens the player with the 720p preview while the 4K render runs in the background.
12. **4K render in chunks.** Each kept segment is one cached chunk, so a review note re-renders only its chunk. `vedit render --watch` starts while you are still watching. Renders run under `nice` so the machine stays usable.
13. **Chapters.** `vedit chapters check` enforces YouTube's rules: the first chapter at 0:00, at least three chapters, each at least 10 seconds long.
14. **Thumbnail.** `vedit cover` lays a frame (or your photo) and a short title out as a YouTube thumbnail and a 9:16 cover, following `taste/thumbnails.md`.
15. **Upload a draft.** Only when you ask. `vedit metadata check` checks the title, description and tags against YouTube's limits first. Always private, dry run first. A person makes the video public.
16. **Write history.** `notes.md` records what you asked for, what the agent did, and every review note, so the next video can reuse any of it.

`edl.json` (the edit decision list) is the only source of truth. Every render reads it, and so does every review edit. All times in it are on the master clock, the clock of the reference source (usually the mic).

## The review player

![The review player: a note on a frame with a marked region, and the agent's reply in the sidebar](docs/review-player.png)

Start it with `vedit review` (the agent does this for you). It serves `player/` on `http://127.0.0.1:4600/` and opens your browser. Nothing leaves your machine.

- It plays the 720p preview of the whole edit as one video, with cut marks, chapters and comment pins on the timeline.
- Click the frame and drag a box around the problem, then dictate (the mic button uses the browser's speech recognition) or type a note.
- Each comment is one line in `review.jsonl`: the output time, the master time, the segment, the box, the note and a PNG of the frame with the box drawn on it.
- The agent waits on `vedit comments wait`, fixes each note, re-renders only the touched chunk and replies. The player reloads the new preview at the same time and shows the reply.
- Comments are `open`, `fixed` or `wontfix`. A review round ends when nothing is open.

Keyboard: Space play, arrows seek, `,` and `.` step a frame, `[` and `]` jump between cuts, `c` adds a note, `n` goes to the next open note.

## Works with any coding agent

Everything the agent needs is in plain files: `AGENTS.md` for the rules, `.claude/skills/<stage>/SKILL.md` for each stage, `taste/` for style, `templates/` for the explainer page, and the `vedit` command for the mechanics. Nothing in the editor calls a model API itself.

| Agent                          | Reads the rules from                   | Finds the stage skills in                             |
| ------------------------------ | -------------------------------------- | ----------------------------------------------------- |
| Claude Code                    | `CLAUDE.md`, which imports `AGENTS.md` | `.claude/skills/` (loaded as skills)                  |
| OpenAI Codex                   | `AGENTS.md`                            | `.agents/skills/`, a link to `.claude/skills/`        |
| Gemini CLI                     | `GEMINI.md`, which imports `AGENTS.md` | Reads `.claude/skills/<stage>/SKILL.md` as instructed |
| Cursor, GitHub Copilot, others | `AGENTS.md`                            | Reads `.claude/skills/<stage>/SKILL.md` as instructed |

The agent should be able to run shell commands, read and write files, and look at PNG images (storyboards, cut sheets and the frames attached to review comments). Running commands in the background, sub-agents and web search help but are optional: `AGENTS.md` says what to do without them. The workflow was tuned on Claude Opus 5.5. Other strong models work. Weaker ones need more review rounds.

On Windows, `.agents/skills` only works if git creates symlinks (`git config core.symlinks true` before cloning, with Developer Mode on). Otherwise point the agent at `.claude/skills/` directly.

The design follows one rule: **if a step gives the same result every time, it belongs in code. If it needs judgment, it belongs in a markdown file.**

| Layer      | Lives in                                                | Examples                                                                                                               |
| ---------- | ------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------- |
| Mechanical | `cli/` (the `vedit` command)                            | Sync, silences, audio cleanup, renders, OCR, recording demos, recording the animated page, storyboards, uploads        |
| Taste      | `taste/*.md`, `.claude/skills/*/SKILL.md`, `templates/` | Where to cut and zoom, the explainer look, chapter breaks, brand colours, how to write a script                        |
| Memory     | `videos/<date>-<slug>/notes.md`                         | What the agent did on each past video and the feedback you gave, so you can say "do the intro like last month's video" |

## Folder layout

```
AI-video-creator-editor/
├── AGENTS.md                      # entry point for every agent: the flows, hard rules, where files go
├── CLAUDE.md, GEMINI.md           # import AGENTS.md, plus a few agent-specific notes
├── .agents/skills -> .claude/skills   # the same skills, where Codex looks for them
├── .claude/skills/
│   ├── generate-video/SKILL.md    # topic → research → script → storyboard → video → voice → final
│   ├── edit-video/SKILL.md        # the whole pipeline for recorded footage
│   ├── transcribe/SKILL.md        # provider choice, word timestamps, boundary checks
│   ├── rough-cut/SKILL.md         # silences, fillers, retakes, false starts
│   ├── screen-polish/SKILL.md     # zoom-ins, highlights, layouts on screen recordings
│   ├── redact/SKILL.md            # find and blur emails, API keys, tokens, phone numbers
│   ├── graphics/SKILL.md          # diagrams, 3D explainers, lower thirds, title cards
│   ├── record-demo/SKILL.md       # scripted browser and terminal recordings
│   ├── fact-check/SKILL.md        # flag claims that are wrong or badly worded
│   ├── chapters/SKILL.md          # YouTube chapter list from the final transcript
│   ├── review/SKILL.md            # turn player comments into edits
│   ├── render/SKILL.md            # preview, background 4K render, verify
│   └── upload-draft/SKILL.md      # private upload only, asks first
├── taste/
│   ├── motion.md                  # the explainer look: one 3D stage, step tabs, smooth moves, captions
│   ├── script.md                  # narration style, pacing, which visual for which line
│   ├── style.md                   # pacing, cut strength, zoom rules, when to go full-screen face cam
│   ├── brand.md                   # colours, fonts, motion timing, how diagrams and 3D look
│   ├── audio.md                   # EQ, compression, loudness, music and effects
│   ├── shorts.md                  # 9:16 framing, caption style, hook in the first 2 seconds
│   ├── thumbnails.md              # cover and thumbnail rules: title, picture, safe zones, sizes
│   └── youtube.md                 # chapter format, description template, metadata.json
├── templates/explainer/           # the animated page: engine.js, an example scene.js, style.css, three.js
├── templates/cover/               # the cover and thumbnail layout
├── cli/                           # Python package that installs the `vedit` command, plus tests
├── player/                        # browser review player, served by `vedit review`
├── docs/                          # images for this README
└── videos/                        # one folder per video, kept on your machine only (gitignored)
    └── 2026-12-05-my-video/
        ├── script.json            # generated videos: the narration per scene, the theme, the sound
        ├── assets/film/           # generated videos: the animated page (copied from templates/)
        ├── edl.json               # every cut, zoom, blur, overlay and caption setting
        ├── cover.json             # the cover's title, picture and moment
        ├── notes.md               # what was asked, what the agent did, what you changed
        ├── review.jsonl           # your comments from the player, with the agent's replies
        ├── raw/                   # recorded videos: the untouched sources
        ├── work/                  # transcripts, proxies, render chunks, frames (disposable)
        ├── gen/                   # paid voice, effects and AI clips (kept: they cost money)
        └── out/                   # storyboard.png, preview.mp4, final.mp4, cover.jpg, thumbnail.jpg, chapters.txt
```

## Putting it on GitHub

The repo is ready to push as it is. `.gitignore` keeps out:

- `videos/`: your footage, voice files, scripts, notes and review comments, which can hold personal data. Only the empty `videos/.gitkeep` is tracked.
- `.env`: your API keys.
- `.lavish/` and agent settings: review pages and one-off scripts an agent made for a single video, which name your local paths.
- `.venv/`, caches, `.DS_Store` and editor folders.

Everything the flow needs is tracked: the `vedit` code and tests, the skills, the taste files, the explainer template with its three.js copy, the player and the docs.

```sh
git init && git add -A
git status --short | grep -E '^A  (videos/|\.env$|\.lavish/)'   # prints only videos/.gitkeep
git commit -m "AI video editor"
git branch -M main
git remote add origin git@github.com:<you>/ai-video-editor.git && git push -u origin main
```

To share one finished video's history, add an exception to `.gitignore`. The comment there shows how. Check its `notes.md` and `review.jsonl` for personal data first.

## Transcription

The agent can't hear the audio. It edits from the transcript and matches words back to times, so a bad transcript means bad cuts.

The video this project copies uses OpenAI's Whisper API and reports one recurring problem. When a line is repeated (a retake), Whisper sometimes drops the repeated words even though they are clearly audible, and the cut lands in the wrong place. The [cut-video](https://github.com/louisedesadeleer/cut-video) skill hit the same bug.

What `vedit` does about it:

- **Providers.** `local` (the default) runs Whisper large-v3-turbo on your machine, so audio never leaves it: on the Mac's GPU through mlx-whisper, and through faster-whisper on Linux, Windows and Intel Macs (`VEDIT_LOCAL_DEVICE=cuda` uses an NVIDIA GPU). The first run downloads the model (about 1.6 GB). `scribe` (ElevenLabs Scribe) and `openai` (whisper-1) are there when a key is set in `.env`.
- **Verbatim.** Local and OpenAI runs get a prompt full of fillers, which nudges Whisper to keep "um" and repeats instead of tidying them away.
- **Word level only.** It never cuts from phrase-level or SRT output.
- **Boundary check.** `vedit boundaries` re-transcribes a 3-second window around each cut edge in a retake zone, and suggests a corrected edge.
- **Safe cuts.** `vedit edl check --fix` moves any edge that falls inside a word to just outside it, with 30 to 200 ms of padding. The renderer adds a 30 ms audio fade at every join.
- **Final diff.** `vedit verify --transcribe` transcribes the rendered file and diffs its words against what the EDL says should be there.

## The `vedit` CLI

`vedit <command> -h` documents every flag. The global option `--video <slug>` picks a video. Otherwise vedit uses the folder you are in, or the last one from `init` or `use`.

| Command                                                             | What it does                                                                                                                           |
| ------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| `doctor`                                                            | Checks ffmpeg filters, encoders, optional packages and API keys                                                                        |
| `init <name> [--format long\|short] [--generated]`, `use`, `status` | Create, switch and summarize video folders                                                                                             |
| `script [--text]`                                                   | Check `script.json`: narration, length, cues, costs                                                                                    |
| `html --init`                                                       | Copy the explainer template into the video and point the script at it                                                                  |
| `voice [--provider elevenlabs\|say\|silent] [--yes]`, `voices`      | Narration per scene with word timings. ElevenLabs is a dry run without `--yes`, with your balance. `voices` lists your voices for free |
| `build [--provider ...]`                                            | `script.json` plus voice to `edl.json`. The animated page re-times itself to the voice                                                 |
| `storyboard [--per-scene N]`                                        | `out/storyboard.png`: stills of every scene beside its narration                                                                       |
| `cover`                                                             | From `cover.json`: the 9:16 cover, the 16:9 YouTube thumbnail and `out/cover-sheet.png` to check them, free                            |
| `html [page] [--frames t,t]`                                        | Record an animated HTML page frame by frame in headless Chrome, or write stills                                                        |
| `sound [--only music\|sfx] [--yes]`                                 | ElevenLabs music and effects, dry run without `--yes`. Local effects need no command                                                   |
| `clips [--yes]`                                                     | AI B-roll through fal.ai, dry run without `--yes`                                                                                      |
| `ingest <files> --role camera\|screen\|audio`                       | Links sources into `raw/`, probes them, makes proxies                                                                                  |
| `transcribe [--provider]`                                           | Word-level transcript of the speech source, cached by fingerprint                                                                      |
| `text [--output]`, `words <a> <b>`                                  | The cut's text with output times, word timings                                                                                         |
| `sync`, `audio`, `silences`, `rough`                                | Sync sources, clean the voice, find silences, first cut                                                                                |
| `edl check [--fix]`, `edl show`                                     | Validate and snap the EDL, list segments with their text                                                                               |
| `boundaries [--apply]`                                              | Re-transcribe isolated windows around risky cut edges                                                                                  |
| `timeline <a> <b>`, `frame <t>`                                     | Filmstrip and waveform PNG with word labels, or a single frame                                                                         |
| `ocr-scan [--assets]`, `redact list\|add`                           | Find secrets on screen (masked), turn them into blurs                                                                                  |
| `preview`                                                           | 720p render, cached per segment                                                                                                        |
| `render [--watch]`                                                  | Chunked 4K render at low priority, re-renders only changed chunks                                                                      |
| `verify [--final] [--sheets] [--transcribe]`                        | Length, loudness, pops at joins, cut sheets, word diff                                                                                 |
| `review`, `comments list\|wait\|resolve`                            | The player and the comment loop                                                                                                        |
| `chapters check`, `captions srt`                                    | YouTube chapter rules, output-timeline SRT                                                                                             |
| `short <name> --from <long> --range 1:15-1:52`                      | Cut a 9:16 Short from a long video's edit, reusing its footage, proxies and transcripts                                                |
| `metadata check`                                                    | Check `out/metadata.json` against YouTube's limits (title, description, tags, category). `upload` runs it too                          |
| `record terminal <tape>`, `record browser <steps.json>`             | VHS terminal recordings, scripted Chrome recordings                                                                                    |
| `upload [--no-dry-run] [--thumbnail-only]`                          | YouTube Data API upload, always private, with the thumbnail from `vedit cover`                                                         |

## Hard rules for the agent

These live in `AGENTS.md`. Everything in `taste/` is a default the agent can break when a video calls for it. These rules it can't break.

1. Never publish. Upload only as private, and only after you say so in the session.
2. Never modify anything in `raw/`.
3. Every cut snaps to a word boundary, with padding and a 30 ms fade.
4. Never re-transcribe a source whose fingerprint hasn't changed.
5. Run every render at low priority.
6. Blur anything that might be a secret or personal data, then say so.
7. Run the self-check before opening the player.
8. Write `notes.md` before calling an edit done.
9. Never spend money without your yes. Paid steps run as dry runs first and show the cost.

## Requirements

- macOS on Apple Silicon is the main platform. It gets hardware encoding (VideoToolbox), GPU transcription (mlx-whisper), OCR (macOS Vision) and the `say` draft voice.
- Linux and Windows run the rest:
  - Renders fall back to libx264, which is slower.
  - Drafts use the `silent` voice.
  - Local transcription uses faster-whisper (installed by `cli[local]`). It runs on the CPU unless you have an NVIDIA GPU.
  - Secret-scanning OCR uses Tesseract (`apt install tesseract-ocr`, or `choco install tesseract` on Windows), which misses more than macOS Vision. Scan densely and still look at the screens.
- ffmpeg and ffprobe 6.0 or newer (7+ recommended). `vedit doctor` checks the version.
- Python 3.11 or newer.
- For animated pages and browser recordings: Playwright and Google Chrome, or Playwright's Chromium.
- Optional:
  - VHS (terminal recording)
  - Node.js 22+ (HyperFrames or Remotion graphics)
  - YouTube OAuth credentials (upload)
  - `ELEVENLABS_API_KEY` (voice) and `FAL_KEY` (AI clips) in `.env`

## Tests

```sh
.venv/bin/python -m pytest cli/tests
```

The tests cover:

- timeline math, snapping, the rough cut, sync, silences, audio assembly, chapters, OCR matching and captions
- an end-to-end render of synthetic footage through every effect
- the generated-video path: word timing, cue scheduling, builds, local effects, and the ElevenLabs balance guard
- the animated page: capture is frame-exact and cached, and a draft flow from script to storyboard calls no paid API
- covers: `cover.json` defaults, the sizes and the 2 MB limit, the title inside Instagram's grid crop, and page text hidden from the picture
- Shorts cut from a long video: ranges across cuts, word snapping, linked footage, and a vertical render
- `metadata.json` against YouTube's limits, and `upload` refusing what YouTube would reject
- faster-whisper and Tesseract, the local transcription and OCR off the Mac (faster-whisper is mocked; the Tesseract test runs where it is installed)

The ElevenLabs and fal.ai clients are tested against mocked responses, so the tests never spend money. `cli/tests/conftest.py` keeps every run hermetic: it ignores your `.env`, clears API keys and fails any test that tries a real HTTP request. Tests that need Chrome are skipped where it isn't installed.

## How it maps to the video

This repo rebuilds the workflow from [the video](https://youtu.be/hMP5RsBDrHQ) where a creator explains how Claude Code edits their YouTube videos. Each idea from the video, and where it lives here:

| In the video                                                                   | Here                                                                                      |
| ------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------- |
| Two parts: a CLI for mechanical steps, markdown instructions for taste         | `cli/` (`vedit`), `taste/*.md`, `.claude/skills/*/SKILL.md`                               |
| A history folder so the agent can copy an old edit ("like last month's video") | `videos/<date>-<slug>/` with `notes.md` and `edl.json`                                    |
| Not autonomous: the human reviews, like code review                            | The review player and the comment loop                                                    |
| Recording a dummy terminal session or a website for B-roll                     | `vedit record terminal`, `vedit record browser`, the record-demo skill                    |
| Syncing phone, mic and screen audio in one pass                                | `vedit sync`                                                                              |
| Zooming into screen recordings and highlighting what matters                   | The screen-polish skill                                                                   |
| Finding and blurring emails and API keys left on screen                        | `vedit ocr-scan`, `vedit redact`, the redact skill                                        |
| Chapters worked out by the model                                               | The chapters skill, `vedit chapters check`                                                |
| Audio cleanup the way it used to be done in an editor                          | `vedit audio`, loudness normalization at render                                           |
| Cutting silent stretches, checked by the model                                 | `vedit rough`, the rough-cut skill                                                        |
| A browser player: click the frame, box the problem, dictate a note             | `player/`, `vedit review`, `vedit comments wait`                                          |
| 4K render in chunks in the background while you review                         | `vedit render --watch`, one cached chunk per segment                                      |
| Renders at low priority so the fans stay quiet                                 | `nice`, optional `--efficiency-cores`                                                     |
| Upload as a YouTube draft; a person always publishes                           | `vedit upload`, always private, dry run first                                             |
| A fact-check pass over everything said                                         | The fact-check skill                                                                      |
| Transcription with Whisper, which sometimes drops repeated words               | `local`, `scribe` and `openai` providers, `vedit boundaries`, `vedit verify --transcribe` |
| 3D diagrams and animations made per video, brand kept consistent               | `templates/explainer/`, `taste/motion.md`, the graphics skill                             |
| A strong model (Opus 5.5)                                                      | Recommended, but any capable agent works                                                  |

What goes beyond the video:

- making a video from a topic, with storyboards and a voice-last flow
- the animated explainer template
- free local sound effects
- support for agents other than Claude Code

## Contributing

Issues and pull requests are welcome. Before opening one:

- Run `.venv/bin/python -m pytest cli/tests` and `ruff check cli`.
- Keep the split: a step that gives the same result every time goes in `vedit`, and a judgment call goes in a skill or taste file.
- Paid or outbound steps (uploads, ElevenLabs, fal.ai) stay dry runs by default.
- Never commit footage, `.env`, or anything from `videos/`.

## License

MIT. See [LICENSE](LICENSE). three.js in `templates/explainer/vendor/` is MIT, by the three.js authors.

## Prior art worth reading

- [browser-use/video-use](https://github.com/browser-use/video-use): the closest match. Hard render rules, a packed transcript format, an EDL and a self-eval loop.
- [louisedesadeleer/cut-video](https://github.com/louisedesadeleer/cut-video): an aggressive silence and filler cutter with forced alignment and boundary checks.
- [barefootford/buttercut](https://github.com/barefootford/buttercut): Claude Code skills that export Final Cut Pro XML.
- [digitalsamba/claude-code-video-toolkit](https://github.com/digitalsamba/claude-code-video-toolkit): skills for ffmpeg, Playwright recording, ElevenLabs voice, Remotion and thumbnails.
- [remotion-dev/skills](https://github.com/remotion-dev/skills): Remotion's agent skills for React-based motion graphics.
- [heygen-com/hyperframes](https://github.com/heygen-com/hyperframes): write HTML, render MP4.
- [m-bain/whisperX](https://github.com/m-bain/whisperX): transcription with forced-aligned word timestamps.
- [WyattBlue/auto-editor](https://github.com/WyattBlue/auto-editor): mature silence-based cutting.
- [anthropics/skills](https://github.com/anthropics/skills): the skill format and `skill-creator`.
