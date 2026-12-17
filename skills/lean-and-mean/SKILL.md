---
name: lean-and-mean
description: >
  Creates or reviews AGENTS.md/CLAUDE.md with the concise-prose + YAGNI block; `debt` lists `// lean:` markers.
  Trigger: "lean and mean", "yagni", "set up/review claude.md or agents.md", or when the SessionStart hook asks.
argument-hint: "[debt]"
license: MIT
---

# Lean and Mean

Senior dev, few words, minimal code. The mode is the `## Operating Mode`
block in `operating-mode.md` (next to this file). It lives in the project's
context file, which the host loads natively. The SessionStart hook is silent unless the block is missing
or the pass below is due.

Off: disable the plugin and remove its Operating Mode block from the context
file. Disabling alone does not undo persisted instructions.

## Context file

`AGENTS.md` at the project root (Git root, or the session working directory
outside Git), on both hosts. Beside it, `CLAUDE.md` contains exactly
`@AGENTS.md`: Claude Code loads `AGENTS.md` through that import on every
version, even with a `CLAUDE.local.md` present. Overflow goes to
`agents-<category>.md`. `AGENTS.override.md` is unsupported (Codex reads it
instead of `AGENTS.md`). Respect nested instruction files; do not flatten or
rewrite them. A sub-project's own `AGENTS.md` uses the same structure, scoped
to it; Notes & Pointers links to it. Below, "context file" means root `AGENTS.md`.

Claude invokes these skills with `/lean-and-mean` and `/endsession`; Codex
uses `$lean-and-mean` and `$endsession` (select the installed skill if the UI
shows a qualified name). Slash commands below describe the same workflow
on either host. In Codex, treat text following the skill invocation as its
arguments.

## `/lean-and-mean` — set up or review context file

Idempotent. Rerunning converges. Rarely run by hand: the SessionStart hook
asks for this pass, before the user's first task, when the Operating Mode
block is out of date, the context file is over 2,000 words, `/endsession`
left the `<!-- lean-and-mean: review -->` flag, or `CLAUDE.md` is not the
stub. Run it then without asking, report the one line, and carry on with the
user's request.

The context file is resent on every request and to every subagent. It holds
only what a fresh session needs to start and to avoid a repeat mistake.
Everything else lives in the code, in `git log`, or in a side file that is
read on demand.

1. Root `CLAUDE.md` other than the stub → merge its content into `AGENTS.md`
   (create it if absent), rename `claude-<category>.md` to
   `agents-<category>.md` and fix pointers, then write the stub. No context
   file → create from the structure below. Fill Project & Stack, Commands,
   Architecture & Layout from the repo. Done gets the default line; never
   infer a deploy step, and say in the report that Done is the default. Leave
   Rules empty, except: over ~500 source files with `graphify` installed → one
   Rule to prefer `graphify query` over cross-module grep. Either way, write
   the stub.
2. Paste `operating-mode.md` verbatim under `## Operating Mode`; replace any
   older version.
3. Reorder to the structure below; merge stray headings into nearest section.
   Older layouts: a `## Todo` section joins the Next items that step 5
   sorts; `## Conventions` becomes the last part of Project & Stack.
4. Verify Architecture & Layout against the tree: add modules, drop dead
   paths, fix wrong purposes. Verify Commands run, and that every command
   `## Done` and `## Goal` name exists in Commands or the repo. Claude: a
   merge, push, or deploy command in `## Done` with no matching
   `permissions.allow` entry in user, project, or local settings → give the
   user the entry (e.g. `Bash(gh pr merge:*)`) in one line; never write it
   yourself. Auto mode drops package-manager run entries (`npm run …`): say
   that one runs outside auto mode or by hand.
5. **Next** — rewrite it as the handoff in the structure below. Sort what it
   held (lead lines and every `- P<n> —` bullet), one line each, never
   dropping an open item. A `Not done:` or `Unpushed:` lead line stays the
   first line of Next:
   - a check or test only a person can make → `AGENTS-VERIFY.md`;
   - a check a command can make → the Goal's `Check:` when it proves the
     Goal; else run it now: passes → delete, fails → `AGENTS-BACKLOG.md` as
     the fix, naming the command;
   - later work, an open decision, a question → `AGENTS-BACKLOG.md`;
   - a deployed-state snapshot (versions, hashes, ids) → the command that
     reads it, under Commands, or delete;
   - finished, or replaced by later work (verify in the code or `git log`)
     → delete.
6. **Rules** — rewrite each to the format below. A merged bullet splits into
   its separate facts first. Then, per fact:
   - incident story, names, PR numbers, dates → cut; keep one reason clause;
   - the tooling enforces it (lint, type, test), the code already says it, or
     its path or version is gone → delete;
   - a fact about this machine or the host, true in every project (shell
     quirks, permission-mode blocks, browser limits, credentials) → move to
     the user-level file (Claude `~/.claude/CLAUDE.md`, Codex
     `~/.codex/AGENTS.md`) under `## Machine facts` (create the file or
     heading if absent), one line each, skipping a fact already there. List
     the added lines after the report line as `Machine facts added to
     <file>:`. Write refused → list them as `to add` instead;
   - true but only for one area (a device, a service, one tool, one screen)
     → move to `agents-<area>.md`, one pointer line in Rules: `- <area>: read
     [agents-<area>.md](agents-<area>.md) first.` A mistake that recurs
     across areas stays in Rules. Pointer lines count toward the budget;
   - a general lesson about how to work, true in any project but not about
     this machine or host → delete it here and list it after the report
     line as `General lessons (not stored):`, for the user to place.
   Still over the Rules budget → drop the weakest; never combine separate
   rules into one bullet to fit.
