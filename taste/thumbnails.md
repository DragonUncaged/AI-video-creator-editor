# Thumbnails and covers

`vedit cover` makes both from `cover.json`:
- `out/thumbnail.jpg` (16:9) is the YouTube thumbnail for a long video.
- `out/cover.jpg` (9:16) is the cover for a Short or a Reel: the Shorts thumbnail, Instagram's `cover_url` and the Facebook reel thumbnail.

Check every cover on `out/cover-sheet.png` before showing it to the user. The sheet shows each image full size, cropped the way Instagram shows it, and as small as a phone shows it.

These are defaults. The user can override any of them for one video. Record the override in notes.md.

## The title

- **3 to 6 words.** If the title can't be read in the sheet's smallest thumbnail, cut words, don't shrink them.
- **One promise the video keeps.** The cover must not claim more than the video says. Avoid "broken", "dead" or "the end of" unless the video shows exactly that. Use the video's own headline words where they fit.
- **One accent word.** Mark it with `*` (`"The *encryption* warning, explained"`). It gets the accent colour, yellow by default. Mark the word the viewer should notice first, not a filler word.
- **Long video: the thumbnail and the YouTube title work together.** Don't repeat the title word for word. The thumbnail says the hook, the title says what the video is.
- **Short or Reel: the cover says the hook.** Use the same promise as the first two seconds.
- **The kicker is optional.** It's a small label above the title, like a topic or a series name ("AI + QUANTUM", "TERM OF THE DAY"). Keep it the same across a series, so the grid reads as one.

## The picture

- **One subject, big.** Pick the moment where the thing the video is about is on screen and clear: the cracked lock, the two machines talking, the chart at its peak.
- **Explainers:** `at` is a scene id, read off the storyboard. A scene id survives the ElevenLabs re-timing; a number of seconds doesn't. The page's headline, cards and captions are hidden automatically. Leave `labels` off: 3D labels are unreadable at thumbnail size.
- **Recorded videos:** a frame of `out/final.mp4` (`at` in seconds), or the user's own photo in `image`. A face works best when the eyes are open and the expression matches the hook. Never use a frame with a blink, a half-word mouth or motion blur.
- **Framing.** `focus` is the point of the picture to keep in view, and `zoom` crops in. The explainer stage sits at `[0.5, 0.41]`. Move the focus towards the subject when it isn't centred.

## Layout and safe zones

- **On the 9:16 cover, the title and the subject stay inside the centre square** (the dashed lines on the sheet). Every place a cover appears crops it differently: full screen, a 3:4 profile grid, a 1:1 feed cover. The centre square is the area they all keep.
- **On the thumbnail, the title is on the left and the picture on the right.** The bottom-right corner shows the video length on YouTube, so nothing important goes there.
- **In the video itself** (not the cover), Meta's Reels guidance leaves the top 14%, the bottom 35% and 6% at each side clear of text. `taste/motion.md` and `taste/shorts.md` already keep captions and headlines inside that.

## Specs

`vedit cover` already meets these:

| Where | Size | Limit and notes |
|---|---|---|
| YouTube thumbnail (long videos) | 3840x2160, 16:9 | JPEG or PNG. The API accepts up to 50 MB, or 2 MB in the Movies category. `vedit cover` stays under 2 MB |
| YouTube Shorts thumbnail | 2160x3840, 9:16 | Set through the API only after YouTube finishes processing the video. `vedit upload` waits for that |
| Instagram Reel cover (`cover_url`) | 9:16 | JPEG, 8 MB at most. Instagram fetches it from a public URL. When the reel is shared to the feed, the feed cover is the centre 1:1 square |
| Facebook Reel thumbnail | same as the video | Up to 10 MB, through `POST /{video-id}/thumbnails` |

**Custom YouTube thumbnails need a channel verified by phone.** YouTube said in July 2026 that Shorts thumbnails reach Partner Program creators first. If YouTube refuses, `vedit upload` says so and leaves the video uploaded, private, with its automatic thumbnail.

Instagram's profile grid shows 3:4 tiles since January 2025. Meta hasn't documented the crop, so the sheet's 3:4 view assumes a centre crop.

## Testing covers

- **Long videos:** YouTube Studio's Test & Compare tries up to three thumbnails and picks by watch time. It doesn't work for Shorts. To make the variants:
  1. Make one with `vedit cover`.
  2. Copy `out/thumbnail.jpg` aside.
  3. Change the title or the moment, and run it again.
- **Reels:** Trial Reels show a reel to non-followers first. Test a different hook there rather than posting near-copies, which Instagram treats as unoriginal.

## Sources

Checked 2026-12-07:
- https://support.google.com/youtube/answer/72431
- https://developers.google.com/youtube/v3/docs/thumbnails/set
- https://developers.google.com/youtube/v3/revision_history
- https://blog.youtube/news-and-events/youtube-studio-custom-thumbnail-updates/
- https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media
- https://developers.facebook.com/docs/graph-api/reference/video/thumbnails/
- https://www.facebook.com/business/ads-guide/update/video/instagram-reels
