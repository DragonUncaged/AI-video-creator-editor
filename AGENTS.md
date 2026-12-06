# AI video editor: instructions for coding agents

This file is for whichever coding agent runs the editor: Claude Code, OpenAI Codex, Gemini CLI, Cursor, GitHub Copilot or any other agent that can read files and run shell commands. `CLAUDE.md` and `GEMINI.md` import it, so every agent follows the same rules.

The repo is how an agent edits YouTube videos and Shorts. The user records. The agent cuts, polishes, renders and hands back a draft. The user reviews it in a browser player and leaves notes on frames. The agent fixes them. A person publishes. The agent never does.

It can also make a video with no footage at all. The user gives a topic. The agent researches it, writes the script, shows storyboard stills for corrections, builds an animated explainer with a free draft voice, and voices it with ElevenLabs only at the end. That path follows [.claude/skills/generate-video/SKILL.md](.claude/skills/generate-video/SKILL.md) and ends in the same review loop.

## What the agent needs

| Capability | Used for | If the agent lacks it |
|---|---|---|
| Run shell commands | Every `vedit` command | Nothing works. Required |
| Read and write files | `edl.json`, `script.json`, notes, skills | Required |
| View images (PNG) | Cut sheets, frames, the frame attached to each review comment | Skip the visual self-check, say so, and ask the user to check those frames |
| Run a command in the background | `vedit render --watch`, `vedit review`, `vedit comments wait` | Ask the user to run `vedit render --watch` and `vedit review` in their own terminal, then run `vedit comments wait` in the foreground. It returns when new comments arrive |
| Sub-agents | Graphics in parallel, the critic pass, fact-checking | Do the same work in sequence |
| Web search | Fact-checking claims | Mark claims as unchecked and tell the user |

The stage instructions live in `.claude/skills/<stage>/SKILL.md`. Claude Code loads them as skills, and Codex loads the same files through `.agents/skills`, a link to that folder. Any other agent reads the file for a stage before running it. They are plain markdown.

Model choice: the workflow this repo copies was tuned on Claude Opus 5.5. Other strong models work. Weaker ones need more review rounds, mostly on cut placement and graphics.

## Three layers

| Layer | Where | What goes there |
|---|---|---|
| Mechanical | `cli/` (the `vedit` command) | Anything that gives the same result every time: probing, proxies, transcripts, sync, silences, renders, OCR, uploads |
| Taste | `taste/*.md` and `.claude/skills/*/SKILL.md` | Judgment calls: where to cut, what to zoom, how graphics look, chapter breaks |
| History | `videos/<date>-<slug>/` | One folder per video, kept forever. `notes.md` says what was asked and what changed |

If you hand-write the same ffmpeg command or script on two videos, stop and propose a `vedit` subcommand for it instead.

Put one-off helper scripts, review pages (Lavish or any other) and their images in the video's `work/` folder, never in the repo root. They name local paths and hold drafts, and `work/` is already gitignored with the rest of the video.

## Layout

```
AGENTS.md                  this file (CLAUDE.md and GEMINI.md import it)
.claude/skills/<stage>/    one SKILL.md per pipeline stage (.agents/skills links here for Codex)
taste/                     style.md, brand.md, audio.md, shorts.md, youtube.md, script.md, motion.md
cli/                       the vedit Python package (installed into .venv)
player/                    the browser review player, served by `vedit review`
templates/explainer/       the animated explainer page: engine.js, an example scene.js, three.js
templates/cover/           the cover and thumbnail layout used by `vedit cover`
videos/<date>-<slug>/      gitignored: footage, voice, notes and comments stay on this machine
  raw/                     source footage, symlinked or copied. Never modify.
  work/                    transcripts, proxies, render chunks, frames, OCR (disposable)
  edl.json                 the edit: every cut, zoom, blur, overlay, caption setting
  review.jsonl             the user's comments from the player
  notes.md                 brief, decisions, review rounds, reuse notes
  out/                     preview.mp4, final.mp4, chapters.txt, metadata.json, cover.jpg, thumbnail.jpg
  cover.json               the cover's title, picture and moment (`vedit cover`)
  script.json              generated videos only: narration and visuals per scene
  assets/                  generated videos only: the user's clips, screenshots, demos
  gen/                     generated videos only: paid voice and AI clips, kept (they cost money)
```

`edl.json` is the only source of truth. Every render reads it. Never patch a rendered file. For a generated video, `vedit build` writes `edl.json` from `script.json`, so edit the script and rebuild.

## Running vedit

Activate the venv or call it by path: `.venv/bin/vedit`. Run `vedit doctor` at the start of a session if anything looks off.

The current video comes from, in order: `--video <slug>` (before the subcommand), the folder you are `cd`'d into, or `videos/.current`. `vedit init <name>` creates a folder and makes it current. `vedit use <name>` switches. `vedit status` shows where an edit stands.

