# YouTube

Conventions for chapters, titles, descriptions and the metadata file. Change the templates to match your channel.

## Chapters

Format in `out/chapters.txt`:

```
0:00 Intro
1:12 Why the old workflow broke
4:30 The new pipeline
```

YouTube's rules: the first chapter at 0:00, at least three chapters, each at least 10 seconds. `vedit chapters check` enforces them.

Chapter titles:
- Say what the section gives the viewer ("Syncing camera and mic", not "Part 2").
- Under about 40 characters.
- Sentence case. No numbering, no emoji.

## Titles

The agent suggests three title options. You pick.

- Under 60 characters so it isn't cut off.
- Name the concrete thing ("How I edit videos with Claude Code"), not a vague promise.
- No clickbait that the video doesn't deliver.

## Description template

Change this to your own.

```
<One or two sentences on what the video covers and who it's for.>

<Links mentioned in the video, one per line.>

Chapters
<chapters.txt contents>

<Your standard footer: socials, newsletter, gear.>
```

`vedit upload` appends chapters automatically if the description doesn't already contain them.

## metadata.json

The agent writes `out/metadata.json` before an upload:

```json
{
  "title": "How I edit videos with Claude Code",
  "description": "...",
  "tags": ["claude code", "video editing", "ffmpeg"],
  "category_id": "28",
  "made_for_kids": false
}
```

Category 28 is Science & Technology. Change the default if your channel is in another category.

## Thumbnails

`vedit cover` makes `out/thumbnail.jpg` (1280x720) from `cover.json`. The rules are in [thumbnails.md](thumbnails.md). You approve it from `out/cover-sheet.png`.

## Publishing

The agent uploads as private only, and only when you ask. You set the visibility, schedule and end screens in YouTube Studio.