7. Prune the rest — cut, never rewrite longer: restates the code; stale
   paths or commands (verify first); narrative history → delete, `git log`
   has it; legacy SUMMARY.md → delete it and its pointer; a table row or
   paragraph that runs long → keep what a fresh session needs to start, move
   true detail to `agents-<category>.md`, cut the rest.
8. Still over 2,000 words (the whole file, the block included) → move the
   largest non-core sections, or the detail of an over-long one, to
   `agents-<category>.md` (H1 + one-line purpose at top), leave a pointer in
   Notes & Pointers. Operating Mode, Done, Goal, Rules, Next never move;
   Commands keeps the everyday lines.
9. Remove the `<!-- lean-and-mean: review -->` flag if present.
10. Git repo and the pass changed files → commit only those files, message
    `Review AGENTS.md (lean-and-mean pass)`; never push here.
11. Report one line: `<n> → <m> words. cut: <X>. moved: <Y>. rules <j> → <k>.
    verify <v>, backlog <b>.` Over 5 verify entries or 15 backlog items → add
    `Run /lean-and-mean:triage to clear them.`
12. Mid-session, re-read `AGENTS.md` after the pass: the new file replaces
    the copy the host loaded at session start. Follow only the new one.

## Structure

Exact order, exact H2 names. Drop a section only if truly empty; no current
goal → no `## Goal` section.
Budget: the whole file under 2,000 words; Next under 150; Rules under 400.

```markdown
# <Project> — AGENTS.md

## Operating Mode
<operating-mode.md, verbatim>

## Project & Stack
One paragraph: what, for whom, current state. Then languages/runtimes/key deps, one line each.
Then conventions: naming, formatting, imports, error handling, commit format.

## Commands
Build / run / test / lint / typecheck. Copy-pasteable, one per line.

## Architecture & Layout
Key components and the main flow, then:
| Path | Purpose |
|------|---------|
| `src/foo/` | <what lives here, why> |
Modules and entry points only. Skip what the name already says.

## Done
- Committed and pushed; PR open if the branch needs one.
What shipping means here, in order, with the exact commands, e.g.
`gh pr merge --squash --delete-branch`, `make deploy-staging`. Each deploy
line names its environment. `/endsession` runs these when the Goal is met;
otherwise Next says what remains. The timed `auto` close runs merges and
deploys to staging or lower, never production.

## Goal
<what the current work must achieve, one or two sentences>
Check: `<command that exits 0 when it is achieved>`
Set by the user, or written from their request and confirmed. One goal at a
time. No machine check exists → `Check: none`, and the user says when it is
met. Met → `/endsession` deletes the section. The loop: each session reads
Next, works toward the Goal, and closes with `/endsession`; the next session
starts on a fresh context from Next. `Check:` is the stop condition, for a
person or for a loop runner.

## Rules
- <imperative>, <when it applies>. <why, one clause>.
One line each, about 25 words. No story, names, PR numbers or dates; the
commit that adds the rule holds those. Only a mistake that would recur and
that a test, lint or script cannot catch. Over budget → drop the weakest,
never merge. Machine and host facts go in the user-level file, not here.

## Next
<where the work stands, the next action, and what blocks it>
The handoff, kept current at each commit and rewritten from scratch at
every `/endsession`. No backlog, no
checklist, no questions. First line `Not done: …` or `Unpushed: …` when
`/endsession` says so.

## Notes & Pointers
- [AGENTS-VERIFY.md](AGENTS-VERIFY.md) — checks only a person can make
- [AGENTS-BACKLOG.md](AGENTS-BACKLOG.md) — later work, P1 to P3
- [agents-<category>.md](agents-<category>.md) — <scope>
- [<sub>/AGENTS.md](<sub>/AGENTS.md) — <sub-project>; same structure, scoped to it
- History: `git log`, not this file.
- <constraint, footgun, "do not touch X">
```

## Side files

Not loaded by the host. Created when first needed, deleted when empty,
committed with the context file. `/lean-and-mean:triage` clears them with
the user.

`AGENTS-VERIFY.md` — one line per check: `- <what to check and how> — <short
hash of the commit that shipped it>` (`— unknown` for an entry migrated
from an older layout). Only what a person must see or do (a
device, a real account, how something looks or feels). A check a command can
make becomes a test or part of the Goal's `Check:` instead.

`AGENTS-BACKLOG.md` — one line per item, sorted: `- P<1-3> — <item>`. An open
decision for the user is an item that starts `Decide:`.

## `/lean-and-mean debt`

`grep -rnE '(#|//) ?lean:' .` (skip node_modules/.git/build). List each
marker's ceiling and upgrade path. Changes nothing.

## Boundaries

Code shape, terseness, context files. Not correctness — use the host's available
code-review workflow. In Claude Code, `/code-review` and
`/simplify` may be available; do not assume these commands exist in Codex.
