---
name: record-demo
description: Record a clean, scripted terminal or browser demo to use as B-roll. Use when the video needs a recording that wasn't captured, when the original screen recording is messy or shows private data, or when the user asks for "a recording of typing X" or "a clip of browsing Y".
---

# Record a demo

Scripted recordings are mechanical: the same script gives the same clip. The CLI does the recording, and you write the script.

Recordings land in `videos/<slug>/work/recordings/` and go into the edit as full-frame overlays.

## Terminal (VHS)

Needs `vhs` (`brew install vhs`). Write a tape file in `work/recordings/`:

```
# work/recordings/install.tape
Output install.mp4
Set Width 3840
Set Height 2160
Set FontSize 44
Set Padding 60
Set Theme "Catppuccin Mocha"
Set TypingSpeed 60ms

Type "pip install vedit"
Sleep 400ms
Enter
Sleep 2s
Type "vedit doctor"
Enter
Sleep 3s
```

```bash
vedit record terminal work/recordings/install.tape --name install
```

Match the theme and font to `taste/brand.md`. Use fake data only. Never type a real key, even one you plan to blur.

## Browser

Write a steps file:

```json
{
  "url": "https://example.com",
  "viewport": [1920, 1080],
  "scale": 2,
  "steps": [
    {"wait": 1.5},
    {"click": "text=More information"},
    {"wait_for": "h1"},
    {"scroll": 600},
    {"type": {"selector": "input[name=q]", "text": "video editing", "delay": 80}},
    {"press": "Enter"},
    {"hover": "a.result"},
    {"goto": "https://example.com/docs"},
    {"wait": 2}
  ]
}
```

```bash
vedit record browser work/recordings/site.json --name site
```

`scale: 2` with a 1920x1080 viewport records at 3840x2160. The recorder uses a fresh browser profile, so it is never logged in to the user's accounts. If the demo needs a logged-in page, ask the user. Either they record it, or you drive their own browser with a browser-control tool (Claude in Chrome, a Chrome DevTools MCP server or similar) while they watch, and they record the screen.

## Put it in the edit

Add the clip as a full-frame overlay at the master-clock time where it should play:

```json
{"id": "o010", "start": 301.0, "end": 309.0, "file": "work/recordings/install.mp4", "rect": [0, 0, 1, 1], "fade": 0.15}
```

The voice keeps playing under it. Use `clip_start` to skip a slow opening. If the clip is shorter than the slot, its last frame holds.

## Checks

- Check it in place. After `vedit preview`, run `vedit timeline <out-start> <out-end> --output` over the slot and read the PNG.
- Typing speed should match the narration. If the speaker says "now I run the install", the command appears as they say it.
- Run `vedit ocr-scan` again if the recording shows anything that could be personal.

## Done means

The clip is in `work/recordings/`, placed in `overlays`, and checked in the preview.
