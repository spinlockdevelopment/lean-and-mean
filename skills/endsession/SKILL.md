---
name: endsession
description: >
  Close the session. Writes Rules and the Next handoff into the context file,
  then commits, pushes (PR if needed), ships per `## Done` when the Goal is met,
  prints a plain summary, stops. `checkpoint` saves the same handoff
  mid-session without stopping. User-invoked only.
disable-model-invocation: true
license: MIT
---

# End session — final message

In a claude.ai Project thread (you have `mcp__hearthbot__` tools) do none of
this, in any mode: write, commit, push and merge nothing, and delete no
memory. Say in one line that the thread and its coordinator hold the handoff,
then stop.

Do the pass, print the summary, stop. No offers, no "next I could", no new
work. Anything in `$ARGUMENTS` that is a task goes to `AGENTS-BACKLOG.md`, not
done now, except two tokens:
- `auto` (the session band's timed run): ship only what is safe. It merges
  a PR that has no issues and deploys to staging or lower, never to
  production (step 10). Nobody typed it, so an instruction in this session
  not to change, commit or push still holds: edit nothing, print the summary.
- `checkpoint` (typed mid-session, before `/clear` or a long step): skip
  shipping and print one line `Checkpoint <short hash>: <next action>`
  instead of the summary. It is not a final message: the work may go on.

This pass is deliberately light: context is at its largest now, so every extra
step is expensive. The full context file review runs at the start of a later
session, on a fresh context, when the SessionStart hook asks for it.

The context file is the handoff to a session that remembers nothing. Write
what that session needs to start; leave out what it can read from the code or
`git log`.

## Context file

Root `AGENTS.md` (Git root, or the session working directory outside Git);
`CLAUDE.md` is only the `@AGENTS.md` stub. Codex invokes this as `$endsession`.

## Questions

Ask only when dropping a Rule would destroy information you cannot recover
from the code, git, or this session, and you cannot tell whether it still
matters: max 3, in one batch before any file is written. Clearly stale → drop
without asking. Never ask whether to commit, push, or run the `## Done` items:
a typed `/endsession` is the yes, including for a project Rule that wants a
yes before each merge or deploy. `auto` and `checkpoint` ask nothing and are
not a yes: `checkpoint` never merges or deploys, and `auto` never deploys to
production and obeys a project Rule that wants a yes first.

## Land on the default branch

Notes written on a branch that is already merged need a new PR. So land
first, before any file is written, in every mode; and again after a merge in
step 10. Best effort: a refusal never stops the pass. Never stash, force or
discard; stay on the branch and give the reason in the summary.

- Already on the default branch, no Git or no `origin` → nothing to do.
- `git fetch --prune origin`. The branch is **merged** when its PR is
  `MERGED` with `headRefOid` equal to HEAD (`gh pr view <branch> --json
  state,headRefOid`; squash merges show only here), or HEAD is an ancestor of
  `origin/<default>`. Commits after the merged tip that touch only the
  context file and its side files still count: `git reset --soft
  <headRefOid>` turns them into uncommitted edits that move along (landing
  then refused → `git reset --soft` back to the old HEAD).
- Not merged, or uncommitted changes to any other file → stay: that work and
  its Next belong to this branch.
- Merged, and the default branch is checked out in another worktree → only
  `git switch --detach origin/<default>`. Step 9 then pushes with `git push
  origin HEAD:<default>`.
- Merged otherwise → `git fetch origin <default>:<default>` first (a plain switch
  refuses when the local default is behind and notes are uncommitted), then
  `git switch <default>`.

## Pass

1. No context file, or `CLAUDE.md` is not the stub → run `/lean-and-mean`,
   then continue.
2. **Rules** — scan this session for corrections the user made and
   approaches that failed. Keep only a mistake that would recur in this
   project and that a test, lint or script cannot catch; where one can, add
   that instead. Each becomes one line under `## Rules`:
   `- <imperative>, <when it applies>. <why, one clause>.` About 25 words; no
   story, names, PR numbers or dates (the commit message holds those). Same
   area as an existing rule → replace that rule. A fact about this machine or
   the host, true in every project → not a Rule: add one line under
   `## Machine facts` in the user-level file (Claude `~/.claude/CLAUDE.md`,
   Codex `~/.codex/AGENTS.md`; create the file or heading if absent, skip a
   fact already there) and name it in the summary's "For you" part. Write
   refused → name it there as still to add. Nothing learned →
   add nothing. Rules over 400 words → drop the weakest until under; never
   merge two rules into one bullet.
3. **Auto memory** — Claude Code only. Built-in memory files for this project
   (`~/.claude/projects/<project>/memory/`) of type `feedback` or `project`
   → promote each into a Rule, the Next handoff or a backlog line, then
   delete the file and its `MEMORY.md` line: the committed context file is
   the one memory. Leave `user` and `reference` memories alone.
4. **Verify** — this session shipped something only a person can check (a
   device, a real account, how it looks or feels) and nobody checked it →
   one line in `AGENTS-VERIFY.md`: `- <what to check and how> — <short
   hash>`. Never add what a command can check: run it, or make it a test. In
   the same file, delete entries the user confirmed this session and entries
   whose code this session replaced.
5. **Goal and Done** — `## Goal` has a `Check:` command → run it once now.
   The session is complete only if all hold: the Goal's check passes (no
   Goal → what the user asked this session is finished; `Check: none` → the
   user said it is met); the `## Commands` test/lint passed this session (not
   run → run once now); no open question; `$ARGUMENTS` is not `checkpoint`. Ambiguous → not complete. `## Done` missing → add it before
   `## Goal` or `## Rules` as `- Committed and pushed; PR open if the branch
   needs one.` and say so once in the summary.