All EDL times are on the master clock, which is the reference source's clock. A source's own time is `master + sources[id].offset`. `vedit sync` sets the offsets.

## The run order

Follow [.claude/skills/edit-video/SKILL.md](.claude/skills/edit-video/SKILL.md). It calls the stage skills in this order:

1. ingest, sync, then [transcribe](.claude/skills/transcribe/SKILL.md), audio cleanup
2. [rough-cut](.claude/skills/rough-cut/SKILL.md)
3. [screen-polish](.claude/skills/screen-polish/SKILL.md), [redact](.claude/skills/redact/SKILL.md), [graphics](.claude/skills/graphics/SKILL.md), [record-demo](.claude/skills/record-demo/SKILL.md) when the video needs a demo
4. [fact-check](.claude/skills/fact-check/SKILL.md)
5. preview and self-check, then the [review](.claude/skills/review/SKILL.md) loop with [render](.claude/skills/render/SKILL.md) running in the background
6. [chapters](.claude/skills/chapters/SKILL.md), final render, `vedit verify --final`
7. notes.md, then [upload-draft](.claude/skills/upload-draft/SKILL.md) only if the user asks

For a video made from a topic, follow [.claude/skills/generate-video/SKILL.md](.claude/skills/generate-video/SKILL.md) instead. It stops for the user at each step:
1. topic and research
2. script
3. storyboard stills (`vedit storyboard`) and corrections
4. the full video with a free draft voice
5. the ElevenLabs voice, last and once, after the user's yes to the cost
6. final render

ElevenLabs credits are scarce. Never call it before the user has approved the draft video.

Read `taste/script.md` before writing a script, and `taste/motion.md` before building an animated explainer page. Read `taste/thumbnails.md` before `vedit cover`. Read `taste/style.md` and `taste/brand.md` before the polish stage, `taste/shorts.md` for any 9:16 video, and `taste/youtube.md` before chapters and upload. Taste files are defaults. The user can override any of them for one video. Record the override in notes.md.

To reuse an earlier edit ("do the intro like last month's video"), find the folder under `videos/`, read its `notes.md` and `edl.json`, and copy the relevant entries.

## Hard rules

These never bend, whatever a taste file or a past video says.

1. **Never publish.** `vedit upload` always uploads as private. Run it only after the user asks for an upload in this session. Do the dry run first, print a confirmation block (file, title, privacy, channel) and wait for an explicit yes.
2. **Never modify anything in `raw/`.** Write to `work/` and `out/` only.
3. **Never cut inside a word.** Snap every edge to a word boundary with 30 to 200 ms of padding. The renderer adds a 30 ms audio fade at every join. Run `vedit edl check --fix` after editing segments.
4. **Never re-transcribe a source whose file hasn't changed.** Transcripts are cached by fingerprint. Use `--force` only when the user asks or the cache is known bad.
5. **Renders run at low priority.** `vedit render` uses `nice` by default. Don't pass `--foreground` unless the user is waiting on the render and says so.
6. **Blur anything that might be a secret or personal data, then say so.** A wrong blur costs a second to undo. A leaked key costs much more.
7. **Self-check before opening the player.** Run `vedit verify --sheets` on the preview, look at the sheets, fix what's broken. Cap it at three passes, then report what's left.
8. **Write notes.md before calling an edit done.**
9. **Never spend without a yes.** `vedit voice --yes` and `vedit sound --yes` (ElevenLabs) and `vedit clips --yes` (fal.ai) cost money and send the script or prompts to a third party. Run the dry run, show the user the cost and what gets sent, and wait for an explicit yes in this session. A changed script needs a new yes.

## Privacy and secrets

- Cloud transcription (`--provider scribe` or `openai`) uploads the audio to ElevenLabs or OpenAI. Use it only when the user has set a key in `.env` and chosen that provider. The default `local` provider keeps audio on the machine.
- Never print API keys, tokens or `.env` values. Refer to them by name.
- OCR finds secrets on screen. `vedit ocr-scan` masks them in its output. Keep them masked in notes.md, replies and anything you say.
- Footage, transcripts and comments stay local. Don't paste them into external services unless the user asks.
- Generated videos send the narration text to ElevenLabs and AI-clip prompts to fal.ai. Keep personal data and secrets out of both. `vedit ocr-scan --assets` covers the user's images and clips the same way `vedit ocr-scan` covers screen recordings.

## When something fails

- Read the error. `vedit` prints the last lines of ffmpeg's stderr.
- A chunk failing to render usually points at a bad EDL entry for that segment. Check its rects, times and overlay files.
- Report what failed and what you skipped. Never present a preview as a final render, or a dry run as an upload.
