---
name: redact
description: Find and blur secrets and personal data on screen (API keys, tokens, emails, phone numbers, passwords). Use on every video that includes a screen recording, before the first preview goes to the user, and whenever the user spots something that should have been blurred.
---

# Redact

Screen recordings leak things: an API key in a terminal, an email in a sidebar, a token in a URL. This stage finds them with OCR and blurs them. When in doubt, blur and tell the user. A wrong blur costs a second to undo. A leaked key costs much more.

## 1. Scan

```bash
vedit ocr-scan                   # samples the screen source every 2 s, OCRs each frame
vedit ocr-scan --kept-only       # only the parts that are in the cut (faster)
vedit ocr-scan --every 1         # denser, for fast-scrolling screens
vedit redact list                # the candidates
```

OCR runs on macOS Vision on a Mac, and on Tesseract everywhere else (`apt install tesseract-ocr`, or `choco install tesseract` on Windows). `vedit doctor` says which one you have. Tesseract misreads small or anti-aliased text more often than Vision, so on Linux and Windows scan with `--every 1` and look at the frames yourself too.

The scan matches emails, API key formats (OpenAI, Anthropic, AWS, GitHub, Slack, Google), JWTs, private keys, phone numbers, `password=` style assignments and long random tokens. It merges hits across frames into time ranges.

Output masks every match. You see `sk-p...3x (51 chars)`, never the value. Keep it that way in notes.md, comment replies and anything you write.

## 2. Look at each candidate

For each candidate, read its example frame (the path is in `vedit redact list`). Decide:

- **Blur** anything that is a real secret, a real person's contact detail, or a customer name.
- **Skip** false positives, like a version hash, a public example key, or the user's own public email if they say it's fine.
- **Widen** when a value is partly hidden at one sample and fully visible at another. The scan samples every 2 s, so pad the time range.

## 3. Add blurs

```bash
vedit redact add r001 r004 r007        # chosen candidates
vedit redact add --all                 # every candidate
vedit redact add r002 --pad 0.2        # a wider box
```

Each becomes a `blurs` entry in `edl.json` with a `reason`. For something OCR missed, add one by hand:

```json
{"id": "b009", "start": 212.0, "end": 219.5, "rect": [0.08, 0.62, 0.40, 0.04], "target": "screen", "reason": "customer name in sidebar"}
```

Rects are fractions of the source frame, so a blur follows a zoom.

## 4. Verify

```bash
vedit preview
vedit frame <out-time> --output        # one frame per blur, mid-range and at both ends
```

Read each frame. The value must be unreadable at every point in the range, including the first and last frames. If text scrolls, the blur has to cover where it moves. Use a taller rect or split it into several blurs.

## Done means

- Every candidate is blurred or skipped on purpose, and the skips are noted in notes.md with the reason.
- You've told the user what you blurred, by kind and timestamp, without the values.
