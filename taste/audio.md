# Audio

The voice chain and loudness target. Change the values here, and the agent passes them to `vedit audio` and sets them in edl.json.

## Cleanup (`vedit audio`)

Default command:

```bash
vedit audio --highpass 80 --denoise light
```

| Setting | Default | Change it when |
|---|---|---|
| High-pass | 80 Hz | Voice sounds thin: lower to 60. Rumble or desk thumps: raise to 100 |
| Noise reduction | `light` | Fan or AC hiss is obvious: `strong`. Voice sounds watery: `off` |
| Compression | on (3:1 from -20 dB) | Speech already sounds even, or it pumps: `--no-compress` |

The cleanup runs on the whole voice track before cutting. It doesn't change timing, so transcripts and cuts stay valid.

## Loudness

Set in `edl.json` under `audio`:

- `target_lufs`: **-14** (YouTube plays everything back at about -14 LUFS, so louder just gets turned down)
- `true_peak`: **-1.5 dBTP**

The render normalizes the assembled timeline, not the raw recording, so the target holds for the cut. `vedit verify` reports the measured numbers. Within 1 LU of the target is fine.

## Joins

- 30 ms fades at every cut. The renderer does this. Don't change it.
- If a cut still clicks, the edge is inside a word or a breath. Move it, don't lengthen the fade.

## Music and effects

- Music sits 14 dB under the narration and ducks 9 dB more while someone speaks. Raise `level_db` to -10 for a punchy Short, lower it to -18 for a talk.
- Fade music in over 0.3 to 0.6 s and out over the last 1.5 s.
- Effects mark a change: a cut, a reveal, a number landing. One per cut at most, and quieter than you think (`gain_db` -10 to -14 for whooshes).
- Never put an effect on top of a key word. Put it in the gap just before.

## Recording tips

- Record the screen with the mic on, even if you use a separate mic. The screen recording's audio is what `vedit sync` lines up against.
- Clap once at the start if the camera and mic are separate devices. It gives sync a sharp peak.
- Leave 3 seconds of room tone at the start. Noise reduction learns from it.
