---
name: upload-draft
description: Upload the finished video to YouTube as a private draft with title, description and chapters. Use only when the user asks in this session to upload. Never publishes; a person makes the video public.
---

# Upload a private draft

Uploading sends the video to YouTube. It's an outward action, so it needs an explicit yes from the user in this session, every time. A yes from an earlier video or an earlier session doesn't count.

`vedit upload` always uploads as private, and it has no option to make a video public. Publishing is the user's job.

## One-time setup (the user does this)

1. A Google Cloud project with the YouTube Data API v3 enabled.
2. An OAuth client of type "Desktop app". Its JSON goes to `~/.config/vedit/youtube_client_secret.json`.
3. The first real upload opens a browser for consent and caches a token in `~/.config/vedit/`.

Never print the client secret or the token.

## Steps

1. Write `out/metadata.json` following `taste/youtube.md`:

   ```json
   {
     "title": "How I edit videos with Claude Code",
     "description": "What this video covers...\n\nLinks...",
     "tags": ["claude code", "video editing"],
     "category_id": "28",
     "made_for_kids": false
   }
   ```

   Chapters from `out/chapters.txt` are appended to the description if it doesn't already contain them.

   Then check it: `vedit metadata check`. It lists what YouTube would reject (title over 100 characters, `<` or `>` in the title or description, a description over 5000 bytes with the chapters added, tags over 500 characters, a category you can't upload to) and warnings for taste (a title search will cut off, repeated tags, a Short over 3 minutes). Fix the problems. Show the user the warnings. `vedit upload` runs the same check and refuses until the problems are gone.

2. Dry run (the default):

   ```bash
   vedit upload
   ```

   It prints what it would upload: file, size, title, privacy, the thumbnail, tags and description. The thumbnail is `out/cover.jpg` for a vertical video (a Short) and `out/thumbnail.jpg` otherwise. If there's none, make one with `vedit cover` and show the user `out/cover-sheet.png` first.

3. Show the user a confirmation block and wait:

   ```
   UPLOAD REQUEST
   File       : out/final.mp4 (2.1 GB, 14:52)
   Title      : How I edit videos with Claude Code
   Privacy    : private
   Thumbnail  : out/thumbnail.jpg
   Chapters   : 7
   Reversible : yes, the video can be deleted from YouTube Studio
   Type "yes, upload it" to go ahead.
   ```

4. Only after an explicit yes:

   ```bash
   vedit upload --no-dry-run
   ```

5. The command reads the video back from the API and reports its id and privacy status. Tell the user the YouTube Studio link and confirm the status says private. If the read-back fails, say the upload state is unknown. Don't claim success.

   It then waits for YouTube to finish processing and sets the thumbnail. If that fails, the video is still uploaded and private; tell the user why (usually a channel that isn't phone-verified). `vedit upload --thumbnail-only` sets or replaces the thumbnail later. That's an outward action too: dry run, then a yes.

6. Add the video id and upload date to `notes.md`.

## Pitfalls

- Don't upload `preview.mp4`. Check the file is `out/final.mp4` and that `vedit verify --final` passed.
- Uploads have their own daily limit (100 a day per Google Cloud project), and a failed upload still counts. A thumbnail costs 50 units of the separate 10,000-unit daily quota. Don't retry in a loop.
- Always upload private. Since November 2026, a YouTube upload that doesn't set its privacy goes public. `vedit upload` always sets private.
- Captions are a separate step. `vedit captions srt` writes `out/captions.srt`, and the user uploads it in Studio.
