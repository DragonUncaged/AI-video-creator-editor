# Script

How the agent writes the narration and picks visuals for a generated video. These are defaults. The user can override any of them for one video, and the override goes in that video's notes.md.

## Narration

- Write for the ear. Short sentences, contractions, plain words. Read each line aloud in your head. If you'd stumble saying it, rewrite it.
- The first scene is the hook: the problem or the payoff in one or two sentences, under 8 seconds. No "hey guys", no "in this video I'll show you".
- One idea per scene. A scene runs 4 to 15 seconds (10 to 35 words). Longer than that, split it, because a static visual goes stale.
- Say numbers the way a person would: "twenty three percent", "version four point five". The visual shows "23%" and "v4.5".
- Spell out abbreviations the voice would mangle, or write them as letters with spaces ("M C P"). Test a draft with `say` and listen for anything odd.
- Keep the user's voice. If they gave a rough transcript, keep their phrases and opinions and cut the rambling. Don't make it sound like marketing copy.
- No filler outros. End on the last useful thing, then one line of call to action if the user wants one.
- Pace: about 150 words a minute on ElevenLabs at speed 1.0. A 60-second Short is about 140 words; leave room for pauses.

## Pauses

- Default 0.45 s between scenes. Use 0.8 to 1.2 s after a punchline, a big number, or before a new section.
- 0.25 s between scenes that are one continuous thought split across two visuals.

## Picking visuals

Ask what the viewer should look at while hearing the line, then pick the plainest thing that shows it.

| The line is about | Visual |
|---|---|
| The topic, a new section | `title` |
| A list of things, steps the viewer should remember | `bullets` (3 to 5 items, under 8 words each) |
| A process, an order, cause and effect | `flow` |
| A number that matters | `stat` |
| Something someone said, a rule | `quote` |
| Code or a command | `code` (under 15 lines, highlight the line being talked about) |
| The product or tool doing the thing | A recorded demo (`media`) |
| The user's own footage or screenshots | `media` |
| A feeling, a metaphor, a real-world object | `ai` B-roll, used sparingly |

- Change what's on screen every 4 to 8 seconds. A bullet appearing counts as a change.
- Bullet text is not the narration. The narration says the full sentence and the bullet is the 3 to 6 word version of it.
- Cue each bullet and flow step to the word where the narration introduces it. Graphics come on 0.15 s before the word.
- AI B-roll: at most one shot in four. Never for anything factual (a UI, a chart, a person's face, a logo, text on screen), because it makes those up. Write prompts as camera direction: shot type, subject, motion, light, lens. No text in the prompt that should appear on screen.
- Prefer a real screenshot or demo over an AI shot whenever the line is about a real product.

## Shorts

- The hook is the first 2 seconds. Start mid-thought.
- Fewer words per graphic, bigger type. Flows go vertical by themselves. Keep bullets to 3.
- Captions are on, so leave the lower third clear: the graphics already stop above it.
