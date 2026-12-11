---
name: triage
description: Clear AGENTS-VERIFY.md one check at a time, then prune AGENTS-BACKLOG.md. User-invoked only.
disable-model-invocation: true
license: MIT
---

# Triage — clear the verify list, prune the backlog

Both files sit beside the root `AGENTS.md`. Neither is loaded by the host, so
they grow unseen; this pass empties them with the user. Codex invokes it as
`$triage`. A file that is missing or empty → say so and skip its part.

## Verify

Oldest entry first, one at a time. Decide it yourself when you can:

1. The code it covers was replaced after its commit
   (`git log --oneline <hash>.. -- <paths>`; no hash → compare with the
   current code) → delete the entry, say why in three words.
2. A command or test can make the check → run it. Pass → delete the entry;
   where the check is worth keeping, add it as a test. Fail → treat as Fail
   below.
3. Otherwise ask the user, one entry per question: say what to do and what
   they should see, then offer **Pass**, **Fail**, **Skip**, **Drop**.
   - Pass or Drop → delete the entry.
   - Fail → delete the entry; ask what they saw in one line. It becomes the
     next action in `## Next` when the user wants it fixed now, else a
     `- P1 —` line in `AGENTS-BACKLOG.md`.
   - Skip → keep it. Three skips in a row → stop asking and move on.

## Backlog

1. Delete, without asking, every item the code or `git log` shows is done.
2. Print the rest as a numbered list, one line each. Mark the ones that look
   stale with the reason (older work replaced it, its file is gone, the
   decision was made).
3. Ask once: which numbers to drop, which to re-rank. Apply the answer. Never
   drop an unmarked item the user did not name.

## Close

A file left with no entries → delete it and its pointer in Notes & Pointers.
Git repo and files changed → commit only those files, message
`Triage: <v> checks cleared, <b> backlog items dropped`; never push here.
Report one line: `Verify <n> → <m>. Backlog <n> → <m>.` plus any Fail that
became the next action. Then carry on with the user's next request.