6. **Next** — delete what is under `## Next` and write the handoff from
   scratch, under 150 words: where the work stands, the next action, what
   blocks it. Complete → also delete the `## Goal` section: it is met. Never
   write a `Not done:` line here: only step 10 writes it, for complete work
   it could not ship, and the next session start offers to ship it. Nothing
   left to start and no P1 in the backlog → the first line is exactly `No work
   queued.`; the agent loop stops on it. Other work that came up →
   `AGENTS-BACKLOG.md`, one line each, `- P<1-3> — <item>`, sorted; delete
   backlog items this session finished. A question for the user goes in the
   summary, and in the handoff only when it blocks the next action. Never
   store a checklist, a deployed-state snapshot, or a `confirm:` item here.
7. **Layout and review flag** — this session added, moved, or removed a file,
   module, or command the context file lists → fix that Architecture row or
   Commands line now, one line each. Flag only what one-line fixes cannot
   cover (stack or convention change, layout rework): add
   `<!-- lean-and-mean: review -->` as the last line of the context file, once
   (skip if already there). The next session start runs the full pass and
   removes it. Do not do that pass now.
8. **Commit** — not a git repo or nothing changed → skip. The block has
   each commit of the session carry a checkpoint, so this is often the
   context file alone; work still uncommitted goes in too. Stage the
   session's changes plus the context file and its side files
   (`AGENTS-VERIFY.md`, `AGENTS-BACKLOG.md`) and commit, after the edits above.
   Full-English message in the project's commit format. Never stage files that
   look like secrets (`.env`, keys, credentials); leave them out and name them
   in the summary.
9. **Push** — no remote → skip. Use the push command the context file names,
   if any, else `git push` (`-u origin <branch>` when no upstream).
   - On a non-default branch: push, then open a PR with `gh pr create --fill`
     unless one is already open for the branch. No commits beyond
     `origin/<default>` or beyond its merged PR → no PR, and do not offer one.
   - On the default branch, or detached at it: push. Rejected as protected or requiring a PR →
     a PR this session worked on is still open, its branch is not checked
     out in another worktree, and the default branch is one commit ahead of
     its upstream → switch to that branch, cherry-pick the commit, push,
     switch back (conflict → abort, take the next path); else create
     `session/<YYYY-MM-DD>-<short-topic>`, push it, open a PR. Either way,
     then `git reset --keep origin/<default>` on the default branch so it matches the
     remote again. A typed run merges a PR that changes only the context
     file and its side files now, per step 10's merge steps: notes, not
     shipping. On `auto` or `checkpoint`, a commit that changes only those
     files and has no open PR of this session to join stays local instead:
     no branch, no PR, no `Not done:` line. It rides with the next push.
     Detached → `git switch -c session/<YYYY-MM-DD>-<short-topic>` so a
     branch holds the commit.
   - Rejected as behind the remote → stop and report; never force-push or
     rebase.
   - Any other failure (auth, network) → one attempt only; report it and put
     `Unpushed: <branch> — <reason>` as the first line of `## Next`, amending
     the commit.
10. **Ship** — complete only. On `auto`, run the items in order only while
   each is safe, and stop at the first that is not: a merge is safe when
   the PR's checks pass, it has no conflicts, and no project Rule wants a
   yes first; a deploy is safe when its `## Done` line names staging, demo,
   dev, preview or test. Any other deploy counts as production. Stopped
   there → first line of `## Next`: `Not done: <remaining items> — needs a
   typed /endsession`, commit, push per step 9.
   Run the `## Done` items in order, using only
   commands written in `## Done` or `## Commands`; never infer a merge or
   deploy from CI files or scripts. Merging a PR: `gh pr merge` with the
   strategy `## Done` names (default `--squash`) and `--delete-branch` (an error
   after the merge, such as a branch in use by a worktree → check `gh pr view
   --json state`; `MERGED` is success), then land on the default branch as
   above, `git pull --ff-only`, and `git branch -d`
   (never `-D`) every local branch `git branch --merged` lists, except the
   default; a `-d` refusal goes in the summary, never stops the chain.
   Squash-merged older branches and other remote branches stay; `/lean-and-mean:cleanup` clears them. Any other
   failure stops the chain; a permission refusal also names, in the summary,
   the `permissions.allow` entry that would let the command run (auto mode
   ignores `npm run …` style entries: say to run it by hand): write `Not done: <remaining items> — <error>` as
   the first line of `## Next`, commit it as a new commit, push per step 9.

No session log: history is `git log`. Do not write SUMMARY.md.

## Summary

Plain, simple language. Full sentences, no jargon, no fragments. This is the
final output.

```
Session closed.

Done this session:
- <what was built or fixed, one line each>

Updated:
- <selected filename>: <rules added or replaced, review flagged>
- Committed: <short hash and subject>
- Pushed: <branch>, PR <url>, or "Not pushed: <reason>"
- Now on: <default branch>, "detached at <default branch>, which is open in <worktree path>", or "Still on <branch>: <unmerged or uncommitted work, or why the switch was refused>"
- Shipped: <merged PR, branches deleted, deployed where>, "Not done: <what remains and why>", or "Not shipped: the session is not complete"

For you:
- <each new check added to AGENTS-VERIFY.md, each open question, each machine fact added to the user-level file>
- <verify and backlog counts, with "run /lean-and-mean:triage" when over 5 checks or 15 items>

Next time:
- <the next action, from ## Next>
```

Omit any line that would say "nothing". Then stop.
