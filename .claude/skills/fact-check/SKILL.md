---
name: fact-check
description: Scan the cut for claims that are wrong, outdated or misleadingly worded, with timestamps and sources, so the user can fix them before publishing. Use after the rough cut on any video that states facts (versions, dates, prices, benchmarks, how a tool works), and whenever the user asks "did I say anything wrong?"
---

# Fact-check

The speaker says things on camera without a script. Some will be wrong: a version number, a release date, a feature that works differently. This stage finds them while they can still be cut or re-recorded.

The user decides what to do with every finding. You don't cut or change anything on your own.

## Steps

1. Get the cut's text with output times:

   ```bash
   vedit text --output > work/factcheck_input.txt
   ```

2. Spawn one sub-agent with web search. Give it the file, the brief from `notes.md`, and today's date. Ask for:
   - every checkable claim (numbers, dates, versions, names, prices, "X does Y", "X is the first/only/best"), with its output timestamp
   - for each: correct, wrong, outdated, unverifiable, or misleading wording
   - the source URL for each verdict
   - a suggested fix: cut it, re-record it, add an on-screen correction, or leave it

   Tell it not to flag opinions as errors, and to say "unverifiable" rather than guess.

3. Write the results to `work/factcheck.md` as a table: timestamp, what was said, verdict, source, suggested fix.

4. Show the user the wrong and misleading items first. For each one they accept:
   - **cut**: remove or trim the segment (see [rough-cut](../rough-cut/SKILL.md))
   - **on-screen note**: a small overlay graphic with the correction (see [graphics](../graphics/SKILL.md))
   - **re-record**: note it in `notes.md`. The user records a pickup line, you ingest it and splice it in

## What counts

Check: version numbers, release dates, prices and limits, benchmark numbers, who made what, how a feature behaves, anything said with "always", "never", "only" or "first".

Skip: opinions, preferences, predictions clearly framed as such, jokes.

## Done means

`work/factcheck.md` exists, the user has seen the wrong and misleading items, and their decisions are in `notes.md`.
