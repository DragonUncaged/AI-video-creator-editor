---
name: rough-cut
description: Turn a transcript into a first cut. Removes silences, fillers, false starts and retakes, picks the best take of each line, and keeps laughs and punchlines. Use after transcribe and sync, or when the user says the cut is too loose, too tight, or kept the wrong take.
---

# Rough cut

The CLI drafts a speech-only cut. You do the editing: choose takes, kill false starts, keep the beats that make the video work.

## 1. Draft

```bash
vedit silences                   # writes work/silences.json, prints floor and threshold
vedit rough                      # speech-only segments into edl.json
vedit edl show                   # the cut as text, one row per segment
```

`vedit rough` keeps every run of speech and drops gaps of `--min-gap` (0.45 s) or more. It pads each segment by `--pad-before 0.06` and `--pad-after 0.10` and drops standalone fillers when there's room to cut cleanly. It refuses to overwrite existing segments without `--force`.

Pick the strength from `taste/style.md`, or from the user:

| Strength | `--min-gap` | Padding | Fillers | Typical result |
|---|---|---|---|---|
| documentary | 0.8 | 0.12 / 0.20 | keep | 10 to 20% shorter |
| balanced | 0.5 | 0.06 / 0.10 | cut | 25 to 35% shorter |
| aggressive | 0.35 | 0.04 / 0.08 | cut | 40 to 60% shorter, a cut every 1.5 s or so |

## 2. Edit the draft

Read `vedit edl show` next to `work/transcript.md`. Then edit `segments` in `edl.json` directly.

Cut these:
- **Retakes.** When a line is said more than once, keep the best delivery, usually the last complete one. Delete the others.
- **False starts.** "So the, the thing is" becomes "the thing is". Split the segment at the word boundary.
- **Hedges and weak openers** in aggressive mode: "so basically", "I think that maybe", "okay so".
- **Repeated points.** If the speaker makes the same point twice, keep the sharper one.

Never cut these:
- Laughs, and the beat after a punchline. Extend the segment past `(laughs)`. The laugh is the beat.
- Pauses that land a point. A half second of silence after a key line can stay.
- Speaker handoffs. Leave 400 to 600 ms of air between speakers.
- Anything the user listed as must-keep in the brief.

To split a segment, look up the words with `vedit words <start> <end>`, then make two segments that end and start on word boundaries. New segment ids just need to be unique. `s0004a`, `s0004b` is fine.

## 3. Check

```bash
vedit edl check --fix            # snaps edges out of words, fills in each segment's text
vedit boundaries                 # re-checks edges in retake zones
vedit edl show
```

Read the cut as text from top to bottom. It should read like the video the user described. Look at anything doubtful with `vedit timeline <start> <end>` and read the PNG: the waveform shows whether a cut clips a word.

## Cut craft

- Silence gaps of 400 ms or more are the cleanest cut points. 150 to 400 ms gaps work with a look at the waveform. Under 150 ms is mid-phrase. Avoid it.
- Padding stays between 30 and 200 ms. Tighter for fast-paced, looser for calm.
- Every cut must work for both audio and picture. A clean audio cut that jumps the face mid-blink looks wrong. Look at `vedit timeline` when it matters.
- Don't reorder segments in the master clock. Segments must stay in time order. If the story needs a different order, tell the user. That's a re-record or a later feature, not a rough-cut job.

## Done means

- `vedit edl check` reports no problems.
- The text from `vedit edl show` reads cleanly with no repeated takes.
- `notes.md` has the strength you used and any judgment calls.
