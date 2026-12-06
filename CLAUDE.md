# Claude Code

@AGENTS.md

## Claude Code specifics

- The stage skills in `.claude/skills/` load automatically. Invoke the matching skill (edit-video, generate-video, review, ...) instead of reading AGENTS.md's summary of it.
- Run `vedit render --watch`, `vedit review` and `vedit comments wait` with Bash `run_in_background`. You are notified when `comments wait` returns.
- Use the Read tool on every PNG the workflow produces: cut sheets, frames, comment frames.
- Spawn sub-agents for graphics and the critic pass, as the skills describe.
