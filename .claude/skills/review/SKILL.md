---
name: review
description: Run the browser review loop. The user watches the preview, leaves notes on frames, and the agent turns each note into an EDL change, re-renders the preview and replies. Use once the first preview passes self-check, whenever the user says they are reviewing, or when comments are waiting in review.jsonl.
---

# Review loop

This is where most of the editing happens. The user watches, clicks the frame that's wrong, drags a box around the problem and dictates a note. You get the exact time, the frame and the box. It works like code review, except the diff is a video.

## Start

Run each of these as a background command. If your agent can't, see the table in AGENTS.md:

```bash
vedit render --watch            # 4K chunks render while the user reviews (see the render skill)
vedit review                    # serves the player, opens the browser
vedit comments wait             # returns when new open comments arrive
```

Tell the user the player URL (`http://127.0.0.1:4600/` by default) and that you pick up comments as they leave them.

## Each comment

When `vedit comments wait` returns, it prints the new comments. Each one has:

| Field | Meaning |
|---|---|
| `id` | `c001`, `c002`, and so on |
| `t` | Output time (seconds into the preview) |
| `master` | The same moment on the master clock, the clock edl.json uses |
| `segment` | The segment id it falls in |
| `source_times` | The moment in each source's own clock |
| `box` | `[x, y, w, h]` in 0..1 of the output frame, or null |
| `text` | The note |
| `frame_path` | PNG of the frame with the box drawn in. Read it |

For each comment:

1. Open the image at `frame_path` and look at it. The box shows what the note is about.
2. Look at the context if the note is about timing: `vedit timeline <t-2> <t+2> --output`.
3. Map the note to an EDL change. Common ones:

   | Note | Change |
   |---|---|
   | "cut this", "too long", "remove the um" | Trim or split the segment at a word boundary (`vedit words`) |
   | "keep the bit before" | Extend the previous segment's end |
   | "zoom here" plus a box | Add a zoom. Convert the box from output space to source space (see below) |
   | "zoom is late/early" | Move the zoom's start or end |
   | "blur this" | Add a blur over the box, for the whole time the thing is visible |
   | "show my face" | Set the segment's layout to `cam` |
   | "this graphic is wrong" | Revise the graphic in its slot folder and re-render it |

4. Run `vedit edl check --fix`, then `vedit preview`. Only the changed chunks re-render. The player reloads by itself when the preview version changes.
5. Reply and resolve:

   ```bash
   vedit comments resolve c004 --status fixed --reply "Trimmed the restart, cut now lands on 'so the CLI'."
   vedit comments resolve c005 --status wontfix --reply "That pause lands the punchline. Kept it. Reopen if you disagree."
   ```

6. Re-arm `vedit comments wait` in the background.

Handle comments in batches. When several arrive together, fix all of them, then run one preview.

## Output box to source rect

The box is in output space. Zooms, highlights and blurs need source space. For `pip` and `screen` layouts on a long-form video, the screen fills the frame, so the box equals the source rect, unless a zoom is active at that moment. If a zoom is active, map through the window it shows. A zoom with rect `[x, y, w, h]` shows a window of size `s = max(w, h)` (same aspect as the frame) centred on the rect's centre, shifted back inside the frame if it would run off an edge. Then `source_x = window_x + box_x * s`, and the same for y, w and h. For `stack` and `cam`, use `vedit frame <master> --source <id>` and read off the position.

## Replies

- Say what changed, in one line, with the new timing if it moved.
- If you didn't do what was asked, say why and leave it for the user to reopen.
- Never put a secret, key or personal data in a reply.

## Ending the round

The round is over when `vedit comments list --open` is empty and the user says the cut is good. Write the round into `notes.md`: each comment id, what was asked, what changed. Then stop the `comments wait` and `review` background tasks.
