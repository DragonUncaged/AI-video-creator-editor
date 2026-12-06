# Shorts

Rules for 9:16 videos. Start one with `vedit init <name> --format short`, which sets 1080x1920 output, the `stack` layout and captions on.

## Length and shape

- 30 to 60 seconds. Change this if your Shorts run longer.
- The hook is in the first 2 seconds: the result, the surprise, or the question. No intro, no name.
- One idea per Short. If the source video has three, make three Shorts.
- End on the payoff. No "follow for more" outro unless you want one.

## Cutting

- Aggressive cut strength (see the rough-cut skill). Shorts tolerate a cut every second.
- Cut every pause longer than about 0.3 s.
- Keep laughs and reactions. They carry more weight in a Short than in a long video.

## Layout

- `stack`: screen recording on top, face below, split at 50% (`layout.stack.split` in edl.json, change it to give the screen more room).
- `cam`: face full frame for the hook and any part with nothing useful on screen.
- Zoom the screen hard. At 1080 px wide, a full 4K screen is unreadable. Zoom to the one thing being discussed.

## Captions

Burned in, always. Settings in edl.json under `captions`:

| Setting | Default | Notes |
|---|---|---|
| `max_words` | 3 | Words per caption |
| `size` | 0.05 | Fraction of frame height |
| `position` | 0.70 | Vertical centre, fraction of frame height. Keep it above the bottom UI |
| `uppercase` | true | |
| `color` | `#FFFFFF` | The active word uses the brand accent |

Keep the bottom 20% and the right edge clear of important content. YouTube draws its buttons there.

## From a long video

To cut a Short from a finished long video, `vedit init` a new short-format video, ingest the same raw files, copy the transcript cache over (`work/transcripts/`), and cut only the segments for the Short. Note the source video in notes.md.
