---
name: cleanup
description: Find this repo's worktrees and branches, delete merged ones on a yes, and plan the unmerged work. User-invoked only.
disable-model-invocation: true
license: MIT
---

# Cleanup — merged branches go, unmerged work gets a plan

Codex invokes it as `$cleanup`. `<root>` is `git rev-parse --show-toplevel` run in the session's project
folder (a worktree is fine), always passed explicitly. Never merge, rebase,
push a branch, or discard uncommitted work here: this pass deletes only what
the default branch already holds, and only on the user's yes.

## 1. Gather

1. `git -C <root> fetch --prune origin` (no remote → skip it, say so).
2. Land on the default branch, best effort, so the plan is written there and
   the branch you were on can be offered too. In the main checkout, on another
   branch, with `git status --porcelain --untracked-files=no` empty →
   `git fetch origin <default>:<default>`, then `git switch <default>`.
   Already on the default branch and clean → `git pull --ff-only`. Refused,
   uncommitted changes, or a linked worktree → stay, go on, and say why in
   the report. Never stash or force.
3. `python3 <this skill's folder>/scan.py <root>` → JSON with `default`,
   `base` (the ref compared against, usually `origin/<default>`), `worktrees`
   and `branches`. Each branch has `state`: `merged` (an ancestor of base),
   `squash-merged` (its changes are already in base: squash, rebase or
   cherry-pick), or `unmerged`. A `remote_only` branch is named
   `origin/<name>`; git commands on the remote use the bare `<name>`.
4. `origin` is a GitHub repo and `gh` works for it → one call:
   `gh pr list --state all --limit 200 --json number,state,headRefName,headRefOid,url`.
   A branch whose PR is `MERGED` with `headRefOid` equal to the branch tip
   counts as `squash-merged` too.
5. `local_default_behind` still > 0 → say the local default branch is behind.

## 2. Judge the unmerged ones

Read each unmerged branch's `commits`, `git diff <base>...<branch> --stat`,
and the diff itself when short. One verdict each:
- **Already done** — base has the same change by other means: `patches_upstream`
  covers its commits, or each line it adds already exists in base, or
  AGENTS.md, the backlog or `git log <base> -- <files>` say it landed. This
  wins over `conflicts`: a conflict on lines base already has is no work.
- **Obsolete** — the lines it changes no longer exist in base (rewritten or
  removed there), and what it adds is not wanted on top; or a Rule, a
  `Decide:` answer or Next dropped the work. Not sure → Needs work.
- **Ready to merge** — no `conflicts`, its PR (if any) open with checks
  passing (`gh pr checks <n>`), and the test command from `## Commands`
  passes on it: in its worktree, or else in a temporary
  `git worktree add --detach <tmp dir> <branch>` removed right after.
- **Needs work** — anything else: conflicts, failing checks or tests,
  uncommitted or unpushed work, open steps in its `handoff` lines.

Who decides when the evidence is neutral: the user, through a `Decide:` item
(step 4); a spike or one of two rival branches is such a choice whatever its
verdict. A worktree's `handoff` lines are that session's own Next, checks and backlog:
read them before judging; step 4 carries what is still true.

## 3. Delete — one question

Never offered, listed as kept with the reason:
- the default branch, the current branch and the current worktree;
- worktrees under `.claude/worktrees/` (`app: true`) and their branches: the
  desktop app owns them and a resumed session checks the branch out again.
  Point the user to the app's worktree cleanup (Settings › System › Storage);
- a worktree with `dirty` > 0, `handoff` lines or a `locked` flag, and a
  branch with `unpushed` commits: they hold work base lacks.

Offer the rest of **merged**, **squash-merged**, **Already done** and
**Obsolete** in one numbered table: name, where (local, worktree path,
remote), verdict, evidence (ancestor, PR number, "same lines as <base>",
"lines gone from <base>"), last commit date, tip sha. Ask once: **All**,
**Some** (numbers), or **None**. Remote copies in the approved set → one
more question naming them, since they live in the shared repo. Then, per
approved item:
- worktree → `git worktree remove <path>`. A refusal for an initialized
  submodule → check `git -C <path> status --porcelain` is empty, then
  `--force`. Any other refusal → report it, never `--force`;
- local branch → `git branch -d`; anything but `merged` needs `-D`. Print
  `<name> <tip sha>` for each deleted branch so it can be restored;
- remote branch, on the second yes → `git push origin --delete <name>`.
Finish with `git worktree prune`.

## 4. Record the plan

Edit the default branch's checkout (the `main` worktree). Per **Ready to
merge** or **Needs work** branch, unless a line for that branch exists:
- `AGENTS-BACKLOG.md` (create it as `# Backlog — later work, P1 to P3` plus a
  pointer in Notes & Pointers): `- P1 — Finish <branch> (<worktree path or
  "no worktree">): <steps>; then merge and remove the branch and worktree.`
  One line. Merge means the `## Done` merge step; Done has none → "open a PR
  and merge it". An open choice (a spike, two rival branches) → a
  `- P2 — Decide: …` item instead;
- checks in `handoff` → `AGENTS-VERIFY.md` (create it as `# Verify — checks
  only a person can make` plus a pointer), line kept as is; no hash → add the
  branch tip's short sha;
- the most urgent one → the next action in `## Next`, one sentence, unless
  Next already names that branch. Keep a `Not done:` or `Unpushed:` first
  line. Next stays the handoff: no list, under 150 words.

Commit only these files, by path: `Cleanup: <d> deleted, <p> plans recorded`
(d counts branches, worktrees and remote branches; p counts branches with a
plan). Never push here.

## 5. Report

Lines: the branch you are on now (the default, or why not), deleted (with tip shas), kept and why (app worktrees: point to
Settings › System › Storage), each unmerged branch with its
verdict and where its plan went (Next or backlog). Then ask whether to start
the plan in Next now.
