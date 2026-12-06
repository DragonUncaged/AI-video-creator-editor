---
name: chapters
description: Write YouTube chapters for the final cut and check them against YouTube's rules. Use when the cut is locked or nearly locked on a long-form video, when the user asks for chapters or timestamps, or after a review round that moved sections around.
---

# Chapters

Chapters are a judgment call: where does a new topic start, and what's a title someone would click. The CLI only checks the format.

## Steps

1. Get the cut's text with output times:

   ```bash
   vedit text --output
   ```

2. Find the topic changes. A chapter starts where the speaker moves to a new question, step or idea, not at every pause. Aim for one chapter every 1 to 3 minutes on a 10 to 20 minute video.

3. Write `out/chapters.txt`, one chapter per line, `M:SS Title` or `H:MM:SS Title`:

   ```
   0:00 Intro
   0:42 Why separate mechanical work from taste
   3:15 The vedit CLI
   7:58 Reviewing drafts in the browser
   12:30 Rendering 4K in chunks
   ```

4. Check it:

   ```bash
   vedit chapters check
   ```

## YouTube's rules

`vedit chapters check` enforces them:
- The first chapter starts at 0:00.
- At least three chapters.
- Each chapter is at least 10 seconds long.
- Times go up and every chapter starts before the video ends.

## Titles

Follow `taste/youtube.md`. In short: say what the section gives the viewer, keep it under about 40 characters, no clickbait, no numbering.

## When the cut changes

Chapters use output time, so any cut before a chapter shifts it. After a review round that changed segments, run `vedit text --output` again, move the times, and re-run `vedit chapters check`. The review player shows chapters from `out/chapters.txt`, so the user can check them against the video.

## Done means

`out/chapters.txt` passes `vedit chapters check` against the final cut, and the user has seen the titles.
