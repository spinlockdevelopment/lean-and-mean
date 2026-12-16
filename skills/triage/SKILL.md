---
name: triage
description: Clear AGENTS-VERIFY.md one check at a time, then prune AGENTS-BACKLOG.md. User-invoked only.
disable-model-invocation: true
license: MIT
---

# Triage — the checks only a model can settle

Both files sit beside the root `AGENTS.md`. Codex invokes it as `$triage`.
For clicking through them by hand, `/lean-and-mean:dashboard` does the same
edits in a page. This pass does what the page cannot: settle entries from the
code and run checks. A file that is missing or empty → say so and skip it.

Edit through the dashboard MCP tools when they are loaded (`items`, then
`edit` with the item's `index` and raw text as `expect`): they keep the
other lines, and refuse a stale item, and delete an emptied file with its
Notes & Pointers line. Otherwise (Codex) edit the files directly the same way.

## Verify

Oldest entry first:

1. The code it covers was replaced after its commit
   (`git log --oneline <hash>.. -- <paths>`; no hash → compare with the
   current code) → `drop`, say why in three words.
2. A command or test can make the check → run it. Pass → `pass`; where the
   check is worth keeping, add it as a test. Fail → as Fail below.
3. Otherwise list what is left, one line each with what to do and what to
   see, and point the user to the dashboard for them. Ask about an entry here
   only when the user wants it (**Pass**, **Fail**, **Skip**, **Drop**).
   Fail → `fail` with what they saw (a `- P1 —` backlog item); when the user
   wants it fixed now, make it the next action in `## Next` instead.

## Backlog

1. `delete`, without asking, every item the code or `git log` shows is done.
2. Print the rest numbered, one line each; mark stale ones with the reason
   (older work replaced it, its file is gone, the decision was made).
3. Ask once which numbers to drop or re-rank (`edit` with `p`). Never drop an
   unmarked item the user did not name.

## Close

Git repo and files changed → commit only those files, message
`Triage: <v> checks cleared, <b> backlog items dropped`; never push here.
Report one line: `Verify <n> → <m>. Backlog <n> → <m>.` plus any Fail that
became the next action. Then carry on with the user's next request.
