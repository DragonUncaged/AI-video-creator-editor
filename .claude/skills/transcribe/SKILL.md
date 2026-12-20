---
name: transcribe
description: Produce word-level transcripts for a video's sources and read them back. Use after ingest, when a transcript looks wrong, when cuts land on the wrong words, or when the user asks which transcription provider to use.
---

# Transcribe

The agent can't hear. Every cut is made from the transcript and then matched back to time, so a bad transcript means bad cuts. This stage gets word-level timestamps that keep fillers and repeats.

## Commands

```bash
vedit transcribe                        # speech source, default provider
vedit transcribe --provider scribe      # ElevenLabs, verbatim, tags (laughs) and other events
vedit transcribe --source cam           # a specific source
vedit text                              # packed phrase-level transcript, master clock
vedit text --from 120 --to 180          # a slice
vedit words 131.2 134.0                 # every word with start/end times in a range
```

`vedit transcribe` also writes `work/transcript.md`, the packed view. Read that file to plan the edit. It breaks lines on silences of 0.5 s or more, shows `{um}` for fillers and `(laughs)` for audio events, and prefixes each line with `[start-end]` in master-clock seconds.

## Choosing a provider

| Provider | When | Notes |
|---|---|---|
| `local` (default) | Always available | mlx-whisper on Apple Silicon, faster-whisper on Linux, Windows and Intel Macs. Free. Audio stays on the machine. First run downloads the model. |
| `scribe` | The user set `ELEVENLABS_API_KEY` and chose it | Best at keeping fillers, repeats and audio events. Uploads audio to ElevenLabs. |
| `openai` | The user set `OPENAI_API_KEY` and chose it | whisper-1 with word timestamps. Uploads audio to OpenAI. Most likely to drop repeated words. |

Cloud providers send the user's audio to a third party. Use them only when the user has configured one. Don't switch providers on your own to "get a better transcript". Ask.

## Rules

- Transcribe the speech source only (the mic, or the camera if there's no mic). Transcribing every source wastes time.
- Transcripts are cached by file fingerprint. A second `vedit transcribe` returns instantly. Don't pass `--force` unless the source file changed or the user asks.
- Keep verbatim mode on. `--no-verbatim` drops the filler-friendly prompt and Whisper starts cleaning up fillers, which hides cut points.
- Never cut from phrase-level or SRT output. Use `vedit words` for edge decisions.

## The retake problem

Whisper sometimes collapses repeated lines. If the speaker says the same sentence three times, the transcript may show it once, and the times of the later words drift by seconds. The cut-video project measured 1 to 6 s of drift late in one video.

Signs you're hitting it:
- A phrase in the transcript is much longer than the words in it need.
- `vedit timeline` shows speech in the waveform where the transcript shows silence.
- The user said "I did that line a few times" and the transcript shows it once.

Fix: after the rough cut, run `vedit boundaries`. It re-transcribes short isolated windows around cut edges in retake zones and reports where the words really start. Pass `--apply` when the suggestions look right, or `--all` to check every edge.

## Done means

- `work/transcripts/<source>.json` exists for the speech source.
- You've skimmed `work/transcript.md` and noted retake zones, verbal slips and the strongest lines in `notes.md`.
